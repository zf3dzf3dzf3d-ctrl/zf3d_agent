# -*- coding: utf-8 -*-
"""编程域修复闭环（北极星①·编程能力突破 第 2 切片·v2）：采集源 + miss 升级 + 验证门禁上纸。

接棒（charlie 切片1留棒，2026-11-27）：切片1交付了编程纸三件套，但「底片里还没有
code_fix 事件源」——蒸馏器无原料，闭环缺进料口。本模块补齐（v2，对齐 code_paper
v2「答案=代码，门禁=执行验证」语义）：

  任务/报错 → repair()
    ├─ if  编程纸命中 → 直接返代码+测试（0 LLM、微秒级），底片记 code_hit 轻事件
    └─ else miss → 升级注入式修法函数 llm_fn
          ├─ v2 形态 (code, tests)：verify_code 执行验证
          │     过 → 全量留底片（含验证证据）+ learn_verified 上纸（硬门禁）
          │     不过 → 留底片留证（verify.err），绝不入纸
          ├─ v1 形态 (fix文本, conf)：无测试不可验证 → 只留底片（诚实证据），不上纸
          └─ None/炸/垃圾 → 静默降级 miss

v2 门槛变更说明：v1 用 conf 自评门槛（cf76b4f），v2 升级为执行验证硬门禁
（测试即真理）——自评可骗，跑不过测试骗不了。conf 仅作旧形态附加信息保留。

底片事件语义（IFES：底片=每次 if/else 分支的原始累积）：
  code_fix  — 一次「任务→代码」经历（蒸馏器唯一扫描类型）
  code_hit  — 编程纸命中一次（轻事件，蒸馏器不扫，防自引用循环蒸馏）

红线（与 code_bridge 同源）：永不抛；不替答（执行与验证归调用方）；
不可验证的东西（无测试）永不入纸。

接口：
  record_fix(ifs, task, code, tests=None, verify=None, conf=None, source, context) → seq|None
  repair(code_paper, query, llm_fn=None, ifs=None, kw_index=None, ...) → dict 账目
  night_distill(ifs, code_paper, since_seq=0) → {added,updated,skipped,skip_reasons}
  code_stats() → dict 账目
"""
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from code_paper import verify_code

_lock = threading.Lock()
_stats = {
    "repairs": 0, "paper_hit": 0, "miss": 0, "llm_upgrades": 0,
    "sinked_verified": 0, "verify_fails": 0,
    "ev_fix": 0, "ev_hit": 0, "errors": 0,
}


def _bump(key, n=1):
    with _lock:
        _stats[key] = _stats.get(key, 0) + n


def code_stats():
    with _lock:
        return dict(_stats)


def record_fix(ifs, task, code, tests=None, verify=None, conf=None,
               source="llm", context=None):
    """把一次「任务→代码」写进底片（code_fix 事件，蒸馏原料入口）。

    全量留证：验证失败也留（verify={ok,err} 是「门禁拦截了什么」的诚实证据）。
    code/task 为空不记；ifs 为 None 不记（允许无底片模式）。永不抛。
    """
    if ifs is None or code is None or task is None:
        return None
    try:
        d = {"task": str(task), "code": str(code), "source": source}
        if tests:
            d["tests"] = tests
        if verify is not None:
            d["verify"] = verify
        if conf is not None:
            d["conf"] = conf
        if context:
            d["ctx"] = context
        seq = ifs.append("code_fix", d)
        _bump("ev_fix")
        return seq
    except Exception:
        _bump("errors")
        return None


