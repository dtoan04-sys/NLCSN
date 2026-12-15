@echo off
setlocal
title KHOI DONG FLORABOTANIC
set "PROJECT_DIR=%~dp0"
set "BACKEND_DIR=%PROJECT_DIR%ai-service"
set "PYTHON_EXE=%FLORABOTANIC_PYTHON%"
if not defined PYTHON_EXE set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python310\python.exe"
if not exist "%PYTHON_EXE%" (
    echo [!] Khong tim thay Python 3.10. Dat FLORABOTANIC_PYTHON tro den python.exe da cai dependencies.
    goto :failed
)
"%PYTHON_EXE%" -c "import sys, fastapi, uvicorn; sys.exit(sys.version_info[:2] != (3, 10))"
if errorlevel 1 (
    echo [!] Can Python 3.10 voi dependencies cua ai-service\requirements.txt.
    goto :failed
)
set "TAILSCALE_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
set "API_URL=http://127.0.0.1:8000"
set "WEB_URL=http://localhost:5173"
set "TAILSCALE_URL=http://desktop-kto6d9a.taildcb750.ts.net:18768"

if "%USE_SQLITE%"=="1" goto :sqlite_ready
if defined SQLITE_DB_PATH goto :sqlite_ready
echo [1/4] Kiem tra SQL Server SQLEXPRESS...
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; $svc=Get-Service -Name 'MSSQL$SQLEXPRESS'; if ($svc.Status -ne 'Running') { Start-Service -InputObject $svc; $svc.WaitForStatus('Running', [TimeSpan]::FromSeconds(20)) }"
if errorlevel 1 (
    echo [!] Kiem tra dich vu SQLEXPRESS. Neu Windows bao tu choi quyen, chay file nay bang Run as administrator.
    goto :failed
)
goto :start_backend

:sqlite_ready
echo [1/4] Dung SQLite theo bien moi truong.

:start_backend
echo [2/4] Kiem tra FastAPI...
call :check_backend "%API_URL%"
if errorlevel 1 (
    start "FloraBotanic FastAPI" /d "%BACKEND_DIR%" cmd /k ""%PYTHON_EXE%" -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload"
    call :wait_backend
    if errorlevel 1 goto :backend_failed
)

echo [3/4] Kiem tra Tailscale...
set "TAILSCALE_READY="
call :check_backend "%TAILSCALE_URL%"
if errorlevel 1 call :configure_tailscale
call :check_backend "%TAILSCALE_URL%"
if not errorlevel 1 set "TAILSCALE_READY=1"

echo [4/4] Kiem tra Web Frontend...
call :check_web
if errorlevel 1 (
    start "FloraBotanic Frontend" /d "%PROJECT_DIR%frontend-kieng-la" cmd /k "npm run dev -- --host 0.0.0.0 --strictPort"
    for /l %%I in (1,1,20) do (
        call :check_web
        if not errorlevel 1 goto :ready
        call :delay
    )
    echo [!] Frontend chua phan hoi o cong 5173. Xem cua so Frontend.
    goto :failed
)

:ready
start "" "%WEB_URL%"
echo.
echo Web: %WEB_URL%
echo API: %API_URL%
if defined TAILSCALE_READY (
    echo Android: %TAILSCALE_URL%
    echo Da kiem tra /health qua Tailscale tu laptop.
) else (
    echo [!] Web cuc bo da san sang. Tailscale chua phan hoi.
    echo     Mo Tailscale, kiem tra Connected va chay lai file nay.
)
echo Giu laptop thuc va giu cac cua so FastAPI va Frontend dang chay.
pause
exit /b 0

:configure_tailscale
if not exist "%TAILSCALE_EXE%" (
    echo [!] Khong tim thay tailscale.exe.
    exit /b 1
)
"%TAILSCALE_EXE%" serve --bg --http=18768 "%API_URL%"
if errorlevel 1 (
    echo [!] Neu Windows bao tu choi quyen, chay file nay bang Run as administrator.
    exit /b 1
)
exit /b 0

:wait_backend
for /l %%I in (1,1,45) do (
    call :check_backend "%API_URL%"
    if not errorlevel 1 exit /b 0
    call :delay
)
exit /b 1

:check_backend
curl.exe -fsS --noproxy "*" --max-time 3 "%~1/health" 2>nul | findstr /i /c:"FloraBotanic AI Service" >nul
exit /b %errorlevel%

:check_web
curl.exe -fsS --noproxy "*" --max-time 2 "%WEB_URL%/" >nul 2>&1
exit /b %errorlevel%

:delay
ping.exe 127.0.0.1 -n 3 >nul
exit /b 0

:backend_failed
echo [!] FastAPI chua san sang. Kiem tra log trong cua so FloraBotanic FastAPI.
:failed
pause
exit /b 1
