@echo off
title ResumeRank AI - Stopping

echo ============================================
echo      ResumeRank AI - Shutting Down
echo ============================================
echo.

docker-compose down

echo.
echo [OK] ResumeRank AI has been stopped.
echo.
echo Your data is safely saved and will be
echo available next time you start the app.
echo.
pause
