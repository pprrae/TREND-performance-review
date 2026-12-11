@echo off
rem Rebuilds the app and its installer. Double-click this after changing the
rem code; the result is dist\installer\TREND Performance Review Setup.exe
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: .venv not found in %CD%
    echo Create it first:  python -m venv .venv
    goto :fail
)

set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo [1/5] Inno Setup not found - installing it ^(one-time^)...
    winget install --id JRSoftware.InnoSetup -e --scope user --silent --accept-source-agreements --accept-package-agreements
    if errorlevel 1 goto :fail
) else (
    echo [1/5] Inno Setup found.
)

echo [2/5] Checking build dependencies...
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements-build.txt
if errorlevel 1 goto :fail

echo [3/5] Running the tests...
".venv\Scripts\python.exe" -m pytest -q
if errorlevel 1 goto :fail

rem A copy running from dist\ locks its files and makes the rebuild fail.
echo [4/5] Closing TREND Performance Review if it's running...
taskkill /F /T /IM "TREND Performance Review.exe" >nul 2>&1

echo [5/5] Building the app and installer ^(takes a few minutes^)...
".venv\Scripts\python.exe" build_exe.py
if errorlevel 1 goto :fail

if not exist "dist\installer\TREND Performance Review Setup.exe" (
    echo ERROR: the build finished but no installer was produced.
    goto :fail
)

echo.
echo ============================================================
echo  DONE. Upload this file to your colleagues:
echo  %CD%\dist\installer\TREND Performance Review Setup.exe
echo ============================================================
explorer "dist\installer"
pause
exit /b 0

:fail
echo.
echo BUILD FAILED - see the messages above.
pause
exit /b 1
