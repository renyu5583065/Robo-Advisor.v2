"""
BL_Backtest.py

【功能說明】
樣本外回測：比較 1/N、策略基準、MVO、Black–Litterman 的實際績效。
1. 以 BL_Model.py 在估計期（2021-01 ~ 2024-12）建立的目標權重作為各策略配置（站在 2024 年底決策）。
2. 回測期 2025-01 起，每日依實際價格漂移權重，於每季第一個交易日再平衡回目標權重。
3. 績效指標：累積報酬、年化報酬（幾何）、年化波動、夏普值、最大回撤、平均每次再平衡換手率。
4. 檢驗觀點：回測期各資產實際報酬，以及 3 個觀點事後是否成立。

執行方式：python portfolio/BL_Backtest.py [--show]
"""

import argparse
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

import BL_Model as blm
import Risk_Based_Allocation as rba

HERE = Path(__file__).resolve().parent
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


def backtest(test_returns, target):
    """
    依日報酬模擬投資組合淨值：
    - 每日持有權重隨資產漲跌漂移
    - 再平衡日開盤前把權重調回 target，並記錄換手率 Σ|Δw| / 2
    """
    target = target.reindex(test_returns.columns).values
    flags = rebalance_flags(test_returns.index).values
    w = target.copy()
    nav, turnovers = [], []
    value = 1.0
    for i, r in enumerate(test_returns.values):
        if flags[i]:
            turnovers.append(np.abs(target - w).sum() / 2)
            w = target.copy()
        port_r = float(w @ r)
        value *= 1 + port_r
        nav.append(value)
        w = w * (1 + r) / (1 + port_r)   # 收盤後權重漂移
    return pd.Series(nav, index=test_returns.index), float(np.mean(turnovers)) if turnovers else 0.0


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
        "Avg Turnover / Rebalance": turnover,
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
    fig.suptitle("Out-of-Sample Backtest (quarterly rebalance): MVO vs. Black-Litterman", fontsize=15, fontweight="bold")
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
    ax.set_title("Drawdown: Moderate Portfolios", fontsize=14, fontweight="bold")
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
        nav, to = backtest(test_returns, w)
        navs[name] = nav
        rows[name] = metrics(nav, to)
    perf = pd.DataFrame(rows).T
    print("\n=== 樣本外績效 ===")
    print(perf.round(4).to_string())

    realized, view_check = realized_views(test_prices)
    print("\n=== 回測期資產實際年化報酬 ===")
    print(realized.round(4).to_string())
    print("\n=== 觀點事後檢驗 ===")
    print(view_check.round(4).to_string())

    perf.to_csv(HERE / "bl_backtest_performance.csv", encoding="utf-8-sig")
    pd.DataFrame(navs).to_csv(HERE / "bl_backtest_nav.csv", encoding="utf-8-sig")
    view_check.to_csv(HERE / "bl_view_check.csv", encoding="utf-8-sig")
    plot_nav(HERE / "bl_backtest_nav.png", navs)
    plot_drawdown(HERE / "bl_backtest_drawdown.png", navs)
    print("\n[檔案輸出] bl_backtest_performance.csv、bl_backtest_nav.csv、bl_view_check.csv、"
          "bl_backtest_nav.png、bl_backtest_drawdown.png")

    if args.show:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == "__main__":
    main()
