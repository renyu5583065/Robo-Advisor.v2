"""
walk_forward.py

【功能說明】
Walk-forward（滾動式）樣本外回測：MPT vs Black–Litterman，逐年重新估計、逐年產生觀點。

1. 決策日：每年最後一個交易日（第一個為 FIRST_DECISION 那年年底）。當天收盤後只用「到當天為止」的資料：
   - 擴張視窗（expanding window）：估計期一律從資料第一天開始，到決策日為止，估計 μ_hist、Σ
   - 風險預算沿用網站 MPT 定義：target = σ_MVP + 分數/100 × (σ_最大報酬 − σ_MVP)
   - MPT：μ = μ_hist；BL：μ = 均衡報酬 Π + 觀點（views.py 產生器，信心決定 Ω）
2. 持有：決策日的下一個交易日起持有一年，期間每季第一個交易日再平衡回目標權重；
   下一個決策日之後換成新權重（記為「重新估計」）。最後一段持有到資料最後一天。
3. 回測引擎（backtest()）、交易成本（costs.py）、績效指標（metrics()、METRIC_DEFS）、交易紀錄都在本檔。
4. 避免前視偏誤：估計與觀點只用決策日以前的資料；觀點校準樣本的標籤期間也必須在決策日以前結束（purging，見 views.py）；
   決策用當天收盤價，下一個交易日開盤才成交、開始承擔報酬，估計期與持有期不重疊。
5. 成交慣例：建倉、再平衡、重新估計都以「當日開盤價」（TEJ 還原價）成交，零股整數股，買不到的零頭留成現金（不計息）。
   盤中零股 09:10 起撮合，下單時已知開盤價，所以用開盤價決定股數不算偷看未來。

比較策略：1/N、策略基準、MPT、BL（只用均衡 Π，不加觀點）、BL（觀點產生器，預設 momentum）。

執行方式：python portfolio/walk_forward.py [--score 55] [--views momentum] [--first 2021] [--json]
  --json：輸出網頁用 JSON（/api/walkforward），不寫檔、不畫圖
"""

import argparse
import json

import matplotlib
import numpy as np
import pandas as pd

import BL_Model as blm
import costs
import Risk_Based_Allocation as rba
import paths
import views as vw

OUT = paths.OUTPUT_WF
FIRST_DECISION = 2021      # 第一個決策日所在年份
WEB_VIEWS = "ml"           # 網頁（/api/walkforward、compare.py）用的觀點產生器；12/20 由 momentum 改為 ml（回測驗證中夏普值最高）
RISK_FREE = blm.RISK_FREE
TRADING_DAYS = rba.TRADING_DAYS
MAR = RISK_FREE                            # Sortino 的最低可接受報酬（年化，取無風險利率 1.7%）
FLOOR_EPS = 1e-9                           # to_shares() 捨去前加的極小值，抵銷浮點數誤差（說明見 to_shares）

# 再平衡規則（
#   calendar      日曆式：每季第一個交易日調回目標
#   threshold-abs 門檻式（絕對）：任一檔偏離目標超過 ABS_BAND（百分點）就調
#   threshold-rel 門檻式（相對）：任一檔偏離超過目標的 REL_BAND 倍就調
#   hybrid        混合式：每季第一個交易日檢查，偏離超過 ABS_BAND 才調
REBALANCE_RULES = ("calendar", "threshold-abs", "threshold-rel", "hybrid")
DEFAULT_RULE = "calendar"
USE_NO_TRADE = False       # run() 不傳 covs = 不開不交易區間；要開時改 True
ABS_BAND = 0.05            # ±5 個百分點
REL_BAND = 0.10            # 目標權重的 ±10%（目標 40% → ±4 個百分點；目標 5% → ±0.5 個百分點）
NO_TRADE_DELTA = blm.DELTA # 不交易區間：風險趨避係數 δ（和 BL 反推均衡報酬用同一個值）
NO_TRADE_HORIZON = 0.25    # 不交易區間：調回目標的好處算多久（年）；0.25 = 一季，大約到下一次檢查


# 回測引擎與績效指標
def rebalance_flags(index): #index傳入回測期間所有有開盤的交易日
    """每季第一個交易日（回測首日除外）標記為再平衡日"""
    q = index.to_period("Q")  #日期轉季度
    flags = pd.Series(q != np.roll(q, 1), index=index)  #把整個季度序列往後平移 1 格（最後一筆資料會繞回排到第一格)，逐日比較「今天」跟「昨天」是不是同一個季度。只要不相等（!=），就代表今天剛好跨進了新的一季（也就是該季的第一個交易日），結果為 True；如果跟昨天同一季，結果就是 False
    flags.iloc[0] = False     #避免初始建倉日被誤盤成需要再平衡                          
    return flags
'''
實際資料運作示意表假設回測從 2026-03-30 開始，跨越到 4 月份（清明連假後 04-07 開盤），資料在每一步的變化如下：
交易日期 (index)/ 轉成季度 (q) /往右錯位一格 (np.roll(q, 1))/比對是否不同 (q != roll) /修正首日後 (flags 最終結果) /意義說明
2026-03-30      2026Q1          2026Q4 (最後一格繞回)          True (誤判)                 False               測首日（初始建倉，不執行再平衡）
2026-03-31      2026Q1          2026Q1                        False                       False               仍在 Q1，維持持股不動
2026-04-01      2026Q2          2026Q1                        True                        True                Q2 第一個交易日！觸發季度再平衡
2026-04-02      2026Q2          2026Q2                        False                       False               仍在 Q2，維持持股不動
'''

