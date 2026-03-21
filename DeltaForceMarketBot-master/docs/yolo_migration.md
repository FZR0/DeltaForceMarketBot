# YOLO Migration Guide

這份專案已經加入可切換的 YOLO 偵測架構，但預設仍是 `classic`，不會直接破壞現有流程。

## 0. 直接打開訓練工具

專案已附一個可直接打開的 GUI 訓練程式：

[start_yolo_trainer.bat](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/start_yolo_trainer.bat)

它會打開 [yolo_trainer.pyw](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/yolo_trainer.pyw)，幫你做：

- 檢查資料集格式
- 自動把平面 `images/ + labels/` 切成 train / val
- 產生 `dataset_auto.yaml`
- 啟動 Ultralytics 訓練
- 把 `best.pt` 複製到 `models/delta_force_market_best.pt`

## 1. 安裝環境

在專案根目錄執行：

```powershell
& ".\.venv\Scripts\python.exe" -m pip install -r .\requirements.txt
```

如果你有 NVIDIA 顯卡，另外安裝對應版本的 CUDA / cuDNN，並確認 `ultralytics` 能吃到 GPU。

## 2. 準備資料集

這個 Bot 最適合先標這些 UI 類別：

- `market_entry`
- `market_on`
- `buy_tab`
- `ammo_menu`
- `inventory_full`
- `inventory_screen`
- `9x19mm`
- `9x19mm RIP`
- 其他你想買賣的子彈類別與商品

建議資料夾結構：

```text
datasets/
  delta_force_market/
    images/
      train/
      val/
    labels/
      train/
      val/
```

YOLO 標註格式維持標準：

```text
<class_id> <x_center> <y_center> <width> <height>
```

## 3. 訓練模型

可以先用 `yolov8n.pt` 起步：

```python
from ultralytics import YOLO

model = YOLO("yolov8n.pt")
model.train(
    data="datasets/delta_force_market.yaml",
    epochs=100,
    imgsz=960,
    batch=16,
)
```

訓練完成後，把 `best.pt` 放到：

```text
models/delta_force_market_best.pt
```

或是改 [sys_info.json](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/config/sys_info.json) 裡的 `yolo.model_path`。

## 4. 啟用模式

目前支援三種模式，設定在 [sys_info.json](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/config/sys_info.json)：

- `classic`
  - 完全沿用舊的模板比對
- `hybrid`
  - 先跑 YOLO，找不到再退回模板比對
- `yolo`
  - 只跑 YOLO；模型沒載入成功就直接停止

建議遷移順序：

1. 先用 `classic` 收集截圖與標註資料
2. 用 `start_yolo_trainer.bat` 訓練出第一版 `best.pt`
3. 再切 `hybrid` 驗證 YOLO 是否能穩定找到 `交易所 / 購買 / 類別 / 商品`
4. 最後才切 `yolo`

## 5. 類別命名建議

如果你要讓現有 `img/*.png` 邏輯平滑轉到 YOLO，最省事的方式是讓資料集類別名對齊目前模板語意，例如：

- `market_entry`
- `market_on`
- `buy_menu`
- `danyao`
- `full`
- `9x19mm`
- `9x19mm RIP`

如果你的 class name 不同，可以在 [sys_info.json](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/config/sys_info.json) 的 `yolo_class_aliases` 裡補別名。

## 6. 目前已接上的位置

目前 YOLO 已接進：

- `locate_center_on_screen`
- `check_img_in_screen`
- `wait_for_image`
- `move_to_click_img`

也就是說，只要你訓練好的模型能辨識目前模板圖對應的 UI 元素，市場入口、購買分頁、左側類別與其他圖片點擊流程都能逐步改走 YOLO。

## 7. 還沒完全改成 YOLO 的部分

目前這些仍主要依賴 OCR / 規則：

- 商品名稱讀取
- 價格讀取
- 相似度判斷
- 買價 / 賣價策略

下一階段可以再把「商品名稱框」、「價格框」也做成 YOLO 類別或檢測框，縮小 OCR 區域，降低誤讀率。
