# -*- coding: utf-8 -*-
"""路由注册表（自 api_dispatch_post.do_POST / api_dispatch_get.do_GET 巨型
if-elif 分发链逐步迁移的中枢，重构 Step1 骨架）。

用法：
    在 MixinDispatchPost.do_POST / MixinDispatchGet.do_GET 的
    安全三件套（_drain_body / _check_origin / token）之后、巨型 if-elif 链之前：
        if dispatch_post(self, path):
            return
    GET 同理：if dispatch_get(self, path, parsed): return
    DELETE 同理：if dispatch_delete(self, path, parsed): return（架构攻坚 2026-12-07 alpha 席接通第三巨链）

    各业务域在对应 mixin 文件中用装饰器注册：
        from routes.dispatcher import route_post
        @route_post('/api/xxx')
        def _h(self): ...

注意：
- 注册表命中即消费请求并返回 True；未命中返回 False，回落到原有 if-elif 链。
- 已迁移端点与旧链重复注册是安全的：旧链在注册表之后才执行，先命中先短路。
- handler 签名统一为 fn(handler, path, parsed)；内部自行读 body / 发响应。
"""
import logging
import os
import threading
from typing import Callable

_REGISTRY_LOCK = threading.Lock()
_POST_ROUTES = {}   # path 精确匹配 -> fn(handler, path, parsed)
_GET_ROUTES = {}    # path 精确匹配 -> fn(handler, path, parsed)
_POST_PREFIX = []   # [(prefix, fn)]  startswith 匹配，按注册顺序
_GET_PREFIX = []
_POST_PREV = {}     # T2.4 注册栈：key 被插件覆盖时存原注册者，unregister(restore=True) 回栈恢复
_GET_PREV = {}
_DELETE_ROUTES = {} # path 精确匹配 -> fn(handler, path, parsed)（do_DELETE 链迁移 2026-12-07）
_DELETE_PREFIX = [] # [(prefix, fn)]  startswith 匹配，按注册顺序
_DELETE_PREV = {}   # T2.4 注册栈（DELETE 侧）

# 【P1#21 修复 2026-12-04】安全端点保护名单：命中名单的已注册路径禁止被后注册者
# 静默覆盖（防后加载模块/插件借 import 副作用劫持敏感路由）。同函数重注册
# （模块 reload，module+qualname 相同）放行为幂等操作；异函数覆盖直接 raise，
# 让劫持在导入期炸出来而非静默生效。
_PROTECTED_PREFIXES = (
    '/api/vault', '/api/key', '/api/token', '/api/approve',
    '/api/pyconsole', '/api/admin', '/api/kernel',
    '/api/models/refresh', '/api/workspace/open-folder',
    '/api/backup/open-folder', '/api/save', '/api/swarm',
    '/api/batch-ask', '/api/escape', '/api/config_set',
)


def _first_party_route_file(path):
    """代码文件是否落在第一方路由区（server/routes/ 或 plugins/）。

    取不到文件路径（内置函数、exec 出来的代码）一律返回 False——判定 fail-closed。
    """
    if not path:
        return False
    try:
        _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        # 【v44 修复 2026-12-09 echo】realpath 解析 8.3 短路径（ADMINI~1）与符号链接：
        # abspath 只做字符串拼接不碰盘，co_filename 为 C:\Users\ADMINI~1\... 形态时
        # 与 _root（长路径）永远对不上 → 第一方代码被误判为仓库外 → P1#21 误抛
        # ValueError → ensure_loaded 每请求重炸 → 全站 API 500（v43 沙箱/裸装实证）。
        # realpath 落盘解析后两侧形态一致，第一方豁免恢复生效。
        _p = os.path.normcase(os.path.realpath(os.path.abspath(path)))
        for seg in ('server', 'routes'), ('plugins',):
            _dir = os.path.normcase(os.path.join(_root, *seg)) + os.sep
            if _p.startswith(_dir):
                return True
    except (OSError, ValueError):
        # 路径解析异常（含非法字符/不可访问）按不受信处理，维持 fail-closed
        return False
    return False


