@echo off
setlocal
cd /d "%~dp0"
title ZoneSense

for %%P in (".venv-win\Scripts\python.exe" "%LocalAppData%\Programs\Python\Python312\python.exe" "%USERPROFILE%\AppData\Local\Programs\Python\Python312\python.exe") do (
    if exist "%%~P" (
        "%%~P" -c "import sys; assert sys.version_info >= (3, 11)" >nul 2>nul
        if not errorlevel 1 (
            "%%~P" start_zonesense.py %*
            goto complete
        )
    )
)
py -3.12 -c "import sys" >nul 2>nul
if not errorlevel 1 (
    py -3.12 start_zonesense.py %*
    goto complete
)
py -3 -c "import sys; assert sys.version_info >= (3, 11)" >nul 2>nul
if not errorlevel 1 (
    py -3 start_zonesense.py %*
    goto complete
)
for /f "delims=" %%P in ('where python.exe 2^>nul ^| findstr /i /v "WindowsApps"') do (
    "%%P" -c "import sys; assert sys.version_info >= (3, 11)" >nul 2>nul
    if not errorlevel 1 (
        "%%P" start_zonesense.py %*
        goto complete
    )
)
echo Python 3.11 or newer is required. Install 64-bit Python 3.12 from python.org for offline setup.
if /i not "%~1"=="--check" pause
exit /b 1

:complete
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" if /i not "%~1"=="--check" pause
exit /b %RESULT%
