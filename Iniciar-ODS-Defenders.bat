@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel%==0 (
  start "ODS Defenders" cmd /c "timeout /t 2 >nul & start http://localhost:8080"
  py -3 server.py --host 127.0.0.1 --port 8080
) else (
  where python >nul 2>nul
  if %errorlevel%==0 (
    start "ODS Defenders" cmd /c "timeout /t 2 >nul & start http://localhost:8080"
    python server.py --host 127.0.0.1 --port 8080
  ) else (
    echo No se encuentra Python. Instala Python 3.10 o posterior y vuelve a intentarlo.
    pause
  )
)
