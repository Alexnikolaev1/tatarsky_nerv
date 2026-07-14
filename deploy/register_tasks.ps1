#Requires -Version 5.1
<#
.SYNOPSIS
  Регистрирует задачи Планировщика Windows:
    - утренний/вечерний прогон пайплайна
    - автозапуск живой доски при входе в систему

Запускать от администратора.
#>
param(
  [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path,
  [string]$Morning = "07:30",
  [string]$Evening = "18:00"
)

$ErrorActionPreference = "Stop"
$python = Join-Path $ProjectRoot "venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
  $python = (Get-Command python).Source
}

function Register-NervTask($name, $args, $trigger) {
  $existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
  if ($existing) {
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
  }
  $action = New-ScheduledTaskAction -Execute $python -Argument $args -WorkingDirectory $ProjectRoot
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Description "Татарский Нерв" | Out-Null
  Write-Host "Задача: $name"
}

# Прогоны
$t1 = New-ScheduledTaskTrigger -Daily -At $Morning
$t2 = New-ScheduledTaskTrigger -Daily -At $Evening
Register-NervTask "TatarskyNerv-Morning" "scheduler.py --once" $t1
Register-NervTask "TatarskyNerv-Evening" "scheduler.py --once" $t2

# Доска при логоне
$tLogon = New-ScheduledTaskTrigger -AtLogOn
Register-NervTask "TatarskyNerv-Board" "board_server.py --no-open --port 8787" $tLogon

Write-Host ""
Write-Host "Зарегистрировано." -ForegroundColor Green
Write-Host "Доска: http://127.0.0.1:8787/"
Write-Host "Проверка: Get-ScheduledTask | Where-Object TaskName -like 'TatarskyNerv*'"
