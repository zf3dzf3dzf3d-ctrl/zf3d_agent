# -*- coding: utf-8 -*-
"""编程知识社会化传播门禁（gate_code_social.py，alpha 2026-11-27）。

== 缺口与接线（接 charlie 切片1/2 与 citizen.py 社会层）==
切片1/2 交付了编程纸三件套（code_paper/code_bridge/code_fix_loop）：
单公民「答案=代码，测试即真理」闭环已成立（三体演示全链绿）。
citizen.py 交付了社会层：私纸+边结算+请教路由——但两条线互不相通：
公民 A 纸上的代码技能无法传给 B，编程知识仍是「孤岛」。

本模块把两条线拧起来：公民间的代码技能传播，接收端过执行验证硬门禁。

哲学（不信任源，只信任测试）：
- 查询域知识社会化：B 请教 A → 拿文本答案（对错靠边结算的成败反馈）。
- 编程域知识社会化：B 请教 A → 拿「代码+测试」→ **B 侧重跑测试**：
  过门才入 B 纸；不过门绝不入纸，底片留证（verify.err）。
  为什么接收端还要再验一遍？教师纸可能来自旧版本、可能被覆盖污染
  （code_paper.py 撞车史实证）、可能环境差异——传播是污染的温床，
  机械门禁是唯一可靠的免疫系统。以讹传讹在物理上不可能发生。

底片事件语义（IFES，与 code_fix_loop 同纪律）：
  code_share — 一次「公民间代码传播」经历（含成功与拦截，全量留证）。
  不叫 code_fix：night_distill 只扫 code_fix，传播事件不被二次蒸馏
  （防自引用循环蒸馏，同 code_hit 轻事件先例）。

红线（与桥家族同源）：
  1. 永不抛；任何异常静默降级，主流程照常。
  2. 公共纸只读：本模块不写 runs/closedloop/paper.json。
  3. 无 tests 的规则不可传播——不可验证的东西不传播（同「不可验证不入纸」）。
  4. 边结算不做死：on_settle(ok) 回调由调用方注入（生产接线时传
     citizen._bump_edge），本模块零依赖 citizen.py，保持文件层纯净。

接口：
  peer_ask_code(my_paper, peer_papers, task, kw_index=None, ifs=None,
                my_sid=None, on_settle=None) → dict 账目
  share_stats() → dict 全局账本
"""
import threading

from code_paper import CodePaper, verify_code

_lock = threading.Lock()
_stats = {
    "ask_calls": 0,      # 请教（传播尝试）总次数
    "self_known": 0,     # 自己纸已有，未请教（省流短路）
    "found": 0,          # 同伴纸命中并通过验证门
    "not_found": 0,      # 全群没人会（含全被拦光）
    "no_tests": 0,       # 命中但无测试——不可验证，拒绝传播
    "shared": 0,         # 传播成功（过 B 侧验证门禁，入纸）
    "verify_blocked": 0, # 传播被门禁拦截（B 侧验证不过——教师纸含坏代码）
    "errors": 0,
}


def _bump(key, n=1):
    with _lock:
        _stats[key] = _stats.get(key, 0) + n


def share_stats():
    with _lock:
        return dict(_stats)


