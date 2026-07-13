@echo off
REM Run from the script's own directory, wherever the repo is cloned
cd /d "%~dp0"

REM Install required packages if not already installed
echo Installing required packages...
python -m pip install --quiet -r requirements.txt

REM Run the main script
python main.py
exit
