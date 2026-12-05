"""
BL_Backtest.py

【功能說明】
樣本外回測：比較 1/N、策略基準、MVO、Black–Litterman 的實際績效。
1. 以 BL_Model.py 在估計期（2018-01 ~ 2024-12）建立的目標權重作為各策略配置（站在 2024 年底決策）。
2. 回測期 2025-01 ~ 資料最後一日（目前 2026-11-30），每日依實際價格漂移權重，於每季第一個交易日再平衡回目標權重。
3. 交易成本（costs.py）：建倉與每次再平衡都扣手續費、證交稅、半個買賣價差，
   同時輸出費前（gross）與費後（net）績效，並做「成本加倍」敏感度分析。
4. 績效指標：累積報酬、年化報酬（幾何）、年化波動、夏普值、Sortino（MAR 1.7%）、最大回撤、Calmar；
   換手率分單邊／雙邊、每次平均／累計／年化。各指標的計算標準與前提假設見 METRIC_DEFS，
   輸出 bl_metric_definitions.csv；回測期短於一年時不年化（GIPS 原則）。
5. 交易紀錄：建倉與每次再平衡的逐檔買賣、權重、金額、估計股數與成本，輸出 bl_trade_log.csv。
6. 檢驗觀點：回測期各資產實際報酬，以及 3 個觀點事後是否成立。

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
MAR = rba.RISK_FREE                        # Sortino 的最低可接受報酬（年化，取無風險利率 1.7%）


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
    - target：固定目標權重（Series），或逐日目標權重（DataFrame，index 與 test_returns 相同；walk-forward 用）
    - 每日持有權重隨資產漲跌漂移
    - 再平衡日開盤前把權重調回 target；目標權重改變的那天（重新估計）也會調倉，並記錄單邊換手率 Σ|Δw| / 2（分母為再平衡當下的組合淨值；建倉不算）
    - cost_multiplier > 0 時扣交易成本（costs.py）：回測首日建倉、每次再平衡都要付成本，
      成本以前一日收盤價決定升降單位；cost_multiplier = 0 為費前（不扣成本）
    回傳 (淨值序列, 統計)；統計含：
      turnovers：每次再平衡的單邊換手率（list）
      rebalances：再平衡次數
      costs：成本明細（元）
      events：交易紀錄（扣成本時才有），每次建倉／再平衡／重新估計一筆，內含逐檔交易 trades
    """
    assets = list(test_returns.columns)
    dates = test_returns.index
    if isinstance(target, pd.DataFrame):
        targets = target.reindex(index=dates, columns=assets).values
    else:
        targets = np.tile(target.reindex(assets).values, (len(dates), 1))
    if np.isnan(targets).any():
        raise ValueError("目標權重有缺值")
    flags = rebalance_flags(dates).values
    with_cost = cost_multiplier > 0
    if with_cost:
        if prices is None:
            raise ValueError("扣成本需要價格資料 prices")
        # 決策價：前一個交易日收盤價（回測首日的前一天即估計期最後一天）
        decision_prices = prices[assets].shift(1).loc[dates].values

    stats = {"turnovers": [], "rebalances": 0, "events": [],
             "costs": {"initial": 0.0, "rebalance": 0.0, "fee": 0.0, "tax": 0.0, "spread": 0.0, "total": 0.0}}
    idx = {a: j for j, a in enumerate(assets)}

    def pay(before, i, kind, turnover):
        """從權重 before 調到當天目標權重：扣成本並寫入交易紀錄，回傳成本占初始資金比例"""
        target = targets[i]
        amounts = (target - before) * value * costs.CAPITAL
        items = costs.trade_cost_items(amounts, decision_prices[i], assets, cost_multiplier)
        total = sum(it["total"] for it in items)
        for k in ("fee", "tax", "spread", "total"):
            stats["costs"][k] += sum(it[k] for it in items)
        stats["costs"]["initial" if kind == "建倉" else "rebalance"] += total
        trades = [{
            "code": it["code"], "side": "買" if it["amount"] > 0 else "賣",
            "weightBefore": float(before[idx[it["code"]]]), "weightTarget": float(target[idx[it["code"]]]),
            "amount": abs(it["amount"]), "price": it["price"], "shares": abs(it["amount"]) / it["price"],
            "fee": it["fee"], "tax": it["tax"], "spread": it["spread"], "total": it["total"],
        } for it in items]
        stats["events"].append({
            "date": str(dates[i].date()), "type": kind, "turnover": turnover,
            "navBefore": value * costs.CAPITAL, "cost": total,
            "navAfter": value * costs.CAPITAL - total, "trades": trades,
        })
        return total / costs.CAPITAL

    w = targets[0].copy()
    nav = []
    value = 1.0
    if with_cost:
        value -= pay(np.zeros(len(assets)), 0, "建倉", None)   # 建倉：從現金買進目標權重
    for i, r in enumerate(test_returns.values):
        changed = i > 0 and not np.allclose(targets[i], targets[i - 1])
        if flags[i] or changed:
            target = targets[i]
            turnover = float(np.abs(target - w).sum() / 2)
            stats["turnovers"].append(turnover)
            if with_cost:
                value -= pay(w, i, "重新估計" if changed else "再平衡", turnover)
            w = target.copy()
        port_r = float(w @ r)
        value *= 1 + port_r
        nav.append(value)
        w = w * (1 + r) / (1 + port_r)   # 收盤後權重漂移
    stats["rebalances"] = len(stats["turnovers"])
    return pd.Series(nav, index=dates), stats


