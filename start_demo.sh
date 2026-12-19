#!/bin/bash
# start_demo.sh — 展示用的 Mac 一鍵開儀表板（不需要 ESP-IDF；只要 Python 3）
# 用法：bash start_demo.sh          → 開儀表板，同一個 Wi-Fi 的手機輸入通行碼也能看
#       bash start_demo.sh --local  → 只有這台 Mac 能看
#       bash start_demo.sh --new-passcode → 換一組手機通行碼（通行碼存在 config/lan.local.json，重開沿用）
# 第一次執行會在專案裡建 .venv/ 並安裝套件（約 1 分鐘，.venv 不進 git）
set -e
cd "$(dirname "$0")"
PY=.venv/bin/python
if ! "$PY" -c "import sklearn, numpy, serial, yaml" 2>/dev/null; then
  echo "第一次執行：建立 .venv 並安裝套件…"
  python3 -m venv .venv
  "$PY" -m pip install -q --upgrade pip
  # scikit-learn 固定 1.9.1：凍結模型是用這個版本存的，新版讀不了（重播會當掉）
  "$PY" -m pip install -q "scikit-learn==1.9.1" numpy scipy joblib pyserial pyyaml matplotlib
fi
LAN="--lan"
[ "$1" = "--local" ] && LAN=""
[ "$1" = "--new-passcode" ] && LAN="--lan --new-passcode"
exec "$PY" app/dashboard.py --detect-python "$PY" $LAN
