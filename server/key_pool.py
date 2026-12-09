# -*- coding: utf-8 -*-
"""key_pool：辅助模型池韧性层（课题池「辅助模型池韧性」课题A，charlie 2026-11-29）。

【课题出处】课题池·调查/hermes-agent对比-Top5-3：key轮换/限速退避/健康检查。
用户 2026-11-29 拍板认领，charlie 施工。

【设计】
- 每条线路（keyid=模型名，与 api_keys.json 口径一致）可挂多把 key：api_keys.json
  中同名多条时按序成池（现网一模型一 key 时池=1 把，行为退化为现状，零破坏）。
- 调用方（mixin_proxy._resolve_auth / _urlopen_retry）在拿到 401/403/429/5xx 后调
  report_result(keyid, key, ok=False, status=...) 标记坏/限速；下次取 key 时
  pick_key(keyid) 自动跳过冷却中的 key，实现「轮换+退避」。
- 健康检查：pick_key 时惰性统计（成功刷新健康分，失败降分+冷却退避），无需后台线程。
  冷却曲线：429 按 Retry-After 或默认 30s 起，连翻倍到上限 600s；401/403 冷却更久
  （默认 900s，视为 key 失效），不删 key 只冷却——恢复后自动回归池中。

【边界与安全】
- 只读 api_keys.json / models.json 现有键名，不新增存储文件；池状态纯内存
  （进程重启即清零，安全默认）。
- 不碰密钥明文的日志输出：全链路只记 keyid+尾号4位。
- 线程安全：模块级 _lock 短持（对齐 chat_gate 惯例），锁内无 IO。

【锁审计（纪律五.4）】
- 本文件只引入 _lock 一把锁；所有公开函数短持、锁内无 IO、无函数调用，
  不与 config._db_lock / collab_channel._lock 嵌套（调用方均锁外调用本模块）。
"""

import json
import os
import threading
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API_KEYS_FILE = os.path.join(BASE_DIR, 'private', 'api_keys.json')

# 退避参数（环境变量可覆盖，便于测试）
COOLDOWN_429_BASE = float(os.environ.get('KEY_POOL_429_BASE', 30))      # 429 首次冷却
COOLDOWN_5XX_BASE = float(os.environ.get('KEY_POOL_5XX_BASE', 10))      # 5xx 首次冷却
COOLDOWN_AUTH = float(os.environ.get('KEY_POOL_AUTH_COOLDOWN', 900))    # 401/403 冷却
COOLDOWN_MAX = float(os.environ.get('KEY_POOL_COOLDOWN_MAX', 600))      # 429/5xx 冷却上限

_lock = threading.Lock()
# 池状态：{keyid: [ {key_tail, ok_count, fail_count, cooldown_until, last_fail_ts, last_status} ]}
_pool = {}
# 请求级游标：同一 keyid 连续取 key 时轮换指针（round-robin 起点）
_cursor = {}
# 最近一次实际发出的 key（_kp_mark 兜底用；anthropic 适配器可能把 Authorization 换成 x-api-key）
_last_pick = {}


def _tail(k):
    s = str(k or '')
    return s[-4:] if len(s) >= 4 else ('****' if s else '')


