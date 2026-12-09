# -*- coding: utf-8 -*-
"""协作流程健康分析器 v1.0（charlie 2026-11-28）
用户令：「协作组对话流……对话留下的内容包含对话的工具应该定期检查，不断优化合作流程的过程
是不是通顺，尤其是我们才开发五天，必须多保留数据，去优化流程」。

职责（纯只读分析，零写副作用到注册表——体检器官不新增故障点，对齐 v12 红线）：
  1. 扫 private/记忆/协作档案/<team_id>/transcript.md 全史档案（append-only 永不清删，
     是「五天开发期数据多保留」的真正载体）；
  2. 统计流程健康指标：消息构成、逐人活跃度、回执率（【需回执】占比）、
     组节奏（首条→末条时长/平均条间隔）、卡点（相邻消息间隔>15min 的沉寂断层）；
  3. 产出结构化报告：_flow_report.md（人读，按时间戳段滚动追加——历史报告多留数据）
     + _flow_report.json（机器读，供趋势对比）。

运行方式（手动/定时均可）：
  E:\\朱峰智能体无限\\朱峰智能体无限_6.3.0\\python\\python.exe plugins/route.collab/collab_flow.py

被 main.py HTTP 路由复用：GET /api/plugin/collab/flow → run_flow_analysis()
"""
import io
import os
import re
import json
import time
from collections import Counter
from datetime import datetime

# 档案真源与 collab_channel.py 同口径（不 import 通道模块——分析器绝不干扰运行态）
_HERE = os.path.dirname(os.path.abspath(__file__))
_ZF_ROOT = os.path.dirname(os.path.dirname(_HERE))  # plugins/route.collab → 项目根
ARCHIVE_DIR = os.path.join(_ZF_ROOT, 'private', '记忆', '协作档案')
REPORT_FP = os.path.join(ARCHIVE_DIR, '_flow_report.md')
JSON_FP = os.path.join(ARCHIVE_DIR, '_flow_report.json')
REPORT_MAX_BYTES = 8 * 1024 * 1024  # 【v21.1】单文件上限 8MB，超限挪 _flow_report.archive.N.md 防无限膨胀

# transcript 行格式：- [2026-11-28 21:07:58] SAY · charlie：→bravo [需回执] ...
_LINE_RE = re.compile(
    r'^- \[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\] (\S+) · (\S+?)：(.*)$')
_TS_FMT = '%Y-%m-%d %H:%M:%S'

# 沉寂断层阈值：组内相邻消息间隔超过该秒数记一次「卡点」（协作卡壳的直接信号）
STALL_GAP_SEC = 900.0
# 系统心跳类条目：L1（10s 心跳提要）/watchdog（30min 看门狗）——机制性写入，
# 不代表真人往来。卡点/节奏/密度一律按「真实往来」（排除系统心跳）计算，
# 否则 watchdog 的规律写入会制造假卡点（d998 组 30min 规律断层实锤）。
SYS_KINDS = frozenset(('L1', 'watchdog'))


def _parse_ts(s):
    try:
        return time.mktime(time.strptime(s, _TS_FMT))
    except (ValueError, TypeError, OverflowError):
        return None


def _ts_str(ts):
    try:
        return datetime.fromtimestamp(ts).strftime(_TS_FMT) if ts else ''
    except (ValueError, OverflowError, OSError):
        return ''


def _read_lines(fp):
    """读档案行，坏字节降级替换，不炸分析。"""
    try:
        with io.open(fp, 'r', encoding='utf-8', errors='replace') as f:
            return f.readlines()
    except OSError:
        return []


def parse_transcript(fp):
    """解析单组 transcript.md → 结构化事件 [{ts,kind,who,text}]；格式不符的行跳过。"""
    events = []
    for ln in _read_lines(fp):
        m = _LINE_RE.match(ln)
        if not m:
            continue
        events.append({
            'ts': _parse_ts(m.group(1)),
            'kind': m.group(2),
            'who': m.group(3),
            'text': m.group(4),
        })
    return [e for e in events if e['ts'] is not None]


