# 換頻道 SOP 與供電（決賽 W1）

會場人多、WiFi 很擠時，A→B 的封包會變少、遺失變多。preflight 出現「封包率太低／遺失太多」且靠近板子也沒改善時，換頻道。

## 事前（12/16～12/18，開發機）
1. `source activate.sh && bash firmware/build_channels.sh` → 產生 `firmware/prebuilt/{send,recv}_ch{1,6,11}/`（含 `SHA256SUMS`）
2. 每個頻道都實際燒一次、跑 `python tools/rate_diag.py -t 10` 與 `python tools/preflight.py`，結果記在下表
3. **頻道 1 特別檢查**：HT40 第二頻道改成 ABOVE（往下沒空間），子載波排列可能不同。用 `tools/csi_live.py` 看熱圖：
   沒人時 `prep.VALID_SC`（2:59、70:127）以外的子載波應該接近 0（保護頻帶）。不對的話**頻道 1 不要用**，只備 6 和 11
4. ⚠ 浴室模型是在**頻道 11** 收的資料。換頻道只用在**展場模式**（現場重新校正）；重播用的是錄好的資料，不受影響

| 頻道 | HT40 | A 燒錄 | B 燒錄 | 封包率 | 遺失 | 保護頻帶正確 | 測試日期 |
|---|---|---|---|---|---|---|---|
| 11（目前） | BELOW | | | | | ✅（訓練資料用這個） | |
| 6 | BELOW | | | | | | |
| 1 | ABOVE | | | | | | |

## 現場換頻道（約 3 分鐘，A、B 都要換、頻道要一樣）
1. **先確認現在插在 Mac 上的是哪一片**：`esptool.py -p /dev/cu.usbserial-* read_mac`
   A = `d8:85:ac:d4:e9:28`（發射）、B = `d8:85:ac:d3:cb:c8`（接收）
2. 插 A：`cd firmware/prebuilt/send_ch6 && esptool.py --chip esp32s3 -p /dev/cu.usbserial-A5069RR4 -b 460800 write_flash @flash_args`
3. 插 B：`cd firmware/prebuilt/recv_ch6 && esptool.py --chip esp32s3 -p /dev/cu.usbserial-A5069RR4 -b 460800 write_flash @flash_args`
4. A 接回行動電源、B 接回 Mac → 人退開 → `python tools/b_reset.py` → `python tools/preflight.py`
5. 燒錄失敗：按住 BOOT → 按 RST → 放開 BOOT，再燒一次；或加 `-b 115200`
6. 仍不穩 → 改用重播模式＋儀表板（`python tools/demo_launcher.py --no-live`）

## 供電與線材（攤位只有一個插座）
| 東西 | 用途 | 數量 |
|---|---|---|
| 多孔延長線 | 筆電充電器、手機、備用 | 1 |
| 筆電 USB → B（UART 孔） | B 的電源與資料 | 1＋備用 1 |
| 行動電源 → A | A 只需要電源；**有些行動電源電流太小會自動斷電**（每秒筆數突然變 0 時先檢查） | 1＋備用 1 |
| USB 充電頭（插延長線） | A 的備援電源（比行動電源穩） | 1 |
| USB 資料線 | 確認是「資料線」不是只能充電 | 3（含備用） |
| USB-A↔C 轉接頭 | 筆電只有 USB-C 時 | 1 |
| 備用 ESP32-S3（已燒好 `csi_recv_custom` 頻道 11） | B 壞掉時 | 1 |
兩片都用 USB 供電即可，不需要另外的變壓器。