def should_rebalance(rule, quarter_start, w_now, target):
    """
    今天要不要再平衡（不含建倉與重新估計，那兩種一定會檢查）。
    rule：REBALANCE_RULES 其中一個
    quarter_start：今天是不是每季第一個交易日
    w_now：目前各檔權重（用前一天收盤價算，今天開盤前就知道）
    target：目標權重
    """
    drift = np.abs(w_now - target)                 # 每檔偏離目標多少
    if rule == "calendar":
        return quarter_start
    if rule == "threshold-abs":
        return bool((drift > ABS_BAND).any())  #.any() 只要有一個是True就回傳True
    if rule == "threshold-rel":
        return bool((drift > REL_BAND * target).any())
    if rule == "hybrid":
        return quarter_start and bool((drift > ABS_BAND).any())
    raise ValueError(f"未知的再平衡規則：{rule}，可用 {REBALANCE_RULES}")


def no_trade_benefit(w_now, target, cov, nav, delta=NO_TRADE_DELTA, horizon=NO_TRADE_HORIZON):
    """
    調回目標權重的「風險改善」換算成金額（元）。
    偏離 d = w_now − target 讓投資組合多了一塊不想要的風險，變異數是 d'Σd（年化）。
    用均值-變異數效用 U = μ − δ/2 × σ² 衡量，這塊風險每年讓效用少 δ/2 × d'Σd，
    持續 horizon 年、乘上總資產，就是「不調回去」的損失 = 調回去的好處。
    """
    d = w_now - target
    return float(delta / 2 * d @ cov @ d * horizon * nav)


def to_shares(total, weights, prices):
    """
    把目標權重換成零股整數股（1 股為單位），買不到的錢留成現金。
    total：可投資的總金額（元）
    weights：各檔目標權重（array）
    prices：各檔成交價（array，元）
    回傳 (shares, cash)：各檔股數（整數 array）、剩下的現金（元）
    """
    target_values = total * weights                # 每檔想買的金額
    # 想買的金額 ÷ 股價 = 可以買幾股，無條件捨去成整數股（四捨五入可能進位，花的錢會超過手上的錢）。
    # 加 FLOOR_EPS 是抵銷浮點數誤差：例如 100,000 × 0.29 ÷ 29 數學上是 1000 股，
    # 電腦卻算成 999.9999999999999，直接捨去會少 1 股。浮點數誤差約 1e-13，FLOOR_EPS 取 1e-9，
    # 比誤差大很多、又遠小於 1 股，只會救回「差一點點就是整數」的情況。
    # 因此多買的那 1 股本來就買得起（數學上剛好整除），現金頂多出現極小的計算誤差，不會真的透支。
    shares = np.floor(target_values / prices + FLOOR_EPS)
    cash = total - (shares * prices).sum()         # 總金額 − 實際花掉的錢
    return shares.astype(int), cash


def trade_to_target(shares_before, cash_before, weights, prices, codes, multiplier=1.0):
    """
    從目前持股與現金，調到目標權重（零股整數股）。
    做法：先用 to_shares() 盡量買，算出成本後如果現金變負，就把「買最多錢的那一檔」少買 1 股，
    重算成本，直到現金 ≥ 0 為止。
    shares_before：調整前各檔股數（整數 array）；cash_before：調整前現金（元）
    weights：目標權重；prices：成交價（元）；codes：各檔代號（算稅率、升降單位用）
    multiplier：成本倍數（1 = 正常，2 = 成本加倍敏感度分析）
    回傳 (shares, cash, items)：調整後股數、調整後現金、每筆交易的成本明細（costs.trade_cost_items 的格式）
    """
    total = cash_before + (shares_before * prices).sum()                                     # 目前總資產 = 現金 + 持股市值
    shares, _ = to_shares(total, weights, prices)         # 先照目標權重盡量買
    while True:
        amounts = (shares - shares_before) * prices       # 每檔交易金額：正數 = 買進、負數 = 賣出
        items = costs.trade_cost_items(amounts, prices, codes, multiplier)
        cost = sum(it["total"] for it in items)           # 這次調整的總成本
        cash = cash_before - amounts.sum() - cost                        # 調整後的現金
        if cash >= 0:                                     # 現金夠付 → 完成
            return shares, cash, items
        j = np.argmax(amounts)                            # 買最多錢的那一檔
        if amounts[j] <= 0:
            raise ValueError("沒有買進卻現金不足，調整前的現金可能已經是負的")
        shares[j] -= 1                                    # 少買 1 股，再算一次


