# Delta Force Inventory Detail Dataset

這份資料集是第二階段倉庫辨識用，跟交易所主流程的 9-class 模型分開。

## 目的

這一階段主要處理：
- 倉庫畫面本身
- 右側每一格格子
- 每格上方的物品名稱區
- 右上角的哈夫幣圖示
- 哈夫幣數值區

目前「選中的倉庫類別名稱」先不自動標註，後續建議改用 OCR + 少量手動框補齊。

## 類別

```text
0 inventory_screen
1 inventory_grid_cell
2 inventory_item_name_region
3 hafu_coin_icon
4 hafu_coin_value_region
```

## 檔案

- [classes.txt](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_inventory_detail/classes.txt)
- [predefined_classes.txt](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_inventory_detail/predefined_classes.txt)
- [import_manifest.json](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_inventory_detail/import_manifest.json)
- [auto_label_report.json](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/datasets/delta_force_inventory_detail/auto_label_report.json)

## 使用方式

1. 先執行 [prepare_inventory_detail_dataset.ps1](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/prepare_inventory_detail_dataset.ps1)
2. 再執行 [auto_label_inventory_detail_dataset.py](/C:/Users/Rya93/OneDrive/桌面/DeltaForceMarketBot-master/DeltaForceMarketBot-master/auto_label_inventory_detail_dataset.py)
3. 用 LabelImg 檢查：
   - 格子框是否對齊
   - 物品名稱區是否太高或太低
   - 哈夫幣圖示與數值區是否貼齊
4. 後續再補：
   - `inventory_category_name_region`
   - 其他倉庫類別相關區域

## 備註

你提到的三種箱子：
- 武器箱
- 裝備箱
- 收藏箱

在這個資料集裡目前都先視為 `inventory_screen` 場景的一部分，不另外拆 class。
