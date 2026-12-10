"""
rebalance_compare.py

【功能說明】
比較不同再平衡規則（12/08 計畫）：日曆式、門檻式（絕對／相對）、混合式，各自有無「不交易區間」。
對 MPT、BL（只用均衡）、BL（動能觀點）三個模型，用同一套 walk-forward 決策（每年底重新估計）跑回測，
比較交易次數、成本、偏離程度與扣成本後績效。

規則的定義與參數（ABS_BAND、REL_BAND、NO_TRADE_DELTA、NO_TRADE_HORIZON）在 walk_forward.py。

執行方式：python portfolio/rebalance_compare.py [--score 55]
輸出：output/walkforward/wf_rebalance_compare.csv
"""

import argparse

import numpy as np
import pandas as pd

import walk_forward as wf

RULE_LABELS = {
    "calendar": "日曆式（每季）",
    "threshold-abs": f"門檻式（±{wf.ABS_BAND:.0%} 百分點）",
    "threshold-rel": f"門檻式（相對 ±{wf.REL_BAND:.0%}）",
    "hybrid": f"混合式（每季檢查，超過 ±{wf.ABS_BAND:.0%} 才調）",
}
MODELS = ["MPT", "BL (prior only)", "BL (momentum views)"]


def compare(score=55):
    """回傳比較表（DataFrame），每列是「模型 × 規則 × 有無不交易區間」"""
    base = wf.run(score)                       # 決策（每年的目標權重）只算一次，各規則共用
    plans, test_returns, prices = base["plans"], base["testReturns"], base["prices"]
    opens = wf.blm.load_opens()
    covs = wf.cov_schedule(test_returns.index, plans)
    years = len(test_returns) / wf.TRADING_DAYS

    rows = []
    for model in MODELS:
        schedule = wf.target_schedule(test_returns.index, plans, model)
        for rule, label in RULE_LABELS.items():
            for no_trade in (False, True):
                nav, st = wf.backtest(test_returns, schedule, prices, opens, cost_multiplier=1.0,
                                      rule=rule, covs=covs if no_trade else None)
                m = wf.metrics(nav, st["turnovers"])
                kinds = pd.Series([e["type"] for e in st["events"]])
                rows.append({
                    "模型": model,
                    "再平衡規則": label,
                    "不交易區間": "有" if no_trade else "無",
                    "交易次數(不含建倉)": st["rebalances"],
                    "其中再平衡": int((kinds == "再平衡").sum()),
                    "其中重新估計": int((kinds == "重新估計").sum()),
                    "不交易區間擋下": st["skipped"],
                    "買賣筆數": sum(len(e["trades"]) for e in st["events"]),
                    "成本合計(元)": round(st["costs"]["total"]),
                    "再平衡成本(元)": round(st["costs"]["rebalance"]),
                    "平均偏離": np.mean(st["drift"]),
                    "最大偏離": np.max(st["drift"]),
                    "年化單邊換手率": sum(st["turnovers"]) / years,
                    "扣成本年化報酬": m["Annualized Return"],
                    "年化波動": m["Annualized Volatility"],
                    "夏普": m["Sharpe Ratio"],
                    "最大回撤": m["Max Drawdown"],
                })
    return pd.DataFrame(rows), test_returns


def main():
    parser = argparse.ArgumentParser(description="比較再平衡規則")
    parser.add_argument("--score", type=float, default=55, help="風險分數 0–100")
    args = parser.parse_args()

    table, test_returns = compare(args.score)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    print(f"再平衡規則比較：風險分數 {args.score:g}，回測 {test_returns.index[0].date()} ~ "
          f"{test_returns.index[-1].date()}（{len(test_returns)} 個交易日），扣 1 倍成本")
    print(f"不交易區間：δ = {wf.NO_TRADE_DELTA}，好處計算期間 {wf.NO_TRADE_HORIZON} 年；"
          "偏離 = Σ|實際權重 − 目標權重| / 2（每天收盤）\n")
    show = table.copy()
    for c in ("平均偏離", "最大偏離", "年化單邊換手率", "扣成本年化報酬", "年化波動", "最大回撤"):
        show[c] = show[c].map(lambda x: f"{x:.2%}")
    show["夏普"] = show["夏普"].map(lambda x: f"{x:.3f}")
    for model, part in show.groupby("模型", sort=False):
        print(f"=== {model} ===")
        print(part.drop(columns="模型").to_string(index=False))
        print()
    out = wf.OUT / "wf_rebalance_compare.csv"
    table.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[檔案輸出] {out.relative_to(wf.OUT.parent.parent)}")


if __name__ == "__main__":
    main()
