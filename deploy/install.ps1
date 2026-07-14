#Requires -Version 5.1
<#
.SYNOPSIS
  Установка «Татарский Нерв» для редакции (venv + зависимости + ярлыки).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\install.ps1
#>
param(
  [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [switch]$SkipDeps
)

$ErrorActionPreference = "Stop"
Set-Location $ProjectRoot

Write-Host "== Татарский Нерв: установка ==" -ForegroundColor Cyan
Write-Host "Каталог: $ProjectRoot"

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
  throw "Python не найден в PATH. Установите Python 3.10+ и повторите."
}

$venvPath = Join-Path $ProjectRoot "venv"
if (-not (Test-Path $venvPath)) {
  Write-Host "Создаю venv..."
  python -m venv venv
}

$pip = Join-Path $venvPath "Scripts\pip.exe"
$pythonVenv = Join-Path $venvPath "Scripts\python.exe"
if (-not (Test-Path $pythonVenv)) {
  throw "Не удалось создать venv"
}

if (-not $SkipDeps) {
  Write-Host "Ставлю зависимости..."
  & $pythonVenv -m pip install --upgrade pip
  & $pip install -r (Join-Path $ProjectRoot "requirements.txt")
}

foreach ($d in @("data", "logs", "output", "deploy\logs")) {
  $p = Join-Path $ProjectRoot $d
  if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p | Out-Null }
}

# Ярлыки на рабочий стол пользователя
$desktop = [Environment]::GetFolderPath("Desktop")
$ws = New-Object -ComObject WScript.Shell

function New-Shortcut($name, $target, $args, $workdir) {
  $path = Join-Path $desktop $name
  $sc = $ws.CreateShortcut($path)
  $sc.TargetPath = $target
  $sc.Arguments = $args
  $sc.WorkingDirectory = $workdir
  $sc.Save()
  Write-Host "Ярлык: $path"
}

New-Shortcut "Татарский Нерв — Доска.lnk" $pythonVenv "board_server.py" $ProjectRoot
New-Shortcut "Татарский Нерв — Прогон.lnk" $pythonVenv "main.py" $ProjectRoot
New-Shortcut "Татарский Нерв — Старт сервисов.lnk" "cmd.exe" "/c `"$(Join-Path $ProjectRoot 'deploy\start_all.bat')`"" $ProjectRoot

Write-Host ""
Write-Host "Готово." -ForegroundColor Green
Write-Host "Дальше (от администратора):"
Write-Host "  powershell -ExecutionPolicy Bypass -File deploy\register_tasks.ps1"
Write-Host "Или вручную: deploy\start_all.bat"