def backtest(test_returns, target, prices, opens, cost_multiplier=0.0, rule=DEFAULT_RULE, covs=None):
    """
    依股數與現金模擬投資組合（零股整數股，現金不計息）：
    - target：固定目標權重（Series），或逐日目標權重（DataFrame，index 與 test_returns 相同；walk-forward 用）
    - 回測首日建倉；每季第一個交易日再平衡；目標權重改變的那天（重新估計）也調倉。
      成交價為當日開盤價 opens（決策只用前一日收盤以前的資料），用 trade_to_target() 換成整數股，買不到的錢留成現金，
      現金不夠付成本就少買 1 股
    - 每日淨值 = (Σ 股數 × 當日收盤價 + 現金) ÷ 初始資金（期初 = 1）
    - 單邊換手率 Σ|目標權重 − 調整前權重| / 2，調整前權重 = 各檔市值 ÷ 總資產（含現金）；建倉不算
    - cost_multiplier = 0 為費前（成本為 0，但一樣是整數股）
    - rule：再平衡規則（REBALANCE_RULES，見 should_rebalance()）；重新估計的那天不論規則都會檢查
    - covs：逐日共變異數（array，形狀 [天數, 資產數, 資產數]）。給了就啟用「不交易區間」
      要再平衡時先算成本，風險改善（no_trade_benefit）− 成本 < 0 就不交易；建倉與重新估計不受影響
    回傳 (淨值序列, 統計)；統計含：
      turnovers：每次再平衡的單邊換手率（list）
      rebalances：再平衡次數
      skipped：觸發了但因不交易區間而沒交易的次數
      drift：每天收盤後的偏離程度 Σ|實際權重 − 目標權重| / 2（list）
      costs：成本明細（元）
      events：交易紀錄，每次建倉／再平衡／重新估計一筆，內含逐檔交易 trades（股數為整數）、
              交易後現金 cashAfter、交易後各檔持股 holdings（股數、成交價、市值）
    """
    assets = list(test_returns.columns)
    dates = test_returns.index
    if isinstance(target, pd.DataFrame):
        targets = target.reindex(index=dates, columns=assets).values
    else:
        targets = np.tile(target.reindex(assets).values, (len(dates), 1))
    if np.isnan(targets).any():
        raise ValueError("目標權重有缺值")
    if rule not in REBALANCE_RULES:
        raise ValueError(f"未知的再平衡規則：{rule}，可用 {REBALANCE_RULES}")
    flags = rebalance_flags(dates).values
    closes = prices[assets].loc[dates].values                    # 每天收盤價：算當天淨值
    exec_prices = opens[assets].loc[dates].values                # 當日開盤價：成交價

    stats = {"turnovers": [], "rebalances": 0, "skipped": 0, "drift": [], "events": [],
             "costs": {"initial": 0.0, "rebalance": 0.0, "fee": 0.0, "tax": 0.0, "spread": 0.0, "total": 0.0}}
    idx = {a: j for j, a in enumerate(assets)}

    shares = np.zeros(len(assets), dtype=int)   # 一開始沒有任何股票
    cash = float(costs.CAPITAL)                  # 全部是現金（100 萬元）
    nav = []
    for i in range(len(dates)):
        changed = i > 0 and not np.allclose(targets[i], targets[i - 1])
        if i == 0:
            trigger = True                                    # 建倉
        else:
            # 開盤前只知道昨天收盤價，用它算目前權重（決策不偷看今天）
            value_prev = shares * closes[i - 1]
            w_prev = value_prev / (cash + value_prev.sum())
            trigger = changed or should_rebalance(rule, flags[i], w_prev, targets[i])
        if trigger:
            kind = "建倉" if i == 0 else ("重新估計" if changed else "再平衡")
            p = exec_prices[i]
            total_before = cash + (shares * p).sum()          # 調整前總資產
            w_before = shares * p / total_before  # 調整前各檔權重

            new_shares, new_cash, items = trade_to_target(shares, cash, targets[i], p, assets, cost_multiplier)
            cost = sum(it["total"] for it in items)

            # 不交易區間：風險改善 − 成本 < 0 就不交易。只管「再平衡」（把漂移拉回目標）；
            # 建倉、重新估計是模型換了新權重，好處是新的預期報酬，不是降低偏離風險，一律執行。
            # 比較時一律用 1 倍成本，費前回測（cost_multiplier = 0）才會和扣成本後做一樣的決定
            blocked = False                                   # 有沒有被不交易區間擋下
            if kind == "再平衡" and covs is not None:
                cost_1x = sum(it["total"] for it in costs.trade_cost_items(
                    (new_shares - shares) * p, p, assets, 1.0))
                if no_trade_benefit(w_before, targets[i], covs[i], total_before) - cost_1x < 0:
                    stats["skipped"] += 1
                    blocked = True
            if not blocked:                                   # 沒被擋下才真的交易、記錄
                turnover = None
                if i > 0:                                         # 建倉不算換手率
                    turnover = float(np.abs(targets[i] - w_before).sum() / 2)
                    stats["turnovers"].append(turnover)

                for k in ("fee", "tax", "spread", "total"):
                    stats["costs"][k] += sum(it[k] for it in items)
                stats["costs"]["initial" if i == 0 else "rebalance"] += cost
                stats["events"].append({
                    "date": str(dates[i].date()), "type": kind, "turnover": turnover,
                    "navBefore": total_before, "cost": cost, "navAfter": total_before - cost,
                    "trades": [{
                        "code": it["code"], "side": "買" if it["amount"] > 0 else "賣",
                        "weightBefore": float(w_before[idx[it["code"]]]),
                        "weightTarget": float(targets[i][idx[it["code"]]]),
                        "amount": abs(it["amount"]), "price": it["price"],
                        "shares": int(abs(new_shares - shares)[idx[it["code"]]]),
                        "fee": it["fee"], "tax": it["tax"], "spread": it["spread"], "total": it["total"],
                    } for it in items],
                    "cashAfter": new_cash,                                          # 交易後現金
                    "holdings": [{"code": a, "shares": int(new_shares[j]), "price": float(p[j]),
                                  "value": float(new_shares[j] * p[j])}             # 交易後市值
                                 for j, a in enumerate(assets)],
                })
                shares, cash = new_shares, new_cash               # 交易完成，換成新的持股和現金
        value = shares * closes[i]
        total = cash + value.sum()
        stats["drift"].append(float(np.abs(value / total - targets[i]).sum() / 2))   # 收盤後偏離目標多少
        nav.append(total / costs.CAPITAL)                     # 當天收盤後的淨值（期初 = 1）
    stats["rebalances"] = len(stats["turnovers"])
    return pd.Series(nav, index=dates), stats


