#!/usr/bin/env bash
# 朱峰智能体无限 · WSL2 一键自检+启动器（bravo 席·跨平台攻坚三期 2026-12-06）
#
# 用法：
#   bash scripts/wsl2_setup.sh               # 自检 + 启动服务
#   bash scripts/wsl2_setup.sh --check-only  # 只自检不启动（CI/巡检友好）
#
# 设计（对齐 Microsoft WSL2 官方最佳实践）：
#   1. 必须真正跑在 WSL2 内才继续——WSL1 无完整 systemd/cgroup v2，
#      Docker Desktop 集成也要求 WSL2（wsl1 检出即给升级指引后退出）；
#   2. 代码落在 /mnt/c|/mnt/d（Windows 盘 9P 挂载）时给性能警告——
#      文件 IO 走 9P 协议慢 5~10 倍，官方建议项目放进 Linux 原生路径（~/ 下 git clone）；
#   3. Python 3.11 自检（项目硬要求）：有 3.11 → 继续；没有 → 打印安装命令让用户拍板，不代装；
#   4. Docker 引擎自检（可选）：Windows 侧 Docker Desktop（WSL 集成）或 WSL 内原生引擎均可，
#      不可用只提示不阻塞（服务本体不依赖 docker，容器车道是可选增强）；
#   5. 启动复用仓库唯一 POSIX 启动器 .start_web_agent.sh（单源，不另造启动逻辑）。

set -euo pipefail

CHECK_ONLY=0
[ "${1:-}" = "--check-only" ] && CHECK_ONLY=1

# ---- 定位项目根（脚本在 scripts/ 下）----
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

PASS=0
FAIL=0

ok()   { PASS=$((PASS+1)); printf '  [PASS] %s\n' "$1"; }
warn() { printf '  [WARN] %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf '  [FAIL] %s\n' "$1"; }

echo "== 朱峰智能体无限 · WSL2 环境自检 =="

# ---- 1. WSL 检出与代际判断 ----
if grep -qi microsoft /proc/version 2>/dev/null || [ -n "${WSL_DISTRO_NAME:-}" ]; then
    if uname -r | grep -qi 'WSL2'; then
        ok "WSL2 环境（$(uname -r)）"
    else
        bad "检出为 WSL1（内核 $(uname -r)）——Docker Desktop 集成与完整 systemd 需要 WSL2"
        echo "       升级方法（管理员 PowerShell）：wsl --set-default-version 2 && wsl --set-version <发行版> 2"
    fi
else
    bad "未检出 WSL 环境——本脚本面向 WSL2；原生 Linux 请直接用 .start_web_agent.sh"
fi

# ---- 2. 项目路径性能检查（9P 挂载警告）----
case "$PROJECT_ROOT" in
    /mnt/*|/media/*)
        warn "项目在 Windows 盘挂载路径（$PROJECT_ROOT）——9P 文件 IO 慢 5~10 倍"
        echo "       官方建议：把仓库 git clone 进 Linux 原生路径（如 ~/zf-agent）再运行"
        ;;
    *)
        ok "项目在 Linux 原生路径（$PROJECT_ROOT），文件 IO 全速"
        ;;
esac

# ---- 3. Python 3.11 自检（项目硬要求；候选顺序对齐 .start_web_agent.sh）----
PY_OK=0
PY_BIN=""
for C in python3.13 python3.12 python3.11 python3 python; do
    command -v "$C" >/dev/null 2>&1 || continue
    PY_VER="$("$C" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || echo unknown)"
    if [ "$PY_VER" = "3.11" ]; then
        PY_BIN="$C"
        break
    fi
done
if [ -n "$PY_BIN" ]; then
    ok "Python 3.11 在位（$PY_BIN）"
    PY_OK=1
else
    CUR="$(command -v python3 >/dev/null 2>&1 && python3 -V 2>&1 || echo 未找到)"
    bad "未找到 Python 3.11（当前 python3: $CUR）"
    echo "       安装方法（Ubuntu/Debian）："
    echo "         sudo apt update && sudo apt install -y python3.11 python3.11-venv python3.11-distutils"
    echo "       （ppa:deadsnakes/ppa 视发行版需要自行添加）"
fi

# ---- 4. Docker 引擎自检（可选，不阻塞）----
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    ok "Docker 引擎可用（容器车道可选增强：docker compose up -d）"
else
    warn "Docker 引擎不可用（不影响服务本体；需要容器车道时安装 Docker Desktop 并开启 WSL 集成）"
fi

# ---- 5. 启动器在位检查 ----
if [ -f "$PROJECT_ROOT/.start_web_agent.sh" ]; then
    ok "POSIX 启动器在位（.start_web_agent.sh）"
else
    bad "启动器缺失：$PROJECT_ROOT/.start_web_agent.sh"
fi

echo "== 自检汇总：PASS=$PASS FAIL=$FAIL =="

if [ "$CHECK_ONLY" = "1" ]; then
    [ "$FAIL" -eq 0 ] && exit 0 || exit 1
fi

if [ "$FAIL" -ne 0 ]; then
    echo "存在 FAIL 项，先按上方指引修复再启动。"
    exit 1
fi

if [ "$PY_OK" -ne 1 ]; then
    echo "Python 3.11 未就绪，不启动。"
    exit 1
fi

echo "== 启动服务（复用 .start_web_agent.sh 单源启动逻辑）=="
cd "$PROJECT_ROOT"
exec bash .start_web_agent.sh
