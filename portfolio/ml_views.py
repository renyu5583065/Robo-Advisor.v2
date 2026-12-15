"""
ml_views.py
把機器學習模型接到 Black–Litterman：站在決策日 as_of，只用當時以前的資料訓練、預測 8 檔未來 label_days 天的相對報酬，
再轉成 BL 相對觀點（q）與信心（由樣本外 MSE 換算的 Ω）。

所有可調的設定都集中在 CONFIG（12/13～12/14 微調用 tuning.py 改這裡試不同組合；定案值見 CONFIG 的註解與 README）。
流程（12/12 第 2a～2c 課，使用者逐步撰寫；12/15 起改成讀 CONFIG）：
  1. panel_at      ：只用 as_of 以前的價格算特徵（從源頭杜絕偷看未來）
  2. predict       ：用「標籤已揭曉」的樣本訓練（training_rows = purge），預測決策日 8 檔，由強到弱
  3. to_views      ：第 1 名 vs 倒數第 1 名、第 2 名 vs 倒數第 2 名 → 相對觀點，q = 預測差 × 年化倍數
  4. recent_exam   ：站在決策日重做一次「今年的考試」（purge + embargo），IC ≤ 0 → 不下觀點
  5. ml_views      ：Ω = 2 × 樣本外 MSE × 年化倍數 × omega_scale，換成 Idzorek 等效信心並夾在 0～max_confidence
"""
import numpy as np                                   # 數值運算：np.zeros 建向量、np.clip 夾在上下限之間
import pandas as pd                                  # 表格處理
from lightgbm import LGBMRegressor                   # LightGBM 迴歸（微調時比較用）
from sklearn.linear_model import Ridge               # 嶺迴歸
from sklearn.pipeline import make_pipeline           # 標準化 → 模型 串成一個物件
from sklearn.preprocessing import StandardScaler     # 標準化：平均 0、標準差 1

import BL_Model as blm                               # BL 模型：estimate_inputs（共變異數）、TAU
import features as ft                                # 特徵 panel、training_rows
import ml_cv                                         # 切折 yearly_folds、打分數 oos_metrics

TRADING_DAYS = 252                                   # 一年約 252 個交易日：label_days 天的預測 × (252 ÷ label_days) = 年化

# 定案（2026-12-15，之後不再調）：Ridge、alpha 1.0、63 天、全部 19 個特徵、2 組、Ω 不縮放、信心上限 80%
# 理由：交叉驗證 IC 在 alpha 0.1～100 是平原；其他試驗都比較差（portfolio/output/trials.csv、README）
CONFIG = {
    "model": "ridge",           # "ridge" 或 "lgbm"
    "alpha": 1.0,               # Ridge 懲罰強度
    "lgbm": {"n_estimators": 100, "learning_rate": 0.1, "max_depth": 3, "num_leaves": 8},   # LightGBM 參數
    "label_days": 63,           # 標籤：未來幾個交易日的相對報酬
    "features": None,           # None = 全部 19 欄；或給一個欄名 list
    "pairs": 2,                 # 每個決策日下幾組「強 vs 弱」觀點（和 momentum 一樣）
    "omega_scale": 1.0,         # Ω 再乘這個倍數（> 1 = 更不相信觀點）；12/14 敏感度分析用
    "max_confidence": 0.8,      # 信心上限（和 momentum 的 MAX_CONFIDENCE 一樣）
}


def periods_per_year(cfg=None):
    """年化倍數：一年有幾個 label_days（63 天 → 4、21 天 → 12）"""
    cfg = cfg or CONFIG                              # 沒給就用模組的 CONFIG
    return TRADING_DAYS / cfg["label_days"]


def make_model(cfg=None):
    """依設定建立一個還沒訓練的模型"""
    cfg = cfg or CONFIG
    if cfg["model"] == "ridge":
        # 標準化放在 pipeline 裡：fit 時只用訓練資料的平均/標準差，預測時套用同一組
        return make_pipeline(StandardScaler(), Ridge(alpha=cfg["alpha"]))
    if cfg["model"] == "lgbm":
        # 樹模型只比大小，不需要標準化；random_state 固定才能重現
        return LGBMRegressor(**cfg["lgbm"], random_state=0, verbose=-1)
    raise ValueError(f"未知的模型：{cfg['model']}")


def feature_cols(panel, cfg=None):
    """要用的特徵欄：CONFIG["features"] 是 None 就用 label 以外的全部欄"""
    cfg = cfg or CONFIG
    return cfg["features"] or [c for c in panel.columns if c != "label"]


def panel_at(prices, as_of, cfg=None):
    """只用 as_of（含）以前的價格算出 panel"""
    cfg = cfg or CONFIG
    return ft.build_panel(prices.loc[:as_of], cfg["label_days"])


