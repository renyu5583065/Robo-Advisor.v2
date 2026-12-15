"""
ml_lgbm.py
LightGBM 淺層決策樹模型：用 19 個特徵預測 label（未來 63 天相對報酬），和 Ridge 用同一套 6 折比較。
輸出 output/analysis/lgbm_cv.csv。
"""

import pandas as pd                                    # 表格處理
from lightgbm import LGBMRegressor                    # LightGBM 的「迴歸」模型（預測數字用）；     
import features as ft                                # 特徵 panel
import ml_cv                                         # 切折與樣本外指標（12/11 新增）
import paths                                         # 輸出資料夾位置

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

    # LightGBM：很多棵小決策樹疊起來，每棵樹修正前面猜錯的地方；樹只比大小，不用標準化
    model = LGBMRegressor(
        max_depth=3,     # 每棵樹最多問幾層問題
        num_leaves=8,      # 每棵樹最多分成幾個葉子；深度 3 最多 2×2×2 = 8 個
        random_state=0,    # 亂數種子固定 → 每次跑結果都一樣（才能重現）
        verbose=-1,        # -1 = 不要印訓練過程的訊息
    )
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
print(f"LightGBM（max_depth 3，{len(feats)} 個特徵）每年一折的樣本外結果：")
print(result.round(4).to_string())                   # to_string：整張表完整印出（NaN 會印成 NaN）

# ---- 4. 最後一折的係數：看模型最依賴哪些特徵 ----
last = folds[-1]                                    # 最後一折
lgbm = models[last["year"]]                          # 不是 pipeline 了，字典裡拿出來就是模型本身
imp = pd.Series(lgbm.feature_importances_, index=feats).sort_values() # 每個特徵被樹用來切分的次數
print(f"\n{last['year']} 折（訓練到 {last['train'][-1].date()}）的特徵重要性（被用來切分的次數），由小到大：")
print(imp.round(4).to_string())

# ---- 5. 存檔 ----
out = paths.OUTPUT_ANALYSIS / "lgbm_cv.csv"
result.to_csv(out, encoding="utf-8-sig")             # utf-8-sig：Excel 開中文不亂碼
print(f"\n[檔案輸出] {out}")
