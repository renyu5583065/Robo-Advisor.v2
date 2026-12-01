"""
views.py

【功能說明】
Black–Litterman 觀點產生器（walk-forward 用）：站在決策日 as_of，只用「當時以前」的價格產生觀點 Q 與信心（不確定性）。
每個產生器都是同一個介面，之後加入機器學習模型時只要新增一個產生器並登記到 PROVIDERS：

    generate(as_of, prices) -> list[view]
        as_of  ：決策日（pd.Timestamp，當天收盤後決策、下一個交易日開始持有）
        prices ：到 as_of 為止的日收盤價（還原價），不得使用之後的資料
        view   ：{"type": "absolute" | "relative", "assets": [...], "q": 年化報酬（相對觀點為差距）,
                  "confidence": 0~1（Idzorek 信心，決定 Ω）, "label", "reason", "diagnostics": {...}}

目前提供：
1. none      ：不加觀點，BL 後驗 = 市場均衡報酬 Π（對照組）
2. momentum  ：規則式基準（之後 ML 產生器要能打敗它）
   - 特徵：12-1 動能 = 過去 12 個月報酬、跳過最近 1 個月（月底價格）
   - 觀點：動能排名第 k 名的資產，未來 12 個月報酬比倒數第 k 名高 q（k = 1..PAIRS）
   - q 與信心用「決策日以前」的歷史樣本校準：每個月底 t 都算一次同樣的訊號，
     看接下來 12 個月「第 k 名 − 倒數第 k 名」的實際報酬差
       q          = 歷史報酬差的平均（≤ 0 表示訊號過去無效，不下觀點）
       confidence = 2 × 命中率 − 1（命中率 50% = 沒有資訊 → 信心 0；上限 MAX_CONFIDENCE）
   - Purging：只用「標籤期間（t ~ t+12 個月）在決策日以前就結束」的樣本，避免未來資訊洩漏
"""

import numpy as np
import pandas as pd

LOOKBACK = 12          # 動能回看月數
SKIP = 1               # 跳過最近幾個月（避開短期反轉）
HORIZON = 12           # 觀點的預測期間（月），與每年重新估計一致
PAIRS = 2              # 產生幾組「強 vs 弱」相對觀點
MIN_SAMPLES = 12       # 校準樣本少於此數不下觀點
MAX_CONFIDENCE = 0.8   # 信心上限（避免少量樣本造成過度自信）


def month_end_prices(prices):
    """每月最後一個交易日的價格（index 為實際交易日）"""
    return prices.groupby(prices.index.to_period("M")).tail(1)


def momentum_signal(monthly, i):
    """第 i 個月底的 12-1 動能：P(i − SKIP) / P(i − LOOKBACK) − 1"""
    return monthly.iloc[i - SKIP] / monthly.iloc[i - LOOKBACK] - 1


def no_views(as_of, prices):
    return []


def momentum_views(as_of, prices):
    prices = prices.loc[:as_of]
    monthly = month_end_prices(prices)
    n = len(monthly)
    if n <= LOOKBACK:
        return []

    # 歷史樣本：月底 t 的訊號，對應 t → t+HORIZON 的實際報酬；t+HORIZON 必須 ≤ 決策日（purging）
    spreads = {k: [] for k in range(PAIRS)}
    for i in range(LOOKBACK, n - HORIZON):
        rank = momentum_signal(monthly, i).sort_values(ascending=False).index
        fwd = monthly.iloc[i + HORIZON] / monthly.iloc[i] - 1
        for k in range(PAIRS):
            spreads[k].append(fwd[rank[k]] - fwd[rank[-1 - k]])

    signal = momentum_signal(monthly, n - 1).sort_values(ascending=False)
    views = []
    for k in range(PAIRS):
        s = np.array(spreads[k])
        if len(s) < MIN_SAMPLES:
            continue
        hit = float((s > 0).mean())
        q = float(s.mean())
        conf = float(np.clip(2 * hit - 1, 0.0, MAX_CONFIDENCE))
        strong, weak = signal.index[k], signal.index[-1 - k]
        diag = {"samples": len(s), "hitRate": hit, "meanSpread": q, "spreadStd": float(s.std(ddof=1)),
                "momentumStrong": float(signal[strong]), "momentumWeak": float(signal[weak]),
                "sampleStart": str(monthly.index[LOOKBACK].date()),
                "sampleEnd": str(monthly.index[n - HORIZON - 1].date())}
        if q <= 0 or conf <= 0:
            continue                       # 訊號過去無效 → 不下觀點（交給均衡報酬）
        views.append({
            "type": "relative", "assets": [strong, weak], "q": q, "confidence": conf,
            "label": f"{strong} beats {weak} by {q:.1%}",
            "reason": (f"動能第 {k + 1} 名 {strong}（{signal[strong]:+.1%}）vs 倒數第 {k + 1} 名 {weak}"
                       f"（{signal[weak]:+.1%}）；歷史 {len(s)} 個樣本命中率 {hit:.0%}、平均差距 {q:.1%}"),
            "diagnostics": diag,
        })
    return views


# 觀點產生器登記表：之後的機器學習產生器（例如 "ml"）加在這裡
PROVIDERS = {
    "none": no_views,
    "momentum": momentum_views,
}


def generate(name, as_of, prices):
    if name not in PROVIDERS:
        raise ValueError(f"未知的觀點產生器：{name}（可用：{list(PROVIDERS)}）")
    return PROVIDERS[name](pd.Timestamp(as_of), prices.loc[:as_of])
