"""
bootstrap_hist.py
12/20：網頁「回測驗證」要畫 bootstrap 的抽樣分布小圖，但 robustness.py 只存了摘要（差距、95% 區間、p 值），
沒有存 5,000 次的抽樣結果。這支程式用「和 robustness.py 完全相同的抽樣」（同一個亂數種子、同樣的比較順序）
重跑一次，把每組比較的夏普差距分布切成直方圖存下來，並核對區間與 p 值和 robust_bootstrap.csv 一致。

輸出：output/walkforward/robust_bootstrap_hist.csv（每組比較 × 每個長條：左界、右界、次數）
執行：python portfolio/bootstrap_hist.py（約 30 秒）；之後再跑 export_web_data.py 更新網頁資料
"""
import numpy as np                                   # 直方圖、百分位數
import pandas as pd                                  # 表格處理

import paths                                         # 輸出資料夾
import robustness as rb                              # 同一套 bootstrap（BLOCK、N_BOOT、SEED、block_bootstrap、daily_returns）
import walk_forward as wf                            # run

BINS = 40                                            # 直方圖切幾格
PAIRS = [("BL (ml views)", "BL (none views)"), ("BL (none views)", "MPT"), ("BL (ml views)", "MPT")]   # 順序要和 robustness.bootstrap_tests 一樣


def main():
    results = {}
    for name in ["none", "ml"]:                      # MPT 在任一次 run 的結果裡都有
        results.update(wf.run(view_provider=name)["results"])

    rng = np.random.default_rng(rb.SEED)             # 同一個種子、同樣的比較順序 → 抽到的樣本和 robustness.py 完全一樣
    summary = pd.read_csv(paths.OUTPUT_WF / "robust_bootstrap.csv")
    rows = []
    for a, b in PAIRS:
        diffs = rb.block_bootstrap(rb.daily_returns(results[a]["net"]), rb.daily_returns(results[b]["net"]), rng)
        # 核對：和 robustness.py 存的摘要一致，才代表重現的是同一批抽樣
        ref = summary[(summary["A"] == a) & (summary["B"] == b)].iloc[0]
        low, high, p = np.percentile(diffs, 2.5), np.percentile(diffs, 97.5), float((diffs <= 0).mean())
        assert abs(low - ref["ci_low"]) < 1e-6 and abs(high - ref["ci_high"]) < 1e-6 and abs(p - ref["p_one_sided"]) < 1e-9, \
            f"{a} vs {b} 和 robust_bootstrap.csv 不一致，請先重跑 robustness.py"
        counts, edges = np.histogram(diffs, bins=BINS)
        rows += [{"A": a, "B": b, "left": edges[i], "right": edges[i + 1], "count": int(counts[i])} for i in range(BINS)]
        print(f"{a} vs {b}：95% 區間 {low:+.3f} ~ {high:+.3f}、p = {p:.4f}（與 robust_bootstrap.csv 一致）")

    out = paths.OUTPUT_WF / "robust_bootstrap_hist.csv"
    pd.DataFrame(rows).to_csv(out, index=False, encoding="utf-8-sig")
    print(f"[檔案輸出] {out}")


if __name__ == "__main__":
    main()
