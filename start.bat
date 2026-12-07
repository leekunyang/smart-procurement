@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 首次啟動：正在建立 Python 虛擬環境...
  py -3 -m venv --system-site-packages .venv
  if errorlevel 1 (
    python -m venv --system-site-packages .venv
    if errorlevel 1 goto setup_failed
  )
)
".venv\Scripts\python.exe" -c "from importlib.metadata import version; assert version('streamlit') == '1.66.1' and version('openai') == '2.54.0' and version('python-dotenv') == '1.2.4' and version('mcp') == '2.3.0'" >nul 2>nul
if errorlevel 1 (
  echo 正在安裝程式所需套件，請稍候...
  ".venv\Scripts\python.exe" -m pip install --timeout 120 --retries 3 -r requirements.txt
  if errorlevel 1 goto setup_failed
)
echo 啟動後請開啟 http://localhost:8501 ；關閉這個視窗即可停止。
start "" http://localhost:8501
".venv\Scripts\python.exe" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
pause
exit /b

:setup_failed
echo 環境建立或套件安裝失敗，請確認已安裝 Python 3.11 以上版本及網路連線。
pause
exit /b 1