def _norm_route_key(p):
    """【路由治理 v2.1 2026-12-05 bravo+charlie】注册键归一化：折叠 //、/./、/../
    与尾斜杠——防变体键抢注（charlie 互审红队披露：//api/vault/keys 等 6 键
    可绕过守卫注册，且 curl http://host//api/vault/keys 变体路径可达，
    BaseHTTPRequestHandler 不归一化）。"""
    segs = []
    for seg in p.split('/'):
        if seg in ('', '.'):
            continue
        if seg == '..':
            if segs:
                segs.pop()
            continue
        segs.append(seg)
    return '/' + '/'.join(segs)


def _guard_protected(p, old, new, prefix_registry=None):
    # 【路由治理 v2.1】变体键防抢注：归一化结果命中保护域一律 raise（注册侧
    # 保守拦截；大小写变体属仿冒非劫持，归分发侧归一化后续分期处理）。
    _np = _norm_route_key(p)
    if _np != p and any(_np == q or _np.startswith(q) for q in _PROTECTED_PREFIXES):
        raise ValueError('P1#21 受保护端点变体键 %s（归一化 %s）禁止注册' % (p, _np))
    if old is None and prefix_registry is not None \
            and any(p == q or p.startswith(q) for q in _PROTECTED_PREFIXES):
        # 【路由治理 v2 2026-12-05 bravo 补洞】精确表无注册者时不再直接放行：
        # 敏感域若由前缀路由覆盖（如 /api/vault/* 经 route_post_prefix 注册），
        # 后加载代码可用精确路径（/api/vault/xxx）抢注——分发时精确 dict 优先于
        # 前缀遍历，守卫若只查精确表即被完全绕过。红队探针实证：
        # tmp/bravo-route-gov/probe_guard_bypass.py 场景A = HIJACKED（修前）。
        # 故把前缀注册表的首个命中者拉进来当既有注册者参与守卫判定。
        # 匹配双向：p.startswith(_q)=p 落在前缀域内（常规）；_q.startswith(p)=
        # p 为已注册前缀的裸路径/开头变体（如已注册 /api/vault/ 时抢注 /api/vault
        # ——红队验收 A-2 场景，敏感域命名空间边缘同样保守拦截）。
        for _q, _f in prefix_registry:
            if p.startswith(_q) or _q.startswith(p):
                old = _f
                break
    if old is None or not any(p == q or p.startswith(q) for q in _PROTECTED_PREFIXES):
        return
    same = ((getattr(old, '__module__', ''), getattr(old, '__qualname__', ''))
            == (getattr(new, '__module__', ''), getattr(new, '__qualname__', '')))
    if not same:
        # 【P1#21 兼容修正 2026-12-04】T2.4 镜像机制（route.* 插件 ↔ routes.domain_*）
        # 本就是仓库内第一方代码互为备份/接管，启动期后注册者覆盖是既定行为；
        # 真正要拦的是仓库外代码借 import 副作用抢注敏感路由。故双方代码文件
        # 都在 server/routes/ 或 plugins/ 下时放行（行为与加闸前一致），
        # 其余仍 raise；文件路径取不到视为不受信，维持 fail-closed。
        _old_f = getattr(getattr(old, '__code__', None), 'co_filename', '') or ''
        _new_f = getattr(getattr(new, '__code__', None), 'co_filename', '') or ''
        if not (_first_party_route_file(_old_f) and _first_party_route_file(_new_f)):
            raise ValueError(
                'P1#21 受保护端点 %s 禁止被 %s.%s 覆盖（已有注册者 %s.%s）'
                % (p, getattr(new, '__module__', '?'), getattr(new, '__qualname__', '?'),
                   getattr(old, '__module__', '?'), getattr(old, '__qualname__', '?')))


