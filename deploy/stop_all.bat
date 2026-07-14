@echo off
echo Stopping Tatarsky Nerv services...
taskkill /FI "WINDOWTITLE eq TatarskyNerv-Board*" /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq TatarskyNerv-Scheduler*" /F >nul 2>&1
for /f "tokens=2" %%i in ('tasklist /FI "IMAGENAME eq python.exe" /FO LIST ^| findstr /I "PID"') do (
  rem do not kill all python — only our titled windows above
)
echo Done.