def daily_rate(annual):
    """年化報酬率換成日頻（複利）：(1 + 年率)^(1/252) − 1"""
    return (1 + annual) ** (1 / TRADING_DAYS) - 1


def metrics(nav, turnovers=()):
    """
    日頻淨值的績效指標（計算標準見 METRIC_DEFS）。
    回測期短於一年時不年化（GIPS 原則）：年化相關指標回傳 NaN。
    """
    daily = nav.pct_change().fillna(nav.iloc[0] - 1)    # 第一天相對初始淨值 1（含建倉成本）
    years = len(nav) / TRADING_DAYS
    ann_ret = nav.iloc[-1] ** (1 / years) - 1
    std = daily.std()
    ann_vol = std * np.sqrt(TRADING_DAYS)
    sharpe = (daily - daily_rate(RISK_FREE)).mean() / std * np.sqrt(TRADING_DAYS)
    below = np.minimum(daily - daily_rate(MAR), 0.0)      # 高於 MAR 的日子以 0 計入分母
    downside = np.sqrt((below ** 2).mean())
    sortino = (daily - daily_rate(MAR)).mean() / downside * np.sqrt(TRADING_DAYS)
    drawdown = nav / nav.cummax().clip(lower=1.0) - 1      # 以初始淨值 1 為起點
    mdd = drawdown.min()
    t = np.asarray(turnovers, float)
    one_way = float(t.sum())
    out = {
        "Cumulative Return": nav.iloc[-1] - 1,
        "Annualized Return": ann_ret,
        "Annualized Volatility": ann_vol,
        "Sharpe Ratio": sharpe,
        "Sortino Ratio": sortino,
        "Max Drawdown": mdd,
        "Calmar Ratio": ann_ret / abs(mdd) if mdd < 0 else np.nan,
        "Turnover One-way Avg / Rebalance": float(t.mean()) if len(t) else 0.0,
        "Turnover One-way Total": one_way,
        "Turnover Two-way Total": 2 * one_way,
        "Turnover One-way Annualized": one_way / years,
    }
    if years < 1:
        for k in ("Annualized Return", "Annualized Volatility", "Sharpe Ratio", "Sortino Ratio",
                  "Calmar Ratio", "Turnover One-way Annualized"):
            out[k] = np.nan
    return {k: float(v) for k, v in out.items()}


def metric_basis(test_returns):
    """所有指標共用的計算前提：資料頻率、期間、年化因子、無風險利率、MAR、初始資金、再平衡規則"""
    n = len(test_returns)
    return {
        "frequency": "日",
        "start": str(test_returns.index[0].date()),
        "end": str(test_returns.index[-1].date()),
        "days": n,
        "years": n / TRADING_DAYS,
        "annualizationFactor": TRADING_DAYS,
        "riskFree": RISK_FREE,
        "mar": MAR,
        "capital": costs.CAPITAL,
        "rebalances": int(rebalance_flags(test_returns.index).sum()),
        "rebalanceRule": "每季第一個交易日以開盤價調回目標權重",
        "annualized": n / TRADING_DAYS >= 1,
    }


# 各指標的「計算標準與前提假設」（網頁與 CSV 共用）；key 對應 metrics() 的欄位
METRIC_DEFS = {
    "Cumulative Return": "期末淨值 ÷ 期初淨值 − 1；期初淨值為初始資金，建倉成本從第一天扣除",
    "Annualized Return": "幾何年化：(1 + 累積報酬)^(252 ÷ 交易日數) − 1",
    "Annualized Volatility": "日報酬標準差 × √252",
    "Sharpe Ratio": "日超額報酬的算術平均 ÷ 日報酬標準差 × √252；無風險利率 {rf}，換成日頻 (1 + rf)^(1/252) − 1",
    "Sortino Ratio": "日報酬超過 MAR 的平均 ÷ 下行偏差 × √252；MAR = {mar}（換成日頻）；下行偏差 = √平均(min(r − MAR, 0)²)，高於 MAR 的日子以 0 計入",
    "Max Drawdown": "日頻淨值相對歷史最高點（含期初）的最大跌幅",
    "Calmar Ratio": "年化報酬 ÷ |最大回撤|，同一期間、同為扣成本後；業界常用 36 個月，本回測期間較短",
    "Turnover One-way Avg / Rebalance": "單邊：Σ|目標權重 − 漂移後權重| ÷ 2，分母為再平衡當下的組合淨值，再對各次再平衡取平均；不含建倉",
    "Turnover One-way Total": "單邊：回測期各次再平衡的單邊換手率加總；不含建倉",
    "Turnover Two-way Total": "雙邊：買進加賣出 = Σ|Δw|，等於單邊 × 2；不含建倉",
    "Turnover One-way Annualized": "單邊累計 ÷ 回測年數（交易日數 ÷ 252）",
}


