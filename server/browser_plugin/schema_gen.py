#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""schema_gen —— 浏览器工具 schema 单源生成器（第9组-B1 · P0 · alpha 车道）。

问题（2026-12-06 摸底实锤）：browser_control 引擎注册表（engine.list_actions()）
与前端工具 schema 两处断层、三层版本：
  1. public/js/tools-defs-browser.js        enum 55 动作（运行时对话层真源）
  2. tools/minimal/frontend/browser_control.js enum 15 动作（老版，且 text/session 键重复）
  3. 引擎注册表 85 动作（engine.py register() + x/x2/x3/x4 扩展包挂载）

方案（对标 Claude Code skills 自动发现 / OpenAPI codegen / playwright-mcp 单源模式）：
  import 引擎注册表拿真值 → 生成 server/browser_plugin/actions_snapshot.json
  → --write 模式自动修补两份前端 enum 行 → 输出 diff 摘要（开场注入数据源）
  → CI: tests/test_browser_schema_sync.py 断言「注册表 ⊆ 前端 schema」，漂移即红。

用法：
  python server/browser_plugin/schema_gen.py            # 校验模式：打印 diff 摘要，漂移 exit 1
  python server/browser_plugin/schema_gen.py --write    # 修补模式：自动把前端 enum 补齐到注册表
