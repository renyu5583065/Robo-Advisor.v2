"""
sj_shadow_status.py
查影子交易委託的最新狀態（成交了多少、均價多少），寫入 output/shadow_orders.csv：
今天的列用最新狀態取代，前幾天的列保留（Shioaji 只查得到當天的委託）。
只留第 3 課下單清單裡的代號（排除 sj_api_test.py 的 2890 測試單）。不下單。
"""
import pandas as pd                                  # 表格處理

from sj_login import login                           # 登入（模擬環境）
from sj_shadow_order import trades_table, paths      # 第 4 課寫好的「委託 → 表格」

if __name__ == "__main__":
    plan = pd.read_csv(paths.HERE / "output" / "shadow_plan.csv", dtype={"code": str})
    api = login()
    try:
        table = trades_table(api, plan)              # 同步最新狀態 → 表格
    finally:
        api.logout()
        print("已登出")
    table = table[table["code"].isin(plan["code"])]  # 只留模型的單
    out = paths.HERE / "output" / "shadow_orders.csv"
    if out.exists() and not table.empty:             # 保留前幾天的紀錄
        old = pd.read_csv(out, dtype={"code": str, "order_id": str, "seqno": str})
        old = old[old["date"] != table["date"].iloc[0]]             # 拿掉今天的舊狀態
        table = pd.concat([old, table], ignore_index=True)
    print(table.drop(columns=["msg", "seqno"]).to_string(index=False))
    done = table["deal_quantity"].sum()
    print(f"\n成交 {done:,} / {table['quantity'].sum():,} 股；"
          f"全部成交 {(table['deal_quantity'] == table['quantity']).sum()} / {len(table)} 筆")
    table.to_csv(out, index=False, encoding="utf-8-sig")   # 前幾天 + 今天最新狀態
    print(f"[檔案輸出] {out}")
