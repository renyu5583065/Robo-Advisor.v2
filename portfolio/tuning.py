"""
tuning.py
12/13 微調：每一組設定（模型、Ridge alpha、LightGBM 參數、標籤期、特徵子集）都跑
  1. 6 折交叉驗證（ml_cv.yearly_folds，purge + embargo）→ 樣本外 IC、最差一折 IC、命中率、MSE ÷ 猜 0 的 MSE
  2. walk-forward（none／ml 同一套引擎）→ BL (ml views) 扣成本後年化報酬、夏普
每一筆都寫進 output/trials.csv（失敗的也記），作為過度擬合診斷紀錄。

選參數的規則（先講好再看結果）：
  - 只用交叉驗證的平均 IC 選；差距 < 0.01 時選最差一折 IC 較高、較簡單的那組
  - walk-forward 夏普只記錄、不拿來挑（只有 3 個有觀點的年份，用它挑等於對回測過度擬合）
"""
import copy                                          # deepcopy：複製設定字典，改一組不會影響別組
import datetime as dt                                # 記錄試驗日期

import pandas as pd                                  # 表格處理

import features as ft                                # build_panel、load_prices
import ml_cv                                         # yearly_folds、oos_metrics
import ml_views as mv                                # CONFIG、make_model、feature_cols
import paths                                         # 輸出資料夾
import walk_forward as wf                            # run、metrics

# ---- 特徵子集 ----
RAW = ["mom_1m", "mom_3m", "mom_6m", "mom_12m", "vol_63", "mdd_252", "ma_gap_50", "ma_gap_200"]   # 8 個原始特徵
RANK = [c + "_rank" for c in RAW]                    # 8 個橫斷面排名
CLS = ["cls_bond", "cls_gold", "cls_reit"]           # 3 個類別虛擬變數
DUP = ["ma_gap_50", "ma_gap_200"]                    # 和 mom_1m（0.88）、mom_6m（0.94）高度相關的重複特徵（12/10 觀察 3）
FEATURE_SETS = {
    "all19": None,                                   # 全部 19 欄（基準）
    "no_cls16": RAW + RANK,                          # 拿掉類別欄：避免模型直接記「這一檔」
    "rank8": RANK,                                   # 只用排名：和相對標籤一致、不受極端值影響
    "rank_cls11": RANK + CLS,                        # 排名 + 類別
    "no_dup15": [c for c in RAW + RANK + CLS if c not in DUP and c.replace("_rank", "") not in DUP],   # 刪掉重複特徵（含排名）
}

# ---- 試驗清單：每筆 = (分組, 試驗名稱, 對 CONFIG 的修改) ----
TRIALS = [
    ("參考", "naive_asset_mean", {"model": "naive"}),
    ("基準", "ridge_a1", {}),
    ("Ridge alpha", "ridge_a0.1", {"alpha": 0.1}),
    ("Ridge alpha", "ridge_a10", {"alpha": 10.0}),
    ("Ridge alpha", "ridge_a100", {"alpha": 100.0}),
    ("Ridge alpha", "ridge_a1000", {"alpha": 1000.0}),
    ("Ridge alpha", "ridge_a10000", {"alpha": 10000.0}),
    ("標籤期", "ridge_a1_label21", {"label_days": 21}),
    ("特徵", "ridge_a1_no_cls16", {"features": FEATURE_SETS["no_cls16"]}),
    ("特徵", "ridge_a1_rank8", {"features": FEATURE_SETS["rank8"]}),
    ("特徵", "ridge_a1_rank_cls11", {"features": FEATURE_SETS["rank_cls11"]}),
    ("特徵", "ridge_a1_no_dup15", {"features": FEATURE_SETS["no_dup15"]}),
    ("LightGBM", "lgbm_100_0.1", {"model": "lgbm"}),
    ("LightGBM", "lgbm_300_0.03", {"model": "lgbm", "lgbm": {"n_estimators": 300, "learning_rate": 0.03, "max_depth": 3, "num_leaves": 8}}),
    ("LightGBM", "lgbm_50_0.05", {"model": "lgbm", "lgbm": {"n_estimators": 50, "learning_rate": 0.05, "max_depth": 3, "num_leaves": 8}}),
    ("LightGBM", "lgbm_200_0.05_d2", {"model": "lgbm", "lgbm": {"n_estimators": 200, "learning_rate": 0.05, "max_depth": 2, "num_leaves": 4}}),
    ("LightGBM", "lgbm_100_0.05_rank8", {"model": "lgbm", "features": FEATURE_SETS["rank8"],
                                          "lgbm": {"n_estimators": 100, "learning_rate": 0.05, "max_depth": 3, "num_leaves": 8}}),
]


