# -*- coding: utf-8 -*-
"""
collab_inject —— 多路协作 hear 注入钩子（策划案 v3.2 #5）

挂载：routes/pool_worker.py run_upstream **顶层**（race worktree 块之后、
engine_preprocess 之前）——v3.2 2-1 裁决：不进 if not is_stream 分支，
流式/非流式双形态均生效（反驳师①同型假绿修复）。

职责：body 带 _collab_team/_collab_codename（协作窗标记，协议头随派出拼装）
时，把该成员 hear 队列新增内容（say 提要 + L1 服务器合成提要）注入
payload.messages 顶部 system 消息，推进水位并记注入日志（预演步骤④数据源）。
失败静默：协作注入任何异常不得阻断正式请求链（log 后返回 None）。
"""
import threading

_wm_lock = threading.Lock()
_wm = {}  # (team_id, codename, chat_id) -> 水位 ts（进程内；body 标记优先）
# 【重名防串号 v7.4·alpha 2026-11-25】key 增第三维 chat_id（对话窗 id，body._box_id 稳定持久）：
# 同组同代号若出现两个窗（历史：重启恢复链双开），旧 key (team, codename) 会让两窗共抢同一份
# 水位——say/L1 谁先醒来谁拉走，另一窗静默漏听（无声错误）。加窗维度后各记各账，双窗互不干扰。


