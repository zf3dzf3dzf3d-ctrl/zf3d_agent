# -*- coding: utf-8 -*-
"""idata_sources —— i数据馆·通用外部数据源注册表与只读适配器（2026-11-30 三期）

设计原则（用户令 2026-11-30）：
  1. 零硬编码：外部数据源一律登记在 JSON 注册表 private/db/idata_sources.json，
     新增/停用/删除走本模块 CLI，不再改代码：
       python tools/idata_sources.py list                 # 列出已登记数据源
       python tools/idata_sources.py discover             # 扫描本机可合并的智能体数据（只报告，不登记）
       python tools/idata_sources.py add <名> <适配器> <路径> [显示名]   # 登记新源
       python tools/idata_sources.py remove <名>          # 注销
       python tools/idata_sources.py enable/disable <名>  # 启停（停用后灌库跳过，馆内已有数据保留）
       python tools/idata_sources.py peek <名> [N]        # 预览某源前 N 条（不写馆库）
  2. 物理隔离：所有适配器对源库【只读】——sqlite 走 URI mode=ro，文件流只读，
     绝不写/移/转格式源库；"合并"= 在馆库中新增带来源标签的副本（src_db=agent:源名），
     随时可用 python tools/idata_build.py --purge-source agent:源名 整源撤出，源库毫发无损。
  3. 适配器返回统一条目：{ext_id, ts(ms), role, title, body, model, sess, sess_name}。

内置适配器（新格式=新写一个 adapt_xxx 并登记进 ADAPTERS 即扩展）：
  zcode   ~/.zcode/cli/db/db.sqlite（sqlite：message+part JSON 列）
  codex   ~/.codex/sessions/**/*.jsonl（rollout 事件流）+ 可选 logs_2.sqlite
  claude  ~/.claude/projects/**/*.jsonl（Claude Code 会话转储）
  dsh     ~/.dsh/sessions/**/*.session.v4.jsonl.zstd（zstd 压缩 jsonl）
  jsonl   通用：任意「一行一 JSON」文件/目录（text/message/content 字段自动提取）
  zf3d    朱峰本系老版本（由 idata_build.py 的 etl_memory/etl_worklog 处理，本模块只登记）
"""
import os
import re
import sys
import json
import glob
import hashlib
import sqlite3
from datetime import datetime

sys.stdout.reconfigure(encoding='utf-8')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG_PATH = os.path.join(BASE, 'private', 'db', 'idata_sources.json')
HOME = os.path.expanduser('~')


def _abs(p):
    return os.path.abspath(os.path.expanduser(p or ''))


def _md5(s):
    return hashlib.md5(s.encode('utf-8', 'replace')).hexdigest()


def _ts(v):
    """时间归一为毫秒；支持 秒/毫秒 数值与 ISO 字符串。"""
    if isinstance(v, bool):
        return 0
    if isinstance(v, (int, float)):
        v = float(v)
        if v <= 0:
            return 0
        if v < 1e12:
            v *= 1000.0
        return int(v)
    if isinstance(v, str) and v.strip():
        try:
            return int(datetime.strptime(v.strip()[:19], '%Y-%m-%dT%H:%M:%S').timestamp() * 1000)
        except Exception:
            return 0
    return 0


def _extract_text(d):
    """从任意 JSON 对象里通用提取正文文本（text/message/content/body 字段递归一层）。"""
    if isinstance(d, str):
        return d.strip()
    if not isinstance(d, dict):
        return ''
    for k in ('text', 'message', 'content', 'body'):
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
        if isinstance(v, dict):
            t = _extract_text(v)  # dsh: data.message = {role, content:[...]} 嵌套 dict
            if t:
                return t
        if isinstance(v, list):
            chunks = []
            for c in v:
                if isinstance(c, dict):
                    for kk in ('text', 'content'):
                        if isinstance(c.get(kk), str) and c[kk].strip():
                            chunks.append(c[kk])
                            break
                elif isinstance(c, str) and c.strip():
                    chunks.append(c)
            t = '\n'.join(chunks).strip()
            if t:
                return t
    return ''


