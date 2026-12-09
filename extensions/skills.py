#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Skills 子模块（独立文件，可单文件删除下线）

技能包 = 提示词片段 + 可选工具白名单 + 可选声明式 UI 面板，文件夹级别插拔：

skills/
├── _template/            ← 模板（不参与注册）
│   └── skill.json
└── <skill_id>/
    └── skill.json        ← 唯一必需文件
        可选: prompt.md（技能提示词正文，skill.json 里引用）

skill.json 规范：
{
  "id": "<=文件夹名", "name": "...", "description": "...",
  "enabled": true,
  "prompt": "prompt.md",              ← 可选，注入系统提示词
  "tools": ["read", "run"],           ← 可选，白名单（空=不限制）
  "triggers": ["关键词1", "关键词2"],  ← 可选，命中关键词时自动激活
  "autoInject": false                 ← true 则始终注入
}

热更新：skill.json mtime 变化自动重扫。

API：
  GET  /api/ext/skills/list
  GET  /api/ext/skills/detail?id=     → 单技能详情（含 SKILL.md 正文，自动剥 frontmatter）
  GET  /api/ext/skills/validate[?id=] → SKILL.md 体检（frontmatter 完整性/方言字段/正文非空/注册态）
  GET  /api/ext/skills/export?id=     → 导出标准双文件形态（skill.json 视图 + SKILL.md 原文）
  POST /api/ext/skills/set_enabled  {id, enabled}
  POST /api/ext/skills/match        {text} → 返回命中的技能（供对话循环注入）
  GET  /api/ext/skills/prompt?ids=a,b → 拼接技能提示词（含 L1 常驻目录 + 命中正文 + L3 资料指引）
  GET  /api/ext/skills/index          → 仅 L1 常驻技能目录（渐进式披露：模型自主 read_file 加载全文）

技能市场（market.py，见下）：
  GET  /api/ext/skills/market_list     → 本地索引（不联网，标注 installed）
  POST /api/ext/skills/market_refresh  → 联网重新拉取索引（只存元数据）
  POST /api/ext/skills/market_install  {id} → 按需下载安装到 skills/<id>/
  POST /api/ext/skills/market_delete   {id} → 卸载（删除技能目录）
