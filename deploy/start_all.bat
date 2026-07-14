@echo off
REM Старт доски + фоновый watcher расписания
set ROOT=%~dp0..
cd /d "%ROOT%"

if exist "%ROOT%\venv\Scripts\python.exe" (
  set PY="%ROOT%\venv\Scripts\python.exe"
) else (
  set PY=python
)

if not exist "%ROOT%\deploy\logs" mkdir "%ROOT%\deploy\logs"

echo Starting board_server on :8787 ...
start "TatarskyNerv-Board" /MIN cmd /c %PY% board_server.py --no-open --port 8787 ^> "%ROOT%\deploy\logs\board.log" 2^>^&1

echo Starting scheduler loop ...
start "TatarskyNerv-Scheduler" /MIN cmd /c %PY% scheduler.py --poll 60 ^> "%ROOT%\deploy\logs\scheduler.log" 2^>^&1

echo.
echo Board: http://127.0.0.1:8787/
echo Logs:  deploy\logs\
timeout /t 2 >nul
start http://127.0.0.1:8787/
