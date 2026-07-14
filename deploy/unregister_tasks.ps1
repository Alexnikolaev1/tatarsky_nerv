#Requires -Version 5.1
<# Удаляет задачи Планировщика TatarskyNerv-* #>
Get-ScheduledTask | Where-Object { $_.TaskName -like "TatarskyNerv*" } | ForEach-Object {
  Unregister-ScheduledTask -TaskName $_.TaskName -Confirm:$false
  Write-Host "Removed $($_.TaskName)"
}
Write-Host "OK"
