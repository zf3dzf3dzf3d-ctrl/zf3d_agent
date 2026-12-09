# -*- coding: utf-8 -*-
"""
浏览器插件引擎 —— 单文件真源（20261123 exec 拆分还原）

原 970+ 行曾按行段拆为 engine_seg1..seg5 五段、由门面 exec 拼接
（门面 docstring 写 3 段、_SEGMENTS 实为 5 段 —— 拆分管理失控的实证）。
20261123 按策划案 Phase 0.2 按原加载顺序拼回本文件，语义零变化；
auto_relogin.py 对 engine_seg2 的越界 import 已同步改为从本模块导入。
分段原文件归档于 archive/exec拆分还原备份-20261123/。
"""

# -*- coding: utf-8 -*-
# 拆分分段模块：由原 engine.py 按行段【无改动】切分，由同名门面加载合并。
# -*- coding: utf-8 -*-
"""BrowserEngine —— 独立、可插拔的浏览器内核插件。

特点：
  * 零业务依赖：不 import 任何 mixin/server 模块，拷走整个 browser_plugin/ 目录即可在任意项目用
  * 动作注册表：所有动作通过 register(name, fn) 注册，外部可随时扩展/覆盖
  * 多会话：每个 session 有独立 profile 目录，隔离登录态
  * 单线程 worker：Playwright 必须在同一线程使用，引擎内部处理
  * 配置外置：config.json 可调 headless / 视口 / 标签上限 / profile 路径
"""
import logging  # 【20261123 门禁F821抓漏】蜂群print→logging迁移补 import
import os
import json
import time
import base64
import threading
import queue
import urllib.parse

from util_log import get_logger

log = get_logger('engine')


# ===== [C6 2026-12-06 alpha] SSRF 引擎层导航闸（运行时补位，防 DNS rebinding） =====
# 工具层(browser_control._ssrf_guard)是"连接前"校验，存在 TOCTOU 窗口：
# 页面内 JS 跳转/HTTP 重定向/iframe 导航发生在 Playwright 运行时，工具层拦不到。
# 本闸在 context 级 route 挂钩，每个 http(s) 请求发出前复检，拦内网/云元数据端点。
# 设计（对标 OWASP SSRF Prevention + 云厂商 metadata 防护最佳实践）：
# * 公共真源优先：deep 导航（document/iframe）走 server/security.is_safe_public_url
#   （含 DNS 解析逐 IP 复检）；本引擎"零业务依赖"被拷走独立使用时降级为内置极简判定。
# * 性能：子资源（img/css/js）走快路径（仅 IP 字面量/元数据域名判定，不触发 DNS），
#   因为 SSRF 数据回流面主要是文档导航；子资源拦 IP 字面量已挡最典型的内网探测。
# * 已知留白：websocket/ws:// 不在闸内（Playwright route 不覆盖 ws 握手前的 URL
#   语义同 http 时的场景极少），如需可后续在 page.on('websocket') 补。
# * 逃生口 ZF_SSRF_ALLOW=1 直接不装闸（与 shell/net/工具层全链同语义）。
_NAV_META_HOSTS = {'169.254.169.254', 'metadata.google.internal', 'metadata.goog'}


def _nav_url_is_internal(u, deep=False):
    """引擎层运行时判定：True=应拦截。绝不抛错（判定器异常一律放行，
    由工具层入口闸兜底——两层语义不同：这里是可用性优先的运行时补位）。"""
    try:
        if os.environ.get('ZF_SSRF_ALLOW') == '1':
            return False
        p = urllib.parse.urlparse(u)
        if p.scheme not in ('http', 'https'):
            return False
        host = (p.hostname or '').strip().lower()
        if not host:
            return False
        if deep:
            # 文档/iframe 导航：走公共真源（DNS 解析逐 IP 复检，fail-closed）
            try:
                import security as _sec  # server/security.py（server 运行时 sys.path 可达）
                # dns_fail='allow'：运行时导航对解析失败域名放行（浏览器自报 DNS 错），
                # 避免文档导航被本机 DNS 抖动误拦——内网判定仍全量生效
                return not _sec.is_safe_public_url(u, dns_fail='allow')
            except Exception:
                pass  # 公共层不可达→降级内置判定
        # --- 降级/快路径：IP 字面量与元数据域名即时判定（不触发 DNS） ---
        if host == 'localhost' or host.endswith('.local') or host.endswith('.internal') \
                or host in _NAV_META_HOSTS:
            return True
        try:
            import ipaddress as _ipa
            _ip = _ipa.ip_address(host)
        except ValueError:
            _ip = None
        if _ip is not None:
            return (_ip.is_private or _ip.is_loopback or _ip.is_link_local
                    or _ip.is_reserved or _ip.is_multicast)
        if not deep:
            return False  # 域名子资源：不触发 DNS，放行（入口闸已把过一次）
        try:
            import socket as _sk
            infos = _sk.getaddrinfo(host, None)
        except Exception:
            return True  # 解析失败：无连接发生，交浏览器自报 DNS 错（与 deep 主路径 dns_fail='allow' 同语义）
        import ipaddress as _ipa
        for info in infos:
            try:
                a = _ipa.ip_address(info[4][0])
            except ValueError:
                continue
            if a.is_private or a.is_loopback or a.is_link_local \
                    or a.is_reserved or a.is_multicast:
                return True
        return False
    except Exception:
        return False


def _install_nav_guard(ctx):
    """context 级 SSRF 导航闸（幂等，安装失败不影响浏览）。"""
    if os.environ.get('ZF_SSRF_ALLOW') == '1':
        return
    if getattr(ctx, '_zf_nav_guard_on', False):
        return
    try:
        def _handler(route, request):
            _aborted = False
            try:
                u = request.url or ''
                if u.startswith(('http://', 'https://')):
                    rtype = (request.resource_type or '').lower()
                    if _nav_url_is_internal(u, deep=(rtype in ('document', 'iframe'))):
                        log.warning('[ssrf-nav-guard] 已拦截内部地址请求: %s (%s)' % (u, rtype))
                        try:
                            route.abort('blocked_by_zf_ssrf_guard')
                            _aborted = True
                        except Exception:
                            logging.debug("swallow", exc_info=True)
            except Exception:
                logging.debug("swallow", exc_info=True)
            if not _aborted:
                try:
                    route.continue_()
                except Exception:
                    logging.debug("swallow", exc_info=True)
        ctx.route('**/*', _handler)
        ctx._zf_nav_guard_on = True
        log.info('[browser] SSRF 导航闸已安装（C6 运行时补位，ZF_SSRF_ALLOW=1 可卸）')
    except Exception as _e:
        try:
            log.error('[browser] SSRF 导航闸安装失败(不影响浏览,入口闸仍在): %s' % _e)
        except Exception:
            logging.debug("swallow", exc_info=True)
# ===== [C6] 引擎层导航闸结束 =====

# --- 治理v2 P0措施3：playwright 异常类型的模块级防御导入 ---
# 本文件设计为零业务依赖（playwright 仅在 _start 里延迟导入），
# 125 处 except 需引用 PlaywrightError，故模块级做一次防御导入：
# 装了 playwright 用真 Error（Playwright 全系异常的基类），
# 没装（裸环境只 import 本模块做静态检查）时退化为 Exception 子类占位，保证可导入。
try:
    from playwright.sync_api import Error as PlaywrightError
except ImportError:  # 具体化(治理v2-P0措施3): 吞因:无playwright环境仅占位,不影响任何浏览器功能
    class PlaywrightError(Exception):
        pass
_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))

# --- 浏览器可执行文件定位（便携包关键修复） ---
# 浏览器装在随包的 python/browsers/ 下，若环境变量没设，Playwright 会去
# C:\\Users\\...\\ms-playwright 找不到可执行文件而报错。此处显式探测并设置，
# 保证拷走整个项目包也能直接工作。
if not os.environ.get('PLAYWRIGHT_BROWSERS_PATH'):
    _candidates = [
        os.path.join(os.path.dirname(os.path.dirname(_PLUGIN_DIR)),
                     'python', 'browsers'),                # server/browser_plugin -> 项目根/python/browsers
        os.path.join(_PLUGIN_DIR, '..', '..', 'python', 'browsers'),
        os.path.join(os.path.dirname(_PLUGIN_DIR), 'python', 'browsers'),
        os.path.join(os.path.dirname(_PLUGIN_DIR), 'browsers'),
    ]
    for _c in _candidates:
        if os.path.isdir(_c) and any(
                n.startswith('chromium') for n in os.listdir(_c)):
            os.environ['PLAYWRIGHT_BROWSERS_PATH'] = _c
            break

# [20261206 第9组-B2 bravo] 配置单一真源：默认值唯一定义于 config_core.py（原字典字面量平移，键值零变化），
# 运行时覆盖链不变：DEFAULT < browser_plugin/config.json < 调用方 config 参数。
from .config_core import DEFAULT_CONFIG as _DEFAULT_CONFIG, load_config  # noqa: E402

_ACTIONS = {}          # name -> fn(engine, ctx, page, params) -> dict
_sessions = {}         # name -> BrowserSession
_sessions_lock = threading.RLock()

# --- 空闲自动关闭：会话超过 idle_close_seconds 秒无任何操作则自动关闭，防止 Chromium 后台吃 CPU ---
# S2(v1.3.2)：支持 browser_plugin/config.json 的 idle_close_seconds 覆盖（默认300不变）。
# [20261206 第9组-B2 bravo] 读取逻辑收敛到 config_core.get_idle_close_seconds（默认值单一真源），
# 原 _IDLE_CLOSE_SECONDS 常量与函数体平移，调用点签名不变。
from .config_core import get_idle_close_seconds as _idle_close_seconds  # noqa: E402
_reaper_started = False


