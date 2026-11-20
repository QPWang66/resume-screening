@echo off
title Resume Screener

echo ============================================
echo         Resume Screener - Starting Up
echo ============================================
echo.

:: Check if Docker is running
docker info >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Docker is not running!
    echo.
    echo Please start Docker Desktop and try again.
    echo.
    pause
    exit /b 1
)

echo [OK] Docker is running
echo.

:: Check if .env exists, if not create from example
if not exist ".env" (
    echo [INFO] Creating configuration file from template...
    copy ".env.example" ".env" >nul
    echo [OK] Configuration file created
    echo.
)

echo [INFO] Starting Resume Screener...
echo      This may take a few minutes on first run.
echo.

:: Start the containers
docker-compose up -d --build

if errorlevel 1 (
    echo.
    echo [ERROR] Failed to start. Please check the error above.
    pause
    exit /b 1
)

echo.
echo ============================================
echo       Resume Screener is now running!
echo ============================================
echo.
echo Open your browser and go to:
echo.
echo     http://localhost:3000
echo.
echo ============================================
echo.
echo Press any key to open the browser...
pause >nul

start http://localhost:3000
