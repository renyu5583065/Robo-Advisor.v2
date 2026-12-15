"""
views_compare.py
三種 BL 觀點（none／momentum／ml）在同一套 walk-forward（成本、每季再平衡）下的績效對照表。
輸出：output/walkforward/views_compare.csv（整段績效）、views_compare_yearly.csv（各持有期報酬）
"""
import pandas as pd                                  # 表格處理

import paths                                         # 輸出資料夾
import walk_forward as wf                            # run()：跑 walk-forward；metrics()、period_stats()：算績效

PROVIDERS = ["none", "momentum", "ml"]               # 要比較的三種觀點（名字要和 views.PROVIDERS 一樣）
METRICS = ["Annualized Return", "Annualized Volatility", "Sharpe Ratio", "Max Drawdown"]   # 要列出的指標

perf = {}                                            # 整段績效：key = 策略名、value = 指標字典
yearly = {}                                          # 各持有期報酬：key = 策略名、value = Series
for name in PROVIDERS:
    r = wf.run(view_provider=name)                    # 跑一次 walk-forward；提示：迴圈變數
    bl = f"BL ({name} views)"                        # walk_forward 裡 BL 策略的名字，例如 "BL (ml views)"
    # MPT 和 BL (prior only) 不受觀點影響，每次都一樣，順便收進來當對照
    for strategy in ["MPT", "BL (prior only)", bl]:
        res = r["results"][strategy]                 # 這個策略的結果：淨值、成本、交易…
        # metrics(扣成本後淨值, 換手率) → 字典；字典推導式只挑 METRICS 裡的 4 個
        m = wf.metrics(res["net"], res["netStats"]["turnovers"])
        perf[strategy] = {k: m[k] for k in METRICS}
        # period_stats：每個持有期一欄 → .T 轉置成每期一列 → 取 Return 欄
        yearly[strategy] = pd.DataFrame(wf.period_stats(res["net"], r["plans"])).T["Return"]   # 提示：報酬欄的名字

perf = pd.DataFrame(perf).T                          # 每個策略一列、每個指標一欄
yearly = pd.DataFrame(yearly)                        # 每個持有期一列、每個策略一欄

pd.set_option("display.width", 200)                  # 一行最多 200 字元
print("=== 整段績效（扣成本後，2022-01 ～ 2026-11）===")
print(perf.round(4).to_string())
print("\n=== 各持有期報酬（扣成本後）===")
print(yearly.map(lambda x: f"{x:.1%}").to_string())  # map：每格都轉成百分比文字

perf.to_csv(paths.OUTPUT_WF / "views_compare.csv", encoding="utf-8-sig")
yearly.to_csv(paths.OUTPUT_WF / "views_compare_yearly.csv", encoding="utf-8-sig")
print("\n[檔案輸出] output/walkforward/views_compare.csv、views_compare_yearly.csv")