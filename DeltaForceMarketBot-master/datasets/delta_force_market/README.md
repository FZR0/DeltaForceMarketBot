# Delta Force YOLO Dataset

這份資料集是從 `img/market_entry`、`img/market_idle`、`img/market_scene`、`img/inventory_full` 匯入的。

## 匯入規則

- `img/market_entry` -> `market_entry_0001.png`
- `img/market_idle` -> `market_idle_0001.png`
- `img/market_scene` -> `market_scene_0001.png`
- `img/inventory_full` -> `inventory_full_0001.png`

實際匯入對照請看：

- [import_manifest.json](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_market/import_manifest.json)

## 建議類別

目前已同步到：

- [classes.txt](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_market/classes.txt)
- [predefined_classes.txt](C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_market/predefined_classes.txt)

類別順序：

```text
0 market_entry
1 market_on
2 buy_tab
3 ammo_menu
4 inventory_full
5 category_9x19mm
6 item_name_box
7 price_box
```

## 標註建議

- `market_entry_*`
  - 主要標 `market_entry`
- `market_idle_*`
  - 主要標 `market_on`
- `market_scene_*`
  - 視畫面內容標 `buy_tab`、`ammo_menu`、`category_9x19mm`、`item_name_box`、`price_box`
- `inventory_full_*`
  - 主要標 `inventory_full`

同一張圖可以同時標多個 class，不需要一張圖只保留一個標籤。

## 注意

- 這裡的圖片是給 YOLO 標註與訓練用，不會影響原本 bot 在 `img/` 裡用的模板圖。
- 若你之後已經開始標註 `labels/`，再重新跑整理腳本前，先確認不要覆蓋你已經對應好的命名。