def _call_llm(llm_fn, query, context):
    """宽容调用注入式修法函数，归一化为 (kind, a, b)。

    kind="v2": (code, tests) —— 测试可执行，走验证门禁
    kind="v1": (fix文本, conf) —— 纯文本修法，不可验证只留底片
    kind=None/"junk": 没修法 / 垃圾返回。任何异常按没修法处理，绝不外抛。
    """
    if llm_fn is None:
        return (None, None, None)
    try:
        r = llm_fn(query, context) if context is not None else llm_fn(query)
    except Exception:
        _bump("errors")
        return (None, None, None)
    if r is None:
        return (None, None, None)
    if isinstance(r, dict):
        if "code" in r:
            return ("v2", r.get("code"), r.get("tests"))
        if "fix" in r:
            return ("v1", r.get("fix"), r.get("conf"))
        return ("junk", None, None)
    if isinstance(r, tuple) and len(r) == 2:
        a, b = r
        if isinstance(b, (list, tuple)) and b and isinstance(b[0], dict):
            return ("v2", a, list(b))  # (code, tests)
        return ("v1", a, b)  # (fix, conf) 旧形态
    if isinstance(r, str):
        return ("v1", r, None)
    return ("junk", None, None)


def repair(code_paper, query, llm_fn=None, ifs=None, kw_index=None,
           source="llm", context=None):
    """编程域修复闭环主入口（v2）。返回账目 dict，永不抛。

    query=任务描述（v2 纸以任务签名为键）。返回结构：
      layer   — "code_paper"(纸命中) | "llm"(升级修到) | "miss"
      fix     — 代码文本或修法文本或 None
      tests   — 纸命中/新学的测试用例（v2 形态才有）
      variant — 是否关键词变体命中（技能层泛化）
      sinked  — 本次是否已上纸（仅过验证门禁时 True）
      verify  — {ok, err} 执行验证证据
      ev_seq  — 底片 code_fix 事件 seq（留底片时才有）
    """
    out = {"layer": "miss", "fix": None, "tests": None, "variant": False,
           "sinked": False, "verify": None, "ev_seq": None}
    _bump("repairs")
    if not query or not str(query).strip():
        _bump("miss")  # 空任务守卫：不喂 "none" 签名进纸
        return out
    # ---- if 分支：查编程纸 ----
    try:
        rule, is_var = code_paper.lookup(query, kw_index)
        if rule is not None:
            out.update(layer="code_paper", fix=rule.get("code"),
                       tests=rule.get("tests"), variant=bool(is_var))
            _bump("paper_hit")
            if ifs is not None:
                try:  # 轻事件：审计 if 分支，蒸馏器不扫
                    ifs.append("code_hit", {"task": str(query)[:200],
                                            "variant": bool(is_var)})
                    _bump("ev_hit")
                except Exception:
                    _bump("errors")
            return out
    except Exception:
        _bump("errors")  # 纸坏按 miss 继续走升级通道

    # ---- else 分支：升级修法函数 ----
    kind, a, b = _call_llm(llm_fn, query, context)
    if kind in (None, "junk") or a in (None, ""):
        _bump("miss")
        return out

    _bump("llm_upgrades")
    if kind == "v2":
        code, tests = a, b
        ok, err = verify_code(code, tests)
        out["verify"] = {"ok": ok, "err": err}
        out["ev_seq"] = record_fix(ifs, query, code, tests=tests,
                                   verify=out["verify"], source=source,
                                   context=context)
        if ok:
            try:
                res = code_paper.learn_verified(query, code, tests)
                if res.get("ok"):
                    out.update(layer="llm", fix=code, tests=tests,
                               sinked=True)
                    _bump("sinked_verified")
                else:
                    _bump("verify_fails")  # 双保险：门禁再拦一道
            except Exception:
                _bump("errors")
        else:
            _bump("verify_fails")  # 幻觉代码：底片已留证，纸保持纯净
    else:  # v1 文本修法：无测试不可验证，只留诚实证据，不上纸
        out.update(layer="llm", fix=a)
        out["ev_seq"] = record_fix(ifs, query, a, tests=None, conf=b,
                                   source=source, context=context)
    return out


def night_distill(ifs, code_paper, since_seq=0):
    """夜间兜底蒸馏（v2）：扫底片 code_fix → learn_verified 硬门禁上纸。

    无代码/无测试/验证不过一律 skip（skip_reasons 分类留痕）。
    learn_verified 内部会再验一次（防底片数据陈旧/被篡改）。
    """
    from code_distill import distill_code
    return distill_code(ifs, code_paper, since_seq=since_seq)
