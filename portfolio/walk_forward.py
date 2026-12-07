"""
walk_forward.py

【功能說明】
Walk-forward（滾動式）樣本外回測：MPT vs Black–Litterman，逐年重新估計、逐年產生觀點。

1. 決策日：每年最後一個交易日（第一個為 FIRST_DECISION 那年年底）。當天收盤後只用「到當天為止」的資料：
   - 擴張視窗（expanding window）：估計期一律從資料第一天開始，到決策日為止，估計 μ_hist、Σ
   - 風險預算沿用網站 MPT 定義：target = σ_MVP + 分數/100 × (σ_最大報酬 − σ_MVP)
   - MPT：μ = μ_hist；BL：μ = 均衡報酬 Π + 觀點（views.py 產生器，信心決定 Ω）
2. 持有：決策日的下一個交易日起持有一年，期間每季第一個交易日再平衡回目標權重；
   下一個決策日之後換成新權重（記為「重新估計」）。最後一段持有到資料最後一天。
3. 交易成本、績效指標、交易紀錄都沿用 BL_Backtest.py（costs.py）。
4. 避免前視偏誤：估計與觀點只用決策日以前的資料；觀點校準樣本的標籤期間也必須在決策日以前結束（purging，見 views.py）；
   決策用當天收盤價，下一個交易日才開始承擔報酬，估計期與持有期不重疊。

比較策略：1/N、策略基準、MPT、BL（只用均衡 Π，不加觀點）、BL（觀點產生器，預設 momentum）。

執行方式：python portfolio/walk_forward.py [--score 55] [--views momentum] [--first 2021] [--json]
  --json：輸出網頁用 JSON（/api/walkforward），不寫檔、不畫圖
"""

import argparse
import json

import matplotlib
import numpy as np
import pandas as pd

import BL_Backtest as blb
import BL_Model as blm
import costs
import Risk_Based_Allocation as rba
import paths
import views as vw

OUT = paths.OUTPUT_WF
FIRST_DECISION = 2021      # 第一個決策日所在年份（估計期 2018-01 ~ 2021-12，回測 2022 起）
RISK_FREE = blm.RISK_FREE


def decision_dates(prices, first_year):
    """每年最後一個交易日；之後還有資料的年份才需要決策"""
    last = prices.index[-1]
    dates = []
    for y in range(first_year, last.year + 1):
        d = prices.loc[str(y)].index[-1]
        if d < last:
            dates.append(d)
    return dates


def estimate_at(prices, as_of, score, view_provider):
    """站在決策日 as_of：估計輸入、求各策略目標權重，並記錄觀點"""
    est = prices.loc[:as_of]
    mu_hist, cov = blm.estimate_inputs(est)
    assets = list(mu_hist.index)
    w_mkt = blm.benchmark_weights(assets)

    w_min = rba.min_variance(mu_hist, cov)
    risk_lo = rba.stats(w_min, mu_hist, cov)[1]
    risk_hi = rba.stats(rba.max_return(mu_hist), mu_hist, cov)[1]
    target = risk_lo + score / 100 * (risk_hi - risk_lo)

    pi = blm.implied_returns(cov.values, w_mkt.values)
    views = vw.generate(view_provider, as_of, prices)
    mu_bl = blm.run_bl(cov.values, w_mkt.values, views, assets)["mu_bl"] if views else pi
    mu_prior = pd.Series(pi + RISK_FREE, index=assets)
    mu_views = pd.Series(mu_bl + RISK_FREE, index=assets)
    cons = rba.class_constraints(assets, score)
    opt = lambda mu: pd.Series(rba.max_return_given_risk(mu, cov, target, start=w_min, extra_cons=cons), index=assets)
    weights = {
        "Equal Weight (1/N)": pd.Series(1 / len(assets), index=assets),
        "Benchmark": w_mkt,
        "MPT": opt(mu_hist),
        "BL (prior only)": opt(mu_prior),
        f"BL ({view_provider} views)": opt(mu_views),
    }
    expected = pd.DataFrame({"μ_hist": mu_hist, "Π (prior)": mu_prior, "μ_BL": mu_views})
    return {"as_of": as_of, "estStart": est.index[0], "days": len(est), "target": target,
            "weights": weights, "expected": expected, "views": views,
            "cov": cov, "w_mkt": w_mkt, "pi": pi, "w_min": w_min}