def daily_rate(annual):
    """年化報酬率換成日頻（複利）：(1 + 年率)^(1/252) − 1"""
    return (1 + annual) ** (1 / TRADING_DAYS) - 1


def metrics(nav, turnovers=()):
    """
    日頻淨值的績效指標（計算標準見 METRIC_DEFS）。
    回測期短於一年時不年化（GIPS 原則）：年化相關指標回傳 NaN。
    """
    daily = nav.pct_change().fillna(nav.iloc[0] - 1)    # 第一天相對初始淨值 1（含建倉成本）
    years = len(nav) / TRADING_DAYS
    ann_ret = nav.iloc[-1] ** (1 / years) - 1
    std = daily.std()
    ann_vol = std * np.sqrt(TRADING_DAYS)
    sharpe = (daily - daily_rate(RISK_FREE)).mean() / std * np.sqrt(TRADING_DAYS)
    below = np.minimum(daily - daily_rate(MAR), 0.0)      # 高於 MAR 的日子以 0 計入分母
    downside = np.sqrt((below ** 2).mean())
    sortino = (daily - daily_rate(MAR)).mean() / downside * np.sqrt(TRADING_DAYS)
    drawdown = nav / nav.cummax().clip(lower=1.0) - 1      # 以初始淨值 1 為起點
    mdd = drawdown.min()
    t = np.asarray(turnovers, float)
    one_way = float(t.sum())
    out = {
        "Cumulative Return": nav.iloc[-1] - 1,
        "Annualized Return": ann_ret,
        "Annualized Volatility": ann_vol,
        "Sharpe Ratio": sharpe,
        "Sortino Ratio": sortino,
        "Max Drawdown": mdd,
        "Calmar Ratio": ann_ret / abs(mdd) if mdd < 0 else np.nan,
        "Turnover One-way Avg / Rebalance": float(t.mean()) if len(t) else 0.0,
        "Turnover One-way Total": one_way,
        "Turnover Two-way Total": 2 * one_way,
        "Turnover One-way Annualized": one_way / years,
    }
    if years < 1:
        for k in ("Annualized Return", "Annualized Volatility", "Sharpe Ratio", "Sortino Ratio",
                  "Calmar Ratio", "Turnover One-way Annualized"):
            out[k] = np.nan
    return {k: float(v) for k, v in out.items()}


