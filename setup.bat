@echo off
setlocal
cd /d "%~dp0"
echo === GestureFlow AI setup ===
REM Uses Python 3.11 via the "py" launcher so your existing Python is left untouched.
py -3.11 --version >nul 2>&1
if errorlevel 1 (
  echo.
  echo Python 3.11 was not found. Install it WITHOUT removing your current Python:
  echo   Option 1: run  winget install -e --id Python.Python.3.11
  echo   Option 2: download "Windows installer 64-bit" 3.11.x from https://www.python.org/downloads/windows/
  echo             and tick "Add python.exe to PATH" is NOT required - this script uses the py launcher.
  echo Then run setup.bat again.
  pause
  exit /b 1
)
if not exist .venv (
  echo Creating virtual environment .venv ...
  py -3.11 -m venv .venv || (echo Failed to create venv & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt || (echo. & echo Install failed - see README Troubleshooting. & pause & exit /b 1)
echo.
echo Setup complete. Run start.bat to launch GestureFlow AI.
pause