def metric_definitions(basis):
    """把無風險利率、MAR 填進 METRIC_DEFS 的說明文字"""
    return {k: v.format(rf=f"{basis['riskFree']:.2%}", mar=f"{basis['mar']:.2%}") for k, v in METRIC_DEFS.items()}


def trade_log_rows(name, events):
    """把 backtest() 的交易紀錄攤平成表格列（CSV 用）"""
    rows = []
    for e in events:
        for t in e["trades"]:
            rows.append({
                "策略": name, "日期": e["date"], "類型": e["type"], "標的": t["code"], "買賣": t["side"],
                "交易前權重": round(t["weightBefore"], 6), "目標權重": round(t["weightTarget"], 6),
                "交易金額(元)": round(t["amount"]), "成交價(當日開盤、還原價)": t["price"],
                "股數": t["shares"],
                "手續費(元)": round(t["fee"], 2), "證交稅(元)": round(t["tax"], 2),
                "價差成本(元)": round(t["spread"], 2), "成本合計(元)": round(t["total"], 2),
                "當次換手率(單邊)": None if e["turnover"] is None else round(e["turnover"], 6),
                "交易後淨值(元)": round(e["navAfter"]),
            })
    return rows


def holdings_rows(name, events):
    """每次交易後的持股與現金明細（CSV 用）：每檔一列，最後加一列現金；市值合計 + 現金 = 交易後淨值"""
    rows = []
    for e in events:
        for h in e["holdings"]:
            rows.append({"策略": name, "日期": e["date"], "類型": e["type"], "標的": h["code"],
                         "股數": h["shares"], "成交價(當日開盤、還原價)": h["price"],
                         "市值(元)": round(h["value"]),
                         "權重": round(h["value"] / e["navAfter"], 6)})
        rows.append({"策略": name, "日期": e["date"], "類型": e["type"], "標的": "現金",
                     "股數": "", "成交價(當日開盤、還原價)": "",
                     "市值(元)": round(e["cashAfter"]),
                     "權重": round(e["cashAfter"] / e["navAfter"], 6)})
    return rows


def decision_dates(prices, first_year):
    """每年最後一個交易日；之後還有資料的年份才需要決策"""
    last = prices.index[-1]
    dates = []
    for y in range(first_year, last.year + 1):
        d = prices.loc[str(y)].index[-1]
        if d < last:
            dates.append(d)
    return dates


def estimate_at(prices, as_of, score, view_provider):
    """站在決策日 as_of：估計輸入、求各策略目標權重，並記錄觀點"""
    est = prices.loc[:as_of]
    mu_hist, cov = blm.estimate_inputs(est)
    assets = list(mu_hist.index)
    w_mkt = blm.benchmark_weights(assets)

    w_min = rba.min_variance(mu_hist, cov)
    risk_lo = rba.stats(w_min, mu_hist, cov)[1]
    risk_hi = rba.stats(rba.max_return(mu_hist), mu_hist, cov)[1]
    target = risk_lo + score / 100 * (risk_hi - risk_lo)

    pi = blm.implied_returns(cov.values, w_mkt.values)
    views = vw.generate(view_provider, as_of, prices)
    mu_bl = blm.run_bl(cov.values, w_mkt.values, views, assets)["mu_bl"] if views else pi
    mu_prior = pd.Series(pi + RISK_FREE, index=assets)
    mu_views = pd.Series(mu_bl + RISK_FREE, index=assets)
    cons = rba.class_constraints(assets, score)
    opt = lambda mu: pd.Series(rba.max_return_given_risk(mu, cov, target, start=w_min, extra_cons=cons), index=assets)
    weights = {
        "Equal Weight (1/N)": pd.Series(1 / len(assets), index=assets),
        "Benchmark": w_mkt,
        "MPT": opt(mu_hist),
        "BL (prior only)": opt(mu_prior),
        f"BL ({view_provider} views)": opt(mu_views),
    }
    expected = pd.DataFrame({"μ_hist": mu_hist, "Π (prior)": mu_prior, "μ_BL": mu_views})
    return {"as_of": as_of, "estStart": est.index[0], "days": len(est), "target": target,
            "weights": weights, "expected": expected, "views": views,
            "cov": cov, "w_mkt": w_mkt, "pi": pi, "w_min": w_min}


def target_schedule(test_index, plans, name):
    """逐日目標權重：決策日之後的交易日用該決策日的權重"""
    rows = []
    for k, plan in enumerate(plans):
        end = plans[k + 1]["as_of"] if k + 1 < len(plans) else test_index[-1]
        mask = (test_index > plan["as_of"]) & (test_index <= end)
        rows.append(pd.DataFrame([plan["weights"][name].values] * mask.sum(),
                                 index=test_index[mask], columns=plan["weights"][name].index))
    return pd.concat(rows)


def period_stats(nav, plans):
    """每一個持有期（約一年）的報酬、波動、最大回撤"""
    out = {}
    prev = 1.0
    for k, plan in enumerate(plans):
        end = plans[k + 1]["as_of"] if k + 1 < len(plans) else nav.index[-1]
        seg = nav[(nav.index > plan["as_of"]) & (nav.index <= end)]
        daily = seg.pct_change().fillna(seg.iloc[0] / prev - 1)
        peak = seg.cummax().clip(lower=prev)
        label = f"{seg.index[0].date()} ~ {seg.index[-1].date()}"
        out[label] = {"Return": seg.iloc[-1] / prev - 1,
                      "Volatility": daily.std() * np.sqrt(TRADING_DAYS),
                      "Max Drawdown": (seg / peak - 1).min()}
        prev = seg.iloc[-1]
    return out


