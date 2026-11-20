@echo off
title Resume Screener - Stopping

echo ============================================
echo      Resume Screener - Shutting Down
echo ============================================
echo.

docker-compose down

echo.
echo [OK] Resume Screener has been stopped.
echo.
echo Your data is safely saved and will be
echo available next time you start the app.
echo.
pause
