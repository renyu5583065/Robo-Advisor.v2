"""
naive_baseline.py
最笨的預測：每一檔的預測 = 它在「練習期間」label 的平均（不看任何特徵，只記得誰以前比較強）。
用和 Ridge 一模一樣的 6 折、一樣的打分方式，比較 Ridge 有沒有比這個笨方法好。
"""
import pandas as pd                                  # 表格處理
import features as ft                                # 特徵 panel
import ml_cv                                         # 切折（yearly_folds）、樣本外指標（oos_metrics）
import paths                                         # 輸出資料夾位置

# ---- 1. 準備資料（和 ml_ridge.py 完全一樣）----
full = ft.build_panel(ft.load_prices())              # 完整 panel（含最後 63 天沒有 label 的列）
folds = ml_cv.yearly_folds(full)                     # 6 折
panel = full.dropna(subset=["label"])                # 只用有答案的列
dates = panel.index.get_level_values("date")         # 每一列的日期，篩選用

# ---- 2. 每一折：算練習期每檔的平均 → 當成考試期的預測 ----
rows = []                                            # 每一折的結果收集在這裡
for fold in folds:
    train = panel[dates.isin(fold["train"])]         # 練習題的列
    val = panel[dates.isin(fold["val"])]             # 考試題的列

    # 依 asset 分組，算每一檔在練習期間的 label 平均 → Series：index 是 8 檔代號，值是平均
    asset_mean = train["label"].groupby(level="asset").mean()

    # 考試題每一列是哪一檔（每天 8 檔，重複很多天）
    val_assets = val.index.get_level_values("asset")
    # .map(asset_mean)：把每一列的代號換成那一檔的練習期平均 → 這就是「預測」
    # 包成 Series 並接上考試題的 index，才能和 label 對齊
    pred = pd.Series(val_assets.map(asset_mean), index=val.index)

    m = ml_cv.oos_metrics(val["label"], pred)        # 樣本外指標（和 Ridge 同一套）
    rows.append({"year": str(fold["year"]),          # str：年份轉文字，等一下才能和 ridge_cv.csv 的 index 對齊
                 "naive_ic": m["ic"],                # 笨方法的 IC
                 "naive_hit": m["hit"]})             # 笨方法的命中率

# ---- 3. 整理成表，和 Ridge 並排 ----
result = pd.DataFrame(rows).set_index("year")        # list of dict → 表格，year 當 index
result.loc["平均"] = result.mean()                    # 新增一列「平均」：每欄對 6 折平均

ridge = pd.read_csv(paths.OUTPUT_ANALYSIS / "ridge_cv.csv", index_col=0)   # 讀 ml_ridge.py 存的結果
ridge.index = ridge.index.astype(str)                # index 轉文字（"2021"…"平均"），和 result 對齊
result["ridge_ic"] = ridge["ic"]                     # 新增欄：依 index（年份）對齊，放進 Ridge 的 IC
result["ridge_hit"] = ridge["hit"]                   # Ridge 的命中率

print("笨方法（每檔用練習期平均）vs Ridge：")
print(result.round(3))                               # 四捨五入到小數 3 位