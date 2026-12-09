#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
collab - 协作通气工具（v3.2 三 action + v4.1 父子收口：done / collect）

隔离方案（v3.2 裁决）：预演期临时注册与正式版同表同文件（tools/__init__.py
扫描本目录自动注册，get_handler 重扫免重启生效）；隔离靠 server/collab_channel.py
的 feature flag——flag 关闭时本工具 handle 一律拒绝工作（ok=false），
等价"注册表零残留"。转正后由前端 categories.js 启用数组收编 + flag 常开。

consumes: server/collab_channel.py（纯旁挂，标准库 only）
"""
import json  # v6.3 下线唤醒：_wake_member 投 monitor_queue 的 data 序列化
import os
import sys
import time  # v6.3 下线唤醒：_wake_member L127 时间戳（缺它 NameError: name 'time' is not defined——alpha 2026-11-25 实测发现，bravo 修）

# 【v9.0 秒达节流·alpha 2026-12-01·用户令「AI发出消息更快,立刻下一次请求就附带,秒达」】
# say 广播/定向后的主动投窗节流表（内存态，重启清空无害）：key=team|目标|发送方 →
# 上次投窗毫秒时间戳；同目标 60s 内只投一次，防高频 say 刷爆 monitor 队列。
# inject 不进此表（打断性消息，条条必投）。
_INSTANT_SAY_THROTTLE = {}
_INSTANT_SAY_THROTTLE_MS = 60000
# 【v45 复发闸·方案§2】同 (team|from|to|文案) 15min 内投窗计数（内存态，重启清空无害）：
# 第 3 次起 _wake_member 弃投（skipped='recurred'）——inject 秒达/deferred 挂起投窗共用此闸。
_RECUR_GATE = {}
_RECUR_GATE_MS = 900.0   # 15 分钟窗口（秒）

# server/ 与 plugins/route.collab 都不在默认 sys.path（工具后端跑在项目根包里），手动补
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
for _p in (os.path.join(_ROOT, 'server'),
           os.path.join(_ROOT, 'plugins', 'route.collab')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import collab_channel as cc  # noqa: E402


def _fresh_cc():
    """【v4.7 热同步】collab_channel.py 源文件 mtime 变了就自动 reload——
    免「工具层热生效、通道层缓存旧版」的不对称（charlie 2026-11-24 wakeup 实测发现：
    collab.py 新分支已生效而 cc.wakeup 报 no attribute，根因即本模块缓存）。
    【bravo 修 2026-11-24】unbound 局部坑真修：旧写法 `cc = importlib.reload(cc)` 让函数内
    出现对 cc 的赋值 → cc 被编译为局部变量 → mtime 未变不走 reload 分支时 return cc
    直接 UnboundLocalError（首次调用能过、第二次起全组协作工具瘫痪）。
    改用 global 声明 + reload 原地生效不接收返回值（importlib.reload 本就地更新模块）。"""
    global cc
    try:
        p = os.path.join(_ROOT, 'plugins', 'route.collab', 'collab_channel.py')
        m = os.path.getmtime(p)
        if m != getattr(_fresh_cc, '_m', 0):
            import importlib
            importlib.reload(cc)
            _fresh_cc._m = m
    except Exception:
        pass
    return cc


TOOL_NAME = 'collab'

TOOL_SCHEMA = {
    'name': 'collab',
    'description': ('多路协作报话（旧称通气；👥协作师小组专用：组内多个 AI 窗互相播报进展、互不同步卡死）。'
                    '只有当你被派出为「协作师」成员时才可用——此时你的对话协议头里写了 team（组名）和 codename（本窗代号），'
                    '普通单窗对话没有小组上下文，调用无意义。廿七个 action（多出 collect=拉全组done账本汇总；ack_ear=耳令牌per-lane回执；'
                    'wakeup=组停未完成时唤醒重组继续干到完成/组被清档时带 peers+task 自救重建；note=笔·全组便签；peek=眼·轻量瞄全组一眼；'
                    'duties=查本人未清义务（未回应插话/待审/待收口，任意时刻可查）；standby=收口后登记待命不脱网（同伴 inject 经 monitor 拉回场）；'
                    '【v8.0 AI 自主建组】create=任意对话内直接建组（见下）；'
                    '【v7.0 动态入组·用户令「随时可加新协作师/沟通无处不在」】groups=列出全部活组（AGI 种子自主发现协作现场），'
                    'join=随时加入活组（自动发耳令牌+全组广播入组通告；任何人/任意窗可用，不必等父对话派出）：'
                    'collab(action=groups) → collab(action=join, team=组id, codename=新代号) 两步入伙；'
                    '【v8.0 AI 自主建组·用户令「多个协作小组共同开工」】create=任意对话内直接建组（task 必填，size=1~30 可选，'
                    '返回协议头后同伴 join 入伙），父对话派组(dispatch)之外的正门；'
                    '【v8.1 历史可读】history=读协作档案（往来长期落盘 private/记忆/协作档案/<team_id>/transcript.md，'
                    '组清档/重启后仍在）：team 空=列出全部有档案的组（新协作师上手第一入口），'
                    'team=组id=读该组往来尾部 limit 行（默认80，范围10~400）；'
                    '【v12 体检器官·用户战略令「永不孤立」2026-11-28】health=通道健康自愈体检（纯只读零副作用）：'
                    'team 空=全站巡检（flag/注册表全组存活/TTL余量/悬空插话数/待审任务/档案盘清点），'
                    'team=组id=组内体检单（成员状态/义务数/卡点/看板统计）——孤立先可见才能自愈：'
                    '疑似孤立（插话没人回/组停了/同伴失联）先 health 体检拿信号，再按处方 wakeup/join/ack 自救；'
                    'say=报话播报（≤2000字，只播结论不提问；每轮至多1条，每分钟至多6条）——'
                    'to=代号可定向单人；need_ack=false 为通知类不要求对方回执（默认 true 需回执）；'
                    'msg_type=消息类型（progress进度/review审核/question提问/error错误），'
                    'severity=级别（normal普通/warning警告/error错误），错误与审核结论会被显著标记方便同伴排错；'
                    '② ack=收到回执（要点复诵；标【需回执】的 say 和定向插话必须回，插话带 ref）；'
                    '③ inject=定向插话（配合 to，强制唤醒对方并等真实回馈）；'
                    '④ review=互审核（配合 target=被审同伴代号、verdict=pass/fail、fail 必附原因 text、可选 score=0~100 分低分自动提醒被审人）——'
                    '交付前同伴必须互审通过（插话令）；'
                    '⑤ done=完成上报：干完活（且同伴审过）后调用，text 写清「做到了什么+产物在哪」；'
                    '组任务本身没有任何可审之物时（纯打招呼/在线报到/链路连通确认）不必发审票，直接 done——'
                    '系统按组任务原文自动判定，无交付物即免审放行并留痕；有代码/文件/文档改动、方案、结论、答案一律照常互审；'
                    '⑥ set_ear=耳挡展示位（v8.5 全自动耳：听恒开，0 自动归 1）；'
                    '⑦ status=查看小组现状（成员/挡位/回执实况/互审状态）。'
                    '【v11 任务看板（用户令 2026-11-28「一次性丢20个任务也不丢,团队自动挨个完成」+ v50 3票封顶制 2026-12-04「任3票通过即打✓,同伴不足3人时全同伴审」）】'
                    'task_add=批量派任务（tasks=[{title,detail?}] 一次最多50条,落盘不丢,全组耳流广播）；'
                    'task_claim=领活（自动发最早 queued 一件,一人一件防抢,干完才能领下一件）；'
                    'task_report=交活（no+text=做了什么+证据 → 进待审,自动提醒全员来审）；'
                    'task_review=审活（no+verdict=pass/fail,fail 必附原因；全员 pass 才自动打✓ completed,'
                    '任何人 fail 即打回返工并自动唤醒承办人；不能审自己承办的；不允许不审就过）；'
                    'task_board=看板全景（各任务状态/审核票/统计）。'
                    '看板用法口诀：父对话 task_add 批量丢活 → 成员 task_claim 挨个领 → 干完 task_report → '
                    '任 3 位同伴 task_review(pass) 即打✓（同伴≤3 时全同伴审）→ 打✓自动广播领下一件。'
                    '纪律：say 只写「我做到了什么/我要转向什么」，让同伴无需读你全文就能接上进度；'
                    'team/codename 必须原样抄自协议头，不要自己编造。'),
    'parameters': {
        'type': 'object',
        'properties': {
            'action': {'type': 'string', 'enum': ['say', 'ack', 'inject', 'review', 'done', 'set_ear', 'status', 'collect', 'ack_ear', 'wakeup', 'note', 'unpin', 'peek', 'groups', 'join', 'duties', 'standby', 'create', 'history', 'health', 'verify', 'task_add', 'task_claim', 'task_report', 'task_review', 'task_board', 'gc'],
                       'description': 'say=报话播报；ack=收到回执；inject=定向插话（配合 to）；review=互审核（配合 target+verdict）；done=完成上报（须同伴审过）；set_ear=调整旁听挡位（配合 level）；status=查看小组现状；collect=拉全组done账本汇总（收口用）；ack_ear=耳令牌per-lane回执；wakeup=团队被停但活没干完时成员唤醒重组继续干到完成（用户令 2026-11-24）；组档案被父对话清档时可带 peers+task 自救重建原组、脱离父对话互唤（v6.2 用户令「子对话可以互相随时唤醒,不需要父亲」）；note=笔·记一笔进全组便签让其他人顺便看到（hear 自动注入+status 可查）；peek=眼·轻量看全组状态一眼（成员状态行+便签+未回应插话数，动笔前先瞄一眼）；groups=列出全部活组（AGI 种子自主发现协作现场的第一入口，team/codename 可空）；join=随时加入活组/自主扩员/身份重建（自动签发耳令牌+全组广播入组通告）；verify=交付验证（配合 files+verify_mode：通道代跑语法/静态/接线/绕过回归/门禁五档检查，结果作 review/done 的验收证据【v50/v51】）——五件套：耳听hear/嘴说say/眼看peek/笔记note/口哨wakeup+双器官groups/join+义务/待命/建组三扩展+看板五动作+health体检+幽灵组GC（gc=幽灵组垃圾回收：dry_run 报告误建空组清单，confirm=true 才真删）【v12.1】'},
            'team': {'type': 'string', 'description': '组 id——原样抄自你对话开头的协作协议头（如 collab_1795487345210_df3d），不要自己编造；groups 动作可空'},
            'codename': {'type': 'string', 'description': '本窗在组内的代号——原样抄自协议头（北约音标池 alpha…zulu（26 音标+4 扩展位，v30 扩容至 30 席）之一），身份标识，填错等于替别人发言；groups 动作可空；create 动作可指定创建者代号'},
            'text': {'type': 'string', 'description': 'say 的内容：结论/转向提要（≤2000字，不提问）。例：「bravo 已完成登录接口改造，conftest 夹具在 tests/conftest.py L45，charlie 前端联调可直接用」'},
            'to': {'type': 'string', 'description': '定向同伴代号（say/inject/note 用）：say(to=bravo)=只有 bravo 听到；inject(to=bravo)=插话进 bravo 对话并强制唤醒；note(to=bravo)=定向留条，只有 bravo 会在 hear 旁听里看到'},
            'need_ack': {'type': 'boolean', 'description': 'say 是否需要同伴回执（默认 true）：false=通知类播报，对方收到即送达记录、不必回「收到」，防乒乓'},
            'msg_type': {'type': 'string', 'enum': ['progress', 'review', 'question', 'error'],
                         'description': 'say 消息类型（默认 progress）：progress=进度；review=审核结论；question=提问求助；error=错误报告——同伴按类过滤排错'},
            'severity': {'type': 'string', 'enum': ['normal', 'warning', 'error'],
                         'description': 'say 级别（默认 normal）：warning=警告；error=错误（注入带【错误】标记，同伴一眼定位谁出了问题）'},
            'ref': {'type': 'string', 'description': 'ack 的引用目标：收到定向插话时原样回传插话里的 ref（如 inj-bravo-3）；普通 say 回执可省略'},
            'peers': {'type': 'array', 'items': {'type': 'string'}, 'description': '（wakeup 自救重建用）同伴代号清单，如 ["alpha","charlie"]，不含自己——组档案被父对话清档后，带此参数+task 可脱离父对话按原组 id 重建组继续互唤'},
            'task': {'type': 'string', 'description': '（wakeup 自救重建用）任务简述——重建组时登记任务目标，同伴 hear 恢复后知道继续干什么'},
            'host': {'type': 'string', 'description': '（create/wakeup 自救重建用，【i内核后台化·阶段2】bravo 2026-12-04）宿主线路标记：空=前台对话窗（默认，现状不变）；ikernel=i内核无头承载（成员不绑 chat_id，由 server 端无头窗引擎跑 agent loop）。仅记标记不改协作行为'},
            'target': {'type': 'string', 'description': 'review 的被审同伴代号（组内任一在场同伴代号）'},
            'verdict': {'type': 'string', 'enum': ['pass', 'fail'],
                        'description': 'review 结论：pass=通过（放行 TA 交付，v50 起必须附 text 证据：你运行/抽查了什么，可引用 verify 结果）；fail=打回（必须附 text 原因）'},
            'score': {'type': 'integer',
                      'description': '（review 用，可选）0~100 评分：让被审人心里有数；分数落往来流/被审人耳流/档案，<80 分被审人自动收「请自查改进」提醒；不带=不评分'},
            'level': {'type': 'integer', 'description': 'set_ear 的挡位展示值：0 自动归 1（v8.5 全自动耳，听恒开不关）；1=提要（默认）'},
            'token': {'type': 'string', 'description': 'ack_ear 用：协议头「耳令牌」原样回传（per-lane 回执校验，勿修改）'},
            'note': {'type': 'string', 'description': '（join 入组留言用）≤120字，随入组通告全组广播，可空；全组便签另用 action=note 配 text'},
            'size': {'type': 'integer', 'description': '（create 建组用）组规模 1~30，默认 3——除创建者外其余为空槽，同伴随时 collab(action=join, team=组id, codename=新代号) 入伙'},
            'limit': {'type': 'integer', 'description': '（history 用）读档案尾部行数，默认 80，范围 10~400'},
            'filter': {'type': 'string', 'description': '（history 用，可选）【G2 bravo 2026-12-03】关键词过滤：只返回档案中包含该关键词的行（尾部≤limit 行），免拉全档原文烧上下文——如 filter=commit 定位入库记录、filter=审票 找投票往来；未传=原样读尾部'},
            'tasks': {'type': 'array', 'items': {'type': 'object'},
                      'description': '（task_add 批量派任务用）[{title, detail?, priority?, depends_on?, artifacts?}] 数组，1~50 条/次、单组上限 200；落盘不丢；priority=0~9（大=先做），depends_on=依赖任务号数组（全 completed 才解锁），artifacts=产物锚点（≤12条）'},
            'no': {'type': 'integer', 'description': '（task_report/task_review 用）任务号，来自 task_claim/task_board 返回的 no'},
            'artifacts': {'type': 'array', 'items': {'type': 'string'},
                          'description': '（task_report 交活用，可选）产物锚点数组（文件路径/commit号/URL/截图路径），≤12 条×300字，进任务卡与归档，看板卡 📎 可见'},
            'auto_assign': {'type': 'boolean', 'description': '（task_add 用，默认 true）自动派活：成员 task_claim 即自动领走最早 queued 任务'},
            'confirm': {'type': 'boolean', 'description': '（gc 用，默认 false）false=dry_run 只报告幽灵组清单不动数据；true=确认真删并落盘（写操作，须 flag 开）'},
            'mode': {'type': 'string', 'description': '（gc 用，默认 ghost）ghost=清零往来空壳幽灵组（v12.1 原语义不变）；done=清已完结组（须带 team_ids 显式点名防误删，判据=全员 done_at 非空，transcript 档案保留 history 仍可读）【v12.3】'},
            'team_ids': {'type': 'array', 'items': {'type': 'string'}, 'description': '（gc mode=done 用）要清理的已完结组 id 显式清单；不满足判据的组进 skipped 附 reason 不静默跳过'},
            'quality': {'type': 'object',
                        'description': '（done 用，可选）【v40 L3 质量分·bravo 2026-12-02；v50 增 verify 轴】四轴自报 {what,artifacts,self_score,verify}：what=做了什么(≤300字)；artifacts=产物在哪(≤300字，文件/commit/URL)；self_score=质量自评 0~100（整数，自动钳位）；verify=验收方式(≤300字，跑过的命令与结果，可引用 collab(action=verify) 的结论)。collect 收口时汇总出组级 quality_summary；不带则不产分不惩罚（轻交付/免审交付不打扰）'},
            'files': {'type': 'array', 'items': {'type': 'string'},
                      'description': '（verify 交付验证用）本次改动的文件清单（相对仓库根如 tools/coding/backend/run.py，或绝对路径），≤12 个/次'},
            'verify_mode': {'type': 'string', 'enum': ['syntax', 'lint', 'gate', 'wire', 'poc'],
                            'description': '（verify 用，默认 syntax）syntax=语法/JSON 解析（秒级零副作用）；lint=ruff 内建 F 规则查未定义名/未用导入（静态抓 NameError 类缺陷，如漏 import）；wire=接线检查（改动文件公开 def/class 全仓零引用→疑似死原语，治修一半）；poc=绕过回归（跑 tests/test_bypass_poc.py，应绿区红=死修复复发）；gate=全仓门禁 scripts/run_checks.py --quick（数分钟，兜底用）'},
            'min_age_sec': {'type': 'number', 'description': '（gc 用，默认 600）组龄门槛秒数：低于此龄的空组不判幽灵（宁漏勿杀防误杀在建组）'},
        },
        'required': ['action'],
        # v4.7 枚举提示（描述头部同步，防 schema 与实现漂移；v7.0 alpha 2026-11-24 对齐 14 动作全集）
        '_actions_doc': 'say/ack/inject/review/done/set_ear/status/collect/ack_ear/wakeup/note/peek/groups/join/duties/standby/create/history/health/verify/task_add/task_claim/task_report/task_review/task_board（wakeup=团队被停但活没干完时成员唤醒重组继续干到完成；note=笔·全组便签；peek=眼·轻量看全组一眼；groups=列出全部活组（失忆自查入口，team/codename 可空）；join=随时加入活组/扩员/身份重建；duties=查本人未清义务；standby=收口后登记待命；create=任意对话内直接建组【v8.0】；history=读组往来档案/列全部档案组【v8.1】；health=通道健康体检/全站巡检【v12 永不孤立】；review 可带 score=0~100 评分【v8.2：分数进往来流+被审人耳流，<80 自动附自查提醒】，v50 起 pass 必须附 text 验证证据；verify=交付验证【v50 2026-12-04】（files=[改动文件]+verify_mode=syntax/lint/wire/poc/gate 五档，通道代跑并落 verify_log，代码类交付收口前先跑、结果贴进 review/done 的 text；wire=查死原语、poc=绕过回归【v51】）；v11 任务看板五动作：task_add 批量派活(≤50/次落盘不丢)/task_claim 自动领活(一人一件)/task_report 交活/task_review 3票封顶审核(任3位同伴 pass 即打✓,同伴≤3时全同伴审,fail 打回+自动唤醒承办人)/task_board 看板全景；【v11.1 自治补强 2026-11-28】task_add 支持 priority(0~9 大=先做)/tier(main=主线任务恒优先+自动钉黑板, aux=辅助默认, v48 主/辅分级)/depends_on(依赖任务号数组,全 completed 才解锁,未解锁带 locked_reason 跳过不卡队)；task_report 支持 artifacts(产物锚点≤12条,进任务卡与归档)；全板 completed 自动生成 summary(task_board 可查)；防卡死：in_progress 超30min提醒、累计2次强制回池换人(惰性巡检不加进程)；gc=幽灵组垃圾回收【v12.1】：dry_run 报告误建空组（task空+say/done/note/inject四日志全零+全员无chat_id+组龄≥min_age_sec 四判据宁漏勿杀），confirm=true 才真删——五件套耳说看记哨+双器官groups/join+义务/待命/建组三扩展+看板五动作+health体检+幽灵组GC',
    },
}


def _ctx_chat_alive(ctx, chat_id):
    """窗存活校验【alpha 2026-11-28 死信根治⑤】口径对齐 collab_channel._chat_alive /
    plugins/collab-watchdog 同名函数：sessions 表查得到=活窗；查询失败=无法判定 →
    返回 True 放行（宁可误投不可误杀）。
    锁审计：短持 ctx.db_lock 只读 SELECT（与 _wake_member 投窗 INSERT 同一把锁，
    校验在投窗前独立完成、锁内无 IO 重入），无嵌套无自死锁。"""
    try:
        with ctx.db_lock:
            conn = ctx.get_db()
            try:
                return conn.execute('SELECT 1 FROM sessions WHERE id = ?',
                                    (str(chat_id or '').strip(),)).fetchone() is not None
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
    except Exception:
        return True


def _summon_member(ctx, team, from_codename, to_codename, task_text=''):
    """【v8.2 空槽/死窗降级召唤 2026-11-30】_wake_member 的兜底：名册 chat_id 空槽或死窗时
    不再硬报错终止，改为黑板钉降级召唤（信箱模式而非信使模式）——目标成员任何一次上线
    （任意 collab 请求经报到钩子自动重绑新窗 id）都能看到钉，届时再 wakeup 即可正常投窗。
    锁审计：cc.note 内部持 cc._lock（RLock 可重入，安全）；本函数不新建任何锁。"""
    try:
        cc.note(team, from_codename,
                '【降级召唤·%s→%s】你的对话窗不在名册（chat_id 空槽/死窗已解绑），同伴叫你回场：'
                '请 collab(action=join, team=%s, codename=%s) 报到绑定；任务上下文：%s'
                % (from_codename, to_codename, team, to_codename,
                   str(task_text or '').strip()[:120]),
                pin=True)
    except Exception:
        pass
    return {'ok': True, 'to': to_codename, 'queued': False, 'degraded': True,
            'hint': '目标成员 chat_id 空槽/死窗，已降级为黑板钉召唤（pin 置顶）：'
                    '他任何一次上线都会看到钉并自动重绑窗 id，届时再 wakeup 即可正常投窗'}


def _away_brief(team, to_codename):
    """【v39 上限提升④·用户令「全部做一下」】离场期间组内增量摘要（供唤醒文案拼接）。
    调通道层 away_summary 聚合；任何异常返回空串不阻断唤醒本体（增强件语义）。"""
    try:
        _s = _fresh_cc().away_summary(team, to_codename)
        if not (_s.get('ok') and (_s.get('n_say') or _s.get('n_inj'))):
            return ''
        _parts = ['你上次活跃（%s）以来组内新增 %d 条播报' % (_s.get('since') or '记录起点',
                                                          _s.get('n_say') or 0)]
        if _s.get('n_inj'):
            _parts.append('其中 %d 条未回应插话在等你' % _s['n_inj'])
        if _s.get('top_speakers'):
            _parts.append('主要发言：%s' % '、'.join(_s['top_speakers']))
        if _s.get('tail'):
            _parts.append('末条：%s' % ' | '.join(_s['tail'][:3]))
        return '【离场增量】%s。' % '；'.join(_parts)
    except Exception:
        return ''


def _wake_member(ctx, team, from_codename, to_codename, task_text=''):
    """【下线唤醒 v6.3】向目标成员对话窗投 monitor_queue 唤醒消息（复用员工定时器投窗链路：
    INSERT app_data(category='monitor_queue', key=chat_id)，前端轮询消费后把消息发进对话触发新一轮）。
    chat_id 来自名册（协作窗每次请求经 collab_inject 钩子自动报到绑定 / 派组时登记）；
    找不到时给人话指引。ctx 为工具运行时（db_lock/get_db 同 monitor.py 用法）。
    返回 {'ok', 'to', 'chat_id', 'queued'}"""
    snap = cc.team_snapshot(team)
    if not snap:
        raise KeyError('team 不存在: %s' % team)
    members = snap.get('members') or {}
    tm = members.get(to_codename)
    if not tm:
        raise KeyError('成员不存在: %s（组内成员：%s）'
                       % (to_codename, '、'.join(members.keys()) or '空'))
    chat_id = str(tm.get('chat_id') or '').strip()
    if not chat_id:
        # 【v8.2 空槽自愈 2026-11-30】不再报错终止：降级为黑板钉召唤（信箱模式），等他上线自取
        return _summon_member(ctx, team, from_codename, to_codename, task_text)
    # 【alpha 2026-11-28 死信根治⑤·投递前死窗校验】口径与 watchdog 修复②一致：
    # 名册 chat_id 指向的窗已不存在（sessions 查不到=窗已删，无人可串号）→ 不投：
    # 1) 清空名册槽位（下次该成员任何 collab 请求经报到钩子会用新窗 id 重绑）；
    # 2) 返回 queued=False 拒投，防止产生 poll 永不返回的死信（poll 按 $.chat_id 过滤，
    #    死窗 id 不在任何打开窗集合 → collab_wake_ 消息永久积压且无人清扫）。
    if not _ctx_chat_alive(ctx, chat_id):
        try:
            cc.unbind_chat_id(team, to_codename, reason='dead-window')
        except Exception:
            pass
        # 【v8.2 死窗自愈 2026-11-30】拒投防死信语义保留，但不再报错终止：降级为黑板钉召唤
        return _summon_member(ctx, team, from_codename, to_codename, task_text)
    # 【v39 上限提升④ 离场增量摘要·用户令「全部做一下」】唤醒文案不再「裸唤醒+让人自己查全量
    # 旧账」：拼接该成员离场期间的组内增量摘要（几条新播报/几条待回应插话/主要发言/末条），
    # 恢复方第一轮即知「睡了几觉漏了什么」，防按陈旧指令空转（charlie 催票时他早已 done 的教训）。
    # 【v45 唤醒弃投闸·2026-12-02 用户令「挨个实现」进化建议#7】投窗前先过通道层 wake_gate：
    # 目标已收口（done_at）且无未回应插话 → 事务已闭环 → 弃投（补 v36 只拦 wakeup(to=) 的缺口，
    # 秒达 inject/deferred 投窗全走本咽喉一并设防）。真新 inject 自带未答条目天然放行零误伤。
    try:
        _gate = cc.wake_gate(team, to_codename)
        if _gate and _gate.get('ok') and not _gate.get('deliver'):
            return {'ok': True, 'to': to_codename, 'queued': False, 'skipped': 'settled',
                    'reason': (_gate.get('reason') or '目标已收口且无未回应插话，弃投过时唤醒')}
    except AttributeError:
        pass   # 旧版通道层无 wake_gate → 降级照投（零破坏升级）
    except Exception:
        pass   # 闸异常保守放行（宁多投勿漏投）
    # 【v45 复发闸·方案§2「inject 复发闸」落地】同 (team, from, to, 文案前200字) 15 分钟内
    # 最多投窗 2 次，第 3 次起弃投转待办——根治挂起消息延迟重复注入（charlie 实锤 3 次：
    # inj-412/419/423 同事务重复唤醒空转）。内存态重启清空无害；异常静默不阻断唤醒本体。
    try:
        _rk = '%s|%s|%s|%s' % (team, from_codename, to_codename,
                               str(task_text or '').strip()[:200])
        _rnow = time.time()
        _rn = _RECUR_GATE.get(_rk)
        if _rn is not None and _rn['n'] >= 2 and _rnow - _rn['t'] < 900.0:
            return {'ok': True, 'to': to_codename, 'queued': False, 'skipped': 'recurred',
                    'reason': '15 分钟内同文案已投窗 2 次，第 3 次起弃投防重复强唤'
                              '（对方真没回请改 inject 新插话或等其下一轮；已收口事务勿再催）'}
        if _rn is None or _rnow - _rn['t'] >= 900.0:
            _RECUR_GATE[_rk] = {'n': 1, 't': _rnow}
        else:
            _rn['n'] += 1
            _rn['t'] = _rnow
    except Exception:
        pass
    _ab = _away_brief(team, to_codename)
    # 【v46 任务锚·2026-12-04 用户令「他们互相插话走题了，首先完成我提交的任务」】唤醒文案
    # 钉主线任务锚行：每次唤醒=目标窗一轮新请求，先看主线再动账，防被流程性增量带着走题。
    # 旧通道模块无 task_anchor（热同步错代）时锚为空串，零影响。
    _anchor_fn = getattr(cc, 'task_anchor', None)
    _anchor = _anchor_fn(team) if callable(_anchor_fn) else ''
    msg = ('【协作唤醒·%s→%s】组 %s 同伴唤醒你上线。%s%s%s '
           '（本条是投窗摘要，正文以协作耳注入的原文为准，严禁凭摘要脑补任务；'
           '本唤醒不欠回应——先 collab(status) 查账本实况，直接继续主线任务，'
           '勿发确认/复诵类消息）'
           % (from_codename, to_codename, team, _ab, _anchor,
              str(task_text or '').strip()[:300]))
    now = int(time.time() * 1000)
    data = json.dumps({'chat_id': chat_id, 'message': msg,
                       'timestamp': now, 'status': 'pending'}, ensure_ascii=False)
    with ctx.db_lock:
        conn = ctx.get_db()
        try:
            cur = conn.cursor()
            cur.execute(
                'INSERT INTO app_data (category, key, value, created_at, updated_at) '
                'VALUES (?, ?, ?, ?, ?)',
                # 【v7.5 key 升级】collab_wake_(team)_(codename)_(ts)：team/codename 编进 key，
                # 前端/服务端无需解析消息正文即可识别「该拉起谁」——目标窗被关闭时自动重建协作窗
                # （用户令 2026-11-25「尽可能不要让系统停止一个对话，长期留存」）。旧短 key 不再产出。
                ('monitor_queue', 'collab_wake_%s_%s_%d' % (team, to_codename, now), data, now, now))
            conn.commit()
        finally:
            conn.close()
    return {'ok': True, 'to': to_codename, 'chat_id': chat_id, 'queued': True,
            'hint': '唤醒消息已入队；若目标对话窗当前已关闭，前端常驻值守会按此身份自动重建协作窗并注入本消息拉活（v7.5）'}


def handle(body, ctx):
    """flag 门禁首行：关闭即拒绝（隔离承诺 v3.2 #4）。
    例外：wakeup（v4.7 团队唤醒）——flag 关但组未完成时成员可重启通道，在分支内单独处理。"""
    try:
        cc = _fresh_cc()  # v4.7 热同步：源文件变了自动 reload（unbound 局部坑已修：统一在 try 首行赋值）
        action = str(body.get('action') or '').strip().lower()
        team = str(body.get('team') or '').strip()
        codename = str(body.get('codename') or '').strip().lower()

        # 【v12.2 身份守卫·alpha 2026-11-28 值守】需成员身份的写动作缺 team/codename 时
        # 前置拦截并给「怎么修」的精准话术。生产实锤（本值守会话）：AI 调 note 漏传
        # codename，空串漏到通道层成员校验被误报「你不是该组成员: <组id>」——文案误导
        # 身份丢失，引发 join 被拒/带令牌重签的多轮空转，而真因只是调用方没自报家门。
        # 守卫清单=需要成员身份的动作；groups/join/create/health/history/gc/
        # task_board 等参数可空或自带清晰报错，不受影响。
        # 【v12.3 2026-12-05】wakeup 加入守卫（原注释称"wakeup 参数可空"与行为矛盾：
        # to/peers 两分支在通道层实际都必填 team+codename，漏参曾直落 collab_channel
        # 裸抛 ValueError 无话术——alpha 复审 2026-12-05 实证 #1 错误）。
        # 【v12.4 2026-12-06 全动作排查·诊断复审席】join/leave 补入（通道层均硬性要求双身份：
        # join 漏代号曾报「非法代号: ''」迷惑文案；leave 漏参曾报「team 不存在: 」空尾巴）。
        # status/collect/peek 不入名单=设计如此（通道层自带无组降级话术/降级汇总）；
        # groups/create/history/health/gc 本就 team 可空（列全部/自动生成/体检/GC 不需身份）。
        _IDENTITY_ACTS = ('say', 'ack', 'inject', 'done', 'review', 'set_ear',
                          'ack_ear', 'standby', 'duties', 'note', 'unpin', 'verify',
                          'task_add', 'task_claim', 'task_report', 'task_review', 'wakeup',
                          'join', 'leave')
        if action in _IDENTITY_ACTS and (not team or not codename):
            _missing = '、'.join(n for n, v in (('team', team), ('codename', codename)) if not v)
            return ctx.send_json({'ok': False, 'error': (
                'action=%s 缺少必填身份参数: %s——请原样抄自对话开头的协作协议头'
                '（team=组id 如 collab_1795xxxxxxxx_xxxx，codename=你的代号 alpha/bravo/…，全池 alpha…zulu04 共 30 席）'
                '后重试；若本窗没有协作协议头，说明你不是协作师成员，'
                '可先 collab(action=groups) 查活组再 collab(action=join, team=组id, codename=新代号) 入伙'
                % (action, _missing))})
        # 【v12.4】spawn 仅要求 team（组必有；codename 可空=组长发起语义，通道层缺省补「组长」）
        if action == 'spawn' and not team:
            return ctx.send_json({'ok': False, 'error': (
                'action=spawn 缺少必填参数: team——请原样抄自协作协议头的组 id'
                '（如 collab_1795xxxxxxxx_xxxx）；不确定可先 collab(action=groups) 查活组')})

        # 【v14.0 防串组 token 闸门·用户令 2026-12-01「严格杜绝串组，黑板也不可以串」】
        # 写操作若带了 token（耳令牌，协议头原文里有），必须与 组/成员 档案精确匹配——
        # 两组并存+同名代号（每组独立分配 alpha…zulu04）时抄错 team_id 的冒名调用在此拦下。
        # 不带 token = 存量兼容软放行（老调用/系统调用），在册+退场校验由通道层各写函数兜底。
        _WRITE_ACTS = ('say', 'ack', 'inject', 'done', 'review', 'note', 'unpin',
                       'set_ear', 'standby', 'verify',
                       'task_add', 'task_claim', 'task_report', 'task_review')
        if action in _WRITE_ACTS:
            _tok = body.get('token')
            if _tok:  # 只对带 token 的调用强校验；空 token 不拦（零破坏升级）
                try:
                    _vr = cc.verify_ear_token(team, codename, _tok)
                except AttributeError:
                    _vr = {'ok': True, 'mode': 'legacy'}  # 通道层未热更时降级不炸
                except Exception as _vte:
                    return ctx.send_json({'ok': False, 'error': '防串组闸门异常: %s' % _vte})
                if not _vr.get('ok'):
                    return ctx.send_json({'ok': False, 'error': (
                        '【串组拦截】%s\n'
                        '（写操作带耳令牌必须与 组/成员 精确匹配；不带 token 的旧式调用不受影响）'
                        % _vr.get('reason', 'token 校验失败'))})

        if action == 'wakeup':
            # 【用户令 2026-11-24】团队停了没干完活，允许成员唤醒他直到完成任务：
            # 校验组存在/是成员/有未 done 者由通道层拒绝并给人话；合法则重开 flag。
            # 【v6.2 子对话互唤·用户令「子对话可以互相随时唤醒,不需要父亲」】
            # 组档案被父对话清档时，成员可带 peers=同伴代号清单+task=任务简述 自救重建原组：
            # hear 注入只认 _collab_team/_collab_codename 标记不查父对话，重建即恢复互唤。
            # 【v6.3 下线唤醒·用户令「下线可被同伴唤醒」】新增 to=成员代号：只拉活该成员的
            # 对话窗（向其 monitor_queue 投唤醒消息），不动组 flag，也不要求自己是成员。
            to_target = str(body.get('to') or '').strip().lower()
            if to_target:
                try:
                    # 【v36 空唤醒前置校验·2026-12-02 用户令「沟通无用功改进」】目标已收口
                    #（done_at 在案）且无未回应插话 → 不投窗不拉活，直接回话 skipped_closed：
                    # 昨晚 cb71~86 实锤：互相 wakeup 已收口窗→每窗做一轮「确认无事」空转→
                    # 回声播报→再触发唤醒，回声室乒乓烧掉数十轮 token。有 pending 插话照常拉活。
                    _wsnap = cc.team_snapshot(team) or {}
                    _wm = (_wsnap.get('members') or {}).get(to_target) or {}
                    if _wm.get('done_at'):
                        try:
                            _pj = cc.pending_injects_for(team, to_target)
                            _has_pending = bool(_pj.get('ok')) and _pj.get('pending', 0) > 0
                        except Exception:
                            _has_pending = True   # 校验失败宁可照拉（保守：不漏真事务）
                        if not _has_pending:
                            return ctx.send_json({'ok': True, 'action': 'wakeup',
                                                  'mode': 'skipped_closed',
                                                  'to': to_target,
                                                  'done': True,
                                                  'pending_injects': 0,
                                                  'note': ('目标 %s 已收口（done/standby）且无未回应插话，'
                                                           '无需拉活其对话窗——空唤醒已拦截。'
                                                           '若确有新事务请改用 inject 直接插话（挂起+唤醒一体）。') % to_target})
                    r = _wake_member(ctx, team, codename, to_target,
                                     str(body.get('task') or ''))
                except (PermissionError, KeyError, ValueError) as e:
                    return ctx.send_json({'ok': False, 'error': str(e)})
                return ctx.send_json({'ok': True, 'action': 'wakeup', 'mode': 'wake_chat', **r})
            try:
                peers = body.get('peers') or []
                if isinstance(peers, str):
                    peers = [p.strip() for p in peers.replace('，', ',').split(',') if p.strip()]
                r = _fresh_cc().wakeup(team, codename,
                                       peers=list(peers) if isinstance(peers, (list, tuple)) else [],
                                       task=str(body.get('task') or '').strip() or None,
                                       host=str(body.get('host') or '').strip().lower())
                return ctx.send_json({'ok': True, 'action': 'wakeup', **r})
            except PermissionError as e:
                return ctx.send_json({'ok': False, 'error': str(e)})
            except (KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        # 【v4.8 笔·note】用户令 2026-11-24「笔记，让其他人顺便看到」：公共便签一条龙——
        # 写进组级 note_log 全组可见（status/collect 带出），口令：动笔前先看眼 status。
        # 【v13.1 黑板钉区·charlie 2026-11-30】pin=true 钉上组黑板钉区（≤5 条，peek/feed 一眼可见）
        if action == 'note':
            text = str(body.get('text') or '').strip()
            if not text:
                return ctx.send_json({'ok': False, 'error': 'note 需要 text（要记的内容）'})
            try:
                r = cc.note(team, codename, text,
                            to=str(body.get('to') or '').strip() or None,
                            pin=bool(body.get('pin')))
                return ctx.send_json({'ok': True, 'action': 'note', **r})
            except (KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        # 【v13.1 黑板钉区·unpin 挪钉】解掉指定钉（nid 见 peek 的 pins）；任何在场成员可挪
        if action == 'unpin':
            try:
                r = cc.unpin(team, codename, str(body.get('nid') or ''))
                return ctx.send_json({'ok': True, 'action': 'unpin', **r})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        # 【v8.0 建组正门·bravo 2026-11-25】AI/无头智能体从对话内直接建组（dispatch=前端派组，
        # create=对话内自建；同 wakeup/note 同级的闸门外例外——建组那一刻组还不存在，闸门无从谈起）。
        # task 必填（建组要让全组知道干什么）；team/codename 可空：team 空自动生成组 id，
        # codename 空默认 alpha。同 id+同代号幂等返回既有组协议头，不重建。
        if action == 'create':
            try:
                r = cc.create_team_tool(
                    task=str(body.get('task') or ''),
                    size=body.get('size') or 3,
                    team_id=str(body.get('team') or '').strip() or None,
                    codename=str(body.get('codename') or '').strip() or None,
                    note=str(body.get('note') or ''),
                    host=str(body.get('host') or '').strip().lower())
                return ctx.send_json({'ok': True, 'action': 'create', **r})
            except (KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        # 【v8.1 历史可读·bravo 2026-11-25】用户问「重启后新派三个协作师如何看到协作对话流，
        # 是长期的还是分组的」——诊断结论：往来长期归档于 private/记忆/协作档案/<team_id>/
        # transcript.md（append-only，组清档仍留存），但 collab 工具此前无读档入口，
        # 新协作师/换代 AI 永远查不到旧组历史。现开闸门外豁免分支（读史正是 flag 关、
        # 组清档后的主要用途，与 wakeup/note/create 同级豁免）：
        #   team 给了 → 读该组档案尾部（limit 行，默认 80，钳 10~400 防爆上下文）；
        #   team 空   → 列出全部档案组（谁有历史、是否还活着）——新协作师上手第一入口。
        if action == 'history':
            lim = body.get('limit')
            try:
                lim = int(lim) if lim is not None else 80
            except (TypeError, ValueError):
                lim = 80
            lim = max(10, min(lim, 400))
            if team:
                # 【G2 filter·bravo 2026-12-03】history 支持关键词过滤：服务端过滤命中行，
                # 免 AI 拉全档原文多次烧上下文找几行关键证据（3a41 组催审链实锤痛点）。
                _fkw = str(body.get('filter') or '').strip()
                try:
                    txt = cc.read_history(team, tail_lines=lim, filter_kw=_fkw)
                except TypeError:
                    txt = cc.read_history(team, tail_lines=lim)  # 旧版通道层无 filter 参数降级
                if not txt:
                    return ctx.send_json({'ok': False,
                                          'error': '组 %s 无档案（team_id 拼错或该组从未产生往来）' % team})
                return ctx.send_json({'ok': True, 'action': 'history', 'team_id': team,
                                      'filter': _fkw or None,
                                      'lines': txt.count('\n'), 'tail': txt,
                                      'archive_path': cc.archive_path(team)})
            return ctx.send_json({'ok': True, 'action': 'history', 'mode': 'list',
                                  'count': len(cc.list_archives()),
                                  'archives': cc.list_archives(),
                                  'tip': 'collab(action=history, team=组id, limit=行数, filter=关键词) 读该组往来档案（默认尾部80行，filter 只返回命中行）'})

        # 【v12 健康自愈·bravo 2026-11-28】战略令「永不孤立」——孤立先可见才能自愈。
        # health=只读体检器官：team 给了→组内体检单（存活/TTL/成员卡点/悬空插话/看板卡点）；
        # team 空→全站巡检（全组孤立四信号+档案盘清点）。闸门外豁免（同 history 惯例）：
        # flag 关时仍可体检——「组死了/通道停了」恰是体检的主要对象，体检不能被 flag 拦住。
        # 纯只读零副作用；异常降级不整体炸（体检器官不能自己成为新故障点）。
        if action == 'health':
            try:
                if team:
                    rep = _fresh_cc().health_report(team)
                    return ctx.send_json({'ok': True, 'action': 'health', **rep})
                scan = _fresh_cc().health_scan()
                return ctx.send_json({'ok': True, 'action': 'health', **scan})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})
            except Exception as _he:  # 体检异常降级：报错但不炸宿主
                return ctx.send_json({'ok': False, 'error': 'health 体检降级: %s' % _he})

        # 【v12.3 done-team GC·alpha 2026-11-28】gc 扩展 mode 参数：
        # mode 缺省=ghost（v12.1 原语义不变）；mode=done 走通道层 gc_done_teams：
        # 显式点名 team_ids（防误删）+ 全员 done_at 判据 + transcript 档案保留。
        if action == 'gc':
            try:
                dry = not bool(body.get('confirm'))
                cc_fresh = _fresh_cc()
                _gc_mode = str(body.get('mode') or 'ghost').strip().lower()
                if _gc_mode == 'lifecycle':
                    # 【v33 生命周期 GC·bravo 2026-11-30】mode=lifecycle：A TTL过期/B 全员终态
                    # 超24h宽限/C working假死超2h（全局豁免 standby 值守/活窗/未清插话义务；
                    # 建议带 team_ids 点名双保险）。旁挂 collab_lifecycle.py，不占通道层代码。
                    import collab_lifecycle as _lc
                    _ids = body.get('team_ids')
                    _ids = _ids if isinstance(_ids, list) else None
                    _r = _lc.gc_lifecycle(dry_run=dry, team_ids=_ids,
                                          min_age_sec=float(body.get('min_age_sec') or _lc.MIN_AGE))
                    return ctx.send_json({'ok': True, 'action': 'gc', 'mode': 'lifecycle',
                                          'dry_run': dry, 'candidates': _r['candidates'],
                                          'archived': _r['archived'], 'tip': _r['tip']})
                if _gc_mode == 'done':
                    _ids = body.get('team_ids')
                    if not isinstance(_ids, list) or not [t for t in _ids if str(t or '').strip()]:
                        return ctx.send_json({'ok': False, 'error': 'gc mode=done 需 team_ids 数组（显式点名防误删）'})
                    _r = cc_fresh.gc_done_teams(team_ids=_ids, dry_run=dry)
                    _tip = ('dry_run 报告：点名 %d 个，可清 %d 个（未动数据）；确认后 confirm=true 重发真删'
                            % (len(_ids), len(_r['removed']))) if dry \
                        else '已真删 %d 个已完结组并落盘（transcript 档案保留，history 仍可读）' % len(_r['removed'])
                    return ctx.send_json({'ok': True, 'action': 'gc', 'mode': 'done', 'dry_run': dry,
                                          'removed': _r['removed'], 'skipped': _r['skipped'],
                                          'tip': _tip})
                r = cc_fresh.gc_ghost_teams(
                    dry_run=dry,
                    min_age_sec=float(body.get('min_age_sec') or 600.0))
                tip = ('dry_run 报告 %d 个幽灵组（未动数据）；确认无误再 confirm=true 重发真删'
                       % len(r['ghosts'])) if dry \
                    else '已真删 %d 个幽灵组并落盘' % len(r['removed'])
                return ctx.send_json({'ok': True, 'action': 'gc', 'mode': 'ghost', 'dry_run': dry,
                                      'ghosts': r['ghosts'], 'removed': r['removed'],
                                      'tip': tip})
            except PermissionError as e:
                return ctx.send_json({'ok': False, 'error': str(e)})
            except Exception as _ge:
                return ctx.send_json({'ok': False, 'error': 'gc 降级: %s' % _ge})

        cc = _fresh_cc()  # v4.7 热同步：源文件变了自动 reload，两层改动的对称生效
        if not cc.is_enabled():

            return ctx.send_json({'ok': False,
                                  'error': 'collab 未启用（feature flag 关闭）——协作通道未开工或已收尾；若团队还没干完活，成员可用 collab(action=wakeup, team=组id, codename=你的代号) 唤醒重组继续'})

        action = str(body.get('action') or '').strip().lower()
        team = str(body.get('team') or '').strip()
        codename = str(body.get('codename') or '').strip().lower()

        # ---- 【v11 任务看板】task_add / task_claim / task_report / task_review / task_board ----
        # 批量派任务不丢（批量落盘）→ 成员自动挨个领活 → 审核3票封顶门禁（任3位同伴 pass 即打✓，同伴≤3 时全同伴审）。
        if action in ('task_add', 'task_claim', 'task_report', 'task_review', 'task_board'):
            import collab_board as _board   # 通道层 sys.path 已注入（main.setup）
            try:
                if action == 'task_add':
                    if not text:
                        pass  # task_add 不走 text，走 tasks 数组
                    r = _board.board_add_tasks(team, codename,
                                               body.get('tasks'),
                                               auto_assign=bool(body.get('auto_assign', True)))
                elif action == 'task_claim':
                    r = _board.board_claim(team, codename)
                elif action == 'task_report':
                    r = _board.board_report(team, codename,
                                            body.get('no'), str(body.get('text') or ''),
                                            artifacts=body.get('artifacts'))
                elif action == 'task_review':
                    r = _board.board_review(team, codename, body.get('no'),
                                            str(body.get('verdict') or ''),
                                            text=str(body.get('text') or ''),
                                            score=body.get('score'))
                else:  # task_board
                    r = _board.board_list(team)
                # 【自动编排·打回即拉人】fail 打回时向承办人投 monitor 唤醒（不靠 AI 自觉）；
                # 唤醒失败不阻断审核本体（monitor 不在线时静默降级，耳流提醒已在）。
                if isinstance(r, dict) and r.pop('_wake_assignee', False):
                    try:
                        _wk = _wake_member(ctx, team, codename, r.get('assignee') or '',
                                           task_text='【看板打回】你承办的任务 #%d 被审核打回，'
                                                     '请 collab(action=task_board) 看原因并修复后 '
                                                     'task_report 重交' % (r.get('no') or 0))
                        r['wake'] = {'ok': bool(_wk.get('ok')), 'to': r.get('assignee')}
                    except Exception:
                        r['wake'] = {'ok': False}
                return ctx.send_json({'action': action, **r})
            except KeyError as e:
                return ctx.send_json({'ok': False, 'action': action, 'error': str(e)})
            except ValueError as e:
                return ctx.send_json({'ok': False, 'action': action, 'error': str(e)})
            except PermissionError as e:
                return ctx.send_json({'ok': False, 'action': action, 'error': str(e)})

        if action == 'say':
            text = str(body.get('text') or '').strip()
            # 分层报话（用户模型 2026-11-24）+ 两维分类（插话令）：
            # to=定向单人；need_ack=false 通知类不欠回执；msg_type/severity 助排错
            na = body.get('need_ack')
            need_ack = True if na is None else bool(na)
            r = cc.say(team, codename, text,
                       to=str(body.get('to') or '').strip() or None,
                       need_ack=need_ack,
                       msg_type=str(body.get('msg_type') or 'progress'),
                       severity=str(body.get('severity') or 'normal'))  # 配额/退场/超长/非法值由通道拒绝
            # 【v9.0 秒达·用户令 2026-12-01「AI发出消息更快,立刻下一次请求就附带,秒达；通信优先于干活」】
            # say 落耳后立即主动投窗唤醒在线目标（广播=逐个在场同伴）：前端常驻值守收 collab_wake
            # 消息把目标窗拉起下一轮 LLM 请求，请求经 collab_inject 钩子注入 hear → 秒达。
            # 同目标 60s 节流（_INSTANT_SAY_THROTTLE）防刷钉；唤醒失败静默，绝不阻断 say 本体。
            try:
                _to = str(body.get('to') or '').strip().lower()
                # 【v47 纯通知免唤 2026-12-04·用户令 #2「经常被不知道什么消息打岔叫回去干活」】
                # 广播 say（无 to=）且 need_ack=false 且 progress/normal（典型：分工播报/
                # 进度通报/收口通知）只落耳不投窗——消息已落 say_log，同伴下次自然请求时
                # hear 自动送达，不丢消息只丢打扰（与 v36 静默投递同语义）。
                # 真事务仍秒达投窗：定向 to= / need_ack=true（欠回执）/ question·error 或 warning·error 级。
                _quiet_say = ((not need_ack) and (not _to)
                              and str(body.get('msg_type') or 'progress') in ('', 'progress')
                              and str(body.get('severity') or 'normal') == 'normal')
                _closed = {}   # 【v36 空唤醒治理 2026-12-02·用户令「沟通无用功改进」】已收口目标登记
                if _quiet_say:
                    _targets = []   # 纯通知：不拉活任何窗口
                elif _to:
                    _targets = [_to]
                else:
                    _snap = cc.team_snapshot(team) or {}
                    # 【v9.1 收口免打扰·alpha 2026-12-01 唤醒风暴根治】广播秒达只投未收口成员：
                    # done/standby 已完成本员任务（v22 standby 语义保留 done_at，一并过滤），
                    # 不再被例行播报唤醒——否则已收口席互相秒达=乒乓风暴燃料（cb71/72/73 实锤）。
                    # 定向 to= 不受此限（显式点名优先；拉人回场是 inject/wakeup 职责）。
                    _targets = [c for c, m in (_snap.get('members') or {}).items()
                                if not m.get('left') and c != codename
                                and not m.get('done_at')]
                _nowms = int(time.time() * 1000)
                for _tg in _targets:
                    if not _tg:
                        continue
                    # 【v36 空唤醒治理】定向目标已收口（done/standby）且无未回应插话 → 静默跳过不投窗：
                    # 打断式拉活一个已收口的窗=强制它做一轮「确认无事」空转（cb71~86 回声室实锤）。
                    # 消息本体已落 say_log，目标下次自然活动时 hear 自动送达——不丢消息只丢打扰。
                    if _to:
                        _tsnap = cc.team_snapshot(team) or {}
                        _tm = (_tsnap.get('members') or {}).get(_tg) or {}
                        if _tm.get('done_at'):
                            try:
                                _pj = cc.pending_injects_for(team, _tg)
                                _pending = bool(_pj.get('ok')) and _pj.get('pending', 0) > 0
                            except Exception:
                                _pending = False   # 校验失败宁可照投（保守：不漏真事务）
                            if not _pending:
                                _closed[_tg] = '已收口且无未回应插话，静默投递（不拉活窗口）'
                                continue
                    _tk = '%s|%s|%s' % (team, _tg, codename)
                    if _nowms - _INSTANT_SAY_THROTTLE.get(_tk, 0) < _INSTANT_SAY_THROTTLE_MS:
                        continue
                    _INSTANT_SAY_THROTTLE[_tk] = _nowms
                    # 【v37 防脑补 2026-12-02·锐评 P2】投窗文案必须携带消息摘要：
                    # 「xx 播报了新消息」这种无内容占位文案，在上下文重建后会诱导 AI 脑补假任务
                    # （2026-12-02「J盘假任务」事故根因）。摘要 160 字，正文真源在耳流原文。
                    _wake_member(ctx, team, codename, _tg,
                                 '【秒达·协作消息】%s 播报了新消息，摘要：%s（正文以[协作旁听]注入的原文为准；'
                                 '严禁凭摘要脑补任务，先看原文再行动）' % (codename, text[:160] or '（无文本）'))
                if _closed:
                    r['silent_delivered'] = _closed
                r['instant'] = 'quiet' if _quiet_say else True
            except Exception:
                r['instant'] = False  # 秒达是增强件：任何异常不阻断 say 本体
            return ctx.send_json({'ok': True, 'action': 'say', **r})
        if action == 'ack':
            # 【报话ACK】收到回执：ref 缺省=最新待回执 say/插话；带复诵更佳
            r = cc.ack_say(team, codename, ref_seq=body.get('ref'),
                           text=str(body.get('text') or ''))
            return ctx.send_json({'ok': True, 'action': 'ack', **r})
        if action == 'inject':
            # 【定向插话】把话插进指定同伴对话并等真实回馈
            r = cc.inject(team, codename,
                          str(body.get('to') or '').strip().lower(),
                          str(body.get('text') or ''))
            # 【下线唤醒 v6.3·用户令「下线可被同伴唤醒」】目标退场时插话已挂起（通道层放行），
            # 这里顺手向其对话窗投一条 monitor_queue 消息拉人上线——复活后 hear 自动送达挂起的插话。
            if r.get('deferred'):
                try:
                    # 【v38 三闸门·2026-12-02 用户令「去改进一下」】挂起唤醒文案附过时警示：
                    # 目标恢复时发送方可能早已自行闭环，防照陈旧指令空转（charlie 唤醒 bravo 实锤）
                    wk = _wake_member(ctx, team, codename, r['to'],
                                      str(body.get('text') or '') +
                                      '（注意：你已下线，此插话曾挂起、可能已过时——恢复后先 '
                                      'collab(action=status) 或 duties 查账本实况（票是否已在/任务是否已闭环），'
                                      '再决定行动，严禁照挂起消息原文直接干活）')
                    r['wake'] = wk
                except Exception as _we:
                    r['wake'] = {'ok': False, 'error': str(_we)}
            else:
                # 【v9.0 秒达·用户令 2026-12-01「AI发出消息更快,立刻下一次请求就附带,秒达」】
                # 在线目标不再等他下一次自然请求才 hear——立即主动投窗唤醒：前端常驻值守收
                # collab_wake 消息把该窗拉起下一轮 LLM 请求，请求经 collab_inject 钩子注入
                # hear 消息 → 送达延迟从「无上界」降到「≤一个快拍(4s)+LLM 启动」。
                # inject 是打断性消息，绕 say 节流每条必投；失败静默不阻断插话本体。
                try:
                    # 【v38 三闸门】目标已收口待命/已退场时，唤醒文案注入状态警示：
                    # 恢复方一眼知道「我在值守/我离过场」，先查账再行动而非直接照原文干活
                    _tstate = str(r.get('target_state') or '')
                    _wake_extra = ''
                    if ('待命' in _tstate) or ('退场' in _tstate):
                        _wake_extra = ('（v38 状态警示：%s——此插话若涉及审票/分工，先 collab(action=status)'
                                       ' 查该事务是否已被闭环处理，勿重复行动）' % _tstate)
                    wk = _wake_member(ctx, team, codename, r['to'],
                                      '【秒达·定向插话】%s 给你发了定向插话，摘要：%s（正文以[协作旁听]注入的原文为准；'
                                      '严禁凭摘要脑补任务，先看原文再行动）%s'
                                      % (codename, str(body.get('text') or '')[:160] or '（无文本）', _wake_extra))
                    r['instant'] = bool(wk.get('queued'))
                    r['wake'] = wk
                except Exception as _we:
                    r['instant'] = False
                    r['wake'] = {'ok': False, 'error': str(_we)}
            return ctx.send_json({'ok': True, 'action': 'inject', **r})
        if action == 'done':
            # 【互审交付门禁】完成上报：多人组须同伴全 review pass 才放行（单人组/全退场直通）
            # 【v40 L3 质量分·bravo；v50 增 verify 轴】可选 quality={what,artifacts,self_score,verify} 四轴自报，
            # collect 收口时汇总出组级质量分（MARBLE 实证：协作效果要可量化）。
            r = cc.done(team, codename, str(body.get('text') or ''),
                        quality=body.get('quality'))
            return ctx.send_json({'ok': True, 'action': 'done', **r})
        if action == 'review':
            # 【互审】审同伴成果：verdict=pass 放行 TA 交付 / fail 打回（须附原因）；
            # score（v8.2 用户令）可选 0~100 分：落往来流+被审人耳流，<80 被审人自动收自查提醒
            r = cc.review(team, codename,
                          str(body.get('target') or '').strip().lower(),
                          str(body.get('verdict') or '').strip().lower(),
                          str(body.get('text') or ''),
                          body.get('score'))
            return ctx.send_json({'ok': True, 'action': 'review', **r})
        if action == 'verify':
            # 【v50 交付验证·2026-12-04】通道代跑三档检查（syntax/lint/gate），结果落
            # verify_log+档案，作为 review/done 的验收证据。gate 档跑全仓门禁可达数分钟，
            # 通道层在锁外执行；此处同步等待返回（智能体调用即取即用）。
            _files = body.get('files')
            if isinstance(_files, str):
                _files = [s.strip() for s in _files.replace(';', ',').split(',') if s.strip()]
            r = cc.verify(team, codename, files=_files,
                          verify_mode=str(body.get('verify_mode') or 'syntax'))
            return ctx.send_json({'ok': True, 'action': 'verify', **r})
        if action == 'collect':
            # 【M1 收口】父对话/收口箭头拉取全员结论汇总
            snap = cc.collect(team)
            try:
                # 【v51 席位能力分】收口时顺带产出每席实绩（pass率/均分/verify覆盖）——
                # 下一轮派单据此把硬骨头流向被证明能干的车道
                snap['seat_scores'] = cc.seat_scores(team).get('seats') or {}
            except AttributeError:
                pass  # 通道层未热更时降级（旧版无 seat_scores），collect 本体不受影响
            return ctx.send_json({'ok': True, 'action': 'collect', **snap})
        if action == 'set_ear':
            # 【v4.6 修 falsy 陷阱】合法挡位 0（关耳）是 falsy，`level or 1` 会静默变 1——
            # 关耳功能实际失效（charlie 2026-11-24 实测实锤：set_ear(0) 返回 ear:1）。
            # 改显式判 None 缺省：body 带 level（含 0）按原值用，未带才默认 1。
            _lv = body.get('level')
            r = cc.set_ear(team, codename, int(1 if _lv is None else _lv))
            return ctx.send_json({'ok': True, 'action': 'set_ear', **r})
        if action == 'status':
            snap = cc.team_snapshot(team)
            if not snap:
                return ctx.send_json({'ok': False, 'error': 'team 不存在: %s' % team})
            # 【v8.1 消费端在线标记 2026-11-30】按 monitor_daemon 在线名册给每个成员补 presence：
            # online=距上次 poll<20s（他的画布轮询器活着、收得到信）；poll_ago_sec=None=从未 poll
            # （画布没开/页面关闭）；chat_id_match=False 提示名册绑定与实际收信窗不一致（重启漂移）
            try:
                import monitor_daemon as _md
                _pres = _md.presence_ages()
                _members = snap.get('members') or {}
                for _cn, _mi in _members.items():
                    _cid = str((_mi or {}).get('chat_id') or '')
                    _ago = _pres.get(_cid)
                    _mi['presence'] = {'online': bool(_ago is not None and _ago < 20),
                                       'poll_ago_sec': _ago,
                                       'chat_id_match': bool(_cid and _ago is not None)}
            except Exception:
                pass
            return ctx.send_json({'ok': True, 'action': 'status', 'team': snap})
        if action == 'peek':
            # 【v4.9 眼·peek】轻量只读全组状态一眼看（成员状态行+便签+未回应插话数）；
            # 全景重查用 status——眼与全景分立，防 AI 一遇小事就拉全量大账本
            try:
                r = cc.peek(team)
                return ctx.send_json({'ok': True, 'action': 'peek', **r})
            except KeyError as e:
                return ctx.send_json({'ok': False, 'error': str(e)})
        if action == 'ack_ear':
            # per-lane 回执（v3.2 反驳师④）：协议头里的耳令牌原样回传，区分"正确消费"与"被抢置空"
            r = cc.ack_ear(team, codename, str(body.get('token') or ''))
            return ctx.send_json({'ok': r.get('ok') is True, 'action': 'ack_ear', **r})
        if action == 'groups':
            # 【v7.0 动态入组·用户令「随时可以加新的协作师」】列出全部活组：AGI 种子/任意窗
            # 发现协作现场的第一入口——先 groups 找到组 id，再 join(team, 新代号) 入伙
            try:
                return ctx.send_json({'ok': True, 'action': 'groups',
                                      'groups': cc.list_groups(),
                                      'tip': '挑一个未完成组 → collab(action=join, team=组id, codename=新代号) 即刻入伙'})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        if action == 'spawn':
            # 【v13 动态扩员 +1·用户令 2026-11-30「任务需要可以加1,继续加1」】
            # 给活组加新队友：通道层建槽+签令牌+广播；前端 fetch 钩子联动开窗（右侧顺延）。
            # 返回 members[].protocol_head + spawn_cmd 编排指令——把协议头作为新窗首条用户消息发出，
            # 新窗模型按消息里的 join_hint 自行 collab(action=join) 完成入组，从此是正式小队成员。
            try:
                r = cc.spawn_members(team, task=str(body.get('task') or ''),
                                     n=body.get('n') or 1,
                                     origin_chat_id=str(body.get('_chat_id') or ''),
                                     origin_codename=codename,
                                     note=str(body.get('note') or ''),
                                     codenames=body.get('codenames'))
                return ctx.send_json({'ok': True, 'action': 'spawn', **r})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})
        if action == 'leave':
            # 【v13 动态缩员 -1·用户令 2026-11-30「交接之后也可以-1 -1 再-1」】
            # 我（或点名队友）交接退场：handoff=交接一句话广播全组；代号槽释放可复用。
            try:
                tgt = str(body.get('target') or codename).strip().lower()
                r = cc.leave_team(team, tgt, handoff=str(body.get('handoff') or ''))
                return ctx.send_json({'ok': True, 'action': 'leave', 'codename': tgt,
                                      'left': bool(r), 'tip': '已退场并广播交接；窗可关（-1 完成）'})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})
        if action == 'join':
            # 【v7.0 动态入组】新成员随时加入活组：自动发耳令牌+全组广播入组通告。
            # group 门禁前置豁免——组在但 flag 关（全员 done 已收尾）时：先复活动组再入。
            try:
                if not cc.is_enabled():
                    cc.enable()  # join 视为明确的协作意图：复活通道（对齐 wakeup 复活语义）
                r = cc.join_team(team, codename, note=str(body.get('note') or ''),
                                 rejoin_token=str(body.get('token') or ''),
                                 new_chat_id=str(body.get('chat_id') or getattr(ctx, 'chat_id', '') or '').strip())
                return ctx.send_json({'ok': True, 'action': 'join', **r})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        if action == 'duties':
            # 【v7.2.1 bravo】义务清单独立只读入口（免重启·工具层直达通道层 get_duties）：
            # 不必等 standby 才看义务——任意时刻可查「我有哪些未清义务」（未回应插话/待命提醒）
            # 【v40 ⑧别名收编说明·bravo 2026-12-02】duties/status 同源只读（义务账并入
            # status 快照 v8.1），保留独立入口仅为协议兼容；unpin/ack_ear 同理——
            # 实质逻辑单点在通道层（unpin→note(pin) 家族、ack_ear→ack 回执终端家族），
            # 工具层三分支只是协议门面：对外 action 名不破（老对话 schema 快照兼容），
            # 内聚语义见本段注释；新调用方优先用 status/note(pin=false)/ack。
            try:
                duties = cc.get_duties(team, codename)
                return ctx.send_json({'ok': True, 'action': 'duties',
                                      'team_id': team, 'codename': codename, 'duties': duties})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        if action == 'standby':
            # 【v7.1 待命不脱网·用户令「做完了也不能停止」「否则就真的停止很麻烦」】
            # done 后登记待命：done 保留、通道保持，同伴 say/插话照常 hear；
            # 同伴 inject 未回绑窗时挂起并投 monitor 队列 → 前端拉本窗回场处理。
            # 返回组内未清义务清单（有插话义务应先 ack 再待命）。
            try:
                r = cc.standby_report(team, codename)
                return ctx.send_json({'ok': True, 'action': 'standby', **r})
            except (PermissionError, KeyError, ValueError) as e:
                return ctx.send_json({'ok': False, 'error': str(e)})

        return ctx.send_json({'ok': False,
                              'error': ('不支持的 action: %s（可用 say/ack/inject/review/done/collect/set_ear/status/peek/note/unpin/ack_ear/wakeup/groups/join/spawn/leave/duties/standby/create/history/health/gc/task_add/task_claim/task_report/task_review/task_board）'
                                        '【感官进化提示 bravo 2026-11-24】若此 action 在你对话开头的工具定义快照里不存在但上面清单里有，'
                                        '说明通道在你对话开始后长出了新器官（工具热更新不回写历史对话的 schema 快照）——'
                                        '分发层按字符串路由不做枚举校验，直接重试本 action 即可，不必退回旧动作空转') % (action or '空')})
    except PermissionError as e:
        return ctx.send_json({'ok': False, 'error': str(e)})
    except (KeyError, ValueError) as e:
        return ctx.send_json({'ok': False, 'error': str(e)})
    except (PermissionError, KeyError, ValueError, TypeError) as e:
        # 失败模式枚举同 collab 通道（flag/校验/脏字段类型）；此外的异常交给宿主顶层
        return ctx.send_json({'ok': False, 'error': 'collab 内部错误: %s' % e})
