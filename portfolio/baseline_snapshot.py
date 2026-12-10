"""
baseline_snapshot.py

【功能說明】
引擎定版（2026-12-10：每季再平衡、不開不交易區間）後，存一份 walk-forward 基準，當作之後機器學習觀點的比較對象。
觀點產生器跑 none（BL 不加觀點）與 momentum（動能觀點）兩種，各策略扣成本後的績效存在同一個檔案。
之後 ML 觀點產生器做好，用同一個腳本加一個 --views 值，就能和這份基準直接比較。

執行方式：python portfolio/baseline_snapshot.py [--score 55]
輸出：output/walkforward/wf_baseline.csv
"""

import argparse

import pandas as pd

import walk_forward as wf

PROVIDERS = ["none", "momentum"]
KEEP = ["Annualized Return", "Annualized Volatility", "Sharpe Ratio", "Sortino Ratio",
        "Max Drawdown", "Calmar Ratio", "Turnover One-way Annualized"]


def snapshot(score=55, providers=PROVIDERS):
    rows = []
    test_returns = None                        # 回測期間（每個觀點產生器都一樣，取最後一次的）
    for provider in providers:
        result = wf.run(score, provider)
        test_returns = result["testReturns"]
        for name, r in result["results"].items():
            m = wf.metrics(r["net"], r["netStats"]["turnovers"])
            rows.append({"觀點產生器": provider, "策略": name,
                         **{k: m[k] for k in KEEP},
                         "Net Annualized Return (2x cost)": r["net2AnnualizedReturn"],
                         "Total Cost (NTD)": round(r["netStats"]["costs"]["total"]),
                         "Rebalances": r["netStats"]["rebalances"]})
    return pd.DataFrame(rows), test_returns


def main():
    parser = argparse.ArgumentParser(description="存 walk-forward 基準（none／momentum）")
    parser.add_argument("--score", type=float, default=55)
    args = parser.parse_args()
    table, tr = snapshot(args.score)
    pd.set_option("display.width", 250)
    print(f"Walk-forward 基準：風險分數 {args.score:g}，回測 {tr.index[0].date()} ~ {tr.index[-1].date()}，"
          f"再平衡 {wf.DEFAULT_RULE}、不交易區間 {'開' if wf.USE_NO_TRADE else '關'}，扣 1 倍成本\n")
    show = table.copy()
    for c in ("Annualized Return", "Annualized Volatility", "Max Drawdown", "Turnover One-way Annualized",
              "Net Annualized Return (2x cost)"):
        show[c] = show[c].map(lambda x: f"{x:.2%}")
    for c in ("Sharpe Ratio", "Sortino Ratio", "Calmar Ratio"):
        show[c] = show[c].map(lambda x: f"{x:.3f}")
    print(show.to_string(index=False))
    out = wf.OUT / "wf_baseline.csv"
    table.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"\n[檔案輸出] {out.relative_to(wf.OUT.parent.parent)}")


if __name__ == "__main__":
    main()
