"""
BL_Model.py

【功能說明】
Black–Litterman（BL）投資組合模型實作：
1. 資料切分：資料起始日 ~ ESTIMATION_END（2024-12-31）為估計期，目前為 2018-01 ~ 2024-12（站在 2024 年底的時間點建模，避免前視偏誤）；
   之後的資料（2025-01 ~ 2026-11）不參與估計（樣本外回測改由 walk_forward.py 逐年滾動進行）。
2. 市場均衡先驗：以「策略基準權重」w_mkt 搭配風險趨避係數 δ，反向最佳化得隱含均衡超額報酬
       Π = δ Σ w_mkt
3. 投資人觀點：以挑選矩陣 P、觀點報酬 Q 表達 3 個觀點（1 個絕對、2 個相對）。
4. 信心水準：以 Idzorek (2005) 信心水準法，將 0%~100% 信心轉為觀點不確定性矩陣 Ω
       ω_k = (1 - c_k) / c_k × p_k (τΣ) p_kᵀ        （Walters 封閉解）
5. 貝氏估計：後驗預期報酬
       μ_BL = Π + τΣPᵀ (PτΣPᵀ + Ω)⁻¹ (Q − PΠ)
   （與教科書精度加權形式 [(τΣ)⁻¹ + PᵀΩ⁻¹P]⁻¹[(τΣ)⁻¹Π + PᵀΩ⁻¹Q] 數學等價，程式中會交叉驗證）
6. 最適配置：以「效用最大化」依投資人風險趨避係數 δ_i 求解三型配置
       max  wᵀμ − (δ_i / 2) wᵀΣw     s.t. Σw = 1、0 ≤ w ≤ 40%
   保守 δ=5 / 穩健 δ=2.5（= 市場平均投資人）/ 積極 δ=1.25，每升一級風險容忍度加倍。
   MVO（μ = 歷史平均）與 BL（μ = μ_BL）使用完全相同的 δ_i 與限制條件，差異只來自預期報酬。
7. 敏感度分析：信心水準 0%→100%、δ = 1.5 / 2.5 / 4、τ 的影響。

執行方式：python portfolio/BL_Model.py [--show]
"""

# 1. 模組載入與全域設定
import argparse

import matplotlib
import matplotlib.ticker
import numpy as np
import pandas as pd
import scipy.optimize as solver

# 沿用 MVO 作業的最佳化引擎，確保 MVO 與 BL 在完全相同的限制條件下比較
import Risk_Based_Allocation as rba

import paths

PRICE_FILE = paths.PRICE_FILE
OUT = paths.OUTPUT_BL

TRADING_DAYS = rba.TRADING_DAYS   # 252
RISK_FREE = rba.RISK_FREE         # 1.7% 無風險利率
ESTIMATION_END = "2024-12-31"     # 估計期結束日（建模時間點）

DELTA = 2.5    # 市場風險趨避係數 δ（反推均衡報酬用；文獻常用值，敏感度分析另測 1.5 / 4）
TAU = 0.025    # 先驗不確定性縮放係數 τ（文獻常用值）

# 各風險類型投資人的風險趨避係數 δ_i（效用最大化用）：穩健型 = 市場平均，每升一級風險容忍度加倍
RISK_DELTA = {"conservative": 5.0, "moderate": 2.5, "aggressive": 1.25}

# 策略基準權重（市場均衡先驗）：股 60% / 債 25% / 金 10% / REITs 5%
BENCHMARK = {
    "0050": 0.25, "00662": 0.15, "2330": 0.10, "2882": 0.05, "2412": 0.05,   # 股票 60%
    "00679B": 0.25,                                                         # 債券 25%
    "00635U": 0.10,                                                         # 黃金 10%
    "00712": 0.05,                                                          # REITs 5%
}

