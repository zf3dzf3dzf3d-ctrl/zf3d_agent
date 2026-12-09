# -*- coding: utf-8 -*-
"""web_seed 预注册断言测试（零网络、零 LLM、沙箱 tmp）：跑前判据写死，不许事后调。"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ifes import IFES
from paper import Paper
from skill_lib import SkillLib
import web_seed

PASS = []
FAIL = []


def check(name, cond):
    (PASS if cond else FAIL).append(name)
    print(("  ok  " if cond else "  FAIL") + " " + name)


def main():
    tmp = tempfile.mkdtemp(prefix="web_seed_test_")
    paper = Paper(os.path.join(tmp, "paper.json"))
    skill = SkillLib(os.path.join(tmp, "skills.json"))
    ifes = IFES(os.path.join(tmp, "ifes.jsonl"))

    # T1 extract_main：剥标签/脚本/注释，保正文
    html = "<html><head><style>x{}</style><script>var a=1;</script></head><body><!--c-->" \
           "<h1>主标题</h1><p>光合作用是植物利用光能合成有机物的过程，广泛存在于绿色植物的叶绿体中。</p></body></html>"
    text = web_seed.extract_main(html)
    check("T1a 无标签残留", "<" not in text and "var a" not in text)
    check("T1b 正文保留", "光合作用" in text and "叶绿体" in text)

    # T2 to_qa：定义句切条 + 幂等去重
    body = ("光合作用是植物利用光能将二氧化碳和水合成有机物并释放氧气的过程，是绿色植物获取能量的根本途径。"
            "叶绿体被称为植物细胞的能量工厂，其内部的叶绿素负责捕获光能并将其转化为化学能，是光合作用的核心场所。"
            "短句。")  # <40 丢弃
    qa = web_seed.to_qa(body)
    check("T2a 切出定义条目", len(qa) >= 2)
    check("T2b 问句形态", all(q.startswith("什么是") and q.endswith("？") for q, _ in qa))
    check("T2c 无重复问", len(set(q for q, _ in qa)) == len(qa))

    # T3 隐私硬门：含密钥条目整对丢弃
    secret_body = ("API密钥是用于身份验证的凭据，其值形如 apikey=sk-abcdefghij123456789012 必须妥善保管不可泄露。"
                   "光合作用是植物利用光能将二氧化碳和水合成有机物并释放氧气的过程，是绿色植物获取能量的根本途径。")
    qa2 = web_seed.to_qa(secret_body)
    check("T3 隐私条目被门拦", all(not web_seed.PRIVACY_SKIP(s) for _, s in qa2))

    # T4 feed_web 门序账目：喂 T2 条目→fed>0；重复喂→dup 计数不重上
    acct1 = {"scanned": 0, "pairs": 0, "fed": 0, "rule_added": 0, "rule_updated": 0,
             "entity_new": 0, "skip_not_question": 0, "skip_bad_answer": 0,
             "skip_privacy": 0, "skip_already_on_paper": 0, "samples": []}
    web_seed.feed_web(paper, skill, ifes, qa, "web_seed:test", acct1)
    check("T4a 首喂上纸", acct1["fed"] == len(qa) and acct1["rule_added"] >= 1)
    check("T4b 技能实体入", acct1["entity_new"] >= 1)
    acct2 = dict(acct1, fed=0, rule_added=0, rule_updated=0, entity_new=0,
                 skip_already_on_paper=0)
    web_seed.feed_web(paper, skill, ifes, qa, "web_seed:test", acct2)
    check("T4c 重喂幂等", acct2["fed"] == 0
          and acct2["skip_already_on_paper"] == len(qa))

    # T5 lookup 真查：同口径问法纸命中
    for q, _ in qa:
        if paper.knows(q):
            break
    else:
        check("T5 纸命中", False)
        return 1
    check("T5 纸命中", True)

    # T6 crawl 节流上限：假清单 10 页只抓 max_pages 页（fail 也计数，不抛异常）
    got = web_seed.crawl(["http://127.0.0.1:9/%d" % i for i in range(10)],
                         max_pages=3, sleeper=lambda s: None)
    check("T6a 节流上限生效", len(got) == 3)
    check("T6b 失败不中断", all(t is None for _, t in got))

    # T7 v2 主语净化（预注册 2026-11-28：v1 演示 report 实锤的坏主语必须绝迹）
    dirty = ("由于 训练集 （training sets）是有限的，而未来又充满不确定性，因此学习理论通常并不能绝对保证算法的表现。"
             "取而代之的是，通常会给出算法性能的概率性界限，用于刻画算法在未知样本上的期望表现。"
             "在这一背景下，泛化指的是学习机器在经历了训练数据集之后，能够在未曾见过的样本上准确表现的能力。"
             "机器学习模型是一种数学模型，在经过某个数据集的训练之后，可以用于对新数据进行预测或分类。")
    qa2 = web_seed.to_qa(dirty)
    subj2 = [q[3:-1] for q, _ in qa2]
    check("T7a 状语/连词前缀主语绝迹",
          not any(x.startswith(("由于", "取而代之", "在这一背景下")) for x in subj2))
    check("T7b 主语无子句标点", not any(any(ch in x for ch in "，,、；;：:") for x in subj2))
    check("T7c 干净定义句仍保留", "机器学习模型" in subj2)
    qa3 = web_seed.to_qa("叶绿体被称为植物细胞的能量工厂，其内部的叶绿素负责捕获光能并将其转化为化学能，是光合作用的核心场所。")
    subj3 = [q[3:-1] for q, _ in qa3]
    check("T7d 被动主语净化", "叶绿体" in subj3 and "叶绿体被" not in subj3)

    # T8 v3 主语净化（2026-11-28 遗漏巡检轮：沙箱 paper web_seed_20261128_084037 的 43 条实锤残留）
    # 以下候选全部来自真实 Wikipedia 采集产物，v2 放行、v3 必须拦下：
    bad_subj_real = [
        "另一种方法",                                  # 前缀「另」
        "些深度学习算法也",                            # 前缀「些」+ 尾部「也」
        "深度神经网络通常都",                          # 尾部「都」
        "生长网不仅直接从杂乱自然场景中学习老师",      # 内部连接词「不仅」
        "[11][11]他们的神经网络也",                    # 引用标记 + 尾部「也」
        "学习规则（learningrule）学习规则",            # 重复别名
        "计算机视觉关注的目标在于充分理解电磁波——主要",  # 破折号 + 尾部「主要」
        "人工神经网络通过对局部情况的对照比较（而这些比较",  # 括号不配对
        "与监督学习不同",                              # 前缀「与」
        "中的一种方法就",                              # 尾部「就」
        "深度置信网络中的每一层都",                    # 尾部「都」
        "发育时间的改变被认为",                        # 尾部「被认为」
        "对这一理论最容易理解",                        # 前缀「对这」
        "当目标变量",                                  # v3c：前缀「当」（跨句截断）
        "中最常见的形式",                              # v3c：前缀「中」（跨句截断）
    ]
    good_subj = ["人工神经网络", "softmax函数", "交叉熵", "深度学习",
                 "强化学习主体的目标", "叶绿体", "机器学习模型"]
    check("T8a 实锤坏主语全拦", all(not web_seed._subj_ok(c) for c in bad_subj_real))
    check("T8b 干净主语全放行", all(web_seed._subj_ok(c) for c in good_subj))
    # T8c 端到端：伪判断句（X 也被认为是…）不得切出坏主语条目
    e2e = ("人工神经网络通常被认为是机器学习的核心模型，其灵感来源于生物神经元的工作机制，"
           "能够通过学习样本数据不断调整内部连接权重以完成分类或回归任务，广泛应用于图像识别与自然语言处理领域。")
    qa4 = web_seed.to_qa(e2e)
    subj4 = [q[3:-1] for q, _ in qa4]
    check("T8c 端到端无坏主语",
          all(web_seed._subj_ok(x) for x in subj4) and any("人工神经网络" in x for x in subj4))

    # T9 v4 括号收缩重试（2026-11-28 alpha v4：长括号主体被整条误杀的弱项修复）
    paren_body = ("长短期记忆网络（LSTM）是一种特殊的循环神经网络，能够学习长期依赖信息，"
                  "通过门控机制有效缓解了传统循环神经网络的梯度消失问题，在序列建模任务中应用广泛。"
                  "支持向量机是在分类与回归分析中常用的一种监督学习模型，通过寻找最大间隔超平面将不同类别分开。")
    qa5 = web_seed.to_qa(paren_body)
    subj5 = [q[3:-1] for q, _ in qa5]
    check("T9a 括号缩写条救回", any("长短期记忆网络" in x for x in subj5))
    check("T9b 救回条目仍净化", all(web_seed._subj_ok(x) for x in subj5))
    check("T9c 干净无括号条不受影响", any("支持向量机" in x for x in subj5))
    # T9d 孤儿缩写条（「缩写」引导）仍被拦（v4 前缀新增）
    check("T9d 孤儿缩写引导仍拦", not web_seed._subj_ok("缩写"))
    qa6 = web_seed.to_qa("是机器学习中用于衡量模型预测值与真实值差异的一类函数，"
                         "常见的损失函数包括均方误差与交叉熵，训练过程即为最小化损失的过程。")
    subj6 = [q[3:-1] for q, _ in qa6]
    check("T9e 代词头不产生坏条", all(web_seed._subj_ok(x) for x in subj6))

    print("\nPASS=%d FAIL=%d" % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
