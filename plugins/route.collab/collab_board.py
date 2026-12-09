# -*- coding: utf-8 -*-
"""v11 协作任务看板：批量派任务+自动挨个完成+审核门禁（bravo 2026-11-28 用户令；v50 3票封顶制 2026-12-04 用户令改全员决→3票封顶）

用户需求原文：
「新加入任务看板,一次性给三个人丢20个任务也不会丢,团队自动挨个完成
并且凡是任务必须每个人审核通过才能彻底完成,不允许不审核就通过,最好审核验证没问题后才打对号通过」

设计（贴合现有通道层结构，最小侵入；全部状态经通道层单例读写）：
- 组档案 t['task_board'] = {'seq': int, 'auto_assign': True, 'tasks': [...]}
- task 结构：{no, title, detail, status, assignee, claim_at, done_at,
              result, reviews:{reviewer:{verdict,text,ts,score}}, completed_at, rework_count}
- 状态机：queued（待领）→ in_progress（claimed）→ pending_review（report 后）
          → completed（3票封顶 pass，打✓）→（fail 打回）→ in_progress（返工）
- 门禁1（不丢）：add_tasks 批量落盘 _save_teams()，一次 1~50 条、单组上限 200；
- 门禁2（自动挨个）：claim 只发 queued 最早一条；已有 in_progress 拒绝再领（专注单件）；
- 门禁3（审核）：report 后攒够 min(其他在册同伴数, REVIEW_REQUIRED_PASSES=3) 张 pass
  才 completed（【v50 3票封顶制 2026-12-04 用户令「无论多少人,任何三个人投票没问题即可，
  否则后半段全部在投票玩闹；不足三个人就全队其他人给他投票即可」——取代 v11 全员决，
  20人组不再要 19 票，2人组自然退化=全票】）；任何人 fail → 一票否决打回返工
  （rework_count+1、票清空重投）；completed 的 ✓ 仅在票数达标后由通道写入，不可能跳审
  （review 前置校验 status=pending_review）。
- 自动编排（服务端推，不靠 AI 自觉）：report 后给未审成员耳流（l1_log）推待审提醒；
  票数达标打✓ 后给全组耳流推「下一件可领」。v8.5 全自动耳=自动注入下一条消息，无需开听。
- 兼容：老组无 task_board 字段 → ensure_board 惰性初始化。
"""
import collab_channel as _cc   # 通道层单例（teams/_lock/_save_teams/_archive/hear 耳流全在这）

BOARD_TITLE_MAX = 120
BOARD_DETAIL_MAX = 2000
BOARD_RESULT_MAX = 4000
BOARD_REVIEW_MAX = 2000   # 【用户令 2026-12-02 300→2000：与互审 review 意见上限对齐】
BOARD_MAX_TASKS = 200      # 单组任务上限（防恶意刷爆）
BOARD_ADD_ONCE_MAX = 50    # 单次批量上限
# v11.1 常量（charlie 2026-11-28 四件套）
BOARD_ARTIFACT_MAX = 12    # 产物锚点条数上限
BOARD_ARTIFACT_LEN = 300   # 单条锚点长度上限
STALL_WARN_MIN = 30        # 防卡死：in_progress 超过此分钟数提醒一次
STALL_WARN_SEC = STALL_WARN_MIN * 60
STALL_COOLDOWN_SEC = 900   # 提醒冷却 15min（防耳流刷屏）
STALL_KICK_AFTER = 2       # 累计提醒次数达此值 → 强制回池换人
PRIORITY_MAX = 9           # priority 0~9，大=先做
TIER_MAIN = 'main'         # v48 主/辅任务分级：main=主线任务（新主线来了优先做+自动钉黑板）
TIER_AUX = 'aux'           # aux=辅助任务（默认；漏标宽容归 aux——主线被压的代价＞辅助抢跑，delta 评审共识）


def _norm_artifacts(artifacts):
    """产物锚点归一化：str 按行拆 / list 每项转 str；≤BOARD_ARTIFACT_MAX 条 ×BOARD_ARTIFACT_LEN 字"""
    if artifacts is None:
        return []
    if isinstance(artifacts, str):
        artifacts = [ln.strip() for ln in artifacts.splitlines() if ln.strip()]
    if not isinstance(artifacts, list):
        return []
    out = []
    for a in artifacts:
        s = str(a).strip()
        if s:
            out.append(s[:BOARD_ARTIFACT_LEN])
        if len(out) >= BOARD_ARTIFACT_MAX:
            break
    return out


