@echo off
rem Starts the VERIX in this folder as it is. It never downloads another version (start-verix.bat does).
cd /d "%~dp0"
if not exist "start.py" goto unzip
set "PY="
if exist "backend\.venv\Scripts\python.exe" set "PY=backend\.venv\Scripts\python.exe"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY goto nopython
%PY% start.py
pause
exit /b
:unzip
echo Extract the ZIP first: right-click it, choose "Extract All", then open this file in the extracted folder.
pause
exit /b
:nopython
echo Python is not installed. Install it with:  winget install -e --id Python.Python.3.13
echo Then close this window and double-click this file again.
pause