"""
import json
import os
import re
import sys

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
_SERVER_DIR = os.path.dirname(_TOOLS_DIR)
_PROJECT_ROOT = os.path.dirname(_SERVER_DIR)

# 两份前端 schema（enum 真值待修补对象）
FRONTENDS = {
    'tools-defs-browser': os.path.join(_PROJECT_ROOT, 'public', 'js', 'tools-defs-browser.js'),
    'tools-minimal-frontend': os.path.join(_TOOLS_DIR, '..', '..', 'tools', 'minimal',
                                           'frontend', 'browser_control.js'),
}
# 工件路径与 bravo B2 车道对齐钉死（inj-alpha-1015 约定）：public/js/_generated/
# 单一工件双消费——前端构建期可 import，CI 门禁可读作基线；真值永远以实时
# import engine.list_actions() 为准，工件仅是生成时刻快照。
SNAPSHOT_PATH = os.path.join(_PROJECT_ROOT, 'public', 'js', '_generated', 'browser-actions.json')

# 薄壳透传动作：由 tools/minimal/backend/browser_control.py 直接处理（跟踪/截图直读/
# eval 直执行等），不经 engine.register() 进注册表，但真实可用——enum 合并时保留，
# 不视为幽灵动作。
PASSTHROUGH_ACTIONS = frozenset({
    'open', 'eval', 'file', 'scroll', 'type',
    'site_note', 'site_memory', 'track_note', 'track_save',
})


def get_registry():
    """真源：import 引擎（自动级联挂载 x/x2/x3/x4 及未来扩展包），返回排序动作全集。"""
    if _SERVER_DIR not in sys.path:
        sys.path.insert(0, _SERVER_DIR)
    from browser_plugin import engine  # noqa: E402 — __init__ 会顺带 import 全部扩展包
    return engine.list_actions()


def _get_engine_module():
    """拿引擎模块本体（读 _ACTIONS 注册表函数，供 docstring 兜底）。"""
    if _SERVER_DIR not in sys.path:
        sys.path.insert(0, _SERVER_DIR)
    from browser_plugin import engine  # noqa: E402
    return engine


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def parse_frontend_enum(path):
    """从一份前端 JS 里提取 action 的 enum 数组（单行 [...] 形态，双/单引号都兼容）。"""
    src = _read(path)
    m = re.search(r'enum\s*:\s*\[([^\]]*)\]', src) or re.search(r'"enum"\s*:\s*\[([^\]]*)\]', src)
    if not m:
        return None
    return [a.strip().strip('"\'') for a in m.group(1).split(',') if a.strip()]


def diff_summary(registry, frontends=None):
    """算出每份前端的缺失/多余动作，返回结构化 diff（开场注入摘要的数据源）。

    多余（extra）只报「真幽灵」：前端有、注册表没有、且不在透传白名单。
    synced 判定：注册表全覆盖，且多余项全为薄壳透传动作（可用能力不删）。
    """
    frontends = frontends or {}
    reg = set(registry)
    out = {}
    for name, path in FRONTENDS.items():
        got = frontends.get(name) or parse_frontend_enum(path)
        if got is None:
            out[name] = {'error': 'enum 行未找到', 'missing': sorted(reg), 'extra': []}
            continue
        got_set = set(got)
        real_extra = sorted((got_set - reg) - PASSTHROUGH_ACTIONS)
        kept_pass = sorted(got_set & PASSTHROUGH_ACTIONS)
        missing_pass = sorted(PASSTHROUGH_ACTIONS - got_set)  # 透传不全=能力缺失，也判漂移
        out[name] = {
            'count': len(got),
            'missing': sorted(reg - got_set),   # 注册表有、前端没有 → 模型不知道的能力
            'missing_pass': missing_pass,       # 后端薄壳支持但前端没列的透传动作
            'extra': real_extra,                # 真幽灵动作（调用必失败）
            'passthrough': kept_pass,           # 薄壳透传动作（正常保留）
            'dups': sorted({a for a in got if got.count(a) > 1}),
            'synced': reg <= got_set and not real_extra and not missing_pass,
        }
    return out


def render_summary_line(name, d):
    if 'error' in d:
        return '  %s: [错误] %s' % (name, d['error'])
    flag = '✓ 同步' if d['synced'] else '✗ 漂移'
    parts = ['  %s: %s (enum %d 动作)' % (name, flag, d['count'])]
    if d['missing']:
        parts.append('    缺失 %d 个: %s' % (len(d['missing']), ' '.join(d['missing'])))
    if d.get('missing_pass'):
        parts.append('    透传缺失 %d 个: %s' % (len(d['missing_pass']), ' '.join(d['missing_pass'])))
    if d['extra']:
        parts.append('    幽灵 %d 个(前端有注册表无): %s' % (len(d['extra']), ' '.join(d['extra'])))
    if d['dups']:
        parts.append('    重复: %s' % ' '.join(d['dups']))
    return '\n'.join(parts)


def build_snapshot(registry, diffs):
    """工件字段与 bravo B2 车道约定钉死（inj-alpha-1015）：{actions, generated_at, source, total}。"""
    import time
    return {
        'actions': list(registry),
        'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'source': 'server/browser_plugin/schema_gen.py -> engine.list_actions()',
        'total': len(registry),
    }


# 39 个新入注册表动作的中文释义（来源：引擎 _ACTION_DOCS + 注册函数 docstring/源码，
# 2026-12-06 alpha 逐个提取）。enum 补齐时同步追加进运行时描述，防「enum 有、描述无」。
ACTION_DOCS_39 = {
    'auto_relogin': '当前页疑似登录页时，从密码库取该站账号自动填表登录',
    'bookmarks_add': '添加书签（url 必填）',
    'bookmarks_del': '删除书签（按 url）',
    'bookmarks_import_chrome': '从本机 Chrome/Edge/Brave 收藏导入全部书签',
    'bookmarks_list': '列出全部书签',
    'console': '读取页面控制台/错误日志（F12 Console）；level=error 只看错误，clear=true 读后清空',
    'credentials_delete': '删除凭据表中指定 key 的登录态',
    'credentials_list': '列出凭据表全部登录态条目',
    'credentials_query': '查询某域名全部历史登录态（含其他工作台，供打开网站前提示/借用）',
    'credentials_restore': '把凭据表中该域登录态恢复到当前会话并刷新生效',
    'credentials_save': '把当前页所在域登录态（cookies+localStorage）存入凭据表',
    'download_list': '下载记录清单（limit=条数）',
    'drag': '真实鼠标拖拽（trusted 事件）：selector/ref 定位，distance=水平拖动像素',
    'evaluate': '在页面执行 JS 表达式并返回结果（expr 参数）',
    'human_status': '查询人是否在操作（10 秒内静默视为放手），非阻塞建议',
    'kill_session': '强杀指定浏览器会话（释放 profile 锁）',
    'net_dump': '读取最近网络响应（F12 Network）；keyword 过滤，body_index 回查响应体',
    'net_wait': '等待网络响应出现（提交后等结果接口）；keyword 必填，timeout 秒',
    'ocr': '识图验证码：selector/ref 页面内元素或 path 本地图片',
    'profile_mode_delete': '删除登录态档案',
    'profile_mode_list': '列出全部登录态档案',
    'profile_mode_restore': '还原登录态档案到 profile（建议先 close 再还原）',
    'profile_mode_save': '把当前 profile 整体打包为登录态档案（含缓存/IndexedDB）',
    'record_video': '录制页面操作为视频文件',
    'resize': '调整视口到画布浏览器节点显示区真实像素',
    'scrollinfo': '查询页面滚动位置/文档尺寸信息',
    'scrollto': '滚动到指定位置或元素',
    'settings_get': '读取浏览器引擎设置',
    'settings_set': '修改浏览器引擎设置（settings 键值对）',
    'shot_element': '元素级截图（验证码等小元素；ocr=true 顺带识别文本）',
    'shot_jpeg': '轻量 JPEG 帧截图（体积小、快，前端推帧用）',
    'solve_captcha': '组合动作：截图→OCR 识别→自动填入验证码',
    'status': '查询会话状态（轻量不排队，同会话直读防自锁）',
    'stream_poll': '画布实时流轮询：驱动一次 pump 并返回流帧签名',
    'stream_start': '启动 CDP screencast（画面变化主动推帧）',
    'stream_stop': '停止 CDP screencast 推流',
    'touch_human': '人机协作：前端在人操作时调用，刷新「人正在操作」时间戳',
    'upload_file': '向页面 file input 上传本地文件（path 必填）',
    'viewsource': '查看源代码：mode=raw 服务器原始 HTML / mode=dom 渲染后 DOM',
}

# 历史 enum 动作但描述未做「动作=」形态化释义的补录（2026-12-06 CI 首跑抓出）
ACTION_DOCS_BASE = {
    'forward': '浏览器前进（配合 back 后退）',
    'key': '按键（Enter/Escape/Tab 等，key=键名）',
    'reload': '刷新当前页面',
    'wheel': '滚轮滚动（y=正数向下/负数向上，像素）',
    'track_note': '浏览器跟踪记录加备注（text=内容，session=跟踪名）',
    'track_save': '保存浏览器跟踪快照（session=跟踪名，默认 default）',
}


def _all_action_docs():
    docs = dict(ACTION_DOCS_BASE)
    docs.update(ACTION_DOCS_39)
    return docs


def append_missing_docs(path, registry):
    """往 tools-defs-browser.js 的 action.description 追加缺失动作的「动作=释义」段。

    只处理 enum 行之后的第一个 description（即 action 参数描述）。
    幂等：已有「动作=」释义的动作跳过。返回是否发生了追加。
    """
    src = _read(path)
    m_enum = re.search(r'"enum"\s*:\s*\[[^\]]*\]', src)
    if not m_enum:
        return False
    tail = src[m_enum.end():]
    m_desc = re.search(r'"description"\s*:\s*"([^"]*)"', tail)
    if not m_desc:
        return False
    desc = m_desc.group(1)
    all_docs = _all_action_docs()
    # 遍历对象=注册表∪透传（enum 实际全集）：透传动作 track_note/track_save 也要有释义
    universe = sorted(set(registry) | PASSTHROUGH_ACTIONS)
    # docstring 自动兜底：字典没跟上的新动作，从注册函数 __doc__ 首行取释义
    # （B1 单源精神：新动作注册即自带文档，生成器永不因字典滞后而漏释义）
    reg_fns = getattr(_get_engine_module(), '_ACTIONS', {})
    for a in universe:
        if a in all_docs or a not in reg_fns:
            continue
        doc = (getattr(reg_fns[a], '__doc__', '') or '').strip().splitlines()
        if doc:
            line = doc[0].strip()
            all_docs[a] = (line[:100] + '…') if len(line) > 100 else line
    missing = [a for a in universe
               if ('%s=' % a) not in desc and a in all_docs]
    if not missing:
        return False
    add = '；'.join('%s=%s' % (a, all_docs[a]) for a in missing)
    new_desc = desc + '；' + add
    new_tail = tail[:m_desc.start(1)] + new_desc + tail[m_desc.end(1):]
    _atomic_write(path, src[:m_enum.end()] + new_tail)
    return True


def write_frontend_enum(path, registry):
    """把一份前端 JS 的 enum 行合并修补为「注册表全集 ∪ 已有透传动作」。

    策略：注册表动作在前（sorted），透传保留动作排后——保证注册表⊆enum 的
    CI 断言成立，同时不删除薄壳透传能力。保持原缩进与引号风格。
    """
    src = _read(path)
    got = parse_frontend_enum(path) or []
    # 合并策略：注册表全集 + 全量透传白名单（后端薄壳 browser_control.py 统一支持
    # 这 9 个透传动作，两份前端 enum 统一 95——不让老版用户丢 track/site_note 能力）
    merged = sorted(set(registry)) + sorted(PASSTHROUGH_ACTIONS - set(registry))
    items = ', '.join('"%s"' % a for a in merged)
    write_n = len(merged)
    # 形态1：JSON 风格 "enum": [...]（tools-defs-browser.js）
    new_src, n1 = re.subn(r'"enum"\s*:\s*\[[^\]]*\]', '"enum": [%s]' % items, src, count=1)
    if n1:
        _atomic_write(path, new_src)
        return 'json-style', write_n
    # 形态2：JS 风格 enum: [...]（tools/minimal/frontend/browser_control.js）
    new_src, n2 = re.subn(r'enum\s*:\s*\[[^\]]*\]', 'enum: [%s]' % items, src, count=1)
    if n2:
        _atomic_write(path, new_src)
        return 'js-style', write_n
    raise RuntimeError('enum 行未找到: %s' % path)


def _atomic_write(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(data)
    os.replace(tmp, path)


def main(argv):
    write_mode = '--write' in argv
    summary_mode = '--summary' in argv
    registry = get_registry()
    diffs = diff_summary(registry)

    # 开场注入模式：机器可读 JSON 摘要（会话开场注入「schema diff 摘要」的数据源，
    # 模型第一轮即知最新能力全集；全部同步时输出极简一行，零 token 浪费）
    if summary_mode:
        print(json.dumps({
            'total': len(registry),
            'drift': {n: {'missing': d.get('missing', []), 'extra': d.get('extra', []),
                          'dups': d.get('dups', [])}
                      for n, d in diffs.items() if not d.get('synced')},
            'synced': all(d.get('synced') for d in diffs.values()),
        }, ensure_ascii=False))
        return 0

    print('引擎注册表真值: %d 动作 (engine.list_actions())' % len(registry))
    for name, d in diffs.items():
        print(render_summary_line(name, d))

    # 快照：仅注册表变化时落盘（snapshot 与注册表恒等，CI 据此红绿灯）
    snap = build_snapshot(registry, diffs)
    old = None
    if os.path.exists(SNAPSHOT_PATH):
        try:
            old = json.load(open(SNAPSHOT_PATH, encoding='utf-8'))
        except (json.JSONDecodeError, OSError):
            old = None
    if old is None or old.get('actions') != snap['actions']:
        _atomic_write(SNAPSHOT_PATH, json.dumps(snap, ensure_ascii=False, indent=1))
        print('快照已更新: %s (%d 动作)' % (os.path.relpath(SNAPSHOT_PATH, _PROJECT_ROOT), len(registry)))
    else:
        print('快照无变化: %s' % os.path.relpath(SNAPSHOT_PATH, _PROJECT_ROOT))

    if write_mode:
        for name, path in FRONTENDS.items():
            d = diffs[name]
            if d.get('missing') or d.get('extra') or d.get('dups') or d.get('missing_pass'):
                style, write_n = write_frontend_enum(path, registry)
                print('已修补 %s (%s) → enum=%d 动作（注册表 %d + 透传保留）' % (
                    os.path.relpath(path, _PROJECT_ROOT), style, write_n, len(registry)))
            else:
                print('%s 已同步，跳过' % name)
        # 描述补齐：注册表新动作的「动作=释义」追加进运行时描述（防 enum 有、描述无）
        doc_path = FRONTENDS['tools-defs-browser']
        if append_missing_docs(doc_path, registry):
            print('已追加动作释义 → %s' % os.path.relpath(doc_path, _PROJECT_ROOT))
        else:
            print('动作释义已齐全，跳过追加')
        # 修补后复验
        diffs2 = diff_summary(registry)
        drift = [n for n, d in diffs2.items() if not d.get('synced')]
        print('复验: %s' % ('全部同步 ✓' if not drift else '仍有漂移 %s' % drift))
        return 0 if not drift else 1

    drift = [n for n, d in diffs.items() if not d.get('synced')]
    return 1 if drift else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