def _norm_role(r):
    r = str(r or '').lower()
    if r.startswith('user') or r == 'human':
        return 'user'
    if r.startswith('assistant') or r.startswith('agent') or r.startswith('ai'):
        return 'assistant'
    if r.startswith('system'):
        return 'system'
    if r.startswith('tool'):
        return 'tool'
    return r


def _iter_jsonl(path, zstd=False):
    """逐行读 jsonl（可 zstd 解压），坏行跳过。"""
    try:
        if zstd:
            import zstandard
            with open(path, 'rb') as fh:
                dcr = zstandard.ZstdDecompressor()
                with dcr.stream_reader(fh) as sr:
                    text = sr.read().decode('utf-8', 'replace')
        else:
            with open(path, 'r', encoding='utf-8', errors='replace') as f:
                text = f.read()
    except Exception as e:
        print('  [跳过] %s: %s' % (path, str(e)[:80]))
        return
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            pass


def _glob_files(root, ext):
    if os.path.isfile(root):
        return [root]
    return glob.glob(os.path.join(root, '**', '*' + ext), recursive=True)


# ---------------- 适配器（全部只读） ----------------

def adapt_zcode(src):
    """ZCode CLI：sqlite message+part，正文在 part.data JSON（type=text/reasoning）。"""
    root = _abs(src.get('root'))
    db = root if os.path.isfile(root) else os.path.join(root, 'db.sqlite')
    if not os.path.isfile(db):
        print('  [zcode] 找不到 db.sqlite: %s' % root)
        return
    con = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
    msgs = {}
    for (mid, sid, mdata,) in con.execute('select id, session_id, data from message'):
        try:
            o = json.loads(mdata)
        except Exception:
            continue
        tm = o.get('time')
        ts = _ts(tm.get('start') if isinstance(tm, dict) else tm)
        msgs[mid] = [sid, _norm_role(o.get('role')), ts, []]
    for (mid, pdata,) in con.execute('select message_id, data from part order by time_created'):
        m = msgs.get(mid)
        if not m:
            continue
        try:
            o = json.loads(pdata)
        except Exception:
            continue
        if o.get('type') in ('text', 'reasoning'):
            txt = str(o.get('text') or '').strip()
            if txt:
                m[3].append(txt)
    con.close()
    for mid, (sid, role, ts, texts) in msgs.items():
        body = '\n'.join(texts).strip()
        if not body or role not in ('user', 'assistant'):
            continue
        yield {'ext_id': 'msg:' + mid, 'ts': ts, 'role': role,
               'title': body[:80].replace('\n', ' '), 'body': body[:200000],
               'model': '', 'sess': sid, 'sess_name': ''}


def adapt_codex(src):
    """OpenAI Codex CLI：sessions/**/*.jsonl rollout 事件流。
    正文优先取 response_item(message)；文件里没有再退回 event_msg 的 user/agent_message，
    避免同一句话两路重复入馆。"""
    root = _abs(src.get('root'))
    files = _glob_files(root, '.jsonl')
    for fp in files:
        entries = list(_iter_jsonl(fp))
        if not entries:
            continue
        sess, sess_name = '', ''
        for o in entries:
            if o.get('type') == 'session_meta':
                p = o.get('payload') or {}
                sess = str(p.get('session_id') or p.get('id') or '')
                sess_name = str(p.get('cwd') or '')
                break
        base = os.path.basename(fp)
        got = False
        for i, o in enumerate(entries):
            if o.get('type') != 'response_item':
                continue
            p = o.get('payload') or {}
            if p.get('type') != 'message':
                continue
            role = _norm_role(p.get('role'))
            if role not in ('user', 'assistant'):
                continue
            parts = p.get('content') or []
            txt = '\n'.join(c.get('text', '') for c in parts if isinstance(c, dict)).strip()
            if not txt:
                continue
            got = True
            yield {'ext_id': 'rl:%s#%d' % (base, i), 'ts': _ts(p.get('timestamp') or o.get('timestamp')),
                   'role': role, 'title': txt[:80].replace('\n', ' '), 'body': txt[:200000],
                   'model': '', 'sess': sess, 'sess_name': sess_name}
        if got:
            continue
        for i, o in enumerate(entries):
            p = o.get('payload') or {}
            pt = str(p.get('type') or '')
            if pt not in ('user_message', 'agent_message'):
                continue
            txt = str(p.get('message') or '').strip()
            if not txt:
                continue
            role = 'user' if pt == 'user_message' else 'assistant'
            yield {'ext_id': 'rl:%s#%d' % (base, i), 'ts': _ts(p.get('timestamp') or o.get('timestamp')),
                   'role': role, 'title': txt[:80].replace('\n', ' '), 'body': txt[:200000],
                   'model': '', 'sess': sess, 'sess_name': sess_name}


