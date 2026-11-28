@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title PPE Sentinel - Giam sat An toan Lao dong

cd /d "%~dp0"

set "PORT=5000"
set "HOST=127.0.0.1"
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
        if /i "%%A"=="WEB_PORT" set "PORT=%%B"
        if /i "%%A"=="WEB_HOST" set "HOST=%%B"
    )
)
if "%HOST%"=="0.0.0.0" set "HOST=127.0.0.1"
set "URL=http://%HOST%:%PORT%"

set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    where python >nul 2>&1
    if errorlevel 1 (
        echo [LOI] Khong tim thay Python hoac thu muc .venv.
        echo Vui long kiem tra lai moi truong cai dat trong README.md.
        pause
        exit /b 1
    )
    set "PYTHON_EXE=python"
)

echo ============================================================
echo   PPE SENTINEL - HE THONG GIAM SAT AN TOAN LAO DONG
echo ============================================================
echo   Dia chi giao dien: %URL%
echo   (Nhan Ctrl+C hoac dong cua so nay de dung phan mem)
echo ============================================================
echo.

:: Kiem tra neu phan mem dang chay san thi mo thang trinh duyet
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri '%URL%/api/status' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>&1
if %errorlevel%==0 (
    echo Phan mem dang chay san. Dang mo trinh duyet...
    start "" "%URL%"
    timeout /t 2 >nul
    exit /b 0
)

:: Tu dong mo trinh duyet ngay khi server san sang
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 60;$i++){ Start-Sleep -Milliseconds 500; try { $r = Invoke-WebRequest -Uri '%URL%/api/status' -UseBasicParsing -TimeoutSec 1; if($r.StatusCode -eq 200){ Start-Process '%URL%'; break } } catch {} }"

:: Khoi chay ung dung (ho tro keo-tha file video vao file .bat)
if "%~1"=="" (
    "%PYTHON_EXE%" app.py
) else (
    if exist "%~1" (
        "%PYTHON_EXE%" app.py --source "%~1"
    ) else (
        "%PYTHON_EXE%" app.py %*
    )
)

set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [CANH BAO] Phan mem da dung voi ma loi %EXIT_CODE%.
    pause
)
endlocal
