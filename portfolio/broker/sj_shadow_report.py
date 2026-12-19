"""
sj_shadow_report.py
影子交易的執行分析（不用登入，只讀 CSV）：
  - 目標 vs 實際持倉：每檔目標股數、已成交股數、成交率、目標權重 vs 實際權重
  - 實施差額（implementation shortfall）拆成三塊，正數 = 成本（多付的錢）：
      延遲成本 = 成交股數 × (第一次下單時賣價 − 決策價) → 決策到下單之間市場漲跌
      補單成本 = 成交股數 × (成交那天下單時賣價 − 第一次下單時賣價) → 第一次沒買到、隔天補單多付的
      執行成本 = 成交股數 × (成交均價 − 下單當下賣價) → 真正的交易成本（價差、掛高的格數）
      機會成本 = 未成交股數 × (最後看到的賣價 − 決策價) → 沒買到、錯過的漲幅
  - 決策價 = shadow_plan.csv 的價格（TEJ 最後一天 2026-11-30 收盤）
輸入：output/shadow_plan.csv、output/shadow_orders.csv
輸出：output/analysis/shadow_execution.csv
"""
import pandas as pd                                  # 表格處理

from sj_spread import costs, paths                   # 升降單位、輸出資料夾

CAPITAL = 100_000                                    # 和 sj_shadow_plan.py 一樣的資金
# 每一天下單時，限價比「當下賣價」高幾格：12/16 掛在賣價、12/17、12/18 補單掛賣價 + 2 格
EXTRA_TICKS = {"2026-12-16": 0, "2026-12-17": 2, "2026-12-18": 2}


def arrival_price(row):
    """下單當下的賣價 = 限價往回扣掉掛高的格數"""
    n = EXTRA_TICKS.get(row["date"], 0)
    tick = costs.tick_size(row["order_price"], costs.asset_type(row["code"]))   # 這個價位一格多少
    return round(row["order_price"] - n * tick, 2)


def build():
    plan = pd.read_csv(paths.HERE / "output" / "shadow_plan.csv", dtype={"code": str})
    plan = plan[plan["shares"] > 0].set_index("code")                  # 只看要買的（2412 是 0 股）
    orders = pd.read_csv(paths.HERE / "output" / "shadow_orders.csv", dtype={"code": str})
    orders = orders[orders["code"].isin(plan.index)].copy()            # 排除測試單
    orders["arrival"] = orders.apply(arrival_price, axis=1)
    orders["deal_value"] = orders["deal_quantity"] * orders["avg_deal_price"].fillna(0)

    rows = []
    for code, p in plan.iterrows():
        o = orders[orders["code"] == code].sort_values("date")
        filled = int(o["deal_quantity"].sum())                         # 各天成交股數加總
        unfilled = int(p["shares"]) - filled
        f = o[o["deal_quantity"] > 0]                                  # 有成交的那幾筆
        avg_fill = f["deal_value"].sum() / filled if filled else float("nan")
        last_arrival = o["arrival"].iloc[-1]                           # 最後一次下單時的賣價
        first_arrival = o["arrival"].iloc[0]                           # 第一次下單（12/16）時的賣價
        delay = (f["deal_quantity"] * (first_arrival - p["price"])).sum()          # 決策 → 第一次下單
        missed = (f["deal_quantity"] * (f["arrival"] - first_arrival)).sum()       # 第一次沒買到、隔天補單多付的
        execution = (f["deal_quantity"] * (f["avg_deal_price"] - f["arrival"])).sum()
        opportunity = unfilled * (last_arrival - p["price"])
        rows.append({
            "code": code,
            "target_shares": int(p["shares"]), "filled_shares": filled,
            "fill_rate": filled / p["shares"],
            "fill_dates": "、".join(f["date"].str[5:]),                 # 哪天成交
            "decision_price": p["price"], "avg_fill_price": avg_fill,
            "target_weight": p["target_weight"],
            "actual_weight": f["deal_value"].sum() / CAPITAL,           # 用成交金額算
            "delay_cost": delay, "missed_fill_cost": missed, "execution_cost": execution, "opportunity_cost": opportunity,
        })
    t = pd.DataFrame(rows)
    t["weight_gap_pp"] = (t["actual_weight"] - t["target_weight"]) * 100
    t["shortfall"] = t[["delay_cost", "missed_fill_cost", "execution_cost", "opportunity_cost"]].sum(axis=1)
    return t


if __name__ == "__main__":
    t = build()
    out = paths.OUTPUT_ANALYSIS / "shadow_execution.csv"
    t.to_csv(out, index=False, encoding="utf-8-sig")

    show = t.copy()
    for c in ["fill_rate", "target_weight", "actual_weight"]:
        show[c] = (show[c] * 100).round(1)                             # 轉成 %
    print(show.round(2).to_string(index=False))

    paper = (t["target_shares"] * t["decision_price"]).sum()           # 紙上投組（決策價買齊）的金額
    print(f"\n成交 {t['filled_shares'].sum():,} / {t['target_shares'].sum():,} 股"
          f"（{t['filled_shares'].sum() / t['target_shares'].sum():.0%}），"
          f"實際投入 {t['actual_weight'].sum():.1%} 資金，紙上投組 {paper:,.0f} 元")
    for name in ["delay_cost", "missed_fill_cost", "execution_cost", "opportunity_cost", "shortfall"]:
        v = t[name].sum()
        print(f"{name:17s} {v:>9,.0f} 元  {v / paper * 1e4:>7.1f} bps")
    print(f"[檔案輸出] {out}")
