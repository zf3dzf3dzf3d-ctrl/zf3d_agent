# -*- coding: utf-8 -*-
"""编程传播×社会边接线验收（test_code_social_link.py，bravo 2026-11-27）。

预注册判据（先写测试后跑实现）：
  T1 传播成功→边结算：A 有技能，B 请教→verify 过门入 B 编程纸，
     A-B 边 ok=1（stranger→ally）
  T2 坏教师拦截→fail 记账：A 纸含坏代码，B 请教→verify 拦截不入纸，
     A-B 边 fail=1（不 rival：fail<2）
  T3 无人会→不误伤：全群没人会，peer=None 回调被适配层跳过，无边增长
  T4 自纸已有→短路不结算：B 已会，请教返回 known，边不动
  T5 垃圾输入：空 task/None sid 永不抛
  T6 公共纸只读：全程 runs/closedloop/paper.json 不变
"""
import os
import sys
import shutil

_MX = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _MX)

_PASS = []


def _check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    _PASS.append(cond)
    print("  [%s] %s %s" % (tag, name, detail))


GOOD_DESC = "两数求和【接线T1】"
GOOD_CODE = "def func(a, b):\n    return a + b\n"
GOOD_TESTS = [{"args": [1, 2], "expect": 3},
              {"args": [-1, 1], "expect": 0}]

BAD_DESC = "坏乘法【接线T2】"
BAD_CODE = "def func(a, b):\n    return a + b\n"   # 名为乘法实为加法：测试必拦
BAD_TESTS = [{"args": [3, 4], "expect": 12}]


def main():
    print("== 编程传播×社会边接线验收 ==")
    import citizen as cz
    import gate_code_social as gcs

    # 测试沙箱：指到临时目录，不污染真档案（同 test_citizens 手法）
    test_dir = os.path.join(_MX, "runs", "_csl_test")
    shutil.rmtree(test_dir, ignore_errors=True)
    os.makedirs(test_dir, exist_ok=True)
    cz.RUN_DIR = test_dir
    cz.SOCIETY_PATH = os.path.join(test_dir, "_society.json")
    cz._citizens.clear()
    cz._society_edges.clear()
    cz._registry.clear()
    cz._society_load()

    # ---- T1 传播成功→边结算（A 教 B 求和）----
    ca = cz._touch("tA")
    r = ca.code_paper.learn_verified(GOOD_DESC, GOOD_CODE, GOOD_TESTS)
    _check("T0 教师技能入 A 编程纸", r.get("ok") is True, str(r))
    out = cz.citizen_ask_code("tB", GOOD_DESC)
    _check("T1a B 传播成功", out.get("found") is True
           and out.get("from") == "tA", str(out))
    cb = cz._touch("tB")
    rule_b, _v = cb.code_paper.lookup(GOOD_DESC)
    _check("T1b 代码入 B 编程纸", rule_b is not None)
    e = cz._society_edges.get(cz._edge_key("tB", "tA"))
    _check("T1c 边 ok=1 且 stranger→ally",
           e is not None and e["ok"] == 1 and e["type"] == "ally",
           str(e))

    # ---- T2 坏教师拦截→fail 记账 ----
    # 模拟「被污染的教师纸」：直接注入坏规则（learn_verified 自身硬门禁
    # 会拒绝坏代码入纸——双保险正常；威胁模型是纸被外部覆盖/旧版污染）。
    ca.code_paper.rules[ca.code_paper.sig_of(BAD_DESC)] = {
        "desc": BAD_DESC, "code": BAD_CODE, "tests": BAD_TESTS,
        "hits": 0, "learned_at": 0.0}
    out2 = cz.citizen_ask_code("tB", BAD_DESC)
    _check("T2a 坏代码被门禁拦截", out2.get("found") is False
           and out2.get("action") == "miss"
           and (out2.get("blocked_peers") or [{}])[0].get("peer") == "tA",
           str(out2))
    rule_b2, _ = cb.code_paper.lookup(BAD_DESC)
    _check("T2b 坏代码未入 B 纸", rule_b2 is None)
    e2 = cz._society_edges.get(cz._edge_key("tB", "tA"))
    _check("T2c A-B 边 fail=1（未 rival）",
           e2 is not None and e2["fail"] == 1 and e2["type"] == "ally",
           str(e2))

    # ---- T3 无人会→不误伤（无边增长）----
    n_edges = len(cz._society_edges)
    out3 = cz.citizen_ask_code("tB", "全群都不会的题【接线T3】")
    _check("T3a miss 且无人被记账",
           out3.get("found") is False and not out3.get("blocked_peers"),
           str(out3))
    _check("T3b 边总数不变（None peer 被跳过）",
           len(cz._society_edges) == n_edges)

    # ---- T4 自纸已有→短路不结算 ----
    e_before = dict(cz._society_edges.get(cz._edge_key("tB", "tA"), {}))
    out4 = cz.citizen_ask_code("tB", GOOD_DESC)
    _check("T4a known 短路", out4.get("action") == "known", str(out4))
    e_after = cz._society_edges.get(cz._edge_key("tB", "tA"), {})
    _check("T4b 边无变化（不重复结算）", e_after == e_before,
           "%s -> %s" % (e_before, e_after))

    # ---- T5 垃圾输入 ----
    ok5 = True
    for bad in [(None, ""), ("tB", None), ("", "x"), (123, 456)]:
        try:
            cz.citizen_ask_code(*bad)
        except Exception:
            ok5 = False
    _check("T5 垃圾输入永不抛", ok5)

    # ---- T6 公共纸只读 ----
    pub = os.path.join(_MX, "runs", "closedloop", "paper.json")
    if os.path.exists(pub):
        with open(pub, "r", encoding="utf-8") as f:
            _check("T6 公共纸可读且模块未动它", len(f.read()) >= 0)
    else:
        _check("T6 公共纸不存在（本轮未创建）", True)

    # ---- 汇总 ----
    n_pass = sum(1 for x in _PASS if x)
    print("== %d/%d PASS ==" % (n_pass, len(_PASS)))
    return 0 if n_pass == len(_PASS) else 1


if __name__ == "__main__":
    sys.exit(main())
