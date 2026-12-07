"""
costs.py

【功能說明】
台股交易成本模型（回測用）。所有成本參數集中在這裡，回測與網頁使用同一份設定。

每筆交易的成本 = 手續費 + 證交稅 + 半個買賣價差
1. 手續費：成交金額 × 0.1425% × 折扣，買賣都收，每筆不足最低手續費時以最低手續費計。
   0.1425% 是證交所規定的上限；實際折扣依券商而定，預設為永豐金證券大戶投新戶優惠2折。
2. 證交稅：只在「賣出」時收，稅率依標的種類（證券交易稅條例）：
       個股 0.3%、一般 ETF 0.1%、債券 ETF 停徵（停徵期限至 2026-12-31，之後需再確認）。
3. 半個買賣價差（隱性成本）：假設買賣價差 = SPREAD_TICKS 個升降單位，
   每次成交多付（或少收）半個價差，即 0.5 × 升降單位 ÷ 股價。
   升降單位依證交所規定，股價取成交價（walk-forward 回測為當日開盤價）。
   注意：價格資料是還原價（已調整除權息），與當時真實成交價略有差異，升降單位為近似值。
4. 市場衝擊：本專案資金規模小，下單量占日均成交量比例極低，忽略不計。
5. ETF 管理費、保管費已反映在淨值與價格中，不另外扣除，避免重複計算。

參數只在本檔頂端調整；COST_MULTIPLIER 可做「成本加倍」等敏感度分析。
"""

import numpy as np

# 1. 成本參數
CAPITAL = 1_000_000        # 初始資金（元）；最低手續費是固定金額，必須有資金規模才算得出影響
FEE_RATE = 0.001425        # 手續費率上限 0.1425%

# 手續費方案（出處：https://www.sinotrade.com.tw/newweb/Fee_Rate/?market=S，查詢日期 2026-12-06）
FEE_SCHEDULES = {
    "list":    {"discount": 1.0, "min_fee": 20, "label": "牌告（不打折，每筆最低 20 元）"},
    "dahutou": {"discount": 0.2, "min_fee": 1,  "label": "永豐大戶投電子下單（2 折，每筆最低 1 元，次月退回）"},
}
FEE_SCHEDULE = "dahutou"   # 敏感度分析時改成 "list"
FEE_DISCOUNT = FEE_SCHEDULES[FEE_SCHEDULE]["discount"]  # 手續費折扣
MIN_FEE = FEE_SCHEDULES[FEE_SCHEDULE]["min_fee"]  # 每筆最低手續費（元）
SPREAD_TICKS = 1           # 假設買賣價差 = 幾個升降單位
MIN_TRADE = 1.0            # 交易金額低於此值（元）視為不交易

# 證交稅率（只在賣出時收）
TAX_RATE = {"stock": 0.003, "etf": 0.001, "bond_etf": 0.0}
TAX_LABEL = {"stock": "個股", "etf": "ETF", "bond_etf": "債券 ETF"}

# 各標的的稅別；換股時記得補上新代號（未列出的代號一律以個股稅率計，較保守）
ASSET_TYPE = {
    "0050": "etf", "00662": "etf", "00635U": "etf", "00712": "etf",
    "00679B": "bond_etf",
    "2330": "stock", "2412": "stock", "2882": "stock",
}


# 2. 升降單位（證交所規定）
def tick_size(price, asset_type):
    """依股價與標的種類回傳升降單位（元）"""
    if asset_type in ("etf", "bond_etf"):
        return 0.01 if price < 50 else 0.05
    for upper, tick in ((10, 0.01), (50, 0.05), (100, 0.1), (500, 0.5), (1000, 1.0)):
        if price < upper:
            return tick
    return 5.0


def asset_type(code):  #沒找到的代號，預設為個股
    return ASSET_TYPE.get(code, "stock")


def half_spread_rate(code, price):
    """半個買賣價差占股價的比例"""
    return 0.5 * SPREAD_TICKS * tick_size(price, asset_type(code)) / price


# 3. 單次調倉的成本
def trade_cost_items(trades, prices, assets, multiplier=1.0):
    """
    逐檔計算一次調倉（多檔同時買賣）的成本，交易紀錄用。
    trades：各標的交易金額（元），正數 = 買進、負數 = 賣出
    prices：各標的成交價（元），用來決定升降單位
    回傳 [{"code", "amount", "price", "fee", "tax", "spread", "total"}]（元），略過小於 MIN_TRADE 的交易
    """
    items = []
    for code, amount, price in zip(assets, np.asarray(trades, float), np.asarray(prices, float)): 
        size = abs(amount)   #絕對值
        if size < MIN_TRADE:  #如果這筆交易金額小於最低門檻，就直接跳過這檔標的
            continue
        fee = max(size * FEE_RATE * FEE_DISCOUNT, MIN_FEE) * multiplier  
        tax = (size * TAX_RATE[asset_type(code)] if amount < 0 else 0.0) * multiplier  #是賣出才計算證交稅
        spread = size * half_spread_rate(code, price) * multiplier
        items.append({"code": code, "amount": float(amount), "price": float(price),
                      "fee": float(fee), "tax": float(tax), "spread": float(spread),
                      "total": float(fee + tax + spread)})
    return items


def trade_cost(trades, prices, assets, multiplier=1.0):
    """一次調倉的成本合計：回傳 {"fee", "tax", "spread", "total"}（元）"""
    items = trade_cost_items(trades, prices, assets, multiplier)
    return {k: sum(i[k] for i in items) for k in ("fee", "tax", "spread", "total")}


def assumptions(assets):
    """回傳成本假設（網頁說明與報告用）"""
    return {
        "capital": CAPITAL,
        "feeRate": FEE_RATE,
        "feeSchedule": FEE_SCHEDULES[FEE_SCHEDULE]["label"],
        "feeDiscount": FEE_DISCOUNT,
        "minFee": MIN_FEE,
        "spreadTicks": SPREAD_TICKS,
        "taxRates": [
            {"code": a, "type": TAX_LABEL[asset_type(a)], "rate": TAX_RATE[asset_type(a)]}
            for a in assets
        ],
    }
