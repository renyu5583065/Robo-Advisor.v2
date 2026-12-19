"""
sj_shadow_plan.py
12/15 第 3 課：影子交易的「下單清單」。
  1. 站在最新資料日（TEJ 最後一天），用定案的 BL（ML 觀點）算目標權重 → 和 walk-forward 同一套函式
  2. 用第 1 課抓到的最新報價（中價）把權重換成零股整數股數 → 沿用 12/07 回測引擎的 trade_to_target
  3. 檢查每一筆：股數是不是整數、有沒有超過盤中零股單筆上限、實際權重和目標差多少
輸出：output/shadow_plan.csv（第 4 課下單前，你要逐筆確認這張表）
這支程式不登入 Shioaji、不下單。
"""
import sys                                           # 改 Python 找模組的路徑
from pathlib import Path                             # 處理路徑

import numpy as np                                   # 陣列運算
import pandas as pd                                  # 表格處理

sys.path.append(str(Path(__file__).resolve().parents[1]))   # 往上一層（portfolio/），才找得到下面這些模組
import BL_Model as blm                               # load_prices：TEJ 還原價
import paths                                         # 輸出資料夾
import walk_forward as wf                            # estimate_at（算目標權重）、trade_to_target（換成整數股）

CAPITAL = 100_000                                    # 影子組合的資金（元）；10 萬元讓每檔股數都在零股單筆上限內
SCORE = 55                                           # 風險分數（和 walk-forward 預設一樣）
STRATEGY = "BL (ml views)"                           # 定案的策略
ODD_LOT_MAX = 999                                    # 盤中零股每筆最多 999 股（1000 股以上就是整張）


def target_weights(prices):
    """站在最新資料日，算出 BL（ML 觀點）的目標權重"""
    as_of = prices.index[-1]                         # TEJ 資料的最後一天
    # ---- 填空 1：呼叫 walk-forward 的 estimate_at，算出這一天的計畫 ----
    # 提示：wf.estimate_at(價格, 決策日, 風險分數, 觀點來源)；觀點來源是字串 "ml"
    plan = wf.estimate_at(prices, as_of, SCORE, "ml")
    print(f"決策日 {as_of:%Y-%m-%d}，ML 觀點：")
    for v in plan["views"]:                          # 印出這次的觀點和信心
        print(f"  {v['label']}（信心 {v['confidence']:.1%}）")
    return plan["weights"][STRATEGY]                 # pd.Series：代號 → 權重


def latest_quotes():
    """讀第 1 課的 spread_snapshot.csv，取最後一次抓的中價"""
    snap = pd.read_csv(paths.OUTPUT_ANALYSIS / "spread_snapshot.csv", dtype={"code": str})   # dtype：代號當文字，0050 才不會變成 50
    last = snap[snap["time"] == snap["time"].max()]  # 只留最新那一次（time 最大）
    print(f"報價時間：{last['time'].iloc[0]}")
    return last.set_index("code")["mid"]             # pd.Series：代號 → 中價


def make_plan(weights, quotes):
    """權重 → 零股整數股數，回傳下單清單"""
    codes = list(weights.index)                      # 8 檔代號（順序和權重一樣）
    price = quotes.loc[codes].to_numpy()             # 報價排成同樣順序
    # ---- 填空 2：影子組合從「空手」開始，每檔目前都是 0 股 ----
    shares_before = np.zeros(len(codes), int)
    shares, cash, items = wf.trade_to_target(shares_before, CAPITAL, weights.to_numpy(), price, codes)
    cost = {it["code"]: it["total"] for it in items}  # 代號 → 這筆交易的預估成本（手續費＋稅＋半個價差）

    plan = pd.DataFrame({"code": codes, "target_weight": weights.to_numpy(), "price": price, "shares": shares})
    plan["amount"] = plan["shares"] * plan["price"]  # 預計花多少錢
    # ---- 填空 3：實際權重 = 花的錢 ÷ 總資金 ----
    plan["actual_weight"] = plan["amount"] / CAPITAL
    plan["diff_pp"] = (plan["actual_weight"] - plan["target_weight"]) * 100   # 差幾個百分點（pp）
    plan["est_cost"] = plan["code"].map(cost).fillna(0.0)   # 沒交易的那檔成本是 0
    plan["action"] = np.where(plan["shares"] > 0, "Buy", "-")   # 有股數才要買
    return plan, cash


def check(plan):
    """下單前的檢查：有問題就印出來"""
    ok = True
    # ---- 填空 4：找出股數超過盤中零股上限的列 ----
    # 提示：plan[條件] 可以篩出符合條件的列；條件是「plan["shares"] 和 ODD_LOT_MAX 比大小」，比較符號要用哪一個？
    too_many = plan[plan["shares"] > ODD_LOT_MAX] 
    for _, r in too_many.iterrows():
        print(f"！！ {r['code']} 要買 {r['shares']} 股，超過零股上限 {ODD_LOT_MAX}，要拆成整張＋零股")
        ok = False
    for _, r in plan[plan["diff_pp"].abs() > 1].iterrows():   # 實際權重和目標差超過 1 個百分點
        print(f"注意：{r['code']} 實際權重 {r['actual_weight']:.1%}，目標 {r['target_weight']:.1%}"
              f"（一股 {r['price']:,.1f} 元，整數股買不剛好）")
    return ok


if __name__ == "__main__":
    weights = target_weights(blm.load_prices())
    plan, cash = make_plan(weights, latest_quotes())
    print(plan.round({"target_weight": 4, "actual_weight": 4, "diff_pp": 2, "amount": 0, "est_cost": 1}).to_string(index=False))
    print(f"\n總資金 {CAPITAL:,} 元：買股 {plan['amount'].sum():,.0f} 元、預估成本 {plan['est_cost'].sum():,.0f} 元、剩下現金 {cash:,.0f} 元")
    if check(plan):
        print("檢查通過：股數都在零股上限內")
    out = paths.HERE / "output" / "shadow_plan.csv"
    plan.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[檔案輸出] {out}")
