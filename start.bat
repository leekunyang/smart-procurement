@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 尚未建立環境，請先依 README.md 安裝。
  pause
  exit /b 1
)
echo 啟動後請開啟 http://localhost:8501 ；關閉這個視窗即可停止。
start "" http://localhost:8501
".venv\Scripts\python.exe" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
pause