def cv_scores(cfg, prices, panels):
    """6 折交叉驗證：回傳平均 IC、最差一折 IC、IC > 0 的折數、平均命中率、平均 MSE ÷ 猜 0 的 MSE"""
    days = cfg["label_days"]
    if days not in panels:                           # 同一個標籤期的 panel 只算一次（快取）
        panels[days] = ft.build_panel(prices, days)
    full = panels[days]
    panel = full.dropna(subset=["label"])
    dates = panel.index.get_level_values("date")
    feats = mv.feature_cols(panel, cfg)
    folds = []
    for fold in ml_cv.yearly_folds(full, days=days):
        train = panel[dates.isin(fold["train"])]
        val = panel[dates.isin(fold["val"])]
        if cfg["model"] == "naive":                  # 笨方法：每檔預測 = 訓練期 label 平均（不看特徵）
            pred = pd.Series(val.index.get_level_values("asset").map(train["label"].groupby(level="asset").mean()),
                             index=val.index)
        else:
            model = mv.make_model(cfg)
            model.fit(train[feats], train["label"])
            pred = pd.Series(model.predict(val[feats]), index=val.index)
        folds.append(ml_cv.oos_metrics(val["label"], pred))
    f = pd.DataFrame(folds)                          # 每折一列
    return {"cv_ic": f["ic"].mean(), "cv_ic_min": f["ic"].min(), "cv_ic_pos_folds": int((f["ic"] > 0).sum()),
            "cv_hit": f["hit"].mean(), "cv_mse_ratio": (f["mse"] / f["mse_zero"]).mean(), "n_features": len(feats)}


def wf_scores(cfg, prices):
    """walk-forward：把 CONFIG 暫時換成這組設定跑 BL (ml views)，回傳扣成本後年化報酬、夏普、有下觀點的決策日數"""
    saved = mv.CONFIG                                # 先存起來，跑完換回去
    mv.CONFIG = cfg
    try:
        r = wf.run(view_provider="ml", prices=prices)
    finally:
        mv.CONFIG = saved
    res = r["results"]["BL (ml views)"]
    m = wf.metrics(res["net"], res["netStats"]["turnovers"])
    return {"wf_return": m["Annualized Return"], "wf_sharpe": m["Sharpe Ratio"],
            "wf_view_years": sum(1 for p in r["plans"] if p["views"])}


