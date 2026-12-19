"""
sj_shadow_order.py
12/15～12/16 第 4 課：照第 3 課的下單清單（output/shadow_plan.csv），在「模擬帳號」送出盤中零股委託，
收委託／成交回報，存成 output/shadow_orders.csv。
  - 價格：用最新一次零股報價的「賣價」掛限價單（買得到的價格），沒有零股報價就用整股賣價
  - 送出前會列出每一筆，必須輸入 YES 才會下單
  - 只有盤中 09:00～13:30 能下盤中零股
"""
import time                                          # 等回報
from datetime import datetime                        # 記錄時間

import pandas as pd                                  # 表格處理
import shioaji as sj                                 # 下單用的常數

from sj_login import login                           # 登入（simulation=True，模擬環境）
from sj_spread import paths                          # 輸出資料夾

WAIT_SECONDS = 90                                    # 下單後等幾秒收回報（零股集合撮合，需要一點時間）
events = []                                          # callback 收到的每一筆委託／成交回報


def latest_asks():
    """最新一次的零股賣價（沒有就用整股賣價）：代號 → 價格"""
    def last_rows(name):
        df = pd.read_csv(paths.OUTPUT_ANALYSIS / name, dtype={"code": str})
        return df[df["time"] == df["time"].max()].set_index("code")
    asks = last_rows("spread_snapshot.csv")["ask"]   # 整股賣價（備用）
    try:
        odd = last_rows("spread_odd.csv")
        asks = odd["ask"].combine_first(asks)        # 有零股報價就用零股的
        print(f"零股報價時間：{odd['time'].iloc[0]}")
    except FileNotFoundError:
        print("沒有零股報價，改用整股賣價")
    return asks


def on_order(stat, msg):
    """委託／成交回報：Shioaji 在背景呼叫，原樣記下來"""
    events.append({"time": datetime.now().strftime("%H:%M:%S"), "type": str(stat), "msg": str(msg)})
    print(f"\n[回報] {stat}")


def trades_table(api, plan):
    """查所有委託的最新狀態 → 影子交易紀錄表"""
    api.update_status(api.stock_account)             # 向伺服器同步一次最新狀態
    decision = plan.set_index("code")["price"]       # 決策時價格（第 3 課的中價），12/16 算實施差額用
    rows = []
    for t in api.list_trades():
        deals = list(t.status.deals)                 # 成交明細（可能分好幾筆成交）
        filled = sum(d.quantity for d in deals)
        avg = sum(d.price * d.quantity for d in deals) / filled if filled else None   # 成交均價
        rows.append({"date": datetime.now().strftime("%Y-%m-%d"), "code": t.contract.code,
                     "action": str(t.order.action), "order_price": float(t.order.price),
                     "quantity": t.order.quantity, "status": str(t.status.status),
                     "deal_quantity": filled, "avg_deal_price": avg,
                     "decision_price": decision.get(t.contract.code),
                     "order_id": t.order.id, "seqno": t.order.seqno,
                     "msg": getattr(t.status, "msg", "")})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    plan = pd.read_csv(paths.HERE / "output" / "shadow_plan.csv", dtype={"code": str})
    plan = plan[plan["shares"] > 0].copy()           # 只送要買的
    plan["limit"] = plan["code"].map(latest_asks())  # 每檔的限價
    plan["limit_amount"] = plan["shares"] * plan["limit"]
    print(plan[["code", "shares", "price", "limit", "limit_amount"]].to_string(index=False))
    print(f"合計 {plan['limit_amount'].sum():,.0f} 元，共 {len(plan)} 筆「盤中零股、限價、ROD、買進」（模擬帳號）")

    if input("確認每一筆的股數、方向、金額都合理後，輸入 YES 送出：").strip() != "YES":
        raise SystemExit("沒有送出任何委託")

    api = login()                                    # sj_login 固定 simulation=True
    try:
        api.set_order_callback(on_order)             # 先設回報，再下單
        for _, r in plan.iterrows():
            contract = api.contracts.get(r["code"])
            trade = api.place_order(contract, sj.StockOrder(
                price=float(r["limit"]),             # 限價 = 最新零股賣價
                quantity=int(r["shares"]),           # 股數（< 1000）
                action=sj.Action.Buy,                # 買進
                price_type=sj.StockPriceType.LMT,    # 限價單
                order_type=sj.OrderType.ROD,         # 當日有效
                order_lot=sj.StockOrderLot.IntradayOdd,   # 盤中零股
                account=api.stock_account,
            ))
            print(f"{r['code']} 買 {int(r['shares'])} 股 @ {r['limit']} → {trade.status.status}"
                  f"{'：' + trade.status.msg if getattr(trade.status, 'msg', '') else ''}")
        for i in range(WAIT_SECONDS):                # 等回報
            time.sleep(1)
            print(f"\r等待回報… {i + 1}/{WAIT_SECONDS} 秒，已收到 {len(events)} 筆", end="")
        print()
        table = trades_table(api, plan)
    finally:
        api.logout()
        print("已登出")

    print(table.drop(columns=["msg", "seqno"]).to_string(index=False))
    out = paths.HERE / "output" / "shadow_orders.csv"
    table.to_csv(out, mode="a", header=not out.exists(), index=False, encoding="utf-8-sig")   # 接在後面，之後補單也記
    pd.DataFrame(events).to_csv(paths.HERE / "output" / "shadow_events.csv", mode="a",
                                header=not (paths.HERE / "output" / "shadow_events.csv").exists(),
                                index=False, encoding="utf-8-sig")
    print(f"[檔案輸出] {out}、shadow_events.csv（原始回報）")
