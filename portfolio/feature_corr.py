"""
feature_corr.py
看每個特徵和標籤（未來 63 天相對報酬）的關係：相關係數、每日 IC。
輸出：output/analysis/feature_label_corr.csv
"""
import pandas as pd                      # 表格處理
import features as ft                    # 我們自己寫的特徵程式（load_prices、build_panel）
import paths                             # 專案的路徑設定（資料夾位置）

# ---- 1. 準備資料 ----
panel = ft.build_panel(ft.load_prices())          # 算出完整 panel：20 欄（19 個特徵 + label）
panel = panel.dropna(subset=["label"])            # 只留「有答案」的列；subset 代表只看 label 欄有沒有 NaN
feats = [c for c in panel.columns if c != "label"]   # 列表推導式：把 label 以外的欄名收集成一個 list

# ---- 2. 整體相關係數（Pearson）----
# corrwith：拿 panel[feats] 的「每一欄」分別和 label 算相關，結果是一個 Series（index 是特徵名）
pearson = panel[feats].corrwith(panel["label"])

# ---- 3. 每日 IC（Spearman 排名相關）----
def daily_ic(day):
    """day 是某一天的 8 列；回傳這天每個特徵和 label 的排名相關"""
    return day[feats].corrwith(day["label"], method="spearman")   # method="spearman"：先換成排名再算相關

# groupby(level="date")：依日期分組，每天 8 列一組
# .apply(daily_ic)：每一組丟進 daily_ic，結果是「列 = 日期、欄 = 特徵」的 IC 表
ic = panel.groupby(level="date").apply(daily_ic)

# ---- 4. 整理成一張表 ----
result = pd.DataFrame({                   # 用字典建立表格：key 是欄名，value 是那一欄的資料
    "pearson": pearson,                   # 整體相關係數
    "ic_mean": ic.mean(),                 # 每個特徵的 IC 平均（.mean() 預設直著算，也就是對所有日子平均）
    "ic_pos": (ic > 0).mean(),   # ic > 0 得到 True/False 表，True 當 1、False 當 0，平均起來就是比例
}).round(3)                               # 四捨五入到小數 3 位
result = result.sort_values("ic_mean")    # 依 ic_mean 由小到大排序，最負的在最上面

pd.set_option("display.width", 200)       # 印表格時一行最多 200 個字元，避免被折行
print(result)

# ---- 5. 原始特徵彼此的相關（看有沒有重複的特徵）----
raw = [c for c in feats if not c.endswith("_rank") and not c.startswith("cls")]   # 只挑 8 個原始特徵
pd.set_option("display.max_columns", None)                                         # 欄位全部印出，不要用 ... 省略
print("\n原始特徵彼此的相關係數：")
print(panel[raw].corr().round(2))         # .corr()：每兩欄互相算相關，得到 8×8 的表

# ---- 6. 存檔 ----
out = paths.OUTPUT_ANALYSIS / "feature_label_corr.csv"   # 存到 output/analysis 資料夾
result.to_csv(out, encoding="utf-8-sig")                          # utf-8-sig：Excel 開啟中文才不會亂碼
print(f"\n[檔案輸出] {out}")