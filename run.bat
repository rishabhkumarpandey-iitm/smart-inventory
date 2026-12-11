@echo off
cd /d "%~dp0"
pip install flask
start http://127.0.0.1:5000
python app.py
pause
