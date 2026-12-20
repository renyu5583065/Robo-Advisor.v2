"""
export_web_data.py
把研究成果整理成一份 JSON，給網頁「研究成果」頁（web/research.html）讀取。
網頁只讀這個靜態檔，不在伺服器上跑 Python、也絕對不碰 Shioaji（PLAN 規則 6）。

內容：
  A. ml       ：模型比較（各折 IC）、17 組微調、定案參數、每年的 ML 觀點與事後結果
  B. backtest ：walk-forward 淨值曲線（含 BL ML 觀點）、整段績效、各年報酬、bootstrap、分段、Ω 敏感度
  C. shioaji  ：影子交易委託、目標 vs 實際持倉、實施差額、價差「假設 vs 實際」

輸入：output/ 底下的 CSV（先跑過 tuning.py、robustness.py、bootstrap_hist.py、views_compare.py、broker/sj_shadow_report.py）
輸出：../web/data/research.json
重跑時機：價差資料累積更多、或影子交易有新成交後，再跑一次即可更新網頁。
"""
import json                                          # 寫 JSON
from datetime import datetime                        # 記錄產生時間

import numpy as np                                   # 判斷 NaN
import pandas as pd                                  # 讀 CSV

import paths                                         # 輸出資料夾
import walk_forward as wf                            # 跑 walk-forward 取得淨值曲線

OUT = paths.HERE.parent / "web" / "data" / "research.json"
BAD_SPREAD_TIMES = {"2026-12-15 13:53:19"}           # 第 1 課公式寫錯時存下的列（mid、價差算錯）


def clean(x):
    """把 numpy 型別、NaN 轉成 JSON 可以存的值"""
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return None if np.isnan(x) else round(float(x), 6)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return x


def records(df):
    """DataFrame → list of dict（每列一個 dict）"""
    return clean(df.to_dict(orient="records"))


def read(path, **kw):
    return pd.read_csv(path, encoding="utf-8-sig", **kw)


# ---------- A. 機器學習觀點 ----------
def ml_section(run):
    ridge = read(paths.OUTPUT_ANALYSIS / "ridge_cv.csv", dtype={"year": str})
    lgbm = read(paths.OUTPUT_ANALYSIS / "lgbm_cv.csv", dtype={"year": str})
    trials = read(paths.HERE / "output" / "trials.csv")
    folds = ridge[ridge["year"] != "平均"][["year", "ic"]].rename(columns={"ic": "ridge"})
    folds["lgbm"] = lgbm[lgbm["year"] != "平均"]["ic"].values
    naive = trials.loc[trials["trial"] == "naive_asset_mean", "cv_ic"].iloc[0]
    models = [   # 交叉驗證平均 IC（預測排名和實際排名的相關係數，越高越好）
        {"name": "只記每檔過去平均（naive）", "ic": naive},
        {"name": "Ridge 迴歸", "ic": ridge.loc[ridge["year"] == "平均", "ic"].iloc[0]},
        {"name": "LightGBM", "ic": lgbm.loc[lgbm["year"] == "平均", "ic"].iloc[0]},
    ]
    keep = ["trial", "model", "label_days", "n_features", "cv_ic", "cv_ic_min", "wf_sharpe", "note"]
    outcomes = wf.view_outcomes(run["plans"], run["prices"])          # 每年觀點 + 持有期實際結果
    views = outcomes[["Decision Date", "Holding Until", "View", "Confidence", "Realized", "Direction Correct"]]
    views.columns = ["date", "until", "view", "confidence", "realized", "correct"]
    current = wf.estimate_at(run["prices"], run["prices"].index[-1], 55, "ml")   # 最新一天（影子交易用的觀點）
    return {
        "models": clean(models),
        "folds": records(folds),
        "trials": records(trials[keep]),
        "views": records(views),
        "currentViews": [{"view": v["label"], "confidence": v["confidence"]} for v in current["views"]],
        "currentAsOf": f"{current['as_of']:%Y-%m-%d}",
    }


