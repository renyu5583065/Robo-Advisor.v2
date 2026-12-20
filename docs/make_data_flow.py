"""
make_data_flow.py
畫 README 用的資料流程圖（docs/data_flow.png）。改了流程後重跑一次即可：

    python docs/make_data_flow.py

圖分成四條泳道（由左到右，照使用者看到的順序）：
  ① 風險評估（瀏覽器）  ② 建議配置與回測（伺服器即時呼叫 Python）
  ③ 資料與模型（本機離線）  ④ 研究成果與實際下單（本機 → 靜態 JSON）
實線箭頭 = 同一條泳道內的流程；虛線折線 = 跨泳道的資料傳遞，走泳道之間的空隙，直書標示傳的是什麼。
"""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).resolve().parent / "data_flow.png"

# 中文字型：Windows 的微軟正黑體，沒有就用 Noto Sans TC；數學符號（≤、−、ᵀ）中文字型沒有，退回 DejaVu
for name in ("Microsoft JhengHei", "Noto Sans TC", "Noto Sans CJK TC"):
    if any(f.name == name for f in font_manager.fontManager.ttflist):
        plt.rcParams["font.family"] = [name, "DejaVu Sans"]
        break
plt.rcParams["axes.unicode_minus"] = False

W = 100                              # 畫布寬（單位自訂，1 單位 = 20 像素）
Y_TOP, Y_BOTTOM = 128, 31            # 畫布上下界
INK = "#2B2B2B"
MUTED = "#6B6B6B"
LANES = [                            # (標題, 副標, 底色, 主色)
    ("① 風險評估", "瀏覽器（web/js）", "#FBEFEC", "#A9524C"),
    ("② 建議配置與回測", "Node 伺服器即時呼叫 Python", "#F7E6E2", "#8E3F3A"),
    ("③ 資料與模型", "本機離線執行（Python）", "#EEF1F5", "#44546A"),
    ("④ 研究成果與實際下單", "本機 → 靜態 JSON（網站不跑 Shioaji）", "#EEF3EC", "#4F6B45"),
]
LANE_X = [1, 26, 51, 76]
LANE_W = 23
INSET = 1.6                          # 方塊離泳道邊的距離；兩個方塊之間留 2×INSET+2 的空隙走跨泳道的線

fig = plt.figure(figsize=(20, (Y_TOP - Y_BOTTOM) / 5), dpi=100)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, W)
ax.set_ylim(Y_BOTTOM, Y_TOP)
ax.axis("off")

ax.text(W / 2, Y_TOP - 2.2, "Robo-Advisor: KnowToTrade 資料流程", ha="center", va="center",
        fontsize=30, fontweight="bold", color=INK)
ax.text(W / 2, Y_TOP - 4.9, "實線：泳道內的流程　　虛線：跨泳道傳遞的資料（直書標示檔名或欄位）　　灰底：網頁畫面",
        ha="center", va="center", fontsize=13, color=MUTED)

for (title, sub, bg, fg), x in zip(LANES, LANE_X):
    ax.add_patch(FancyBboxPatch((x, Y_BOTTOM + 3.2), LANE_W, Y_TOP - Y_BOTTOM - 10.7,
                                boxstyle="round,pad=0,rounding_size=1.2", fc=bg, ec="none", zorder=0))
    ax.text(x + LANE_W / 2, Y_TOP - 9.2, title, ha="center", va="center", fontsize=19, fontweight="bold", color=fg)
    ax.text(x + LANE_W / 2, Y_TOP - 11.4, sub, ha="center", va="center", fontsize=12, color=fg)

BOXES = {}