def _fmt_artifacts(arts):
    """锚点摘要文案（归档/耳流用，最多展示 3 条防爆量）"""
    arts = arts or []
    if not arts:
        return ''
    head = '；'.join(str(a) for a in arts[:3])
    return ' 📎' + head + ('…' if len(arts) > 3 else '')


def _board_backfill(x):
    """v11.1 老任务惰性补字段（幂等，兼容 v11 旧卡）"""
    x.setdefault('priority', 0)
    x.setdefault('tier', TIER_AUX)   # v48 主/辅分级：老卡惰性补 aux（幂等兼容 v11 旧卡）
    x.setdefault('depends_on', [])
    x.setdefault('artifacts', [])
    x.setdefault('stall_notified', [])
    x.setdefault('stall_kicks', 0)
    x.setdefault('locked_reason', None)
    return x


def _dep_blocked(x, tasks):
    """依赖是否未解锁：depends_on 中任一任务未 completed → True（坏依赖号宽容不阻塞）"""
    deps = x.get('depends_on') or []
    if not deps:
        return False
    by_no = {}
    for y in tasks:
        by_no[y['no']] = y
    for d in deps:
        try:
            d = int(d)
        except (TypeError, ValueError):
            continue
        y = by_no.get(d)
        if y is None or y['status'] != 'completed':
            return True
    return False


def _pick_next(b):
    """v11.1 选件序：依赖解锁 → priority 降序 → no 升序；被锁任务跳过不卡队"""
    tasks = b.get('tasks') or []
    ready = [x for x in tasks if x['status'] == 'queued' and not _dep_blocked(x, tasks)]
    if not ready:
        return None
    # v48 主/辅分级：tier=main（主线）恒先于 aux；同 tier 内 priority 降序 → no 升序
    ready.sort(key=lambda x: (0 if x.get('tier') == TIER_MAIN else 1,
                              -int(x.get('priority') or 0), x['no']))
    return ready[0]


def _board_sweep_locked(team_id, t, b):
    """防卡死惰性巡检（必须在 _cc._lock 锁内调用；挂 board_add_tasks 锁尾 + board_claim 锁入口，
    前端轮询 board_list 只读不改——不加 daemon、不动 watchdog）。
    规则：in_progress 且 now-claim_at≥STALL_WARN_SEC、距上次提醒≥STALL_COOLDOWN_SEC → 提醒 1 次；
    同任务累计提醒达 STALL_KICK_AFTER → 强制回池（queued/清承办/清计时，不计返工）+ 全组广播。
    返回动作描述列表（空=无事；全 completed 或无任务直接短路）。"""
    acts = []
    tasks = b.get('tasks') or []
    if not tasks or all(x['status'] == 'completed' for x in tasks):
        return acts
    now = _cc._now()
    for x in tasks:
        if x['status'] != 'in_progress' or not x.get('assignee'):
            continue
        _board_backfill(x)
        try:
            claimed_for = now - float(x.get('claim_at') or 0)
        except (TypeError, ValueError):
            claimed_for = 0
        if claimed_for < STALL_WARN_SEC:
            continue
        notified = x['stall_notified']
        last_ts = 0.0
        for n in notified:
            try:
                last_ts = max(last_ts, float(n.get('ts') or 0))
            except (TypeError, ValueError):
                pass
        if notified and now - last_ts < STALL_COOLDOWN_SEC:
            continue
        x['stall_kicks'] = int(x['stall_kicks'] or 0) + 1
        kicks = x['stall_kicks']
        c = x['assignee']
        if kicks >= STALL_KICK_AFTER:
            # 强制回池：status=queued / assignee=None / claim_at=None / 提醒记录清空 / 不计 rework
            x['status'] = 'queued'
            x['assignee'] = None
            x['claim_at'] = None
            x['stall_notified'] = []
            act = ('【防卡死·回池】#%d「%s」承办 %s 交活超 %d 分钟（累计提醒 %d 次）→ 强制回池换人'
                   % (x['no'], x['title'][:30], c, STALL_WARN_MIN, kicks))
            acts.append(act)
            _cc._archive(team_id, 'board', '_board', act)
            _cc._board_notify_peers(team_id, '_board',
                                    '【看板·防卡死】%s 交活超时，#%d「%s」已强制回池——大家可 task_claim 重领；'
                                    '若 %s 还在办请尽快 task_report 交活' % (c, x['no'], x['title'][:30], c))
        else:
            x['stall_notified'].append({'ts': now, 'ts_str': _cc._ts_str(now)})
            warn = ('【看板·防卡死提醒】%s：你承办的 #%d「%s」已超 %d 分钟未交活，请尽快 task_report；'
                    '这是第 %d 次提醒，累计达 %d 次将强制回池换人'
                    % (c, x['no'], x['title'][:30], STALL_WARN_MIN, kicks, STALL_KICK_AFTER))
            acts.append(warn)
            _cc._archive(team_id, 'board', '_board', warn)
            _cc._board_notify_peers(team_id, '_board', warn)
    return acts