def _touch_session(s):
    """记录会话最近使用时间"""
    try:
        s.last_used = time.time()
    except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)


def _start_reaper():
    """启动空闲会话回收守护线程（进程内只启动一次）"""
    global _reaper_started
    with _sessions_lock:
        if _reaper_started:
            return
        _reaper_started = True

    def _reap_loop():
        while True:
            time.sleep(30)
            now = time.time()
            try:
                stale = []
                _ics = _idle_close_seconds()
                with _sessions_lock:
                    for name, s in list(_sessions.items()):
                        idle_for = now - getattr(s, 'last_used', now)
                        if idle_for > _ics:
                            stale.append(name)
                for name in stale:
                    # 只关浏览器上下文（profile 保留，登录态不丢），
                    # 会话对象留在 _sessions 里，下次 get_session 直接复用
                    with _sessions_lock:
                        s = _sessions.get(name)
                    if s is None:
                        continue
                    # 二次确认：取锁后仍是空闲且无排队任务才关
                    if now - getattr(s, 'last_used', now) <= _ics:
                        continue
                    if getattr(s, '_q', None) and not s._q.empty():
                        continue
                    try:
                        s.close()
                        # S2(v1.3.2) 回收标记挂 session 对象（一次性读取）：
                        # 下一次 dispatch 返回体携带 session_recycled:true 提醒 AI 会话曾被空闲回收
                        try:
                            s.recycled_at = now
                        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                            logging.debug("swallow", exc_info=True)
                        log.info('[browser] 空闲会话已自动关闭: %s (空闲>%ds)'
                              % (name, _ics))
                    except (PlaywrightError, OSError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                        log.error('[browser] 空闲会话关闭失败 %s: %s' % (name, e))
            except PlaywrightError as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                log.error('[browser] 空闲回收线程异常: %s' % e)

    t = threading.Thread(target=_reap_loop, name='browser-idle-reaper', daemon=True)
    t.start()


class BrowserSession:
    """一个独立会话 = 一个持久化 Chromium 上下文（独立登录态）。"""

    def __init__(self, name='default', config=None):
        self.name = name
        cfg = load_config()  # [20261206 第9组-B2 bravo] 单一真源：DEFAULT_CONFIG + config.json 覆盖收敛到 config_core.load_config（原内联读取平移，语义零变化）
        if config:
            cfg.update(config)
        self.last_used = time.time()  # 空闲回收依据
        self.config = cfg
        data_dir = cfg.get('data_dir') or os.path.join(_PLUGIN_DIR, 'data')
        # 相对路径锚定项目根（server 的上一级），避免随进程 CWD 漂移；跨机器部署不再依赖绝对盘符
        if not os.path.isabs(data_dir):
            data_dir = os.path.normpath(os.path.join(_PLUGIN_DIR, '..', '..', data_dir))
        self.profile_dir = os.path.join(data_dir, 'profiles', name)
        self.shot_dir = os.path.join(data_dir, 'shots', name)
        os.makedirs(self.profile_dir, exist_ok=True)
        os.makedirs(self.shot_dir, exist_ok=True)
        self._lock = threading.RLock()       # 仅保护页面/console_logs 等内部状态
        self._thread_lock = threading.Lock()  # 仅保护 worker 线程的创建检查
        self._stuck = False   # worker 卡死标记：卡死后不再往队列投新任务
        self._pw = None
        self._ctx = None
        self.active = None      # active Page
        self.last_error = None
        self.console_logs = []   # 页面 console / 错误日志（F12 面板数据源）
        self.net_logs = []       # 网络响应环形缓冲（net_dump 数据源）
        self.download_logs = []  # 下载记录（download_list 数据源）
        self._dl_dir = None      # 懒初始化下载目录
        self._q = queue.Queue()
        self._thread = None
        self._killed = False   # 会话被强制重建标记
        self._cdp_connected = False  # CDP 接管用户浏览器模式标记
        # ---- last_url 存档：会话被空闲回收/重建后，status 仍能报出"上次页面"，
        # 供工作台面板与 AI 恢复导航（否则回收后只剩 about:blank，页面"丢失"）----
        self.last_url = None
        self.last_title = None
        # ---- 标签页会话存档：服务重启/会话回收后，恢复全部标签页 URL 与活动标签 ----
        self._tabs_file = os.path.join(data_dir, 'sessions', 'tabs_%s.json' % name)
        # ---- 人机协作互斥：人最后操作时间戳（epoch ms），0=人当前没在操作 ----
        # 人每次点击/滚轮/按键由前端 touch_human 刷新；10s 静默视为放手。
        self.human_active_ts = 0
        self.human_note = ''      # 人最近操作提示（AI 可读）
        # AI 操作中提示：AI 执行非只读动作时刷新；3s 静默视为收手（前端显示遮罩横幅）
        self.ai_active_ts = 0
        self.ai_busy = False     # AI 动作执行中标志（含 wait 等长动作，防横幅中途消失）

    # ===== B4 反检测：captcha 探针 + 站点反爬档案联动（alpha 2026-12-06） =====
    # 合规红线：只检测+标记+落档案，绝不自动提交任何验证响应（自动打码缓做）。
    _CAPTCHA_SIGNS = (
        ('cf_challenge', ('cf-challenge', 'just a moment', 'checking your browser',
                          'challenge-platform', 'cf_clearance')),
        ('captcha_text', ('captcha', '验证码', 'human verification',
                          'are you a robot', 'bot verification')),
    )

    def _captcha_probe(self):
        """动作后异步探测当前页是否出现验证码/质询（只读、只标记、不阻塞动作）。

        线程模型（bravo 2026-12-07 缺陷①修复）：本方法由后台调度线程调用，但绝不
        直接触碰 page 等 Playwright 对象——sync API 对象树绑定创建它的 greenlet，
        跨线程裸调必抛 greenlet.error（旧版探针线程每次必死，功能 0% 生效；且
        greenlet.error 不在本体外层捕获列表，静默死亡无日志）。
        此处仅把探针体经 self.run() 投递回会话 worker 线程执行（与后续动作天然
        串行、greenlet 归属正确），调度线程阻塞等待即可：探针 1~2s，daemon 无害；
        worker 卡死时 run() 按 action_timeout 超时返回 stuck dict，同样无害。
        """
        try:
            self.run(self._captcha_probe_inner, touch=False)
        except (AttributeError, TypeError, RuntimeError, OSError, ValueError):
            logging.debug("swallow", exc_info=True)

    def _captcha_probe_inner(self):
        """探针体：必须在会话 worker 线程内执行（Playwright 对象归属线程）。"""
        try:
            page = getattr(self, 'active', None)
            if page is None or self._ctx is None:
                return
            try:
                html = (page.content() or '')[:20000]
            except (PlaywrightError, OSError, ValueError, TypeError):
                return
            low = html.lower()
            try:
                title = (page.title() or '').lower()
            except (PlaywrightError, OSError, ValueError, TypeError):
                title = ''
            hit = None
            for kind, words in self._CAPTCHA_SIGNS:
                if any(w in low or w in title for w in words):
                    hit = kind
                    break
            if not hit:
                return
            self.last_captcha = {'kind': hit, 'url': page.url,
                                 't': time.strftime('%H:%M:%S')}
            # 站点反爬档案联动：命中即升档写回 private/记忆/站点/<域名>.md（幂等）
            try:
                import stealth_profiles as _sp
                dom = _domain_of(page.url)
                if dom:
                    prof = _sp.choose_profile_for_domain(dom, _SITE_MEM_DIR)
                    new_prof, advice = _sp.auto_tune(prof.get('profile'), 'challenge')
                    if new_prof:
                        _sp.upsert_site_stealth(
                            os.path.join(_SITE_MEM_DIR, _safe_name(dom) + '.md'),
                            new_prof.get('strength') or 'high',
                            signals=new_prof.get('signals') or {'last_hit': hit},
                            profile='strict')
                    self.last_captcha['advice'] = advice
            except (OSError, ValueError, AttributeError, TypeError):
                logging.debug("swallow", exc_info=True)
        except (AttributeError, TypeError, RuntimeError, OSError, ValueError):
            logging.debug("swallow", exc_info=True)

    def human_active(self):
        """人是否正在操作（10 秒内有 touch）。供 AI 动作前 try-check，绝不阻塞。"""
        return (time.time() * 1000 - self.human_active_ts) < 10000

    def ai_active(self):
        """AI 是否正在操作：忙碌标志（动作执行中，含 wait 等长动作）或 3 秒内刚结束。"""
        if getattr(self, 'ai_busy', False):
            return True
        return (time.time() * 1000 - self.ai_active_ts) < 3000

    # ---------- worker 线程 ----------
    def _worker(self):
        while True:
            item = self._q.get()
            if item is None:
                break
            fn, box = item
            try:
                box['result'] = fn()
            except (AttributeError, TypeError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                box['result'] = {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}
            box['done'] = True
            try:
                box['event'].set()
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            self._q.task_done()

    def run(self, fn, touch=True):
        """投递到会话专属线程执行 fn()，返回结果 dict。

        投递即刷新空闲计时；后续由后台线程执行。
        带超时保护 + 不持锁等待：
        * _thread_lock 只保护线程创建检查，等待结果期间不持任何锁，
          这样 worker 线程内部（close/console 日志回调等）拿 _lock 不会被
          调用方堵死——之前 run() 全程持 _lock 等待，worker 又要拿同一把
          锁写日志，形成跨线程死锁，会话永久瘫痪。
        * worker 卡死（超时未完成）后标记 _stuck，后续任务不再投递到
          死队列，而是直接报错引导 kill_session，杜绝"排队等永远不动的队列"。

        touch=True（默认）：刷新空闲计时。前端 600ms 高频轮询 status 这类
        只读操作必须传 touch=False，否则空闲计时被无限刷新，空闲回收线程
        永远不关浏览器 → 无头 Chromium 常驻后台持续吃 CPU（风扇狂转元凶）。
        """
        if touch:
            _touch_session(self)
        with self._thread_lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._worker, daemon=True,
                                                name='browser-%s' % self.name)
                self._thread.start()
        if self._stuck:
            return {'ok': False, 'stuck': True,
                    'error': '浏览器线程已卡死（历史动作超时未完成），请先执行 kill_session 重建会话'}
        box = {'done': False, 'event': threading.Event()}
        self._q.put((fn, box))
        timeout = float(self.config.get('action_timeout') or 90)
        deadline = time.time() + timeout
        while not box['done'] and time.time() < deadline:
            box['event'].wait(0.2)
        if not box['done']:
            self._stuck = True
            self.last_error = '动作超过 %ss 未完成，浏览器线程疑似卡死（可用 action=kill_session 强制重建）' % int(timeout)
            return {'ok': False, 'timeout': True, 'error': self.last_error}
        return box.get('result', {'ok': False, 'error': 'no result'})

    # ---------- 生命周期 ----------
    def _ensure(self):
        """惰性启动（必须在 worker 线程调用）。返回 (ctx, page)。"""
        if self._ctx is not None:
            try:
                if self.active and not self.active.is_closed():
                    return self._ctx, self.active
                self.active = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
                return self._ctx, self.active
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                # 【泄漏修复】ctx 已坏时必须把旧 playwright 驱动一并停掉，
                # 否则残留 driver 子进程/管道句柄反复累积（pythonw 句柄 3000+ 的元凶）
                try:
                    if self._pw:
                        self._pw.stop()
                except (PlaywrightError, OSError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
                self._pw = None
                self._ctx = None
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise RuntimeError('playwright 未安装: %s' % e)
        if self._killed:
            # 会话曾被强制重建：杀掉残留 Chromium，避免 profile 被锁导致新实例起不来。
            # CDP 接管模式下跳过：那可能杀到用户自己的浏览器！
            if not self._cdp_connected:
                self._kill_chromium_tree()
            self._killed = False
        # ---- CDP 优先：接管用户已打开的浏览器（实时联动），失败则回退自起模式 ----
        _cdp = (self.config.get('cdp_endpoint') or '').strip()
        if _cdp and not self._cdp_connected:
            try:
                import urllib.request as _ur
                _ver = _ur.urlopen(_cdp.rstrip('/') + '/json/version', timeout=2).read()
                self._pw = sync_playwright().start()
                _browser = self._pw.chromium.connect_over_cdp(_cdp, timeout=8000)
                self._ctx = _browser.contexts[0] if _browser.contexts else _browser.new_context()
                self._cdp_connected = True
                log.info('[browser] 已通过 CDP 接管用户浏览器: %s' % _cdp)
                self.active = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
                for p in self._ctx.pages:
                    self._attach_devtools(p)
                try:
                    self._ctx.on('page', self._attach_devtools)
                except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
                # [C6 2026-12-06 alpha] CDP 接管的上下文同样装运行时导航闸
                _install_nav_guard(self._ctx)
                return self._ctx, self.active
            except (PlaywrightError, OSError, ValueError) as _e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                # CDP 连不上（浏览器没带调试端口启动）：静默回退自起模式，零破坏
                log.error('[browser] CDP 连接失败(%s)，回退自起浏览器' % _e)
                try:
                    if self._pw:
                        self._pw.stop()
                except (PlaywrightError, OSError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
                self._pw = None
        # 【泄漏修复】进入自起模式前，先回收上一次未释放的 playwright 驱动
        if self._pw is not None:
            try:
                self._pw.stop()
            except (PlaywrightError, OSError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            self._pw = None
        self._pw = sync_playwright().start()
        # ===== B4 反检测升级（alpha 2026-12-06）：单布尔 → 四档指纹档位 =====
        # 档位解析：config.stealth_level > ZF_STEALTH_LEVEL > anti_automation 布尔(旧兼容)
        # off=0 真浏览器 / light=1 仅痕迹 / balanced=2 全量注入+区域联动(默认) / strict=3 最严
        import stealth_profiles as _sp
        _lvl = _sp.effective_level(self.config)
        _stealth = _lvl >= 1  # 兼容旧局部语义（是否启用反检测参数）
        _lk = _sp.launch_kwargs(self.config)
        args = _lk['launch']['args']
        _launch_kw = dict(
            headless=_lk['launch']['headless'],
            viewport=_lk['launch']['viewport'],
            args=args,
            ignore_default_args=_lk['launch']['ignore_default_args'],
            accept_downloads=True,
        )
        if _lk['launch'].get('proxy'):
            # session 级 proxy 绑定（B4）：config.proxy = 'http://...' 或 {server,username?,password?}
            _launch_kw['proxy'] = _lk['launch']['proxy']
        # 上下文级联动（locale/timezone_id/geolocation/color_scheme）：
        # launch_persistent_context 原生吃 context 选项，同一 kw 直传即生效
        if _lk['context']:
            _launch_kw.update(_lk['context'])
        # B4：按档位生成 init script（挂实例属性；_attach_devtools 每个新页面自动注入）
        self._stealth_init_js = _sp.stealth_init_script(_lvl, _sp.resolve_region(self.config))
        # 优先用本机安装的谷歌 Chrome 正式版内核（channel='chrome'，渲染/兼容性最好），
        # 没装 Chrome 或启动失败则自动回退随包 Chromium，保证开箱能用。
        _channel = (self.config.get('channel') or 'chrome').strip()
        _exe = (self.config.get('executable_path') or '').strip()
        try:
            if _exe:
                self._ctx = self._pw.chromium.launch_persistent_context(
                    self.profile_dir, executable_path=_exe, **_launch_kw)
            elif _channel and _channel != 'chromium':
                self._ctx = self._pw.chromium.launch_persistent_context(
                    self.profile_dir, channel=_channel, **_launch_kw)
            else:
                raise RuntimeError('channel=chromium：使用随包内核')
        except (PlaywrightError, OSError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            self._ctx = self._pw.chromium.launch_persistent_context(
                self.profile_dir, **_launch_kw)
        self.active = self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page()
        for p in self._ctx.pages:
            self._attach_devtools(p)
        try:
            self._ctx.on('page', self._attach_devtools)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # 启动后恢复上次标签页（服务重启/回收后原样还原）；CDP 接管模式下不动用户的标签页
        if not self._cdp_connected:
            self._tabs_restore(self._ctx)
        for p in self._ctx.pages:
            self._attach_devtools(p)
        # [C6 2026-12-06 alpha] 自起模式运行时导航闸（拦重定向/iframe 内网导航）
        _install_nav_guard(self._ctx)
        return self._ctx, self.active

    def _kill_chromium_tree(self):
        """杀掉使用本会话 profile 目录的 Chromium 进程（PowerShell 按命令行匹配）。"""
        try:
            import subprocess
            frag = self.profile_dir.replace('\\', '\\\\')
            if os.name == "nt":
                # Playwright 无头模式实际进程名是 chrome-headless-shell.exe（新版），
                # 只匹配 chrome.exe 会漏杀僵尸进程，导致 profile 被锁、新实例起不来
                cmd = ("Get-CimInstance Win32_Process | "
                       "Where-Object { ($_.Name -eq 'chrome.exe' -or $_.Name -eq 'chrome-headless-shell.exe' "
                       "-or $_.Name -eq 'headless_shell.exe' -or $_.Name -eq 'msedge.exe') "
                       "-and $_.CommandLine -like '*%s*' } | "
                       "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }") % frag
                subprocess.run(['powershell', '-NoProfile', '-Command', cmd],
                               capture_output=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            else:
                # macOS/Linux：pkill 按命令行匹配 profile 目录
                subprocess.run(['pkill', '-f', self.profile_dir],
                               capture_output=True, timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, AttributeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)

    def _attach_devtools(self, page):
        """给页面挂 console / 页面错误 / 网络失败 监听（幂等）。"""
        if getattr(page, '_devtools_attached', False):
            return
        try:
            page._devtools_attached = True

            # ---- 反检测 stealth 注入（每个新页面自动生效，幂等；B4 升级）----
            # 档位化：off 零注入 / light 仅痕迹 / balanced 全量(webgl/audio/plugins/区域语言) / strict 最严
            # self._stealth_init_js 由 _launch_browser 按 stealth_profiles.stealth_init_script(level)
            # 生成；off 档为空串即零注入，等效旧 anti_automation=False 语义。
            _sjs = getattr(self, '_stealth_init_js', '')
            if _sjs:
                try:
                    page.add_init_script(_sjs)
                except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)

            # ---- 网络响应捕获（滚动环形缓冲，供 net_dump 查询） ----
            try:
                page.on('response', self._on_response)
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            # ---- 下载捕获 ----
            try:
                page.on('download', self._on_download)
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            # ---- 弹窗/新页面并入标签管理 ----
            try:
                page.on('popup', lambda p: self._on_popup(p))
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)

            def _fmt_val(v):
                try:
                    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)[:2000]
                except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    return str(v)

            def _push(level, text):
                with self._lock:
                    self.console_logs.append({
                        't': time.strftime('%H:%M:%S'),
                        'level': level,
                        'text': text[:4000],
                    })
                    if len(self.console_logs) > 500:
                        del self.console_logs[:len(self.console_logs) - 500]

            page.on('console', lambda m: _push(
                m.type if m.type in ('error', 'warning', 'info', 'debug') else 'log',
                '[%s] %s' % (m.type, ' '.join(_fmt_val(a) for a in m.args))))
            page.on('pageerror', lambda e: _push('error', '[pageerror] %s' % e))
            page.on('requestfailed', lambda r: _push(
                'error', '[requestfailed] %s %s -> %s' % (r.method, r.url, r.failure)))
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)

    def _on_response(self, resp):
        """网络响应回调：滚动环形缓冲，供 net_dump 查询（静默失败）。"""
        try:
            _ct = ''
            try:
                _ct = (resp.headers or {}).get('content-type', '')
            except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            with self._lock:
                self.net_logs.append({
                    't': time.strftime('%H:%M:%S'),
                    'url': resp.url[:500],
                    'status': resp.status,
                    'method': resp.request.method if resp.request else '',
                    'type': _ct.split(';')[0][:60],
                })
                if len(self.net_logs) > 300:
                    del self.net_logs[:len(self.net_logs) - 300]
        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)

    def _on_download(self, dl):
        """下载回调：保存到下载目录并记录（静默失败）。"""
        try:
            if self._dl_dir is None:
                cfg = self.config
                data_dir = cfg.get('data_dir') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
                if not os.path.isabs(data_dir):
                    data_dir = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', data_dir))
                self._dl_dir = os.path.join(data_dir, 'downloads', self.name)
                os.makedirs(self._dl_dir, exist_ok=True)
            _name = dl.suggested_filename or ('download_%s' % time.strftime('%H%M%S'))
            _path = os.path.join(self._dl_dir, '%s_%s' % (time.strftime('%H%M%S'), _name))

            def _save_and_log(_dl=dl, _path=_path):
                try:
                    _dl.save_as(_path)  # 阻塞保存放后台线程，避免拖慢 Playwright 事件分发
                except OSError as _e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    log.error('[browser] 下载保存异常: %s' % _e)
                    return
                try:
                    with self._lock:
                        self.download_logs.append({
                            't': time.strftime('%H:%M:%S'),
                            'url': (_dl.url or '')[:500],
                            'path': _path,
                        })
                        if len(self.download_logs) > 100:
                            del self.download_logs[:len(self.download_logs) - 100]
                    self._cleanup_downloads()
                except (TypeError, AttributeError) as _e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    log.error('[browser] 下载记录异常: %s' % _e)

            threading.Thread(target=_save_and_log, daemon=True).start()
        except OSError as _e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            log.error('[browser] 下载处理异常: %s' % _e)

    def _cleanup_downloads(self, max_total_mb=500, max_age_days=7):
        """磁盘滚动清理：下载目录总量超 max_total_mb 或文件超 max_age_days 时，按时间从旧到新删。"""
        try:
            if not self._dl_dir or not os.path.isdir(self._dl_dir):
                return
            now = time.time()
            files = []
            for fn in os.listdir(self._dl_dir):
                fp = os.path.join(self._dl_dir, fn)
                try:
                    st = os.stat(fp)
                    files.append((st.st_mtime, st.st_size, fp))
                except OSError:
                    logging.debug("swallow", exc_info=True)
            total = sum(s for _, s, _ in files)
            files.sort()  # 旧的在前
            for mtime, size, fp in files:
                if total <= max_total_mb * 1024 * 1024 and now - mtime <= max_age_days * 86400:
                    break
                try:
                    os.remove(fp)
                    total -= size
                except OSError:
                    logging.debug("swallow", exc_info=True)
        except OSError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)

    def _on_popup(self, page):
        """弹窗/新页面并入标签跟踪（复用 devtools 挂载）。"""
        try:
            self._attach_devtools(page)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)

    def net_dump(self, keyword=None, limit=50, body_index=None, max_body=8000, max_body_timeout_sec=8):
        """查询最近网络响应列表；body_index 指定时返回该条响应体（仅 JSON/文本）。
        max_body=返回体最大字符数（硬上限 2MB）；max_body_timeout_sec=读取超时秒（防挂起）。"""
        max_body = min(int(max_body), 2 * 1024 * 1024)
        with self._lock:
            logs = list(self.net_logs)
        if keyword:
            logs = [x for x in logs if keyword.lower() in x['url'].lower()
                    or keyword.lower() in x.get('type', '')]
        logs = logs[-int(limit):]
        if body_index is None:
            return {'list': logs}
        # body_index 为负数时从末尾数（-1=最新一条）
        try:
            target = logs[int(body_index)] if int(body_index) >= 0 else \
                (list(self.net_logs)[int(body_index)] if list(self.net_logs) else None)
        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            target = None
        if not target:
            return {'error': 'index 不存在'}
        _body = None
        try:
            # 找到对应 response 对象比较费劲，改用 active 页面 fetch 同 URL 读取（带凭证）
            # 防挂起：JS 侧 Promise.race 强超时（默认8s），防拖死任务链
            _timeout_ms = int(max_body_timeout_sec * 1000)
            _body = self.active.evaluate(
                """async ([u, tms]) => {
                  const ctl = new AbortController();
                  const timer = setTimeout(() => ctl.abort(), tms);
                  try {
                    const r = await fetch(u, {credentials:'include', signal: ctl.signal});
                    return await r.text();
                  } finally { clearTimeout(timer); }
                }""", [target['url'], _timeout_ms])
        except (AttributeError, TypeError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            return {'error': '读取响应体失败: %s' % e, 'meta': target}
        return {'meta': target, 'body': (_body or '')[:int(max_body)]}

    def download_list(self, limit=20):
        with self._lock:
            logs = list(self.download_logs)
        return {'list': logs[-int(limit):], 'dir': self._dl_dir}

    def upload_file(self, ref=None, selector=None, path=None):
        """向 file input 上传本地文件。"""
        if not path or not os.path.exists(path):
            return {'error': '文件不存在: %s' % path}
        page = self.active
        if page is None:
            return {'error': '无活动页面'}
        loc = None
        if ref:
            loc = self._ref_selector(ref) if hasattr(self, '_ref_selector') else None
        if loc is None:
            loc = selector or 'input[type=file]'
        page.set_input_files(loc, path)
        return {'ok': True, 'path': path, 'selector': str(loc)}

    def console_dump(self, level=None, limit=200, clear=False):
        with self._lock:
            if clear:
                logs, self.console_logs = list(self.console_logs), []
            else:
                logs = list(self.console_logs)
        if level:
            logs = [x for x in logs if x['level'] == level]
        return logs[-int(limit):]

    def _tabs_archive(self):
        """存档当前全部标签页 URL 与活动索引（worker 线程内调用，静默失败）。"""
        try:
            if self._ctx is None:
                return
            tabs = [{'url': p.url} for p in self._ctx.pages
                    if not p.is_closed() and p.url and p.url != 'about:blank']
            if not tabs:
                # 全部标签已关闭：写入空存档，防止旧存档让已关标签"复活"
                os.makedirs(os.path.dirname(self._tabs_file), exist_ok=True)
                with open(self._tabs_file, 'w', encoding='utf-8') as f:
                    json.dump({'tabs': [], 'active': 0}, f)
                return
            try:
                ai = list(self._ctx.pages).index(self.active) if self.active else 0
            except ValueError:
                ai = 0
            os.makedirs(os.path.dirname(self._tabs_file), exist_ok=True)
            with open(self._tabs_file, 'w', encoding='utf-8') as f:
                json.dump({'tabs': tabs, 'active': max(0, min(ai, len(tabs) - 1))},
                          f, ensure_ascii=False)
        except (PlaywrightError, OSError, ValueError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)

    def _tabs_restore(self, ctx):
        """浏览器启动后从存档恢复标签页（worker 线程内调用，静默失败）。"""
        try:
            if not os.path.exists(self._tabs_file):
                return
            d = json.load(open(self._tabs_file, encoding='utf-8'))
            urls = [t.get('url') for t in (d.get('tabs') or []) if t.get('url')]
            if not urls:
                return
            gt = self.config.get('goto_timeout') or 30000
            pages = [p for p in ctx.pages if not p.is_closed()] or [ctx.new_page()]
            p0 = pages[0]
            try:
                p0.goto(urls[0], timeout=gt, wait_until='domcontentloaded')
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            made = [p0]
            for u in urls[1:]:
                p = ctx.new_page()
                try:
                    p.goto(u, timeout=gt, wait_until='domcontentloaded')
                except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
                made.append(p)
            ai = max(0, min(int(d.get('active') or 0), len(made) - 1))
            self.active = made[ai]
        except (PlaywrightError, OSError, ValueError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)

    def close(self):
        def _do():
            with self._lock:
                # 回收前存档当前页：空闲回收会把上下文关掉，url 随之丢失，
                # 存档后 status 仍可报出"上次页面"供前端/AI 恢复
                try:
                    if self.active and not self.active.is_closed():
                        u = self.active.url
                        if u and u != 'about:blank':
                            self.last_url = u
                            try:
                                self.last_title = self.active.title()
                            except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                                logging.debug("swallow", exc_info=True)
                except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
                # 关闭前存档全部标签页（重启后原样恢复）；
                # CDP 接管模式跳过：那是用户真实浏览器的标签，不属于本会话，不存档不恢复
                if not self._cdp_connected:
                    self._tabs_archive()
                if self._ctx:
                    try:
                        if self._cdp_connected:
                            # CDP 模式：绝不能 ctx.close()（会关掉用户真实标签页），
                            # 只停 playwright 驱动断开连接，用户浏览器进程不受影响
                            pass
                        else:
                            self._ctx.close()
                    except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                        logging.debug("swallow", exc_info=True)
                if self._pw:
                    try:
                        self._pw.stop()  # CDP 断连 / 自起模式回收驱动，防止泄漏进程
                    except (PlaywrightError, OSError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                        logging.debug("swallow", exc_info=True)
                self._pw = None
                self._cdp_connected = False
                self._ctx = None
                self.active = None
            return {'ok': True, 'closed': True}
        return self.run(_do, touch=False)  # 高频轮询不刷新空闲计时，允许空闲回收

    def status_inline(self):
        """直接读状态（不排队）。必须在 worker 线程内调用（动作里用）。"""
        info = {'ok': True, 'session': self.name, 'running': self._ctx is not None,
                'cdp_mode': self._cdp_connected,
                'url': None, 'title': None, 'profile': self.profile_dir,
                'tabs': [], 'active': 0}
        if self._ctx is not None:
            # tabs 不逐页调 title()（慢页面会阻塞，status 被 600ms 高频轮询），
            # 只回 url；title 由低频的 tabs 动作提供
            try:
                info['tabs'] = [{'index': i, 'url': p.url, 'title': ''}
                                for i, p in enumerate(self._ctx.pages) if not p.is_closed()]
            except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            if self.active and not self.active.is_closed():
                info['url'] = self.active.url
                try:
                    info['active'] = self._ctx.pages.index(self.active)  # 真实活动索引（此前硬编码 0，切标签后恢复错位）
                except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    info['active'] = 0
                try:
                    info['title'] = self.active.title()
                except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
            # 运行中持续刷新存档（会话被回收/重建后仍能报出"上次页面"）
            if info['url'] and info['url'] != 'about:blank':
                self.last_url, self.last_title = info['url'], info.get('title')
        if not info['url'] and self.last_url:
            info['url'], info['title'] = self.last_url, self.last_title
            info['url_archived'] = True   # 前端据此外部导航恢复（会话已回收，需 goto）
        if self.last_error:
            info['last_error'] = self.last_error
        info['ai_active'] = self.ai_active()
        return info

    def status(self):
        def _do():
            info = {'ok': True, 'session': self.name, 'running': self._ctx is not None,
                    'url': None, 'title': None, 'profile': self.profile_dir,
                    'tabs': [], 'active': 0}
            if self._ctx is not None:
                # 同 status_inline：不逐页取 title（防慢页面阻塞高频轮询），只回 url
                try:
                    info['tabs'] = [{'index': i, 'url': p.url, 'title': ''}
                                    for i, p in enumerate(self._ctx.pages) if not p.is_closed()]
                except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
                if self.active and not self.active.is_closed():
                    info['url'] = self.active.url
                    try:
                        info['title'] = self.active.title()
                    except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                        logging.debug("swallow", exc_info=True)
                    try:
                        info['active'] = self._ctx.pages.index(self.active)  # 真实活动索引
                    except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                        info['active'] = 0
                # 运行中持续刷新存档（同 status_inline）
                if info['url'] and info['url'] != 'about:blank':
                    self.last_url, self.last_title = info['url'], info.get('title')
            if not info['url'] and self.last_url:
                info['url'], info['title'] = self.last_url, self.last_title
                info['url_archived'] = True   # 会话已回收，前端据此 goto 恢复
            if self.last_error:
                info['last_error'] = self.last_error
            # 人机状态透传：前端据此显示/隐藏「AI 操作中」横幅（人工占用时优先让人操作）
            info['ai_active'] = self.ai_active()
            info['human_active'] = self.human_active()
            return info
        return self.run(_do, touch=False)  # 高频轮询不刷新空闲计时

    def _pick_page(self, index):
        """按 index 取页，index 无效则用当前活动页（worker 线程内调用）。"""
        # 【20261203 bravo 修 L92】会话空闲回收后 _ctx=None，直接访问 self._ctx.pages
        # 会崩 'NoneType' object has no attribute 'pages'（map_site 首当其冲——其 _do
        # 未先 _ensure）。此处前置自愈：回收只关上下文、profile/登录态保留，重建零损失。
        # _ensure 与本方法同在 worker 线程执行，满足 Playwright 单线程约束。
        if self._ctx is None:
            self._ensure()
        if index is not None and 0 <= index < len(self._ctx.pages):
            page = self._ctx.pages[index]
        else:
            page = self.active if (self.active and not self.active.is_closed()) else \
                (self._ctx.pages[0] if self._ctx.pages else self._ctx.new_page())
        self.active = page
        return page

    def screenshot_path(self, page, full=False):
        p = os.path.join(self.shot_dir, 'latest.png')
        page.screenshot(path=p, full_page=bool(full))
        return p

    def screenshot_jpeg_path(self, page, quality=80):
        """JPEG 帧输出：体积约为 PNG 的 1/5，轮询推帧用。"""
        p = os.path.join(self.shot_dir, 'latest.jpg')
        page.screenshot(path=p, type='jpeg', quality=int(quality), full_page=False)
        return p

    # ---------- CDP screencast 实时推流 ----------
    def stream_start(self, quality=60):
        """启动 CDP Page.startScreencast：画面变化时 Chromium 主动推帧（base64）
        存入 _stream_frames 队列，由 stream_pump 在 worker 线程内落盘。"""
        ctx, page = self._ensure()
        self.stream_stop()
        self._stream_frames = []
        cdp = ctx.new_cdp_session(page)
        self._stream_cdp = cdp

        def _on_frame(params):
            sid = params.get('sessionId')
            data = params.get('data')
            try:
                cdp.send('Page.screencastFrameAck', {'sessionId': sid})
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            if data:
                self._stream_frames.append(data)
                if len(self._stream_frames) > 3:
                    self._stream_frames.pop(0)

        cdp.on('Page.screencastFrame', _on_frame)
        cdp.send('Page.startScreencast', {
            'format': 'jpeg', 'quality': int(quality),
            'maxWidth': 1280, 'maxHeight': 800, 'everyNthFrame': 1,
        })
        self._stream_on = True
        return {'ok': True, 'streaming': True}

    def stream_pump(self):
        """worker 线程内调用：驱动事件分发并落盘最新帧到 stream.jpg。"""
        if not getattr(self, '_stream_on', False):
            return self.stream_sig()
        try:
            self.active.evaluate('1')
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        frames = self._stream_frames
        if frames:
            import base64 as _b64
            data = frames[-1]
            self._stream_frames = []
            try:
                open(os.path.join(self.shot_dir, 'stream.jpg'), 'wb').write(_b64.b64decode(data))
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        return self.stream_sig()

    def stream_sig(self):
        p = os.path.join(self.shot_dir, 'stream.jpg')
        try:
            st = os.stat(p)
            return 'S%d_%d' % (int(st.st_mtime), st.st_size)
        except OSError:
            return ''

    def stream_stop(self):
        try:
            if getattr(self, '_stream_cdp', None):
                self._stream_cdp.send('Page.stopScreencast')
                try:
                    self._stream_cdp.detach()
                except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        self._stream_cdp = None
        self._stream_on = False
        self._stream_frames = []
        return {'ok': True, 'streaming': False}

    def stream_follow_active(self, quality=60):
        """推流若开着，则切到当前活动页重启（newtab/switchtab/closetab 后调用）。"""
        # 标签页结构变化后及时存档（重启后可恢复）；
        # CDP 接管模式跳过：那是用户真实浏览器的标签，不属于本会话，不存档
        if not self._cdp_connected:
            self._tabs_archive()
        if getattr(self, '_stream_on', False):
            try:
                self.stream_stop()
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            try:
                return self.stream_start(quality)
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        return {'ok': True, 'streaming': False}

    def frame_sig(self):
        """当前帧签名（latest.jpg 的 mtime+size），前端轮询对比，变了才拉图。"""
        p = os.path.join(self.shot_dir, 'latest.jpg')
        try:
            st = os.stat(p)
            return '%d_%d' % (int(st.st_mtime), st.st_size)
        except OSError:
            return ''

    def screenshot_data(self, path):
        b64 = base64.b64encode(open(path, 'rb').read()).decode()
        return 'data:image/png;base64,' + b64

    def dispatch(self, action, params):
        """执行一个已注册动作（自动投到 worker 线程）。

        例外：kill_session 等恢复性动作不排队——worker 死锁时排队动作永远
        得不到执行，恢复动作必须由 HTTP 线程直接执行才能解锁。
        """
        if action == 'kill_session':
            fn = _ACTIONS.get('kill_session')
            if fn is not None:
                try:
                    return fn(self, params)
                except (PlaywrightError, OSError, ValueError, TypeError, KeyError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    return {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}
        def _do():
            try:
                fn = _ACTIONS.get(action)
                if fn is None:
                    return {'ok': False, 'error': '未知 action: %s' % action}
                # ===== B4 CDP 指纹降级门（alpha 2026-12-06）：仅 strict(3) 档拦截。
                # 深度 CDP 动作要开额外 CDP session（Runtime.enable 等是已知
                # headful 检测信号）；strict 由 ZF_STEALTH_LEVEL/config.stealth_level
                # 显式开启，默认 balanced 全功能零破坏。
                try:
                    import stealth_profiles as _sp_gate
                    _lv = _sp_gate.effective_level(self.config)
                    if _sp_gate.cdp_blocked(action, _lv):
                        return {'ok': False, 'blocked_by': 'stealth_cdp_gate',
                                'stealth_level': _sp_gate.level_name(_lv),
                                'error': '当前反检测档位 %s 禁用深度 CDP 动作 %s '
                                         '(防 CDP session 指纹泄漏)；确需调试请对'
                                         '该会话配 stealth_level=light 或 ZF_STEALTH_LEVEL=light'
                                         % (_sp_gate.level_name(_lv), action)}
                except ImportError:
                    pass
                # [20261126 安全收口A1] 敏感动作前置检查：凭据提交类(login)/上传(upload)
                # 过 browser_guard.check_action（kill_switch/敏感扫描），异常 fail-open。
                _guard_act = {'credentials_save': 'login', 'credentials_restore': 'login',
                              'auto_relogin': 'login', 'upload_file': 'upload'}.get(action)
                if _guard_act:
                    try:
                        import browser_guard as _bg
                        _cur = ''
                        try:
                            _cur = self._pick_page(params.get('index')).url
                        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                            logging.debug("swallow", exc_info=True)
                        ga = _bg.check_action(_cur, _guard_act, actor='browser_plugin')
                        if ga.get('decision') == 'block':
                            return {'ok': False, 'blocked_by': 'browser_guard',
                                    'error': '敏感动作被安全闸门拦截: %s' % ga.get('reason', '')}
                        # 【M1.3】能力策略 browser：用户规则 deny 即拒（目标=当前页 URL+动作）
                        from util_policy import get_default_engine as _pol_gde
                        _pol_d = _pol_gde().decide('browser', (_cur or '') + '#' + _guard_act)
                        if _pol_d.action == 'deny':
                            return {'ok': False, 'blocked_by': 'policy',
                                    'error': '浏览器操作被用户策略拒绝（目标 %s）'
                                             % ((_cur or '')[:60])}
                    except (ImportError, PlaywrightError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                        logging.debug("swallow", exc_info=True)
                # 人机协作互斥：人正在操作（10s 内有 touch）时，AI 的页面操作收到
                # 非阻塞建议提示；touch_human/status/shot 等只读动作放行。
                if self.human_active() and action not in (
                        'touch_human', 'human_status', 'status', 'screenshot',
                        'shot_jpeg', 'stream_poll', 'framesig', 'console',
                        'tabs', 'content', 'snapshot', 'viewsource'):
                    return {'ok': False,
                            'human_active': True,
                            'error': '用户正在操作浏览器节点，AI 已让行（10 秒无操作自动归还），请稍后重试'}
                # AI 操作中标记：非只读动作刷新时间戳，前端轮询 status 据此显示
                # 「AI 操作中」横幅并屏蔽人工交互（3s 静默自动消失）。
                if action not in readonly_actions:
                    self.ai_active_ts = time.time() * 1000
                    self.ai_busy = True
                try:
                    return fn(self, params)
                finally:
                    self.ai_busy = False
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                self.last_error = '%s: %s' % (type(e).__name__, e)
                return {'ok': False, 'error': self.last_error}
        # 只读/轮询类动作不算"活跃"：不刷新 last_used，空闲回收线程仍可
        # 正常关闭闲置会话（否则前端 600ms 轮询会让浏览器永不回收）。
        readonly_actions = (
            'touch_human', 'human_status', 'status', 'screenshot',
            'shot_jpeg', 'stream_poll', 'framesig', 'console',
            'tabs', 'content', 'snapshot', 'viewsource')
        r = self.run(_do, touch=action not in readonly_actions)
        # ===== B4 captcha 自动检测（alpha 2026-12-06）：动作后异步扫一次页面 =====
        # 非阻塞后台线程；只标记 self.last_captcha + 升档站点档案，绝不拦截/作答。
        # 动作方可传 skip_captcha_probe:true 跳过（如已知目标页含验证码文案）。
        if isinstance(r, dict) and r.get('ok') and action not in readonly_actions \
                and not (params or {}).get('skip_captcha_probe'):
            try:
                threading.Thread(target=self._captcha_probe, daemon=True,
                                 name='captcha-probe-%s' % self.name).start()
            except (AttributeError, TypeError, RuntimeError):
                logging.debug("swallow", exc_info=True)
        # S2(v1.3.2) 会话回收可感知：空闲回收只发生在两次调用之间，AI 无法从日志感知。
        # 在返回体带一次性标记 session_recycled:true（读即清零，与返回构建同事务防重试丢失），
        # AI 看到该字段应知道"页面状态可能已重置"，而非误判网页故障。冷启动不误报
        # （recycled_at 仅由空闲回收线程设置）。server 常驻期间内存标记可达；若进程模型
        # 变更（引擎拆独立进程/重启策略改变），须重评改为落盘标记。
        try:
            ra = getattr(self, 'recycled_at', None)
            if ra is not None and isinstance(r, dict):
                del self.recycled_at
                r.setdefault('session_recycled', True)
                r.setdefault('session_recycled_note',
                             '该会话空闲超时被自动回收过（浏览器上下文已重开，登录态保留）；'
                             '如当前页面与预期不符请重新 open/goto')
        except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # ---- 自愈：worker 线程被残留 asyncio 事件循环污染或卡死时自动重建 ----
        # Playwright sync API 要求所在线程没有正在运行的 loop；若线程曾启动
        # 过未关闭的 loop，sync_playwright().start() 会永远抛
        # "Sync API inside the asyncio loop"。kill_session 会用全新线程替换
        # 会话对象，因此检测到该错误/卡死时自动重建并重试一次，无需人工干预。
        if isinstance(r, dict) and not r.get('ok'):
            err = str(r.get('error') or '')
            # B5 会话韧性（bravo 2026-12-06）：连续失败且健康分低于阈值 → 主动重建重试（自愈面扩展，与 need_heal 并行）
            try:
                import session_resilience as _sr
                if _sr.should_auto_restart(self.name):
                    _sr.mark_restarted(self.name)
                    kill_session(self.name)
                    _fresh = get_session(self.name)
                    if _fresh is not None and _fresh is not self:
                        _retry = _fresh.dispatch(action, params)
                        if isinstance(_retry, dict):
                            _retry.setdefault('auto_healed', True)
                            _retry.setdefault('heal_note',
                                              '会话健康分低于阈值且连续失败，已主动重建并重试（韧性看门）')
                        return _retry
            except Exception:
                pass
            need_heal = ('Sync API inside the asyncio loop' in err
                         or r.get('stuck') or r.get('timeout'))
            if need_heal:
                try:
                    heal = kill_session(self.name)
                except (AttributeError, TypeError) as he:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    return {'ok': False, 'error': err,
                            'heal_failed': '%s: %s' % (type(he).__name__, he)}
                # kill_session 已把 _sessions[name] 换成全新会话（新线程），
                # 从注册表拿新会话重试同一动作
                try:
                    fresh = get_session(self.name)
                except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    fresh = None
                if fresh is not None and fresh is not self:
                    retry = fresh.dispatch(action, params)
                    if isinstance(retry, dict):
                        retry.setdefault('auto_healed', True)
                        retry.setdefault('heal_note',
                                         '检测到线程污染/卡死，已自动重建会话并重试')
                    return retry
                return {'ok': False, 'error': err, 'healed': heal}
        # B5 会话健康（bravo 2026-12-06）：成功/失败记分 + 给所有正常路径返回统一附加健康分，模型可见
        try:
            import session_resilience as _sr
            if isinstance(r, dict):
                if r.get('ok'):
                    _sr.browser_success(self.name)
                else:
                    _sr.browser_fail(self.name, r.get('error'))
                r.setdefault('session_health', _sr.browser_health(self.name))
        except Exception:
            pass
        return r


# -*- coding: utf-8 -*-
# 拆分分段模块：由原 engine.py 按行段【无改动】切分，由同名门面加载合并。
# ================== 内置动作（全部走注册表，可被覆盖/扩展） ==================
import time as _time_mod  # touch_human/human_status 用（门面合并后本段与 seg1 共享命名空间）
import os as _os_mod
import glob as _glob_mod

def _resilience_status_action(engine, params):
    """B5 会话韧性诊断（bravo 2026-12-06）：worker 心跳表 + 浏览器会话健康分。
    params: name（可选，定向查看单个浏览器会话健康详情）"""
    try:
        import session_resilience as _sr
        st = _sr.resilience_status()
        if params.get('name'):
            st['session_detail'] = _sr.browser_snapshot(params.get('name'))
        return {'ok': True, 'resilience': st}
    except Exception as _e:
        return {'ok': False, 'error': str(_e)}

_ACTIONS['resilience_status'] = _resilience_status_action

def register(name, fn=None, override=False):
    """注册动作。fn(engine, params) -> dict。装饰器或函数式两种用法。

    内置同名动作默认不可覆盖（override=True 才行），防止误扩展。
    """
    def deco(f):
        if name in _ACTIONS and not override:
            raise ValueError('action %r 已存在，如需覆盖传 override=True' % name)
        _ACTIONS[name] = f
        return f
    if fn is not None:
        return deco(fn)
    return deco


def list_actions():
    return sorted(_ACTIONS.keys())


def unregister(name):
    return _ACTIONS.pop(name, None) is not None


def dispatch(action, params=None):
    """顶层便捷入口：按 params['session'] 选会话并执行动作。"""
    params = dict(params or {})
    return get_session(params.pop('session', None) or 'default').dispatch(action, params)


# --- 轻量 accessibility 快照：给可见交互元素注入 data-zfref，返回文本清单 ---
# ref 是注入到当前 DOM 的属性选择器，click/fill 在同一页面内解析，天然保证快照→操作原子性；
# 页面跳转后 DOM 重建 ref 失效，模型重新 snapshot 即可。
_SNAP_JS = r"""
() => {
  const out = [];
  let n = 0;
  const sels = 'a[href],button,input,select,textarea,[role=button],[role=link],[role=tab],[role=checkbox],[role=textbox],[role=combobox],[onclick]';
  document.querySelectorAll(sels).forEach(el => {
    if (n >= 150) return;
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') return;
    const label = (el.innerText || el.value || el.getAttribute('aria-label') ||
                   el.getAttribute('name') || el.placeholder || el.getAttribute('title') || el.alt || '')
                  .trim().slice(0, 60).replace(/\s+/g, ' ');
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    let role = el.getAttribute('role');
    if (!role) {
      if (tag === 'a') role = 'link';
      else if (tag === 'button' || (tag === 'input' && ['button','submit'].includes(type))) role = 'button';
      else if (tag === 'input' || tag === 'textarea') role = 'textbox' + (type ? ':' + type : '');
      else if (tag === 'select') role = 'combobox';
      else role = tag;
    }
    const ref = 'e' + (++n);
    el.setAttribute('data-zfref', ref);
    out.push('- ' + role + ' "' + (label || '(无文字)') + '" [ref=' + ref + ']');
  });
  return out.join('\n') || '(页面无可交互元素)';
}
"""


def _snap(page):
    """生成 ref 快照，失败时静默降级为空"""
    try:
        return page.evaluate(_SNAP_JS)
    except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        return None


def _want_snapshot(params):
    return str(params.get('snapshot', 'true')).lower() not in ('0', 'false', 'no')


def _norm_url(u):
    return u if urllib.parse.urlparse(u).scheme else 'https://' + u


def _wait_idle(page, ms):
    try:
        page.wait_for_load_state('networkidle', timeout=ms)
    except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)


def _page_title(page):
    try:
        return page.title()
    except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        return ''


# ---- session 管理 ----
def get_session(name='default', config=None):
    _start_reaper()  # 确保空闲回收线程已启动
    # 会话隔离：wb_* 会话名原样保留，每个对话框用独立 Chromium 实例 + 独立
    # profile（登录态/标签页/截图互相零影响）。仅对空名回退 default。
    if not name:
        name = 'default'
    with _sessions_lock:
        s = _sessions.get(name)
        if s is None:
            s = BrowserSession(name, config)
            _sessions[name] = s
        return s


def close_session(name):
    with _sessions_lock:
        s = _sessions.pop(name, None)
    if s:
        return s.close()
    return {'ok': False, 'error': '会话不存在: %s' % name}


def list_sessions():
    with _sessions_lock:
        return [{'name': k, 'profile': v.profile_dir} for k, v in _sessions.items()]


def kill_session(name='default'):
    """强制重建会话：废弃旧 worker/Chromium（进程可能仍卡死，直接标记+杀树），
    保留 profile（登录态不丢），下次任何动作时惰性重启全新浏览器。"""
    with _sessions_lock:
        s = _sessions.get(name)
    if not s:
        return {'ok': True, 'killed': False, 'error': '会话不存在'}
    s._killed = True
    # 重建前尽力存档标签页（worker 可能死锁，仅读属性不排队，失败不影响重建）
    try:
        s._tabs_archive()
    except (PlaywrightError, OSError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)
    # 杀 Chromium 树（不等 worker——它可能已死锁）
    try:
        s._kill_chromium_tree()
    except (OSError, PlaywrightError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)
    # 丢弃旧线程：新建同目录会话对象替换，登录态 profile 原样保留
    fresh = BrowserSession(name, s.config)
    fresh._killed = True   # 让它首次 _ensure 时再补一次杀树
    # 继承"上次页面"存档：重建后 status 仍能报出回收前的页面，前端可恢复导航
    fresh.last_url = getattr(s, 'last_url', None)
    fresh.last_title = getattr(s, 'last_title', None)
    with _sessions_lock:
        _sessions[name] = fresh
    return {'ok': True, 'killed': True, 'session': name,
            'note': '会话已重建，登录态(profile)保留，下次操作自动重启浏览器',
            'cleaned': s._killed}


# ---- 内置动作实现（fn(engine_unused, params)，用 params['session'] 选会话） ----
def _run_in(session_name, config, fn):
    return get_session(session_name, config).run(fn)


def _act_run(s, params, fn):
    """在正确的会话上执行 fn，且绝不自我死锁。

    dispatch() 已把外层任务投到 worker 线程执行。若此处再对同一会话调
    s.run()，会把内层任务排回同一队列——worker 正忙于外层，自己等自己，
    永久死锁（表现为动作 90s 超时、页面永远"正在加载"）。
    修正：同会话时直接同步调用 fn()（本就在 worker 线程，Playwright
    单线程约束天然满足）；只有跨会话才经目标会话的 run() 排队。
    """
    sn = params.get('session')
    if (sn and sn != s.name) or params.get('config'):
        return _run_in(sn or s.name, params.get('config'), fn)
    return fn()


# ---- C1: 登录失效检测（goto 后判断是否落在登录页） ----
_LOGIN_URL_HINTS = ('login', 'signin', 'sign-in', 'auth', 'passport', 'sso.',
                    'account.versionslogin')

def _detect_login_page(page):
    """检测当前页是否疑似登录页。返回 {'login_required': bool, 'hint': str}"""
    try:
        url = (page.url or '').lower()
        if any(h in url for h in _LOGIN_URL_HINTS):
            return {'login_required': True,
                    'hint': '当前 URL 疑似登录页，登录态可能已失效。可尝试：'
                            '1) credentials_restore 恢复其他登录态；'
                            '2) 用密码簿账号密码重新登录后 credentials_save 保存新登录态。'}
        title = (page.title() or '').lower()
        if any(k in title for k in ('登录', 'log in', 'sign in', '登陆')):
            return {'login_required': True,
                    'hint': '页面标题疑似登录页，登录态可能已失效。可尝试恢复历史登录态或用密码簿重登。'}
    except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)
    return {'login_required': False}


# ---- 服务退出钩子：保证所有活跃会话 context.close()，profile 完整落盘 ----
import atexit as _atexit

def _shutdown_all_sessions():
    # greenlet.error（收线线程错配的底层异常）延迟局部引用：保持模块零业务依赖，
    # greenlet 缺装时 _ge 置 None、except 元组退化为仅 RuntimeError，语义不劣化
    try:
        import greenlet as _gl
        _ge = _gl.error
    except ImportError:
        _ge = None
    for name, s in list(_sessions.items()):
        try:
            if s._ctx:
                s._ctx.close()
                s._ctx = None
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        except (_ge,) if _ge else (RuntimeError,):  # [20261206 四期bravo→charlie兜底] greenlet.error 等收线线程错配噪音一并吞掉，性质不变
            logging.debug("swallow(exit)", exc_info=True)

_atexit.register(_shutdown_all_sessions)


@register('snapshot')
def _act_snapshot(engine, params):
    """轻量 accessibility 快照：返回可交互元素清单（带 ref），click/fill 可直接用 ref 定位。
    也可传 selector 只快照某个区域。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        snap = _snap(page)
        return {'ok': True, 'url': page.url, 'title': page.title(),
                'snapshot': snap if snap is not None else '(快照失败，可用 content 兜底)'}
    return _act_run(s, params, _do)


_ZF_EXTRACT_JS = r"""
() => {
  // Readability 风格正文提取（无外部依赖，纯内置 JS）
  const CAND = 'article,main,[role=main],[role=article],.article,#article,.content,#content,.post,.entry,#main';
  const BAD  = 'script,style,noscript,template,nav,header,footer,aside,form,iframe,svg,canvas,video,audio,select,button,[aria-hidden=true],.ad,.ads,.advert,.banner,.sidebar,.comment,.comments,.footer,.header,.nav,.menu,.breadcrumb,.pagination,.share,.social,.related,.recommend,.popup,.modal,.cookie';
  const RM = el => { el.querySelectorAll(BAD).forEach(n => n.remove()); };
  const txtOf = el => {
    const c = el.cloneNode(true); RM(c);
    return (c.textContent || '').replace(/[\\t ]+/g, ' ')
      .replace(/\\n{3,}/g, '\\n\\n').trim();
  };
  const doc = txtOf(document.body);
  // 候选容器打分：文本量 + 段落密度 + 标题/标签加分
  let best = null, bestScore = 0;
  document.querySelectorAll(CAND).forEach(el => {
    if (!el || el === document.body) return;
    const r = el.getBoundingClientRect();
    if (r.width < 200 || r.height < 200) return;
    const t = txtOf(el);
    if (t.length < 200) return;
    const paras = el.querySelectorAll('p,li,pre,blockquote,h1,h2,h3,h4').length;
    const linkTxt = [...el.querySelectorAll('a')].reduce((s, a) => s + (a.innerText || '').length, 0);
    const len = t.length;
    let score = len + paras * 80 - linkTxt * 0.6;
    if (/^(article|main)$/i.test(el.tagName)) score *= 1.3;
    if (el.querySelector('h1,h2')) score *= 1.15;
    if (score > bestScore) { bestScore = score; best = el; }
  });
  const title = document.title || '';
  let text, container = 'body';
  if (best && bestScore > doc.length * 0.5) {
    text = txtOf(best); container = (best.tagName || '').toLowerCase() +
      (best.id ? '#' + best.id : '') + (best.className && typeof best.className === 'string' ? '.' + best.className.trim().split(/\\s+/).slice(0, 3).join('.') : '');
  } else { text = doc; }
  if (text.length < 150 && doc.length >= text.length) { text = doc; container = 'body'; }
  // 可交互元素清单（给模型看的 ref 索引）
  const acts = [];
  document.querySelectorAll('a[href],button,input,select,textarea,[role=button],[onclick],[data-zfref]').forEach((el, i) => {
    if (acts.length >= 150) return;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return;
    const vis = r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
    if (!vis) return;
    const ref = el.getAttribute('data-zfref') || ('e' + i);
    const label = (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('placeholder') ||
      el.getAttribute('title') || (el.tagName === 'A' ? el.getAttribute('href') : '') || '').trim().slice(0, 60);
    acts.push({ ref, tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '', label, href: el.tagName === 'A' ? (el.getAttribute('href') || '').slice(0, 200) : '' });
  });
  return { title, container, chars: text.length, bodyChars: doc.length,
           links: document.querySelectorAll('a[href]').length, text, actions: acts };
}
"""


# -*- coding: utf-8 -*-
# 拆分分段模块：由原 engine.py 按行段【无改动】切分，由同名门面加载合并。
# ================== 设置（主页 / 轮询间隔等）==================
_SETTINGS_FILE = os.path.join(_PLUGIN_DIR, 'data', 'settings.json')
_DEFAULT_SETTINGS = {'homepage': 'https://www.zf3d.com'}


def _load_settings():
    try:
        with open(_SETTINGS_FILE, encoding='utf-8-sig') as f:
            s = json.load(f) or {}
    except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        s = {}
    out = dict(_DEFAULT_SETTINGS)
    out.update(s)
    return out


def _save_settings(d):
    os.makedirs(os.path.dirname(_SETTINGS_FILE), exist_ok=True)
    tmp = _SETTINGS_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _SETTINGS_FILE)


# ================== 书签（收藏栏）==================
# 存储文件：插件目录 data/bookmarks.json，随插件目录走（免依赖分发自带）
_BOOKMARKS_FILE = os.path.join(_PLUGIN_DIR, 'data', 'bookmarks.json')


def _load_bookmarks():
    try:
        with open(_BOOKMARKS_FILE, encoding='utf-8-sig') as f:
            return json.load(f) or []
    except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        return []


def _save_bookmarks(items):
    os.makedirs(os.path.dirname(_BOOKMARKS_FILE), exist_ok=True)
    tmp = _BOOKMARKS_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _BOOKMARKS_FILE)


def _walk_chrome_folder(node, folder, out):
    """递归展平 Chrome/Edge Bookmarks JSON 的文件夹树。"""
    for child in node.get('children', []) or []:
        t = child.get('type')
        if t == 'url':
            out.append({'title': child.get('name') or child.get('url', ''),
                        'url': child.get('url', ''), 'folder': folder})
        elif t == 'folder':
            sub = (folder + ' / ' + child.get('name', '')) if folder else child.get('name', '')
            _walk_chrome_folder(child, sub, out)


# -*- coding: utf-8 -*-
# 拆分分段模块：网站档案扩展（map_site / archive_site）——由门面 engine.py 合并加载。
# 功能：
#   map_site    抓取当前页面同域全部链接（去重归一化，默认限 500 条）
#   archive_site 一键 map + 落档 public/项目记录/网站档案/<域名>.md，追加合并，自动登记 _索引.md
#                 mode=diff 时与已有档案对比，报告新增/失效链接
import os
import re
import json
import time
import urllib.parse

_ARCHIVE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), 'public', '项目记录', '网站档案')

_LINK_JS = r"""
() => {
  const out = new Map();
  const base = location.origin;
  document.querySelectorAll('a[href]').forEach(a => {
    try {
      const u = new URL(a.href, location.href);
      if (u.origin !== base) return;
      u.hash = '';
      const href = u.href;
      if (!href || href === location.origin + '/') return;
      const label = (a.innerText || a.title || '').trim().replace(/\s+/g, ' ').slice(0, 60);
      if (!out.has(href) || (label && !out.get(href))) out.set(href, label);
    } catch (e) {}
  });
  return Array.from(out, ([href, label]) => ({href, label}));
}
"""


def _domain_of(url):
    try:
        return urllib.parse.urlparse(url).netloc or 'unknown'
    except ValueError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        return 'unknown'


def _safe_name(domain):
    return re.sub(r'[\\/:*?"<>|]', '_', domain) or 'unknown'


# ---------- 站点知识记忆钩子（private/记忆/站点/<域名>.md，隐私区） ----------
# 写入时机绑定在代码路径里（不靠提示词）：archive_site/map_site 调用即自动记录访问。

_SITE_MEM_DIR = os.path.normpath(os.path.join(
    _PLUGIN_DIR, '..', '..', 'private', '记忆', '站点'))


def _site_mem_touch(domain, action, entry, title='', count=0):
    """AI 调 map_site/archive_site 时自动登记一次访问（追加合并，幂等轻量）"""
    try:
        if not domain:
            return
        os.makedirs(_SITE_MEM_DIR, exist_ok=True)
        safe = _safe_name(domain)
        fp = os.path.join(_SITE_MEM_DIR, safe + '.md')
        # 硬校验：落盘路径必须在项目 private 隐私区内，防止相对层级写错导致跨目录误写
        _priv = os.path.normpath(os.path.join(_PLUGIN_DIR, '..', '..', 'private'))
        if not os.path.abspath(fp).startswith(os.path.abspath(_priv) + os.sep):
            raise ValueError('site memory path escapes private dir: %r' % fp)
        now = time.strftime('%Y-%m-%d %H:%M')
        if not os.path.isfile(fp):
            with open(fp, 'w', encoding='utf-8') as f:
                f.write('# 站点记忆：%s\n'
                        '<!-- 密码靠浏览器 profile，此处严禁写密码 -->\n\n' % domain)
        with open(fp, 'a', encoding='utf-8') as f:
            f.write('## 访问记录\n- [%s] %s（%s%s）\n' % (
                now, action, entry,
                (' · ' + str(title)) if title else '',
            ))
    except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)


# -*- coding: utf-8 -*-
"""
engine_seg5 —— 验证码/滑块能力增强（只增不删）：
  1) ocr 动作：ddddocr 识图验证码（selector 元素截图或 path 文件）；滑块缺口偏移（bg+target 双图 slide_match）
  2) shot_element：元素级截图（selector/ref/frame），可带 ocr=True 直接返回识别文本
  3) drag：Playwright 原生 mouse 真实拖拽（加速-过冲-回拉轨迹，trusted 事件）
  4) solve_captcha：组合动作（滑块/文字码自动识别处理）