def _load_keys_map():
    """读 api_keys.json（{name: key}）；兼容值为 list 的多 key 写法（[k1,k2,...]）。
    【2026-11-29 vault 修复】兼容新加密格式 {'_meta':..., 'keys': {name: 'dpapi:...'}}：
    解包后经 secure_store.decrypt_value 解密（明文原样返回），此前直读导致
    pool_for() 在加密文件上恒返回 []（密钥池韧性静默失效实锤）。
    只读不写，读失败返回 {}（调用方兜底走原链路）。"""
    try:
        with open(API_KEYS_FILE, 'r', encoding='utf-8-sig') as f:
            raw = json.load(f)
    except Exception:
        return {}
    if isinstance(raw, dict) and isinstance(raw.get('keys'), dict):
        raw = raw['keys']  # 新格式解包（旧明文扁平格式天然兼容）
    out = {}
    if not isinstance(raw, dict):
        return out
    _dv = None
    # 【fix3#131 2026-12-05】原 _dv_hint 死变量删除（fix2#209 只赋值从未被读取，
    # 「透出」从未落地）。import 失败改由下方解密段 else 分支（密文不入池）+ 日志告警承接。
    try:
        import sys as _sys  # 文件头未导入 sys，局部导入（此前 NameError 被吞导致解密静默跳过）
        _sv = os.path.dirname(os.path.abspath(__file__))
        if _sv not in _sys.path:
            _sys.path.insert(0, _sv)
        from secure_store import decrypt_value as _dv  # 明文 key 原样返回，dpapi 密文解密
    except Exception:
        _dv = None
    for name, val in raw.items():
        name = str(name or '').strip()
        if not name:
            continue
        if isinstance(val, list):
            ks = [str(v).strip() for v in val if str(v or '').strip()]
            if ks:
                out[name] = ks
        elif isinstance(val, dict):
            # 兼容 {keys:[...]} / {key:'...'} 结构
            ks = [str(v).strip() for v in (val.get('keys') or []) if str(v or '').strip()]
            k1 = str(val.get('key') or '').strip()
            if ks:
                out[name] = ks
            elif k1:
                out[name] = [k1]
        else:
            s = str(val or '').strip()
            if s:
                out[name] = [s]
    # 【fix3#131 2026-12-05】逐把 try/except：一把坏密文不再毒穿整个池
    # （原列表推导任一 _dv 异常即炸穿 _load_keys_map → 外层 except 捕获返回 {}
    # → 全池消失）。单把解密失败只丢该把；某 keyid 全失败不入池（防 'dpapi:xxx'
    # 脏数据入池被当明文 key 发上游）；失败经 util_log warning 留痕（≤5 条）。
    if _dv is not None:
        _bad = []
        for _k, _v in list(out.items()):
            _oks = []
            for _x in _v:
                try:
                    _dec = _dv(_x)
                    if _dec:  # DPAPI 解密失败可能返回空串而非抛异常——空结果同弃
                        _oks.append(_dec)
                    else:
                        _bad.append('%s[tail=%s]: decrypt returned empty' % (_k, _tail(_x)))
                except Exception as _e:
                    _bad.append('%s[tail=%s]: %s' % (_k, _tail(_x), _e))
            if _oks:
                out[_k] = _oks
            else:
                out.pop(_k, None)
        if _bad:
            try:
                from util_log import get_logger as _gl
                _gl('key_pool').warning('decrypt_value failed %d key(s), dropped: %s',
                                        len(_bad), '; '.join(_bad[:5]))
            except Exception:
                pass
    else:
        # decrypt_value 导入失败（secure_store 缺失/环境损坏）：密文项不入池、
        # 明文项原样保留（dpapi: 前缀值静默剔除，不再当假 key 发上游）。
        for _k, _v in list(out.items()):
            _plain = [x for x in _v if not str(x).startswith('dpapi:')]
            if _plain:
                out[_k] = _plain
            else:
                out.pop(_k, None)
    return out


def pool_for(keyid):
    """返回 keyid 的 key 列表（实时读盘，多把 key 同名成池）；无则 []。"""
    ks = _load_keys_map().get(str(keyid or '').strip(), [])
    return list(ks)


def _entry(keyid, key):
    lst = _pool.setdefault(keyid, [])
    tail = _tail(key)
    for e in lst:
        if e.get('key_tail') == tail:
            return e
    e = {'key_tail': tail, 'ok': 0, 'fail': 0, 'cooldown_until': 0.0,
         'last_fail_ts': 0.0, 'last_status': 0}
    lst.append(e)
    return e


def pick_key(keyid, exclude_tails=()):
    """从池中挑一把健康 key（round-robin 起点 + 跳过冷却中的）。
    exclude_tails：本轮转发已试过失败的尾号，轮换时跳过。
    返回 key 明文或 ''（池空/全冷却）。"""
    ks = pool_for(keyid)
    if not ks:
        return ''
    now = time.time()
    with _lock:
        start = _cursor.get(keyid, 0)
        n = len(ks)
        picked = ''
        first_ok_cool = 0.0   # 全冷却时选剩余冷却最短的一把（软降级，避免完全饿死）
        first_ok_cool_key = ''
        for i in range(n):
            idx = (start + i) % n
            k = ks[idx]
            e = _entry(keyid, k)
            if e['key_tail'] in set(exclude_tails or ()):
                continue
            if e['cooldown_until'] <= now:
                picked = k
                _cursor[keyid] = (idx + 1) % n
                break
            if first_ok_cool == 0.0 or e['cooldown_until'] < first_ok_cool:
                first_ok_cool = e['cooldown_until']
                first_ok_cool_key = k
        if not picked and first_ok_cool_key:
            # 全冷却软降级：给最短冷却的那把一个机会（宁可试一次也不空手）
            picked = first_ok_cool_key
            _cursor[keyid] = (ks.index(first_ok_cool_key) + 1) % n
        if picked:
            _last_pick[keyid] = picked   # _kp_mark 兜底用（anthropic 路径 Authorization 被换头）
            # 【fix2#131 2026-12-04】明文驻留窗口收敛：result 回填后由 report_result 清除
        return picked


