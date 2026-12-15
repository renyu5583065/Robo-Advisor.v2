"""
robustness.py
12/14 微調（二）＋穩健性：定案參數之後，檢查結果是不是「平原」而不是「尖峰」、差距是不是只是運氣。
  1. Ω 敏感度   ：omega_scale（Ω 乘幾倍）× max_confidence（信心上限）→ BL (ml views) 的報酬、夏普、平均信心
  2. bootstrap  ：區塊 bootstrap（每塊 21 個交易日、5,000 次，兩個策略用同一組抽樣）
                  檢定 ML vs none、BL (prior) vs MPT、ML vs MPT 的夏普差距
  3. 分段績效   ：2022 空頭 vs 2023～2026；高波動日 vs 其他日子
輸出（output/walkforward/）：robust_omega.csv、robust_bootstrap.csv、robust_segments.csv
"""
import copy                                          # deepcopy：複製設定字典

import numpy as np                                   # 亂數、陣列運算
import pandas as pd                                  # 表格處理

import ml_views as mv                                # CONFIG
import paths                                         # 輸出資料夾
import walk_forward as wf                            # run、metrics、daily_rate、RISK_FREE、TRADING_DAYS

BLOCK = 21                                           # bootstrap 區塊長度：約一個月（保留報酬的短期自我相關）
N_BOOT = 5000                                        # bootstrap 次數
SEED = 0                                             # 亂數種子（固定才能重現）
OMEGA_SCALES = [0.25, 0.5, 1.0, 2.0, 4.0]            # Ω 乘幾倍：< 1 = 更相信 ML 觀點、> 1 = 更不相信
MAX_CONFS = [0.5, 0.8]                               # 信心上限


def run_ml(cfg, prices=None):
    """用指定設定跑一次 walk-forward（ml 觀點），跑完把 CONFIG 換回原樣"""
    saved = mv.CONFIG
    mv.CONFIG = cfg
    try:
        return wf.run(view_provider="ml", prices=prices)
    finally:
        mv.CONFIG = saved


def omega_sensitivity():
    """Ω 縮放 × 信心上限：每組跑一次 walk-forward"""
    rows = []
    for scale in OMEGA_SCALES:
        for cap in MAX_CONFS:
            cfg = copy.deepcopy(mv.CONFIG)
            cfg.update({"omega_scale": scale, "max_confidence": cap})
            r = run_ml(cfg)
            res = r["results"]["BL (ml views)"]
            m = wf.metrics(res["net"], res["netStats"]["turnovers"])
            confs = [v["confidence"] for p in r["plans"] for v in p["views"]]   # 所有觀點的信心
            rows.append({"omega_scale": scale, "max_confidence": cap,
                         "annual_return": m["Annualized Return"], "sharpe": m["Sharpe Ratio"],
                         "max_drawdown": m["Max Drawdown"],
                         "mean_confidence": float(np.mean(confs)) if confs else 0.0,
                         "max_confidence_used": float(np.max(confs)) if confs else 0.0})
    return pd.DataFrame(rows)


def daily_returns(nav):
    """淨值 → 日報酬（第一天相對初始淨值 1，和 wf.metrics 一樣）"""
    return nav.pct_change().fillna(nav.iloc[0] - 1)


def sharpe(r):
    """年化夏普（和 wf.metrics 同一個公式）：(日報酬 − 日無風險利率) 的平均 ÷ 標準差 × √252"""
    return (r - wf.daily_rate(wf.RISK_FREE)).mean() / r.std() * np.sqrt(wf.TRADING_DAYS)


def block_bootstrap(a, b, rng):
    """配對區塊 bootstrap：a、b 是同一段日期的日報酬，用同一組區塊抽樣，回傳每次的夏普差 (a − b)"""
    a, b = a.to_numpy(), b.to_numpy()
    n = len(a)
    n_blocks = int(np.ceil(n / BLOCK))               # 需要幾塊才湊滿 n 天
    diffs = np.empty(N_BOOT)
    rf = wf.daily_rate(wf.RISK_FREE)
    for i in range(N_BOOT):
        starts = rng.integers(0, n - BLOCK + 1, n_blocks)              # 每塊的起點（隨機）
        idx = (starts[:, None] + np.arange(BLOCK)).ravel()[:n]         # 每塊連續 21 天，接起來截成 n 天
        sa, sb = a[idx], b[idx]
        diffs[i] = ((sa - rf).mean() / sa.std(ddof=1) - (sb - rf).mean() / sb.std(ddof=1)) * np.sqrt(wf.TRADING_DAYS)
    return diffs