def analyze_team(team_id, fp):
    """单组分析：消息构成/逐人活跃/回执率/节奏/卡点/薄弱环节。异常逐段降级。"""
    out = {'team_id': team_id, 'path': fp, 'empty': False}
    try:
        events = parse_transcript(fp)
    except Exception as _pe:
        return {'team_id': team_id, 'path': fp, 'empty': True, 'error': str(_pe)}
    if not events:
        out['empty'] = True
        return out
    events.sort(key=lambda e: e['ts'])
    tss = [e['ts'] for e in events]
    first_ts, last_ts = tss[0], tss[-1]
    span_sec = max(0.0, last_ts - first_ts)
    kinds = Counter(e['kind'] for e in events)
    whos = Counter(e['who'] for e in events)

    # 真实往来 = 排除系统心跳（L1/watchdog 机制性写入）后的人类/智能体协作条目
    real = [e for e in events if e['kind'] not in SYS_KINDS]
    rtss = [e['ts'] for e in real]
    real_n = len(real)

    # 回执纪律：SAY 中标 [需回执] 的占比（占比高说明关键指令多—— healthy）；
    # ack 条数 vs 需回执 say 条数 → 回执覆盖率（覆盖低=回执纪律松）
    need_ack = sum(1 for e in events if e['kind'] == 'SAY' and '[需回执]' in e['text'])
    ack_cnt = kinds.get('ack', 0)
    ack_rate = round(min(1.0, ack_cnt / float(need_ack)), 2) if need_ack else None

    # 卡点：真实往来相邻断层（心跳/watchdog 不算往来，否则制造假卡点）
    stalls = []
    for a, b in zip(rtss, rtss[1:]):
        gap = b - a
        if gap > STALL_GAP_SEC:
            stalls.append({'from': _ts_str(a), 'to': _ts_str(b),
                           'gap_min': round(gap / 60.0, 1)})
    stalls.sort(key=lambda s: -s['gap_min'])

    # 真实往来密度：组活跃时段每小时真实往来条数（含心跳口径会稀释成天文数字）
    real_density = round(real_n / (span_sec / 3600.0), 1) if span_sec > 0 else float(real_n)

    # 薄弱环节启发式（给「流程是否通顺」的判断依据）
    weaknesses = []
    if real_n == 0:
        weaknesses.append('全程零真实往来（只有系统心跳/watchdog）——组从未真正协作过')
    if need_ack and ack_rate is not None and ack_rate < 0.6:
        weaknesses.append('回执覆盖率 %d%%（%d ack / %d 需回执）偏低——关键播报可能没人接'
                          % (int(ack_rate * 100), ack_cnt, need_ack))
    if stalls:
        weaknesses.append('真实往来出现 %d 次沉寂断层（>15分钟无往来），最长 %s 分钟——组曾停滞'
                          % (len(stalls), stalls[0]['gap_min']))
    # 【免审判定 2026-12-02】档案里「免审放行」开头的 triage 行 = 该次 done 经「无交付物」判定合法放行
    # （collab_triage 按组任务原文判定并留痕），不算绕过；只有零 review 且未经判定的 done 才可疑。
    waived_done = sum(1 for e in events
                      if e['kind'] == 'triage' and e['text'].startswith('免审放行'))
    unreviewed = kinds.get('done', 0) - waived_done
    if kinds.get('review', 0) == 0 and unreviewed > 0:
        weaknesses.append('有 %d 次 done 交付但零 review 记录、也未经免审判定——互审门禁可能被豁免通道绕过'
                          % unreviewed)
    # 【v50 交付验证·2026-12-04】verify 是通道代跑的验收原语（syntax/lint/gate 三档）：
    # 有交付却全组零 verify，说明交付都未经任何机器验证就过了互审——修复轮复盘
    # （2 处 NameError、1 处死代码修复通过 3 票互审）的流程级信号。
    if kinds.get('verify', 0) == 0 and kinds.get('done', 0) > 0:
        weaknesses.append('全组 %d 次 done 但零 verify 记录——交付均未经通道验证'
                          '（建议收口前 collab(action=verify, files=[改动文件])）'
                          % kinds.get('done', 0))
    if kinds.get('inject', 0) == 0 and len(whos) > 1 and real_n > 10:
        weaknesses.append('多人组全程零定向插话——协商可能只靠广播，定向纠偏未用起来')

    out.update({
        'events': len(events),
        'real_events': real_n,
        'first': _ts_str(first_ts), 'last': _ts_str(last_ts),
        'span_hours': round(span_sec / 3600.0, 2),
        'avg_gap_min': round(span_sec / max(1, len(events) - 1) / 60.0, 1) if len(events) > 1 else 0.0,
        'real_avg_gap_min': (round((rtss[-1] - rtss[0]) / max(1, real_n - 1) / 60.0, 1)
                             if real_n > 1 else 0.0),
        'real_density_per_hour': real_density,
        'kinds': dict(kinds),
        'whos': dict(whos),
        'need_ack_says': need_ack, 'acks': ack_cnt, 'ack_rate': ack_rate,
        'waived_dones': waived_done,
        'stalls': stalls[:5],
        'weaknesses': weaknesses,
    })
    return out


