# -*- coding: utf-8 -*-
"""内核 manager：Kernel 扫描/加载/热插拔/替代仲裁/状态持久化。"""
import collections
import importlib.util
import io
import json
import os
import sys
import threading
import traceback

import plugin_caps
import plugin_contrib

from kernel_core import EventBus, KERNEL_VERSION  # noqa: F401
import kernel_core as _core

from util_log import get_logger

log = get_logger('kernel_mgr')
# 调用点动态取 _core._PLUGIN_ROOT/_STATE_PATH：保持旧单文件版 monkeypatch 语义（M0 T4 patch kernel._PLUGIN_ROOT 经 shim 生效）
from kernel_ctx import PluginContext


# ---------------------------------------------------------------- 内核


class Kernel:
    def __init__(self):
        self.bus = EventBus()
        self.plugins = {}           # id -> {"manifest", "status", "module", "error", "dir"}
        self.tools = {}             # name -> tool_def（含 _plugin 归属）
        self.mounts = []            # 挂载清单（管理器展示用）
        self.ui_mounts = []         # S7 UI 挂载声明 [{plugin,slot,assets}]
        self.implementations = {}   # provides -> 当前选中 plugin_id
        self.plugin_config = {}     # id -> {key: value}
        self._schedule = []         # (plugin_id, item)
        self._lock = threading.RLock()
        # 【扩展生态 2026-12-05 bravo】启停审计：环形缓冲（进程内查询）+ jsonl 落盘（跨重启追溯）。
        # 记录对象：enable/disable/reload/set_implementation 全部结果；写入永不抛异常（审计
        # 失败不影响启停主流程）。查询面：Kernel.audit_recent()（管理端可接只读口）。
        self._audit_buf = collections.deque(maxlen=200)
        self._audit_fp = None
        # 【插件生态攻坚 2026-12-05 bravo】扩展点多订阅注册表（contributions，
        # 对标 VS Code contributes）：point -> [{plugin, value}]，与 provides
        # 单赢家替换互补。静态登记在 _enable_locked，注销在 _cleanup_registrations。
        self.contributions = plugin_contrib.ContributionRegistry()
        self._load_states()

    # ---- 状态持久化
    def _load_states(self):
        try:
            if os.path.exists(_core._STATE_PATH):
                with open(_core._STATE_PATH, "r", encoding="utf-8") as f:
                    st = json.load(io.open(f.name, encoding="utf-8-sig"))
                self._enabled = set(st.get("enabled", []))
                self.implementations = st.get("implementations", {})
                self.plugin_config = st.get("config", {})
            else:
                self._enabled = set()
        except Exception:
            traceback.print_exc()
            self._enabled = set()

    def _save_states(self):
        try:
            os.makedirs(os.path.dirname(_core._STATE_PATH), exist_ok=True)
            # T0（2026-11-23）原子写：temp+replace，防写一半崩溃留下坏 JSON
            tmp = _core._STATE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"enabled": sorted(self._enabled),
                           "implementations": self.implementations,
                           "config": self.plugin_config}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, _core._STATE_PATH)
        except Exception:
            traceback.print_exc()

    # ---- 扫描与加载
    def scan(self):
        """扫描 plugins/ 目录，读取 manifest（不执行代码）。"""
        with self._lock:
            found = {}
            if os.path.isdir(_core._PLUGIN_ROOT):
                for d in sorted(os.listdir(_core._PLUGIN_ROOT)):
                    if d.startswith("_") or d.startswith("."):
                        # 与 modes/ 扫描同规则：_template 脚手架、隐藏目录不注册
                        continue
                    mpath = os.path.join(_core._PLUGIN_ROOT, d, "manifest.json")
                    if not os.path.isfile(mpath):
                        continue
                    try:
                        with open(mpath, "r", encoding="utf-8") as f:
                            m = json.load(io.open(f.name, encoding="utf-8-sig"))
                        errs = self._validate_manifest(m)
                        if errs:
                            found[m.get("id", d)] = {"manifest": m, "status": "invalid",
                                                     "error": "; ".join(errs), "dir": d, "module": None}
                            continue
                        found[m["id"]] = {"manifest": m, "status": "discovered",
                                          "error": None, "dir": d, "module": None}
                    except Exception as e:
                        found[d] = {"manifest": None, "status": "invalid",
                                    "error": "manifest load fail: %s" % e, "dir": d, "module": None}
            # S1-7 双轨合并：modes/ 体系（对话模式插件）纳入内核注册表。
            # mode 件无 py 入口（entry.panel 为前端文件），不执行代码，恒 discovered 等待运行时消费；
            # 注册 id 加 mode. 前缀防与 plugins/ 同名冲突。坏 manifest 同样记 invalid 不崩。
            if os.path.isdir(_core._MODES_ROOT):
                for d in sorted(os.listdir(_core._MODES_ROOT)):
                    if d.startswith("_") or d.startswith("."):
                        continue
                    mpath = os.path.join(_core._MODES_ROOT, d, "manifest.json")
                    if not os.path.isfile(mpath):
                        continue
                    try:
                        with open(mpath, "r", encoding="utf-8-sig") as f:
                            m = json.load(io.open(f.name, encoding="utf-8-sig"))
                        if not isinstance(m, dict) or not m.get("id") or m["id"] != d:
                            found["mode." + d] = {"manifest": m if isinstance(m, dict) else None,
                                                  "status": "invalid", "error": "mode id mismatch or bad manifest",
                                                  "dir": d, "module": None}
                            continue
                        m.setdefault("type", "mode")
                        found["mode." + m["id"]] = {"manifest": m, "status": "discovered",
                                                    "error": None, "dir": d, "module": None}
                    except Exception as e:
                        found["mode." + d] = {"manifest": None, "status": "invalid",
                                              "error": "manifest load fail: %s" % e, "dir": d, "module": None}
            # T4（策划案v4）：engines/ 体系（AI 引擎）纳入内核注册表，四体系归一补完最后一块。
            # 内核只登记不执行（engine.py 加载仍由 engines_loader 消费）；启停态单一真源：
            # 引擎条目 status=disabled 时 engines_loader 跳过加载。id 加 engine. 前缀防同名冲突。
            if os.path.isdir(_core._ENGINES_ROOT):
                for d in sorted(os.listdir(_core._ENGINES_ROOT)):
                    if d.startswith("_") or d.startswith("."):
                        continue
                    mpath = os.path.join(_core._ENGINES_ROOT, d, "manifest.json")
                    epath = os.path.join(_core._ENGINES_ROOT, d, "engine.py")
                    if not (os.path.isfile(mpath) and os.path.isfile(epath)):
                        continue
                    try:
                        with open(mpath, "r", encoding="utf-8-sig") as f:
                            m = json.load(io.open(f.name, encoding="utf-8-sig"))
                        if not isinstance(m, dict) or not m.get("id") or m["id"] != d:
                            found["engine." + d] = {"manifest": m if isinstance(m, dict) else None,
                                                    "status": "invalid", "error": "engine id mismatch or bad manifest",
                                                    "dir": d, "module": None}
                            continue
                        m.setdefault("type", "engine")
                        m.setdefault("version", "0.0.0")
                        m.setdefault("name", d)
                        found["engine." + m["id"]] = {"manifest": m, "status": "discovered",
                                                      "error": None, "dir": d, "module": None}
                    except Exception as e:
                        found["engine." + d] = {"manifest": None, "status": "invalid",
                                                "error": "manifest load fail: %s" % e, "dir": d, "module": None}
            # 保留已加载模块引用，清理已删除插件
            for pid in list(self.plugins):
                if pid not in found:
                    self.teardown(pid)
            for pid, info in found.items():
                if pid in self.plugins and self.plugins[pid].get("module") is not None:
                    info["module"] = self.plugins[pid]["module"]
                    info["status"] = self.plugins[pid]["status"]
                self.plugins[pid] = info
            return self.list_plugins()

    def _validate_manifest(self, m):
        errs = []
        if not m.get("id"):
            errs.append("missing id")
        if m.get("type") not in _core._VALID_TYPES:
            errs.append("bad type: %r" % m.get("type"))
        if not m.get("name"):
            errs.append("missing name")
        # spec schema 标识（S0 四体系合一）：缺省按 spec 1 兼容（存量 manifest）。
        # 【2026-12-06 权限模型统一 alpha】spec 1/2/3 放行、4+ 拒载（kernel too old）：
        # 原闸硬拒 spec≠1 把 plugin_caps 的 spec2 双段授权引擎锁死成死代码，本修接线。
        # spec 3 五维声明（resources/exposes/risk）结构校验挂 plugin_caps.validate_spec3_manifest。
        from plugin_compat import check_spec
        import plugin_caps  # 本插入点在函数内既有 import plugin_caps（L183）之前，需局部确保可用
        spec_ok, spec_detail = check_spec(m.get("spec"))
        if not spec_ok:
            errs.append(spec_detail)
        # 【2026-12-06 权限模型统一 alpha】spec3 五维声明结构校验（hooks 闸含 hooks.use 强制）
        errs.extend(plugin_caps.validate_spec3_manifest(m))
        # 【fix3#58① / v52 拆雷 2026-12-04】来源/完整性校验（hash 白名单）：
        # 官方清单（server/data/plugin_hash_allow.json，id -> sha256(manifest.json)）
        # 由 tools/gen_plugin_hash_allow.py 生成/刷新（基线已于 2026-12-04 生成，
        # 真实 scan() 实测 45 discovered / 0 invalid）。清单存在 → 强校验（哈希不符
        # 或不在清单 → 硬拒不加载=白名单确认制）；清单缺失 → legacy 兼容（允许官方
        # 打包件 "trusted": true，其余记校验失败）。
        # 注意：新增插件或改动 manifest.json 后必须重跑生成器，否则判 invalid 不加载。
        try:
            import hashlib
            _allow_p = os.path.normpath(os.path.join(os.path.dirname(__file__), "data", "plugin_hash_allow.json"))
            _allow = None
            if os.path.isfile(_allow_p):
                with open(_allow_p, "r", encoding="utf-8") as _f:
                    _allow = json.load(_f)
            pid = str(m.get("id") or '')
            if isinstance(_allow, dict) and pid:
                if pid in _allow:
                    _mp = os.path.join(_core._PLUGIN_ROOT, str(m.get("_dir") or pid), "manifest.json")
                    if os.path.isfile(_mp):
                        _h = hashlib.sha256(open(_mp, "rb").read()).hexdigest()
                        if _h != str(_allow[pid]):
                            errs.append("manifest hash mismatch (allowlist): %s" % pid)
                else:
                    errs.append("plugin not in hash allowlist: %s" % pid)
            elif not m.get("trusted"):
                errs.append("manifest lacks provenance (no hash allowlist, no trusted flag): %s" % pid)
            # 【2026-12-06 权限模型统一 alpha·bravo 审出缺陷#2】trusted 自标收紧：
            # 清单缺失时 legacy trusted:true 只对 T2 已签名件放行（verify_plugin 实验签
            # 通过才认 trusted 自标；T0 未签名件不得靠自标跳过来源校验）。
            elif m.get("trusted") and int(m.get("spec") or 1) >= 2:
                try:
                    import plugin_signing as _pv
                    _r = _pv.verify_plugin(os.path.join(_core._PLUGIN_ROOT,
                                                       str(m.get("_dir") or pid)))
                    if _r.get("trust_level") not in ("T1", "T2"):
                        errs.append("trusted flag without valid core signature: %s (T=%s)"
                                    % (pid, _r.get("trust_level")))
                except ImportError:
                    errs.append("trusted flag unverified (plugin_signing missing): %s" % pid)
            elif m.get("trusted"):
                # spec1 legacy 窄缝收敛【2026-12-06 第5组 C4 bravo】：
                # 审计原状 = 裸 pass（注释说"要求 provenance 声明"但代码零校验）。
                # 现修两层，对标 Anthropic deprecated-API sunset 模式（宽限期→到期硬切）：
                # ①宽限期内（默认至 2026-12-31，env ZF_SPEC1_SUNSET 可调 ISO 日期）：
                #   trusted 自标必须带非空 provenance 声明（"origin" 或 "source" 字段，
                #   标明插件来源如 vendor/官网/repo），裸标 → invalid；
                # ②到期后（≥ sunset）：spec1 trusted 自标通道整体关闭，一律要求进
                #   官方 hash 白名单或 T1/T2 签名（宽限期只宽 provenance 形式、不宽到期）。
                try:
                    import datetime as _dt
                    _sunset = os.environ.get("ZF_SPEC1_SUNSET", "2026-12-31")
                    try:
                        _sd = _dt.date.fromisoformat(str(_sunset))
                    except ValueError:
                        _sd = _dt.date(2026, 12, 31)  # env 非法值回退默认，fail-safe
                    _expired = _dt.date.today() >= _sd
                    _prov = str(m.get("provenance") or m.get("origin") or "").strip()
                    if _expired:
                        errs.append(
                            "spec1 trusted self-claim rejected (sunset %s passed): %s "
                            "-- re-sign (T1/T2) or add to official hash allowlist"
                            % (_sd.isoformat(), pid))
                    elif not _prov:
                        errs.append(
                            "spec1 legacy trusted self-claim needs provenance field "
                            "(origin/source) in manifest: %s" % pid)
                except Exception as _se:
                    # sunset 判定异常时保守处理：仍要求 provenance 声明（不比原裸标更松）
                    _prov = str(m.get("provenance") or m.get("origin") or "").strip()
                    if not _prov:
                        errs.append("spec1 legacy trusted needs provenance (check error): %s"
                                    % pid)
        except Exception as _pe:
            errs.append("provenance check error: %s" % _pe)
        # 【插件生态攻坚 2026-12-05 bravo】capabilities 结构校验（spec 1 白名单 /
        # spec 2 requiredCaps+optionalCaps 分级授权）——防"拼错名静默无效"的纸面授权。
        caps_errs = plugin_caps.validate_caps_manifest(m)
        errs.extend(caps_errs)
        # 【插件生态攻坚 2026-12-05 bravo】静态 contributions 结构校验（多点贡献，
        # 对标 VS Code contributes；要求声明 contribute 能力）
        errs.extend(plugin_contrib.validate_contributions(m))
        return errs

    def _first_boot_seed(self):
        """首启播种（2026-11-25 修"全新环境图标全空"）：
        出厂状态=plugin_states.json 从不存在 → enabled 名单为空 → 0 插件启用，
        ui.dockapps-* 等全部不注入，Dock 图标只剩底座。6.0.0 图标硬编码所以"是全的"，
        6.1.0 迁插件后新装必空。此处补：状态文件不存在（且从无此文件）视为出厂首启，
        把 plugins/ 下全部合法 manifest 的插件播种进 enabled 并持久化。
        用户有过任何启停操作后文件必然存在 → 走用户状态，绝不覆盖用户决定。"""
        if _core._STATE_PATH and os.path.exists(_core._STATE_PATH):
            # 【v38 2026-12-08】升级补播：有历史状态=用户真源，首启播种不动；
            # 但升级场景（6.2.0/v34~v36 老 states 缺 v37 新收编工厂插件）需按
            # 「签名即信任」同一标准一次性补播——绝不覆盖用户启停决定，
            # plugin_migration.json seen 账本保证每件只补一次（用户事后禁用不复活）。
            self._migration_top_up()
            return
        if getattr(self, "_seeded", False):
            return  # 本进程已播种过，防重复
        try:
            with self._lock:
                self.scan()
                # 【fix3#58②/#159】白名单确认制（安全审查 2026-12-04 charlie）：
                # 原实现首启自动全量启用 = 无确认门的自动执行面（任意 plugins/ 落盘
                # 目录首启即活）。改为只登记 discovered 状态 + 写 pending_first_boot
                # 白名单文件，用户在插件管理器确认后才启用（待确认清单即白名单）。
                # mode./engine. 不参与；已有用户状态文件永远不覆盖（本函数首行已 return）。
                # 【v37 2026-12-08】签名即信任：工厂签名(zf-core-pk1 验签 T2)的随包插件
                # 首启直接启用——保留 12-04 审查对「未知来源」的确认门（T0/T-1 仍只登记
                # pending 不启用），只恢复「出厂自带」的可用性；撤销面=旧版全量盲启。
                # 老包升级用户已有 plugin_states.json，首行已 return，绝不受影响。
                seed = []
                unsigned = []
                for pid, info in self.plugins.items():
                    if not info.get("manifest") or info["status"] != "discovered":
                        continue
                    if pid.startswith(("mode.", "engine.")):
                        continue
                    _pdir = str(info.get("dir") or pid)
                    pdir = _pdir if os.path.isabs(_pdir) else os.path.join(_core._PLUGIN_ROOT, _pdir)
                    try:
                        import plugin_signing as _ps
                        tv = _ps.verify_plugin(pdir, audit_pid=pid)
                        tl = str(tv.get("trust_level") or "T-1")
                    except Exception:
                        tl = "T-1"
                    if tl in ("T2", "T1"):
                        seed.append(pid)      # 工厂签名件：首启直接启用
                    else:
                        unsigned.append(pid)  # 未知来源：走待确认白名单
                _pend_p = os.path.normpath(os.path.join(
                    os.path.dirname(_core._STATE_PATH), "plugin_pending_first_boot.json"))
                try:
                    os.makedirs(os.path.dirname(_pend_p), exist_ok=True)
                    with open(_pend_p, "w", encoding="utf-8") as _f:
                        json.dump({"pending": sorted(unsigned),
                                   "auto_enabled": sorted(seed),
                                   "generated": __import__('time').time()},
                                  _f, ensure_ascii=False, indent=1)
                except Exception:
                    traceback.print_exc()
                if seed:
                    try:
                        # Kernel 自持状态：self._enabled(set) + self._save_states()（原子写）
                        before = len(self._enabled)
                        self._enabled |= set(seed)
                        self._save_states()
                        log.info("[kernel][首启播种] enabled 已持久化 +%d -> %s (%d 项)"
                                 % (len(self._enabled) - before, _core._STATE_PATH, len(self._enabled)))
                    except Exception as _e:
                        log.error("[kernel][首启播种] 持久化失败: %s" % _e)
                        traceback.print_exc()
                if seed:
                    # 【v38 2026-12-08】首启播种件同步记 migration.seen（与升级补播
                    # 同一去重账本）：用户日后禁用再升级，补播不会复活
                    try:
                        _mig_p = os.path.normpath(os.path.join(
                            os.path.dirname(_core._STATE_PATH), "plugin_migration.json"))
                        os.makedirs(os.path.dirname(_mig_p), exist_ok=True)
                        try:
                            with open(_mig_p, "r", encoding="utf-8") as _f:
                                _seen = set(json.load(_f).get("seen") or [])
                        except Exception:
                            _seen = set()
                        _seen |= set(seed)
                        with open(_mig_p, "w", encoding="utf-8") as _f:
                            json.dump({"seen": sorted(_seen),
                                       "generated": __import__('time').time()},
                                      _f, ensure_ascii=False, indent=1)
                    except Exception:
                        traceback.print_exc()
                self._seeded = True
                log.info("[kernel][首启播种] 工厂签名插件 %d 个已启用；未知来源 %d 个登记待确认"
                         "（pending: %s）" % (len(seed), len(unsigned), _pend_p))
        except Exception:
            traceback.print_exc()

    def _migration_top_up(self):
        """升级补播（v38 2026-12-08 修"老版本升级上来 i无限无程序"）：
        6.2.0/v34~v36 升级用户的 plugin_states.json 已存在 → 首启播种早退，
        v37 新收编的工厂插件（ui.dockapps-* 等）永不被启用 → 桌面区空位。
        补播标准与首启播种一致（签名即信任：zf-core-pk1 验签 T2/T1）：
        工厂签名 ∧ 不在 enabled ∧ 本机从未见过（plugin_migration.json seen）
        → 补启用一次。用户升级后手动禁用的插件已进 seen → 后续版本绝不复活。"""
        if getattr(self, "_migration_done", False):
            return  # 本进程已补播过，防重复
        try:
            import plugin_signing as _ps
            _mig_p = os.path.normpath(os.path.join(
                os.path.dirname(_core._STATE_PATH), "plugin_migration.json"))
            seen = set()
            try:
                with open(_mig_p, "r", encoding="utf-8") as _f:
                    seen = set(json.load(_f).get("seen") or [])
            except Exception:
                pass  # 首次升级：无账本
            with self._lock:  # RLock：_first_boot_seed 早退分支已持锁，可重入
                self.scan()
                newly = []
                factory_all = []
                for pid, info in self.plugins.items():
                    if not info.get("manifest") or pid.startswith(("mode.", "engine.")):
                        continue
                    _pdir = str(info.get("dir") or pid)
                    pdir = _pdir if os.path.isabs(_pdir) else os.path.join(_core._PLUGIN_ROOT, _pdir)
                    try:
                        tv = _ps.verify_plugin(pdir, audit_pid=pid)
                        tl = str(tv.get("trust_level") or "T-1")
                    except Exception:
                        tl = "T-1"
                    if tl not in ("T2", "T1"):
                        continue  # 非工厂件：永不自动启用（保留 12-04 确认门）
                    factory_all.append(pid)
                    if pid in self._enabled or pid in seen:
                        continue
                    newly.append(pid)
                if newly:
                    before = len(self._enabled)
                    self._enabled |= set(newly)
                    self._save_states()
                    log.info("[kernel][升级补播] 工厂签名 +%d -> %s (%d 项): %s"
                             % (len(self._enabled) - before, _core._STATE_PATH,
                                len(self._enabled), sorted(newly)))
                if factory_all:
                    seen |= set(factory_all)
                    try:
                        os.makedirs(os.path.dirname(_mig_p), exist_ok=True)
                        with open(_mig_p, "w", encoding="utf-8") as _f:
                            json.dump({"seen": sorted(seen),
                                       "generated": __import__('time').time()},
                                      _f, ensure_ascii=False, indent=1)
                    except Exception:
                        traceback.print_exc()
                self._migration_done = True
                log.info("[kernel][升级补播] 完成：本次补 %d 个，seen 账本累计 %d"
                         % (len(newly), len(seen)))
        except Exception:
            traceback.print_exc()

    def load_all(self):
        """拓扑序启用已授权（enabled 名单内）的插件；缺依赖挂起。"""
        self._first_boot_seed()
        with self._lock:
            self.scan()
            self.verify_core_plugins()  # T0 对账告警：核心清单漂移即喊话
            ids = sorted(self.plugins)
            # 简单拓扑：按 depends 深度排序（环由迭代上限兜底）
            order, done = [], set()

            def depth(pid, seen):
                if pid in seen or pid not in self.plugins:
                    return 0
                seen = seen | {pid}
                deps = self.plugins[pid]["manifest"].get("depends", []) if self.plugins[pid]["manifest"] else []
                return 1 + max([depth(d.lstrip("?"), seen) for d in deps] + [0])

            for pid in sorted(ids, key=lambda p: depth(p, set())):
                if pid in self._enabled:
                    self._enable_locked(pid)

            # 未启用的标记 discovered
            for pid in ids:
                if self.plugins[pid]["status"] == "discovered":
                    pass  # 保持 discovered，等待用户启用
            return self.list_plugins()

    def _check_version(self, m):
        """【2026-12-06 权限模型统一 alpha】升级为 plugin_compat 范围门：
        支持 >= > <= < = 精确、|| (OR)、空格(AND)；解析失败 fail-closed（旧实现
        except: return True 静默放行是安全洞）。判定留审计 kind=compat 痕迹由
        _enable_locked 的 _check_compat 接线写（此处纯函数无审计依赖）。"""
        from plugin_compat import check_zfversion
        ok, _detail = check_zfversion(KERNEL_VERSION, m.get("zfVersion"))
        return ok

    def _deps_satisfied(self, m):
        """返回 (ok, missing_hard_list)。'?' 前缀为可选依赖。"""
        missing = []
        for d in m.get("depends", []):
            if d.startswith("?"):
                continue
            dep = d.lstrip("?")
            info = self.plugins.get(dep)
            if not info or info["status"] not in ("enabled",):
                missing.append(dep)
        return (not missing), missing

    def _enable_locked(self, pid):
        info = self.plugins.get(pid)
        if not info or not info.get("manifest"):
            return {"ok": False, "error": "plugin not found or invalid"}
        m = info["manifest"]
        # 【2026-12-06 权限模型统一 alpha】版本兼容门（plugin_compat 范围语法 + spec 阶梯），
        # 判定失败写审计 kind=compat（原实现无审计）。
        from plugin_compat import check_zfversion, check_spec
        _vok, _vdetail = check_zfversion(KERNEL_VERSION, m.get("zfVersion"))
        if not _vok:
            _err = "needs zfVersion %s, kernel %s (%s)" % (m.get("zfVersion"), KERNEL_VERSION, _vdetail)
            info["status"] = "incompatible"
            info["error"] = _err
            try:
                plugin_caps.audit(pid, "compat:zfVersion", False, _err, kind="compat")
            except Exception:
                traceback.print_exc()
            return {"ok": False, "error": _err}
        _sok, _sdetail = check_spec(m.get("spec"))
        if not _sok:
            info["status"] = "incompatible"
            info["error"] = _sdetail
            try:
                plugin_caps.audit(pid, "compat:spec", False, _sdetail, kind="compat")
            except Exception:
                traceback.print_exc()
            return {"ok": False, "error": _sdetail}
        # 【2026-12-06 权限模型统一 alpha】签名信任级门（T2/T1/T0/T-1）升级为
        # 单一策略出口消费（plugin_policy.policy_for）：聚合签名验证+信任分级+
        # 能力授予+MCP 暴露面+Hooks 许可+风险分级，一次裁决 allow/sidecar/deny。
        # T-1（验签失败/陌生 keyId/digest 不匹配）一律拒载 fail-closed；
        # 信任级留 info.trust、策略快照留 info.policy 供管理器展示与审计回放。
        # 签名门禁可 ZF_PLUGIN_SIGNING=0 整体停用（dev/CI）。
        _mode = "in-process"
        try:
            import plugin_policy as _ppol
            _plug_dir = os.path.join(_core._PLUGIN_ROOT, info.get("dir") or pid)
            _pol = _ppol.policy_for(_plug_dir, m, audit_pid=pid)
            info["trust"] = {"trust_level": _pol["trust_level"], "reason": _pol["trust_reason"]}
            info["policy"] = {k: _pol[k] for k in ("verdict", "load_mode", "mcp", "hooks", "caps")}
            _mode = _pol["load_mode"]
            if _pol["verdict"] == "deny":
                _err = "signature invalid: %s (fail-closed, see audit kind=signing)" % _pol["trust_reason"]
                info["status"] = "signature-invalid"
                info["error"] = _err
                return {"ok": False, "error": _err}
        except ImportError:
            # 【2026-12-06 权限模型统一 alpha·bravo 审出缺陷#3】策略模块缺失不得静默
            # fail-open：标准部署 plugin_policy 必在；缺失=异常态，退回 plugin_signing
            # 直连（行为不变），仍缺失才降级并留审计告警。
            try:
                import plugin_signing as _psign
                _plug_dir = os.path.join(_core._PLUGIN_ROOT, info.get("dir") or pid)
                _tv = _psign.verify_plugin(_plug_dir, audit_pid=pid)
                info["trust"] = _tv
                _mode = _psign.decide_load_mode(_tv.get("trust_level"), m.get("type"))
                if _mode == "deny":
                    _err = "signature invalid: %s (fail-closed, see audit kind=signing)" % _tv.get("reason")
                    info["status"] = "signature-invalid"
                    info["error"] = _err
                    return {"ok": False, "error": _err}
            except ImportError:
                _mode = "in-process"
                info["trust"] = {"trust_level": "T0", "reason": "policy/signing modules missing (degraded)",
                                 "alg": None, "key_id": None}
                try:
                    plugin_caps.audit(pid, "signing:degraded", False,
                                      "plugin_policy+plugin_signing import failed — trust gate bypassed (T0)",
                                      kind="signing")
                except Exception:
                    traceback.print_exc()
        ok, missing = self._deps_satisfied(m)
        if not ok:
            info["status"] = "missing-dep"
            info["error"] = "missing deps: %s" % ", ".join(missing)
            return {"ok": False, "error": info["error"]}
        # 已启用则跳过
        if info["status"] == "enabled":
            self._audit("enable", pid, True, "already enabled (noop)")
            return {"ok": True}
        entry_py = (m.get("entry") or {}).get("py")
        # 【插件生态攻坚二阶段 2026-12-05 alpha】manifest.sandbox=='sidecar' 时改走进程沙箱加载：
        # 对标 VS Code Extension Host（扩展进程崩溃不拖垮主进程）。插件目录存在且侧车拉起
        # 成功即视为启用（工具经 sidecar 注册到宿主注册表 sidecar_hosts，bus 后续可消费）。
        # 侧车失败回退 in-process 加载（fail-open 可用性优先，错误留 info.error 供面板排查）。
        if entry_py and (str(m.get("sandbox") or '') == 'sidecar' or _mode == "sidecar"):
            try:
                from extensions import plugin_sidecar as _ps
                _plug_dir = os.path.join(_core._PLUGIN_ROOT, info.get("dir") or pid)
                _r = _ps.enable_sidecar(pid, _plug_dir)
                info["sidecar"] = {"tools": _r.get("tools") or []}
                info["module"] = None
                info["status"] = "enabled"
                info["error"] = None
                pv = m.get("provides")
                if pv and pv not in self.implementations:
                    self.implementations[pv] = pid
                try:
                    self.contributions.add_manifest(pid, m)
                except Exception:
                    traceback.print_exc()
                self._enabled.add(pid)
                self._save_states()
                self._audit("enable", pid, True, "enabled (sidecar sandbox, tools=%d)" % len(_r.get("tools") or []))
                return {"ok": True, "sidecar": True}
            except Exception as e:
                info["error"] = "sidecar: %s: %s" % (e.__class__.__name__, e)
                traceback.print_exc()
                # 【2026-12-06 权限模型统一 alpha】信任策略强制 sidecar（strict+T0 的
                # tool/schedule 型）时侧车失败必须拒载——fail-open 回 in-process 等于
                # 静默绕过隔离策略（安全洞）。仅插件自选 sandbox=='sidecar' 时保留 fail-open。
                if _mode == "sidecar":
                    info["status"] = "signature-invalid"
                    return {"ok": False, "error": "trust-policy sidecar load failed: %s" % info["error"]}
                # fail-open：落回 in-process 常规路径继续执行
        try:
            if entry_py:
                mod = self._import_plugin(info["dir"], entry_py, pid)
                if hasattr(mod, "setup"):
                    mod.setup(PluginContext(self, m))
                info["module"] = mod
            info["status"] = "enabled"
            info["error"] = None
            # provides 登记：默认第一个启用者为当前实现
            pv = m.get("provides")
            if pv and pv not in self.implementations:
                self.implementations[pv] = pid
            # 【插件生态攻坚 2026-12-05 bravo】静态 contributions 聚合登记
            # （启用即多点贡献；manifest 校验已含结构合法性，此处 best-effort）。
            try:
                self.contributions.add_manifest(pid, m)
            except Exception:
                traceback.print_exc()
            self._enabled.add(pid)
            self._save_states()
            self._audit("enable", pid, True, "enabled (deps ok, setup done)")
            return {"ok": True}
        except Exception as e:
            info["status"] = "error"
            info["error"] = "%s: %s" % (e.__class__.__name__, e)
            traceback.print_exc()
            # 【扩展生态 2026-12-05 bravo】失败回滚：setup/exec 半途抛异常时，模块内已
            # 执行的 route_post/ui.mount/tool.register 等注册物已写入全局注册表——若不
            # 清理，插件标记 error 但路由/工具仍活着（半残假活，可被请求命中）。
            # 复用 teardown 的注销链 _cleanup_registrations（best-effort：先尝试插件自身
            # mod.teardown 收尾，再强制注销其全部登记物），清完 module=None 防半残复用。
            try:
                self._cleanup_registrations(pid)
            except Exception:
                traceback.print_exc()
            self._audit("enable", pid, False, info["error"])
            return {"ok": False, "error": info["error"]}

    def _cleanup_registrations(self, pid):
        """注销某插件已写入全局注册表的全部登记物（路由/事件/挂载/工具/实现/定时）。
        teardown 的注册表清理部分抽出为独立方法（2026-12-05 bravo）：
        - teardown(pid)：完整停用（先调插件 mod.teardown 让插件自己收尾，再清注册表）
        - _cleanup_registrations(pid)：仅清注册表（enable 失败回滚用——插件 setup 半途
          抛异常，不应再调用其 mod.teardown，只清它已写入的登记物）
        调用方均处于持 self._lock 状态（RLock 可重入，teardown 自身不重复取锁）。"""
        info = self.plugins.get(pid)
        if not info:
            return
        mod = info.get("module")
        try:
            if mod and hasattr(mod, "teardown"):
                mod.teardown(PluginContext(self, info["manifest"]))
        except Exception:
            traceback.print_exc()
        self.tools = {k: v for k, v in self.tools.items() if v.get("_plugin") != pid}
        self.bus.off_plugin(pid)
        # S8：注销该插件注册的路由（必须在 mounts 过滤前收集）
        # T2.4：restore=True——插件曾覆盖静态接线（domain_*）的 key 时回栈恢复原注册者
        for _m in [m for m in self.mounts if m["plugin"] == pid and m.get("_unreg")]:
            try:
                from routes.dispatcher import unregister as _unreg_route
                _unreg_route(_m["_unreg"][1], restore=True)
            except Exception:
                pass
        self.mounts = [m for m in self.mounts if m["plugin"] != pid]
        self.ui_mounts = [m for m in self.ui_mounts if m["plugin"] != pid]
        self._schedule = [s for s in self._schedule if s[0] != pid]
        pv = (info.get("manifest") or {}).get("provides")
        if pv and self.implementations.get(pv) == pid:
            self.implementations.pop(pv, None)
        # 【插件生态攻坚 2026-12-05 bravo】注销该插件全部 contributions（静态+运行时）
        try:
            self.contributions.remove_plugin(pid)
        except Exception:
            traceback.print_exc()
        # 【插件生态攻坚二阶段 2026-12-05 alpha】侧车进程回收（best-effort：
        # 侧车未启用时 no-op；启用过则 terminate/kill 子进程，防孤儿）
        try:
            from extensions import plugin_sidecar as _ps
            _ps.disable_sidecar(pid)
            info.pop("sidecar", None)
        except Exception:
            traceback.print_exc()
        modname = "zfplugin_" + pid.replace(".", "_").replace("/", "_").replace("-", "_")
        sys.modules.pop(modname, None)

    def _import_plugin(self, dir_name, entry, pid):
        """以独立模块名导入插件入口，避免与 server 内部模块混淆。"""
        # 【2026-12-06 权限模型统一 alpha·bravo 审出缺陷#1】entry 路径边界闸：
        # realpath 后必须仍落在插件目录内，防 entry='../../server/xxx.py' 类
        # 目录穿越加载宿主任意 .py（逃过 hash 白名单窗口期的纵深防线）。
        path = os.path.realpath(os.path.join(_core._PLUGIN_ROOT, dir_name, entry))
        _root_real = os.path.realpath(os.path.join(_core._PLUGIN_ROOT, dir_name)) + os.sep
        if not (path.startswith(_root_real) and path.endswith(".py")):
            raise PermissionError("entry escapes plugin dir: %r (pid=%s)" % (entry, pid))
        name = "zfplugin_" + pid.replace(".", "_").replace("/", "_").replace("-", "_")
        if name in sys.modules:
            return sys.modules[name]
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            # T8 修复（2026-11-23）：exec 失败必须移出缓存——否则半残模块（无 setup）
            # 被下次 enable 复用，插件被标记 enabled 但路由/挂载从未注册（空壳假启用）
            sys.modules.pop(name, None)
            raise
        return mod

    # ---- 热插拔 API
    def enable(self, pid):
        with self._lock:
            r = self._enable_locked(pid)
            self.load_all()  # 依赖它的插件可能因此可启用
            return r
    # 核心插件不可禁用保护（B2 防自锁）：manager.zf-console 提供全部 /api/plugin-manager/*
    # 管理 API，一旦被 disable 即管理通道永久消失（重启后 disable 持久化仍生效），
    # 任何插件都无法再启用 → 管理面死锁。核心清单禁改 manifest 绕过：校验在内核层。
    # T0（2026-11-23）修漂移：清单原为 {"zf-console"}，插件 id 实为 manager.zf-console，
    # 守卫失配即失效；单一真源归内核，zf-console 前端标记改读此处（kernel.core_plugins()），
    # load_all 时对账告警防再度漂移。
    _CORE_PLUGINS = {"manager.zf-console"}

    @classmethod
    def core_plugins(cls):
        """核心插件 id 集合（只读视图）。管理器插件下发 core 标记一律以此为准。"""
        return set(cls._CORE_PLUGINS)

    def verify_core_plugins(self):
        """启动对账（策划案 v4 T0-4）：核心清单里的 id 必须真实存在于注册表。"""
        missing = [pid for pid in sorted(self._CORE_PLUGINS)
                   if pid not in self.plugins]
        if missing:
            log.info("[kernel][对账告警] 核心插件清单含不存在项: %s "
                  "(防自锁守卫将落空，检查 _CORE_PLUGINS 与 manifest id 是否漂移)" % missing)
        return missing

    # ---- 启停审计（扩展生态 2026-12-05 bravo）
    def _audit(self, action, pid, ok, detail=None, extra=None):
        """启停动作审计：环形缓冲 + jsonl 追加落盘。永不抛异常（审计失败不影响主流程）。
        action ∈ enable/disable/reload/set_implementation/enable_dep_chain"""
        try:
            import time as _t
            rec = {"ts": _t.time(), "action": action, "plugin": pid,
                   "ok": bool(ok), "detail": detail or ""}
            if extra:
                rec["extra"] = extra
            self._audit_buf.append(rec)
            if _core._STATE_PATH:
                _ap = os.path.normpath(os.path.join(
                    os.path.dirname(_core._STATE_PATH), "plugin_audit.jsonl"))
                os.makedirs(os.path.dirname(_ap), exist_ok=True)
                if self._audit_fp is None or self._audit_fp.closed:
                    self._audit_fp = io.open(_ap, "a", encoding="utf-8")
                self._audit_fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
                self._audit_fp.flush()
            try:
                log.info("[kernel][审计] %s %s ok=%s %s" % (action, pid, ok, detail or ""))
            except Exception:
                pass
        except Exception:
            try:
                traceback.print_exc()
            except Exception:
                pass

    def audit_recent(self, limit=50):
        """查询最近启停审计记录（管理端只读口用）。"""
        with self._lock:
            items = list(self._audit_buf)
            return items[-max(1, min(int(limit), 200)):]

    def dependents_of(self, pid):
        """查询 enabled 名单内硬依赖 pid 的插件（disable 影响面预览用）。"""
        with self._lock:
            out = []
            for other, info in self.plugins.items():
                if other == pid or info["status"] != "enabled":
                    continue
                m = info.get("manifest")
                if not m:
                    continue
                deps = m.get("depends", []) or []
                if any(not d.startswith("?") and d.lstrip("?") == pid for d in deps):
                    out.append(other)
            return sorted(out)

    def disable(self, pid, force=False, cascade=False):
        # 锁审计（2026-11-26）：本函数持 self._lock 调 teardown（teardown 内部不再取 manager 锁，
        # bus.off_plugin 只取 EventBus 自己的锁，无重入死锁风险）；discard+_save_states 与
        # _enable_locked 的 add+_save_states 对称。【2026-11-26 修禁用复活】此前只 teardown
        # 不改 enabled 名单也不落盘 -> 重启后 load_all 按 enabled 名单把插件重新启用（禁用假动作）。
        # 【扩展生态 2026-12-05 bravo·依赖影响面】新增可选参数（默认关闭，全部旧调用方
        # 行为不变——唯一外部调用点 plugins/zf-console/main.py L133/L139 原样兼容）：
        # ① 默认拒绝禁用「仍被 enabled 插件硬依赖」的插件（返回 dependents 清单）；
        # ② force=True 旧语义强禁（reload 通道用，禁后依赖方按既有机制标 missing-dep）；
        # ③ cascade=True 级联：拓扑序先禁依赖方再禁自身（依赖方列表本身按 depends 深度排序）。
        with self._lock:
            if pid in self._CORE_PLUGINS:
                self._audit("disable", pid, False, "core plugin cannot be disabled (self-lock guard)")
                return {"ok": False, "error": f"core plugin '{pid}' cannot be disabled (self-lock guard)"}
            info = self.plugins.get(pid)
            if not info:
                return {"ok": False, "error": "not found"}
            deps_on_me = self.dependents_of(pid)
            if deps_on_me and not force and not cascade:
                _msg = ("in use by %d enabled plugin(s) hard-depending on it: %s; "
                        "pass force=true to disable anyway, or cascade=true to disable them first"
                        % (len(deps_on_me), ", ".join(deps_on_me)))
                self._audit("disable", pid, False, _msg)
                return {"ok": False, "error": _msg, "dependents": deps_on_me}
            disabled_now = []
            if cascade and deps_on_me:
                # 拓扑序禁依赖方：按 depends 深度升序（浅层先禁，深层后禁）
                def _depth(opid, seen=frozenset()):
                    if opid in seen or opid not in self.plugins:
                        return 0
                    m = self.plugins[opid].get("manifest")
                    _deps = (m.get("depends", []) if m else []) or []
                    return 1 + max([_depth(d.lstrip("?"), seen | {opid}) for d in _deps] + [0])
                for dp in sorted(deps_on_me, key=_depth):
                    self.teardown(dp)
                    self._enabled.discard(dp)
                    self.plugins[dp]["status"] = "disabled"
                    self.plugins[dp]["module"] = None
                    self._audit("disable", dp, True, "cascade: hard-dep of %s" % pid)
                    disabled_now.append(dp)
                if disabled_now:
                    self._save_states()
            self.teardown(pid)
            self._enabled.discard(pid)
            self._save_states()
            self._audit("disable", pid, True,
                        "cascade disabled %d dependent(s)" % len(disabled_now) if disabled_now else None)
            return {"ok": True, "cascade_disabled": disabled_now}

    def teardown(self, pid):
        info = self.plugins.get(pid)
        if not info:
            return {"ok": False, "error": "not found"}
        # 【扩展生态 2026-12-05 bravo】注册表注销收拢进 _cleanup_registrations
        # （teardown 与 enable 失败回滚共用同一清理链：mod.teardown 收尾 +
        #  路由/事件/挂载/工具/实现/定时/sys.modules 全量注销）。
        self._cleanup_registrations(pid)
        info["module"] = None
        info["status"] = "disabled"
        return {"ok": True}

    def reload(self, pid):
        with self._lock:
            self.teardown(pid)
            # T8 修复：原句 del sys.modules[pid] 删错键（pid≠模块名），缓存从未清过
            modname = "zfplugin_" + pid.replace(".", "_").replace("/", "_").replace("-", "_")
            sys.modules.pop(modname, None)
            # 【v24 连带子模块 2026-11-29 用户问「重启后面板为啥没有了」】只 purge 主模块时，
            # 主模块 import 的子模块仍命中 sys.modules 缓存 → reload 拿到的还是旧代码，
            # 热修失效（本次实锤：route.collab 的 collab_channel 以裸名缓存，恢复期死链清理
            # 逻辑写了没生效）。根因同 T8，一并根治：扫描插件目录自带的 .py 文件名，
            # purge 对应裸名子模块（只清该插件自己的文件，不误伤无关模块）。
            prefix = modname + "_"
            for stale in [k for k in sys.modules if k.startswith(prefix)]:
                sys.modules.pop(stale, None)
            try:
                # 【F821 修复 2026-12-02】原句引用了未定义的 info（reload 作用域没有该变量），
                # 且 info[1]["path"]/info.get(pid) 与 plugins 字典形状（键 dir/manifest/module/status）
                # 不符——异常被下方 except 吞掉，连带裸名子模块 purge 自上线起从未生效（死代码）。
                _pinfo = self.plugins.get(pid) or {}
                _pdir = os.path.join(_core._PLUGIN_ROOT, _pinfo.get("dir") or '') if _pinfo.get("dir") else None
                _own = {os.path.splitext(f)[0] for f in os.listdir(_pdir)
                        if f.endswith(".py")} if _pdir and os.path.isdir(_pdir) else set()
                for stale in [k for k in sys.modules if k in _own]:
                    # __file__ 归属校验：只清真的从本插件目录加载的裸名模块，同名 stem 的服务端模块不误伤
                    _mfile = getattr(sys.modules[stale], '__file__', None) or ''
                    if _mfile and os.path.dirname(os.path.abspath(_mfile)) == os.path.abspath(_pdir):
                        sys.modules.pop(stale, None)
            except (OSError, KeyError, TypeError):
                pass  # 目录不可读→跳过裸名清理（主模块 purge 不受影响）
            return self._enable_locked(pid)

    def set_implementation(self, provides, pid):
        with self._lock:
            info = self.plugins.get(pid)
            if not info or info["status"] != "enabled":
                return {"ok": False, "error": "target plugin not enabled"}
            if (info["manifest"].get("provides") or "") != provides:
                return {"ok": False, "error": "plugin does not provide %s" % provides}
            _prev = self.implementations.get(provides)
            self.implementations[provides] = pid
            self._save_states()
            self._audit("set_implementation", pid, True,
                        "provides=%s (prev=%s)" % (provides, _prev or "-"), {"provides": provides})
            return {"ok": True}

    def resolve(self, provides):
        """取某能力的当前实现插件 id（替代机制查询入口）。"""
        return self.implementations.get(provides)

    def list_tools(self):
        """T3 桥（策划案v4 K3）：全部内核注册工具的定义面（含 _plugin 归属，剔 exec 执行体）。
        引擎侧经此把插件工具合并进对话工具清单；engines 内部注册表收编随 T3 主体推进。"""
        with self._lock:
            return {name: {k: v for k, v in d.items() if k != "exec"}
                    for name, d in self.tools.items()}

    def register_schedule(self, pid, item):
        self._schedule.append((pid, item))

    def set_config(self, pid, cfg):
        with self._lock:
            self.plugin_config.setdefault(pid, {}).update(cfg)
            self._save_states()

    def list_plugins(self):
        with self._lock:
            return [{"id": pid,
                     "name": (i.get("manifest") or {}).get("name", pid),
                     "type": (i.get("manifest") or {}).get("type"),
                     "version": (i.get("manifest") or {}).get("version"),
                     "provides": (i.get("manifest") or {}).get("provides"),
                     "description": (i.get("manifest") or {}).get("description"),
                     "status": i["status"],
                     "error": i["error"]} for pid, i in self.plugins.items()]

    def status(self):
        return {"kernel": KERNEL_VERSION,
                "plugins": self.list_plugins(),
                "tools": sorted(self.tools),
                "mounts": self.mounts,
                "implementations": self.implementations}


# 模块级单例（server 最小引导时 init）
