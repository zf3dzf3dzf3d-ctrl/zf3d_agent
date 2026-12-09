# -*- coding: utf-8 -*-
"""课题池巡检 - 检查课题池完整性（收口裁决 P0 修复版）
背景：原脚本为 12 字节空壳（仅 # MARKER-1），退出码 0 无输出，曾被两轮调查误判"巡检链健康"。
验收硬项（进化师建议1采纳版）：输出必须含可解析汇总行 `topics=N pending=M issues=K`，
静默退出 0 或空壳即 FAIL。用票数统计代替读原文，避免编码问题。
用法：python scripts/课题池巡检.py
"""
import sys, os, re

POOL_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         'private', '记忆', '全局', '进化', '课题池.md')

def run_evolution_check(issues):
    """进化树候选池积压可见化（bravo 2026-12-03 值守第3轮，课题池治理方案①落地）。
    背景：涌现侦测自 2026-11-25 起累计候选全挤影子项目 _emergence（capability.subject_id='_emergence'），
    confirm（clarity>=1）=0 零拍板——候选产出无人消费→静默死亡（与课题池同根因，
    详见项目记录「值守巡检/2026-12-03-bravo值守第2轮-进化树孤儿事件销案与拍板积压发现」）。
    本段只读 SQLite（uri mode=ro）把候选数/拍板数/孤儿事件/最老候选天数打进巡检输出；
    仅当「候选>50 且最老>=14天」才进 issues 判 FAIL（积压超阈值提醒，方案③保守合并版），
    平时仅可见化输出，不改变巡检既有判定。
    """
    import sqlite3
    import time as _t
    db = os.path.normpath(os.path.join(os.path.dirname(POOL_FILE),
                                       os.pardir, os.pardir, os.pardir, 'db', 'zf3d_system.db'))
    print('== 进化树候选池 ==')
    if not os.path.isfile(db):
        print('evolution: skipped（库不存在 %s，进化树功能未启用，不计问题）' % db)
        return
    try:
        con = sqlite3.connect('file:%s?mode=ro' % db.replace('\\', '/'), uri=True)
        cur = con.cursor()
        cur.execute("SELECT COUNT(*), COALESCE(MIN(created_at),0), "
                    "SUM(CASE WHEN clarity>=1 THEN 1 ELSE 0 END) "
                    "FROM capability WHERE subject_id='_emergence'")
        total, oldest, confirmed = cur.fetchone()
        cur.execute("SELECT COUNT(*) FROM emergence_event "
                    "WHERE cap_id NOT IN (SELECT id FROM capability)")
        orphan = cur.fetchone()[0]
        con.close()
    except Exception as e:
        print('evolution: 查询失败 %s（可见化跳过，不判 FAIL）' % e)
        return
    total = total or 0
    confirmed = confirmed or 0
    oldest_days = int((_t.time() - oldest) / 86400) if oldest else 0
    print('evolution_candidates=%d confirmed=%d orphan_events=%d oldest_days=%d'
          % (total, confirmed, orphan, oldest_days))
    if total > 50 and oldest_days >= 14:
        issues.append('进化树候选池积压 %d 个未拍板（最老 %d 天，confirm=%d 零消费），'
                      '请用户用 capability_tree confirm/reject 批量拍板'
                      % (total, oldest_days, confirmed))


