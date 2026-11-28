# activate.sh — 進入專案的隔離環境（燒錄 + Python 工具都能用）
# 用法：source ~/wifi-csi-guardian/activate.sh
# 離開：直接關掉這個終端機視窗即可（不影響其他視窗）

if [ -n "$ZSH_VERSION" ]; then _src="${(%):-%x}"; else _src="${BASH_SOURCE[0]}"; fi
PROJ="$(cd "$(dirname "$_src")" && pwd)"; unset _src
export IDF_TOOLS_PATH="$PROJ/.env/espressif"
export PATH="$PROJ/.env/conda/bin:/usr/bin:/bin:/usr/sbin:/sbin"
unset CONDA_PREFIX CONDA_DEFAULT_ENV CONDA_SHLVL PYTHONPATH PYTHONHOME VIRTUAL_ENV

if . "$PROJ/.env/esp-idf/export.sh" >/dev/null 2>&1; then
  # export.sh 會切到 ESP-IDF 自己的 Python，這裡把專案套件也裝進去，讓 tools/ 的程式能直接跑
  python -c "import serial, numpy, matplotlib" 2>/dev/null || \
    python -m pip install -q -r "$PROJ/requirements.txt"
  cd "$PROJ"
  echo "✓ 已進入 wifi-csi-guardian 環境（$(idf.py --version 2>/dev/null)）"
  echo "  可用：idf.py / esptool / python tools/*.py"
else
  echo "✗ 找不到 ESP-IDF，請先執行：bash $PROJ/setup_isolated.sh"
fi