def view_outcomes(plans, prices):
    """事後檢驗：每個觀點在持有期的實際報酬差（期間報酬，非年化）與方向是否正確"""
    rows = []
    for k, plan in enumerate(plans):
        end = plans[k + 1]["as_of"] if k + 1 < len(plans) else prices.index[-1]
        ret = prices.loc[end] / prices.loc[plan["as_of"]] - 1
        for v in plan["views"]:
            a = v["assets"]
            actual = ret[a[0]] if v["type"] == "absolute" else ret[a[0]] - ret[a[1]]
            row = {"Decision Date": str(plan["as_of"].date()), "Holding Until": str(end.date()),
                   "View": v["label"], "Q": v["q"], "Confidence": v["confidence"], "Realized": actual,
                   "Direction Correct": bool(actual > 0 if v["type"] == "relative" else actual >= v["q"]),
                   "Reason": v["reason"]}
            row.update({f"diag_{k2}": x for k2, x in v.get("diagnostics", {}).items()})
            rows.append(row)
    return pd.DataFrame(rows)


def plot_nav(path, navs, plans):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(12, 5.5))
    styles = {"Equal Weight (1/N)": dict(color="#9ca3af", linestyle=":"),
              "Benchmark": dict(color="#6b7280", linestyle="--"),
              "MPT": dict(color="#91203e"),
              "BL (prior only)": dict(color="#1f7f8a", linestyle="--")}
    for name, nav in navs.items():
        ax.plot(nav.index, (nav - 1) * 100, linewidth=1.8, label=name,
                **styles.get(name, dict(color="#1d2e5c")))
    for plan in plans[1:]:
        ax.axvline(plan["as_of"], color="black", linewidth=0.6, alpha=0.4)
    ax.axhline(0, color="black", linewidth=0.6)
    ax.set_ylabel("Cumulative Return after Costs (%)")
    ax.set_title("Walk-forward Backtest (yearly re-estimation, quarterly rebalance)", fontsize=14, fontweight="bold")
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)
    ax.grid(alpha=0.3)
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def cov_schedule(test_index, plans):
    """逐日共變異數（不交易區間用）：決策日之後的交易日用該決策日估計的 Σ；形狀 [天數, 資產數, 資產數]"""
    out = np.empty((len(test_index), len(plans[0]["cov"]), len(plans[0]["cov"])))
    for k, plan in enumerate(plans):
        end = plans[k + 1]["as_of"] if k + 1 < len(plans) else test_index[-1]
        mask = (test_index > plan["as_of"]) & (test_index <= end)
        out[mask] = plan["cov"].values
    return out


def run(score=55, view_provider="momentum", first_year=FIRST_DECISION, prices=None):
    """執行 walk-forward；回傳各策略淨值、統計與每個決策日的計畫（供網頁或其他腳本使用）"""
    if prices is None:
        prices = blm.load_prices()
    opens = blm.load_opens()
    plans = [estimate_at(prices, d, score, view_provider) for d in decision_dates(prices, first_year)]
    test_returns = prices.loc[plans[0]["as_of"]:].pct_change().dropna()
    results = {}
    covs = cov_schedule(test_returns.index, plans) if USE_NO_TRADE else None
    rb = {"rule": DEFAULT_RULE, "covs": covs}          # 再平衡設定（引擎定版：每季、不開不交易區間）
    for name in plans[0]["weights"]:
        schedule = target_schedule(test_returns.index, plans, name)
        gross, g = backtest(test_returns, schedule, prices, opens, **rb)   #**rb : 把字典拆開當成參數傳進去
        net, n = backtest(test_returns, schedule, prices, opens, cost_multiplier=1.0, **rb)
        net2, _ = backtest(test_returns, schedule, prices, opens, cost_multiplier=2.0, **rb)
        results[name] = {"gross": gross, "net": net, "grossStats": g, "netStats": n,
                         "net2AnnualizedReturn": metrics(net2)["Annualized Return"]}
    return {"prices": prices, "plans": plans, "testReturns": test_returns, "results": results}


# 網頁用格式化工具（compare.py 也會用到）
# metrics() 欄位 → API 欄位
METRIC_KEYS = {
    "Cumulative Return": "cumulativeReturn",
    "Annualized Return": "annualizedReturn",
    "Annualized Volatility": "annualizedVolatility",
    "Sharpe Ratio": "sharpe",
    "Sortino Ratio": "sortino",
    "Max Drawdown": "maxDrawdown",
    "Calmar Ratio": "calmar",
    "Turnover One-way Avg / Rebalance": "turnoverOneWayAvg",
    "Turnover One-way Total": "turnoverOneWayTotal",
    "Turnover Two-way Total": "turnoverTwoWayTotal",
    "Turnover One-way Annualized": "turnoverOneWayAnnual",
}


def clean(x):
    """NaN（例如期間未滿一年不年化）轉成 JSON 的 null"""
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else x


def backtest_summary(nav, turnovers):
    m = metrics(nav, turnovers)
    out = {api: clean(m[k]) for k, api in METRIC_KEYS.items()}
    out["nav"] = [round(float(x), 6) for x in nav.values]
    return out


