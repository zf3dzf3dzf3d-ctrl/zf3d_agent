$ErrorActionPreference='Stop'
# 【D8 盘符债】仓库根由脚本自身位置推导（integrations\zf-zcode\ 上两级），不再硬编码盘符
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
try{
  New-Item -ItemType Directory -Force 'C:\Program Files\ZCode\resources\app' | Out-Null
  Copy-Item (Join-Path $repoRoot 'integrations\zf-zcode\inject\main.js') 'C:\Program Files\ZCode\resources\app\main.js' -Force
  'OK' | Out-File (Join-Path $repoRoot 'integrations\zf-zcode\deploy_result.txt') -Encoding utf8
}catch{
  $_.Exception.Message | Out-File (Join-Path $repoRoot 'integrations\zf-zcode\deploy_result.txt') -Encoding utf8
}