# ---------- B. 回測驗證 ----------
NAV_SERIES = {"MPT": "MPT", "BL (prior only)": "BL（只用均衡）", "BL (ml views)": "BL（ML 觀點）",
              "Benchmark": "策略基準"}


def backtest_section(run):
    navs = {label: run["results"][k]["net"] for k, label in NAV_SERIES.items()}
    nav = pd.DataFrame(navs).iloc[::5]                                  # 每 5 天取一點，檔案小、圖一樣
    perf = read(paths.OUTPUT_WF / "views_compare.csv", index_col=0).drop(index="BL (prior only)")
    yearly = read(paths.OUTPUT_WF / "views_compare_yearly.csv", index_col=0).drop(columns="BL (prior only)")
    seg = read(paths.OUTPUT_WF / "robust_segments.csv")
    omega = read(paths.OUTPUT_WF / "robust_omega.csv").drop_duplicates("omega_scale")
    return {
        "nav": {"dates": [f"{d:%Y-%m-%d}" for d in nav.index],
                "series": {c: clean(list(nav[c])) for c in nav.columns}},
        "performance": records(perf.reset_index(names="strategy")),
        "yearly": records(yearly.reset_index(names="period")),
        "bootstrap": records(read(paths.OUTPUT_WF / "robust_bootstrap.csv")),
        "bootstrapHist": records(read(paths.OUTPUT_WF / "robust_bootstrap_hist.csv")),   # 12/20：抽樣分布直方圖（bootstrap_hist.py）
        "segments": records(seg),
        "omega": records(omega[["omega_scale", "annual_return", "sharpe"]]),
    }


# ---------- C. Shioaji 影子交易 ----------
def spread_summary():
    """每檔、整股／零股：盤中平均價差（bps、格數）vs 回測假設"""
    reg = read(paths.OUTPUT_ANALYSIS / "spread_snapshot.csv", dtype={"code": str}).assign(market="整股")
    odd = read(paths.OUTPUT_ANALYSIS / "spread_odd.csv", dtype={"code": str}).assign(market="零股")
    df = pd.concat([reg, odd], ignore_index=True)
    df = df[~df["time"].isin(BAD_SPREAD_TIMES)]
    t = pd.to_datetime(df["time"])
    df = df[(t.dt.time >= pd.Timestamp("09:00").time()) & (t.dt.time <= pd.Timestamp("13:30").time())]   # 只留盤中
    g = df.groupby(["code", "market"])
    out = g.agg(n=("ticks", "size"), ticks_avg=("ticks", "mean"), ticks_max=("ticks", "max"),
                bps_avg=("spread_bps", "mean"), assumed_bps=("assumed_bps", "mean")).reset_index()
    return records(out), sorted(df["time"].str[:10].unique().tolist())


def shioaji_section():
    out = paths.HERE / "output"
    plan = read(out / "shadow_plan.csv", dtype={"code": str})
    orders = read(out / "shadow_orders.csv", dtype={"code": str})
    orders = orders[orders["code"].isin(plan.loc[plan["shares"] > 0, "code"])]    # 排除測試單
    orders = orders.sort_values(["date", "code"])
    orders["status"] = orders["status"].str.replace("OrderStatus.", "", regex=False)
    execution = read(out / "analysis" / "shadow_execution.csv", dtype={"code": str})
    spread, spread_days = spread_summary()
    return {
        "plan": records(plan[plan["shares"] > 0][["code", "target_weight", "price", "shares", "amount"]]),
        "orders": records(orders[["date", "code", "order_price", "quantity", "status",
                                  "deal_quantity", "avg_deal_price"]]),
        "execution": records(execution),
        "spread": spread,
        "spreadDays": spread_days,
    }


if __name__ == "__main__":
    print("跑 walk-forward（ML 觀點）取得淨值曲線，約需 1～2 分鐘…")
    run = wf.run(view_provider="ml")
    data = {
        "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "ml": ml_section(run),
        "backtest": backtest_section(run),
        "shioaji": shioaji_section(),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[檔案輸出] {OUT}（{OUT.stat().st_size / 1024:.0f} KB）")