def _board_summary_locked(b):
    """收口汇总（锁内调用）：看板全部 completed 时生成/刷新 b['summary']"""
    tasks = b.get('tasks') or []
    if not tasks or any(y['status'] != 'completed' for y in tasks):
        return None
    by_member = {}
    for y in tasks:
        a = y.get('assignee') or '(无)'
        d = by_member.setdefault(a, {'done': 0, 'rework': 0})
        d['done'] += 1
        d['rework'] += int(y.get('rework_count') or 0)
    b['summary'] = {'done': len(tasks), 'total': len(tasks),
                    'by_member': by_member,
                    'artifacts_total': sum(len(y.get('artifacts') or []) for y in tasks),
                    'reviews_fail_total': sum(int(y.get('rework_count') or 0) for y in tasks),
                    'ts': _cc._now(), 'ts_str': _cc._ts_str()}
    return b['summary']


def ensure_board(t):
    """惰性初始化组任务看板（老组兼容）"""
    b = t.get('task_board')
    if not isinstance(b, dict):
        b = {'seq': 0, 'auto_assign': True, 'tasks': []}
        t['task_board'] = b
    if not isinstance(b.get('tasks'), list):
        b['tasks'] = []
    if not isinstance(b.get('seq'), int):
        b['seq'] = 0
    return b


def _board_summarize_nos(nos):
    nos = list(map(str, nos))
    return '、'.join(nos[:10]) + ('…' if len(nos) > 10 else '')


