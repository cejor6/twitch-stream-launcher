@echo off
REM Run from the script's own directory, wherever the repo is cloned
cd /d "%~dp0"

REM Install required packages if not already installed
echo Installing required packages...
python -m pip install --quiet -r requirements.txt

REM Launch the monitor with NO console window (pythonw), so that closing a
REM stray terminal window can never kill it. Falls back to a minimized
REM console if pythonw isn't available on this install.
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw main.py
) else (
    start "twitch-stream-monitor" /min python main.py
)
exit
