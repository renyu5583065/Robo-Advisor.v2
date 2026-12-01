"""
compare.py

【功能說明】
網頁用：同一位投資人、同一個風險預算下，比較 MPT 與 Black–Litterman（BL）的配置。

做法（「同風險、換報酬」）：
1. 估計期 2018-01 ~ 2024-12（與 BL_Model.py 相同，觀點也是站在 2024 年底）。
2. 目標波動度沿用網站 MPT 的定義（以歷史平均報酬 μ_hist 決定風險區間）：
       target = σ_MVP + 分數/100 × (σ_最大報酬 − σ_MVP)
3. 兩個模型用完全相同的最佳化與限制：
       max μᵀw   s.t.  √(wᵀΣw) ≤ target,  Σw = 1,  0 ≤ w ≤ 40%
   MPT 用 μ = μ_hist，BL 用 μ = μ_BL；差異只來自預期報酬。
4. 樣本外回測：2025-01 ~ 資料最後一日（目前 2026-11-30），以兩組權重每季再平衡（沿用 BL_Backtest.py）。
5. 交易成本（costs.py）：同時回傳費前與費後績效、成本明細，以及成本加倍後的年化報酬。
6. 績效指標含 Sortino、Calmar、單邊／雙邊換手率；附上各指標的計算標準與前提假設（metricBasis、
   metricDefinitions），以及每次建倉／再平衡的交易紀錄（trades）。

執行方式：python portfolio/compare.py --score 55 [--json]
"""

import argparse
import json

import numpy as np
import pandas as pd

import BL_Backtest as blb
import BL_Model as blm
import costs
import Risk_Based_Allocation as rba


def holdings(weights):
    rows = [
        {"code": a, "name": rba.ASSET_NAME.get(a, a), "assetClass": rba.ASSET_CLASS.get(a, "其他"),
         "weight": float(w)}
        for a, w in weights.items() if w > 0
    ]
    return sorted(rows, key=lambda h: -h["weight"])


# metrics() 欄位 → API 欄位（網頁用）
METRIC_KEYS = {
    "Cumulative Return": "cumulativeReturn",
    "Annualized Return": "annualizedReturn",
    "Annualized Volatility": "annualizedVolatility",
    "Sharpe Ratio": "sharpe",
    "Sortino Ratio": "sortino",
    "Max Drawdown": "maxDrawdown",
    "Calmar Ratio": "calmar",
    "Turnover One-way Avg / Rebalance": "turnoverOneWayAvg",
    "Turnover One-way Total": "turnoverOneWayTotal",
    "Turnover Two-way Total": "turnoverTwoWayTotal",
    "Turnover One-way Annualized": "turnoverOneWayAnnual",
}


def clean(x):
    """NaN（例如期間未滿一年不年化）轉成 JSON 的 null"""
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else x


def backtest_summary(nav, turnovers):
    m = blb.metrics(nav, turnovers)
    out = {api: clean(m[k]) for k, api in METRIC_KEYS.items()}
    out["nav"] = [round(float(x), 6) for x in nav.values]
    return out


def trade_log(events):
    """交易紀錄：每次建倉／再平衡一筆，金額四捨五入到元、成本到角"""
    r = lambda x, d=0: round(float(x), d)
    return [{
        "date": e["date"], "type": e["type"], "turnover": e["turnover"],
        "navBefore": r(e["navBefore"]), "cost": r(e["cost"], 2), "navAfter": r(e["navAfter"]),
        "trades": [{
            "code": t["code"], "side": t["side"],
            "weightBefore": r(t["weightBefore"], 6), "weightTarget": r(t["weightTarget"], 6),
            "amount": r(t["amount"]), "price": r(t["price"], 4), "shares": r(t["shares"], 2),
            "fee": r(t["fee"], 2), "tax": r(t["tax"], 2), "spread": r(t["spread"], 2), "total": r(t["total"], 2),
        } for t in e["trades"]],
    } for e in events]


def model_result(weights, mu, cov, test_returns, prices):
    ret, risk, sharpe = rba.stats(weights.values, mu, cov)
    gross, g = blb.backtest(test_returns, weights)
    net, n = blb.backtest(test_returns, weights, prices, cost_multiplier=1.0)
    net2, _ = blb.backtest(test_returns, weights, prices, cost_multiplier=2.0)
    c = n["costs"]
    return {
        "holdings": holdings(weights),
        "weights": {a: float(w) for a, w in weights.items()},
        "expectedReturn": ret,
        "volatility": risk,
        "sharpe": sharpe,
        "backtest": backtest_summary(gross, g["turnovers"]),      # 費前（不扣成本）
        "backtestNet": backtest_summary(net, n["turnovers"]),     # 費後（扣交易成本）
        "costs": {
            "total": c["total"], "initial": c["initial"], "rebalance": c["rebalance"],
            "fee": c["fee"], "tax": c["tax"], "spread": c["spread"],
            "shareOfCapital": c["total"] / costs.CAPITAL,
            "rebalances": n["rebalances"],
            "netAnnualizedReturn2x": clean(blb.metrics(net2)["Annualized Return"]),
        },
        "trades": trade_log(n["events"]),                         # 交易紀錄（扣成本、成本 1 倍）
    }