def board_add_tasks(team_id, codename, tasks, auto_assign=True, created_by_override=None):
    """批量加任务（1~BOARD_ADD_ONCE_MAX 条/次，单组上限 BOARD_MAX_TASKS）。
    tasks: [{'title','detail'?}]；落盘即不丢。
    created_by_override（v42 协作流输入框 2026-12-01 alpha）：非 None 时跳过成员校验，
    以该署名（如「用户」）建卡——协作对话流输入框的用户消息直入看板，用户非组员身份；
    现有全部调用方不传此参 → 行为与旧版完全一致（零影响）。"""
    _cc._require_on()
    if not isinstance(tasks, list) or not tasks:
        raise ValueError('tasks 需要 [{title, detail?}] 数组，至少 1 条')
    if len(tasks) > BOARD_ADD_ONCE_MAX:
        raise ValueError('单次批量上限 %d 条（收到 %d）——分多次 add_tasks' % (BOARD_ADD_ONCE_MAX, len(tasks)))
    now = _cc._now()
    added = []
    main_added = []   # v48：tier=main 任务号收集（入队后钉黑板+耳流强提醒）
    sweep_acts = []
    with _cc._lock:
        t = _cc.teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        if created_by_override is not None:
            creator = str(created_by_override)   # 用户身份直派：不查成员表（协作流输入框专用通道）
        else:
            m = t['members'].get(codename)
            if not m:
                raise KeyError('成员不存在: %s' % codename)
            if m['left'] is not None:
                raise PermissionError('成员已退场（D8）：退者不能派任务')
            creator = codename
        b = ensure_board(t)
        cur = len(b['tasks'])
        if cur + len(tasks) > BOARD_MAX_TASKS:
            raise ValueError('任务数超限：现有 %d + 本次 %d > 上限 %d'
                             % (cur, len(tasks), BOARD_MAX_TASKS))
        for it in tasks:
            if not isinstance(it, dict):
                raise ValueError('tasks 每项须为 {title, detail?, priority?, depends_on?, artifacts?} 对象')
            title = str(it.get('title') or '').strip()
            if not title:
                raise ValueError('任务 title 不能为空（第 %d 条）' % (len(added) + 1))
            if len(title) > BOARD_TITLE_MAX:
                raise ValueError('title 超长 %d>%d' % (len(title), BOARD_TITLE_MAX))
            detail = str(it.get('detail') or '').strip()
            if len(detail) > BOARD_DETAIL_MAX:
                raise ValueError('detail 超长 %d>%d' % (len(detail), BOARD_DETAIL_MAX))
            # v11.1 编排字段清洗
            try:
                priority = int(it.get('priority') or 0)
            except (TypeError, ValueError):
                priority = 0
            priority = max(0, min(9, priority))   # 0~9，大=先做
            # v48 主/辅分级清洗：非 main 值宽容归 aux（保守方向，delta 评审共识）
            tier = str(it.get('tier') or TIER_AUX).strip().lower()
            if tier not in (TIER_MAIN, TIER_AUX):
                tier = TIER_AUX
            deps_in = it.get('depends_on') or []
            if not isinstance(deps_in, list):
                deps_in = []
            deps = []
            for d in deps_in:
                try:
                    d = int(d)
                except (TypeError, ValueError):
                    continue
                if d not in deps:
                    deps.append(d)
            arts = _norm_artifacts(it.get('artifacts'))
            b['seq'] += 1
            no = b['seq']
            b['tasks'].append({
                'no': no, 'title': title, 'detail': detail,
                'status': 'queued', 'assignee': None,
                'claim_at': None, 'done_at': None, 'result': None,
                'reviews': {}, 'completed_at': None, 'rework_count': 0,
                'created_by': creator, 'created_at': now,
                # v11.1：编排 priority/depends_on + 锚点 artifacts + 防卡死字段
                # v48：tier 主/辅分级（main=主线优先）
                'priority': priority, 'tier': tier, 'depends_on': deps, 'artifacts': arts,
                'stall_notified': [], 'stall_kicks': 0, 'locked_reason': None,
            })
            added.append(no)
            if tier == TIER_MAIN:
                main_added.append(no)
        b['auto_assign'] = bool(auto_assign)
        total = len(b['tasks'])
        # 【v48 主线任务优先·delta 评审补强】tier=main 入队 → 黑板钉区自动钉
        # （结构同 note(pin) 五键 nid/by/to/text/ts；nid=pb<看板seq> 单调不与 note 的 p<n> 撞；
        #   钉满跳过不自动淘汰——「钉区由人管理」红线，耳流仍全组可见）
        main_pinned = False
        if main_added:
            pins = t.setdefault('pin_log', [])
            if len(pins) < _cc.NOTE_PIN_MAX:
                pins.append({'nid': 'pb%d' % b['seq'], 'by': '_board', 'to': None,
                             'text': '主线任务 #%s（tier=main）待领——新主线优先，辅助任务让路，空闲即领'
                                     % _board_summarize_nos(main_added),
                             'ts': now})
                main_pinned = True
        _cc._bump_board_watermark(t)
        sweep_acts = _board_sweep_locked(team_id, t, b)   # v11.1 防卡死惰性巡检（锁内尾部）
    _cc._save_teams()   # 【不丢的关键】批量落盘
    _cc._archive(team_id, 'board', codename,
                 '【派任务×%d】#%s（看板总量 %d）' % (len(added), _board_summarize_nos(added), total))
    _cc._board_notify_peers(team_id, codename,
                            '【看板】%s 批量派了 %d 个任务（#%s，总 %d 件）；'
                            'auto_assign 开启：主线(tier=main)最优先/高优先级/已解锁者先发，各自 collab(action=task_claim) 自动领活'
                            % (codename, len(added), _board_summarize_nos(added), total))
    main_tip = ''
    if main_added:
        main_tip = ('主线任务 #%s 已入队（tier=main）——新主线优先于辅助：在办辅助者可收口后转领，'
                    '空闲者即领%s' % (_board_summarize_nos(main_added),
                                      '，已钉黑板钉区' if main_pinned else '（钉区已满未钉，耳流为准）'))
        _cc._board_notify_peers(team_id, '_board', '【看板·主线】%s' % main_tip)
    return {'ok': True, 'added': added, 'main_added': main_added, 'total': total,
            'auto_assign': bool(auto_assign),
            'sweep': sweep_acts,
            'tip': '任务已落盘不丢；成员 collab(action=task_claim) 领活 → 干完 task_report(可带 artifacts 产物锚点) → 任 3 位同伴 task_review(pass) 即自动打✓（同伴≤3 时全同伴审）'
                   + ('；' + main_tip if main_tip else '')}