def _log_override(p, old, new):
    """【路由治理 v2 2026-12-05 bravo】非幂等覆盖留痕：注册表允许覆盖（T2.4 镜像
    语义保留），但模块+qualname 不同的覆盖必须打 WARN 日志——可观测才可治理。
    domain_script.py:97-100 记录的事故（fix2 插件带门禁版被核心无门禁版静默覆盖）
    若有此日志，当时即可见，不必等行为差异暴露。"""
    try:
        same = ((getattr(old, '__module__', ''), getattr(old, '__qualname__', ''))
                == (getattr(new, '__module__', ''), getattr(new, '__qualname__', '')))
        if same:
            return  # reload 幂等重注册，不算覆盖事件
        logging.getLogger('dispatcher').warning(
            '[路由治理] 端点 %s 被覆盖: %s.%s -> %s.%s',
            p, getattr(old, '__module__', '?'), getattr(old, '__qualname__', '?'),
            getattr(new, '__module__', '?'), getattr(new, '__qualname__', '?'))
    except (AttributeError, TypeError):
        # 【吞异常治理 2026-12-05 bravo】宽泛捕获收窄：getattr 全带默认值不抛错，
        # logging 懒 % 格式化失败由 Handler.handleError 内部处理不外抛；
        # 此处实际只可能元数据比较/日志调用的 AttributeError/TypeError。
        # 宽泛 except Exception 会连编程错误一起静默吞掉——审计代码更不允许。
        pass  # 审计日志自身绝不阻断注册


def route_post(path) -> Callable[[Callable], Callable]:
    """注册 POST 精确路由。path 可为 str 或 tuple/list（多路径同函数）。"""
    def deco(fn: Callable) -> Callable:
        with _REGISTRY_LOCK:
            for p in (path if isinstance(path, (tuple, list)) else [path]):
                _guard_protected(p, _POST_ROUTES.get(p), fn,
                                 prefix_registry=_POST_PREFIX)  # P1#21 + 路由治理v2 防前缀绕洞
                if p in _POST_ROUTES:
                    _POST_PREV.setdefault(p, _POST_ROUTES[p])  # T2.4 注册栈
                    _log_override(p, _POST_ROUTES[p], fn)      # 路由治理v2 覆盖审计
                _POST_ROUTES[p] = fn
        return fn
    return deco


def route_get(path) -> Callable[[Callable], Callable]:
    """注册 GET 精确路由。path 可为 str 或 tuple/list。"""
    def deco(fn: Callable) -> Callable:
        with _REGISTRY_LOCK:
            for p in (path if isinstance(path, (tuple, list)) else [path]):
                _guard_protected(p, _GET_ROUTES.get(p), fn,
                                 prefix_registry=_GET_PREFIX)   # P1#21 + 路由治理v2 防前缀绕洞
                if p in _GET_ROUTES:
                    _GET_PREV.setdefault(p, _GET_ROUTES[p])  # T2.4 注册栈
                    _log_override(p, _GET_ROUTES[p], fn)     # 路由治理v2 覆盖审计
                _GET_ROUTES[p] = fn
        return fn
    return deco