# 投資人觀點（站在 2024 年底）
#   type = "absolute"：assets[0] 的年化「總報酬」為 q（程式會扣除無風險利率轉為超額報酬）
#   type = "relative"：assets[0] 的年化報酬比 assets[1] 高 q
VIEWS = [
    {"type": "absolute", "assets": ["00679B"], "q": 0.04, "confidence": 0.50,
     "label": "00679B returns 4%",
     "reason": "Fed 進入降息循環，長天期美債殖利率下行，預期美債20年 ETF 年化報酬約 4%。"},
    {"type": "relative", "assets": ["2330", "2882"], "q": 0.05, "confidence": 0.60,
     "label": "2330 beats 2882 by 5%",
     "reason": "AI 伺服器與先進製程需求強勁，台積電獲利成長預期優於國泰金。"},
    {"type": "relative", "assets": ["00635U", "00712"], "q": 0.03, "confidence": 0.40,
     "label": "00635U beats 00712 by 3%",
     "reason": "各國央行持續購金支撐金價；高利率環境壓抑不動產估值與 REITs 表現。"},
]


# 2. 資料讀取與統計量

def load_prices():
    return pd.read_csv(PRICE_FILE, index_col=0, parse_dates=True)


def load_opens():
    """各標的開盤價（還原價），日期與欄位和 load_prices() 相同；walk-forward 回測的成交價"""
    return pd.read_csv(paths.OPEN_FILE, index_col=0, parse_dates=True)


def estimate_inputs(prices):
    """由價格計算年化歷史平均報酬 μ_hist（MVO 用）與年化共變異數矩陣 Σ"""
    returns = prices.pct_change().dropna()
    return returns.mean() * TRADING_DAYS, returns.cov() * TRADING_DAYS


def benchmark_weights(assets):
    w = pd.Series(BENCHMARK).reindex(assets)
    if w.isna().any():
        raise ValueError(f"基準權重缺少資產：{list(w[w.isna()].index)}")
    if abs(w.sum() - 1) > 1e-9:
        raise ValueError(f"基準權重總和應為 1，目前為 {w.sum():.4f}")
    return w


# 3. Black–Litterman 核心公式

def implied_returns(cov, w_mkt, delta=DELTA):
    """反向最佳化：隱含均衡超額報酬 Π = δ Σ w_mkt"""
    return delta * cov @ w_mkt


def build_views(views, assets):
    """將觀點清單轉為挑選矩陣 P (K×N)、觀點超額報酬向量 Q (K,)、信心水準向量 (K,)"""
    P = np.zeros((len(views), len(assets)))
    Q = np.zeros(len(views))
    conf = np.zeros(len(views))
    for k, v in enumerate(views):
        idx = [assets.index(a) for a in v["assets"]]
        if v["type"] == "absolute":
            P[k, idx[0]] = 1.0
            Q[k] = v["q"] - RISK_FREE          # 總報酬 → 超額報酬（Π 為超額報酬）
        elif v["type"] == "relative":
            P[k, idx[0]], P[k, idx[1]] = 1.0, -1.0
            Q[k] = v["q"]                      # 相對觀點：無風險利率相減後抵銷
        else:
            raise ValueError(f"未知的觀點類型：{v['type']}")
        conf[k] = v["confidence"]
    return P, Q, conf


def idzorek_omega(P, cov, conf, tau=TAU):
    """
    Idzorek 信心水準法（Walters 封閉解）：ω_k = (1 − c_k)/c_k × p_k τΣ p_kᵀ
    c_k = 100% → ω_k = 0（完全相信觀點）；c_k → 0% → ω_k → ∞（完全忽略觀點）
    """
    conf = np.clip(np.asarray(conf, dtype=float), 1e-9, 1.0)
    base = np.diag(P @ (tau * cov) @ P.T)
    return np.diag((1 - conf) / conf * base)


def bl_posterior(pi, cov, P, Q, omega, tau=TAU):
    """後驗預期超額報酬 μ_BL = Π + τΣPᵀ (PτΣPᵀ + Ω)⁻¹ (Q − PΠ)（可處理 Ω 含 0 的情形）"""
    ts = tau * cov
    return pi + ts @ P.T @ np.linalg.solve(P @ ts @ P.T + omega, Q - P @ pi)


