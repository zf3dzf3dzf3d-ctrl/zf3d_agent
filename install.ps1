# =============================================================================
# ZF3D Agent ∞ - One-shot installer for Windows (PowerShell 5.1+)
# 对标 uv install.ps1 / rustup 模式：Python 探测 → 版本闸 → venv 自举 →
# 哈希锁依赖安装 → doctor 装后自检。幂等：重复运行=升级，不毁数据。
#
# 用法:
#   .\install.ps1                 # 默认全流程安装
#   .\install.ps1 -Uninstall      # 删除 .venv + 登录态（browser_profile/凭据表；-KeepLogins 可保留；private/ 数据保留）
#
# 参数/环境变量覆盖:
#   -Python <path>   或 $env:ZF_PYTHON   指定解释器（跳过自动探测）
#   -Venv <path>     或 $env:ZF_VENV     指定 venv 位置（默认 <repo>\.venv）
#   $env:ZF_NO_DOCTOR=1                  跳过装后 doctor 自检
# =============================================================================
[CmdletBinding()]
param(
  [string]$Python = $(if ($env:ZF_PYTHON) { $env:ZF_PYTHON } else { '' }),
  [string]$Venv = $(if ($env:ZF_VENV) { $env:ZF_VENV } else { '' }),
  [switch]$Uninstall,
  [switch]$KeepLogins   # 【v43 echo 用户反馈#8】保留登录态（默认卸载即清）
)
$ErrorActionPreference = 'Continue'  # 外部命令 stderr(py.exe "No suitable runtime" 等)不当致命异常；错误语义靠显式 $LASTEXITCODE 检查 + Fail 非零退出
Set-Location -LiteralPath (Split-Path -Parent $MyInvocation.MyCommand.Path)

function Info($m) { Write-Host "[install] $m" -ForegroundColor Green }
function Warn($m) { Write-Host "[warn] $m"    -ForegroundColor Yellow }
function Fail($m) { Write-Host "[error] $m"   -ForegroundColor Red; exit 1 }

# ---- -Uninstall：删 venv + 登录态（browser_profile/凭据表）；记忆数据 private/ 保留 ----
if ($Uninstall) {
  $vd = if ($Venv) { $Venv } else { Join-Path (Get-Location) '.venv' }
  if (Test-Path $vd) { Remove-Item -Recurse -Force $vd; Info "已卸载：删除 $vd" }
  else { Warn "未发现 $vd" }
  # 【v43 2026-12-09 echo 用户反馈#8】卸载必须连登录态一起删（此前只删 venv，登录状态残留）
  if (-not $KeepLogins) {
    $bp = Join-Path (Get-Location) 'server\data\browser_profile'
    if (Test-Path $bp) { Remove-Item -Recurse -Force $bp; Info "已清除浏览器登录态档案 browser_profile" }
    Get-ChildItem (Join-Path (Get-Location) 'server\data') -Filter 'credentials*.json' -ErrorAction SilentlyContinue | ForEach-Object { Remove-Item -Force $_.FullName; Info ("已清除凭据表 " + $_.Name) }
    Info "登录态已清除（想保留请在卸载时加 -KeepLogins）"
  } else {
    Warn "已按 -KeepLogins 保留登录态"
  }
  Info "数据目录 private/ 与 private/version.json 保留未动；如需彻底清除请手动删除。"
  exit 0
}

# ---- 版本自描述：读 private/version.json 唯一真源（config.py L91-108 同源）----
$AppVersion = 'unknown'
if (Test-Path 'private\version.json') {
  try { $AppVersion = (Get-Content 'private\version.json' -Raw | ConvertFrom-Json).version } catch {}
}
Info "ZF3D Agent ∞ v$AppVersion — Windows installer (PowerShell)"

# ---- 步骤 1/5 Python 探测：参数 > 内嵌 python\ > py launcher > python3.13/12/11 > python ----
$cands = @()
if ($Python) { $cands = @($Python) }
else {
  # 内嵌运行时优先（发行包形态）：必须用控制台子系统 python\python.exe——
  # GUI 启动器（朱峰智能体无限.exe/pythonw 系）stdout 不可捕获、rc 不同步返回，安装器探测/doctor 均不可用
  if (Test-Path 'python\python.exe') { $cands += 'python\python.exe' }
  $pyc = Get-Command py -ErrorAction SilentlyContinue
  if ($pyc) {
    foreach ($v in @('-3.13', '-3.12', '-3.11')) {
      $exePath = & $pyc.Source $v -c 'import sys; print(sys.executable)' 2>$null
      if ($LASTEXITCODE -eq 0 -and $exePath) { $cands += "$exePath".Trim(); break }
    }
  }
  foreach ($c in @('python3.13', 'python3.12', 'python3.11', 'python3', 'python')) {
    if (Get-Command $c -ErrorAction SilentlyContinue) { $cands += $c }
  }
}
if (-not $cands -or $cands.Count -eq 0) {
  Fail "未找到 Python。请任选其一后重跑：
  1) winget install Python.Python.3.12
  2) https://www.python.org/downloads/ 安装时勾选 Add to PATH
  3) 或 .\install.ps1 -Python <python.exe 完整路径>"
}

