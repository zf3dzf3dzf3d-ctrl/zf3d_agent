# -*- coding: utf-8 -*-
"""纸快照备份与装填审计（第15步，三永不·永不丢失①②·20261128 alpha）。

痛点（实查 2026-11-28）：
- Paper._load 对损坏纸 JSON 静默吞异常返回空 dict——纸写坏后母体知识无声归零；
- 公共纸 runs/closedloop/paper.json 无任何备份——误删/写坏 = 知识全灭；
- worker 启动装填零审计——装了多少、装的是否健康，账目不记。

设计（三层防线，与第9步底片账本互补）：
  L1 底片账本 ifes.jsonl：逐事件 fsync（已有，最后真相，重放=R2 已实证）
  L2 装填审计 audit()：Paper 装填**之前**调用——纸可解析则只报告；
     损坏则自愈：ledger 重放优先（账本=最后真相），无/败则回退最近
     有效快照；动作与结果全部可返回供账目留痕（event=paper_load_audit）
  L3 变更快照 snapshot()：每次收口落盘后拍一份，内容 sha1 去重
     （未变不占位），滚动保留 max_keep 份

纪律：纯确定性零 LLM；全部异常吞（增益件，主流程健康优先）；
永不删纸本体、只写 backup_dir 与被审计的坏纸（自愈=重写坏文件）。
诚实边界：快照与纸同盘同目录——防文件级损坏/误删，不防整盘毁灭
（整盘防线=用户既有备份体系 + git 历史）。
"""
import glob
import hashlib
import json
import os
import shutil
import time

DEFAULT_MAX_KEEP = 7      # 滚动保留快照数


def _load_json(path):
    """可解析返回 dict，损坏/不存在返回 None（本模块统一的健康探针）。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _paper_ok(path):
    """纸健康判定：可解析且 rules 是 dict。"""
    d = _load_json(path)
    return d is not None and isinstance(d.get("rules"), dict)


def _digest(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()


def _prune(backup_dir, max_keep):
    """滚动保留：按 mtime 新→旧排序，超出 max_keep 的最旧快照删除。"""
    snaps = sorted(glob.glob(os.path.join(backup_dir, "paper-*.json")),
                   key=os.path.getmtime, reverse=True)
    for old in snaps[max_keep:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return len(snaps)


def snapshot(paper_path, backup_dir, max_keep=DEFAULT_MAX_KEEP):
    """纸落盘后拍快照：内容未变（sha1 同）不重复占位；超 max_keep 滚动删最旧。
    返回快照路径；未变/失败返回 None。永不抛。"""
    try:
        if not os.path.exists(paper_path):
            return None
        os.makedirs(backup_dir, exist_ok=True)
        digest = _digest(paper_path)
        marker = os.path.join(backup_dir, ".last_digest")
        if os.path.exists(marker):
            try:
                with open(marker, "r", encoding="utf-8") as f:
                    if f.read().strip() == digest:
                        return None          # 内容未变：不重复占位
            except Exception:
                pass
        dst = os.path.join(
            backup_dir, "paper-%s-%s.json" % (time.strftime("%Y%m%d-%H%M%S"), digest[:8]))
        shutil.copyfile(paper_path, dst)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(digest)
        _prune(backup_dir, max_keep)
        return dst
    except Exception:
        return None


def latest_valid(backup_dir):
    """最近一份可解析且 rules 完整的快照（新→旧找）。无则 None。永不抛。"""
    try:
        snaps = sorted(glob.glob(os.path.join(backup_dir, "paper-*.json")),
                       key=os.path.getmtime, reverse=True)
        for p in snaps:
            if _paper_ok(p):
                return p
    except Exception:
        pass
    return None


def audit(paper_path, ledger_path=None, backup_dir=None):
    """装填审计+自愈。务必在 Paper(path) 装填之前调用。

    返回 dict：{action, rules_n, detail}
      action = ok               纸健康（rules_n=现有规则数）；detail=healthy
             | healthy_replayed 纸健康且底片有未落盘事件，追平回放后落盘
               （2026-12-05 新增：lazy_save 周期内进程死亡只丢内存态，逐事件
               fsync 的底片有据可回——checkpoint 是账本的前缀聚合，全序重放
               幂等收敛到"最后真相"。实测丢案：镇江条 taught 后进程重启，
               账本有事件、纸里没有，无人回放即永久丢失。）
             | rebuilt_ledger   坏纸→底片账本重放重建并落盘（最后真相）
             | restored_snapshot 坏纸→最近有效快照恢复
             | dead             坏且无药（无 ledger 无快照）：保持坏纸现状，
                                由调用方落账报警（装填将得空纸，等待人工/新知识）
      永不抛异常。
    """
    rep = {"action": "ok", "rules_n": 0, "detail": ""}
    try:
        if not os.path.exists(paper_path):
            rep["detail"] = "no_paper_file"      # 首次启动属正常，不算坏
            return rep
        if _paper_ok(paper_path):
            rep["rules_n"] = len(_load_json(paper_path).get("rules", {}))
            rep["detail"] = "healthy"
            # ---- 账本追平（healthy_replayed）：只认语义差异才落盘 ----
            if ledger_path and os.path.exists(ledger_path):
                try:
                    from paper import Paper
                    p, nl, nr, ns = Paper.rebuild_from_ledger(ledger_path, paper_path)
                    before = _load_json(paper_path).get("rules", {})
                    sig = lambda rules: {k: (v.get("answer"), bool(v.get("revoked")))
                                         for k, v in rules.items()}
                    if sig(p.rules) != sig(before):
                        p.save()
                        rep["action"] = "healthy_replayed"
                        rep["rules_n"] = p.size()
                        rep["detail"] = ("healthy_replayed learn=%d revoke=%d restore=%d"
                                         % (nl, nr, ns))
                except (OSError, ValueError, TypeError, KeyError) as e:
                    rep["detail"] = "healthy;catchup_failed:%s" % e.__class__.__name__
            return rep
        # ---- 纸损坏：自愈（ledger 重放优先）----
        if ledger_path and os.path.exists(ledger_path):
            try:
                from paper import Paper
                p, nl, nr, ns = Paper.rebuild_from_ledger(ledger_path, paper_path)
                if p.size() > 0:
                    p.save()                      # 重建结果落盘（幂等，多存无害）
                    rep["action"] = "rebuilt_ledger"
                    rep["rules_n"] = p.size()
                    rep["detail"] = "ledger_replay learn=%d revoke=%d restore=%d" % (nl, nr, ns)
                    return rep
                rep["detail"] = "ledger_replay_empty"
            except Exception as e:
                rep["detail"] = "ledger_replay_failed:%s" % e.__class__.__name__
        # ---- 兜底：最近有效快照 ----
        if backup_dir:
            snap = latest_valid(backup_dir)
            if snap:
                try:
                    shutil.copyfile(snap, paper_path)
                    if _paper_ok(paper_path):
                        rep["action"] = "restored_snapshot"
                        rep["rules_n"] = len(_load_json(paper_path).get("rules", {}))
                        rep["detail"] = "from=" + os.path.basename(snap)
                        return rep
                except Exception:
                    pass
        rep["action"] = "dead"
        if not rep["detail"]:
            rep["detail"] = "corrupt_no_rescue"
        return rep
    except Exception as e:
        rep["action"] = "audit_error"
        rep["detail"] = e.__class__.__name__
        return rep
