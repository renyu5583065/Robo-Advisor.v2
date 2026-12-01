"""
BL_Backtest.py

【功能說明】
樣本外回測：比較 1/N、策略基準、MVO、Black–Litterman 的實際績效。
1. 以 BL_Model.py 在估計期（2018-01 ~ 2024-12）建立的目標權重作為各策略配置（站在 2024 年底決策）。
2. 回測期 2025-01 ~ 資料最後一日（目前 2026-11-30），每日依實際價格漂移權重，於每季第一個交易日再平衡回目標權重。
3. 交易成本（costs.py）：建倉與每次再平衡都扣手續費、證交稅、半個買賣價差，
   同時輸出費前（gross）與費後（net）績效，並做「成本加倍」敏感度分析。
4. 績效指標：累積報酬、年化報酬（幾何）、年化波動、夏普值、最大回撤、平均每次再平衡換手率（單邊）。
5. 檢驗觀點：回測期各資產實際報酬，以及 3 個觀點事後是否成立。

執行方式：python portfolio/BL_Backtest.py [--show]
"""

import argparse

import matplotlib
import numpy as np
import pandas as pd

import BL_Model as blm
import costs
import Risk_Based_Allocation as rba

import paths

OUT = paths.OUTPUT_BL
TRADING_DAYS = rba.TRADING_DAYS
RISK_FREE = rba.RISK_FREE


def strategies(model):
    """整理所有待比較策略的目標權重"""
    assets = model["assets"]
    out = {"Equal Weight (1/N)": pd.Series(1 / len(assets), index=assets),
           "Benchmark": model["w_mkt"]}
    for t in rba.RISK_TYPES:
        out[f"MVO {t['label']}"] = model["mvo"][t["key"]]
        out[f"BL {t['label']}"] = model["bl_alloc"][t["key"]]
    return out


def rebalance_flags(index):
    """每季第一個交易日（回測首日除外）標記為再平衡日"""
    q = index.to_period("Q")
    flags = pd.Series(q != np.roll(q, 1), index=index)
    flags.iloc[0] = False
    return flags


def backtest(test_returns, target, prices=None, cost_multiplier=0.0):
    """
    依日報酬模擬投資組合淨值：
    - 每日持有權重隨資產漲跌漂移
    - 再平衡日開盤前把權重調回 target，並記錄換手率（單邊）Σ|Δw| / 2
    - cost_multiplier > 0 時扣交易成本（costs.py）：回測首日建倉、每次再平衡都要付成本，
      成本以前一日收盤價決定升降單位；cost_multiplier = 0 為費前（不扣成本）
    回傳 (淨值序列, 統計)；統計含平均換手率與成本明細（元）
    """
    assets = list(test_returns.columns)
    target = target.reindex(assets).values
    flags = rebalance_flags(test_returns.index).values
    with_cost = cost_multiplier > 0
    if with_cost:
        if prices is None:
            raise ValueError("扣成本需要價格資料 prices")
        # 決策價：前一個交易日收盤價（回測首日的前一天即估計期最後一天）
        decision_prices = prices[assets].shift(1).loc[test_returns.index].values

    stats = {"turnover": 0.0, "rebalances": 0,
             "costs": {"initial": 0.0, "rebalance": 0.0, "fee": 0.0, "tax": 0.0, "spread": 0.0, "total": 0.0}}

    def pay(trade_weights, i, bucket):
        """依交易權重扣成本，回傳成本占淨值比例"""
        amounts = trade_weights * value * costs.CAPITAL
        c = costs.trade_cost(amounts, decision_prices[i], assets, cost_multiplier)
        for k in ("fee", "tax", "spread", "total"):
            stats["costs"][k] += c[k]
        stats["costs"][bucket] += c["total"]
        return c["total"] / costs.CAPITAL

    w = target.copy()
    nav, turnovers = [], []
    value = 1.0
    if with_cost:
        value -= pay(target, 0, "initial")              # 建倉：從現金買進目標權重
    for i, r in enumerate(test_returns.values):
        if flags[i]:
            turnovers.append(np.abs(target - w).sum() / 2)
            if with_cost:
                value -= pay(target - w, i, "rebalance")
            w = target.copy()
        port_r = float(w @ r)
        value *= 1 + port_r
        nav.append(value)
        w = w * (1 + r) / (1 + port_r)   # 收盤後權重漂移
    stats["turnover"] = float(np.mean(turnovers)) if turnovers else 0.0
    stats["rebalances"] = len(turnovers)
    return pd.Series(nav, index=test_returns.index), stats


def metrics(nav, turnover):
    daily = nav.pct_change().fillna(nav.iloc[0] - 1)
    years = len(nav) / TRADING_DAYS
    ann_ret = nav.iloc[-1] ** (1 / years) - 1
    ann_vol = daily.std() * np.sqrt(TRADING_DAYS)
    drawdown = nav / nav.cummax().clip(lower=1.0) - 1   # 以初始淨值 1 為起點
    return {
        "Cumulative Return": nav.iloc[-1] - 1,
        "Annualized Return": ann_ret,
        "Annualized Volatility": ann_vol,
        "Sharpe Ratio": (ann_ret - RISK_FREE) / ann_vol,
        "Max Drawdown": drawdown.min(),
        "Avg Turnover / Rebalance (one-way)": turnover,
    }


