# -*- coding: utf-8 -*-
"""_path_guard - 路径名健康守卫（规则单源，根目录垃圾治理 2026-12-05 bravo）。

历史实锤：智能体重写文件时把自我指令整句误传给建目录调用，在仓库根目录造出
「又乱了。停下，深呼吸。逐字重写，结构简单版：…」空目录。目录不进 git 暂存区，
入库闸门（pre-commit 五查）永远看不见，必须在写入端（制造现场）拦截。

三处共用（规则单源防漂移，吸取 _file_protect/hygiene_gate 双副本教训）：
  1. L0 写入端增广：write / replace_text / move_file / download_file / run 落盘前
  2. hygiene_gate 第⑥查：pre-commit 工作树扫描（未跟踪未忽略的根目录垃圾硬拦）
  3. rsi_checkup 每日 sweep：残留垃圾自动归档 zf-trash/rsi-sweep-<日期>/

误报审计（tmp/bravo_false_positive_audit.py，2026-12-05 实测）：
  全仓 2318 条 tracked 路径：句读字符命中 0 条（零误报硬拦）；段长>=60 命中 0 条
  （最长合法段名 54 字符）；段长>=40 会误伤 23 条合法长名（grok-image UUID 47 字符）
  —— 弃用 40、采 60。
"""
import os
import re

# 句读/箭头特征：正常文件/目录名不含这些；整句自我指令必然含
SENTENCE_CHARS = '。，、；！？…→：'
# 【alpha 红旗②采纳 2026-12-05】半角句子模式：句点/逗号/分号/叹号/问号+空格——
# 英文自我指令「Stop. Breathe. Now」同样制造垃圾目录。误报审计 v2（2325 条
# tracked 路径实测）：六种半角组合全部 0 命中，零误报可硬拦。
HALF_SENTENCE_RE = re.compile(r'[.,;!?] ')
# 段长上限：合法名最长 54（审计实测），元凶整句 60+；取 60 双零误报
SEG_MAX = 60
# 归档区豁免：zf-trash 是垃圾 quarantine，必须什么名字都收得下（否则清扫本身被拦）
EXEMPT_TOP = frozenset(('.git', 'zf-trash'))


def path_segment_issue(path):
    """检查路径的每一级段名是否健康。返回违规原因文本，无问题返回 None。

    判定规则（按误报审计校准）：
      a. 任一段名含句读/箭头字符 → 违规（整句指令误作路径的实锤特征）
      b. 任一段名 >= 60 字符 → 违规（超长整句名）
    """
    try:
        raw = str(path).replace('/', os.sep).replace('\\', os.sep)
        parts = [p for p in raw.split(os.sep) if p]
        if parts and parts[0] in EXEMPT_TOP:
            return None
        for part in parts:
            if part in ('.', '..'):
                continue
            hit = ''.join(ch for ch in part if ch in SENTENCE_CHARS)
            if hit:
                return ('路径段名含句读/箭头字符 %r（自我指令整句误作路径的历史实锤特征；'
                        '请用短横线短名，垃圾请移 zf-trash/ 归档）' % hit)
            if HALF_SENTENCE_RE.search(part):
                return ('路径段名含半角句子模式（句点/逗号/分号/叹号/问号+空格，'
                        '英文自我指令整句误作路径特征；请用短横线短名）')
            if len(part) >= SEG_MAX:
                return ('路径段名超长（%d 字符 >= %d，整句指令误作路径特征）'
                        % (len(part), SEG_MAX))
    except Exception:
        return None
    return None
