"""
sj_compare_tej.py
比對 Shioaji（原始價）和 TEJ（還原價）的日收盤價，看兩者的比例在除權息、分割時怎麼跳動。
結論用來說明：歷史資料為什麼用 TEJ 還原價，不用 Shioaji 原始價。
"""
import sys
from pathlib import Path

import pandas as pd

from sj_login import login
from sj_fetch import fetch_minutes, to_daily

sys.path.append(str(Path(__file__).resolve().parents[1]))   # parents[1]:往上一層資料夾 讓下一行找得到 portfolio/paths.py
import paths

# 比對的區間：每段 ≤ 30 天（Shioaji 單次上限）
CASES = [
    ("0050", "2025-06-01", "2025-06-29"),   # 0050 在 2025 年 6 月做 1 拆 4 分割
    ("2330", "2026-09-01", "2026-09-29"),   # 台積電每季配息，9 月中通常有除息
]


def compare(api, code, start, end, tej):
    """回傳一張表：Shioaji 收盤、TEJ 收盤、兩者比例、比例的日變化"""
    sj_close = to_daily(fetch_minutes(api, code, start, end))["Close"]
    sj_close.index = sj_close.index.normalize()          # 把時間歸零，只留日期，才能和 TEJ 對齊
    table = pd.DataFrame({
        "Shioaji(原始價)": sj_close,
        "TEJ(還原價)": tej[code],
    }).dropna()                                          # 只留兩邊都有資料的日子
    table["比例"] = table["Shioaji(原始價)"]/table[ "TEJ(還原價)"]
    table["比例變化"] = table["比例"].pct_change()    # 和前一天比，變了多少（百分比）
    return table


if __name__ == "__main__":
    tej = pd.read_csv(paths.PRICE_FILE, index_col=0, parse_dates=True)
    api = login()
    try:
        for code, start, end in CASES:
            table = compare(api, code, start, end, tej)
            print(f"\n=== {code}：{start} ~ {end} ===")
            print(table.round(4).to_string())
            jumps = table[table["比例變化"].abs() > 0.001]  # 比例變化超過 0.1% 的日子
            print(f"比例跳動的日子：{list(jumps.index.date)}")
            table.to_csv(paths.OUTPUT_ANALYSIS / f"sj_vs_tej_{code}.csv", encoding="utf-8-sig")
    finally:
        api.logout()
        print("已登出")