def bl_posterior_precision_form(pi, cov, P, Q, omega, tau=TAU):
    """教科書精度加權形式：[(τΣ)⁻¹ + PᵀΩ⁻¹P]⁻¹ [(τΣ)⁻¹Π + PᵀΩ⁻¹Q]（用於交叉驗證，需 Ω 可逆）"""
    inv_ts = np.linalg.inv(tau * cov)
    inv_om = np.linalg.inv(omega)
    return np.linalg.solve(inv_ts + P.T @ inv_om @ P, inv_ts @ pi + P.T @ inv_om @ Q)


def unconstrained_weights(mu_excess, cov, delta=DELTA):
    """無限制條件下的最適權重 w* = (δΣ)⁻¹ μ（允許放空與槓桿，用於理論對照）"""
    return np.linalg.solve(delta * cov, mu_excess)


def run_bl(cov, w_mkt, views, assets, delta=DELTA, tau=TAU, conf=None):
    """執行完整 BL 流程，回傳 Π、μ_BL（皆為超額報酬，numpy 陣列）與中間矩陣"""
    pi = implied_returns(cov, w_mkt, delta)
    P, Q, c = build_views(views, assets)
    if conf is not None:
        c = np.asarray(conf, dtype=float)
    omega = idzorek_omega(P, cov, c, tau)
    mu = bl_posterior(pi, cov, P, Q, omega, tau)
    return {"pi": pi, "mu_bl": mu, "P": P, "Q": Q, "conf": c, "omega": omega}


# 4. 配置（沿用 MVO 的最佳化引擎）

def max_utility(mu, cov, delta, assets, extra_cons=()):
    """
    效用最大化：max wᵀμ − (δ/2) wᵀΣw，限制 Σw = 1、不放空、個股/ETF不超過規定權重
    目標函數為嚴格凹函數 → 解唯一，且隨 δ 連續變化（不會像「目標波動下最大報酬」般跳動）
    """
    m, S = np.asarray(mu, dtype=float), np.asarray(cov, dtype=float)
    n = len(m)
    res = solver.minimize(
        lambda w: -(w @ m - delta / 2 * w @ S @ w),
        x0=np.full(n, 1 / n),
        jac=lambda w: -(m - delta * S @ w),
        bounds=rba.weight_bounds(assets),
        constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1, "jac": lambda w: np.ones(n)}] + list(extra_cons),
        method="SLSQP",
        options={"ftol": 1e-15, "maxiter": 1000},
    )
    if not res.success:
        raise RuntimeError(f"效用最大化失敗：{res.message}")
    return rba.clean_weights(res.x)


def allocations_by_type(mu, cov):
    """依保守 / 穩健 / 積極三種風險趨避係數 δ_i，以效用最大化求最適配置；保守型另加股票類上限"""
    score_of = {t["key"]: t["score"] for t in rba.RISK_TYPES}   # 例：{"conservative": 16.75, ...}
    out = {}
    for k, d in RISK_DELTA.items():
        cons = rba.class_constraints(mu.index, score_of[k])
        w = max_utility(mu.values, cov.values, d, mu.index, extra_cons=cons)
        out[k] = pd.Series(w, index=mu.index)
    return out


def build_model(prices=None, delta=DELTA, tau=TAU, conf=None):
    """建立完整模型（BL 作業分析與測試共用）：回傳估計期統計量、BL 結果與 MVO / BL 配置"""
    if prices is None:
        prices = load_prices()
    est = prices.loc[:ESTIMATION_END]
    mu_hist, cov = estimate_inputs(est)
    assets = list(mu_hist.index)
    w_mkt = benchmark_weights(assets)
    bl = run_bl(cov.values, w_mkt.values, VIEWS, assets, delta, tau, conf)
    pi_total = pd.Series(bl["pi"] + RISK_FREE, index=assets)      # 轉回總報酬，便於與歷史報酬比較
    mu_bl_total = pd.Series(bl["mu_bl"] + RISK_FREE, index=assets)
    return {
        "prices": prices, "est": est, "assets": assets, "cov": cov, "w_mkt": w_mkt,
        "mu_hist": mu_hist, "pi": pi_total, "mu_bl": mu_bl_total, "bl": bl,
        "mvo": allocations_by_type(mu_hist, cov),
        "bl_alloc": allocations_by_type(mu_bl_total, cov),
    }