def board_claim(team_id, codename):
    """领活：auto_assign=True 自动发 queued 最早一条；已有 in_progress 拒绝再领（防抢活刷屏）。
    返回 {'ok', 'task': {...}|None, 'tip', 'all_completed'?}
    【v43 项目经理不领活 2026-12-01 alpha·用户令「传话筒(项目经理)本身不干活」】
    组档案 hub=项目经理（大模型总台：分配+播报）；工具层 board_claim 对项目经理拒绝，
    专职拆解用户消息为任务(task_add)+进度播报(say)，绝不抢占一线组员的活。"""
    _cc._require_on()
    with _cc._lock:
        t = _cc.teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            raise PermissionError('成员已退场（D8）：退者不能领活')
        if str(t.get('hub') or '').strip().lower() == codename:
            raise PermissionError('你是本组项目经理（hub）：只分配+播报不领活——'
                                  '用 collab(action=task_add) 拆解派单、collab(action=say) 播报进度')
        b = ensure_board(t)
        # v11.1：防卡死惰性巡检（锁内入口；提醒/回池动作随返回值带出）
        sweep_acts = _board_sweep_locked(team_id, t, b)
        mine = [x for x in b['tasks'] if x['assignee'] == codename and x['status'] == 'in_progress']
        if mine:
            x = mine[0]
            _board_backfill(x)
            _cc._bump_board_watermark(t)
            # 【v35 收敛单次落盘 2026-11-30】重复领活是只读语义（返回已有任务、状态未变），
            # 旧版这里多落一次盘纯写放大；真变更分支（下方领活成功）收尾才写。
            return {'ok': True, 'task': _board_task_pub(x), 'sweep': sweep_acts,
                    'tip': '你已有在办任务 #%d「%s」，先 task_report 交活再领下一件' % (x['no'], x['title'][:40])}
        nxt = _pick_next(b)
        if nxt is None:
            pend = [x for x in b['tasks'] if x['status'] == 'pending_review']
            if pend:
                return {'ok': True, 'task': None, 'sweep': sweep_acts,
                        'tip': '暂无可领新任务；有 %d 件在等审核——你是评审人：collab(action=task_review, no=%d, verdict=pass|fail)'
                               '（攒够 3 票即打✓，同伴≤3 时全同伴审；fail 一票否决打回）' % (len(pend), pend[0]['no'])}
            if b['tasks'] and all(x['status'] == 'completed' for x in b['tasks']):
                return {'ok': True, 'task': None, 'all_completed': True, 'sweep': sweep_acts,
                        'tip': '🎉 看板任务全部完成（%d 件均达审核票数打✓）' % len(b['tasks'])}
            return {'ok': True, 'task': None, 'sweep': sweep_acts,
                    'tip': '暂无可领任务（等派单 collab(action=task_add)；若有任务被依赖锁定，解锁后可领）'}
        _board_backfill(nxt)
        nxt['status'] = 'in_progress'
        nxt['assignee'] = codename
        nxt['claim_at'] = _cc._now()
        nxt['stall_notified'] = []   # v11.1 换人重领重新计时（防旧账连坐秒踢）
        nxt['stall_kicks'] = 0
        task_pub = _board_task_pub(nxt)
        _cc._bump_board_watermark(t)
    _cc._save_teams()
    _cc._archive(team_id, 'board', codename, '【领活】#%d「%s」' % (nxt['no'], nxt['title'][:50]))
    _cc._board_notify_peers(team_id, codename,
                            '【看板】%s 领走 #%d「%s」（in_progress）' % (codename, nxt['no'], nxt['title'][:40]))
    _tier_tag = '【主线任务】' if nxt.get('tier') == TIER_MAIN else ''
    return {'ok': True, 'task': task_pub, 'sweep': sweep_acts,
            'tip': '%s领活成功，开干；完成后 collab(action=task_report, no=%d, text=做了什么+证据, artifacts=产物锚点)'
                   '——之后任 3 位同伴 task_review(pass) 即打✓（同伴≤3 时全同伴审）' % (_tier_tag, nxt['no'])}


