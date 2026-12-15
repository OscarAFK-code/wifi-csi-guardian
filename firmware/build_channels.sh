#!/usr/bin/env bash
# 決賽 W1：事先編好頻道 1、6、11 的韌體（A = csi_send、B = csi_recv_custom），放 firmware/prebuilt/
# 在開發機執行（需要 .env 環境與 firmware/esp-csi）：
#   source activate.sh && bash firmware/build_channels.sh            # 預設 1 6 11
#   bash firmware/build_channels.sh 6 11
# 不改 git 裡的原始碼：每個頻道複製到 /tmp 再改 #define 後編譯。
# HT40 的第二頻道：6、11 用 BELOW（和目前一樣）；1 往下沒有空間，改用 ABOVE
#   ⚠ ABOVE 的子載波排列可能和 BELOW 不同 → 燒完要確認 prep.VALID_SC（2:59、70:127）仍然對（見 docs/finals/channel_sop.md）
# 韌體裡沒有任何帳密（ESP-NOW 廣播，不連 AP），.bin 可以進 git。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CH_LIST=("$@")
[ $# -eq 0 ] && CH_LIST=(1 6 11)
SEND_SRC="$ROOT/firmware/esp-csi/examples/get-started/csi_send"
RECV_SRC="$ROOT/firmware/csi_recv_custom"
command -v idf.py >/dev/null || { echo "找不到 idf.py：先 source activate.sh"; exit 1; }
[ -d "$SEND_SRC" ] || { echo "找不到 $SEND_SRC：先跑 bash setup_isolated.sh"; exit 1; }

build_one () {   # $1 = send|recv, $2 = 頻道
  local kind=$1 ch=$2 src tmp out sec
  [ "$kind" = send ] && src="$SEND_SRC" || src="$RECV_SRC"
  sec=BELOW; [ "$ch" -lt 5 ] && sec=ABOVE
  tmp="$(mktemp -d)/${kind}_ch${ch}"
  rsync -a --exclude build --exclude managed_components "$src/" "$tmp/"
  sed -E -i '' "s/^(#define CONFIG_LESS_INTERFERENCE_CHANNEL[[:space:]]+)[0-9]+/\1${ch}/" "$tmp/main/app_main.c"
  sed -E -i '' "s/WIFI_SECOND_CHAN_BELOW/WIFI_SECOND_CHAN_${sec}/g" "$tmp/main/app_main.c"
  grep -q "CONFIG_LESS_INTERFERENCE_CHANNEL[[:space:]]*${ch}\$" "$tmp/main/app_main.c" || { echo "改頻道失敗：$kind"; exit 1; }
  (cd "$tmp" && idf.py set-target esp32s3 >/dev/null && idf.py build >/dev/null)
  out="$ROOT/firmware/prebuilt/${kind}_ch${ch}"
  rm -rf "$out"; mkdir -p "$out/bootloader" "$out/partition_table"
  cp "$tmp/build/flash_args" "$out/"
  cp "$tmp/build/bootloader/bootloader.bin" "$out/bootloader/"
  cp "$tmp/build/partition_table/partition-table.bin" "$out/partition_table/"
  cp "$tmp/build/"*.bin "$out/"
  (cd "$out" && shasum -a 256 $(find . -name '*.bin' | sort) > SHA256SUMS)
  echo "✓ ${kind} 頻道 ${ch}（HT40 ${sec}）→ firmware/prebuilt/${kind}_ch${ch}/"
}

for ch in "${CH_LIST[@]}"; do
  build_one send "$ch"
  build_one recv "$ch"
done
echo "燒錄（先確認插的是哪一片！）：cd firmware/prebuilt/recv_ch6 && esptool.py --chip esp32s3 -p /dev/cu.usbserial-A5069RR4 -b 460800 write_flash @flash_args"