def trade_log(events):
    """交易紀錄：每次建倉／再平衡／重新估計一筆（含交易後現金與持股），金額四捨五入到元、成本到角"""
    r = lambda x, d=0: round(float(x), d)
    return [{
        "date": e["date"], "type": e["type"], "turnover": e["turnover"],
        "navBefore": r(e["navBefore"]), "cost": r(e["cost"], 2), "navAfter": r(e["navAfter"]),
        "trades": [{
            "code": t["code"], "side": t["side"],
            "weightBefore": r(t["weightBefore"], 6), "weightTarget": r(t["weightTarget"], 6),
            "amount": r(t["amount"]), "price": r(t["price"], 4), "shares": int(t["shares"]),
            "fee": r(t["fee"], 2), "tax": r(t["tax"], 2), "spread": r(t["spread"], 2), "total": r(t["total"], 2),
        } for t in e["trades"]],
        "cashAfter": r(e["cashAfter"], 2),
        "holdings": [{"code": h["code"], "shares": h["shares"], "price": r(h["price"], 4), "value": r(h["value"])}
                     for h in e["holdings"]],
    } for e in events]


# 網頁顯示的策略：API 欄位 → 策略名稱（BL 觀點策略名稱依產生器而定）
WEB_STRATEGIES = (("mpt", "MPT"), ("blPrior", "BL (prior only)"), ("blViews", None), ("benchmark", "Benchmark"))


def web_result(wf, score, view_provider):
    """整理成網頁用 JSON：整段指標（含淨值）、逐年績效、各決策日的權重與觀點事後檢驗"""
    plans, test_returns, results, prices = wf["plans"], wf["testReturns"], wf["results"], wf["prices"]
    names = {key: name or f"BL ({view_provider} views)" for key, name in WEB_STRATEGIES}
    basis = metric_basis(test_returns)
    basis["rebalanceRule"] = "每年底重新估計（擴張視窗），隔天開盤成交；每季第一個交易日以開盤價調回目標權重"

    strategies = {}
    for key, name in names.items():
        r = results[name]
        periods = period_stats(r["net"], plans)
        strategies[key] = {
            "name": name,
            "metrics": backtest_summary(r["net"], r["netStats"]["turnovers"]),   # 扣成本後，含 nav
            "grossAnnualizedReturn": clean(metrics(r["gross"])["Annualized Return"]),
            "netAnnualizedReturn2x": clean(r["net2AnnualizedReturn"]),
            "costTotal": r["netStats"]["costs"]["total"],
            "costs": {**{k: v for k, v in r["netStats"]["costs"].items()},
                      "shareOfCapital": r["netStats"]["costs"]["total"] / costs.CAPITAL,
                      "rebalances": r["netStats"]["rebalances"]},
            "trades": trade_log(r["netStats"]["events"]),
            "periods": [{"label": label, "start": label.split(" ~ ")[0], "end": label.split(" ~ ")[1],
                         "return": v["Return"], "volatility": v["Volatility"], "maxDrawdown": v["Max Drawdown"]}
                        for label, v in periods.items()],
        }

    outcomes = view_outcomes(plans, prices)
    decisions = []
    for k, p in enumerate(plans):
        as_of = str(p["as_of"].date())
        rows = outcomes[outcomes["Decision Date"] == as_of] if len(outcomes) else outcomes
        decisions.append({
            "asOf": as_of,
            "estimationPeriod": [str(p["estStart"].date()), as_of],
            "estimationDays": p["days"],
            "holdingPeriod": strategies["mpt"]["periods"][k]["label"],
            "targetVolatility": p["target"],
            "weights": {key: {a: float(w) for a, w in p["weights"][name].items()} for key, name in names.items()
                        if key != "benchmark"},
            "views": [{
                "label": v["label"], "type": v["type"], "assets": v["assets"], "q": v["q"],
                "confidence": v["confidence"], "reason": v["reason"],
                "realized": float(row["Realized"]), "correct": bool(row["Direction Correct"]),
            } for v, (_, row) in zip(p["views"], rows.iterrows())],
        })

    return {
        "score": score,
        "viewProvider": view_provider,
        "backtestPeriod": [basis["start"], basis["end"]],
        "backtestDates": [str(d.date()) for d in test_returns.index],
        "metricBasis": basis,
        "metricDefinitions": {METRIC_KEYS[k]: v for k, v in metric_definitions(basis).items()},
        "costAssumptions": costs.assumptions(list(prices.columns)),
        "strategies": strategies,
        "decisions": decisions,
    }