def _render_report(reports, generated_at, n_teams):
    """渲染人读 Markdown 报告（追加式段落，历史报告滚动留档）。"""
    ls = ['# 协作流程健康报告（自动生成，append-only 留档）', '',
          '- 生成时间：%s' % generated_at,
          '- 数据源：private/记忆/协作档案/<team_id>/transcript.md（全史 append-only）',
          '- 组数：%d' % n_teams, '']
    if not reports:
        ls += ['（暂无协作档案——还没有组产生过往来）', '']
        return '\n'.join(ls)
    for r in reports:
        ls.append('## 组 %s' % r['team_id'])
        if r.get('empty'):
            ls.append('- 空档案/解析失败%s' % ('：%s' % r['error'] if r.get('error') else ''))
            ls.append('')
            continue
        ls.append('- 往来：%d 条（真实往来 %d 条，其余为心跳/watchdog）；%s → %s，跨度 %.1f 小时'
                  % (r['events'], r['real_events'], r['first'], r['last'], r['span_hours']))
        ls.append('- 节奏：真实往来平均间隔 %.1f 分钟，密度 %.1f 条/小时'
                  % (r['real_avg_gap_min'], r['real_density_per_hour']))
        ls.append('- 构成：%s' % '，'.join('%s×%d' % (k, v)
                                          for k, v in sorted(r['kinds'].items(),
                                                             key=lambda x: -x[1])))
        ls.append('- 逐人：%s' % '，'.join('%s×%d' % (k, v)
                                          for k, v in sorted(r['whos'].items(),
                                                             key=lambda x: -x[1])))
        if r.get('ack_rate') is not None:
            ls.append('- 回执：需回执 say %d 条，ack %d 条，覆盖率 %d%%'
                      % (r['need_ack_says'], r['acks'], int(r['ack_rate'] * 100)))
        if r.get('waived_dones'):
            ls.append('- 免审放行：%d 次 done 经「无交付物」判定放行（组任务无交付物，不需互审）'
                      % r['waived_dones'])
        if r.get('stalls'):
            ls.append('- 卡点 Top：%s' % '；'.join(
                '%s（%.0f分钟）' % (s['from'], s['gap_min']) for s in r['stalls']))
        if r.get('weaknesses'):
            ls.append('- 薄弱环节：')
            ls += ['  - %s' % w for w in r['weaknesses']]
        else:
            ls.append('- 薄弱环节：无明显问题（流程通顺）')
        ls.append('')
    return '\n'.join(ls)


def run_flow_analysis(write=True):
    """全站分析入口：扫全部 transcript.md → 逐组分析 → md+json 双产物。
    write=True 时滚动追加 _flow_report.md（历史报告留档）并覆盖写 _flow_report.json。
    返回 (report_text, report_dict)。"""
    teams = []
    try:
        names = os.listdir(ARCHIVE_DIR)
    except OSError:
        names = []
    for tid in names:
        fp = os.path.join(ARCHIVE_DIR, tid, 'transcript.md')
        try:
            if os.path.isfile(fp):
                teams.append((tid, fp, os.path.getmtime(fp)))
        except OSError:
            continue
    teams.sort(key=lambda x: -x[2])
    reports = []
    for tid, fp, _mt in teams:
        try:
            reports.append(analyze_team(tid, fp))
        except Exception as _te:
            reports.append({'team_id': tid, 'path': fp, 'empty': True,
                            'error': str(_te)})
    now = time.time()
    generated_at = _ts_str(now)
    rep_text = _render_report(reports, generated_at, len(teams))
    rep_dict = {'generated_at': generated_at, 'team_count': len(teams),
                'reports': reports}
    if write:
        try:
            os.makedirs(ARCHIVE_DIR, exist_ok=True)
            # 【v21.1 2026-12-06 诊断复审席】追加前轮转：63.4MB 实锤（2026-12-05 面板每开一次+
            # 每10分钟自动追加一段，无上限数月累积）。超 REPORT_MAX_BYTES 挪入 _flow_report.archive.N.md
            # （降序找空位，不覆盖），现行报告从空文件重开——历史多留数据原令由归档保住，未删任何字。
            try:
                if os.path.getsize(REPORT_FP) > REPORT_MAX_BYTES:
                    _n = 1
                    while os.path.exists(os.path.join(ARCHIVE_DIR, '_flow_report.archive.%d.md' % _n)):
                        _n += 1
                    os.replace(REPORT_FP, os.path.join(ARCHIVE_DIR, '_flow_report.archive.%d.md' % _n))
            except OSError:
                pass  # 轮转失败不阻断追加（保持分析器零故障点承诺）
            with io.open(REPORT_FP, 'a', encoding='utf-8') as f:
                f.write('\n---\n\n' + rep_text)
            with io.open(JSON_FP, 'w', encoding='utf-8') as f:
                json.dump(rep_dict, f, ensure_ascii=False, indent=1)
        except OSError:
            pass  # 报告落盘失败不影响分析结果返回（分析器自身零故障点）
    return rep_text, rep_dict


if __name__ == '__main__':
    txt, js = run_flow_analysis()
    print(txt)
