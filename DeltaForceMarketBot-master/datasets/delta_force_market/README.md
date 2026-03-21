# Delta Force YOLO Dataset

這個資料集會從 `img/` 下的來源截圖整理到 `datasets/delta_force_market/`，再交給 YOLO 訓練工具使用。

## 來源資料夾

- `img/market_entry` -> `market_entry_0001.png`
- `img/market_idle` -> `market_idle_0001.png`
- `img/market_scene` -> `market_scene_0001.png`
- `img/inventory_full` -> `inventory_full_0001.png`
- `img/inventory_screen` -> `inventory_screen_0001.png`

來源與匯入對照表會寫到：
- [import_manifest.json](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_market/import_manifest.json)

## 類別清單

目前訓練使用的 class：

```text
0 market_entry
1 market_on
2 buy_tab
3 ammo_menu
4 inventory_full
5 category_9x19mm
6 item_name_box
7 price_box
8 inventory_screen
```

類別檔位置：
- [classes.txt](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_market/classes.txt)
- [predefined_classes.txt](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_market/predefined_classes.txt)

## inventory_screen 說明

`inventory_screen` 目前代表整個倉庫頁畫面，不細分子類別。

這個資料夾內可以包含：
- 只裝槍械的武器箱
- 只裝裝備的裝備箱
- 只放珍貴物品的收藏箱

目前這三種都先歸在 `inventory_screen`，這樣不會破壞現有模型與標註結構。

如果之後你想讓模型直接分辨三種箱子，再另外新增 class 會比較合理，例如：
- `weapon_box`
- `equipment_box`
- `collection_box`

那一步要補新標註並重訓，不建議現在直接插進既有 class 集合。

## 第二階段建議

如果你接下來要辨識：
- 目前選到的倉庫類別，例如 `中級武器箱`
- 每一格格子是什麼物品
- 右上角的 `哈夫幣`

建議不要直接改壞目前這個 9-class 模型，而是另外開第二階段的 inventory detail 標註。

建議 class 已先整理在：
- [inventory_phase2_proposed_classes.txt](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_market/inventory_phase2_proposed_classes.txt)

推薦做法：
- `inventory_category_selected`
  - YOLO 找目前被選中的倉庫分類 UI
- `inventory_category_name_region`
  - OCR 讀出像 `中級武器箱` 這種文字
- `inventory_grid_cell`
  - YOLO 找每一格格子
- `inventory_item_name_region`
  - OCR 讀格子內顯示的名稱
- `hafu_coin_icon`
  - YOLO 找哈夫幣圖示
- `hafu_coin_value_region`
  - OCR 讀哈夫幣數值

這樣會比直接把所有倉庫類別名稱、所有物品名稱都硬當 YOLO class 更穩。

## 檔名與標註策略

- `market_entry_*`
  - 主要標 `market_entry`
- `market_idle_*`
  - 主要標 `market_on`
- `market_scene_*`
  - 常同時標 `buy_tab`、`ammo_menu`、`category_9x19mm`、`item_name_box`、`price_box`
- `inventory_full_*`
  - 主要標 `inventory_full`
- `inventory_screen_*`
  - 主要標 `inventory_screen`

## 使用方式

1. 先把 `img/` 來源圖片整理與重新命名
2. 執行 [prepare_yolo_dataset.ps1](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/prepare_yolo_dataset.ps1) 匯入資料集
3. 在 `datasets/delta_force_market/images` / `labels` 補齊標註
4. 再開 [start_yolo_trainer.bat](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/start_yolo_trainer.bat) 訓練