def main():
    parser = argparse.ArgumentParser(description="Walk-forward 回測：MPT vs Black–Litterman")
    parser.add_argument("--score", type=float, default=55, help="風險分數 0–100（決定目標波動度）")
    parser.add_argument("--views", default=WEB_VIEWS, choices=list(vw.PROVIDERS), help="BL 觀點產生器")
    parser.add_argument("--first", type=int, default=FIRST_DECISION, help="第一個決策日所在年份")
    parser.add_argument("--json", action="store_true", help="輸出網頁用 JSON（不寫檔、不畫圖）")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args()
    if not 0 <= args.score <= 100:
        parser.error("--score 必須介於 0 到 100")
    if args.json:
        print(json.dumps(web_result(run(args.score, args.views, args.first), args.score, args.views), ensure_ascii=False))
        return
    if not args.show:
        matplotlib.use("Agg")
    pd.set_option("display.width", 220)

    wf = run(args.score, args.views, args.first)
    plans, test_returns, results, prices = wf["plans"], wf["testReturns"], wf["results"], wf["prices"]

    print(f"Walk-forward：風險分數 {args.score:g}，觀點產生器 {args.views}，"
          f"回測 {test_returns.index[0].date()} ~ {test_returns.index[-1].date()}（{len(test_returns)} 個交易日）")
    print("\n=== 決策日（每年底重新估計；擴張視窗）===")
    for p in plans:
        print(f"  {p['as_of'].date()}：估計期 {p['estStart'].date()} ~ {p['as_of'].date()}（{p['days']} 天），"
              f"目標波動 {p['target']:.2%}，觀點 {len(p['views'])} 個")
        for v in p["views"]:
            print(f"      - {v['label']}（信心 {v['confidence']:.0%}）：{v['reason']}")

    # 1. 整段績效（扣成本後）
    perf = {}
    for name, r in results.items():
        row = {f"Gross {k}": v for k, v in metrics(r["gross"], r["grossStats"]["turnovers"]).items()
               if k in ("Annualized Return", "Sharpe Ratio")}
        row.update({f"Net {k}": v for k, v in metrics(r["net"], r["netStats"]["turnovers"]).items()})
        row["Net Annualized Return (2x cost)"] = r["net2AnnualizedReturn"]
        row["Total Cost (NTD)"] = r["netStats"]["costs"]["total"]
        perf[name] = row
    perf = pd.DataFrame(perf).T
    print("\n=== 整段績效（Net = 扣交易成本後）===")
    print(perf.T.round(4).to_string())

    # 2. 逐年績效
    yearly = pd.concat({name: pd.DataFrame(period_stats(r["net"], plans)).T for name, r in results.items()},
                       names=["Strategy", "Holding Period"])
    ret_table = yearly["Return"].unstack(0)
    print("\n=== 各持有期報酬（扣成本後）===")
    print(ret_table.map(lambda x: f"{x:.1%}").to_string())
    bl_name = f"BL ({args.views} views)"
    wins = (ret_table[bl_name] > ret_table["MPT"]).sum()
    print(f"\n{bl_name} 勝過 MPT 的持有期：{wins} / {len(ret_table)}")

    # 3. 每個決策日的權重與預期報酬
    weights = pd.concat({str(p["as_of"].date()): pd.DataFrame(p["weights"]).T for p in plans},
                        names=["Decision Date", "Strategy"])
    expected = pd.concat({str(p["as_of"].date()): p["expected"] for p in plans}, names=["Decision Date", "Asset"])
    print("\n=== 各決策日的目標權重（MPT / BL）===")
    print(weights.loc[(slice(None), ["MPT", bl_name]), :].map(lambda x: f"{x:.0%}").to_string())

    # 4. 觀點事後檢驗、指標定義、交易紀錄
    outcomes = view_outcomes(plans, prices)
    if len(outcomes):
        print("\n=== 觀點事後檢驗（持有期間報酬差）===")
        print(outcomes[["Decision Date", "View", "Q", "Confidence", "Realized", "Direction Correct"]]
              .round(3).to_string(index=False))
    basis = metric_basis(test_returns)
    basis["rebalanceRule"] = "每年底重新估計（擴張視窗），隔天開盤成交；每季第一個交易日以開盤價調回目標權重"
    defs = metric_definitions(basis)
    period = f"{basis['start']} ~ {basis['end']}（{basis['days']} 個交易日）"
    definitions = pd.DataFrame([{"指標": k, "計算標準與前提假設": v, "資料頻率": basis["frequency"], "期間": period}
                                for k, v in defs.items()]).set_index("指標")
    trade_log = pd.DataFrame([row for name, r in results.items()
                              for row in trade_log_rows(name, r["netStats"]["events"])])
    holdings = pd.DataFrame([row for name, r in results.items()
                             for row in holdings_rows(name, r["netStats"]["events"])])

    perf.to_csv(OUT / "wf_performance.csv", encoding="utf-8-sig")
    yearly.to_csv(OUT / "wf_yearly.csv", encoding="utf-8-sig")
    weights.to_csv(OUT / "wf_weights.csv", encoding="utf-8-sig")
    expected.to_csv(OUT / "wf_expected_returns.csv", encoding="utf-8-sig")
    outcomes.to_csv(OUT / "wf_views.csv", index=False, encoding="utf-8-sig")
    definitions.to_csv(OUT / "wf_metric_definitions.csv", encoding="utf-8-sig")
    trade_log.to_csv(OUT / "wf_trade_log.csv", index=False, encoding="utf-8-sig")
    holdings.to_csv(OUT / "wf_holdings.csv", index=False, encoding="utf-8-sig")
    navs = {name: r["net"] for name, r in results.items()}
    pd.DataFrame(navs).to_csv(OUT / "wf_nav.csv", encoding="utf-8-sig")
    plot_nav(OUT / "wf_nav.png", navs, plans)
    print("\n[檔案輸出] output/walkforward/：wf_performance.csv、wf_yearly.csv、wf_weights.csv、wf_expected_returns.csv、"
          "wf_views.csv、wf_metric_definitions.csv、wf_trade_log.csv、wf_holdings.csv、wf_nav.csv、wf_nav.png")

    if args.show:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == "__main__":
    main()