# 5. 模型驗證

def verify(model):
    """以數學性質檢查實作是否正確，任何一項不成立即中止"""
    cov, w_mkt, assets = model["cov"].values, model["w_mkt"].values, model["assets"]
    bl = model["bl"]
    checks = []

    # (1) 反向最佳化一致性：以 Π 求無限制最適權重，應還原基準權重
    w_back = unconstrained_weights(bl["pi"], cov)
    checks.append(("Π 反推權重 = 基準權重", np.allclose(w_back, w_mkt, atol=1e-10)))

    # (2) 兩種後驗公式等價
    mu_alt = bl_posterior_precision_form(bl["pi"], cov, bl["P"], bl["Q"], bl["omega"])
    checks.append(("兩種 μ_BL 公式等價", np.allclose(mu_alt, bl["mu_bl"], atol=1e-10)))

    # (3) 信心 0% → μ_BL = Π；信心 100% → 觀點被完全滿足 Pμ_BL = Q
    r0 = run_bl(cov, w_mkt, VIEWS, assets, conf=[1e-12] * len(VIEWS))
    r1 = run_bl(cov, w_mkt, VIEWS, assets, conf=[1.0] * len(VIEWS))
    checks.append(("信心 0% → μ_BL = Π", np.allclose(r0["mu_bl"], r0["pi"], atol=1e-8)))
    checks.append(("信心 100% → Pμ_BL = Q", np.allclose(r1["P"] @ r1["mu_bl"], r1["Q"], atol=1e-10)))

    # (4) Idzorek 性質：單一觀點信心 c，權重偏移量 = c × (100% 信心時的偏移量)
    ok = True
    for k, v in enumerate(VIEWS):
        c = v["confidence"]
        w_c = unconstrained_weights(run_bl(cov, w_mkt, [v], assets, conf=[c])["mu_bl"], cov)
        w_1 = unconstrained_weights(run_bl(cov, w_mkt, [v], assets, conf=[1.0])["mu_bl"], cov)
        ok &= np.allclose(w_c - w_mkt, c * (w_1 - w_mkt), atol=1e-10)
    checks.append(("Idzorek：權重偏移 = 信心 × 完全偏移", ok))

    # (5) Idzorek 法下 τ 會抵銷：τ 改變不影響 μ_BL
    r_tau = run_bl(cov, w_mkt, VIEWS, assets, tau=0.1)
    checks.append(("Idzorek 法下 μ_BL 與 τ 無關", np.allclose(r_tau["mu_bl"], bl["mu_bl"], atol=1e-10)))

    # (6) 配置符合限制條件
    ok = all(abs(w.sum() - 1) < 1e-8 and (w >= -1e-9).all() and rba.within_bounds(w, model["assets"])
             for d in (model["mvo"], model["bl_alloc"]) for w in d.values())
    checks.append(("配置權重：總和 1、不放空、不超過權重限制", ok))

    print("\n=== 模型驗證 ===")
    for name, passed in checks:
        print(f"  [{'通過' if passed else '失敗'}] {name}")
    if not all(p for _, p in checks):
        raise AssertionError("模型驗證未通過")


# 6. 敏感度分析

def confidence_sensitivity(model, levels):
    """所有觀點使用相同信心 c，觀察無限制權重 w* 隨 c 的變化"""
    cov, w_mkt, assets = model["cov"].values, model["w_mkt"].values, model["assets"]
    rows = {}
    for c in levels:
        mu = run_bl(cov, w_mkt, VIEWS, assets, conf=[c] * len(VIEWS))["mu_bl"]
        rows[c] = unconstrained_weights(mu, cov)
    return pd.DataFrame(rows, index=assets).T