def board_report(team_id, codename, no, text, artifacts=None):
    """交活：in_progress 且 assignee=本人 → pending_review，写 result；可附产物锚点 artifacts；
    推全组待审提醒。返回 {'ok', no, status, reviewers, wake_targets}（wake_targets=工具层据此投 monitor 唤醒）"""
    _cc._require_on()
    text = str(text or '').strip()
    if not text:
        raise ValueError('task_report 需要 text（做了什么+证据）')
    if len(text) > BOARD_RESULT_MAX:
        raise ValueError('result 超长 %d>%d' % (len(text), BOARD_RESULT_MAX))
    arts = _norm_artifacts(artifacts)
    with _cc._lock:
        t = _cc.teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            raise PermissionError('成员已退场（D8）：退者不能交活')
        b = ensure_board(t)
        x = _board_find(b, no)
        if x['assignee'] != codename:
            raise PermissionError('任务 #%d 承办人是 %s，不是你——不能替别人交活' % (x['no'], x['assignee']))
        if x['status'] != 'in_progress':
            raise ValueError('任务 #%d 状态=%s，只有 in_progress 可交活' % (x['no'], x['status']))
        others = [c for c in t['members'] if c != codename]
        x['status'] = 'pending_review'
        x['done_at'] = _cc._now()
        x['result'] = text
        x['reviews'] = {}   # 重交清空旧票（返工场景重新计票）
        if arts:
            x['artifacts'] = arts   # v11.1 产物锚点落卡
        _cc._bump_board_watermark(t)
        task_no, task_title = x['no'], x['title']
    _cc._save_teams()
    _cc._archive(team_id, 'board', codename,
                 '【交活】#%d「%s」→ 待全组审核%s' % (task_no, task_title[:40], _fmt_artifacts(arts)))
    _cc._board_notify_peers(team_id, codename,
                            '【看板·待审】%s 交活 #%d「%s」：%s%s——任 3 位同伴 collab(action=task_review, no=%d, verdict=pass) 即打✓'
                            '（同伴≤3 时全同伴审；任何人 fail 即打回返工）'
                            % (codename, task_no, task_title[:30], text[:120], _fmt_artifacts(arts), task_no))
    return {'ok': True, 'no': task_no, 'status': 'pending_review',
            'reviewers': others,
            'tip': '已交活等审：攒够 %d 张 pass 即 completed 打✓（同伴多时其余同伴不必再投）'
                   % min(len(others), _cc.REVIEW_REQUIRED_PASSES)}


def _board_find(b, no):
    try:
        no = int(no)
    except (TypeError, ValueError):
        raise ValueError('任务号 no 必须是整数（收到 %r）' % no)
    for x in b['tasks']:
        if x['no'] == no:
            return x
    raise KeyError('任务 #%d 不存在（看板共 %d 件）' % (no, len(b['tasks'])))


