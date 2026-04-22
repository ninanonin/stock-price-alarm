@echo off
cd /d "%~dp0"
call .venv\Scripts\activate.bat
python main.py >> logs\alarm.log 2>&1
