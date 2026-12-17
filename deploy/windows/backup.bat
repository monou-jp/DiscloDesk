@echo off
rem DiscloDesk 日次バックアップ（タスクスケジューラで毎日実行）
cd /d "%~dp0..\.."
rem set DD_DATA_DIR=D:\disclodesk-data
".venv\Scripts\python.exe" manage.py backup --keep 30
rem NAS 等へ直接出力する場合:
rem ".venv\Scripts\python.exe" manage.py backup --dest \nas\backup\disclodesk
