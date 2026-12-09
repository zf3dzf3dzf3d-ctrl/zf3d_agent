# -*- coding: utf-8 -*-
"""
stealth_profiles —— 浏览器反检测档位与站点反爬策略（B4 升级件，2026-12-06）

【对标】puppeteer-extra-plugin-stealth / patchright / botright / Kameleo 的核心共识：
  1. 单布尔开关 = 裸奔。真实检测是 JS 面（navigator/webgl/audio/cdc）+ CDP 面
     （Runtime.enable 泄漏）+ 启动面（args/ignore_default_args）+ 上下文面
     （locale/timezone/geo/字体）四个正交防线的乘积，必须分档联动。
  2. 指纹必须自洽：时区/语言/geo/字体/UA 平台互相矛盾是 headful 指纹识别第一杀。
  3. 检测函数从不抛错、从不返回 undefined 字段——探测点只报 detected:True/False。

【四档位】ZF_STEALTH_LEVEL 或 config.stealth_level：
  off=0      零注入零改参（用户明确要求真浏览器行为/调试检测器时用）
  light=1    仅 webdriver 痕迹 + AutomationControlled（兼容性优先，CDP 全功能保留）
  balanced=2 默认档。完整 JS 注入（plugins/languages/permissions/webgl/audio）+
             chrome 启动参数 + locale/geo/timezone 联动；CDP 全功能保留（零破坏兼容）
  strict=3   balanced 全量 + 区域化指纹池（按代理出口国联动时区/语言/geo）+
             强 CDP 降级（cdp/har_record/net_capture/shadow_deep/route_mock 全禁）
             —— 代价：深度调试动作在 strict 下不可用（指纹一致性 > 调试便利）

【旧布尔兼容】config.anti_automation: True→balanced(2)，False→off(0)。

【站点反爬档案】private/记忆/站点/<域名>.md 内 `<!--stealth:json-->` 区段：
  {"strength":"high","signals":{"cf_clearance_cookie":true,"probe_counts":{"type":2}},
   "updated":"2026-12-06 21:00","profile":"strict"}
  开工前 choose_profile_for_domain(domain) 读档选档；检测到阻断时 auto_tune 升档。

本模块零第三方依赖；所有函数纯函数化，可独立单测。
"""
import json
import os
import re
import time

# ---------------- 档位定义 ----------------

STEALTH_LEVELS = ('off', 'light', 'balanced', 'strict')
_LEVEL_INDEX = {name: i for i, name in enumerate(STEALTH_LEVELS)}

# CDP 能力降级矩阵：>= 档位才允许使用该能力（索引=档位）
# 依据：patchright 文档——Runtime.enable 是 headful 指纹检测已知信号；
# har/net/shadow 深度动作都要开额外 CDP session，检测面最大。
_CDP_CAPS = {
    'cdp': 4,             # 任何档位都不开放裸 CDP（安全面，与反检测无关）
    'har_record': 4,      # 同上：保真 HAR 需要 CDP session
    'net_capture': 4,
    'shadow_deep': 4,
    'route_mock': 4,
    'vclick': 1,          # 截图模板匹配：light 以上可用（纯页面内行为）
}
# v6.3.1 落地口径（bravo 2026-12-07 缺陷④修正）：降级门仅 strict(3) 档生效——
# 模块 docstring / engine 接线注释 / 使用说明三处契约一致（balanced 全功能零破坏）；
# 旧值 2 会让默认档 balanced 静默拦 net_capture/har_record 等核心调试动作，砸掉
# i采集/net_dump 等工作流，与三处文档契约矛盾。
_CDP_DEGRADE_AT = 3
_CDP_DEGRADE_ACTIONS = frozenset(
    ['cdp', 'har_record', 'net_capture', 'shadow_deep', 'route_mock'])

# 区域指纹池：按代理出口国家联动（时区/语言/geo 互相自洽，防止"美 IP+上海时区"类矛盾指纹）
_GEO_POOLS = {
    'CN': {'timezone_id': 'Asia/Shanghai', 'locale': 'zh-CN',
           'languages': ['zh-CN', 'zh', 'en'], 'geo': {'lat': 31.2304, 'lon': 121.4737}},
    'US': {'timezone_id': 'America/New_York', 'locale': 'en-US',
           'languages': ['en-US', 'en'], 'geo': {'lat': 40.7128, 'lon': -74.0060}},
    'JP': {'timezone_id': 'Asia/Tokyo', 'locale': 'ja-JP',
           'languages': ['ja', 'en'], 'geo': {'lat': 35.6895, 'lon': 139.6917}},
    'SG': {'timezone_id': 'Asia/Singapore', 'locale': 'en-SG',
           'languages': ['en-SG', 'en', 'zh'], 'geo': {'lat': 1.3521, 'lon': 103.8198}},
    'DE': {'timezone_id': 'Europe/Berlin', 'locale': 'de-DE',
           'languages': ['de-DE', 'de', 'en'], 'geo': {'lat': 52.5200, 'lon': 13.4050}},
}
_DEFAULT_GEO = _GEO_POOLS['CN']


