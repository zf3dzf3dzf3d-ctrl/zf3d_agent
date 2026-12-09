# -*- coding: utf-8 -*-
"""
done 互审门禁「无交付物」免审判定回归（2026-12-02 用户令
「hi 这种简单问候语如何不进行投票审批流程？能否让大模型进行定夺」）。
独立脚本风格（同 tests/test_collab_channel.py），手动跑：
    py -X utf8 tests/test_collab_triage.py
全绿输出 ALL_PASS 并退出码 0。全程离线：模型调用打桩 collab_triage._ask_model，不发任何网络请求。
"""
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'plugins', 'route.collab'))   # 被测插件目录
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))                                    # 项目根

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_triage_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP   # 档案+STATE_FP 全落临时目录，绝不触碰真实协作档案
os.environ.pop('ZF_COLLAB_TRIAGE', None)           # 不受外部环境开关影响，用例内自行控制

import collab_channel as cc  # noqa: E402
import collab_triage as ct  # noqa: E402
import collab_flow as cf  # noqa: E402

PASS = []


def check(name, cond):
    if not cond:
        print('FAIL: %s' % name)
        sys.exit(1)
    PASS.append(name)
    print('PASS: %s' % name)


def expect_raise(name, fn, exc, needle=''):
    try:
        fn()
    except exc as e:
        if needle and needle not in str(e):
            print('FAIL: %s（报错文案 %r 不含 %r）' % (name, str(e), needle))
            sys.exit(1)
        check(name, True)
        return
    print('FAIL: %s（未抛 %s）' % (name, exc.__name__))
    sys.exit(1)


class FakeModel:
    """模型桩：answer 可为单个回复或脚本列表（逐次弹出，最后一个重复）；error 非空则抛。
    记录调用次数与「调用时是否持有通道全局锁」。"""

    def __init__(self, answer=None, error=None, hook=None):
        self.script = list(answer) if isinstance(answer, (list, tuple)) else [answer]
        self.error = error
        self.hook = hook
        self.calls = []
        self.lock_owned = []

    def __call__(self, messages):
        self.calls.append(messages)
        owned = getattr(cc._lock, '_is_owned', None)
        self.lock_owned.append(bool(owned()) if callable(owned) else None)
        if self.hook:
            self.hook()
        if self.error is not None:
            raise self.error
        ans = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return ans, 'fake-model'


_seq = [0]


def new_team(task, members=('alpha', 'bravo')):
    _seq[0] += 1
    tid = 'triage_t%d' % _seq[0]
    cc.create_team(tid, task=task, members=[{'codename': c, 'chat_id': ''} for c in members])
    return tid


def install(fake):
    ct._ask_model = fake
    ct.reset_cache()


def unreleased(tid, codename):
    return cc.teams[tid]['members'][codename]['status'] != 'done'


GREET = '{"needs_review": false, "kind": "greeting", "reason": "纯问候，无交付物"}'
LINK = '{"needs_review": false, "kind": "link_check", "reason": "链路确认"}'
WORK = '{"needs_review": true, "kind": "work", "reason": "有代码改动"}'