def _guard_prefix_registration(prefix, fn, registry):
    """【路由治理 v2.2 2026-12-05 bravo】前缀侧注册守卫（charlie 红队 fail 披露的
    完整绕过链：v2/v2.1 只守了精确侧，前缀注册侧仍零守卫——变体键借归一化
    backdoor（//api/vault/keys 等经 startswith 等效劫持全部规范请求路径）、
    兄弟前缀抢注（/api/vault/keys 前缀直接播种保护域）、GET/POST 双侧同洞）。
    与精确侧对称的口径：
    a) 变体键：归一化结果命中保护域而键本身非规范形 → raise（backdoor 封死）；
    b) 规范形保护域前缀：注册者函数必须落在第一方路由区（server/routes/ 或
       plugins/，复用 _first_party_route_file 豁免口径——T2.4 镜像插件不受影响），
       第三方代码播种保护域前缀一律 raise（导入期炸出）；
    c) 遮蔽检测：若注册表已有更宽的非第一方前缀（如先被注入的 /api/ 兜底），
       新保护域前缀会被其遮蔽成死代码 → raise 并点名遮蔽者；
    d) 第一方合法注册放行（T2.4 镜像互备语义保留），打 WARN 审计留痕；
    e) 非保护域前缀行为完全不变（追加语义 + 重复 WARN，生产现状 /api/music/
       即此类，零影响）。"""
    _np = _norm_route_key(prefix)
    if not any(_np == q or _np.startswith(q) for q in _PROTECTED_PREFIXES):
        return
    if prefix != _np:
        raise ValueError('P1#21 受保护域前缀 %s（归一化 %s）变体键禁止注册' % (prefix, _np))
    _f = getattr(getattr(fn, '__code__', None), 'co_filename', '') or ''
    if not _first_party_route_file(_f):
        raise ValueError('P1#21 受保护域前缀 %s 禁止注册：注册者 %s.%s 非第一方路由区代码'
                         % (prefix, getattr(fn, '__module__', '?'), getattr(fn, '__qualname__', '?')))
    for _p2, _f2 in registry:
        if _p2 != prefix and prefix.startswith(_p2):
            _f2f = getattr(getattr(_f2, '__code__', None), 'co_filename', '') or ''
            if not _first_party_route_file(_f2f):
                raise ValueError('P1#21 受保护域前缀 %s 会被更早的非第一方前缀 %s 遮蔽，禁止注册'
                                 % (prefix, _p2))
    logging.getLogger('dispatcher').warning(
        '[路由治理] 保护域前缀 %s 由第一方 %s.%s 注册（豁免放行，审计留痕）',
        prefix, getattr(fn, '__module__', '?'), getattr(fn, '__qualname__', '?'))


def route_post_prefix(prefix) -> Callable[[Callable], Callable]:
    """注册 POST 前缀路由（用于 /api/vault/* 之类 startswith 端点）。

    【路由治理 v2 2026-12-05 bravo】前缀注册器历史零守卫零去重：同名前缀重复
    追加时首注册者先命中（分发按注册顺序遍历），后注册者成为死代码且无任何
    提示——重复注册打 WARN 审计留痕；敏感域前缀劫持由精确注册侧守卫
    （prefix_registry 回查）拦截。
    【路由治理 v2.2】前缀注册侧本身过守卫 _guard_prefix_registration
    （变体键/第三方播种/遮蔽三拦，第一方豁免），堵 charlie 红队披露的
    「精确侧守卫可经前缀侧绕过」完整链。"""
    def deco(fn: Callable) -> Callable:
        with _REGISTRY_LOCK:
            _guard_prefix_registration(prefix, fn, _POST_PREFIX)
            if any(p2 == prefix for p2, _f in _POST_PREFIX):
                logging.getLogger('dispatcher').warning(
                    '[路由治理] POST 前缀 %s 重复注册（首注册者先命中，后者为死代码）', prefix)
            _POST_PREFIX.append((prefix, fn))
        return fn
    return deco


def route_get_prefix(prefix) -> Callable[[Callable], Callable]:
    """【路由治理 v2.2】GET 前缀注册过守卫，口径与 POST 侧完全对称。"""
    def deco(fn: Callable) -> Callable:
        with _REGISTRY_LOCK:
            _guard_prefix_registration(prefix, fn, _GET_PREFIX)
            if any(p2 == prefix for p2, _f in _GET_PREFIX):
                logging.getLogger('dispatcher').warning(
                    '[路由治理] GET 前缀 %s 重复注册（首注册者先命中，后者为死代码）', prefix)
            _GET_PREFIX.append((prefix, fn))
        return fn
    return deco