def adapt_claude(src):
    """Claude Code：projects/**/*.jsonl 会话转储（type=user/assistant，message.content 数组）。"""
    root = _abs(src.get('root'))
    files = _glob_files(root, '.jsonl')
    for fp in files:
        proj = os.path.basename(os.path.dirname(fp))
        sess_name = proj.replace('-', ' ')
        for o in _iter_jsonl(fp):
            if o.get('type') not in ('user', 'assistant'):
                continue
            msg = o.get('message')
            if not isinstance(msg, dict):
                continue
            txt = _extract_text(msg)
            if not txt:
                continue
            ext = str(o.get('uuid') or _md5(txt[:200]))
            yield {'ext_id': 'cl:%s#%s' % (os.path.basename(fp), ext),
                   'ts': _ts(o.get('timestamp')), 'role': _norm_role(o.get('type')),
                   'title': txt[:80].replace('\n', ' '), 'body': txt[:200000],
                   'model': str(msg.get('model') or ''), 'sess': str(o.get('sessionId') or ''),
                   'sess_name': sess_name}


def adapt_dsh(src):
    """DeepSeek dsh：sessions/**/*.session.v4.jsonl.zstd（zstd jsonl，type=user/assistant/system/message）。"""
    try:
        import zstandard  # noqa
    except ImportError:
        print('  [dsh] 需要 zstandard 库（pip install zstandard），跳过')
        return
    root = _abs(src.get('root'))
    files = _glob_files(root, '.zstd')
    tmap = {'user/message': 'user', 'assistant/message': 'assistant', 'system/message': 'system'}
    for fp in files:
        entries = list(_iter_jsonl(fp, zstd=True))
        sess, sess_name = '', ''
        for o in entries:
            if o.get('type') == 'session':
                sess = str(o.get('id') or '')
                sess_name = str(o.get('cwd') or '')
                break
        base = os.path.basename(fp)
        for o in entries:
            role = tmap.get(str(o.get('type') or ''))
            if not role:
                continue
            txt = _extract_text(o.get('data'))
            if not txt:
                continue
            yield {'ext_id': 'dsh:%s#%s' % (base, str(o.get('seq', _md5(txt[:200])))),
                   'ts': _ts(o.get('time')), 'role': role,
                   'title': txt[:80].replace('\n', ' '), 'body': txt[:200000],
                   'model': '', 'sess': sess, 'sess_name': sess_name}


def adapt_jsonl(src):
    """通用 jsonl：任意一行一 JSON（role/type + text/message/content/body）。"""
    root = _abs(src.get('root'))
    for fp in _glob_files(root, '.jsonl'):
        base = os.path.basename(fp)
        for i, o in enumerate(_iter_jsonl(fp)):
            txt = _extract_text(o)
            if not txt:
                continue
            yield {'ext_id': 'jl:%s#%d' % (base, i),
                   'ts': _ts(o.get('ts') or o.get('time') or o.get('timestamp')),
                   'role': _norm_role(o.get('role') or o.get('type')),
                   'title': txt[:80].replace('\n', ' '), 'body': txt[:200000],
                   'model': str(o.get('model') or ''), 'sess': str(o.get('session_id') or ''),
                   'sess_name': ''}


