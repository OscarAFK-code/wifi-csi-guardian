#!/bin/bash
# ============================================================
#  setup_isolated.sh — 隔離安裝：所有東西都裝在這個專案資料夾裡
#    不裝 Homebrew、不改 ~/.zshrc、不寫入 ~/.espressif
#    要完全移除：直接刪掉整個專案資料夾即可
#
#  需求：Xcode Command Line Tools（提供 git）、miniforge（~/miniforge3）
#  用法：bash ~/wifi-csi-guardian/setup_isolated.sh
#  可重複執行，已完成的步驟會跳過。
# ============================================================
set -e

IDF_BRANCH="release/v5.3"
PROJ="$(cd "$(dirname "$0")" && pwd)"
ENV_DIR="$PROJ/.env/conda"          # 專案專用 conda 環境（Python + cmake + ninja）
TOOLS_DIR="$PROJ/.env/espressif"    # ESP-IDF 工具鏈（取代預設的 ~/.espressif）
IDF_DIR="$PROJ/.env/esp-idf"        # ESP-IDF 原始碼

green(){ printf "\033[32m%s\033[0m\n" "$*"; }
yellow(){ printf "\033[33m%s\033[0m\n" "$*"; }
red(){ printf "\033[31m%s\033[0m\n" "$*"; }
step(){ echo; green "▶ $*"; }

step "0/6 檢查"
echo "專案位置：$PROJ"
case "$PROJ" in
  *" "*) red "路徑裡有空白，ESP-IDF 會編譯失敗。請把資料夾移到沒有空白的路徑（例如 ~/wifi-csi-guardian）"; exit 1;;
  "$HOME/Desktop"*|"$HOME/Documents"*)
    yellow "⚠ 專案在「桌面」或「文件」裡。如果有開 iCloud 同步，好幾 GB 的工具鏈會被上傳到雲端。"
    yellow "  建議移到家目錄：在 Finder 按 Cmd+Shift+H，把資料夾拖進去，再改跑 bash ~/wifi-csi-guardian/setup_isolated.sh"
    read -r -p "  仍要在這裡安裝嗎？(y/N) " ans; [ "$ans" = "y" ] || exit 0;;
esac

# ---------- 1. git（Xcode Command Line Tools）----------
step "1/6 Xcode Command Line Tools"
if xcode-select -p >/dev/null 2>&1; then echo "已安裝 ✓"
else
  yellow "會跳出安裝視窗，請按「安裝」，裝完後重新執行這支腳本。"
  xcode-select --install || true; exit 0
fi

# ---------- 2. 專案專用 conda 環境 ----------
step "2/6 建立專案專用環境（Python 3.11 + cmake + ninja）"
CONDA=""
for c in "$HOME/miniforge3/bin/conda" "$HOME/mambaforge/bin/conda" "$HOME/miniconda3/bin/conda" "$(command -v conda 2>/dev/null)"; do
  [ -n "$c" ] && [ -x "$c" ] && { CONDA="$c"; break; }
done
[ -n "$CONDA" ] || { red "找不到 conda（miniforge）"; exit 1; }
echo "使用 $CONDA"
if [ -x "$ENV_DIR/bin/python" ]; then echo "已存在 ✓"
else
  "$CONDA" create -y -p "$ENV_DIR" -c conda-forge --override-channels python=3.11 cmake ninja
fi

# 只用專案環境 + 系統基本路徑，不讓其他 Python 混進來
export PATH="$ENV_DIR/bin:/usr/bin:/bin:/usr/sbin:/sbin"
unset CONDA_PREFIX CONDA_DEFAULT_ENV CONDA_SHLVL PYTHONPATH PYTHONHOME VIRTUAL_ENV
export IDF_TOOLS_PATH="$TOOLS_DIR"
echo "Python：$(python --version)  cmake：$(cmake --version | head -1)  ninja：$(ninja --version)"

# ---------- 3. ESP-IDF ----------
step "3/6 下載 ESP-IDF ($IDF_BRANCH)"
if [ -d "$IDF_DIR/.git" ]; then
  echo "已存在 ✓"
  git -C "$IDF_DIR" submodule update --init --recursive --depth 1
else
  echo "下載中，約 1～2 GB…"
  git clone --depth 1 -b "$IDF_BRANCH" --recursive --shallow-submodules \
    https://github.com/espressif/esp-idf.git "$IDF_DIR"
fi

step "4/6 安裝 ESP-IDF 工具鏈到 $TOOLS_DIR（約 10～20 分鐘）"
cd "$IDF_DIR" && ./install.sh all

# ---------- 5. 專案 ----------
step "5/6 esp-csi 範例 + 專案 Python 套件"
cd "$PROJ"
mkdir -p firmware docs data/raw
[ -d firmware/esp-csi/.git ] && echo "esp-csi 已存在 ✓" || \
  git clone --depth 1 https://github.com/espressif/esp-csi.git firmware/esp-csi
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt
[ -f docs/progress.md ] || printf "# 進度紀錄\n\n" > docs/progress.md

# ---------- 6. 驗證 ----------
step "6/6 驗證"
set +e; OK=1
( . "$PROJ/activate.sh" >/dev/null 2>&1 && idf.py --version ) && green "ESP-IDF ✓" || { red "ESP-IDF ✗"; OK=0; }
( . "$PROJ/activate.sh" >/dev/null 2>&1 && python -m esptool version | head -1 ) && green "esptool ✓" || { red "esptool ✗"; OK=0; }
python -c "import serial, numpy, matplotlib; print('pyserial', serial.__version__)" && green "Python 套件 ✓" || { red "Python 套件 ✗"; OK=0; }
[ -d firmware/esp-csi/examples/get-started/csi_send ] && green "esp-csi 範例 ✓" || { red "esp-csi ✗"; OK=0; }
echo; echo "序列埠："; ls /dev/cu.* 2>/dev/null | grep -v -E 'Bluetooth|debug-console' || echo "  （沒有插板子）"
echo; du -sh "$PROJ/.env" 2>/dev/null | awk '{print "環境總大小：" $1}'
echo
if [ $OK = 1 ]; then
  green "============ 安裝完成 ============"
  echo "之後每開一個新終端機，只要執行這一行（燒錄和 Python 工具都能用）："
  echo "  source $PROJ/activate.sh"
  echo "要完全移除：刪掉 $PROJ 資料夾即可。"
else
  red "有項目失敗，請把上面的紅字和錯誤訊息複製給 Claude。"
fi