$Py = $null
$SelfContained = $false
foreach ($c in $cands) {
  & $c -c 'import sys' 2>$null
  if ($LASTEXITCODE -ne 0) { continue }
  # 发行包自包含特判：内嵌运行时依赖已预装（import server 代码即证）但通常缺 ensurepip
  if ($c -like 'python\*') {
    & $c -c "import sys; sys.path.insert(0,'server'); import handler_routes" 2>$null
    if ($LASTEXITCODE -eq 0) { $Py = $c; $SelfContained = $true; break }
  }
  # venv 能力闸：缺 ensurepip 的解释器无法自举 venv（Debian 无 python3-venv 同类坑前置化）
  & $c -c 'import venv, ensurepip' 2>$null
  if ($LASTEXITCODE -eq 0) { $Py = $c; break }
}
if (-not $Py) {
  Fail "未找到可用的 Python（需 venv 能力或发行包自包含运行时）。请任选其一后重跑：
  1) winget install Python.Python.3.12
  2) https://www.python.org/downloads/ 安装时勾选 Add to PATH
  3) Debian/Ubuntu 补: sudo apt install python3-venv
  4) 或 .\install.ps1 -Python <python.exe 完整路径>"
}

# ---- 步骤 2/5 版本闸：>= 3.11（真源 server/doctor.py L30 MIN_PY）----
# 注：-c 代码必须避免嵌套双引号——PS 5.1 向原生 exe 传参不转义内层双引号（Python 会收到碎片代码 SyntaxError），
#     故用 sys.stdout.write + chr(32) 产出 "maj min"（PS 7.3+ 才修复该传参缺陷，Win10/11 默认仍是 5.1）
$vout = & $Py -c 'import sys; sys.stdout.write(str(sys.version_info[0]) + chr(32) + str(sys.version_info[1]))' 2>$null
if ($LASTEXITCODE -ne 0 -or -not $vout) { Fail "无法获取 $Py 版本" }
$maj, $min = $vout.Trim().Split(' ')
if ([int]$maj -lt 3 -or ([int]$maj -eq 3 -and [int]$min -lt 11)) {
  Fail "Python >= 3.11 required, got $(& $Py -V 2>&1)。用 -Python 指定新版解释器或按上方指引安装。"
}
Info "[1/5] Python : $(& $Py -V 2>&1) @ $Py"

# ---- 步骤 3/5 venv 自举（幂等：已存在则复用=升级语义；发行包自包含模式跳过）----
$VenvDir = if ($Venv) { $Venv } else { Join-Path (Get-Location) '.venv' }
$Vpy = Join-Path $VenvDir 'Scripts\python.exe'
if ($SelfContained) {
  Info "[3/5] 发行包自包含模式：内嵌运行时依赖已预装，跳过 venv/pip"
  $Vpy = $Py
} elseif (Test-Path $Vpy) {
  Info "[3/5] 复用现有虚拟环境 $VenvDir"
} else {
  Info "[3/5] 创建虚拟环境 $VenvDir ..."
  & $Py -m venv $VenvDir
  if ($LASTEXITCODE -ne 0) { Fail "venv 创建失败（exit $LASTEXITCODE）" }
}

# ---- 步骤 4/5 依赖安装：requirements.lock --require-hashes 供应链强校验 ----
if ($SelfContained) {
  Info "[4/5] 跳过依赖安装（自包含模式）"
} else {
$Lock = 'server\requirements.lock'
if (-not (Test-Path $Lock)) { Fail "缺 $Lock（依赖锁文件）— 请确认安装包完整" }
Info "[4/5] 安装依赖（--require-hashes SHA256 锁校验，约 1-5 分钟）..."
& $Vpy -m pip install --upgrade pip *> $null
$winLock = 'server\requirements.win.lock'
$lockArgs = if (Test-Path $winLock) { @('--require-hashes', '-r', $winLock) } else { @('--require-hashes', '-r', $Lock) }
& $Vpy -m pip install @lockArgs
if ($LASTEXITCODE -ne 0) { Fail "依赖安装失败（exit $LASTEXITCODE）。网络/代理问题请配置 pip 镜像后重跑。" }
}

# ---- 步骤 5/5 装后自检：doctor 16 项（上轮交付直接复用）----
if ($env:ZF_NO_DOCTOR -ne '1') {
  Info "[5/5] doctor 装后自检 ..."
  & $Vpy server\doctor.py
  if ($LASTEXITCODE -ne 0) {
    Warn "doctor 发现问题（不阻断安装）。详情: $Vpy server\doctor.py 手动复检"
  }
} else {
  Info "[5/5] 跳过 doctor（ZF_NO_DOCTOR=1）"
}

# ---- 收尾：下一步指引 ----
$Port = 8630
try { $Port = (Get-Content 'private\port.json' -Raw | ConvertFrom-Json).api_port } catch {}
Write-Host ''
Info "安装完成 ✔"
Info "  启动 : .\.start_web_agent.bat   （或双击 .启动朱峰智能体.bat）"
Info "  访问 : http://127.0.0.1:$Port/"
Info "  浏览器自动化可选装: $Vpy -m playwright install chromium"
Info "  自检 : $Vpy server\doctor.py    （--json 机器可读）"
Info "  卸载 : .\install.ps1 -Uninstall （清登录态；-KeepLogins 保留；记忆 private/ 保留）"