def bootstrap_tests(results):
    """三組配對檢定：點估計、95% 信賴區間、單尾 p 值（差距 ≤ 0 的比例）"""
    pairs = [("BL (ml views)", "BL (none views)"), ("BL (none views)", "MPT"), ("BL (ml views)", "MPT")]
    rng = np.random.default_rng(SEED)
    rows = []
    for x, y in pairs:
        ra, rb = daily_returns(results[x]["net"]), daily_returns(results[y]["net"])
        diffs = block_bootstrap(ra, rb, rng)
        rows.append({"A": x, "B": y, "sharpe_A": sharpe(ra), "sharpe_B": sharpe(rb),
                     "diff": sharpe(ra) - sharpe(rb),
                     "ci_low": np.percentile(diffs, 2.5), "ci_high": np.percentile(diffs, 97.5),
                     "p_one_sided": float((diffs <= 0).mean())})
    return pd.DataFrame(rows)


def segment_table(results, prices):
    """分段績效：2022 空頭、2023～2026、高波動日、其他日子（年化報酬與夏普，用日報酬算）"""
    strategies = ["MPT", "BL (none views)", "BL (momentum views)", "BL (ml views)"]
    rets = pd.DataFrame({s: daily_returns(results[s]["net"]) for s in strategies})
    # 高波動日：8 檔等權組合「到前一天為止」63 日波動度（不用當天，避免偷看）落在測試期前 25% 的日子
    ew = prices.pct_change().mean(axis=1)
    vol = ew.rolling(63).std().shift(1) * np.sqrt(wf.TRADING_DAYS)
    vol = vol.reindex(rets.index)
    high = vol >= vol.quantile(0.75)
    segments = {"2022 空頭": rets.index.year == 2022,
                "2023～2026": rets.index.year >= 2023,
                "高波動日（前 25%）": high.to_numpy(),
                "其他日子": ~high.to_numpy()}
    rows = []
    for seg, mask in segments.items():
        sub = rets[mask]
        for s in strategies:
            r = sub[s]
            rows.append({"segment": seg, "strategy": s, "days": len(r),
                         "annual_return": (1 + r).prod() ** (wf.TRADING_DAYS / len(r)) - 1,   # 幾何年化
                         "sharpe": sharpe(r)})
    return pd.DataFrame(rows)


def main():
    pd.set_option("display.width", 220)
    out = paths.OUTPUT_WF

    omega = omega_sensitivity()
    print("=== 1. Ω 敏感度（BL ml views，扣成本後）===")
    print(omega.round(4).to_string(index=False))
    omega.to_csv(out / "robust_omega.csv", index=False, encoding="utf-8-sig")

    results = {}
    for name in ["none", "momentum", "ml"]:          # 定案設定（mv.CONFIG 目前的值）
        r = wf.run(view_provider=name)
        results.update(r["results"])
    prices = r["prices"]

    boot = bootstrap_tests(results)
    print(f"\n=== 2. 夏普差距的區塊 bootstrap（區塊 {BLOCK} 天、{N_BOOT} 次）===")
    print(boot.round(4).to_string(index=False))
    boot.to_csv(out / "robust_bootstrap.csv", index=False, encoding="utf-8-sig")

    seg = segment_table(results, prices)
    print("\n=== 3. 分段績效（扣成本後）===")
    print(seg.pivot(index="segment", columns="strategy", values="sharpe").round(3).to_string())
    print(seg.pivot(index="segment", columns="strategy", values="annual_return").map(lambda x: f"{x:.1%}").to_string())
    seg.to_csv(out / "robust_segments.csv", index=False, encoding="utf-8-sig")
    print("\n[檔案輸出] output/walkforward/：robust_omega.csv、robust_bootstrap.csv、robust_segments.csv")


if __name__ == "__main__":
    main()