def effective_level(config):
    """从 config 解析生效档位。stealth_level(str/int) > ZF_STEALTH_LEVEL > anti_automation 布尔。"""
    raw = None
    if isinstance(config, dict):
        raw = config.get('stealth_level')
    if raw is None:
        raw = os.environ.get('ZF_STEALTH_LEVEL')
    if raw is None and isinstance(config, dict):
        raw = 'balanced' if bool(config.get('anti_automation', True)) else 'off'
    if isinstance(raw, bool):
        raw = 'balanced' if raw else 'off'
    if isinstance(raw, int):
        idx = max(0, min(3, raw))
    else:
        idx = _LEVEL_INDEX.get(str(raw).strip().lower(), 2)
    return idx


def level_name(idx):
    return STEALTH_LEVELS[max(0, min(3, int(idx)))]


# ---------------- 启动面 + 上下文面 ----------------

def launch_args(level):
    """Chromium 启动参数（按档位）。"""
    if level <= 0:
        return []
    args = [
        '--disable-blink-features=AutomationControlled',
        # 保留站点隔离默认开启（H-11 决议：防 Spectre 类泄漏，反检测不受影响）
        '--no-first-run', '--no-default-browser-check',
    ]
    if level >= 2:
        # balanced+：抑制"Chrome 正被自动化软件控制"信息条与扩展提示噪声
        args += ['--disable-infobars', '--start-maximized']
    return args


def launch_kwargs(config):
    """推导 launch_persistent_context 的启动与上下文参数。

    返回 {'launch': {...}, 'context': {...}}：
    launch.keys = headless/viewport/args/ignore_default_args/accept_downloads/proxy/channel 相关沿用旧逻辑由调用方处理；
    context.keys = locale/timezone_id/geolocation/color_scheme 等 new_context 级参数（持久化上下文直接吃）。
    """
    cfg = config or {}
    level = effective_level(cfg)
    proxy = _resolve_proxy(cfg)
    launch = {
        'headless': bool(cfg.get('headless', True)),
        'viewport': cfg.get('viewport') or {'width': 1280, 'height': 800},
        'args': launch_args(level),
        'ignore_default_args': ['--enable-automation'] if level >= 1 else None,
        'accept_downloads': True,
    }
    if proxy:
        launch['proxy'] = proxy
    region = _resolve_region(cfg)
    ctx = {}
    if level >= 2:
        pool = _GEO_POOLS.get(region, _DEFAULT_GEO)
        ctx['locale'] = cfg.get('locale') or pool['locale']
        ctx['timezone_id'] = cfg.get('timezone_id') or pool['timezone_id']
        ctx['geolocation'] = cfg.get('geolocation') or pool['geo']
        # 指纹自洽：浅色偏好与主流人群分布对齐，减少随机化破绽
        ctx['color_scheme'] = 'light'
    return {'launch': launch, 'context': ctx, 'level': level}


def _resolve_proxy(cfg):
    """session 级 proxy 解析：config['proxy'] 支持 str 或 {server,username,password}。"""
    p = cfg.get('proxy')
    if not p:
        return None
    if isinstance(p, str):
        p = p.strip()
        if not p:
            return None
        return {'server': p}
    if isinstance(p, dict) and p.get('server'):
        out = {'server': str(p['server']).strip()}
        if p.get('username'):
            out['username'] = p['username']
        if p.get('password'):
            out['password'] = p['password']
        return out
    return None


def _resolve_region(cfg):
    """代理出口区域推断：config['proxy_country'] > proxy server 里的 -US/-JP 等标记 > CN。"""
    r = (cfg.get('proxy_country') or '').strip().upper()
    if r in _GEO_POOLS:
        return r
    p = cfg.get('proxy')
    s = p.get('server', '') if isinstance(p, dict) else (p or '')
    # 区域标记匹配：<region> 结尾或后跟非字母数字（端口/路径/查询均放行）
    m = re.search(r'-([A-Z]{2})(?![A-Za-z0-9])', str(s).upper())
    if m and m.group(1) in _GEO_POOLS:
        return m.group(1)
    return 'CN'


