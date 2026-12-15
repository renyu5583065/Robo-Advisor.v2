"""
omega_compare.py
同一組 ML 觀點，兩種 Ω 並排比較：
  MSE 法    ：Ω = 2 × 樣本外 MSE × 4（ml_views.py 實際使用） 看的是預測的數字差多少
  Idzorek 法：信心 c = 2 × 命中率 − 1（和 momentum 同一套），Ω = (1 − c) / c × τpΣpᵀ  看的是預測的方向對幾次
輸出：output/analysis/omega_compare.csv
"""
import numpy as np                                   # np.zeros、np.clip、np.inf（無限大）
import pandas as pd                                  # 表格處理

import BL_Model as blm                               # estimate_inputs（共變異數）、TAU
import features as ft                                # build_panel、load_prices
import ml_views as mv                                # recent_exam、ridge_predict、to_views、QUARTERS、MAX_CONFIDENCE
import paths                                         # 輸出資料夾

DECISIONS = ["2021-12-30", "2022-12-30", "2023-12-29", "2024-12-31", "2025-12-31"]   # walk-forward 的 5 個決策日

prices = ft.load_prices()                            # 完整價格（下面每次都切到決策日）
rows = []                                            # 每組觀點一列，收集在這裡
for d in DECISIONS:
    as_of = pd.Timestamp(d)                          # 文字 → 日期
    panel = ft.build_panel(prices.loc[:as_of])       # 只用決策日以前的價格
    exam = mv.recent_exam(panel, as_of)              # 今年的考試：ic、hit、mse…
    pred, _ = mv.ridge_predict(as_of, prices)        # 8 檔預測，由強到弱；_ 表示訓練樣本這裡用不到
    _, cov = blm.estimate_inputs(prices.loc[:as_of]) # 共變異數 Σ
    assets = list(cov.index)                         # 資產順序

    # 為了比較，IC ≤ 0 的年份也照樣產生觀點（ml_views 實際上不會下）
    for v in mv.to_views(pred):
        p = np.zeros(len(assets))                    # 8 個 0
        p[assets.index(v["assets"][0])] = 1          # 強 +1
        p[assets.index(v["assets"][1])] = -1         # 弱 −1
        base = blm.TAU * p @ cov.values @ p          # τpΣpᵀ：這組觀點的基準不確定性

        # ---- MSE 法（ml_views 用的）----
        omega_mse = 2 * exam["mse"] * mv.periods_per_year()    
        conf_mse = base / (base + omega_mse)         # 換成等效信心

        # ---- Idzorek 信心法（momentum 用的）----
        conf_idz = float(np.clip(2 * exam["hit"] - 1, 0.0, mv.CONFIG["max_confidence"]))   
        # 信心 0 → Ω 無限大（完全不聽觀點）；if ... else 寫在一行：條件成立用前面，不成立用後面
        omega_idz = (1 - conf_idz) / conf_idz * base if conf_idz > 0 else np.inf

        rows.append({
            "date": d,                               # 決策日
            "view": v["label"],                      # 觀點文字
            "exam_ic": exam["ic"],                   # 今年考試的 IC（≤ 0 時 ml_views 不下觀點）
            "exam_hit": exam["hit"],                 # 今年考試的方向命中率
            "omega_mse": omega_mse,                  # MSE 法的 Ω
            "conf_mse": conf_mse,                    # MSE 法的等效信心
            "omega_idz": omega_idz,                  # Idzorek 法的 Ω
            "conf_idz": conf_idz,                    # Idzorek 法的信心
            "ratio": omega_mse / omega_idz,          # MSE 法的 Ω 是 Idzorek 法的幾倍（越大 = MSE 法越不信觀點）
        })

result = pd.DataFrame(rows)                          # list of dict → 表格
pd.set_option("display.width", 250)                  # 一行最多 250 字元
print(result.round(4).to_string(index=False))        # index=False：不印左邊的 0、1、2… 列號

out = paths.OUTPUT_ANALYSIS / "omega_compare.csv"
result.to_csv(out, index=False, encoding="utf-8-sig")   # utf-8-sig：Excel 開中文不亂碼
print(f"\n[檔案輸出] {out}")