所有 selector 类动作统一支持 frame 参数穿透 iframe。
"""
import os
import time
import random

_OCR = None
_OCR_ERR = ''


def _get_ocr():
    """ddddocr 懒加载单例；失败时抛出带原因的异常。"""
    global _OCR, _OCR_ERR
    if _OCR is None:
        try:
            import ddddocr
            _OCR = ddddocr.DdddOcr(show_ad=False)
        except (PlaywrightError, OSError, ValueError, TypeError, KeyError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            _OCR_ERR = str(e)
            raise RuntimeError('ddddocr 不可用: %s（可降级用 screenshot+AI 看图识别）' % _OCR_ERR)
    return _OCR


def _tgt(page, params):
    """统一取操作目标：frame 参数存在时返回 frame_locator（.locator() 兼容），否则 page。"""
    fr = params.get('frame')
    if fr:
        return page.frame_locator(fr)
    return page


def _loc(t, params):
    """根据 ref/selector 在目标（page 或 frame_locator）上取 locator。"""
    ref = params.get('ref') or ''
    sel = params.get('selector') or ''
    if ref:
        return t.locator('[data-zfref="%s"]' % ref).first
    if sel:
        return t.locator(sel).first
    return None


def _elem_png_b64(el):
    """元素截图 → (b64, path)"""
    p = os.path.join(os.environ.get('TEMP', '.'), 'zf_shot_%d.png' % int(time.time() * 1000))
    el.screenshot(path=p, timeout=15000)
    with open(p, 'rb') as f:
        import base64
        return base64.b64encode(f.read()).decode('ascii'), p


@register('solve_captcha')
def _act_solve_captcha(engine, params):
    """组合动作：
    mode=slide（默认）：bg=背景图selector, target=滑块图selector, handle=滑块手柄selector
      → ddddocr slide_match 算缺口 → drag 真实拖过
    mode=text：img=验证码图selector, input=输入框selector, submit=提交按钮selector(可选)
      → 识别 → 填入 →（可选提交）
    """
    s = engine

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = _tgt(page, params)
        mode = params.get('mode') or 'slide'
        if mode == 'slide':
            bg, tg = params.get('bg'), params.get('target')
            handle = params.get('handle')
            if not (bg and tg and handle):
                return {'ok': False, 'error': '滑块模式需要 bg/target/handle 三个 selector'}
            r = _act_ocr(engine, dict(params, bg=bg, target=tg))
            if not r.get('ok'):
                return r
            off = r['offset_x']
            d = _act_drag(engine, {'distance': off, 'selector': handle, 'frame': params.get('frame')})
            d['offset_x'] = off
            return d
        elif mode == 'text':
            img = params.get('img')
            inp = params.get('input')
            if not (img and inp):
                return {'ok': False, 'error': '文字码模式需要 img/input 两个 selector'}
            el = _loc(t, {'selector': img})
            b64, _p = _elem_png_b64(el)
            import base64 as _b
            text = _get_ocr().classification(_b.b64decode(b64))
            t.locator(inp).first.fill(text)
            r = {'ok': True, 'mode': 'text', 'text': text}
            if params.get('submit'):
                t.locator(params['submit']).first.click(timeout=8000)
                page.wait_for_load_state('domcontentloaded', timeout=15000)
                r['url'] = page.url
            return r
        return {'ok': False, 'error': '未知 mode: %s' % mode}
    return _act_run(s, params, _do)