def predict(as_of, prices, cfg=None):
    """站在 as_of：訓練模型，回傳 (預測 Series：index = 8 檔代號、由強到弱, 訓練樣本)"""
    cfg = cfg or CONFIG
    as_of = pd.Timestamp(as_of)                      # 文字日期 → 日期型態
    panel = panel_at(prices, as_of, cfg)             # 只用決策日以前的價格
    # training_rows：只留「標籤結束日 ≤ 決策日」的樣本（答案已揭曉的考古題）
    train = ft.training_rows(panel, as_of, cfg["label_days"]).dropna(subset=["label"])
    feats = feature_cols(panel, cfg)
    model = make_model(cfg)
    model.fit(train[feats], train["label"])          # fit(特徵, 答案)
    today = panel.loc[as_of]                         # 決策日當天的 8 列
    pred = pd.Series(model.predict(today[feats]), index=today.index)
    return pred.sort_values(ascending=False), train  # 由大到小：第 0 個最強


ridge_predict = predict                              # 舊名字（12/12 第 2a 課）保留相容


def to_views(pred, cfg=None):
    """預測排名 → BL 相對觀點 list。pred 要由強到弱排好"""
    cfg = cfg or CONFIG
    k_year = periods_per_year(cfg)                   # 年化倍數
    views = []
    for k in range(cfg["pairs"]):                    # k = 0、1 → 第 1 組、第 2 組
        strong, weak = pred.index[k], pred.index[-k - 1]   # 第 k 名 vs 倒數第 k 名
        q = (pred[strong] - pred[weak]) * k_year     # 一期的預測差距 × 年化倍數
        views.append({"type": "relative", "assets": [strong, weak], "q": q,
                      "label": f"{strong} beats {weak} by {q:.1%}"})
    return views


def recent_exam(panel, as_of, cfg=None):
    """站在 as_of 重做一次「今年的考試」：驗證期 = 今年有答案的日子，訓練期 = 更早（purge + embargo）"""
    cfg = cfg or CONFIG
    fold = ml_cv.yearly_folds(panel, years=[as_of.year], days=cfg["label_days"])[0]   # 只切今年這一折
    labeled = panel.dropna(subset=["label"])
    dates = labeled.index.get_level_values("date")
    train = labeled[dates.isin(fold["train"])]
    val = labeled[dates.isin(fold["val"])]
    feats = feature_cols(panel, cfg)
    model = make_model(cfg)
    model.fit(train[feats], train["label"])
    pred = pd.Series(model.predict(val[feats]), index=val.index)
    return ml_cv.oos_metrics(val["label"], pred)


def ml_views(as_of, prices, cfg=None):
    """觀點產生器（views.py 用同一個介面）：今年考試 IC ≤ 0 → 不下觀點；否則 pairs 組相對觀點，信心由樣本外 MSE 換算"""
    cfg = cfg or CONFIG
    as_of = pd.Timestamp(as_of)
    panel = panel_at(prices, as_of, cfg)
    exam = recent_exam(panel, as_of, cfg)
    if exam["ic"] <= 0:                              # 最近一年猜反（或沒有排名能力）就不下觀點
        return []
    pred, _ = predict(as_of, prices, cfg)
    _, cov = blm.estimate_inputs(prices.loc[:as_of]) # 共變異數 Σ（年化），和 walk-forward 用的一樣
    assets = list(cov.index)
    k_year = periods_per_year(cfg)
    # 兩檔相減 → 變異數 ×2；一期 → 一年 × 年化倍數；再乘 omega_scale
    omega = 2 * exam["mse"] * k_year * cfg["omega_scale"]
    views = to_views(pred, cfg)
    for v in views:
        p = np.zeros(len(assets))                    # 挑選向量：強 +1、弱 −1
        p[assets.index(v["assets"][0])] = 1
        p[assets.index(v["assets"][1])] = -1
        base = blm.TAU * p @ cov.values @ p          # τpΣpᵀ：這組觀點的基準不確定性
        # Idzorek：ω = (1 − c)/c × base → 反解 c = base / (base + ω)；BL_Model 換回 Ω 時剛好等於這裡的 omega
        v["confidence"] = float(np.clip(base / (base + omega), 0.0, cfg["max_confidence"]))
        v["reason"] = (f"{cfg['model']} 預測 {v['assets'][0]} 比 {v['assets'][1]} {cfg['label_days']} 天多 "
                       f"{v['q'] / k_year:.1%}；今年考試 IC {exam['ic']:.2f}、MSE {exam['mse']:.4f}，"
                       f"等效信心 {v['confidence']:.1%}")
        v["diagnostics"] = {"examIC": exam["ic"], "examMSE": exam["mse"], "omega": omega, "base": float(base)}
    return views


if __name__ == "__main__":
    prices = ft.load_prices()                        # 完整價格（函式裡面自己會切到 as_of）
    for d in ["2021-12-30", "2022-12-30", "2023-12-29", "2024-12-31", "2025-12-31"]:   # walk-forward 的 5 個決策日
        views = ml_views(d, prices)
        print(f"\n決策日 {d}：")
        if not views:
            print("  不下觀點（今年考試 IC ≤ 0）")
        for v in views:
            print(f"  {v['label']}（信心 {v['confidence']:.1%}）")
            print(f"    {v['reason']}")