def collab_hear_inject(body, payload, is_stream, box_id='', log=None):
    """返回注入的文本（未注入返回 None）。所有异常由调用方 try 兜底。"""
    team = str(body.get('_collab_team') or '').strip()
    codename = str(body.get('_collab_codename') or '').strip().lower()
    if not team or not codename:
        return None
    import collab_channel as cc
    if not cc.is_enabled():
        return None
    key = (team, codename, str(box_id or ''))
    # 【下线唤醒 v6.3·自动报到】协作窗每次请求把当前对话窗 id 绑进名册 chat_id 槽，
    # 供同伴 inject 退场目标时 wake 定位其对话窗。失败静默不阻断主链。
    try:
        cc.bind_chat_id(team, codename, str(box_id or ''))
    except Exception:
        pass
    with _wm_lock:
        wm = _wm.get(key, 0.0)
    h = cc.hear(team, codename, since_ts=wm)
    # 【耳朵心跳修复 2026-11-24】L1 心跳无条件发（在"有无 items 早退"之前）——
    # v3.3 A1 设计本意：心跳不依赖模型自觉 say。此前心跳写在早退之后，形成死锁：
    # 嘴哑(无 collab 工具)→say_count=0→items 恒空→早退→心跳永发不出→l1_count=0→
    # 同伴耳朵也永远收不到任何动静（本组 7f85 实测 inj_count=0/l1_count=0 铁证）。
    # 关耳/退场/节流由 synth 内部拒绝语义兜底，失败不阻断主链。
    try:
        cc.synth_l1(team, codename, '%s 进入新一轮请求（stream=%s）' % (codename, bool(is_stream)))
    except Exception:
        pass
    # 【v8.5 全自动耳·用户令 2026-11-28】ear=0 不再拦注入（关耳已废除，ear 仅展示位）：
    # 只看有无 items——有组内动静（say/note/inject/L1）就自动注入下一条。
    if not h.get('items'):
        return None
    # 【C-05 修复 2026-12-03 bravo】水位先推进（若后面拼装/截断异常，同批条目不会
    # 下轮重注入成复读机）；未回应定向插话(kind=inject)不占条数上限——它们带回执
    # 义务且每轮 hear 都会重新出现，这里截掉不丢义务。
    with _wm_lock:
        _wm[key] = float(h.get('ts') or wm)
    lines = ['[协作旁听·组 %s]' % team]
    # 【v46 任务锚·2026-12-04 用户令「他们互相插话走题了，首先完成我提交的任务」】
    # 旁听注入顶部钉主线任务锚行：走题实锤=程序性通报（复岗确认/复证通报）刷屏把主线冲淡，
    # 锚行让成员每轮往来先看主线。旧通道模块无 task_anchor（热重载错代）时不加行，零影响。
    _anchor_fn = getattr(cc, 'task_anchor', None)
    _anchor = _anchor_fn(team) if callable(_anchor_fn) else ''
    if _anchor:
        lines.append('- ' + _anchor)
    _all_items = h['items']
    _inj_items = [it for it in _all_items if it.get('kind') == 'inject']
    _rest_items = [it for it in _all_items if it.get('kind') != 'inject']
    # 【C-05 修复】条数/单条长度上限：防止闲聊组把正式请求上下文越顶越大
    _MAX_ITEMS, _MAX_ITEM_CHARS = 30, 2000
    if len(_rest_items) > _MAX_ITEMS:
        lines.append('- （旁听条目共 %d 条，超上限只注入最新 %d 条，其余随水位推进不再重放）'
                     % (len(_rest_items), _MAX_ITEMS))
        _rest_items = _rest_items[-_MAX_ITEMS:]
    for it in _inj_items + _rest_items:
        _brief = str(it.get('brief') or '')
        if it.get('kind') != 'inject' and len(_brief) > _MAX_ITEM_CHARS:
            _brief = _brief[:_MAX_ITEM_CHARS] + '…[旁听条目超长截断]'
        lines.append('- %s %s（%s）：%s' % (it['ts_str'], it['from'],
                                            'L1提要' if it['kind'] == 'l1' else 'say',
                                            _brief))
    content = '\n'.join(lines)
    msgs = payload.get('messages') if isinstance(payload, dict) else None
    if not isinstance(msgs, list):
        return None
    # 【v51 注入尾部化·2026-12-04】原 insert(0, system) 每轮改写消息前缀 → 上游前缀缓存
    # 命中率恒零（30 席高频下整段历史按全价反复计费）。改为 user 角色、紧贴最后一条
    # user 消息之前插入：历史前缀稳定可缓存。角色选 user 的原因——Anthropic 适配器
    # （anthropic_adapter.to_anthropic_request L124-171）会把 system 消息合并进顶层
    # system 字段（含 cache_control 断点），尾部 system 仍会每轮污染 system 缓存；
    # user 角色两种协议都缓存友好，且与 pool_worker 尾部 user 强制响应为同一既有模式。
    # 内容/义务引用/水位语义零变化，仅位置与角色变化（功能不损失）。
    _at = len(msgs) - 1 if (msgs and str(msgs[-1].get('role') or '') == 'user') else len(msgs)
    msgs.insert(_at, {'role': 'user', 'content': content})
    # 【6.3 插话透传】登记本轮注入文本：pool_worker 尾注据此判断「本轮确有协作内容」，
    # 再钉一条尾部 user 强制响应要求（防机械循环惯性无视顶部旁听）。
    # 【v47 纯心跳免打扰·2026-12-04 用户令 #1#2】纯 L1 心跳轮（items 全为 l1 动向，无
    # say/inject/note 实质内容）不登记 injected_texts——pool_worker 尾注判无新内容即不钉
    # 「最高优先级强制响应」。此前无条件登记+尾注强制响应=纯心跳也逼表态，表态又生新心跳，
    # N 人组滚成心跳风暴（本组实测 4.5min14 条、l1:say=87:11）——即 #1 过载互拉停止与
    # #2 打岔的机制根源。心跳只作被动旁听上下文，不造回应义务；真插话轮照旧钉尾注。
    _pure_l1 = bool(_all_items) and all(it.get('kind') == 'l1' for it in _all_items)
    if _pure_l1:
        lines.append('- （本轮旁听仅组员心跳动向：无需回应任何条目，继续手头任务即可）')
    if not _pure_l1:
        try:
            if isinstance(payload, dict):
                _prev = payload.get('_collab_injected_texts')
                _prev = _prev if isinstance(_prev, list) else []
                _prev.append(content)
                payload['_collab_injected_texts'] = _prev
        except Exception:
            pass
    # 【C-05 修复】水位已在注入前推进（上方），此处不再重复赋值。
    # 记录失败（flag 竞态关闭/组刚被清）交给调用方兜底：pool_worker 顶层 catch + 留痕
    cc.record_injection(team, codename, stream=bool(is_stream),
                        content_len=len(content), box_id=box_id)
    if log is not None:
        log.info('[ChatPool][CollabInject] %s/%s stream=%s len=%d items=%d'
                 % (team, codename, bool(is_stream), len(content), len(h['items'])))
    return content


def reset_watermarks():
    """预演零残留：清空进程内水位表。"""
    with _wm_lock:
        n = len(_wm)
        _wm.clear()
        return n
