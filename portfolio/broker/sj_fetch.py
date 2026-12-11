"""
sj_fetch.py
用 Shioaji 抓歷史 K 棒（1 分 K），之後合成日 K 棒存成 CSV。
第 1 步：先抓一檔一個月，看資料長什麼樣子、用掉多少流量。
"""
import pandas as pd

from sj_login import login


def usage_mb(api):
    """回傳 (已用, 上限, 剩下) 流量，單位 MB"""
    u = api.usage()
    return u.bytes / 1e6, u.limit_bytes / 1e6, u.remaining_bytes / 1e6


def fetch_minutes(api, code, start, end):
    """抓一段期間（≤ 30 天）的 1 分 K，回傳 DataFrame，index 是時間"""
    contract = api.contracts.get(code) 
    kbars = api.kbars(contract=contract, start=start, end=end)
    df = pd.DataFrame({**kbars})
    df["ts"] = pd.to_datetime(df["ts"])          # 時間戳記轉成日期時間，不要 +8 小時
    return df.set_index("ts")


def to_daily(minutes):
    """1 分 K 合成日 K：開＝第一根開盤、高＝最高、低＝最低、收＝最後一根收盤、量與金額＝加總"""
    daily = minutes.resample("D").agg({   #resaple("D")以時間index一天分為一組(週末和假日也會被列出來)
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
        "Amount": "sum",
    })
    return daily.dropna(subset=["Close"])   # 假日沒有 K 棒，Close 是 NaN，要刪掉


if __name__ == "__main__":
    api = login()
    try:
        used, limit, left = usage_mb(api)
        print(f"流量：已用 {used:.1f} MB / 上限 {limit:.1f} MB，剩 {left:.1f} MB")

        df = fetch_minutes(api, "2330", "2024-01-02", "2024-01-31")
        print(df.head())
        print(df.tail())
        days = df.index.normalize().nunique()
        print(f"共 {len(df)} 根 1 分 K，{days} 個交易日，平均每天 {len(df) / days:.0f} 根")

        used2, _, _ = usage_mb(api)
        print(f"這次用掉 {used2-used:.2f} MB")
    finally:
        api.logout()
        print("已登出")