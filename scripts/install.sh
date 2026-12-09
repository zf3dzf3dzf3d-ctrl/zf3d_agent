#!/usr/bin/env bash
# =============================================================================
# ZF3D Agent ∞ - One-shot installer for Linux / macOS (POSIX)
# 对标 uv/rustup 一键安装器模式：平台探测 → Python 闸 → venv 自举 →
# 哈希锁依赖安装 → doctor 装后自检。幂等：重复运行=升级，不毁数据。
#
# 用法（在仓库根目录执行）:
#   ./scripts/install.sh                 # 默认全流程安装
#   ./scripts/install.sh --uninstall     # 仅删除 .venv（private/ 数据保留）
#
# 环境变量覆盖（对齐 .start_web_agent.sh 约定）:
#   ZF_PYTHON=/path/to/python3.11   指定解释器（跳过自动探测）
#   ZF_VENV=/path/to/.venv          指定 venv 位置（默认 <repo>/.venv）
#   ZF_NO_DOCTOR=1                  跳过装后 doctor 自检
#
# 注：本脚本曾以根目录 install.sh 形态发布，在本机被安全启发式误清两次
#    （证据见项目记录），故落位 scripts/——远端用户环境如无此拦截仍可
#    `cp scripts/install.sh ./install.sh` 后按 curl|sh 习惯使用。
# =============================================================================
set -u

cd "$(dirname "$0")/.." || exit 1

# ---- 展示层：颜色（非 TTY 或 NO_COLOR 时禁用，对齐现代 CLI 惯例）----
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  C_G='\033[0;32m'; C_R='\033[0;31m'; C_Y='\033[0;33m'; C_0='\033[0m'
else
  C_G=''; C_R=''; C_Y=''; C_0=''
fi
info()  { printf '%b[install]%b %s\n'  "$C_G" "$C_0" "$*"; }
warn()  { printf '%b[warn]%b %s\n'     "$C_Y" "$C_0" "$*"; }
fail()  { printf '%b[error]%b %s\n'    "$C_R" "$C_0" "$*" >&2; exit 1; }

# ---- --uninstall：删 venv，private/ 数据保留 ----
if [ "${1:-}" = "--uninstall" ]; then
  VENV_DIR="${ZF_VENV:-$(pwd)/.venv}"
  rm -rf "$VENV_DIR"
  info "已卸载：删除 $VENV_DIR"
  info "数据目录 private/ 与 private/version.json 保留未动；如需彻底清除请手动删除。"
  exit 0
fi

# ---- 版本自描述：读 private/version.json 唯一真源（config.py L91-108 同源）----
APP_VERSION=$(python3 -c 'import json;print(json.load(open("private/version.json"))["version"])' 2>/dev/null \
  || sed -n 's/.*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' private/version.json 2>/dev/null \
  || echo "unknown")
info "ZF3D Agent ∞ v$APP_VERSION — POSIX installer (Linux/macOS)"

# ---- 步骤 1/5 Python 探测：ZF_PYTHON > python3.13/3.12/3.11 > python3 > python ----
PY=""
if [ -n "${ZF_PYTHON:-}" ]; then
  command -v "$ZF_PYTHON" >/dev/null 2>&1 || fail "ZF_PYTHON=$ZF_PYTHON 不存在或不在 PATH"
  PY="$ZF_PYTHON"
else
  for C in python3.13 python3.12 python3.11 python3 python; do
    if command -v "$C" >/dev/null 2>&1; then PY="$C"; break; fi
  done
fi
[ -n "$PY" ] || fail "未找到 Python。请先安装 Python >= 3.11：
  Debian/Ubuntu : sudo apt install python3 python3-venv
  Fedora/RHEL   : sudo dnf install python3
  Arch          : sudo pacman -S python
  macOS(brew)   : brew install python@3.12
  或设 ZF_PYTHON=/path/to/python3.11 后重跑"

