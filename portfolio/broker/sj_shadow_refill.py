"""
sj_shadow_refill.py
補單：把前一次沒成交的股數，用「當下零股賣價 + 幾格」重新掛盤中零股限價 ROD 買單（模擬帳號）。
  - 剩餘股數 = output/shadow_orders.csv 裡「委託股數 − 成交股數」
  - 先訂閱這幾檔的零股五檔取得當下賣價（沒有零股報價就用整股快照的賣價）
  - 限價 = 賣價 + EXTRA_TICKS 個升降單位：比賣價高一點，下一次撮合幾乎一定成交（多付的錢就是「成交保證」的成本）
  - 送出前列出每一筆，必須輸入 YES 才會下單
決策價仍用第 3 課 shadow_plan.csv 的價格，所以實施差額會把「晚一天才買到」的價格變動也算進去。
"""
import time                                          # 等回報

import pandas as pd                                  # 表格處理
import shioaji as sj                                 # 下單用的常數

import sj_odd_spread as odd                          # 第 2 課：訂閱零股五檔（collect、latest）
from sj_login import login                           # 登入（simulation=True）
from sj_shadow_order import events, on_order, paths, trades_table   # 第 4 課：回報 callback、委託 → 表格
from sj_spread import costs                          # 升降單位

EXTRA_TICKS = 2                                      # 限價比賣價高幾格
odd.WAIT_SECONDS = 70                                # 訂閱零股報價等幾秒（零股集合撮合，報價一陣一陣更新）


def remaining():
    """還沒成交的股數：代號 → 股數（同一檔有多筆委託就加總）"""
    orders = pd.read_csv(paths.HERE / "output" / "shadow_orders.csv", dtype={"code": str})
    plan = pd.read_csv(paths.HERE / "output" / "shadow_plan.csv", dtype={"code": str}).set_index("code")
    done = orders.groupby("code")["deal_quantity"].sum()            # 各檔已成交股數（所有天加總）
    left = plan["shares"].sub(done, fill_value=0).astype(int)       # 目標股數 − 已成交
    return left[left > 0]


def current_asks(api, codes):
    """當下賣價：優先用零股五檔，沒有就用整股快照"""
    contracts = [api.contracts.get(c) for c in codes]
    odd.collect(api, contracts)                      # 訂閱 → 等 → 取消訂閱，結果在 odd.latest
    asks = {}
    snaps = {s.code: s for s in api.snapshots(contracts)}           # 備用：整股快照
    for c in codes:
        q = odd.latest.get(c)
        if q and q[1] > 0:                           # q = (買價, 賣價, 買量, 賣量)
            asks[c] = (q[1], "零股")
        else:
            asks[c] = (float(snaps[c].sell_price), "整股快照")
    return asks


if __name__ == "__main__":
    left = remaining()
    if left.empty:
        raise SystemExit("全部都成交了，不需要補單")
    print("要補的股數：", left.to_dict())

    api = login()                                    # sj_login 固定 simulation=True
    try:
        asks = current_asks(api, list(left.index))
        rows = []
        for code, shares in left.items():
            ask, src = asks[code]
            tick = costs.tick_size(ask, costs.asset_type(code))     # 這個價位一格多少
            limit = round(ask + EXTRA_TICKS * tick, 2)              # 賣價 + 幾格
            rows.append({"code": code, "shares": int(shares), "ask": ask, "source": src,
                         "limit": limit, "amount": shares * limit})
        todo = pd.DataFrame(rows)
        print(todo.to_string(index=False))
        print(f"合計 {todo['amount'].sum():,.0f} 元，共 {len(todo)} 筆「盤中零股、限價、ROD、買進」（模擬帳號）")

        if input("確認每一筆的股數、方向、金額都合理後，輸入 YES 送出：").strip() != "YES":
            raise SystemExit("沒有送出任何委託")

        api.set_order_callback(on_order)             # 先設回報，再下單
        for _, r in todo.iterrows():
            trade = api.place_order(api.contracts.get(r["code"]), sj.StockOrder(
                price=float(r["limit"]),             # 限價 = 賣價 + 幾格
                quantity=int(r["shares"]),           # 剩餘股數
                action=sj.Action.Buy,
                price_type=sj.StockPriceType.LMT,
                order_type=sj.OrderType.ROD,
                order_lot=sj.StockOrderLot.IntradayOdd,
                account=api.stock_account,
            ))
            print(f"{r['code']} 買 {r['shares']} 股 @ {r['limit']} → {trade.status.status}"
                  f"{'：' + trade.status.msg if getattr(trade.status, 'msg', '') else ''}")
        for i in range(90):                          # 等回報
            time.sleep(1)
            print(f"\r等待回報… {i + 1}/90 秒，已收到 {len(events)} 筆", end="")
        print()
        plan = pd.read_csv(paths.HERE / "output" / "shadow_plan.csv", dtype={"code": str})
        table = trades_table(api, plan)
    finally:
        api.logout()
        print("已登出")

    table = table[table["code"].isin(left.index)]    # 只看這次補單的代號（排除測試單）
    print(table.drop(columns=["msg", "seqno"]).to_string(index=False))
    print("\n之後再跑 sj_shadow_status.py 更新最終狀態（會保留前一天的紀錄）")
