# -*- coding: utf-8 -*-
"""browser_plugin.actions_sessions —— 会话与状态域（status/kill/human 互斥/登录态）。

[20261206 第9组-B2 bravo] 自 engine.py AST 精确搬出（函数体字节级原样），
经 engine.register 挂载注册表；导入 engine 前置完成，无循环导入。
"""

from .engine import _act_run, _time_mod, get_session, kill_session, register


@register('status')
def _act_status(engine, params):
    sn = params.get('session') or 'default'
    s = get_session(sn)
    # status 是轻量动作：同会话时本就在 worker 线程内，直接读状态；
    # 经 status() 会再排一次队造成自我死锁（同 goto 的教训）
    if s is engine or (engine and sn == engine.name):
        return s.status_inline()
    return s.status()


@register('kill_session')
def _act_kill_session(engine, params):
    return kill_session(params.get('session') or 'default')


@register('touch_human')
def _act_touch_human(engine, params):
    """人机协作：前端在人点击/滚轮/按键时调用，刷新"人正在操作"时间戳。
    轻量动作，直接改内存时间戳，不入 worker 队列（不与页面操作抢锁）。"""
    sn = params.get('session') or 'default'
    s = engine if (engine and sn == engine.name) else get_session(sn)
    s.human_active_ts = _time_mod.time() * 1000
    note = (params.get('note') or '').strip()
    if note:
        s.human_note = note[:200]
    return {'ok': True}


@register('human_status')
def _act_human_status(engine, params):
    """AI 侧查询：人是否在操作（10 秒内静默视为放手）。非阻塞，只是建议。"""
    sn = params.get('session') or 'default'
    s = engine if (engine and sn == engine.name) else get_session(sn)
    note = s.human_note
    active = s.human_active()
    if not active and note:
        s.human_note = ''   # 人放手后消息只读一次
    return {'ok': True, 'human_active': active, 'note': note if active else ''}


# ---- C2: 登录态失效自动重登（联动密码库 vault） ----
@register('auto_relogin')
def _act_auto_relogin(engine, params):
    """当前页疑似登录页时，从密码库取该站账号自动填表登录。
    domain 不传则自动取当前页域名。成功后建议 credentials_save 保存新登录态。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        domain = params.get('domain')
        if not domain:
            from browser_plugin.credentials import _domain_of
            domain = _domain_of(page.url)
        if not domain:
            return {'ok': False, 'error': '无法确定域名，请传 domain 参数'}
        from browser_plugin.auto_relogin import auto_relogin
        return auto_relogin(page, domain, username=params.get('username'))
    return _act_run(s, params, _do)