def target_schedule(test_index, plans, name):
    """逐日目標權重：決策日之後的交易日用該決策日的權重"""
    rows = []
    for k, plan in enumerate(plans):
        end = plans[k + 1]["as_of"] if k + 1 < len(plans) else test_index[-1]
        mask = (test_index > plan["as_of"]) & (test_index <= end)
        rows.append(pd.DataFrame([plan["weights"][name].values] * mask.sum(),
                                 index=test_index[mask], columns=plan["weights"][name].index))
    return pd.concat(rows)


def period_stats(nav, plans):
    """每一個持有期（約一年）的報酬、波動、最大回撤"""
    out = {}
    prev = 1.0
    for k, plan in enumerate(plans):
        end = plans[k + 1]["as_of"] if k + 1 < len(plans) else nav.index[-1]
        seg = nav[(nav.index > plan["as_of"]) & (nav.index <= end)]
        daily = seg.pct_change().fillna(seg.iloc[0] / prev - 1)
        peak = seg.cummax().clip(lower=prev)
        label = f"{seg.index[0].date()} ~ {seg.index[-1].date()}"
        out[label] = {"Return": seg.iloc[-1] / prev - 1,
                      "Volatility": daily.std() * np.sqrt(blb.TRADING_DAYS),
                      "Max Drawdown": (seg / peak - 1).min()}
        prev = seg.iloc[-1]
    return out


def view_outcomes(plans, prices):
    """事後檢驗：每個觀點在持有期的實際報酬差（期間報酬，非年化）與方向是否正確"""
    rows = []
    for k, plan in enumerate(plans):
        end = plans[k + 1]["as_of"] if k + 1 < len(plans) else prices.index[-1]
        ret = prices.loc[end] / prices.loc[plan["as_of"]] - 1
        for v in plan["views"]:
            a = v["assets"]
            actual = ret[a[0]] if v["type"] == "absolute" else ret[a[0]] - ret[a[1]]
            row = {"Decision Date": str(plan["as_of"].date()), "Holding Until": str(end.date()),
                   "View": v["label"], "Q": v["q"], "Confidence": v["confidence"], "Realized": actual,
                   "Direction Correct": bool(actual > 0 if v["type"] == "relative" else actual >= v["q"]),
                   "Reason": v["reason"]}
            row.update({f"diag_{k2}": x for k2, x in v.get("diagnostics", {}).items()})
            rows.append(row)
    return pd.DataFrame(rows)


def plot_nav(path, navs, plans):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 5.5))
    styles = {"Equal Weight (1/N)": dict(color="#9ca3af", linestyle=":"),
              "Benchmark": dict(color="#6b7280", linestyle="--"),
              "MPT": dict(color="#91203e"),
              "BL (prior only)": dict(color="#1f7f8a", linestyle="--")}
    for name, nav in navs.items():
        ax.plot(nav.index, (nav - 1) * 100, linewidth=1.8, label=name,
                **styles.get(name, dict(color="#1d2e5c")))
    for plan in plans[1:]:
        ax.axvline(plan["as_of"], color="black", linewidth=0.6, alpha=0.4)
    ax.axhline(0, color="black", linewidth=0.6)
    ax.set_ylabel("Cumulative Return after Costs (%)")
    ax.set_title("Walk-forward Backtest (yearly re-estimation, quarterly rebalance)", fontsize=14, fontweight="bold")
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)
    ax.grid(alpha=0.3)
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def run(score=55, view_provider="momentum", first_year=FIRST_DECISION, prices=None):
    """執行 walk-forward；回傳各策略淨值、統計與每個決策日的計畫（供網頁或其他腳本使用）"""
    if prices is None:
        prices = blm.load_prices()
    plans = [estimate_at(prices, d, score, view_provider) for d in decision_dates(prices, first_year)]
    test_returns = prices.loc[plans[0]["as_of"]:].pct_change().dropna()
    results = {}
    for name in plans[0]["weights"]:
        schedule = target_schedule(test_returns.index, plans, name)
        gross, g = blb.backtest(test_returns, schedule)
        net, n = blb.backtest(test_returns, schedule, prices, cost_multiplier=1.0)
        net2, _ = blb.backtest(test_returns, schedule, prices, cost_multiplier=2.0)
        results[name] = {"gross": gross, "net": net, "grossStats": g, "netStats": n,
                         "net2AnnualizedReturn": blb.metrics(net2)["Annualized Return"]}
    return {"prices": prices, "plans": plans, "testReturns": test_returns, "results": results}


# 網頁用格式化工具（compare.py 也會用到）
# metrics() 欄位 → API 欄位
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
    """交易紀錄：每次建倉／再平衡／重新估計一筆，金額四捨五入到元、成本到角"""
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


