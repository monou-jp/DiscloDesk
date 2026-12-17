@echo off
rem DiscloDesk 起動スクリプト（Windows）
rem タスクスケジューラで「コンピューターの起動時」に実行する、または NSSM でサービス化して使う
cd /d "%~dp0..\.."
rem set DD_DATA_DIR=D:\disclodesk-data
set DD_HOST=0.0.0.0
set DD_PORT=8080
".venv\Scripts\python.exe" manage.py run