"""

import os
import json
import threading

from util_log import get_logger

log = get_logger('skills')
_DIR = os.path.dirname(os.path.abspath(__file__))
_SKILLS_DIR = os.path.join(_DIR, 'skills')
_LOCK = threading.Lock()
_CACHE = {'fingerprint': None, 'skills': {}}


def _read_json(path):
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None



# ---------------- SKILL.md 适配层 v2（对齐大厂 SKILL.md 规范，charlie 2026-12-05） ----------------
# 支持三种 frontmatter 形态：
#   ① YAML 平铺：name: xxx / tools: [a, b] / 多行列表（tools:\n  - a\n  - b）
#   ② JSON 对象：--- { "name": "xxx", ... } ---（部分生态导出格式）
#   ③ 无 frontmatter：整个文件视为正文，name 取首个 # 标题、description 取首段
# 字段别名归一（兼容多家方言，写入即映射）：
#   allowed-tools / allowed_tools → tools
#   when_to_use / when-to-use / use-when / use_when → triggers
#   auto_inject / auto-inject → autoInject
#   disable-model-invocation: true → autoInject=false（显式禁用自动注入）
# 启停侧车：纯 SKILL.md 技能的 enabled 状态写 <dir>/.enabled（JSON），
#   不污染 SKILL.md 本身（保持规范文件原样可再分发）；skill.json 技能仍写 skill.json。

_MD_FRONT_RE = __import__('re').compile(r"\A---[ \t]*\r?\n(.*?\r?\n)---[ \t]*\r?\n?", __import__('re').S)
_MD_ALIAS = {
    'allowed-tools': 'tools', 'allowed_tools': 'tools',
    'when_to_use': 'triggers', 'when-to-use': 'triggers', 'use-when': 'triggers', 'use_when': 'triggers',
    'auto_inject': 'autoInject', 'auto-inject': 'autoInject',
}


def _md_listish(v):
    """frontmatter 值 → 列表：兼容 ['a','b'] / 换行分隔 / 逗号分隔 / 已是 list。"""
    if v is None:
        return None
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    s = str(v).strip()
    if s.startswith('[') and s.endswith(']'):
        s = s[1:-1]
    parts = [p.strip().strip('\'"') for p in s.replace('\n', ',').split(',')]
    return [p for p in parts if p]


def _md_unquote(s):
    """去首尾成对引号：YAML 里 enabled: "false" 与 enabled: false 等价。"""
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1].strip()
    return s


def _md_parse_front(text):
    """解析 SKILL.md 文本 → (meta, body)。meta 键统一小写，方言字段已归一。"""
    body = text
    meta = {}
    m = _MD_FRONT_RE.match(text)
    if m:
        raw = m.group(1).strip()
        body = text[m.end():]
        if raw.startswith('{'):
            # 形态②：JSON frontmatter
            try:
                j = json.loads(raw)
                if isinstance(j, dict):
                    meta = {str(k).strip().lower(): v for k, v in j.items()}
            except (json.JSONDecodeError, ValueError):
                meta = {}
        else:
            # 形态①：YAML 平铺 + 多行列表（- item 缩进行归属上一个键）
            cur = None
            for line in raw.splitlines():
                ls = line.strip()
                if not ls or ls.startswith('#'):
                    continue
                if ls.startswith('-'):
                    if cur is not None:
                        if not isinstance(meta.get(cur), list):
                            meta[cur] = []
                        meta[cur].append(ls[1:].strip().strip('\'"'))
                    continue
                if ':' in ls:
                    k, v = ls.split(':', 1)
                    cur = k.strip().lower()
                    meta[cur] = _md_unquote(v)
    # 别名归一（记录方言使用痕迹供 validate 提示）
    for ak, tv in _MD_ALIAS.items():
        if ak in meta:
            if tv not in meta:
                meta[tv] = meta[ak]
            meta.pop(ak)
            meta['_dialect'] = '1'
    # disable-model-invocation: true → autoInject=false
    for dk in ('disable-model-invocation', 'disable_model_invocation'):
        if str(meta.pop(dk, '')).lower() in ('true', '1', 'yes'):
            meta['autoinject'] = 'false'
    return meta, body


def _read_skill_md(skill_dir):
    """读取 SKILL.md（frontmatter+正文），映射为旧 spec 视图。无/无效返回 None。"""
    md = os.path.join(skill_dir, 'SKILL.md')
    if not os.path.isfile(md):
        return None
    try:
        with open(md, 'r', encoding='utf-8-sig') as f:
            text = f.read()
    except OSError:
        return None
    meta, body = _md_parse_front(text)
    sid = os.path.basename(skill_dir)
    # 启停侧车：.enabled 文件优先级高于 frontmatter enabled（UI 开关即时生效、不改规范文件）
    enabled = str(meta.get('enabled', 'true')).lower() != 'false'
    side = os.path.join(skill_dir, '.enabled')
    if os.path.isfile(side):
        sj = _read_json(side)
        if isinstance(sj, dict) and 'enabled' in sj:
            enabled = bool(sj['enabled'])
    # 无 frontmatter 退化：首个 # 标题当 name、首段当 description
    if not meta.get('name') and not meta.get('description'):
        first_line = ''
        first_para = ''
        for ln in body.splitlines():
            ls = ln.strip()
            if not ls:
                continue
            if not first_line:
                first_line = ls.lstrip('#').strip()
                continue
            first_para = ls[:120]
            break
        if not first_line:
            return None
        meta['name'] = first_line
        meta['description'] = first_para
    return {
        'id': sid,
        'name': str(meta.get('name') or sid),
        'description': str(meta.get('description', '')),
        'enabled': enabled,
        'prompt': 'SKILL.md',
        'source': 'SKILL.md',
        'domain': str(meta.get('domain') or 'general').strip() or 'general',
        'tools': _md_listish(meta.get('tools')) or [],
        'triggers': _md_listish(meta.get('triggers')) or [],
        'autoInject': str(meta.get('autoinject', '')).lower() == 'true',
    }


def _collect_resources(sdir):
    """L3 深度资料清单：技能目录一级文件 + references/ 内文件（相对路径，供模型按需 read_file）。
    只列可读文本类（.md/.txt/.py/.json/.js/.html/.csv/.yaml/.yml），跳过隐藏/模板目录，上限 40 条防膨胀。"""
    exts = {'.md', '.txt', '.py', '.json', '.js', '.html', '.csv', '.yaml', '.yml'}
    out = []
    try:
        names = sorted(os.listdir(sdir))
    except OSError:
        return out
    roots = [('', names)]
    ref_dir = os.path.join(sdir, 'references')
    if os.path.isdir(ref_dir):
        try:
            roots.append(('references/', sorted(os.listdir(ref_dir))))
        except OSError:
            pass
    for prefix, items in roots:
        for n in items:
            if n.startswith(('_', '.')):
                continue
            fp = os.path.join(sdir, prefix, n)
            if os.path.isfile(fp) and os.path.splitext(n)[1].lower() in exts:
                if prefix == '' and n.lower() in ('skill.json', 'skill.md', 'prompt.md'):
                    continue  # 已在 L1/L2 呈现，不重复列
                out.append(prefix + n)
                if len(out) >= 40:
                    return out
    return out


def _render_skill_md(sk):
    """从 skill.json 视图反合成标准 SKILL.md（Anthropic 规范 frontmatter + 正文），双文件分发形态。"""
    fm = ['---',
          'name: %s' % sk.get('name', sk.get('id', '')),
          'description: %s' % (sk.get('description', '') or '')]
    if sk.get('tools'):
        fm.append('allowed-tools: ' + ', '.join(sk['tools']))
    if sk.get('triggers'):
        fm.append('triggers:')
        for t in sk['triggers']:
            fm.append('  - %s' % t)
    if sk.get('autoInject'):
        fm.append('autoInject: true')
    fm.append('---')
    return '\n'.join(fm) + '\n\n' + get_prompt_text(sk).strip()


def _scan():
    try:
        entries = sorted(os.listdir(_SKILLS_DIR))
    except OSError:
        return {}
    skills = {}
    for name in entries:
        if name.startswith(('_', '.')):
            continue
        sdir = os.path.join(_SKILLS_DIR, name)
        sp = os.path.join(sdir, 'skill.json')
        data = _read_json(sp) if os.path.isfile(sp) else None
        md_view = _read_skill_md(sdir)  # SKILL.md 视图（三形态：纯md / 纯json / 双文件共存）
        if data is None:
            # 纯 SKILL.md（大厂规范目录）→ 直接采用适配视图
            if md_view is not None and md_view.get('enabled'):
                md_view['resources'] = _collect_resources(sdir)  # L3 深度资料清单（渐进式披露）
                skills[name] = md_view
            continue
        if not isinstance(data, dict):
            log.info('[Skills] invalid skill.json skipped: %s' % name)
            continue
        if data.get('id') != name or 'enabled' not in data or not data.get('name'):
            log.info('[Skills] skill.json id/name/enabled invalid, skipped: %s' % name)
            continue
        # 双形态合流：skill.json 优先，SKILL.md 补空缺字段，标注合并来源
        if md_view:
            for _fk in ('description', 'tools', 'triggers'):
                if not data.get(_fk) and md_view.get(_fk):
                    data[_fk] = md_view[_fk]
            data['source'] = 'json+md'
        data['resources'] = _collect_resources(sdir)  # L3 深度资料清单（渐进式披露）
        data['domain'] = str(data.get('domain') or 'general').strip() or 'general'
        if data.get('enabled'):
            skills[name] = data
    return skills


def _ensure():
    fps = []
    try:
        for name in os.listdir(_SKILLS_DIR):
            for fn in ('skill.json', 'SKILL.md', '.enabled'):
                fp2 = os.path.join(_SKILLS_DIR, name, fn)
                if os.path.isfile(fp2):
                    fps.append((name + ':' + fn, os.path.getmtime(fp2)))
    except OSError:
        pass
    fp = tuple(fps)
    with _LOCK:
        if _CACHE['fingerprint'] != fp:
            _CACHE['skills'] = _scan()
            _CACHE['fingerprint'] = fp
    return _CACHE['skills']


def list_skills():
    return _ensure()


def get_prompt_text(sk):
    """读取技能提示词（skill.json 同目录的 prompt.md）。SKILL.md 来源自动剥 frontmatter 只留正文。"""
    pfile = sk.get('prompt')
    if not pfile:
        return ''
    path = os.path.join(_SKILLS_DIR, sk['id'], os.path.basename(str(pfile)))
    try:
        with open(path, 'r', encoding='utf-8-sig') as f:
            text = f.read()
    except OSError:
        return ''
    if os.path.basename(str(pfile)).lower() == 'skill.md':
        text = _md_parse_front(text)[1]
    return text


def match(text, limit=3, context_text=None, history_text=None, session_id=None, box_id=None):
    """技能匹配（2026-12-05 bravo·多信号路由版）：优先 skill_router 评分路由
    （触发词强度+近邻上下文+历史热度+时间衰减，详见 extensions/skill_router.py），
    路由关闭/异常/无达标技能时回退旧版触发词子串扫描（降级安全）。
    autoInject 常驻技能无条件在场并排最前。
    带session_id/box_id 调用时把命中写入会话态存储，供 agent_loop 执行闸门按会话取白名单。"""
    text = (text or '')
    skills = list_skills()
    hits = []
    try:
        from extensions import skill_router as _sr
        _r = _sr.route(text, top_k=limit, context_text=context_text, history_text=history_text)
        if _r and _r.get('ids'):
            hits = list(_r['ids'])
            try:
                _sr.record_hits(hits)  # B3：路由命中自动计数（去抖，常驻技能不计）
            except Exception:
                pass
    except Exception:
        hits = []
    if not hits:
        # 回退：旧版纯子串扫描（字典序，命中即停）
        for sid, sk in skills.items():
            if sk.get('autoInject'):
                hits.append(sid)
                continue
            for kw in (sk.get('triggers') or []):
                if kw and kw in text:
                    hits.append(sid)
                    break
            if len(hits) >= limit:
                break
    # 常驻技能兜底：路由器只按信号评分，autoInject 标志由本层保证
    for sid, sk in skills.items():
        if sk.get('autoInject') and sid not in hits:
            hits.insert(0, sid)
    hits = hits[:max(int(limit or 3), 2)]
    # 会话态写入（2026-12-05 跨会话串扰根治）：命中跟会话键走，执行闸门按会话取
    try:
        if session_id or box_id:
            from extensions.skill_router import set_session_matched as _ssm
            _ssm(hits, session_id, box_id)
    except Exception:
        pass
    return hits


def skill_index(max_desc=60, max_rows=30):
    """L1 常驻技能目录（渐进式披露第一级）：全量技能一行式索引，不含正文。
    模型看到目录后可自主 read_file 技能文件加载全文（无需等关键词命中），实现真·按需加载。
    【2026-12-06 第5组 D5 bravo】分域展示：按 domain frontmatter 字段分组
    （缺省 general），对标 Claude Code 技能目录的 namespace 分区——技能规模上量后
    模型可按业务域快速定位，而非线性扫全表。"""
    rows = []
    by_dom = {}
    dom_order = []
    for sid, sk in list_skills().items():
        desc = (sk.get('description') or '').replace('\n', ' ').strip()
        if len(desc) > max_desc:
            desc = desc[:max_desc - 1] + '…'
        trg = ('〔触发: %s〕' % '、'.join((sk.get('triggers') or [])[:3])) if sk.get('triggers') else ''
        star = '★常驻' if sk.get('autoInject') else ''
        row = '- %s(%s)%s：%s%s' % (sk.get('name') or sid, sid, star, desc, trg)
        dom = sk.get('domain') or 'general'
        if dom not in by_dom:
            by_dom[dom] = []
            dom_order.append(dom)
        by_dom[dom].append(row)
    total = 0
    for dom in dom_order:
        grp = by_dom[dom]
        rows.append('【域：%s】(%d)' % (dom, len(grp)))
        for r in grp:
            rows.append(r)
            total += 1
            if total >= max_rows:
                break
        if total >= max_rows:
            break
    return '\n'.join(rows)


def compose_prompt(text=None, extra_ids=None, include_index=True):
    """拼接技能提示词，供对话循环注入 system 消息（渐进式披露三级架构，对标 Anthropic Skills）：
    L1 = 常驻技能目录（全量一行式索引，未展开技能模型可自主 read_file 加载全文）；
    L2 = 当前请求命中技能的正文（match/路由评分选出）；
    L3 = 已注入技能的深度资料清单（references/ 等，按需 read_file）。
    include_index=False 时只回 L2+L3（前端已持有 L1 目录缓存时用，防同一条消息重复拼接）。"""
    skills = list_skills()
    ids = list(dict.fromkeys((extra_ids or []) + (match(text) if text else [])))
    parts = []
    # L1 常驻目录：排除本次已全文注入的技能，避免重复占 token
    all_rows = skill_index() if include_index else ''
    if all_rows:
        idx_lines = [ln for ln in all_rows.splitlines()
                     if not any(('(%s)' % sid) in ln for sid in ids)]
        if idx_lines:
            parts.append(
                '### 技能目录（常驻·可按需加载）\n'
                '除下方已展开的技能外，还有以下技能可用。需要时用 read_file 读取 '
                'extensions/skills/<id>/SKILL.md 加载全文（无 SKILL.md 的目录先读其中 '
                'skill.json 查看 prompt 字段指向的文件）：\n' + '\n'.join(idx_lines))
    # L2 命中正文 + L3 深度资料指引
    for sid in ids:
        sk = skills.get(sid)
        if not sk:
            continue
        body = get_prompt_text(sk)
        if body.strip():
            parts.append('### 技能：%s\n%s' % (sk.get('name', sid), body.strip()))
        res = sk.get('resources') or []
        if res:
            shown = '、'.join(res[:10]) + ('…等%d个' % len(res) if len(res) > 10 else '')
            parts.append('〔技能 %s 附深度资料，按需 read_file 加载：extensions/skills/%s/{%s}〕'
                         % (sid, sid, shown))
    return '\n\n'.join(parts)


def _send(handler, data, code=200):
    try:
        handler._send_json(data, code)
    except Exception:
        pass


def handle(handler, method, tail, body):
    action = tail[0] if tail else ''

    # 全局开关：技能总开关关闭时 match/prompt/ui 返回空（管理接口仍可用）
    from extensions import settings as _ext_settings
    _skills_off = not _ext_settings.is_enabled('skills')

    if method == 'GET' and action == 'list':
        _send(handler, {'ok': True, 'skills': [
            {'id': sid, 'name': sk.get('name'), 'description': sk.get('description', ''),
             'domain': sk.get('domain', 'general'),
             'tools': sk.get('tools', []), 'triggers': sk.get('triggers', []),
             'autoInject': bool(sk.get('autoInject')), 'source': sk.get('source', 'json')}
            for sid, sk in list_skills().items()]})
        return True

    if method == 'POST' and action == 'set_enabled':
        sid = str(body.get('id') or '')
        # 路径穿越防护：id 只能是单级目录名
        if not sid or sid != os.path.basename(sid) or sid.startswith(('_', '.')):
            _send(handler, {'ok': False, 'error': '非法技能 id: ' + sid})
            return True
        sdir = os.path.join(_SKILLS_DIR, sid)
        sp = os.path.join(sdir, 'skill.json')
        data = _read_json(sp)
        if isinstance(data, dict):
            data['enabled'] = bool(body.get('enabled'))
            with open(sp, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        else:
            # 纯 SKILL.md 技能：写 .enabled 侧车（不改动规范文件本身，保持可再分发）
            if not os.path.isfile(os.path.join(sdir, 'SKILL.md')):
                _send(handler, {'ok': False, 'error': '技能不存在: ' + sid})
                return True
            try:
                with open(os.path.join(sdir, '.enabled'), 'w', encoding='utf-8') as f:
                    json.dump({'enabled': bool(body.get('enabled'))}, f)
            except OSError as e:
                _send(handler, {'ok': False, 'error': '写启停侧车失败: %s' % e})
                return True
        _ensure()
        _send(handler, {'ok': True, 'id': sid, 'enabled': bool(body.get('enabled'))})
        return True

    if method == 'POST' and action == 'match':
        if _skills_off:
            _send(handler, {'ok': True, 'hits': []})
            return True
        _send(handler, {'ok': True, 'hits': match(body.get('text'))})
        return True

    if method == 'GET' and action == 'ui':
        # ?text=... 或 ?ids=a,b → 返回命中技能的声明式 UI 面板
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(handler.path).query)
        text = q.get('text', [''])[0]
        ids = [i for i in (q.get('ids', [''])[0] or '').split(',') if i]
        if text:
            ids = list(dict.fromkeys(ids + match(text)))
        if _skills_off:
            _send(handler, {'ok': True, 'panels': []})
            return True
        skills = list_skills()
        panels = []
        for sid in ids[:3]:
            sk = skills.get(sid)
            ui = sk.get('ui') if sk else None
            if isinstance(ui, dict):
                panels.append({'id': sid, 'name': sk.get('name', sid), 'ui': ui})
        _send(handler, {'ok': True, 'panels': panels})
        return True

    if method == 'GET' and action == 'detail':
        # ?id= → 单技能详情（含 SKILL.md 正文=实际注入文本）；禁用技能也可查（UI 回显）
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(handler.path).query)
        sid = (q.get('id', [''])[0] or '').strip()
        if not sid or sid != os.path.basename(sid) or sid.startswith(('_', '.')):
            _send(handler, {'ok': False, 'error': '非法技能 id: ' + sid})
            return True
        sdir = os.path.join(_SKILLS_DIR, sid)
        sk = list_skills().get(sid) or (_read_skill_md(sdir) if os.path.isdir(sdir) else None)
        if not sk:
            _send(handler, {'ok': False, 'error': '技能不存在: ' + sid})
            return True
        out = {'ok': True, 'skill': {'id': sid, 'name': sk.get('name'), 'description': sk.get('description', ''),
                                     'enabled': bool(sk.get('enabled')), 'tools': sk.get('tools', []),
                                     'triggers': sk.get('triggers', []), 'autoInject': bool(sk.get('autoInject')),
                                     'source': sk.get('source', 'json')}}
        md = os.path.join(sdir, 'SKILL.md')
        if os.path.isfile(md):
            try:
                with open(md, 'r', encoding='utf-8-sig') as f:
                    out['skill']['body'] = _md_parse_front(f.read())[1].strip()
            except OSError:
                pass
        else:
            body = get_prompt_text(sk).strip()
            if body:
                out['skill']['body'] = body
        _send(handler, out)
        return True

    if method == 'GET' and action == 'validate':
        # SKILL.md 体检：?id= 只查单个，否则全量。导入第三方技能前先跑一遍。
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(handler.path).query)
        only = (q.get('id', [''])[0] or '').strip()
        if only and (only != os.path.basename(only) or only.startswith(('_', '.'))):
            _send(handler, {'ok': False, 'error': '非法技能 id: ' + only})
            return True
        try:
            names = [only] if only else sorted(
                n for n in os.listdir(_SKILLS_DIR) if not n.startswith(('_', '.')))
        except OSError:
            names = []
        registered = list_skills()
        report = []
        for name in names:
            sdir = os.path.join(_SKILLS_DIR, name)
            md = os.path.join(sdir, 'SKILL.md')
            item = {'id': name, 'ok': True, 'issues': []}
            if not os.path.isfile(md):
                if os.path.isfile(os.path.join(sdir, 'skill.json')):
                    item['source'] = 'json'
                else:
                    item['ok'] = False
                    item['issues'].append('目录无 SKILL.md 也无 skill.json，无法注册为技能')
                report.append(item)
                continue
            try:
                with open(md, 'r', encoding='utf-8-sig') as f:
                    text = f.read()
            except OSError:
                text = ''
            meta, body = _md_parse_front(text)
            b = body.strip()
            if not meta:
                item['issues'].append('无 frontmatter（已退化：首#标题当name、首段当description）')
            if meta.get('_dialect'):
                item['issues'].append('使用方言字段（allowed-tools/when_to_use等），已自动归一')
            if len(b) < 30:
                item['issues'].append('正文过短（<30字），注入价值低')
            if len(b) > 200000:
                item['issues'].append('正文超长（>200KB），注入会撑爆系统提示词')
            item['source'] = 'json+md' if os.path.isfile(os.path.join(sdir, 'skill.json')) else 'SKILL.md'
            item['registered'] = name in registered
            if item['issues']:
                item['ok'] = False
            report.append(item)
        _send(handler, {'ok': True, 'report': report})
        return True

    if method == 'GET' and action == 'export':
        # ?id= → 导出标准双文件形态：skill.json 视图 + SKILL.md（无则从 skill.json 合成）
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(handler.path).query)
        sid = (q.get('id', [''])[0] or '').strip()
        if not sid or sid != os.path.basename(sid) or sid.startswith(('_', '.')):
            _send(handler, {'ok': False, 'error': '非法技能 id: ' + sid})
            return True
        sdir = os.path.join(_SKILLS_DIR, sid)
        sk = list_skills().get(sid) or (_read_skill_md(sdir) if os.path.isdir(sdir) else None)
        if not sk:
            _send(handler, {'ok': False, 'error': '技能不存在: ' + sid})
            return True
        out = {'ok': True, 'id': sid,
               'skill.json': {'id': sid, 'name': sk.get('name'), 'description': sk.get('description', ''),
                              'enabled': True, 'tools': sk.get('tools', []), 'triggers': sk.get('triggers', []),
                              'autoInject': bool(sk.get('autoInject'))}}
        md = os.path.join(sdir, 'SKILL.md')
        if os.path.isfile(md):
            try:
                with open(md, 'r', encoding='utf-8-sig') as f:
                    out['SKILL.md'] = f.read()
            except OSError:
                pass
        else:
            synthesized = _render_skill_md(sk)
            if synthesized.strip().split('---', 2)[-1].strip():
                out['SKILL.md'] = synthesized
        _send(handler, out)
        return True

    if method == 'GET' and action == 'index':
        # L1 常驻目录单独出口（渐进式披露第一级，不含正文）：供调用方自取/自检
        if _skills_off:
            _send(handler, {'ok': True, 'index': '', 'disabled': True})
            return True
        _send(handler, {'ok': True, 'index': skill_index()})
        return True

    if method == 'GET' and action == 'prompt':
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(handler.path).query)
        ids = (q.get('ids', [''])[0] or '').split(',')
        text = q.get('text', [''])[0]
        include_index = not q.get('noindex', [''])[0]
        if _skills_off:
            _send(handler, {'ok': True, 'prompt': '', 'disabled': True})
            return True
        _send(handler, {'ok': True, 'prompt': compose_prompt(text, ids, include_index=include_index)})
        return True

    # ---- 技能市场（本地索引 + 按需下载，见 market.py）----
    if action.startswith('market_'):
        from extensions import market as _market
        return _market.handle(handler, method, tail, body)

    # ---- 技能一键导入（URL/zip→六关安全管线→落盘注册，见 skill_import.py）----
    if action.startswith('import_'):
        from extensions import skill_import as _si
        return _si.handle(handler, method, tail, body)

    _send(handler, {'ok': False, 'error': 'Unknown skills action'}, 404)
    return True