# 網頁顯示的策略：API 欄位 → 策略名稱（BL 觀點策略名稱依產生器而定）
WEB_STRATEGIES = (("mpt", "MPT"), ("blPrior", "BL (prior only)"), ("blViews", None), ("benchmark", "Benchmark"))


def web_result(wf, score, view_provider):
    """整理成網頁用 JSON：整段指標（含淨值）、逐年績效、各決策日的權重與觀點事後檢驗"""
    plans, test_returns, results, prices = wf["plans"], wf["testReturns"], wf["results"], wf["prices"]
    names = {key: name or f"BL ({view_provider} views)" for key, name in WEB_STRATEGIES}
    basis = blb.metric_basis(test_returns)
    basis["rebalanceRule"] = "每年底重新估計（擴張視窗），每季第一個交易日調回目標權重"

    strategies = {}
    for key, name in names.items():
        r = results[name]
        periods = period_stats(r["net"], plans)
        strategies[key] = {
            "name": name,
            "metrics": backtest_summary(r["net"], r["netStats"]["turnovers"]),   # 扣成本後，含 nav
            "grossAnnualizedReturn": clean(blb.metrics(r["gross"])["Annualized Return"]),
            "netAnnualizedReturn2x": clean(r["net2AnnualizedReturn"]),
            "costTotal": r["netStats"]["costs"]["total"],
            "costs": {**{k: v for k, v in r["netStats"]["costs"].items()},
                      "shareOfCapital": r["netStats"]["costs"]["total"] / costs.CAPITAL,
                      "rebalances": r["netStats"]["rebalances"]},
            "trades": trade_log(r["netStats"]["events"]),
            "periods": [{"label": label, "start": label.split(" ~ ")[0], "end": label.split(" ~ ")[1],
                         "return": v["Return"], "volatility": v["Volatility"], "maxDrawdown": v["Max Drawdown"]}
                        for label, v in periods.items()],
        }

    outcomes = view_outcomes(plans, prices)
    decisions = []
    for k, p in enumerate(plans):
        as_of = str(p["as_of"].date())
        rows = outcomes[outcomes["Decision Date"] == as_of] if len(outcomes) else outcomes
        decisions.append({
            "asOf": as_of,
            "estimationPeriod": [str(p["estStart"].date()), as_of],
            "estimationDays": p["days"],
            "holdingPeriod": strategies["mpt"]["periods"][k]["label"],
            "targetVolatility": p["target"],
            "weights": {key: {a: float(w) for a, w in p["weights"][name].items()} for key, name in names.items()
                        if key != "benchmark"},
            "views": [{
                "label": v["label"], "type": v["type"], "assets": v["assets"], "q": v["q"],
                "confidence": v["confidence"], "reason": v["reason"],
                "realized": float(row["Realized"]), "correct": bool(row["Direction Correct"]),
            } for v, (_, row) in zip(p["views"], rows.iterrows())],
        })

    return {
        "score": score,
        "viewProvider": view_provider,
        "backtestPeriod": [basis["start"], basis["end"]],
        "backtestDates": [str(d.date()) for d in test_returns.index],
        "metricBasis": basis,
        "metricDefinitions": {METRIC_KEYS[k]: v for k, v in blb.metric_definitions(basis).items()},
        "costAssumptions": costs.assumptions(list(prices.columns)),
        "strategies": strategies,
        "decisions": decisions,
    }