def main():
    prices = ft.load_prices()
    panels = {}                                      # 標籤期 → panel 的快取
    none = wf.run(view_provider="none", prices=prices)["results"]["BL (none views)"]
    none_sharpe = wf.metrics(none["net"], none["netStats"]["turnovers"])["Sharpe Ratio"]
    rows = []
    for group, name, change in TRIALS:
        cfg = copy.deepcopy(mv.CONFIG)               # 從目前的 CONFIG 複製一份再改
        cfg.update(change)
        row = {"date": dt.date.today().isoformat(), "group": group, "trial": name, "model": cfg["model"],
               "alpha": cfg["alpha"] if cfg["model"] == "ridge" else None,
               "lgbm": str(cfg["lgbm"]) if cfg["model"] == "lgbm" else None,
               "label_days": cfg["label_days"],
               "features": next(k for k, v in FEATURE_SETS.items() if v == cfg["features"])}
        row.update(cv_scores(cfg, prices, panels))
        if cfg["model"] != "naive":                  # 笨方法只當交叉驗證的參考，不接 BL
            row.update(wf_scores(cfg, prices))
            row["wf_sharpe_minus_none"] = row["wf_sharpe"] - none_sharpe
        rows.append(row)
        print(f"{name:24s} CV IC {row['cv_ic']:+.3f}（最差 {row['cv_ic_min']:+.3f}）  WF 夏普 {row.get('wf_sharpe', float('nan')):.3f}")
    trials = pd.DataFrame(rows)
    trials["note"] = [NOTES.get(t, "") for t in trials["trial"]]   # 每筆一句結論（看完結果後寫在 NOTES）
    out = paths.HERE / "output" / "trials.csv"
    trials.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"\nBL (none views) 夏普 {none_sharpe:.3f}")
    print(f"[檔案輸出] {out}")
    return trials


# 試驗名稱 → 結論（2026-12-15 看完第一次結果後寫；2026-12-20 改寫成短句，給網頁讀者看）
NOTES = {
    "naive_asset_mean": "對照組：不看任何特徵，只記每檔過去的平均報酬。IC 0.273，比所有模型都高。可見模型的訊號大多來自「哪幾檔長期比較強」。",
    "ridge_a1": "基準設定，也是最後定案。平均 IC 0.220，最差一年是 −0.077。alpha 1 剛好在 0.1～100 這段平原的中間。",
    "ridge_a0.1": "懲罰調小。結果和 alpha 1 幾乎一樣，因為資料有一萬多列，懲罰小時影響不到係數。",
    "ridge_a10": "懲罰調大一級，結果和 alpha 1 幾乎一樣。",
    "ridge_a100": "再調大到 100，IC 0.221，還是和 alpha 1 差不多。表示 alpha 在 0.1～100 之間怎麼選都不影響結果。",
    "ridge_a1000": "平均 IC 最高（0.223），但最差一年掉到 −0.115。平均只多不到 0.01，最差一年卻明顯變差，依規則不選。",
    "ridge_a10000": "懲罰太大，係數幾乎被壓成 0。IC 下降，最差一年跌到 −0.198，不採用。",
    "ridge_a1_label21": "改成預測 21 天（一個月）。IC 只剩 0.065，因為一個月的報酬雜訊太大。回測夏普值反而最高（0.914），但和交叉驗證的結論相反，依規則不選。",
    "ridge_a1_no_cls16": "拿掉資產類別欄。IC 從 0.220 掉到 0.150，最差一年 −0.250。可見約三成的訊號來自「它是哪一類資產」。",
    "ridge_a1_rank8": "只用當天排名，不用原始數值。IC 0.138，最差一年 −0.280。只看相對排名不夠。",
    "ridge_a1_rank_cls11": "排名加上資產類別，共 11 欄。IC 0.218，和 19 欄差不多。表示原始數值幾乎沒有多提供資訊。",
    "ridge_a1_no_dup15": "拿掉均線乖離相關的欄位，剩 15 欄。平均 IC 一樣是 0.220，但最差一年 −0.096，比 19 欄差，依規則不選。Ridge 本身就能處理欄位彼此相關的問題。",
    "lgbm_100_0.1": "LightGBM 預設參數（100 棵樹、學習率 0.1）。IC 0.068，比 Ridge 差很多。",
    "lgbm_300_0.03": "樹變多、學習率變小。IC 0.076，幾乎沒有改善。",
    "lgbm_50_0.05": "樹變少。IC 0.088，最差一年 −0.189。",
    "lgbm_200_0.05_d2": "每棵樹限制在深度 2，模型更簡單。IC 0.128，是 LightGBM 最好的一組，但仍輸 Ridge。模型越簡單反而越好。",
    "lgbm_100_0.05_rank8": "LightGBM 只用排名特徵。IC 0.095，沒有幫助。",
}

if __name__ == "__main__":
    main()