def delta_sensitivity(prices, deltas):
    rows = []
    for d in deltas:
        m = build_model(prices, delta=d)
        w = m["bl_alloc"]["moderate"]
        r, s, sh = rba.stats(w.values, m["mu_bl"], m["cov"])
        rows.append({"delta": d, **{f"Pi_{a}": m["pi"][a] for a in m["assets"]},
                     **{f"w_{a}": w[a] for a in m["assets"]},
                     "Expected Return": r, "Volatility": s, "Sharpe": sh})
    return pd.DataFrame(rows).set_index("delta")


def investor_delta_path(model, deltas):
    """投資人 δ_i 由高到低（越來越積極）時，MVO 與 BL 配置的變化路徑"""
    cov, assets = model["cov"], model["assets"]
    out = {}
    for name, mu in (("MVO", model["mu_hist"]), ("BL", model["mu_bl"])):
        rows = {}
        for d in deltas:
            w = max_utility(mu.values, cov.values, d, assets)
            rows[d] = {**dict(zip(assets, w)), "Volatility": float(np.sqrt(w @ cov.values @ w))}
        out[name] = pd.DataFrame(rows).T
        out[name].index.name = "investor_delta"
    return out


# 7. 圖表

def plot_delta_path(path, paths):
    """堆疊面積圖：x 軸為投資人 δ（左保守、右積極），比較 MVO 與 BL 配置隨風險偏好的變化"""
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(15, 6), sharey=True)
    palette = plt.get_cmap("tab10").colors
    for ax, (name, df) in zip(axes, paths.items()):
        assets = [c for c in df.columns if c != "Volatility"]
        x = df.index.values
        ax.stackplot(x, (df[assets].values * 100).T, colors=palette[:len(assets)],
                     labels=[f"{a} {rba.ASSET_NAME_EN.get(a, '')}" for a in assets], edgecolor="white", linewidth=0.3)
        for k, d in RISK_DELTA.items():
            ax.axvline(d, color="black", linestyle="--", linewidth=1)
            ax.text(d, 101, k.capitalize(), ha="center", va="bottom", fontsize=9)
        ax.set_xscale("log")
        ax.invert_xaxis()
        ax.set_xticks([8, 5, 4, 2.5, 2, 1.25, 1])
        ax.set_xticklabels(["8", "5", "4", "2.5", "2", "1.25", "1"])
        ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())   # 移除對數軸的 6×10⁰ 等次刻度
        ax.set_xlabel("Investor Risk Aversion δ  (← cautious | aggressive →)")
        ax.set_ylim(0, 100)
        ax.set_title(f"{name}", fontsize=14, fontweight="bold", pad=18)
    axes[0].set_ylabel("Weight (%)")
    axes[1].legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=9)
    fig.suptitle("Allocation Path by Investor Risk Aversion: MVO vs. Black-Litterman", fontsize=15, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path, dpi=300)
    plt.close(fig)


def plot_returns(path, model):
    import matplotlib.pyplot as plt
    df = pd.DataFrame({"Historical Mean (MVO)": model["mu_hist"],
                       "Implied Equilibrium Π": model["pi"],
                       "BL Posterior μ_BL": model["mu_bl"]})
    fig, ax = plt.subplots(figsize=(11, 6))
    x = np.arange(len(df))
    for i, col in enumerate(df.columns):
        ax.bar(x + (i - 1) * 0.27, df[col] * 100, width=0.27, label=col,
               color=["#9ca3af", "#14b8a6", "#1d2e5c"][i])
    ax.axhline(0, color="black", linewidth=0.8)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{a}\n{rba.ASSET_NAME_EN.get(a, '')}" for a in df.index], fontsize=8)
    ax.set_ylabel("Annualized Expected Return (%)")
    ax.set_title("Expected Returns: Historical vs. Equilibrium vs. Black-Litterman", fontsize=14, fontweight="bold")
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)
    ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=300)
    plt.close(fig)


