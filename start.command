#!/bin/zsh
set -eu
cd "${0:A:h}"
if [[ ! -x .venv/bin/python ]]; then
  print "尚未建立環境，請先依 README.md 安裝。"
  read "?按 Enter 結束"
  exit 1
fi
print "啟動後請開啟 http://localhost:8501；按 Control-C 停止。"
exec .venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