def box(key, lane, y, h, title, lines, screen=False, dashed=False):
    """在第 lane 條泳道、頂端 y 畫一個方塊"""
    x = LANE_X[lane] + INSET
    w = LANE_W - 2 * INSET
    ax.add_patch(FancyBboxPatch((x, y - h), w, h, boxstyle="round,pad=0,rounding_size=0.6",
                                fc="#ECECEC" if screen else "white", ec=LANES[lane][3], lw=1.8,
                                ls="--" if dashed else "-", zorder=2))
    ax.text(x + w / 2, y - 1.5, title, ha="center", va="center", fontsize=13.5, fontweight="bold",
            color=INK, zorder=3)
    ax.text(x + w / 2, y - 2.9, "\n".join(lines), ha="center", va="top", fontsize=10.8, color=INK,
            linespacing=1.45, zorder=3)
    BOXES[key] = (x, y - h, w, h)


def anchor(key, side, frac=0.5):
    """方塊某一邊上的點；frac 從下（左）往上（右）算"""
    x, y, w, h = BOXES[key]
    return {"top": (x + w * frac, y + h), "bottom": (x + w * frac, y),
            "left": (x, y + h * frac), "right": (x + w, y + h * frac)}[side]


def down(k1, k2, label=None):
    a, b = anchor(k1, "bottom"), anchor(k2, "top")
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=18, lw=1.6, color=INK, zorder=4))
    if label:
        ax.text(a[0] + 0.5, (a[1] + b[1]) / 2, label, ha="left", va="center", fontsize=10, color=INK, zorder=5,
                bbox=dict(fc="white", ec="none", alpha=0.9, pad=1.5))


def elbow(src, src_side, src_frac, dst, dst_side, dst_frac, channel_x, label, color):
    """跨泳道折線：從來源方塊側邊水平走到空隙 channel_x，垂直走到目標高度，再水平接上目標（虛線＋箭頭）"""
    a = anchor(src, src_side, src_frac)
    b = anchor(dst, dst_side, dst_frac)
    style = dict(color=color, lw=1.7, ls=(0, (5, 3)), zorder=4)
    ax.plot([a[0], channel_x, channel_x], [a[1], a[1], b[1]], **style)
    ax.add_patch(FancyArrowPatch((channel_x, b[1]), b, arrowstyle="-|>", mutation_scale=18, lw=1.7,
                                 color=color, ls=(0, (5, 3)), zorder=4))
    ax.text(channel_x, (a[1] + b[1]) / 2, label, rotation=90, ha="center", va="center", fontsize=10,
            color=color, zorder=5, bbox=dict(fc="white", ec="none", alpha=0.95, pad=1.2))


TOP = Y_TOP - 13.5

# ---------- ① 風險評估 ----------
box("nick", 0, TOP, 6.5, "暱稱", ["app-nickname.js", "存 localStorage，可重新測驗預填"])
box("q1", 0, TOP - 10, 12.5, "第一階段：10 題選擇題",
    ["questions.js、scoring.js", "每題 1–5 分 × 權重（加總 100%）", "基準分數＝(平均−1)÷4×100",
     "平均 <2.34 保守、<3.68 穩健", "其餘積極"])
box("cap", 0, TOP - 26, 10, "風險上限檢核（只降不升）",
    ["客觀能力題加權平均", "單題硬性條件（1 年內用錢等）", "有效分數 S_eff＝", "min(基準分數, 類型上緣)"])
box("q2", 0, TOP - 39.5, 8.5, "第二階段：6 題開放式",
    ["questions-phase2.js", "情境題：下跌 20%、朋友獲利、", "看空報告、虧損部位等"])
box("llm", 0, TOP - 51.5, 10, "POST /api/analyze",
    ["server/llm.js → 長庚 CGU LLM", "7 項行為指標 1–5 分＋原句依據", "格式錯誤重試 1 次",
     "失敗或無金鑰 → sentiment.js 關鍵字"])
box("res", 0, TOP - 65, 11, "評估結果頁",
    ["投資人類型＋雷達圖（chart.js）", "行為指標與偏誤警示", "存 localStorage（roboAdvisorProfile）",
     "POST /api/submissions", "→ data/submissions.json（不提交）"], screen=True)
down("nick", "q1")
down("q1", "cap", "基準分數")
down("cap", "q2")
down("q2", "llm", "6 則回答")
down("llm", "res", "指標分數")