def plot_weights(path, model):
    import matplotlib.pyplot as plt
    cols = {"Benchmark": model["w_mkt"]}
    for t in rba.RISK_TYPES:
        cols[f"MVO\n{t['label']}"] = model["mvo"][t["key"]]
        cols[f"BL\n{t['label']}"] = model["bl_alloc"][t["key"]]
    table = pd.DataFrame(cols)
    fig, ax = plt.subplots(figsize=(13, 7))
    palette = plt.get_cmap("tab10").colors
    bottom = np.zeros(table.shape[1])
    for i, asset in enumerate(table.index):
        vals = table.loc[asset].values * 100
        ax.bar(table.columns, vals, bottom=bottom, color=palette[i % 10], edgecolor="white",
               label=f"{asset} {rba.ASSET_NAME_EN.get(asset, '')}")
        for x, (v, b) in enumerate(zip(vals, bottom)):
            if v >= 4:
                ax.text(x, b + v / 2, f"{v:.0f}%", ha="center", va="center", fontsize=8, color="white", fontweight="bold")
        bottom += vals
    ax.set_ylim(0, 100)
    ax.set_ylabel("Weight (%)")
    ax.set_title("Allocation: Benchmark vs. MVO vs. Black-Litterman", fontsize=15, fontweight="bold")
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=300)
    plt.close(fig)


def plot_confidence(path, sens):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 6))
    palette = plt.get_cmap("tab10").colors
    for i, a in enumerate(sens.columns):
        ax.plot(sens.index * 100, sens[a] * 100, marker="o", markersize=3, color=palette[i % 10],
                label=f"{a} {rba.ASSET_NAME_EN.get(a, '')}")
    ax.axhline(0, color="black", linewidth=0.8)
    ax.set_xlabel("Confidence in All Views (%)")
    ax.set_ylabel("Unconstrained Optimal Weight w* (%)")
    ax.set_title("Sensitivity of BL Weights to View Confidence", fontsize=14, fontweight="bold")
    ax.spines["right"].set_visible(False)
    ax.spines["top"].set_visible(False)
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=300)
    plt.close(fig)


# 8. 主程式

