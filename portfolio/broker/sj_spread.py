"""
sj_spread.py
12/15 第 1 課：用 Shioaji 快照抓 8 檔的「最佳買價／最佳賣價」，算買賣價差（bps），
和 costs.py 假設的價差（1 個升降單位）比較，看回測的成本假設是太樂觀還是太保守。
輸出：output/analysis/spread_snapshot.csv（每跑一次就加幾列，盤中多跑幾次可以比較不同時間）
"""
import sys                                           # 改 Python 找模組的路徑
from datetime import datetime                        # 記錄這次抓報價的時間
from pathlib import Path                             # 處理資料夾路徑

import pandas as pd                                  # 表格處理

from sj_login import login                           # 重複使用寫好的登入程式
from sj_snapshot import CODES, get_contracts         # 8 檔代號、代號 → 合約

sys.path.append(str(Path(__file__).resolve().parents[1]))   # 往上一層（portfolio/），才找得到 costs.py、paths.py
import costs                                         # 回測用的成本假設：升降單位、稅別
import paths                                         # 輸出資料夾


def spread_row(code, bid, ask):
    """一檔的價差計算：回傳一個字典（之後變成表格的一列）"""
    # ---- 填空 1：中價 = 買價和賣價的平均 ----
    mid = (bid + ask) /2

    # ---- 填空 2：實際價差（bps）= (賣價 − 買價) ÷ 中價 × 10000 ----
    # bps = 萬分之一；10 bps = 0.1%
    spread_bps = (ask - bid) / mid * 10000

    # ---- 填空 3：costs.py 假設的價差（bps）----
    # 提示：costs.half_spread_rate(code, 價格) 回傳「半個」價差占股價的比例，完整價差要 × 2，再換成 bps
    assumed_bps = costs.half_spread_rate(code, mid) *2 * 10000

    tick = costs.tick_size(mid, costs.asset_type(code))   # 這個價位的升降單位（元）
    return {
        "code": code,
        "bid": bid,
        "ask": ask,
        "mid": mid,
        "ticks": round((ask - bid) / tick, 2),       # 價差是幾個升降單位（1 = 已經是最小可能價差）
        "spread_bps": spread_bps,
        "assumed_bps": assumed_bps,
        # ---- 填空 4：實際 ÷ 假設（> 1 代表回測低估了成本）----
        "ratio": spread_bps / assumed_bps,
    }


def measure(api):
    """抓 8 檔快照，回傳價差表"""
    contracts = get_contracts(api, CODES)            # 8 檔的合約物件
    snaps = api.snapshots(contracts)                 # 一次查 8 檔快照（1 次請求）
    rows = []
    for s in snaps:
        if s.buy_price <= 0 or s.sell_price <= 0:    # 沒有買價或賣價（例如漲跌停、還沒開盤）就跳過
            print(f"{s.code}：沒有完整的買賣價，跳過")
            continue
        rows.append(spread_row(s.code, s.buy_price, s.sell_price))
    table = pd.DataFrame(rows)
    table.insert(0, "time", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))   # 第一欄放抓取時間
    return table


if __name__ == "__main__":
    api = login()
    try:
        table = measure(api)
    finally:
        api.logout()                                 # 不管成功或出錯都要登出
        print("已登出")

    print(table.round(2).to_string(index=False))
    print(f"\n平均實際價差 {table['spread_bps'].mean():.1f} bps，平均假設 {table['assumed_bps'].mean():.1f} bps")

    out = paths.OUTPUT_ANALYSIS / "spread_snapshot.csv"
    first = not out.exists()                         # 第一次跑才寫表頭
    table.to_csv(out, mode="a", header=first, index=False, encoding="utf-8-sig")   # mode="a"：接在檔案後面，不覆蓋
    print(f"[檔案輸出] {out}")