def route_conflicts() -> list:
    """【路由治理 v2 2026-12-05 bravo】盘点注册表内的覆盖对（T2.4 注册栈非空项）。

    影子实现治理第一步=让覆盖关系可见：返回 [{path, method, current, overridden}]。
    供启动自检/诊断用；domain_script.py:97-100 类事故的事后排查入口。
    """
    out = []
    with _REGISTRY_LOCK:
        for method, table, stack in (('POST', _POST_ROUTES, _POST_PREV),
                                     ('GET', _GET_ROUTES, _GET_PREV),
                                     ('DELETE', _DELETE_ROUTES, _DELETE_PREV)):
            for p in stack:
                fn = table.get(p)
                out.append({
                    'path': p, 'method': method,
                    'current': '%s.%s' % (getattr(fn, '__module__', '?'),
                                          getattr(fn, '__qualname__', '?')) if fn else None,
                    'overridden': True,
                })
    return out


def unregister(path, restore=False) -> None:
    """S8：插件 disable 时注销其注册的精确路由（post+get 双侧）。
    T7 增补：前缀路由精确等值注销（kernel_ctx._reg_prefix 登记 (kind, prefix)）。
    T2.4 增补：restore=True 时回注册栈——插件曾覆盖静态接线（domain_*）的 key，
    插件禁用后恢复原注册者而非留 404（route.games 试点语义：禁用=回到迁移前）。"""
    global _POST_PREFIX, _GET_PREFIX
    with _REGISTRY_LOCK:
        cur = _POST_ROUTES.pop(path, None)
        if restore:
            prev = _POST_PREV.pop(path, None)
            if prev is not None and cur is not None:
                _POST_ROUTES[path] = prev
        cur = _GET_ROUTES.pop(path, None)
        if restore:
            prev = _GET_PREV.pop(path, None)
            if prev is not None and cur is not None:
                _GET_ROUTES[path] = prev
        _POST_PREFIX = [(p2, f2) for (p2, f2) in _POST_PREFIX if p2 != path]
        _GET_PREFIX = [(p2, f2) for (p2, f2) in _GET_PREFIX if p2 != path]
        cur = _DELETE_ROUTES.pop(path, None)
        if restore:
            prev = _DELETE_PREV.pop(path, None)
            if prev is not None and cur is not None:
                _DELETE_ROUTES[path] = prev
        _DELETE_PREFIX = [(p2, f2) for (p2, f2) in _DELETE_PREFIX if p2 != path]


def dispatch_post(handler, path, parsed) -> bool:
    """POST 分发入口：命中注册表返回 True（请求已被消费），否则 False。"""
    fn = _POST_ROUTES.get(path)
    if fn is None:
        for prefix, pfn in _POST_PREFIX:
            if path.startswith(prefix):
                fn = pfn
                break
    if fn is None:
        return False
    # 【协议类型安全 2026-12-06 alpha】路由级 schema 门：注册在册路由
    # （server/protocol_api_routes.py API_ROUTE_SCHEMAS）先校验 body。
    # 渐进收编：不在册放行；fail-open：门自身异常只 WARN 放行；
    # 拦截时门已发出 400（-32602 风格），本函数返回 True（请求已消费）。
    try:
        from protocol_api_routes import api_gate
        if not api_gate(handler, path, 'POST'):
            return True
    except (ImportError, AttributeError, KeyError, ValueError, TypeError) as _gate_err:
        logging.getLogger('dispatcher').warning(
            '[api-gate] 接线异常放行 %s: %s', path, _gate_err)
    # 【审计#87·delta 2026-12-04】逐路由超时保护：慢 handler 不再无限占死线程池。
    # 现有架构 fn 全程持线程同步发响应（线程池并发 + 单锁串行点各自已有保护），
    # 无法安全 kill 已发半截响应的线程；超时后本线程先退场（关连接），fn 若仍在跑
    # 会在写出时撞 ConnectionAbortedError 自行结束。默认 120s，ZF_ROUTE_TIMEOUT 可调。
    import os as _os_
    import threading as _th_
    try:
        _tmo = float(_os_.environ.get('ZF_ROUTE_TIMEOUT', '120') or '120')
    except ValueError:
        _tmo = 120.0
    if _tmo > 0:
        _done = _th_.Event()

        def _run():
            try:
                fn(handler, path, parsed)
            finally:
                _done.set()

        _wt = _th_.Thread(target=_run, args=(), daemon=True,
                          name='route-watchdog')
        _wt.start()
        if not _done.wait(_tmo):
            try:
                handler.close_connection = True
                handler.wfile.close()
            except (OSError, ValueError):
                pass  # socket 断连清理：close 失败不掩盖主判定（超时已成立）
            logging.getLogger('dispatcher').warning(
                '[审计#87] 路由超时(%.0fs): %s —— 已断开连接释放服务线程', _tmo, path)
            return True
        return True
    fn(handler, path, parsed)
    return True