# ---------------- JS 注入面 ----------------

_STEALTH_JS_COMMON = """
(() => {
  const _def = (obj, prop, getter) => {
    try { Object.defineProperty(obj, prop, {get: getter, configurable: true}); } catch (e) {}
  };
  _def(navigator, 'webdriver', () => undefined);
  try {
    if (window.chrome === undefined) {
      window.chrome = {runtime: {}, loadTimes: () => ({}), csi: () => ({})};
    }
  } catch (e) {}
})();
"""

_STEALTH_JS_BALANCED = """
(() => {
  const _def = (obj, prop, getter) => {
    try { Object.defineProperty(obj, prop, {get: getter, configurable: true}); } catch (e) {}
  };
  _def(navigator, 'languages', () => JSON.parse('%LANGS_JSON%'));
  _def(navigator, 'plugins', () => {
    const arr = [
      {name: 'Chrome PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format'},
      {name: 'Chromium PDF Viewer', filename: 'internal-pdf-viewer', description: 'Portable Document Format'},
    ];
    arr.item = (i) => arr[i];
    arr.namedItem = (n) => arr.find((x) => x.name === n) || null;
    arr.refresh = () => {};
    return arr;
  });
  const _origQuery = navigator.permissions && navigator.permissions.query;
  if (_origQuery) {
    navigator.permissions.query = (p) => (p && p.name === 'notifications'
      ? Promise.resolve({state: Notification.permission}) : _origQuery.call(navigator, p));
  }
  // WebGL 厂商/渲染器改写（headful Chrome 真机常见值；headless 默认 SwiftShader 会露馅）
  try {
    const _patch = (gl) => {
      if (!gl) return gl;
      const _getPar = gl.getParameter.bind(gl);
      gl.getParameter = (k) => {
        if (k === 37445) return 'Google Inc. (NVIDIA)';           // UNMASKED_VENDOR_WEBGL
        if (k === 37446) return 'ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 Direct3D11 vs_5_0 ps_5_0, D3D11)';
        return _getPar(k);
      };
      return gl;
    };
    const _origGetContext = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (type, ...rest) {
      const ctx = _origGetContext.call(this, type, ...rest);
      if (ctx && (type === 'webgl' || type === 'webgl2')) return _patch(ctx);
      return ctx;
    };
  } catch (e) {}
  // audio 指纹：给 AudioContext 加微量噪声，防静态波形指纹
  try {
    const _origCreate = AnalyserNode.prototype.getFloatFrequencyData;
    AnalyserNode.prototype.getFloatFrequencyData = function (arr) {
      _origCreate.call(this, arr);
      for (let i = 0; i < arr.length; i++) arr[i] += (Math.random() * 1e-7) || 0;
    };
  } catch (e) {}
})();
"""

# strict 档 JS 面与 balanced 相同：strict 的增量在 CDP 降级门（engine.py dispatch 接线）
# 与区域指纹强联动（choose_profile_for_domain 自动升档），不追加实验性 JS——
# 遵循「注入面最小化」原则：每一行注入 JS 本身也是可被检测的特征。
_STEALTH_JS_STRICT = ''


def stealth_init_script(level, region=None):
    """按档位生成 add_init_script 注入脚本（off→''，light→webdriver 痕迹，balanced 全量，strict 预留扩展点）。"""
    if level <= 0:
        return ''
    js = _STEALTH_JS_COMMON
    if level >= 2:
        js += _STEALTH_JS_BALANCED
        if region and _GEO_POOLS.get(region):
            langs = _GEO_POOLS.get(region, _DEFAULT_GEO)['languages']
        else:
            langs = _DEFAULT_GEO['languages']
        # bravo 2026-12-07 缺陷②③修复：旧版在此拼独立 IIFE 引用 _def（独立作用域
        # 内未定义，try-catch 静默失效），且 balanced 模板硬编码 zh 系导致非 CN
        # 区域制造 locale=en-US + languages=zh-CN 矛盾指纹。改为回填模板占位符，
        # 无 region 回退 CN 默认池——语言永远与区域自洽。
        js = js.replace('%LANGS_JSON%', json.dumps(langs))
    if level >= 3:
        js += _STEALTH_JS_STRICT
    return js


# ---------------- 站点反爬强度档案 ----------------

_SITE_PROFILE_RE = re.compile(r'<!--stealth:json\r?\n(.*?)-->', re.S)
_TIER_ORDER = ('low', 'mid', 'high')