# ---------- ② 建議配置與回測 ----------
box("api_c", 1, TOP, 9, "POST /api/compare {score}",
    ["server.js 驗證 0–100、限流", "execFile 呼叫（不經 shell）", "compare.py --score S --json", "逾時 90 秒"])
box("est", 1, TOP - 12.5, 13.5, "walk_forward.estimate_at()",
    ["估計期：資料第一天 ～ 最後一天", "μ_hist、Σ（年化 ×252）", "σ*＝σ_MVP＋S/100×(σ_max−σ_MVP)",
     "BL 先驗 Π＝δΣw_基準", "（δ＝2.5、τ＝0.025）", "ml_views（讀快取）→ 2 組觀點 → μ_BL",
     "今年考試 IC ≤ 0 就不下觀點"])
box("opt", 1, TOP - 29.5, 10, "SLSQP 最佳化（三組同限制）",
    ["max μᵀw　s.t. √(wᵀΣw) ≤ σ*、Σw＝1", "個股 ≤10%、ETF ≤40%", "保守型（S<33.5）股票類 ≤50%",
     "MPT／BL（ML 觀點）／BL（只用均衡）"])
box("page_p", 1, TOP - 43, 7.5, "建議配置頁",
    ["app-portfolio.js：圓環圖、持股清單", "風險類型切換（保守／穩健／積極）", "過去表現四策略對照"],
    screen=True)
box("api_w", 1, TOP - 54, 13.5, "POST /api/walkforward",
    ["walk_forward.py --score S --json", "每年底重新估計（2021～2025 共 5 次）", "每季第一個交易日再平衡",
     "當日開盤價、零股整數股", "costs.py：手續費 2 折、證交稅、半個價差",
     "→ 淨值、績效、交易紀錄、持股"])
box("page_b", 1, TOP - 71, 7.5, "歷史回測頁",
    ["累積報酬圖、整段與逐年績效", "交易成本、每年權重與觀點", "交易紀錄／持股 Excel（xlsx-writer.js）"],
    screen=True)
down("api_c", "est")
down("est", "opt", "μ、Σ、σ*")
down("opt", "page_p", "權重 JSON")
down("page_p", "api_w", "畫完後再載入")
down("api_w", "page_b", "回測 JSON")

# ---------- ③ 資料與模型 ----------
box("raw", 2, TOP, 9.5, "TEJ 還原價（8 檔）",
    ["portfolio/data/raw/*.csv", "UTF-16、Tab 分隔、檔名＝代號", "2018-01-02 ～ 2026-11-30",
     "股票 5 檔、黃金、美債、REITs"])
box("clean", 2, TOP - 13, 10, "Return_and_Risk_Analysis.py",
    ["只留共同交易日（2,167 天）", "→ clean_prices.csv（收盤）", "→ clean_open.csv（開盤）",
     "→ 報酬、共變異數、相關係數"])
box("feat", 2, TOP - 26.5, 10, "features.py",
    ["19 個特徵：動能、波動、回撤、", "均線乖離＋同日排名＋類別", "標籤：未來 63 天報酬 − 8 檔平均",
     "tests/test_features.py 防偷看"])
box("cv", 2, TOP - 40, 10, "ml_cv.py ＋ 三個模型",
    ["每年一折（驗證 2021～2026）", "purge 63 天＋embargo 63 天", "Ridge IC 0.220、LightGBM 0.128",
     "只記平均（naive）0.273"])
box("tune", 2, TOP - 53.5, 10, "tuning.py → trials.csv",
    ["17 組試驗，只用交叉驗證 IC 挑", "定案 ml_views.CONFIG：", "Ridge α＝1、63 天、19 特徵、2 組",
     "Ω＝2×樣本外 MSE×4"])
