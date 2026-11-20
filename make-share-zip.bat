@echo off
setlocal
cd /d "%~dp0"
:: Builds ResumeScreener.zip for colleagues: committed files only (git archive) plus the built screens.
:: .env, data\ (API key, database, resumes) and resumes\ are never committed, so they can't get in.
git diff --quiet HEAD || (echo Commit your changes first. & pause & exit /b 1)
pushd frontend
call npm run build || (popd & pause & exit /b 1)
popd
set "STAGE=%TEMP%\draft-share"
if exist "%STAGE%" rmdir /s /q "%STAGE%"
mkdir "%STAGE%\ResumeScreener"
git archive --format=tar HEAD | tar -xf - -C "%STAGE%\ResumeScreener" || (pause & exit /b 1)
xcopy /e /i /q "frontend\dist" "%STAGE%\ResumeScreener\frontend\dist" >nul
if exist ResumeScreener.zip del ResumeScreener.zip
powershell -NoProfile -Command "Compress-Archive -Path '%STAGE%\ResumeScreener' -DestinationPath 'ResumeScreener.zip'" || (pause & exit /b 1)
rmdir /s /q "%STAGE%"
echo.
echo Created ResumeScreener.zip. Share that file.
pause