def compare_for_web(score):
    model = blm.build_model()
    prices, est, cov = model["prices"], model["est"], model["cov"]
    mu_hist, mu_bl = model["mu_hist"], model["mu_bl"]
    assets = model["assets"]

    # 風險預算：沿用 MPT 的定義，兩個模型共用同一個目標波動度
    w_min = rba.min_variance(mu_hist, cov)
    w_max = rba.max_return(mu_hist)
    risk_lo = rba.stats(w_min, mu_hist, cov)[1]
    risk_hi = rba.stats(w_max, mu_hist, cov)[1]
    target = risk_lo + score / 100 * (risk_hi - risk_lo)

    w_mpt = pd.Series(rba.max_return_given_risk(mu_hist, cov, target, start=w_min), index=assets)
    w_bl = pd.Series(rba.max_return_given_risk(mu_bl, cov, target, start=w_min), index=assets)

    # 回測期價格含估計期最後一天作為基期，第一筆報酬即為回測期首個交易日（與 BL_Backtest.py 相同）
    test = prices.loc[prices.index[len(est) - 1]:]
    test_returns = test.pct_change().dropna()
    basis = blb.metric_basis(test_returns)

    bl = model["bl"]
    views = [
        {"label": v["label"], "type": v["type"], "assets": v["assets"], "q": v["q"],
         "confidence": v["confidence"], "reason": v["reason"],
         "prior": float(p) + (blm.RISK_FREE if v["type"] == "absolute" else 0.0),
         "posterior": float(post) + (blm.RISK_FREE if v["type"] == "absolute" else 0.0)}
        for v, p, post in zip(blm.VIEWS, bl["P"] @ bl["pi"], bl["P"] @ bl["mu_bl"])
    ]

    return {
        "score": score,
        "targetVolatility": target,
        "maxWeight": rba.MAX_WEIGHT,
        "estimationPeriod": [str(est.index[0].date()), str(est.index[-1].date())],
        "backtestPeriod": [str(test_returns.index[0].date()), str(test_returns.index[-1].date())],
        "backtestDates": [str(d.date()) for d in test_returns.index],
        "assets": [
            {"code": a, "name": rba.ASSET_NAME.get(a, a), "assetClass": rba.ASSET_CLASS.get(a, "其他"),
             "historicalReturn": float(mu_hist[a]), "equilibriumReturn": float(model["pi"][a]),
             "blReturn": float(mu_bl[a]), "benchmarkWeight": float(model["w_mkt"][a])}
            for a in assets
        ],
        "views": views,
        "costAssumptions": costs.assumptions(assets),
        "metricBasis": basis,                                   # 指標共用前提：頻率、期間、年化因子、rf、MAR
        "metricDefinitions": {METRIC_KEYS[k]: v for k, v in blb.metric_definitions(basis).items()},
        "mpt": model_result(w_mpt, mu_hist, cov, test_returns, prices),
        "bl": model_result(w_bl, mu_bl, cov, test_returns, prices),
    }


def main():
    parser = argparse.ArgumentParser(description="同風險預算下比較 MPT 與 BL 配置")
    parser.add_argument("--score", type=float, required=True, help="風險分數 0–100")
    parser.add_argument("--json", action="store_true", help="輸出 JSON（網頁用）")
    args = parser.parse_args()
    if not 0 <= args.score <= 100:
        parser.error("--score 必須介於 0 到 100")

    result = compare_for_web(args.score)
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return

    print(f"風險分數 {args.score:.1f} → 目標波動度 {result['targetVolatility']:.2%}"
          f"（估計期 {result['estimationPeriod'][0]} ~ {result['estimationPeriod'][1]}）\n")
    rows = {name: result[key]["weights"] for key, name in (("mpt", "MPT"), ("bl", "BL"))}
    print(pd.DataFrame(rows).map(lambda x: f"{x:.1%}").to_string())
    print()
    for key, name in (("mpt", "MPT"), ("bl", "BL")):
        r, b, nb, c = result[key], result[key]["backtest"], result[key]["backtestNet"], result[key]["costs"]
        print(f"{name:>3}：預期報酬 {r['expectedReturn']:.2%}  波動 {r['volatility']:.2%}  夏普 {r['sharpe']:.2f}"
              f" ｜ 回測 {result['backtestPeriod'][0]}~：累積 {b['cumulativeReturn']:.1%}"
              f"  年化 費前 {b['annualizedReturn']:.2%} → 費後 {nb['annualizedReturn']:.2%}"
              f"（成本加倍 {c['netAnnualizedReturn2x']:.2%}）")
        print(f"     費後：夏普 {nb['sharpe']:.2f}  Sortino {nb['sortino']:.2f}  最大回撤 {nb['maxDrawdown']:.1%}"
              f"  Calmar {nb['calmar']:.2f}  換手率 單邊每次 {nb['turnoverOneWayAvg']:.1%}／單邊累計 "
              f"{nb['turnoverOneWayTotal']:.1%}／雙邊累計 {nb['turnoverTwoWayTotal']:.1%}／年化單邊 {nb['turnoverOneWayAnnual']:.1%}")
        print(f"     交易成本 {c['total']:,.0f} 元（建倉 {c['initial']:,.0f}、再平衡 {c['rebalance']:,.0f}；"
              f"手續費 {c['fee']:,.0f}、證交稅 {c['tax']:,.0f}、價差 {c['spread']:,.0f}），"
              f"占本金 {c['shareOfCapital']:.2%}；交易紀錄 {len(r['trades'])} 次、{sum(len(e['trades']) for e in r['trades'])} 筆")

if __name__ == "__main__":
    main()