def dispatch_get(handler, path, parsed) -> bool:
    """GET 分发入口：语义同 dispatch_post。"""
    fn = _GET_ROUTES.get(path)
    if fn is None:
        for prefix, pfn in _GET_PREFIX:
            if path.startswith(prefix):
                fn = pfn
                break
    if fn is None:
        return False
    # 【协议类型安全 2026-12-06 alpha】GET 同款 schema 门：当前注册表无 GET
    # 条目时全放行（行为零变化）；未来收编 GET 路由只需在
    # protocol_api_routes.API_ROUTE_SCHEMAS 加 ("GET", path) 条目。
    try:
        from protocol_api_routes import api_gate
        if not api_gate(handler, path, 'GET'):
            return True
    except (ImportError, AttributeError, KeyError, ValueError, TypeError) as _gate_err:
        logging.getLogger('dispatcher').warning(
            '[api-gate] 接线异常放行 %s: %s', path, _gate_err)
    # 【fix3#87 2026-12-04 alpha】GET 同款逐路由超时保护（复制自 dispatch_post 审计#87·delta 修复）：
    # 慢 GET handler 不再无限占死线程池；ZF_ROUTE_TIMEOUT 同源可调，语义与 POST 完全一致。
    import os as _os_
    import threading as _th_
    try:
        _tmo = float(_os_.environ.get('ZF_ROUTE_TIMEOUT', '120') or '120')
    except ValueError:
        _tmo = 120.0
    if _tmo > 0:
        _done = _th_.Event()

        def _run():
            try:
                fn(handler, path, parsed)
            finally:
                _done.set()

        _wt = _th_.Thread(target=_run, args=(), daemon=True,
                          name='route-watchdog')
        _wt.start()
        if not _done.wait(_tmo):
            try:
                handler.close_connection = True
                handler.wfile.close()
            except (OSError, ValueError):
                pass  # socket 断连清理：close 失败不掩盖主判定（超时已成立）
            logging.getLogger('dispatcher').warning(
                '[fix3#87] GET路由超时(%.0fs): %s —— 已断开连接释放服务线程', _tmo, path)
            return True
        return True
    fn(handler, path, parsed)
    return True


