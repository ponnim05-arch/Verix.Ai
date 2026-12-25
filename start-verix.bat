@echo off
rem Gets the newest VERIX from GitHub and starts it (start.py). Keep a copy on the Desktop and double-click it.
set "VERIX=%~dp0"
if not exist "%VERIX%backend\app" set "VERIX=%USERPROFILE%\Downloads\Verix.Ai-business-insights\Verix.Ai-business-insights\"
if not exist "%VERIX%backend\app" goto missing
cd /d "%VERIX%"
where git >nul 2>nul
if errorlevel 1 goto nogit
if not exist ".git" git init -q && git remote add origin https://github.com/ponnim05-arch/Verix.Ai.git
rem One block, so that this file may replace itself. Invoices (backend\data) and installed programs are not touched.
(
  echo Looking for a new version...
  git fetch -q origin business-insights && git reset -q --hard FETCH_HEAD && echo VERIX is up to date. || echo No update: no internet or no access. Starting the version you have.
  goto run
)
:nogit
echo Git is not installed, so VERIX cannot update itself. Install it with:  winget install -e --id Git.Git
:run
if not exist start.py goto old
if exist "backend\.venv\Scripts\python.exe" (backend\.venv\Scripts\python.exe start.py) else (python start.py)
pause
exit /b
:old
echo This VERIX is too old to start itself. Install Git, then double-click this file again.
pause
exit /b
:missing
echo The VERIX folder was not found: %VERIX%
pause
