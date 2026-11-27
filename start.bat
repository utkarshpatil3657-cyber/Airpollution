@echo off
cd /d "%~dp0"
echo ============================================
echo   SmogSense - Clean Air Assistant
echo   Open http://127.0.0.1:5000 in your browser
echo.
echo   Tip: copy .env.example to .env and add
echo   GEMINI_API_KEY to switch on live GenAI.
echo ============================================
echo.
python app.py
if errorlevel 1 (
  echo.
  echo The server could not start.
  echo Install dependencies first:  pip install -r requirements.txt
  echo.
)
pause