# 导入各业务域路由模块（注册副作用）。逐域迁移后在此追加 import。
def _load_domains() -> None:
    from routes import domain_policy  # noqa: F401  (M1.4 能力策略：模式/审批/待批请求)
    from routes import domain_growth_fengkong  # noqa: F401  (growth + fengkong 两域)
    from routes import domain_batch_ask  # noqa: F401  (batch-ask 批量提问，DSH P1-③)
    from routes import domain_restart_ledger  # noqa: F401  (v44 接线：restart-ledger 404 修复，2026-12-09 echo)
    from routes import domain_music  # noqa: F401  (i音乐：搜索/歌词/B站转MP3播放/本地)
    from routes import domain_games  # noqa: F401  (i游戏：featured/search/detail/list+mylist)
    from routes import domain_chess  # noqa: F401  (i棋：三棋 move/score)
    from routes import domain_contest  # noqa: F401  (i大赛：场次/一键开始/计时/题库)
    from routes import domain_evolve   # noqa: F401  (i进化·肉鸽三抽：draw/keep/skills/skill_op/summary)
    from routes import domain_lab    # noqa: F401  (i进化实验室：status/curve/journal，20261123 自 if-elif 链迁出样板)
    from routes import domain_verify  # noqa: F401  (审核师箭头配对，20261123 迁出)
    from routes import domain_igen  # noqa: F401  (i模型生成：ComfyUI 桥接 M1-v4)
    from routes import domain_town   # noqa: F401  (i小镇：events/memories 只读 + E3 记忆治理)
    from routes import domain_dispatch_core  # noqa: F401  (重构Step3第一刀：swarm/save/perf-log 三域)
    from routes import domain_script   # noqa: F401  (i剧本杀：list/start/secret/vote 单机局 MVP)
    from routes import domain_legacy_post  # noqa: F401  (机械拆分：post 巨链 return 型精确分支)
    from routes import domain_legacy_get   # noqa: F401  (机械拆分：get 巨链 return 型精确分支)
    from routes import domain_legacy_delete  # noqa: F401  (2026-12-07 alpha 席：delete 巨链 return 型精确分支)
    from routes import domain_doctor       # noqa: F401  (D9 /doctor 健康页 + 体检报告/一键修复 API, bravo 2026-12-06)
    from routes import domain_zf3d_routes  # noqa: F401  (zf3d 端点接线修复 v37: ai-token/status/checkin/login等9条)
    from routes import domain_proxy_routes  # noqa: F401  (v38: /api/proxy + /api/proxy_stream 接线回归——11-23 拆分重构遗漏，CodingPlan智谱等朱峰通道线路 Unknown path 修复)
    from routes import domain_idata    # noqa: F401  (i数据馆：AI记忆库 search/questions/stats/item/rebuild)
    from routes import domain_write_ops_post  # noqa: F401  (2026-11-23 GET写操作迁POST：models-refresh/workspace+backup open-folder/tv-refresh/escape-new)
    from routes import domain_dock_models_routes  # noqa: F401  (2026-12-08 修复首装双空白：models/config 读写、iapp cmds/activity/event/cmd、dock state-save 注册回归——拆分重构时遗漏)
    from routes import domain_key_reveal  # noqa: F401  (2026-11-24 明文显钥二次验证：POST /api/models/reveal-key[/setup])
    from routes import domain_schtasks  # noqa: F401  (2026-12-01 Windows计划任务查询/启停：设置面板「计划任务」区块，白名单3任务)
    from routes import domain_zfrich    # noqa: F401  (2026-12-03 ZFRich 富媒体网页预览取文端点 /api/zfrich_fetch，bravo)
    from routes import domain_ikernel   # noqa: F401  (2026-12-03 i内核 Rust 进程管理器：/api/ikernel/* spawn/list/call/stop，charlie)
    from routes import domain_loop_resume  # noqa: F401  (2026-12-05 C6 崩溃续命快照续跑：/api/loop/snapshots + /api/loop/resume，bravo)
    from routes import domain_turn_tree   # noqa: F401  (2026-12-06 P1#8 turn 树+会话fork+时间旅行 /api/turn-tree/*, bravo)
    from routes import domain_a2a        # noqa: F401  (2026-12-06 A2A协议标准端点 /.well-known/agent-card.json + /a2a/rpc JSON-RPC, bravo)
    from routes import domain_session_checkpoint  # noqa: F401  (2026-12-06 P0-A2'/A3'/A4' 会话checkpoint快照/时间旅行回放/历史知识回灌 /api/session-checkpoint/*, bravo)


_loaded = False
_load_lock = threading.Lock()