def metric_basis(test_returns):
    """所有指標共用的計算前提：資料頻率、期間、年化因子、無風險利率、MAR、初始資金、再平衡規則"""
    n = len(test_returns)
    return {
        "frequency": "日",
        "start": str(test_returns.index[0].date()),
        "end": str(test_returns.index[-1].date()),
        "days": n,
        "years": n / TRADING_DAYS,
        "annualizationFactor": TRADING_DAYS,
        "riskFree": RISK_FREE,
        "mar": MAR,
        "capital": costs.CAPITAL,
        "rebalances": int(rebalance_flags(test_returns.index).sum()),
        "rebalanceRule": "每季第一個交易日調回目標權重",
        "annualized": n / TRADING_DAYS >= 1,
    }


# 各指標的「計算標準與前提假設」（網頁與 CSV 共用）；key 對應 metrics() 的欄位
METRIC_DEFS = {
    "Cumulative Return": "期末淨值 ÷ 期初淨值 − 1；期初淨值為初始資金，建倉成本從第一天扣除",
    "Annualized Return": "幾何年化：(1 + 累積報酬)^(252 ÷ 交易日數) − 1",
    "Annualized Volatility": "日報酬標準差 × √252",
    "Sharpe Ratio": "日超額報酬的算術平均 ÷ 日報酬標準差 × √252；無風險利率 {rf}，換成日頻 (1 + rf)^(1/252) − 1",
    "Sortino Ratio": "日報酬超過 MAR 的平均 ÷ 下行偏差 × √252；MAR = {mar}（換成日頻）；下行偏差 = √平均(min(r − MAR, 0)²)，高於 MAR 的日子以 0 計入",
    "Max Drawdown": "日頻淨值相對歷史最高點（含期初）的最大跌幅",
    "Calmar Ratio": "年化報酬 ÷ |最大回撤|，同一期間、同為扣成本後；業界常用 36 個月，本回測期間較短",
    "Turnover One-way Avg / Rebalance": "單邊：Σ|目標權重 − 漂移後權重| ÷ 2，分母為再平衡當下的組合淨值，再對各次再平衡取平均；不含建倉",
    "Turnover One-way Total": "單邊：回測期各次再平衡的單邊換手率加總；不含建倉",
    "Turnover Two-way Total": "雙邊：買進加賣出 = Σ|Δw|，等於單邊 × 2；不含建倉",
    "Turnover One-way Annualized": "單邊累計 ÷ 回測年數（交易日數 ÷ 252）",
}


def metric_definitions(basis):
    """把無風險利率、MAR 填進 METRIC_DEFS 的說明文字"""
    return {k: v.format(rf=f"{basis['riskFree']:.2%}", mar=f"{basis['mar']:.2%}") for k, v in METRIC_DEFS.items()}


