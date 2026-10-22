@echo off
cd /d "%~dp0"
if not exist .venv (py -3 -m venv .venv)
call .venv\Scripts\activate
pip install -r requirements.txt
set APP_ENV=local
if not defined APP_PASSWORD set APP_PASSWORD=demo123
start "" http://127.0.0.1:8000
python -m uvicorn main:app --host 127.0.0.1 --port 8000
pause