def main():
    issues = []
    topics = pending = 0
    if not os.path.isfile(POOL_FILE):
        issues.append('课题池真源文件不存在: %s' % POOL_FILE)
    else:
        try:
            text = open(POOL_FILE, encoding='utf-8').read()
        except UnicodeDecodeError:
            issues.append('课题池编码异常(非UTF-8)')
            text = ''
        # 课题条目 = 以「- 课题：」开头的行（append-only 格式）
        for lineno, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if s.startswith('- 课题：') or s.startswith('**课题：'):
                topics += 1
                # 2026-12-03 juliet 巡检增强：加边界锚定——正文子串如「补保底状态：①」曾被无锚定正则
                # 误命中为状态字段（bravo#6 L91 误报 FAIL 案例），状态字段合法形态=行首/｜/空白之后
                # 2026-12-03 juliet 第二轮锚定放宽v2：负向断言（「状态：」前不得为汉字/字母/数字）——
                # 「）状态：」「。状态：」等紧跟标点的合法形态曾因锚定集只有 ^｜空白 被漏检，
                # 课题池 L74/75/76/80/81/87/89/92 八条「有规范状态字段却误报缺状态WARN」实锤后修复
                if re.search(r'(?<![一-龥a-zA-Z0-9])状态：[^｜]*?(待处理|待办|待排期|置顶待)', s):
                    pending += 1
                # 状态词规范校验（2026-11-29 bravo 值守轮新增）：自造词（如 done/完成）不入册，
                # 曾致「vault 化收尾」条目用 done 状态逃过巡检口径（真源治理记录见课题池头部）
                # 同上边界锚定：仅识别真实状态字段，正文叙述中的「XX状态：」不计（juliet 2026-12-03）
                m2 = re.search(r'(?<![一-龥a-zA-Z0-9])状态：([^｜]*)', s)
                if not m2:
                    # 2026-12-03 juliet 检测完备性补齐：课题条目缺状态字段曾完全静默
                    # （L92 browser_engine seg4 实例），WARN 可见不判 FAIL（数据侧补录另行走记录通道）
                    # 2026-12-03 juliet 分级治理：前缀式课题名（待处理-…/已销案-…）与表述式已闭环
                    # 均属历史格式遗产（append-only 池不宜批量改写历史行），降级 INFO 不污染告警面；
                    # 仅「无任何状态语义」的裸条目保留 WARN（真需要补录的漏网鱼）
                    if re.search(r'课题：\s*(待处理|待办|待排期|置顶待|已实装|已销案|已完结|已解决)[-—－]', s):
                        print('历史前缀式课题条目INFO: L%d %s' % (lineno, s[:40]))
                    elif ('已实装' in s or '已销案' in s or '已完结' in s or '已解决' in s
                          or '已闭环' in s or '已修复' in s):
                        print('表述式闭环课题条目INFO: L%d %s' % (lineno, s[:40]))
                    else:
                        print('课题条目缺状态字段WARN: L%d %s' % (lineno, s[:40]))
                if m2 and not re.match(r'\s*(待处理|待办|待排期|置顶待|已实装|已销案)', m2.group(1)):
                    issues.append('状态词不规范(合法词:待处理/待办/待排期/置顶待/已实装/已销案): L%d %s' % (lineno, m2.group(1).strip()[:20]))
        # 交叉校验（第4轮铁律）：宽松口径「课题：」出现次数；差值=销案/规则段等非条目行，仅 INFO
        alt = text.count('课题：')
        if alt < topics:
            issues.append('交叉校验FAIL: 宽松口径%d < 严格口径%d，解析有漏' % (alt, topics))
        else:
            print('交叉校验INFO: 宽松口径%d >= 严格口径%d（差值为销案/规则引用行，正常）' % (alt, topics))
    # 双 public 同步检查（收口裁决⑥采纳）：根 public/ 与 server/public/ 同名 JS/HTML 必须字节一致
    # 【2026-11-23】server/public 已随双副本政策退役（有意删除）→ 本段检查退役跳过，不再计 issues；
    # 若未来副本目录重建，原有比对逻辑自动恢复生效。
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pub_root = os.path.join(base, 'public')
    pub_srv = os.path.join(base, 'server', 'public')
    synced = mismatched = 0
    srv_only = []  # 对称盲区检查(第5轮采纳): 仅 server/public 独有 = 根侧漏同步
    if not os.path.isdir(pub_srv):
        print('双public: server/public 已随双副本政策退役，同步检查跳过（真源回归单本: %s）' % pub_root)
    elif not os.path.isdir(pub_root):
        issues.append('双public目录缺失: %s' % pub_root)
    else:
        for root, dirs, files in os.walk(pub_root):
            dirs[:] = [d for d in dirs if d not in ('node_modules', '.git', '项目记录')]
            for f in files:
                if not f.endswith(('.js', '.html', '.css')):
                    continue
                p1 = os.path.join(root, f)
                rel = os.path.relpath(p1, pub_root)
                p2 = os.path.join(pub_srv, rel)
                if not os.path.isfile(p2):
                    continue  # 仅单侧存在的文件不告警（server 端特有目录如 项目记录）
                try:
                    if open(p1, 'rb').read() != open(p2, 'rb').read():
                        issues.append('双public不同步(含?v=时人工判方向): %s' % rel)
                        mismatched += 1
                    else:
                        synced += 1
                except OSError as e:
                    issues.append('双public读取失败: %s (%s)' % (rel, e))
        # 对称检查：server/public 独有的 js/html/css（根侧漏同步=盲区）
        for root2, dirs2, files2 in os.walk(pub_srv):
            dirs2[:] = [d for d in dirs2 if d not in ('node_modules', '.git', '项目记录')]
            for f2 in files2:
                if not f2.endswith(('.js', '.html', '.css')):
                    continue
                p2o = os.path.join(root2, f2)
                rel2 = os.path.relpath(p2o, pub_srv)
                if not os.path.isfile(os.path.join(pub_root, rel2)):
                    srv_only.append(rel2)
        # 缓存号防误伤检测（第6轮采纳推进师/优化师）：
        # 历史9146abc证明"根->server单向覆盖"曾回滚server侧v4.1修复(97c4b68事故)。
        # 差异文件含 ?v=N 缓存号时，不判方向，只输出需人工判定告警。
        if srv_only:
            for rel2 in srv_only:
                print('双public盲区WARN: server独有(根侧无) %s' % rel2)
        print('双public默认真源: %s (存在?v=差异时以人工判定为准, 勿机械覆盖)' % pub_root)
        print('双public同步: 已核对%d个文件, 不一致%d个' % (synced + mismatched, mismatched))
        print('双public对称: server独有%d个' % len(srv_only))
    # 2026-12-03 juliet 值守轮新增：双源漂移守护——「记忆/全局/课题池.md」（无进化子目录）
    # 曾被 bravo 2026-11-29 界面优化批5通报误占用命名（559B 一次性通报，juliet 本轮已改名根治存量）。
    # 真源唯一 = 记忆/全局/进化/课题池.md（四处代码锚定：本脚本/check_topics.py/doctor.py/topic_pool_inspect_v2.py）；
    # 非真源同名文件若再出现即 WARN 指路，防未来智能体误写错位造成双池漂移。
    _shadow = os.path.abspath(os.path.join(os.path.dirname(POOL_FILE), os.pardir, '课题池.md'))
    if os.path.isfile(_shadow):
        print('双源漂移WARN: 检测到非真源同名文件 %s（真源唯一为 %s），请核实写入位置' % (_shadow, POOL_FILE))
    # bravo 2026-12-03 值守第3轮：进化树候选池积压可见化（治理方案①），只读、FAIL 阈值保守
    run_evolution_check(issues)
    if not topics:
        issues.append('课题池解析到 0 条课题（可能格式变更或文件为空）')
    # 汇总行（硬性验收：静默=FAIL）
    print('== 课题池巡检 ==')
    print('topics=%d pending=%d issues=%d' % (topics, pending, len(issues)))
    for i in issues:
        print('[问题] ' + i)
    ok = (len(issues) == 0)
    print('判定: ' + ('PASS' if ok else 'FAIL'))
    sys.exit(0 if ok else 1)

if __name__ == '__main__':
    main()