def main():
    parser = argparse.ArgumentParser(description="Walk-forward 回測：MPT vs Black–Litterman")
    parser.add_argument("--score", type=float, default=55, help="風險分數 0–100（決定目標波動度）")
    parser.add_argument("--views", default="momentum", choices=list(vw.PROVIDERS), help="BL 觀點產生器")
    parser.add_argument("--first", type=int, default=FIRST_DECISION, help="第一個決策日所在年份")
    parser.add_argument("--json", action="store_true", help="輸出網頁用 JSON（不寫檔、不畫圖）")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.score <= 100:
        parser.error("--score 必須介於 0 到 100")
    if args.json:
        print(json.dumps(web_result(run(args.score, args.views, args.first), args.score, args.views), ensure_ascii=False))
        return
    if not args.show:
        matplotlib.use("Agg")
    pd.set_option("display.width", 220)

    wf = run(args.score, args.views, args.first)
    plans, test_returns, results, prices = wf["plans"], wf["testReturns"], wf["results"], wf["prices"]

    print(f"Walk-forward：風險分數 {args.score:g}，觀點產生器 {args.views}，"
          f"回測 {test_returns.index[0].date()} ~ {test_returns.index[-1].date()}（{len(test_returns)} 個交易日）")
    print("\n=== 決策日（每年底重新估計；擴張視窗）===")
    for p in plans:
        print(f"  {p['as_of'].date()}：估計期 {p['estStart'].date()} ~ {p['as_of'].date()}（{p['days']} 天），"
              f"目標波動 {p['target']:.2%}，觀點 {len(p['views'])} 個")
        for v in p["views"]:
            print(f"      - {v['label']}（信心 {v['confidence']:.0%}）：{v['reason']}")

    # 1. 整段績效（扣成本後）
    perf = {}
    for name, r in results.items():
        row = {f"Gross {k}": v for k, v in blb.metrics(r["gross"], r["grossStats"]["turnovers"]).items()
               if k in ("Annualized Return", "Sharpe Ratio")}
        row.update({f"Net {k}": v for k, v in blb.metrics(r["net"], r["netStats"]["turnovers"]).items()})
        row["Net Annualized Return (2x cost)"] = r["net2AnnualizedReturn"]
        row["Total Cost (NTD)"] = r["netStats"]["costs"]["total"]
        perf[name] = row
    perf = pd.DataFrame(perf).T
    print("\n=== 整段績效（Net = 扣交易成本後）===")
    print(perf.T.round(4).to_string())

    # 2. 逐年績效
    yearly = pd.concat({name: pd.DataFrame(period_stats(r["net"], plans)).T for name, r in results.items()},
                       names=["Strategy", "Holding Period"])
    ret_table = yearly["Return"].unstack(0)
    print("\n=== 各持有期報酬（扣成本後）===")
    print(ret_table.map(lambda x: f"{x:.1%}").to_string())
    bl_name = f"BL ({args.views} views)"
    wins = (ret_table[bl_name] > ret_table["MPT"]).sum()
    print(f"\n{bl_name} 勝過 MPT 的持有期：{wins} / {len(ret_table)}")

    # 3. 每個決策日的權重與預期報酬
    weights = pd.concat({str(p["as_of"].date()): pd.DataFrame(p["weights"]).T for p in plans},
                        names=["Decision Date", "Strategy"])
    expected = pd.concat({str(p["as_of"].date()): p["expected"] for p in plans}, names=["Decision Date", "Asset"])
    print("\n=== 各決策日的目標權重（MPT / BL）===")
    print(weights.loc[(slice(None), ["MPT", bl_name]), :].map(lambda x: f"{x:.0%}").to_string())

    # 4. 觀點事後檢驗、指標定義、交易紀錄
    outcomes = view_outcomes(plans, prices)
    if len(outcomes):
        print("\n=== 觀點事後檢驗（持有期間報酬差）===")
        print(outcomes[["Decision Date", "View", "Q", "Confidence", "Realized", "Direction Correct"]]
              .round(3).to_string(index=False))
    basis = blb.metric_basis(test_returns)
    basis["rebalanceRule"] = "每年底重新估計（擴張視窗），每季第一個交易日調回目標權重"
    defs = blb.metric_definitions(basis)
    period = f"{basis['start']} ~ {basis['end']}（{basis['days']} 個交易日）"
    definitions = pd.DataFrame([{"指標": k, "計算標準與前提假設": v, "資料頻率": basis["frequency"], "期間": period}
                                for k, v in defs.items()]).set_index("指標")
    trade_log = pd.DataFrame([row for name, r in results.items()
                              for row in blb.trade_log_rows(name, r["netStats"]["events"])])

    perf.to_csv(OUT / "wf_performance.csv", encoding="utf-8-sig")
    yearly.to_csv(OUT / "wf_yearly.csv", encoding="utf-8-sig")
    weights.to_csv(OUT / "wf_weights.csv", encoding="utf-8-sig")
    expected.to_csv(OUT / "wf_expected_returns.csv", encoding="utf-8-sig")
    outcomes.to_csv(OUT / "wf_views.csv", index=False, encoding="utf-8-sig")
    definitions.to_csv(OUT / "wf_metric_definitions.csv", encoding="utf-8-sig")
    trade_log.to_csv(OUT / "wf_trade_log.csv", index=False, encoding="utf-8-sig")
    navs = {name: r["net"] for name, r in results.items()}
    pd.DataFrame(navs).to_csv(OUT / "wf_nav.csv", encoding="utf-8-sig")
    plot_nav(OUT / "wf_nav.png", navs, plans)
    print("\n[檔案輸出] output/walkforward/：wf_performance.csv、wf_yearly.csv、wf_weights.csv、wf_expected_returns.csv、"
          "wf_views.csv、wf_metric_definitions.csv、wf_trade_log.csv、wf_nav.csv、wf_nav.png")

    if args.show:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == "__main__":
    main()