def board_review(team_id, reviewer, no, verdict, text='', score=None):
    """审活：verdict=pass/fail。
    —— pass：登记票；攒够 min(同伴数,3) 张 pass → completed（打✓）+ 全组广播「下一件可领」；
    —— fail：任务打回 in_progress（返工 rework_count+1、票清空），通知承办人修复（一票否决保留）。
    防线：不能审自己承办的任务（自审无效）；只有 pending_review/completed 可审（跳审不可能）。
    【v50 3票封顶制】同伴≥3 时 3 张 pass 即过，其余同伴无需再投；同伴<3 时全部同伴通过。
    返回含 _wake_assignee=True 时工具层向承办人投 monitor 唤醒（打回即拉人返工）。"""
    _cc._require_on()
    verdict = str(verdict or '').strip().lower()
    if verdict not in ('pass', 'fail'):
        raise ValueError('verdict 只能 pass/fail')
    text = str(text or '').strip()
    if len(text) > BOARD_REVIEW_MAX:
        raise ValueError('审核意见超长 %d>%d' % (len(text), BOARD_REVIEW_MAX))
    if verdict == 'fail' and not text:
        raise ValueError('verdict=fail 必须附原因 text')
    if score is not None:
        try:
            score = int(round(float(score)))
        except (TypeError, ValueError):
            raise ValueError('score 必须是 0~100 的数字')
        if not (0 <= score <= 100):
            raise ValueError('score 必须在 0~100 之间（收到 %s）' % score)
    completed = False
    with _cc._lock:
        t = _cc.teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        rv = t['members'].get(reviewer)
        if not rv:
            raise KeyError('成员不存在: %s' % reviewer)
        if rv['left'] is not None:
            raise PermissionError('审核人已退场（D8）')
        b = ensure_board(t)
        x = _board_find(b, no)
        if x['assignee'] == reviewer:
            raise ValueError('任务 #%d 是你承办的，不能自审（须同伴交叉审核）' % x['no'])
        if x['status'] not in ('pending_review', 'completed'):
            raise ValueError('任务 #%d 状态=%s 不可审（须先 task_report 进入待审；不允许不审就过）'
                             % (x['no'], x['status']))
        # 【v52 审核分母一致性·echo 2026-12-04】others 原先不过滤退场成员（left 非空），
        # 与通道侧 done 门禁的 peers_alive（collab_channel 3381 行，left is None 过滤）不对称：
        # 5 人组 2 人退场 → others=4 → needed=3，但能投票的在场同伴只剩 2 人 → pending_review
        # 永远攒不够票 = 死锁（唯一解锁靠 fail 打回清票，而 fail 恰好也要别人投）。
        # 幽灵豁免机制（未回绑+2次插话无回应+组龄>5min）通道侧已有，看板侧体量小暂不引入，
        # 仅在 needed 计算前过滤退场者，与通道侧口径对齐。
        others = [c for c, v in t['members'].items() if c != x['assignee'] and v['left'] is None]
        if not others:
            raise ValueError('无在场同伴可审（单人组或其余成员均已退场）——任务 #%d 交由父对话收口自查或等同伴归来补审'
                             % x['no'])
        if reviewer not in others:
            raise ValueError('承办人 %s，审核人只能是其余成员' % x['assignee'])
        x['reviews'][reviewer] = {'verdict': verdict, 'text': text, 'ts': _cc._now(), 'score': score}
        _cc._bump_board_watermark(t)
        # 【v50 3票封顶制 2026-12-04 用户令「无论多少人,任何三个人投票没问题即可；不足三个人
        # 就全队其他人给他投票即可」】看板审核从 v11 全员决改为 3 票封顶：
        # needed = min(同伴数, REVIEW_REQUIRED_PASSES=3)；20人组只需 3 张 pass 即打✓，
        # 后半段不再排队投票；2人组自然退化为全票(2/2)。fail 一票否决保留不动
        # （fail 票在上方分支即时打回清票，故 pending_review 期票箱里只可能是 pass）。
        needed = min(len(others), _cc.REVIEW_REQUIRED_PASSES)
        pass_cnt = sum(1 for c in others
                       if (x['reviews'].get(c) or {}).get('verdict') == 'pass')
        all_pass = pass_cnt >= needed
        assignee = x['assignee']
        if verdict == 'fail':
            # 打回返工：状态回 in_progress（承办人修完重新 report，票清空重投）
            x['status'] = 'in_progress'
            x['rework_count'] = int(x.get('rework_count') or 0) + 1
            x['reviews'] = {}
            msg = ('【看板·打回】#%d「%s」被 %s 打回：%s——承办人 %s 修复后 task_report 重交'
                   % (x['no'], x['title'][:30], reviewer, text[:100], assignee))
            completed = False
        elif all_pass:
            # 票数达标（3票封顶）→ 打✓ completed；解锁依赖它的任务 + 生成收口汇总
            x['status'] = 'completed'
            x['completed_at'] = _cc._now()
            unlocked = []
            for y in b['tasks']:
                _board_backfill(y)
                if y['status'] == 'queued' and y.get('depends_on') and x['no'] in y['depends_on']:
                    y['locked_reason'] = None
                    unlocked.append(y['no'])
            _board_summary_locked(b)
            msg = ('【看板·✓完成】#%d「%s」审核通过打✓（%s）%s；下一件任务 collab(action=task_claim) 继续领'
                   % (x['no'], x['title'][:30],
                      '3票封顶满额' if len(others) >= _cc.REVIEW_REQUIRED_PASSES else '全同伴通过',
                      ('；解锁任务 #%s' % _board_summarize_nos(unlocked) if unlocked else '')))
            completed = True
        else:
            waiting = [c for c in others if c not in x['reviews']]
            msg = ('【看板】#%d 审核票 %d/%d（%s 已过）；还差 %d 票达标（同伴多时只需 3 票，其余同伴不必再投）'
                   % (x['no'], pass_cnt, needed, reviewer, needed - pass_cnt))
        task_no, task_title, task_status = x['no'], x['title'], x['status']
    _cc._save_teams()
    _cc._archive(team_id, 'board', reviewer,
                 '【审活】#%d %s%s：%s' % (task_no, '通过' if verdict == 'pass' else '打回',
                                          ('（%d分）' % score) if score is not None else '', text[:100]))
    _cc._board_notify_peers(team_id, reviewer, msg)
    return {'ok': True, 'no': task_no, 'verdict': verdict,
            'task_status': task_status, 'completed': completed,
            'reviews': {c: v.get('verdict') for c, v in x['reviews'].items()},
            'assignee': assignee,
            'tip': ('审核票满 %d 张，任务已打✓ completed；继续 task_claim 领下一件' % needed if completed else
                    ('已打回返工，承办人 %s 修复后重交（已投唤醒）' % assignee if verdict == 'fail'
                     else '票已登记，攒够 %d 张 pass 即自动打✓（同伴多时其余同伴不必再投）' % needed)),
            '_wake_assignee': (verdict == 'fail')}


