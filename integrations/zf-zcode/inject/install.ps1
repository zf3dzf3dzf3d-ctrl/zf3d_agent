# ZCode 界面替换注入脚本
$src = $PSScriptRoot  # fix3#244: 原硬编码 F: 旧盘旧版路径已失效，改为随脚本所在目录解析
$dst = 'C:\Program Files\ZCode\resources\app'
New-Item -ItemType Directory -Force -Path $dst | Out-Null
Copy-Item "$src\*" $dst -Force
Get-ChildItem $dst
Write-Host 'INJECT OK'