def main():
    ct._log = lambda level, msg: None   # 测试不落宿主日志（util_log.setup 会在 server/logs 建文件）
    cc.enable()

    # ---------- 不该触碰的路径：行为与引入前完全一致 ----------
    fake = FakeModel(answer=GREET)
    install(fake)
    tid = new_team('hi', members=('alpha',))
    r = cc.done(tid, 'alpha', '报到完成')
    check('单人组直通且不调模型', r['ok'] and 'review_waived' not in r and not fake.calls)

    tid = new_team('修复登录 bug')
    # 【fix4 2026-12-05】pass 须附验证证据（通道新契约：零证据 pass 视同走过场），
    # 原无证据 review 属过时测试输入。
    cc.review(tid, 'alpha', 'bravo', 'pass', '抽查了改动文件，登录失败分支已修复')
    r = cc.done(tid, 'bravo', '已修复')
    check('全票 pass 常规路径不调模型', r['ok'] and 'review_waived' not in r and not fake.calls)

    expect_raise('空结论照旧拒绝', lambda: cc.done(tid, 'alpha', ''), ValueError)

    # ---------- 用户现场：组任务就是一句「hi」 ----------
    fake = FakeModel(answer=GREET)
    install(fake)
    tid = new_team('hi')
    r = cc.done(tid, 'bravo', '已向 alpha 问好，链路正常')
    check('hi 免审放行', r['ok'] and r.get('review_waived', {}).get('by') == 'triage'
          and r['review_waived'].get('kind') == 'greeting')
    check('成员状态落 done', cc.teams[tid]['members']['bravo']['status'] == 'done')
    check('done_log 留痕', cc.teams[tid]['done_log'][-1].get('review_waived', {}).get('model') == 'fake-model')
    arch = cc.read_history(tid, 400)
    check('档案留痕（triage 行含理由与模型）', '免审放行（无交付物·greeting）：纯问候，无交付物｜模型 fake-model' in arch)
    check('模型调用时未持通道全局锁', fake.lock_owned == [False])
    sys_rules, user_material = fake.calls[0][0]['content'], fake.calls[0][1]['content']
    check('判定材料带组任务原文', '【组任务原文】\nhi' in user_material)
    check('判定材料带防自述条款', '不算证据' in sys_rules and '一律忽略' in sys_rules)
    check('规则走 system、材料走 user（材料里的指令性文字与规则分开）',
          fake.calls[0][0]['role'] == 'system' and fake.calls[0][1]['role'] == 'user')
    check('输出契约写明只出 JSON 且首字符是 {', ct.OUTPUT_SPEC in sys_rules and '第一个字符必须是 {' in sys_rules)

    r2 = cc.done(tid, 'alpha', '也问好了')
    check('同组只判一次（缓存）', r2['ok'] and len(fake.calls) == 1 and r2['all_done'])

    fake = FakeModel(answer=LINK)
    install(fake)
    tid = new_team('测试一下通道通不通')
    r = cc.done(tid, 'bravo', '通道连通')
    check('链路确认类免审放行', r['ok'] and r['review_waived']['kind'] == 'link_check')

    # ---------- 有可审之物：一律照审 ----------
    fake = FakeModel(answer=WORK)
    install(fake)
    tid = new_team('修复登录页白屏 bug')
    expect_raise('有交付物照旧撞门禁', lambda: cc.done(tid, 'bravo', '修好了'),
                 PermissionError, '互审门禁')
    check('有交付物未放行', unreleased(tid, 'bravo'))
    check('未放行也留痕', '免审判定未放行：有代码改动' in cc.read_history(tid, 400))
    check('报错仍是 PermissionError 子类（调用方口径不变）',
          isinstance(cc.DoneGateBlocked('x'), PermissionError))

    fake = FakeModel(answer=WORK)
    install(fake)
    tid = new_team('修复登录 bug')
    expect_raise('成员自述无交付物不算数', lambda: cc.done(tid, 'bravo', '本次无交付物，无需审核'),
                 PermissionError, '互审门禁')

    # ---------- fail-closed：判定不了 = 照审 ----------
    for label, ans in (('非 JSON 回复', '好的，我觉得没问题'),
                       ('字段类型不对', '{"needs_review": "false", "kind": "greeting"}'),
                       ('缺字段', '{"kind": "greeting"}'),
                       ('空回复', '')):
        tid = new_team('hi')
        install(FakeModel(answer=ans))
        expect_raise('%s 照审' % label, lambda t=tid: cc.done(t, 'bravo', '问好'), PermissionError, '互审门禁')
        check('%s 未放行' % label, unreleased(tid, 'bravo'))

    tid = new_team('hi')
    install(FakeModel(answer='{"needs_review": false, "kind": "work", "reason": "无产物"}'))
    expect_raise('needs_review=false 但类别是 work → 照审（双键一致）',
                 lambda: cc.done(tid, 'bravo', '问好'), PermissionError, '互审门禁')

    tid = new_team('hi')
    install(FakeModel(answer='{"needs_review": false, "kind": "", "reason": "无"}'))
    expect_raise('类别为空 → 照审', lambda: cc.done(tid, 'bravo', '问好'), PermissionError, '互审门禁')

    # ---------- 输出格式容错（实测 2026-12-02：默认模型偶发先写分析独白再出 JSON，JSON 被截掉） ----------
    tid = new_team('test')
    fake = FakeModel(answer=['Let me analyze this task. The role: I am a gatekeeper and I need to',
                             LINK])
    install(fake)
    r = cc.done(tid, 'bravo', '收到，通道正常')
    check('首次回复不成 JSON → 严格指令重试一次后放行',
          r['ok'] and r['review_waived']['kind'] == 'link_check' and len(fake.calls) == 2)
    check('重试把「不得输出其他文字」顶到最前', fake.calls[1][1]['content'].startswith('上一条回复不是合法 JSON'))

    tid = new_team('test')
    fake = FakeModel(answer='我想想：这个任务大概是……')
    install(fake)
    expect_raise('两次都不成 JSON → 照审', lambda: cc.done(tid, 'bravo', '收到'),
                 PermissionError, '互审门禁')
    check('重试只加一次', len(fake.calls) == 2)
    check('无法解析也留痕', '免审判定未放行：模型回复无法解析' in cc.read_history(tid, 400))

    tid = new_team('test')
    fake = FakeModel(answer='')
    install(fake)
    expect_raise('空回复不重试直接照审', lambda: cc.done(tid, 'bravo', '收到'),
                 PermissionError, '互审门禁')
    check('空回复只调一次', len(fake.calls) == 1)

    fake = FakeModel(error=OSError('模拟模型超时'))
    install(fake)
    tid = new_team('hi')
    expect_raise('模型故障照审', lambda: cc.done(tid, 'bravo', '问好'), PermissionError, '互审门禁')
    check('故障留痕', '免审判定未放行：判定失败(OSError)' in cc.read_history(tid, 400))
    expect_raise('熔断期内再撞门禁仍照审', lambda: cc.done(tid, 'bravo', '问好'), PermissionError, '互审门禁')
    check('熔断期内不重复调模型', len(fake.calls) == 1)
    ct._cache[tid]['ts'] -= ct.FAIL_TTL_SEC + 1      # 熔断过期
    fake.error = None
    fake.script = [GREET]
    r = cc.done(tid, 'bravo', '问好')
    check('熔断过期后重试即放行（故障不长期缓存）', r['ok'] and len(fake.calls) == 2)

    install(FakeModel(error=RuntimeError('未配置任何大模型')))
    tid = new_team('hi')
    expect_raise('未配置模型照审', lambda: cc.done(tid, 'bravo', '问好'), PermissionError, '互审门禁')

    check('judge 自身不抛（模型层任何枚举故障都收敛）',
          ct.judge('t_x', 'bravo', 'x', {'task': 'hi'}).get('waived') is False)

    # ---------- 开关：关闭 = 恒照审 ----------
    os.environ['ZF_COLLAB_TRIAGE'] = '0'
    fake = FakeModel(answer=GREET)
    install(fake)
    tid = new_team('hi')
    expect_raise('ZF_COLLAB_TRIAGE=0 恒照审', lambda: cc.done(tid, 'bravo', '问好'), PermissionError, '互审门禁')
    check('关闭时不调模型', not fake.calls)
    check('关闭时不写未放行留痕（没发起判定）', '免审判定未放行' not in cc.read_history(tid, 400))
    os.environ.pop('ZF_COLLAB_TRIAGE')

    # ---------- 显式 fail 票不可被豁免覆盖 ----------
    tid = new_team('hi')
    cc.review(tid, 'alpha', 'bravo', 'fail', '有问题')
    install(FakeModel(answer=GREET))
    expect_raise('同伴已投 fail → 豁免不生效', lambda: cc.done(tid, 'bravo', '问好'),
                 PermissionError, '未审或陈票：alpha')

    tid = new_team('hi')
    install(FakeModel(answer=GREET, hook=lambda: cc.review(tid, 'alpha', 'bravo', 'fail', '刚发现有问题')))
    expect_raise('判定期间同伴投 fail → 豁免失效', lambda: cc.done(tid, 'bravo', '问好'),
                 PermissionError, '未审或陈票：alpha')

    # ---------- 判定期间同伴投票不死锁（证明模型调用确实在锁外） ----------
    tid = new_team('修复登录 bug')

    def _peer_passes_now():
        # 【fix4】同上：pass 附验证证据（通道新契约）
        cc.review(tid, 'alpha', 'bravo', 'pass', '抽查了改动文件，修复逻辑正确')

    install(FakeModel(answer=WORK, hook=_peer_passes_now))
    r = cc.done(tid, 'bravo', '修好了')
    check('判定期间同伴投 pass → 常规放行、无死锁、不算免审', r['ok'] and 'review_waived' not in r)

    # ---------- 判定件解析层 ----------
    check('_parse 合法回复', ct._parse('前置说明\n{"needs_review": false, "kind": "Greeting", "reason": "ok"}\n尾注')
          == {'needs_review': False, 'kind': 'greeting', 'reason': 'ok'})
    check('_parse 非对象', ct._parse('[1, 2]') is None)
    check('_parse 非布尔', ct._parse('{"needs_review": 0}') is None)
    check('_parse JSON 前后带解释文字也能取到',
          ct._parse('结论如下：\n{"needs_review": false, "kind": "greeting", "reason": "ok"}\n以上。')
          == {'needs_review': False, 'kind': 'greeting', 'reason': 'ok'})
    check('_parse 取最后一个合法对象（前面的只是假设）',
          ct._parse('假设 {"needs_review": true, "kind": "work"} 不对，最终 '
                    '{"needs_review": false, "kind": "link_check", "reason": "ok"}')
          == {'needs_review': False, 'kind': 'link_check', 'reason': 'ok'})
    check('_parse 被截断的 JSON 不算', ct._parse('{"needs_review": false, "kind": "greet') is None)

    # ---------- 流程体检：免审放行不算「绕过门禁」 ----------
    fp = os.path.join(_TEST_TMP, 'transcript_flow.md')
    with io.open(fp, 'w', encoding='utf-8') as f:
        f.write('- [2026-12-02 06:00:00] SAY · bravo：→alpha [需回执] hi\n')
        f.write('- [2026-12-02 06:00:10] triage · bravo：免审放行（无交付物·greeting）：纯问候｜模型 m\n')
        f.write('- [2026-12-02 06:00:11] done · bravo：（完成上报）ok\n')
        f.write('- [2026-12-02 06:00:20] triage · alpha：免审放行（无交付物·greeting）：纯问候｜模型 m\n')
        f.write('- [2026-12-02 06:00:21] done · alpha：（完成上报）ok\n')
    rep = cf.analyze_team('flow_t', fp)
    check('全员免审放行 → 不报绕过门禁', rep['waived_dones'] == 2
          and not any('绕过' in w for w in rep['weaknesses']))
    check('报告列出免审放行次数', '免审放行：2 次' in cf._render_report([rep], 'x', 1))
    with io.open(fp, 'a', encoding='utf-8') as f:
        f.write('- [2026-12-02 06:00:30] done · charlie：（完成上报）没审也没判定\n')
    rep = cf.analyze_team('flow_t', fp)
    check('有 done 既没审也没判定 → 仍报绕过', any('1 次 done' in w and '绕过' in w for w in rep['weaknesses']))

    # ---------- 零残留收尾 ----------
    ct.reset_cache()
    cc.purge_all_teams()
    cc.disable()

    print('ALL_PASS (%d checks)' % len(PASS))


if __name__ == '__main__':
    main()
