@echo off
REM CareerWell - double-click to start (Windows).
REM The first run sets everything up (a few minutes); after that it opens straight away.
cd /d "%~dp0"

if exist venv\Scripts\python.exe goto install
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul || goto nopython
echo First run: setting up CareerWell (this takes a few minutes)...
%PY% -m venv venv || goto fail

:install
if exist venv\.installed goto run
echo Installing packages...
venv\Scripts\python -m pip install -q --upgrade pip
venv\Scripts\python -m pip install -q -r requirements.txt || goto fail
venv\Scripts\python -m playwright install chromium || goto fail
echo done> venv\.installed

:run
echo Starting CareerWell - it opens in your web browser. Keep this window open while you use it (close it to stop).
venv\Scripts\python branding.py
venv\Scripts\python -m streamlit run app.py --server.headless false --browser.gatherUsageStats false
goto :eof

:nopython
echo.
echo Python 3.11 or newer is needed. Install it from https://www.python.org/downloads/
echo (tick "Add python.exe to PATH" during install), then double-click start.bat again.
pause
goto :eof

:fail
echo.
echo Setup failed (check your internet connection). Delete the "venv" folder and try again.
pause