def realized_views(test_prices):
    """回測期資產實際年化報酬（幾何），並檢查各觀點事後是否成立"""
    years = (len(test_prices) - 1) / TRADING_DAYS
    realized = (test_prices.iloc[-1] / test_prices.iloc[0]) ** (1 / years) - 1
    rows = []
    for v in blm.VIEWS:
        a = v["assets"]
        actual = realized[a[0]] if v["type"] == "absolute" else realized[a[0]] - realized[a[1]]
        hit = actual >= v["q"] if v["type"] == "absolute" else actual > 0
        rows.append({"View": v["label"], "Confidence": v["confidence"], "Q": v["q"],
                     "Realized": actual, "Direction Correct": bool(hit)})
    return realized, pd.DataFrame(rows).set_index("View")


def plot_nav(path, navs):
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(17, 5.5), sharey=True)
    for ax, t in zip(axes, rba.RISK_TYPES):
        for name, style in (("Equal Weight (1/N)", dict(color="#9ca3af", linestyle=":")),
                            ("Benchmark", dict(color="#6b7280", linestyle="--")),
                            (f"MVO {t['label']}", dict(color="#c97c13")),
                            (f"BL {t['label']}", dict(color="#1d2e5c"))):
            ax.plot(navs[name].index, navs[name].values, linewidth=1.8, label=name.replace(f" {t['label']}", ""), **style)
        ax.axhline(1, color="black", linewidth=0.6)
        ax.set_title(t["label"], fontsize=13, fontweight="bold")
        ax.spines["right"].set_visible(False)
        ax.spines["top"].set_visible(False)
        ax.tick_params(axis="x", rotation=30)
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("Portfolio Value (start = 1)")
    axes[0].legend(loc="upper left")
    fig.suptitle("Out-of-Sample Backtest after Costs (quarterly rebalance): MVO vs. Black-Litterman", fontsize=15, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path, dpi=300)
    plt.close(fig)


def plot_drawdown(path, navs):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(11, 5))
    for name, color in (("Benchmark", "#6b7280"), ("MVO Moderate", "#c97c13"), ("BL Moderate", "#1d2e5c")):
        dd = navs[name] / navs[name].cummax().clip(lower=1.0) - 1
        ax.plot(dd.index, dd * 100, color=color, linewidth=1.6, label=name)
    ax.set_ylabel("Drawdown (%)")
    ax.set_title("Drawdown after Costs: Moderate Portfolios", fontsize=14, fontweight="bold")
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)
    ax.grid(alpha=0.3)
    ax.legend(loc="lower left")
    fig.tight_layout()
    fig.savefig(path, dpi=300)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="MVO vs Black-Litterman 樣本外回測")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if not args.show:
        matplotlib.use("Agg")
    pd.set_option("display.width", 200)

    model = blm.build_model()
    prices = model["prices"]
    # 回測期價格含估計期最後一天作為基期，第一筆報酬即為 2025 年首個交易日
    test_prices = prices.loc[prices.index[len(model["est"]) - 1]:]
    test_returns = test_prices.pct_change().dropna()
    print(f"回測期：{test_returns.index[0].date()} ~ {test_returns.index[-1].date()}（{len(test_returns)} 個交易日），"
          f"每季再平衡 {int(rebalance_flags(test_returns.index).sum())} 次")

    navs, rows = {}, {}
    for name, w in strategies(model).items():
        gross, g = backtest(test_returns, w)
        net, n = backtest(test_returns, w, prices, cost_multiplier=1.0)
        net2, _ = backtest(test_returns, w, prices, cost_multiplier=2.0)
        navs[name] = net
        navs[f"{name} (gross)"] = gross
        row = {f"Gross {k}": v for k, v in metrics(gross, g["turnover"]).items()}
        row.update({f"Net {k}": v for k, v in metrics(net, n["turnover"]).items() if "Turnover" not in k})
        row["Net Annualized Return (2x cost)"] = metrics(net2, 0)["Annualized Return"]
        row["Total Cost (NTD)"] = n["costs"]["total"]
        row["Initial Cost (NTD)"] = n["costs"]["initial"]
        row["Rebalance Cost (NTD)"] = n["costs"]["rebalance"]
        rows[name] = row
    perf = pd.DataFrame(rows).T
    print(f"\n=== 樣本外績效（初始資金 {costs.CAPITAL:,} 元；手續費 {costs.FEE_RATE:.4%} × 折扣 {costs.FEE_DISCOUNT}、"
          f"最低 {costs.MIN_FEE} 元；證交稅依標的；價差 {costs.SPREAD_TICKS} 個升降單位）===")
    print(perf.round(4).to_string())

    realized, view_check = realized_views(test_prices)
    print("\n=== 回測期資產實際年化報酬 ===")
    print(realized.round(4).to_string())
    print("\n=== 觀點事後檢驗 ===")
    print(view_check.round(4).to_string())

    perf.to_csv(OUT / "bl_backtest_performance.csv", encoding="utf-8-sig")
    pd.DataFrame(navs).to_csv(OUT / "bl_backtest_nav.csv", encoding="utf-8-sig")
    view_check.to_csv(OUT / "bl_view_check.csv", encoding="utf-8-sig")
    plot_nav(OUT / "bl_backtest_nav.png", navs)
    plot_drawdown(OUT / "bl_backtest_drawdown.png", navs)
    print("\n[檔案輸出] bl_backtest_performance.csv、bl_backtest_nav.csv、bl_view_check.csv、"
          "bl_backtest_nav.png、bl_backtest_drawdown.png")

    if args.show:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == "__main__":
    main()