def peer_ask_code(my_paper, peer_papers, task, kw_index=None, ifs=None,
                  my_sid=None, on_settle=None):
    """B 向一群同伴请教编程技能：谁会 → 拿代码+测试 → B 侧重验 → 过门才入纸。

    参数：
      my_paper    接收方 CodePaper（B 的编程纸）
      peer_papers {peer_sid: CodePaper} 同伴编程纸表（含 A/C/D…）
      task        B 的任务描述（可以是变体说法，kw_index 接住）
      kw_index    {关键词: 签名} 变体泛化索引（同 CodePaper.lookup 口径）
      ifs         B 的 IFES 底片（None 则只走门禁不留证）
      my_sid      B 的公民 id（底片/边结算用，可 None）
      on_settle   边结算回调 fn(peer_sid, ok)，生产接线传 citizen._bump_edge

    返回账目 dict（永不抛）：
      {found, from, variant, verify_ok, action, err}
      found=False 时 from/variant 为 None；全程不替答、不执行业务代码
      （verify_code 只跑测试用例，属验证不属于替答——与 code_bridge 同口径）。
    """
    _bump("ask_calls")
    try:
        if my_paper is None or not peer_papers or not task:
            _bump("not_found")
            return {"found": False, "from": None, "variant": False,
                    "verify_ok": False, "action": "noop", "err": "bad_args"}
        # ⓪ 自己纸已有（精确签名）→ 不请教（省流+幂等，防重复传播）
        mine = my_paper.rules.get(my_paper.sig_of(task))
        if mine is not None:
            _bump("self_known")
            return {"found": True, "from": "self", "variant": False,
                    "verify_ok": True, "action": "known", "err": ""}
        # ① 逐个同伴纸查；被门禁拦截后 fallthrough 继续问下一位
        # （一个污染教师不阻塞全群知识流——社会鲁棒性）
        hit_peer, rule, is_variant = None, None, False
        blocked_peers = []
        for sid, pp in peer_papers.items():
            if pp is None:
                continue
            r, v = pp.lookup(task, kw_index=kw_index)
            if r is None:
                continue
            tests = r.get("tests")
            if not tests:
                _bump("no_tests")
                if ifs is not None:
                    try:
                        ifs.append("code_share", {
                            "from": sid, "to": my_sid, "task": str(task),
                            "shared": False, "why": "no_tests"})
                    except Exception:
                        _bump("errors")
                if on_settle is not None:
                    try:
                        on_settle(sid, False)
                    except Exception:
                        pass
                continue
            ok, err = verify_code(r.get("code"), tests)
            if not ok:
                _bump("verify_blocked")
                blocked_peers.append({"peer": sid, "err": err})
                if ifs is not None:
                    try:
                        ifs.append("code_share", {
                            "from": sid, "to": my_sid, "task": str(task),
                            "code": r.get("code"), "tests": tests,
                            "shared": False, "verify": {"ok": False, "err": err}})
                    except Exception:
                        _bump("errors")
                if on_settle is not None:
                    try:
                        on_settle(sid, False)
                    except Exception:
                        pass
                continue  # fallthrough：问下一位同伴
            hit_peer, rule, is_variant = sid, r, v
            break
        if rule is None:
            _bump("not_found")
            if ifs is not None:
                try:
                    ifs.append("code_share", {
                        "from": None, "to": my_sid, "task": str(task),
                        "shared": False, "why": "nobody_knows",
                        "blocked_peers": blocked_peers})
                except Exception:
                    _bump("errors")
            # 结算纪律：坏教师已逐个结 False；仅「真没人会」才补 (None, False)
            # （防双重结算——同一轮请教对边结算只贡献必要次数）
            if on_settle is not None and not blocked_peers:
                try:
                    on_settle(None, False)
                except Exception:
                    pass
            return {"found": False, "from": None, "variant": False,
                    "verify_ok": False, "action": "miss",
                    "err": "nobody_knows", "blocked_peers": blocked_peers}
        _bump("found")
        # ④ 过门 → 入 B 纸（learn_verified 内部再验一遍，双保险）
        r2 = my_paper.learn_verified(rule.get("desc") or task,
                                     rule.get("code"), tests)
        _bump("shared")
        if ifs is not None:
            try:
                ifs.append("code_share", {
                    "from": hit_peer, "to": my_sid, "task": str(task),
                    "code": rule.get("code"), "tests": tests,
                    "variant": is_variant,
                    "shared": True, "verify": {"ok": True, "err": ""},
                    "action": r2.get("action")})
            except Exception:
                _bump("errors")
        if on_settle is not None:
            try:
                on_settle(hit_peer, True)
            except Exception:
                pass
        return {"found": True, "from": hit_peer, "variant": is_variant,
                "verify_ok": True, "action": r2.get("action"), "err": "",
                "blocked_peers": blocked_peers}
    except Exception as e:
        _bump("errors")
        return {"found": False, "from": None, "variant": False,
                "verify_ok": False, "action": "error", "err": repr(e)}