ADAPTERS = {
    'zcode': adapt_zcode,
    'codex': adapt_codex,
    'claude': adapt_claude,
    'dsh': adapt_dsh,
    'jsonl': adapt_jsonl,
}


def iter_source(src):
    """按注册项逐条产出统一条目（只读，绝不写源）；max_items 可限量。
    NOISE_PREFIXES：运行时环境注入类噪声（对检索无价值），整条跳过。"""
    adapter = ADAPTERS.get(str(src.get('adapter') or ''))
    if not adapter:
        print('  [跳过] %s: 无适配器 %s（可选：%s）' % (src.get('name'), src.get('adapter'), '/'.join(ADAPTERS)))
        return
    root = _abs(src.get('root'))
    if not os.path.exists(root):
        print('  [跳过] %s: 路径不存在 %s' % (src.get('name'), root))
        return
    cap = int(src.get('max_items') or 0)
    n = 0
    for item in adapter(src):
        bl = str(item.get('body') or '').strip().lower()
        if bl.startswith(NOISE_PREFIXES):
            continue
        item.setdefault('sess', '')
        item.setdefault('sess_name', '')
        yield item
        n += 1
        if cap and n >= cap:
            return


# ---------------- 注册表 ----------------

def load_reg():
    if not os.path.isfile(REG_PATH):
        return []
    try:
        with open(REG_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_reg(lst):
    os.makedirs(os.path.dirname(REG_PATH), exist_ok=True)
    with open(REG_PATH, 'w', encoding='utf-8') as f:
        json.dump(lst, f, ensure_ascii=False, indent=2)


def enabled_sources():
    return [s for s in load_reg() if s.get('enabled', True)]


def zf3d_versions():
    """老版本朱峰目录（adapter=zf3d 的登记源），供 idata_build 兼容既有 etag。"""
    out = []
    for s in enabled_sources():
        if s.get('adapter') == 'zf3d':
            out.append((str(s['name']), _abs(s.get('root'))))
    return out


_VERSION_RE = re.compile(r'^朱峰\w*智能体无限_([0-9][0-9.]*)$')

# 运行时环境注入类噪声：正文以此开头的条目对检索无价值，iter_source 统一跳过
NOISE_PREFIXES = ('<environment_context>', '<environment_details>', '<system_warning>',
                  'current runtime context', '<turn_context>', '<user_instructions>')


def discover():
    """扫描本机可合并的数据源（只报告不登记）。"""
    found = []
    seen_names = set()
    # 1) 朱峰本系：与当前版本同级的历史版本目录
    sib = os.path.dirname(BASE)
    try:
        for n in sorted(os.listdir(sib)):
            m = _VERSION_RE.match(n)
            fp = os.path.join(sib, n)
            if m and os.path.isdir(fp) and os.path.abspath(fp) != os.path.abspath(BASE):
                found.append({'name': m.group(1), 'adapter': 'zf3d', 'root': fp,
                              'label': '朱峰智能体 ' + m.group(1)})
                seen_names.add(m.group(1))
    except OSError:
        pass
    # 2) 第三方智能体 HOME 目录
    hints = [
        ('codex', 'OpenAI Codex CLI', os.path.join(HOME, '.codex', 'sessions')),
        ('claude', 'Claude Code', os.path.join(HOME, '.claude', 'projects')),
        ('dsh', 'DeepSeek dsh', os.path.join(HOME, '.dsh', 'sessions')),
        ('zcode', 'ZCode CLI', os.path.join(HOME, '.zcode', 'cli', 'db')),
    ]
    for name, label, root in hints:
        if name in seen_names:
            continue
        if os.path.exists(root):
            found.append({'name': name, 'adapter': name, 'root': root, 'label': label})
    return found


def ensure_registry():
    """首次运行自动播种：发现到的源全部登记并启用（用户可随时 disable/remove）。"""
    if os.path.isfile(REG_PATH):
        return False
    now = int(datetime.now().timestamp() * 1000)
    reg = []
    for d in discover():
        reg.append({'name': d['name'], 'label': d['label'], 'adapter': d['adapter'],
                    'root': d['root'], 'enabled': True, 'added_at': now})
    save_reg(reg)
    print('[idata_sources] 首次播种注册表 %d 个源 -> %s' % (len(reg), REG_PATH))
    return True


# ---------------- CLI ----------------

def _find(reg, name):
    for s in reg:
        if str(s.get('name')) == str(name):
            return s
    return None


def cli(argv):
    cmd = argv[0] if argv else 'list'
    reg = load_reg()
    if cmd == 'list':
        if not reg:
            print('（注册表为空：%s）' % REG_PATH)
        for s in reg:
            ok = '✓' if os.path.exists(_abs(s.get('root'))) else '✗路径缺失'
            print('%-12s %-8s %-8s %-40s %s' % (s.get('name'), s.get('adapter'),
                  '启用' if s.get('enabled', True) else '停用', s.get('root'), ok))
        return 0
    if cmd == 'discover':
        ds = discover()
        print('发现 %d 个可合并数据源：' % len(ds))
        for d in ds:
            print('  %-10s %-8s %s' % (d['name'], d['adapter'], d['root']))
        print('（登记：add <名> <适配器> <路径> "显示名"；灌库：python tools/idata_build.py）')
        return 0
    if cmd == 'add':
        name, adapter, root = argv[1], argv[2], argv[3]
        label = argv[4] if len(argv) > 4 else name
        if adapter not in ADAPTERS and adapter != 'zf3d':
            print('未知适配器 %s（可选：%s, zf3d）' % (adapter, '/'.join(ADAPTERS)))
            return 2
        if not os.path.exists(_abs(root)):
            print('路径不存在：%s' % root)
            return 2
        if _find(reg, name):
            print('已存在同名源 %s（先 remove 再 add）' % name)
            return 2
        reg.append({'name': name, 'label': label, 'adapter': adapter, 'root': root,
                    'enabled': True, 'added_at': int(datetime.now().timestamp() * 1000)})
        save_reg(reg)
        print('已登记 %s（%d 个源）。下次增量同步自动灌入。' % (name, len(reg)))
        return 0
    if cmd == 'remove':
        s = _find(reg, argv[1] if len(argv) > 1 else '')
        if not s:
            print('未找到该源')
            return 2
        reg.remove(s)
        save_reg(reg)
        print('已注销 %s。馆内已有副本如需清除：python tools/idata_build.py --purge-source %s'
              % (s['name'], ('agent:' + str(s['name'])) if s.get('adapter') != 'zf3d' else s['name']))
        return 0
    if cmd in ('enable', 'disable'):
        s = _find(reg, argv[1] if len(argv) > 1 else '')
        if not s:
            print('未找到该源')
            return 2
        s['enabled'] = (cmd == 'enable')
        save_reg(reg)
        print('%s -> %s' % (s['name'], '启用' if s['enabled'] else '停用'))
        return 0
    if cmd == 'peek':
        s = _find(reg, argv[1] if len(argv) > 1 else '')
        if not s:
            print('未找到该源（先 add 或 discover 后 add）')
            return 2
        limit = int(argv[2]) if len(argv) > 2 else 5
        n = 0
        for it in iter_source(s):
            print('[%s] %s | %s | %s' % (it.get('role'), datetime.fromtimestamp((it.get('ts') or 0) / 1000.0).strftime('%Y-%m-%d %H:%M') if it.get('ts') else '时间未知', (it.get('sess_name') or it.get('sess') or '-')[:40], (it.get('body') or '').replace('\n', ' ')[:120]))
            n += 1
            if n >= limit:
                break
        if n == 0:
            print('（该源没有产出条目）')
        return 0
    print('用法：list / discover / add <名> <适配器> <路径> [显示名] / remove <名> / enable|disable <名> / peek <名> [N]')
    return 2


if __name__ == '__main__':
    sys.exit(cli(sys.argv[1:]))
