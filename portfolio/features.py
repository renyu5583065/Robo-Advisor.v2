"""
features.py
特徵工程：由 TEJ 還原價計算每檔、每天的特徵，8 檔疊成 panel（長表），給機器學習用。
原則：日期 t 的特徵只用到 t 當天（含）以前的價格，不偷看未來。
動能(momentum) = 今天的價格 ÷ N 個交易日前的價格 − 1  (回答模型這檔股票在過去N日內漲的有多兇)
"""
import pandas as pd
import paths
import numpy as np       

TRADING_DAYS = 252
MOMENTUM_WINDOWS = {"mom_1m": 21, "mom_3m": 63, "mom_6m": 126, "mom_12m": 252}
VOL_WINDOW = 63                                   # 波動度：一季
DD_WINDOW = 252                                   # 最大回撤：一年
MA_WINDOWS = {"ma_gap_50": 50, "ma_gap_200": 200}


def load_prices():
    """讀 TEJ 還原收盤價：列是日期、欄是 8 檔代號"""
    return pd.read_csv(paths.PRICE_FILE, index_col=0, parse_dates=True)


def momentum(prices, days):
    """過去 days 個交易日的報酬：P_t ÷ P_(t−days) − 1"""
    return prices / prices.shift(days) - 1   #將N天前的價格和今天做對齊


def volatility(prices, days=VOL_WINDOW):
    """過去 days 天日報酬的標準差，年化（× √252）"""
    returns = prices.pct_change()
    return returns.rolling(days).std() * np.sqrt(TRADING_DAYS)


def max_drawdown(prices, days=DD_WINDOW):
    """過去 days 天內的最大回撤：從期間內的高點跌到之後的低點，最多跌了幾 %（負數）"""
    def mdd(x):                                   # x：一段期間的價格（numpy 陣列）
        peak = np.maximum.accumulate(x)           # 到每一天為止的最高價
        return (x / peak - 1).min()               # 每天距離高點跌了多少，取最深的那次
    return prices.rolling(days).apply(mdd, raw=True)


def ma_gap(prices, days):
    """均線乖離：價格比 days 日移動平均高（正）或低（負）幾 %"""
    return prices / prices.rolling(days).mean() - 1


def build_panel(prices):
    """算出所有特徵，疊成長表：index 是 (date, asset)，每欄一個特徵；刪掉還湊不滿視窗的日子"""
    feats = {name: momentum(prices, d) for name, d in MOMENTUM_WINDOWS.items()}
    feats["vol_63"] = volatility(prices)
    feats["mdd_252"] = max_drawdown(prices)
    for name, d in MA_WINDOWS.items():
        feats[name] = ma_gap(prices, d)

    panel = pd.concat({name: f.stack() for name, f in feats.items()}, axis=1)
    panel.index.names = ["date", "asset"]
    return panel.dropna()


 #確認了特徵工程「時間軸對齊有沒有錯」且「數學公式沒寫錯」
if __name__ == "__main__":
    prices = load_prices()
    panel = build_panel(prices)
    print(panel.head(8).round(4))
    print(f"\n共 {len(panel)} 列（{panel.index.get_level_values('date').nunique()} 天 × "   #取出日期這一層，算有幾個不同的日期
            f"{panel.index.get_level_values('asset').nunique()} 檔），"   
            f"從 {panel.index[0][0].date()} 到 {panel.index[-1][0].date()}")   #panel.index[0]:結果會是一個 tuple：(Timestamp('2019-01-09 00:00:00'), '0050')
    out = paths.PROCESSED_DIR / "features_panel.csv"                          #第二個[0]取出tuple的日期
    panel.to_csv(out, encoding="utf-8-sig")
    print(f"[檔案輸出] {out}")