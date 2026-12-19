"""
sj_odd_spread.py
12/15 第 2 課：盤中零股的五檔報價 → 零股價差（bps），和整股價差、costs.py 假設比較。
零股不能用 snapshots() 查，要「訂閱」即時五檔，交易所推一筆、我們收一筆。
只有盤中 09:00～13:30 才收得到資料。
輸出：output/analysis/spread_odd.csv（每跑一次就加幾列）
"""
import time                                          # time.sleep：等報價推過來
from datetime import datetime                        # 記錄抓報價的時間

import pandas as pd                                  # 表格處理
import shioaji as sj                                 # QuoteType 等常數

from sj_login import login                           # 登入
from sj_snapshot import CODES, get_contracts         # 8 檔代號、代號 → 合約
from sj_spread import spread_row, paths              # 第 1 課寫好的價差計算（直接重複使用）

WAIT_SECONDS = 70                                    # 訂閱後等幾秒收報價（零股是集合撮合，報價不是每秒都更新）

latest = {}                                          # 代號 → 最新一筆零股 (買價, 賣價, 買量, 賣量)；callback 會一直更新它


def on_bidask(bidask):
    """每收到一筆五檔報價，Shioaji 就會呼叫這個函式一次（在背景執行緒）"""
    # ---- 填空 1：整股的報價也會進到這裡，只留零股 ----
    # 提示：bidask.intraday_odd 是 True 代表零股；不是零股就直接 return（結束函式、不做事）
    if not bidask.intraday_odd:
        return

    # ---- 填空 2：把最佳一檔（第 0 個）的買價、賣價、買量、賣量存進 latest ----
    # 提示：bidask.bid_price 是 [買1, 買2, …]、bidask.ask_price 是 [賣1, 賣2, …]，價格是 Decimal，要用 float() 轉成小數
    #       量是 bidask.bid_volume[0]、bidask.ask_volume[0]（零股的單位是「股」）
    latest[bidask.code] = (float(bidask.bid_price[0]), float(bidask.ask_price[0]), bidask.bid_volume[0], bidask.ask_volume[0])


def collect(api, contracts):
    """訂閱 8 檔零股五檔 → 等 WAIT_SECONDS 秒 → 取消訂閱"""
    api.set_on_bidask_stk_v1_callback(on_bidask)     # 先註冊 callback 再訂閱，才不會漏掉第一筆
    for c in contracts:
        # ---- 填空 3：訂閱這一檔的「零股」五檔報價 ----
        # 提示：api.subscribe(合約, quote_type=sj.QuoteType.BidAsk, intraday_odd=___)
        api.subscribe(c, quote_type=sj.QuoteType.BidAsk, intraday_odd=True)
    for i in range(WAIT_SECONDS):                    # 每秒印一次進度
        time.sleep(1)
        print(f"\r等待零股報價… {i + 1}/{WAIT_SECONDS} 秒，已收到 {len(latest)}/{len(contracts)} 檔", end="")
    print()
    for c in contracts:
        api.unsubscribe(c, quote_type=sj.QuoteType.BidAsk, intraday_odd=True)   # 用完取消訂閱


def to_table():
    """latest → 價差表（沿用第 1 課的 spread_row）"""
    rows = []
    for code, (bid, ask, bid_vol, ask_vol) in latest.items():
        if bid <= 0 or ask <= 0:                     # 某一邊沒有掛單就跳過
            print(f"{code}：沒有完整的零股買賣價，跳過")
            continue
        # ---- 填空 4：用第 1 課的 spread_row 算價差，回傳的是字典 ----
        row = spread_row(code, bid, ask)
        row["bid_shares"] = bid_vol                  # 最佳買價上掛了幾股
        row["ask_shares"] = ask_vol                  # 最佳賣價上掛了幾股
        rows.append(row)
    table = pd.DataFrame(rows).sort_values("code")
    table.insert(0, "time", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    table.insert(1, "market", "odd")                 # 標明是零股（之後和整股表合併比較時用）
    return table


if __name__ == "__main__":
    api = login()
    try:
        collect(api, get_contracts(api, CODES))
    finally:
        api.logout()
        print("已登出")

    if not latest:
        print("一筆零股報價都沒收到：現在是盤中（09:00～13:30）嗎？")
    else:
        table = to_table()
        print(table.round(2).to_string(index=False))
        print(f"\n零股平均價差 {table['spread_bps'].mean():.1f} bps，平均假設 {table['assumed_bps'].mean():.1f} bps")
        out = paths.OUTPUT_ANALYSIS / "spread_odd.csv"
        table.to_csv(out, mode="a", header=not out.exists(), index=False, encoding="utf-8-sig")
        print(f"[檔案輸出] {out}")