def parse_anti_crawl(text):
    """从站点记忆 md 原文解析 stealth 档案行，返回 dict 或 None（无档案）。"""
    if not text:
        return None
    m = _SITE_PROFILE_RE.search(text)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
        return d if isinstance(d, dict) else None
    except ValueError:
        return None


def tier_caps(strength):
    """按反爬强度给操作建议上限：{'scroll_rounds','requests_per_min','profile'}。"""
    caps = {'low':   {'scroll_rounds': 8,  'requests_per_min': 20, 'profile': 'balanced'},
            'mid':   {'scroll_rounds': 5,  'requests_per_min': 8,  'profile': 'balanced'},
            'high':  {'scroll_rounds': 3,  'requests_per_min': 3,  'profile': 'strict'}}
    return caps.get(str(strength or '').lower(), caps['low'])


def auto_tune(profile, hit_kind):
    """检测到反爬命中时升档/给建议。hit_kind: 'captcha' | 'forbidden403' | 'challenge' | 'rate_limited'。
    返回 (new_profile_or_None, advice_str)。返回 None 表示无需改档，只给建议。"""
    if hit_kind == 'rate_limited':
        return None, '命中频控：降速至 tier_caps.requests_per_min 一半，退避 60s 再试'
    if hit_kind == 'forbidden403':
        return None, '403：优先换 UA/补 cookie/带 referer 重试，连续 2 次 403 再升档'
    if hit_kind in ('captcha', 'challenge'):
        cur = str((profile or {}).get('profile') or 'balanced')
        if cur != 'strict':
            new = dict(profile or {})
            new['profile'] = 'strict'
            new['strength'] = 'high'
            new['updated'] = time.strftime('%Y-%m-%d %H:%M')
            new.setdefault('signals', {})['last_hit'] = hit_kind
            return new, '验证码/质询命中：站点已升 strict 档（下次会话生效），建议低频+等待人工过验'
        return None, '已是 strict 档仍遇验证码：改人工过验或换出口，勿高频重试'
    return None, ''


def build_site_note_section(strength, signals=None, profile='balanced'):
    """生成写入 md 的 stealth 档案区段文本（含 HTML 注释包裹，人类可读不可见）。"""
    payload = {
        'strength': strength,
        'signals': signals or {},
        'profile': profile,
        'updated': time.strftime('%Y-%m-%d %H:%M'),
    }
    return '<!--stealth:json\n%s-->' % json.dumps(payload, ensure_ascii=False, indent=1)


def upsert_site_stealth(md_path, strength, signals=None, profile='balanced'):
    """把 stealth 档案区段 upsert 进站点记忆 md（幂等：有旧区段替换，无则追加）。"""
    section = build_site_note_section(strength, signals, profile)
    try:
        with open(md_path, encoding='utf-8') as f:
            old = f.read()
    except OSError:
        old = ''
    new = _SITE_PROFILE_RE.sub(lambda _m: section, old, count=1)
    if new == old and _SITE_PROFILE_RE.search(old):
        return False
    if not _SITE_PROFILE_RE.search(old):
        new = (old.rstrip() + '\n\n' + section + '\n') if old.strip() else (section + '\n')
    with open(md_path, 'w', encoding='utf-8') as f:
        f.write(new)
    return True


def choose_profile_for_domain(domain, mem_dir=None):
    """开工前读档选档：返回 {'level':int,'caps':dict,'profile':dict|None}。无档案→balanced+low 上限。"""
    prof = None
    if domain and mem_dir:
        safe = re.sub(r'[^0-9A-Za-z\u4e00-\u9fa5._-]', '_', str(domain))
        fp = os.path.join(mem_dir, safe + '.md')
        try:
            with open(fp, encoding='utf-8') as f:
                prof = parse_anti_crawl(f.read())
        except OSError:
            prof = None
    if prof and prof.get('profile') == 'strict':
        lvl = 3
    else:
        lvl = 2
    caps = tier_caps((prof or {}).get('strength'))
    return {'level': lvl, 'caps': caps, 'profile': prof}


# ---------------- CDP 降级门 ----------------

def cdp_blocked(action, level):
    """该档位下此动作是否被降级拦截（仅 strict 档禁深度 CDP 动作，指纹一致性优先）。"""
    if level < _CDP_DEGRADE_AT:
        return False
    return action in _CDP_DEGRADE_ACTIONS


def can_use(capability, level):
    """能力矩阵查询：当前档位是否允许该能力。"""
    need = _CDP_CAPS.get(capability, 0)
    return level >= need


# 公开别名（engine.py 等外部模块勿引私有名）
resolve_region = _resolve_region