def _board_task_pub(x, tasks=None):
    """对外发布的任务快照（reviews 只透 verdict 摘要，result 截 200 字防爆量；v11.1 补编排/锚点字段）。
    tasks=全量任务列表时才计算 dep_locked（依赖未解锁标记）"""
    pub = {'no': x['no'], 'title': x['title'], 'detail': x.get('detail') or '',
           'status': x['status'], 'assignee': x.get('assignee'),
           'priority': int(x.get('priority') or 0),
           'tier': str(x.get('tier') or TIER_AUX),
           'depends_on': list(x.get('depends_on') or []),
           'artifacts': list(x.get('artifacts') or []),
           'stall_kicks': int(x.get('stall_kicks') or 0),
           'rework_count': x.get('rework_count') or 0,
           'reviews': {c: v.get('verdict') for c, v in (x.get('reviews') or {}).items()},
           'result_head': str(x.get('result') or '')[:200]}
    pub['dep_locked'] = (_dep_blocked(x, tasks) if tasks is not None else None)
    return pub


def board_list(team_id):
    """看板全景（status/前端面板用，只读）"""
    _cc._require_on()
    with _cc._lock:
        t = _cc.teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        b = ensure_board(t)
        tasks = b['tasks']
        pub_tasks = [_board_task_pub(x, tasks) for x in tasks]
        stats = {}
        for x in tasks:
            stats[x['status']] = stats.get(x['status'], 0) + 1
        summary = b.get('summary')
        if not summary and tasks and all(x['status'] == 'completed' for x in tasks):
            summary = _board_summary_locked(b)   # v11.1 兜底：老看板全完成但无汇总时现算（只读轮询也可接受）
        return {'ok': True, 'team_id': team_id, 'auto_assign': bool(b.get('auto_assign', True)),
                'total': len(pub_tasks), 'stats': stats, 'tasks': pub_tasks, 'seq': b.get('seq', 0),
                'summary': summary}


def board_feed_data(team_id):
    """前端面板轮询数据源（只读；组不存在返回 ok=False 不炸，同 feed 降级纪律）"""
    try:
        return board_list(team_id)
    except PermissionError as e:
        return {'ok': False, 'error': str(e)}
    except KeyError as e:
        return {'ok': False, 'error': str(e)}