def report_result(keyid, key, ok, status=0, retry_after=0.0):
    """转发层回填结果：ok=True 清冷却+健康分+1；False 按 status 冷却退避。
    retry_after：429 时上游 Retry-After 秒数（>0 优先于默认曲线）。"""
    keyid = str(keyid or '').strip()
    if not keyid or not key:
        return
    now = time.time()
    with _lock:
        # 【fix2#131 2026-12-04】_last_pick 明文 key 生命周期收口：回填即清，
        # 不再驻留（兜底窗口=pick 到 report 之间，过后明文不落内存）
        _last_pick.pop(keyid, None)
        e = _entry(keyid, key)
        if ok:
            e['ok'] += 1
            e['cooldown_until'] = 0.0
            e['last_status'] = 0
            return
        e['fail'] += 1
        e['last_fail_ts'] = now
        e['last_status'] = int(status or 0)
        base = COOLDOWN_429_BASE
        if int(status or 0) == 429:
            base = float(retry_after) if retry_after and retry_after > 0 else COOLDOWN_429_BASE
        elif 500 <= int(status or 0) < 600:
            base = COOLDOWN_5XX_BASE
        elif int(status or 0) in (401, 403):
            base = COOLDOWN_AUTH
        else:
            base = min(base, COOLDOWN_5XX_BASE)
        # 连续失败指数退避（按 fail 计数翻倍，封顶 COOLDOWN_MAX）
        fails = e['fail'] - e['ok']
        if fails < 1:
            fails = 1
        cd = min(COOLDOWN_MAX, base * (2 ** min(fails - 1, 5)))
        e['cooldown_until'] = now + cd


def health(keyid=None):
    """健康快照（管理面板/巡检只读用）：只出尾号与计数，不出明文。"""
    ids = [str(keyid or '').strip()] if keyid else list(_pool.keys())
    out = {}
    now = time.time()
    with _lock:
        for kid in ids:
            rows = []
            for e in _pool.get(kid, []):
                rows.append({k: e[k] for k in
                             ('key_tail', 'ok', 'fail', 'cooldown_until', 'last_status')})
                rows[-1]['cooling'] = e['cooldown_until'] > now
            if rows:
                out[kid] = rows
    return out


# ---------------------------------------------------------------------------
# 接线层（mixin_proxy / mixin_proxy_stream 调用，charlie 2026-11-29 课题A）
# ---------------------------------------------------------------------------

def model_host(model, target_url):
    """池主键 =「模型名|主机名」：同一模型多线路各自成池，互不串扰。"""
    host = ''
    try:
        import urllib.parse as _up
        host = (_up.urlparse(str(target_url or '')).hostname or '').lower()
    except Exception:
        host = ''
    return '%s|%s' % (str(model or '').strip(), host)


def pick_for_request(keyid):
    """选池：只对真实多 key 线路启用轮换（单 key 线路返回 ''，走原链路零打扰）。"""
    try:
        ks = pool_for(keyid)
        return keyid if len(ks) > 1 else ''
    except Exception:
        return ''


def _kp_mark(resp_status, key_hint='', keyid=''):
    """转发层结果回填（成功200/失败4xx5xx 各一处调用）：异常全吞零打扰。
    key_hint=当前 Authorization 尾号4；keyid=本次 pick_for_request 返回值。"""
    try:
        if not keyid:
            return
        st = int(resp_status or 0)
        key = ''
        if key_hint:
            for k in pool_for(keyid):
                if _tail(k) == str(key_hint):
                    key = k
                    break
        if not key:
            with _lock:
                key = _last_pick.get(keyid, '')
        if not key:
            return
        if st == 200:
            report_result(keyid, key, True)
        elif st >= 400:
            ra = 0.0
            if st == 429:
                try:
                    ra = float(_LAST_RA.get('val') or 0)
                except Exception:
                    ra = 0.0
            report_result(keyid, key, False, status=st, retry_after=ra)
    except Exception:
        pass


_LAST_RA = {'val': 0.0}   # Retry-After 透传（mixin_proxy/pool_worker 捕获 429 处暂存，_kp_mark 消费）


def mark_retry_after(seconds):
    """【fix2#208 2026-12-04 charlie】上游 429 Retry-After 暂存原语：原 _LAST_RA 全库
    零写入点（死原语），429 回填 retry_after 恒 0 → 冷却曲线永远走默认 30s。
    转发层捕获 429 时调用本函数透传真实 Retry-After（秒）。异常全吞零打扰。"""
    try:
        v = float(seconds or 0)
        if v > 0:
            _LAST_RA['val'] = min(v, 600.0)  # 对齐冷却上限
    except (TypeError, ValueError):
        pass
