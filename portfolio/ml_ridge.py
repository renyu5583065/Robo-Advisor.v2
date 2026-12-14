"""
ml_ridge.py
Ridge 嶺迴歸基準模型：用 19 個特徵預測 label（未來 63 天相對報酬），每年一折做樣本外驗證。
印出每一折的訓練期、驗證期和樣本外指標；輸出 output/analysis/ridge_cv.csv。

Ridge 是什麼：一般線性迴歸 + 懲罰項 alpha × (係數平方和)。
  係數越大罰越多 → 係數被壓小、比較穩定；對高度相關的特徵（mom_6m 和 ma_gap_200 相關 0.94）特別有用，
  它不會讓兩個係數一個 +很大、一個 −很大互相抵銷。alpha 今天先固定 1.0，12/13 微調。
"""
import pandas as pd                                  # 表格處理
from sklearn.linear_model import Ridge               # 嶺迴歸模型
from sklearn.pipeline import make_pipeline           # 把「標準化 → 模型」串成一個物件，fit 時一起做
from sklearn.preprocessing import StandardScaler     # 標準化：每欄減平均、除標準差 → 平均 0、標準差 1

import features as ft                                # 特徵 panel
import ml_cv                                         # 切折與樣本外指標（12/11 新增）
import paths                                         # 輸出資料夾位置

ALPHA = 1.0                                          # Ridge 懲罰強度（12/13 再調）

# ---- 1. 準備資料 ----
full = ft.build_panel(ft.load_prices())              # 完整 panel（含最後 63 天沒有 label 的列）
folds = ml_cv.yearly_folds(full)                     # 切折要用完整 panel 才能數交易日位置
panel = full.dropna(subset=["label"])                # 訓練、驗證只用有答案的列
feats = [c for c in panel.columns if c != "label"]   # 19 個特徵欄（label 以外的所有欄）
dates = panel.index.get_level_values("date")         # 每一列的日期（每天重複 8 次），篩選用

# ---- 2. 每一折：訓練 → 預測驗證期 → 算指標 ----
rows = []                                            # 每一折的結果（字典）收集在這裡
models = {}                                      # 空字典：key = 驗證年、value = 那一折訓練好的模型
for fold in folds:
    train = panel[dates.isin(fold["train"])]         # isin：日期在訓練期名單內的列（每天 8 檔都會被選到）
    val = panel[dates.isin(fold["val"])]             # 驗證期的列

    # make_pipeline(StandardScaler(), Ridge(...))：fit 時先用「訓練期」的平均和標準差做標準化，再訓練 Ridge
    # 標準化放在 pipeline 裡 → 驗證期也套用訓練期的平均/標準差，不會偷看驗證期的分布
    # 為什麼要標準化：Ridge 的懲罰看係數大小，各特徵單位不同（vol_63 ≈ 0.2、排名 0.125～1），不先統一尺度懲罰就不公平
    model = make_pipeline(StandardScaler(), Ridge(alpha=ALPHA))
    model.fit(train[feats], train["label"])          # fit(X, y)：X = 特徵表、y = 答案
    # predict 回傳 numpy 陣列（沒有 index），包成 Series 並接上驗證期的 (date, asset) index 才能和 label 對齊
    pred = pd.Series(model.predict(val[feats]), index=val.index)
    models[fold["year"]] = model                              # 用驗證年當 key
    m = ml_cv.oos_metrics(val["label"], pred)        # 樣本外指標（字典）
    rows.append({
        "year": fold["year"],                                  # 驗證年
        "train_start": fold["train"][0].date(),                # 訓練期第一天（.date() 去掉時分秒）
        "train_end": fold["train"][-1].date(),                 # 訓練期最後一天（[-1] = 最後一個）
        "val_start": fold["val"][0].date(),                    # 驗證期第一天
        "val_end": fold["val"][-1].date(),                     # 驗證期最後一天
        "gap": fold["gap"],                                    # 中間空了幾個交易日（purge 63 + embargo 63）
        "n_train": len(train),                                 # 訓練樣本列數（天數 × 8 檔）
        "n_val": len(val),                                     # 驗證樣本列數
        **m,                                                   # ** 把指標字典的 key/value 全部展開放進來
    })

# ---- 3. 整理成表、加一列平均 ----
result = pd.DataFrame(rows).set_index("year")        # list of dict → 表格；year 當 index
metric_cols = ["ic", "ic_pos", "hit", "mse", "mse_zero"]
result.loc["平均", metric_cols] = result[metric_cols].mean()   # 新增一列「平均」，只填指標欄
# 加了「平均」列後，空格是 NaN，整數欄會被 pandas 自動轉成小數；astype("Int64") 轉回「可以有空值的整數」
count_cols = ["gap", "n_train", "n_val"]
result[count_cols] = result[count_cols].astype("Int64")

pd.set_option("display.width", 220)                  # 一行最多印 220 字元，避免折行
pd.set_option("display.max_columns", None)           # 欄位全部印出
print(f"Ridge（alpha = {ALPHA}，{len(feats)} 個特徵）每年一折的樣本外結果：")
print(result.round(4).to_string())                   # to_string：整張表完整印出（NaN 會印成 NaN）

# ---- 4. 最後一折的係數：看模型最依賴哪些特徵 ----
last = folds[-1]                                    # 最後一折
ridge = models[last["year"]].named_steps["ridge"]    # 從字典拿出最後一折的模型，再取出 Ridge 那一步
coef = pd.Series(ridge.coef_, index=feats).sort_values()   # 每個特徵一個係數，由小到大排
print(f"\n{last['year']} 折（訓練到 {last['train'][-1].date()}）的係數，由小到大：")
print(coef.round(4).to_string())

# ---- 5. 存檔 ----
out = paths.OUTPUT_ANALYSIS / "ridge_cv.csv"
result.to_csv(out, encoding="utf-8-sig")             # utf-8-sig：Excel 開中文不亂碼
print(f"\n[檔案輸出] {out}")