def ensure_loaded() -> None:
    """幂等加载全部业务域路由模块（首次分发时触发）。"""
    global _loaded
    if _loaded:
        return
    with _load_lock:
        if _loaded:
            return
        _load_domains()
        _loaded = True


def route_delete(path) -> Callable[[Callable], Callable]:
    """注册 DELETE 精确路由（do_DELETE 第三巨链迁移，架构攻坚 2026-12-07 alpha）。
    path 可为 str 或 tuple/list（多路径同函数）。守卫/审计口径与 route_post 完全对称。"""
    def deco(fn: Callable) -> Callable:
        with _REGISTRY_LOCK:
            for p in (path if isinstance(path, (tuple, list)) else [path]):
                _guard_protected(p, _DELETE_ROUTES.get(p), fn,
                                 prefix_registry=_DELETE_PREFIX)  # P1#21 + 路由治理v2 同款
                if p in _DELETE_ROUTES:
                    _DELETE_PREV.setdefault(p, _DELETE_ROUTES[p])  # T2.4 注册栈
                    _log_override(p, _DELETE_ROUTES[p], fn)        # 路由治理v2 覆盖审计
                _DELETE_ROUTES[p] = fn
        return fn
    return deco


def route_delete_prefix(prefix) -> Callable[[Callable], Callable]:
    """注册 DELETE 前缀路由（startswith 端点，如 /api/backup/delete/）。
    守卫口径与 route_post_prefix 完全对称（路由治理 v2.2）。"""
    def deco(fn: Callable) -> Callable:
        with _REGISTRY_LOCK:
            _guard_prefix_registration(prefix, fn, _DELETE_PREFIX)
            if any(p2 == prefix for p2, _f in _DELETE_PREFIX):
                logging.getLogger('dispatcher').warning(
                    '[路由治理] DELETE 前缀 %s 重复注册（首注册者先命中，后者为死代码）', prefix)
            _DELETE_PREFIX.append((prefix, fn))
        return fn
    return deco


def dispatch_delete(handler, path, parsed) -> bool:
    """DELETE 分发入口：语义同 dispatch_post（api-gate + 审计#87 同款超时保护）。"""
    fn = _DELETE_ROUTES.get(path)
    if fn is None:
        for prefix, pfn in _DELETE_PREFIX:
            if path.startswith(prefix):
                fn = pfn
                break
    if fn is None:
        return False
    # 协议 schema 门：与 POST/GET 侧同款；当前 API_ROUTE_SCHEMAS 无 DELETE 条目时全放行。
    try:
        from protocol_api_routes import api_gate
        if not api_gate(handler, path, 'DELETE'):
            return True
    except (ImportError, AttributeError, KeyError, ValueError, TypeError) as _gate_err:
        logging.getLogger('dispatcher').warning(
            '[api-gate] 接线异常放行 %s: %s', path, _gate_err)
    # 审计#87 同款逐路由超时保护（与 dispatch_post/dispatch_get 一致）。
    import os as _os_
    import threading as _th_
    try:
        _tmo = float(_os_.environ.get('ZF_ROUTE_TIMEOUT', '120') or '120')
    except ValueError:
        _tmo = 120.0
    if _tmo > 0:
        _done = _th_.Event()

        def _run():
            try:
                fn(handler, path, parsed)
            finally:
                _done.set()

        _wt = _th_.Thread(target=_run, args=(), daemon=True,
                          name='route-watchdog')
        _wt.start()
        if not _done.wait(_tmo):
            try:
                handler.close_connection = True
                handler.wfile.close()
            except (OSError, ValueError):
                pass  # socket 断连清理：close 失败不掩盖主判定（超时已成立）
            logging.getLogger('dispatcher').warning(
                '[审计#87] DELETE路由超时(%.0fs): %s —— 已断开连接释放服务线程', _tmo, path)
            return True
        return True
    fn(handler, path, parsed)
    return True