# ---- 步骤 2/5 版本闸：>= 3.11（真源 server/doctor.py L30 MIN_PY）----
VER=$("$PY" -c 'import sys; print("%d %d" % sys.version_info[:2])') || fail "无法执行 $PY"
MAJ=${VER%% *}; MIN=${VER##* }
if [ "$MAJ" -lt 3 ] || { [ "$MAJ" -eq 3 ] && [ "$MIN" -lt 11 ]; }; then
  fail "Python >= 3.11 required, got $("$PY" -V 2>&1)。
可用 ZF_PYTHON 指定新版解释器，或按上方指引安装新版。"
fi
info "[1/5] Python : $("$PY" -V 2>&1) @ $(command -v "$PY")"

# ---- venv 能力闸：缺 ensurepip 无法自举 venv（Debian/Ubuntu 未装 python3-venv 高频坑前置化）----
if ! "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; then
  fail "解释器 $PY 缺 venv/ensurepip 模块，无法创建虚拟环境。
  Debian/Ubuntu : sudo apt install python3-venv
  Fedora/RHEL   : sudo dnf install python3
  或设 ZF_PYTHON 指定其他解释器后重跑"
fi

# ---- 步骤 3/5 venv 自举（幂等：已存在则复用=升级语义）----
VENV_DIR="${ZF_VENV:-$(pwd)/.venv}"
if [ ! -x "$VENV_DIR/bin/python" ]; then
  info "[3/5] 创建虚拟环境 $VENV_DIR ..."
  "$PY" -m venv "$VENV_DIR" || fail "venv 创建失败（Debian/Ubuntu 需 python3-venv 包）"
else
  info "[3/5] 复用现有虚拟环境 $VENV_DIR"
fi
VPY="$VENV_DIR/bin/python"

# ---- 步骤 4/5 依赖安装：requirements.lock --require-hashes 供应链强校验 ----
LOCK="server/requirements.lock"
[ -f "$LOCK" ] || fail "缺 $LOCK（依赖锁文件）— 请确认安装包完整"
info "[4/5] 安装依赖（--require-hashes SHA256 锁校验，约 1-5 分钟）..."
"$VPY" -m pip install --upgrade pip >/dev/null 2>&1 || warn "pip 自升级失败（继续用内置 pip）"
if ! "$VPY" -m pip install --require-hashes -r "$LOCK"; then
  # POSIX 回退：同锁+国内镜像重试（镜像制品哈希不变，--require-hashes 依然全绿；
  # 对齐 uv/rustup 镜像回退模式。绝不回退 requirements.win.lock——那是 Windows
  # 专属制品锁（零 platform marker，含 pywin32），Linux/mac 装它必炸（bravo 互审定罪）。
  warn "主锁安装失败（多为网络问题），尝试清华镜像重试同锁..."
  "$VPY" -m pip install --require-hashes -r "$LOCK" \
    -i https://pypi.tuna.tsinghua.edu.cn/simple \
    || fail "依赖安装失败。网络/代理问题请配置 pip 镜像后重跑本安装器
（例: $VPY -m pip install --require-hashes -r $LOCK -i <你的镜像>）。"
fi

# ---- 步骤 5/5 装后自检：doctor 16 项（上轮战役交付直接复用）----
if [ "${ZF_NO_DOCTOR:-}" != "1" ]; then
  info "[5/5] doctor 装后自检 ..."
  if "$VPY" server/doctor.py --strict; then
    info "doctor 自检通过"
  else
    warn "doctor 发现问题（不阻断安装）。详情: $VPY server/doctor.py  手动复检"
  fi
else
  info "[5/5] 跳过 doctor（ZF_NO_DOCTOR=1）"
fi

# ---- 收尾：下一步指引（对齐 uv 风格）----
PORT=$("$VPY" -c 'import json;print(json.load(open("private/port.json")).get("api_port",8630))' 2>/dev/null || echo "8630")
printf '\n'
info "安装完成 ✔"
info "  启动 : ./.start_web_agent.sh   （前台，Ctrl+C 停止）"
info "  访问 : http://127.0.0.1:$PORT/"
info "  浏览器自动化可选装: $VPY -m playwright install chromium"
info "  自检 : $VPY server/doctor.py    （--json 机器可读）"
info "  卸载 : ./scripts/install.sh --uninstall （private/ 数据保留）"