def main():
    parser = argparse.ArgumentParser(description="Black-Litterman 模型")
    parser.add_argument("--show", action="store_true", help="執行完開啟圖表")
    args = parser.parse_args()
    if not args.show:
        matplotlib.use("Agg")
    pd.set_option("display.width", 200)

    model = build_model()
    est, assets, cov, bl = model["est"], model["assets"], model["cov"], model["bl"]
    print(f"估計期：{est.index[0].date()} ~ {est.index[-1].date()}（{len(est)} 個交易日）")
    print(f"δ = {DELTA}，τ = {TAU}，無風險利率 = {RISK_FREE:.2%}，個股上限 = {rba.STOCK_CAP:.0%}、ETF 上限 = {rba.ETF_CAP:.0%}")

    print("\n=== 投資人觀點 ===")
    for k, v in enumerate(VIEWS):
        print(f"  V{k + 1}（{'絕對' if v['type'] == 'absolute' else '相對'}，信心 {v['confidence']:.0%}）"
              f"{v['label']}：{v['reason']}")
    print("\nP 矩陣：")
    print(pd.DataFrame(bl["P"], index=[f"V{k + 1}" for k in range(len(VIEWS))], columns=assets).to_string())
    print(f"Q（超額報酬）：{np.round(bl['Q'], 4)}")
    print(f"Ω 對角線：{np.round(np.diag(bl['omega']), 6)}")

    # 觀點與先驗的差距：先驗隱含的觀點值 PΠ vs 投資人觀點 Q vs 後驗 Pμ_BL
    view_tbl = pd.DataFrame({"Prior PΠ": bl["P"] @ bl["pi"], "View Q": bl["Q"],
                             "Posterior Pμ_BL": bl["P"] @ bl["mu_bl"]},
                            index=[v["label"] for v in VIEWS])
    print("\n=== 觀點：先驗 vs 觀點 vs 後驗（超額報酬）===")
    print(view_tbl.round(4).to_string())

    ret_tbl = pd.DataFrame({"Historical Mean": model["mu_hist"], "Equilibrium Pi": model["pi"],
                            "BL Posterior": model["mu_bl"], "BL - Pi": model["mu_bl"] - model["pi"],
                            "Benchmark Weight": model["w_mkt"]})
    print("\n=== 預期報酬比較（年化總報酬）===")
    print(ret_tbl.round(4).to_string())

    verify(model)

    # 配置與風險報酬
    weights, summary = {}, {}
    for name, alloc, mu in (("MVO", model["mvo"], model["mu_hist"]), ("BL", model["bl_alloc"], model["mu_bl"])):
        for t in rba.RISK_TYPES:
            key = f"{name}_{t['key']}"
            w = alloc[t["key"]]
            r, s, sh = rba.stats(w.values, mu, cov)
            weights[key] = w
            summary[key] = {"Investor Delta": RISK_DELTA[t["key"]], "Expected Return": r,
                            "Volatility": s, "Sharpe Ratio": sh, "Holdings (>1%)": int((w > 0.01).sum())}
    w_star = pd.Series(unconstrained_weights(bl["mu_bl"], cov.values), index=assets)
    weights_tbl = pd.DataFrame({"Benchmark": model["w_mkt"], **weights, "BL_unconstrained": w_star})
    summary_tbl = pd.DataFrame(summary)
    print("\n=== 配置權重 ===")
    print(weights_tbl.map(lambda x: f"{x:.1%}").to_string())
    print("\n=== 預期風險報酬（MVO 用歷史報酬、BL 用後驗報酬各自估算）===")
    print(summary_tbl.round(4).to_string())

    # 敏感度分析
    levels = np.round(np.linspace(0, 1, 11), 2)
    sens_conf = confidence_sensitivity(model, levels)
    sens_delta = delta_sensitivity(model["prices"], [1.5, 2.5, 4.0])
    print("\n=== 敏感度：信心水準 → 無限制權重 w* ===")
    print(sens_conf.map(lambda x: f"{x:.1%}").to_string())
    print("\n=== 敏感度：市場 δ（反推 Π 用）→ Π 與穩健型 BL 配置 ===")
    print(sens_delta.T.round(4).to_string())
    paths = investor_delta_path(model, np.geomspace(8, 1, 25))
    for name, df in paths.items():
        print(f"\n=== 配置路徑：投資人 δ_i → {name} 權重 ===")
        print(df.iloc[::3].map(lambda x: f"{x:.1%}").to_string())

    # 輸出
    ret_tbl.to_csv(OUT / "bl_expected_returns.csv", encoding="utf-8-sig")
    view_tbl.to_csv(OUT / "bl_views.csv", encoding="utf-8-sig")
    pd.concat([weights_tbl, summary_tbl]).to_csv(OUT / "bl_allocation.csv", encoding="utf-8-sig")
    sens_conf.to_csv(OUT / "bl_sensitivity_confidence.csv", encoding="utf-8-sig")
    sens_delta.to_csv(OUT / "bl_sensitivity_delta.csv", encoding="utf-8-sig")
    plot_returns(OUT / "bl_expected_returns.png", model)
    plot_weights(OUT / "bl_allocation_comparison.png", model)
    plot_confidence(OUT / "bl_sensitivity_confidence.png", sens_conf)
    pd.concat(paths, names=["model"]).to_csv(OUT / "bl_allocation_path.csv", encoding="utf-8-sig")
    plot_delta_path(OUT / "bl_allocation_path.png", paths)
    print("\n[檔案輸出] bl_expected_returns / bl_views / bl_allocation / bl_allocation_path / bl_sensitivity_*.csv，"
          "bl_expected_returns.png、bl_allocation_comparison.png、bl_allocation_path.png、bl_sensitivity_confidence.png")

    if args.show:
        import matplotlib.pyplot as plt
        plt.show()


if __name__ == "__main__":
    main()
