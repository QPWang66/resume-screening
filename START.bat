@echo off
setlocal
title Resume Screener
cd /d "%~dp0"
set "URL=http://localhost:8000"
:: Outside OneDrive on purpose: syncing thousands of Python files is slow and locks them.
set "VENV=%LOCALAPPDATA%\ResumeScreener\venv"
set "PY312=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"

echo.
echo   Resume Screener - Resume Screener
echo   ----------------------------------------------
echo.

:: Already running? Just open it.
powershell -NoProfile -Command "try{Invoke-WebRequest %URL%/health -UseBasicParsing -TimeoutSec 2|Out-Null;exit 0}catch{exit 1}" >nul 2>&1
if not errorlevel 1 (
    echo   Resume Screener is already running. Opening it in your browser...
    start "" %URL%
    timeout /t 3 >nul
    exit /b 0
)

if not exist "frontend\dist\index.html" (
    where npm >nul 2>&1 || (
        echo   [ERROR] This copy of Resume Screener is missing its built screens.
        echo   Ask whoever shared it with you for the Resume Screener zip file.
        goto :fail
    )
    echo   Building the app screens, one time only...
    pushd frontend
    call npm install --no-audit --no-fund && call npm run build
    popd
    if not exist "frontend\dist\index.html" goto :fail
)

if exist "%VENV%\Scripts\python.exe" goto :deps

:: First run: find Python 3.10 or newer, or install it
set "PY="
for %%P in (py python "%PY312%") do (
    if not defined PY %%P -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=%%~P"
)
if not defined PY (
    echo   Python is not installed. Installing it now, one time only...
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-source-agreements --accept-package-agreements
    if exist "%PY312%" set "PY=%PY312%"
)
if not defined PY (
    echo.
    echo   [ERROR] Could not install Python automatically.
    echo   Install it from the web page that just opened, then double-click START.bat again.
    start "" https://www.python.org/downloads/
    goto :fail
)
echo   Setting up, one time only. This takes a few minutes...
"%PY%" -m venv "%VENV%" || goto :fail

:deps
:: Install components on first run, and again only when they change
fc /b "backend\requirements.txt" "%VENV%\requirements.txt" >nul 2>&1
if errorlevel 1 (
    echo   Installing components...
    "%VENV%\Scripts\python.exe" -m pip install -q --no-cache-dir --disable-pip-version-check -r backend\requirements.txt || goto :fail
    copy /y "backend\requirements.txt" "%VENV%\requirements.txt" >nul
)

echo.
echo   Resume Screener is starting and will open in your browser.
echo   Keep this window open while you use Resume Screener. Close it to stop Resume Screener.
echo.
start "" /b powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{Invoke-WebRequest %URL%/health -UseBasicParsing -TimeoutSec 2|Out-Null;Start-Process '%URL%';break}catch{Start-Sleep 1}}"
cd backend
:: 127.0.0.1 only: resumes are personal data and the app has no login
"%VENV%\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level warning
echo.
echo   Resume Screener stopped. If it says the address is already in use, another program is using port 8000.

:fail
echo.
echo   Something went wrong. Take a screenshot of this window and send it to whoever shared Resume Screener.
pause
exit /b 1