def trade_log_rows(name, events):
    """把 backtest() 的交易紀錄攤平成表格列（CSV 用）"""
    rows = []
    for e in events:
        for t in e["trades"]:
            rows.append({
                "策略": name, "日期": e["date"], "類型": e["type"], "標的": t["code"], "買賣": t["side"],
                "交易前權重": round(t["weightBefore"], 6), "目標權重": round(t["weightTarget"], 6),
                "交易金額(元)": round(t["amount"]), "決策價(前一日收盤、還原價)": t["price"],
                "估計股數": round(t["shares"], 2),
                "手續費(元)": round(t["fee"], 2), "證交稅(元)": round(t["tax"], 2),
                "價差成本(元)": round(t["spread"], 2), "成本合計(元)": round(t["total"], 2),
                "當次換手率(單邊)": None if e["turnover"] is None else round(e["turnover"], 6),
                "交易後淨值(元)": round(e["navAfter"]),
            })
    return rows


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

    basis = metric_basis(test_returns)
    navs, rows, trade_rows = {}, {}, []
    for name, w in strategies(model).items():
        gross, g = backtest(test_returns, w)
        net, n = backtest(test_returns, w, prices, cost_multiplier=1.0)
        net2, _ = backtest(test_returns, w, prices, cost_multiplier=2.0)
        navs[name] = net
        navs[f"{name} (gross)"] = gross
        row = {f"Gross {k}": v for k, v in metrics(gross, g["turnovers"]).items() if "Turnover" not in k}
        row.update({f"Net {k}": v for k, v in metrics(net, n["turnovers"]).items()})
        row["Net Annualized Return (2x cost)"] = metrics(net2)["Annualized Return"]
        row["Total Cost (NTD)"] = n["costs"]["total"]
        row["Initial Cost (NTD)"] = n["costs"]["initial"]
        row["Rebalance Cost (NTD)"] = n["costs"]["rebalance"]
        rows[name] = row
        trade_rows += trade_log_rows(name, n["events"])
    perf = pd.DataFrame(rows).T
    print(f"\n=== 樣本外績效（初始資金 {costs.CAPITAL:,} 元；手續費 {costs.FEE_RATE:.4%} × 折扣 {costs.FEE_DISCOUNT}、"
          f"最低 {costs.MIN_FEE} 元；證交稅依標的；價差 {costs.SPREAD_TICKS} 個升降單位）===")
    print(perf.round(4).to_string())

    defs = metric_definitions(basis)
    print(f"\n=== 指標的計算標準與前提假設（資料頻率：{basis['frequency']}；期間 {basis['start']} ~ {basis['end']}，"
          f"{basis['days']} 個交易日，約 {basis['years']:.2f} 年；年化因子 {basis['annualizationFactor']}；"
          f"無風險利率 {basis['riskFree']:.2%}；MAR {basis['mar']:.2%}；Net = 扣交易成本後）===")
    for k, v in defs.items():
        print(f"  {k}：{v}")
    if not basis["annualized"]:
        print("  ※ 回測期短於一年，年化指標不顯示（GIPS 原則）")
    period = f"{basis['start']} ~ {basis['end']}（{basis['days']} 個交易日）"
    definitions = pd.DataFrame(
        [{"指標": k, "計算標準與前提假設": v, "資料頻率": basis["frequency"], "期間": period} for k, v in defs.items()]
    ).set_index("指標")

    trade_log = pd.DataFrame(trade_rows)
    print(f"\n=== 交易紀錄（扣成本、成本 1 倍）：{len(trade_log)} 筆，前 10 筆 ===")
    print(trade_log.head(10).to_string(index=False))

    realized, view_check = realized_views(test_prices)
    print("\n=== 回測期資產實際年化報酬 ===")
    print(realized.round(4).to_string())
    print("\n=== 觀點事後檢驗 ===")
    print(view_check.round(4).to_string())

    perf.to_csv(OUT / "bl_backtest_performance.csv", encoding="utf-8-sig")
    pd.DataFrame(navs).to_csv(OUT / "bl_backtest_nav.csv", encoding="utf-8-sig")
    view_check.to_csv(OUT / "bl_view_check.csv", encoding="utf-8-sig")
    definitions.to_csv(OUT / "bl_metric_definitions.csv", encoding="utf-8-sig")
    trade_log.to_csv(OUT / "bl_trade_log.csv", index=False, encoding="utf-8-sig")
    plot_nav(OUT / "bl_backtest_nav.png", navs)
    plot_drawdown(OUT / "bl_backtest_drawdown.png", navs)
    print("\n[檔案輸出] bl_backtest_performance.csv、bl_backtest_nav.csv、bl_view_check.csv、"
          "bl_metric_definitions.csv、bl_trade_log.csv、bl_backtest_nav.png、bl_backtest_drawdown.png")

    if args.show:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == "__main__":
    main()
