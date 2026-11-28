@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\activate.bat (
  echo First-time setup needed. Running setup.bat ...
  call setup.bat
)
call .venv\Scripts\activate.bat
python app.py
echo.
echo GestureFlow AI stopped.
pause