box("robust", 2, TOP - 67, 11.5, "驗證與穩健性",
    ["views_compare.py：none／momentum／ml", "robustness.py：Ω、bootstrap、分段",
     "bootstrap_hist.py：抽樣分布", "rebalance_compare.py：再平衡規則", "→ output/walkforward/*.csv"])
down("raw", "clean")
down("clean", "feat", "收盤價")
down("feat", "cv", "panel（日期×資產）")
down("cv", "tune")
down("tune", "robust", "定案參數")

# ---------- ④ 研究成果與實際下單 ----------
box("spread", 3, TOP, 9.5, "價差量測（Shioaji 快照）",
    ["sj_spread.py：整股最佳買賣價", "sj_odd_spread.py：盤中零股五檔", "run_spread.bat 排程（10/11/13 點）",
     "→ spread_snapshot／spread_odd.csv"])
box("plan", 3, TOP - 13, 10, "sj_shadow_plan.py",
    ["決策日 2026-11-30、資金 10 萬元", "沿用 estimate_at：BL（ML 觀點）", "trade_to_target → 零股整數股",
     "→ shadow_plan.csv（不登入）"])
box("order", 3, TOP - 26.5, 11, "模擬帳號下單（盤中零股 ROD）",
    ["sj_shadow_order.py：限價＝零股賣價", "sj_shadow_refill.py：賣價＋2 格補單", "送出前逐筆輸入 YES 確認",
     "sj_shadow_status.py 查成交", "→ shadow_orders.csv"], dashed=True)
box("report", 3, TOP - 41, 9.5, "sj_shadow_report.py",
    ["目標 vs 實際持倉、成交率", "實施差額＝延遲＋補單＋執行＋機會", "7 檔全部買齊（12/16～12/18）",
     "→ shadow_execution.csv"])
box("export", 3, TOP - 54, 10.5, "export_web_data.py",
    ["讀 trials、ridge／lgbm_cv、", "views_compare、robust_*、", "bootstrap_hist、shadow_*、spread_*",
     "→ web/data/research.json"])
box("page_r", 3, TOP - 68, 8.5, "ML 觀點／方法驗證／實際下單",
    ["research.js 讀 research.json 畫圖", "方法驗證固定分數 55（事先算好）", "網站只讀檔案，訪客無法下單"],
    screen=True)
down("spread", "plan")
down("plan", "order", "股數＋決策價")
down("order", "report", "成交回報")
down("report", "export")
down("export", "page_r", "research.json")

# ---------- 跨泳道（走泳道之間的空隙） ----------
GAP01 = LANE_X[1] - 0.5             # ① 和 ② 之間
GAP12 = LANE_X[2] - 0.5             # ② 和 ③ 之間
GAP23 = LANE_X[3] - 0.5             # ③ 和 ④ 之間
ROSE, SLATE = "#A9524C", "#44546A"

elbow("cap", "right", 0.5, "api_c", "left", 0.5, GAP01 - 0.9, "S_eff（localStorage）", ROSE)
elbow("res", "right", 0.5, "page_p", "left", 0.5, GAP01 + 0.9, "按「看建議配置」", ROSE)
elbow("clean", "left", 0.7, "est", "right", 0.75, GAP12 + 1.2, "clean_prices.csv", SLATE)
elbow("tune", "left", 0.7, "est", "right", 0.25, GAP12, "ml_views.CONFIG", SLATE)
elbow("clean", "left", 0.2, "api_w", "right", 0.6, GAP12 - 1.2, "clean_open.csv（成交價）", SLATE)
elbow("robust", "right", 0.5, "export", "left", 0.4, GAP23, "output/*.csv", SLATE)

ax.text(W / 2, Y_BOTTOM + 1.6,
        "設計原則：所有估計只用決策日以前的資料（擴張視窗、purge＋embargo）；網頁、回測與影子交易共用同一組函式；"
        "Shioaji 只在本機以模擬帳號執行。",
        ha="center", va="center", fontsize=12, color=MUTED)

fig.savefig(OUT, dpi=100, facecolor="white")
print(f"已輸出 {OUT}")
