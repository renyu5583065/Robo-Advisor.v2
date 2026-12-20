"""
compare.py

【功能說明】
網頁用：用「到最新一天為止」的全部資料，依投資人的風險分數產生目前的建議配置，並排比較 MPT 與 Black–Litterman（BL）。
歷史驗證（每年重新估計的 walk-forward 回測）由 walk_forward.py 提供（/api/walkforward），兩者用同一套估計方法。

做法（「同風險、換報酬」，與 walk_forward.estimate_at 相同，決策日 = 資料最後一天）：
1. 估計期：資料第一天 ~ 最後一天（擴張視窗），估計 μ_hist、Σ。
2. 目標波動度沿用網站 MPT 的定義（以歷史平均報酬 μ_hist 決定風險區間）：
       target = σ_MVP + 分數/100 × (σ_最大報酬 − σ_MVP)
3. 兩個模型用完全相同的最佳化與限制：
       max μᵀw   s.t.  √(wᵀΣw) ≤ target,  Σw = 1,  0 ≤ w ≤ 40%
   MPT 用 μ = μ_hist；BL 用 μ = 市場均衡 Π（+ 觀點，若 APPLY_VIEWS）。
4. 觀點：由 views.py 的產生器（REFERENCE_VIEWS = walk_forward.WEB_VIEWS，目前是 Ridge 的 ml 觀點）自動產生。
   12/20 起正式採用（APPLY_VIEWS = True）：網頁主推的 BL 是「均衡＋ML 觀點」；另外回傳只用均衡的 BL（blPrior）當對照。

執行方式：python portfolio/compare.py --score 55 [--json]
"""

import argparse
import json

import pandas as pd

import BL_Model as blm
import Risk_Based_Allocation as rba
import walk_forward as wf

REFERENCE_VIEWS = wf.WEB_VIEWS  # 觀點產生器（views.py）；和 walk-forward 網頁版用同一個（目前 ml）
APPLY_VIEWS = True             # True：BL 採用觀點（12/20 起，ML 觀點在回測驗證勝過只用均衡）；False：BL 只用市場均衡 Π


def holdings(weights):
    rows = [
        {"code": a, "name": rba.ASSET_NAME.get(a, a), "assetClass": rba.ASSET_CLASS.get(a, "其他"),
         "weight": float(w)}
        for a, w in weights.items() if w > 0
    ]
    return sorted(rows, key=lambda h: -h["weight"])


def model_result(weights, mu, cov):
    ret, risk, sharpe = rba.stats(weights.values, mu, cov)
    return {"holdings": holdings(weights), "weights": {a: float(w) for a, w in weights.items()},
            "expectedReturn": ret, "volatility": risk, "sharpe": sharpe}


def compare_for_web(score):
    prices = blm.load_prices()
    as_of = prices.index[-1]
    plan = wf.estimate_at(prices, as_of, score, REFERENCE_VIEWS)
    cov, assets = plan["cov"], list(plan["cov"].index)
    exp = plan["expected"]
    mu_hist, mu_prior, mu_views = exp["μ_hist"], exp["Π (prior)"], exp["μ_BL"]
    views_name = f"BL ({REFERENCE_VIEWS} views)"
    bl_name, mu_bl = (views_name, mu_views) if APPLY_VIEWS else ("BL (prior only)", mu_prior)

    # 每個觀點：市場均衡隱含的值、採用觀點後的後驗值（相對觀點為兩資產差距）
    def implied(v, mu):
        a = v["assets"]
        return float(mu[a[0]] if v["type"] == "absolute" else mu[a[0]] - mu[a[1]])

    views = [{
        "label": v["label"], "type": v["type"], "assets": v["assets"], "q": v["q"],
        "confidence": v["confidence"], "reason": v["reason"], "diagnostics": v.get("diagnostics", {}),
        "prior": implied(v, mu_prior), "posterior": implied(v, mu_views),
    } for v in plan["views"]]

    return {
        "score": score,
        "asOf": str(as_of.date()),
        "targetVolatility": plan["target"],
        "stockCap": rba.STOCK_CAP,
        "etfCap": rba.ETF_CAP,
        "estimationPeriod": [str(plan["estStart"].date()), str(as_of.date())],
        "estimationDays": plan["days"],
        "viewProvider": REFERENCE_VIEWS,
        "viewsApplied": APPLY_VIEWS,
        "assets": [
            {"code": a, "name": rba.ASSET_NAME.get(a, a), "assetClass": rba.ASSET_CLASS.get(a, "其他"),
             "historicalReturn": float(mu_hist[a]), "equilibriumReturn": float(mu_prior[a]),
             "blReturn": float(mu_bl[a]), "viewsReturn": float(mu_views[a]),
             "benchmarkWeight": float(plan["w_mkt"][a])}
            for a in assets
        ],
        "views": views,
        "mpt": model_result(plan["weights"]["MPT"], mu_hist, cov),
        "bl": model_result(plan["weights"][bl_name], mu_bl, cov),
        "blPrior": model_result(plan["weights"]["BL (prior only)"], mu_prior, cov),   # 只用均衡的 BL（對照組）
    }


def main():
    parser = argparse.ArgumentParser(description="用最新資料產生建議配置：MPT vs BL")
    parser.add_argument("--score", type=float, required=True, help="風險分數 0–100")
    parser.add_argument("--json", action="store_true", help="輸出 JSON（網頁用）")
    args = parser.parse_args()
    if not 0 <= args.score <= 100:
        parser.error("--score 必須介於 0 到 100")

    result = compare_for_web(args.score)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return

    print(f"風險分數 {args.score:g} → 目標波動度 {result['targetVolatility']:.2%}"
          f"（資料截至 {result['asOf']}；估計期 {result['estimationPeriod'][0]} ~ {result['estimationPeriod'][1]}，"
          f"{result['estimationDays']} 天）\n")
    bl_label = "BL（採用觀點）" if result["viewsApplied"] else "BL（只用均衡）"
    rows = {"MPT": result["mpt"]["weights"], bl_label: result["bl"]["weights"]}
    if result["viewsApplied"]:
        rows["BL（只用均衡，對照）"] = result["blPrior"]["weights"]
    print(pd.DataFrame(rows).map(lambda x: f"{x:.1%}").to_string())
    print()
    for key, name in (("mpt", "MPT"), ("bl", bl_label)):
        r = result[key]
        print(f"{name}：預期報酬 {r['expectedReturn']:.2%}  波動 {r['volatility']:.2%}  夏普 {r['sharpe']:.2f}")
    print(f"\n觀點產生器 {result['viewProvider']}（{'已採用' if result['viewsApplied'] else '未採用，僅供參考'}）：")
    for v in result["views"]:
        print(f"  - {v['label']}（信心 {v['confidence']:.0%}）：{v['reason']}")
    print("\n歷史驗證請執行 python portfolio/walk_forward.py")


if __name__ == "__main__":
    main()
