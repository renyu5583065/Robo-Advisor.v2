# Robo-Advisor: KnowToTrade

> 從認識投資人，一路做到真的下單

投資人風險評估 × MPT／Black–Litterman 資產配置 × ML 觀點 × 回測驗證 × 永豐 Shioaji 下單

問卷評出投資人風險類型，再用 Python 最佳化依風險分數產生資產配置，並在同一個風險預算下比較 MPT（歷史平均報酬）與 Black–Litterman（市場均衡＋投資觀點）的建議配置，再用 walk-forward 回測驗證兩種方法過去的表現。選股可隨時更換，流程不變。

## 特色

- **兩階段問卷**：10 題選擇題計算風險分數與類型，6 題開放式問題觀察行為與情緒反應
- **LLM 分析（長庚大學 CGU API）**：第二階段可改由 LLM 評估 7 項行為指標，並附上依據原句；沒有金鑰或呼叫失敗時，退回關鍵字比對
- **MPT 資產配置**：依風險分數設定目標風險，在風險上限內以 `scipy` 最佳化求出權重；標的可替換
- **MPT vs Black–Litterman**：用到最新一天的資料、同一目標波動度下只換預期報酬，並排顯示兩組建議配置；BL 目前只用市場均衡，自動產生的觀點列出供參考
- **回測扣交易成本**：建倉與每次再平衡都扣手續費、證交稅、買賣價差，並排顯示費前／費後績效與「成本加倍」敏感度
- **Walk-forward 回測**：每年底只用當時的資料重新估計，連續檢驗 2022 年起多年的 MPT 與 BL，BL 觀點可由產生器自動產生（目前為動能訊號，之後接機器學習）
- **完整績效指標與交易紀錄**：夏普、Sortino、最大回撤、Calmar、單邊／雙邊換手率，每個指標註明計算標準與前提假設（資料頻率、期間、年化因子）；逐筆列出建倉與再平衡的買賣（零股整數股、當日開盤價成交）與交易後持股、現金，可下載 Excel（三個模型各一個工作表）
- **精簡後端**：只用 Node 內建模組，不需 `npm install`

線上版問卷：<https://robo-advisor-v2.onrender.com/>

部署方式：前端與後端都放在 Render，用 `Dockerfile` 建成同一個 Node + Python 容器；Node 伺服器同時提供 `web/` 靜態檔與 `/api/*`，前端程式不需另設 API 網址。LLM 金鑰（`LLM_API_KEY`）只設在 Render 的環境變數。Render 免費方案閒置後會休眠，第一次請求需等待喚醒。

## Quick Start

需求：Node ≥ 20.12、Python 3（`pip install numpy pandas scipy matplotlib`）

```bash
# 問卷網頁 → http://127.0.0.1:3000
npm start

# 啟用 LLM（長庚大學 CGU API，選用）
cp .env.example .env      # 填入 LLM_API_KEY（到 https://air.cgu.edu.tw/workspace4/LLMAPI/index.php 申請）
npm start                 # 結果頁會標示用的是 LLM 還是關鍵字分析
```

`.env` 可另設 `LLM_BASE_URL`（預設 `https://air.cgu.edu.tw/cgullmapi/v1`）、`LLM_MODEL`（預設 `gpt-6-luna`）。金鑰只存在後端，`.env` 不會被提交。

伺服器預設只監聽 `127.0.0.1:3000`；設定了 `PORT` 或在 Render 上執行時改聽 `0.0.0.0`（也可用 `HOST` 覆寫）。

## 資料流程

![資料流程](docs/data_flow.png)

左側主流程：暱稱 → 10 題選擇題 → 風險上限檢核 → 有效風險分數 → Python 最佳化 → 建議投資組合。
右側行為分析支線：6 題開放式問答 → LLM（或關鍵字備援）→ 行為指標與偏誤警示；目前只顯示與記錄，不影響配置。

## 專案結構

```text
web/                          前端（由 Node 伺服器提供靜態檔）
├─ index.html, css/           單頁問卷介面與樣式
├─ js/                        questions*.js 題目、scoring.js 風險計分、sentiment.js 行為分析、
│                             app*.js 流程控制（app-portfolio.js：MPT vs BL 比較頁）、chart.js 圖表
└─ vendor/chartjs/            Chart.js（本機載入）
server/
├─ server.js                  靜態檔案（web/）+ API，零相依套件
└─ llm.js                     CGU LLM 呼叫（輸出 JSON、格式錯誤重試）
portfolio/                    Python 分析（腳本放最上層，資料與輸出分資料夾）
├─ paths.py                   所有腳本共用的資料夾位置
├─ Return_and_Risk_Analysis.py   ① 清理價格、報酬、共變異數、相關性
├─ MPT_Opportunity_Set_MVP.py    ② MPT：機會集合、MVP、效率前緣
├─ Risk_Based_Allocation.py      ③ MPT：依風險分數／類型求最適配置（/api/portfolio）
├─ BL_Model.py                   ④ Black–Litterman：均衡報酬、觀點、後驗報酬、敏感度
├─ compare.py                    ⑥ 網頁用：用最新資料的建議配置，MPT vs BL（/api/compare）
├─ walk_forward.py               ⑦ Walk-forward 回測：每年底重新估計，MPT vs BL（2022 起）；回測引擎、績效指標也在這裡
├─ views.py                      BL 觀點產生器（walk-forward 用；之後接機器學習）
├─ costs.py                      交易成本模型（手續費、證交稅、買賣價差；參數在檔案頂端）
├─ broker/                       永豐 Shioaji 模擬環境：sj_login.py 登入、sj_snapshot.py 快照（金鑰放 app/.env，僅本機執行）
├─ data/raw/                  各標的原始歷史價格 CSV
├─ data/processed/            clean_prices.csv（收盤價）、clean_open.csv（開盤價，回測成交價）等清理後資料（①產生，其餘腳本讀取）
└─ output/                    analysis/（①圖表）、mpt/（②③）、bl/（④）、walkforward/（⑦）
tests/                        pytest 回歸測試（成本、配置權重、網頁兩頁一致）
docs/                         README 用圖（資料流程）
data/                         問卷紀錄 submissions.json（僅本機，不提交）
Dockerfile                    Node + Python 合併映像，供 Render 部署（前端＋後端）
```

### API

| 路由 | 說明 |
| --- | --- |
| `POST /api/portfolio` | 傳入風險分數，伺服器呼叫 Python 最佳化後回傳 MPT 權重（逾時 30 秒） |
| `POST /api/compare` | 傳入風險分數，回傳用最新資料（估計期 2018-01-02 ~ 資料最後一天）的建議配置：MPT 與 BL 的權重與預期報酬（`mpt`、`bl`）、各標的歷史／均衡／BL 預期報酬、自動產生的觀點與是否採用（`views`、`viewsApplied`）、若採用觀點的配置（`blWithViews`） |
| `POST /api/walkforward` | 傳入風險分數，回傳 walk-forward 回測（每年底重新估計，2022 起）：MPT、BL（只用均衡）、BL（動能觀點）、策略基準的整段與逐年績效（含計算標準與前提假設）、交易成本、交易紀錄、各年權重與觀點事後檢驗（網頁比較頁的歷史驗證，約需數秒） |
| `POST /api/analyze` | 第二階段 LLM 分析；未設 `LLM_API_KEY` 回 503，前端改用關鍵字分析 |
| `POST /api/submissions` | 記錄一份問卷結果（含暱稱） |
| `GET /api/submissions` | 列出已記錄的結果（僅供本機查看） |

## Minimal Example

### 換股後重跑分析

把標的的歷史價格 CSV 放進 `portfolio/data/raw/`（舊的刪掉）。格式：UTF-16、Tab 分隔，需有「年月日」（`YYYYMMDD`）、「開盤價(元)」與「收盤價(元)」欄位（TEJ 還原價），檔名即資產代號。

**資料期間**（目前的 `data/raw/`）：2018-01-02 ~ 2026-11-30，8 檔共同交易日 2,167 天，價格為還原價（含除權息）。各腳本用法如下：

| 用途 | 期間 | 說明 |
| --- | --- | --- |
| 報酬風險分析、MPT（①②③、`/api/portfolio`） | 2018-01-02 ~ 2026-11-30 | 用全部資料 |
| 網頁建議配置（⑥、`/api/compare`） | 2018-01-02 ~ 2026-11-30 | 用到最新一天，決策日 = 資料最後一天 |
| 網頁歷史驗證（⑦、`/api/walkforward`） | 估計期 2018-01-02 ~ 每年底；持有 2022-01-03 ~ 2026-11-30 | 每年底重新估計（擴張視窗） |
| BL 作業分析的估計期（④） | 2018-01-02 ~ 2024-12-31（1,705 天） | 站在 2024 年底、用手寫觀點建模，結束日由 `BL_Model.py` 的 `ESTIMATION_END` 設定 |

起始日取 8 檔都有資料的第一天，換資料後不用改程式；只有要移動建模時間點時才改 `ESTIMATION_END`。

```bash
python portfolio/Return_and_Risk_Analysis.py         # 1. 清理、報酬、共變異數、相關性
python portfolio/MPT_Opportunity_Set_MVP.py          # 2. 機會集合、MVP、效率前緣
python portfolio/Risk_Based_Allocation.py            # 3. 三種風險類型的最適配置
python portfolio/Risk_Based_Allocation.py --score 55 # 　 選用：用風險分數（0–100）算一組
python portfolio/BL_Model.py                         # 4. Black–Litterman 模型（觀點在腳本頂端 VIEWS 調整）
python portfolio/compare.py --score 55               # 6. 用最新資料的建議配置 MPT vs BL（網頁比較頁的同一份計算）
python portfolio/walk_forward.py --score 55          # 7. Walk-forward 回測（--views none|momentum 選觀點產生器）
```

腳本可在任何目錄執行（路徑由 `portfolio/paths.py` 統一管理）。Windows 終端機若出現 `UnicodeEncodeError`，先設 `PYTHONUTF8=1`。

網頁結果的「建議投資組合」不是事先算好的：使用者按下按鈕時，網頁把風險分數送到 `POST /api/compare`，
Node 伺服器呼叫 `python portfolio/compare.py --score <分數> --json`，由 Python 用 `scipy` 即時最佳化後回傳兩組權重；畫面顯示後再呼叫 `POST /api/walkforward` 取得歷史驗證。
BL 是否採用自動產生的觀點由 `compare.py` 的 `APPLY_VIEWS` 決定（目前 `False`：walk-forward 顯示動能觀點沒有改善績效）；之後的機器學習觀點在 walk-forward 勝過只用均衡時，再把 `REFERENCE_VIEWS` 換成新的產生器並設為 `True`。
因此執行網站的環境要有 Python 與 `requirements.txt` 的套件（部署用的 `Dockerfile` 已包含）。

### 分析流程

```text
各檔 CSV ─ 只留共同交易日 ─ 日報酬率 ─ 年化 μ（均值×252）、Σ（共變異數×252）
                                          │
問卷風險分數(0–100) ─ 目標風險 = σ_MVP + 分數/100 × (σ_最大報酬 − σ_MVP)
                                          │
        max μᵀw   s.t.  √(wᵀΣw) ≤ 目標風險,  Σw = 1,                   (SLSQP)
                        0 ≤ w_個股 ≤ 10%,  0 ≤ w_ETF ≤ 40%,
                        保守型另加：Σ w_股票類 ≤ 50%
                                          │
        權重 → allocation_by_risk_type.csv ／ allocation_summary.txt ／ 圖表
```

- **風險分數**（`js/scoring.js`）：10 題各 1–5 分，依權重加權平均（損失承受、提款需求、投資期限各 15%；年齡、資產、收入各 10%；目標、偏好各 7.5%；知識、經驗各 5%），`(平均 − 1) ÷ 4 × 100` 得 0–100 分。
- **投資人類型**：加權平均 < 2.34 保守、< 3.68 穩健、其餘積極。另有兩條「只降不升」上限：客觀能力題的加權平均、以及單題硬性條件（1 年內要用錢、無其他資金又需提款、跌 20% 嚴重影響生活 → 最高穩健型）。
- **三種類型的代表分數**：16.75 / 50.25 / 83.5（各分數區間中點）。
- **類型被上限調降時**：基準風險分數維持不變，但送去最佳化的是「有效分數」＝ `min(基準分數, 最終類型區間的上緣)`（保守 33.5、穩健 67），確保配置與顯示的類型一致。結果頁會顯示兩個分數（`js/scoring.js` 的 `effectiveScore`）。
- **權重上限**（`Risk_Based_Allocation.py` 頂端，MPT、BL、walk-forward 與網頁共用 `weight_bounds()`、`class_constraints()`）：
  - 個股 10%（`STOCK_CAP`）：參考《證券投資信託基金管理辦法》第 10 條第 1 項第 8 款「基金投資單一公司股票不超過淨資產 10%」的精神；機器人理財服務一般散戶，個股不宜集中。Walk-forward 比較過 10%／15%／20%：上限越高報酬越高，但最大回撤沒有改善；回測期間台積電大漲、標的又是事後挑選，回測必然偏好高上限（後見之明偏誤），所以不以回測結果挑參數。
  - ETF 40%（`ETF_CAP`）：ETF 本身已分散，上限比個股寬。
  - 保守型股票類合計 50%（`CONSERVATIVE_STOCK_CAP`，分數 < 33.5 時加上）：避免保守型配置以股票為主（未設限時 MPT 保守型股票占 58%、MVO 保守型 88.7%）。數字不能低於最小變異數組合的股票比例（約 41%），否則低分數會無解。
  - 限制的代價：保守型樣本內預期報酬少約 0.38%/年；個股 10% 讓 walk-forward 積極型 MPT 年化報酬少約 2.8%（相對 20%）。
- **無風險利率**（`RISK_FREE` = 1.70%，五大銀行一年期定期存款固定利率）、**年化天數** 在腳本頂端調整。
- **第二階段**：LLM 對 7 項指標（焦慮、損失規避、自信、從眾、過度自信、確認偏誤、處置效應）各給 1–5 分；關鍵字版則由 3 分起算，命中「提高／降低」關鍵字各 ±0.8。
- **交易成本**（`portfolio/costs.py`）：初始資金 100 萬元；手續費 0.1425% × 折扣，買賣都收，用 `FEE_SCHEDULE` 切換兩種方案：預設為永豐大戶投電子下單（2 折、每筆最低 1 元，先收後退、次月 15 日退回，回測直接用退回後的費用；條件為每月成交 100 萬元以內），保守情境為牌告（不打折、每筆最低 20 元）。出處：[永豐金證券費率](https://www.sinotrade.com.tw/newweb/Fee_Rate/?market=S)（查詢日期 2026-12-06）；證交稅只在賣出時收，個股 0.3%、ETF 0.1%、債券 ETF 停徵（停徵至 2026-12-31，之後需確認）；買賣價差假設為 1 個升降單位（依證交所升降單位規定），每次成交付出半個價差。ETF 管理費已反映在價格中不另扣；市場衝擊因資金規模小忽略不計。價格資料為還原價，升降單位為近似值。換股時要在 `ASSET_TYPE` 補上新代號的稅別。
- **績效指標**（`portfolio/walk_forward.py` 的 `metrics()`、`METRIC_DEFS`）：皆以**日頻**淨值計算，期間為 walk-forward 回測期（目前 2022-01-03 ~ 2026-11-30，1,189 個交易日，約 4.7 年），年化因子 252，除「不計成本」外都是扣交易成本後。

  | 指標 | 計算標準與前提假設 |
  | --- | --- |
  | 累積報酬 | 期末淨值 ÷ 期初淨值 − 1；建倉成本從第一天扣除 |
  | 年化報酬 | 幾何年化：(1 + 累積報酬)^(252 ÷ 交易日數) − 1 |
  | 年化波動 | 日報酬標準差 × √252 |
  | 夏普值 | 日超額報酬的算術平均 ÷ 日報酬標準差 × √252；無風險利率 1.70%（`RISK_FREE`）換成日頻 |
  | Sortino | 日報酬超過 MAR 的平均 ÷ 下行偏差 × √252；MAR = 1.70%（`MAR`，等於 `RISK_FREE`）換成日頻；下行偏差 = √平均(min(r − MAR, 0)²)，高於 MAR 的日子以 0 計入 |
  | 最大回撤 | 日頻淨值相對歷史最高點（含期初）的最大跌幅 |
  | Calmar | 年化報酬 ÷ \|最大回撤\|，同一期間；業界常用 36 個月，本回測期間較短 |
  | 換手率（單邊／每次平均） | Σ\|目標權重 − 漂移後權重\| ÷ 2，分母為再平衡當下的組合淨值，對各次再平衡取平均；不含建倉 |
  | 換手率（單邊／累計） | 各次再平衡的單邊換手率加總 |
  | 換手率（雙邊／累計） | 買進加賣出 = Σ\|Δw\|，等於單邊 × 2 |
  | 換手率（單邊／年化） | 單邊累計 ÷ 回測年數 |

  回測期短於一年時，年化報酬、波動、夏普、Sortino、Calmar、年化換手率都不顯示（GIPS 原則：未滿一年不年化）。
- **成交慣例**（`portfolio/walk_forward.py` 的 `backtest()`）：
  - 決策日（年底）收盤後只用當天以前的資料決定目標權重；建倉、每季再平衡、重新估計都以**當日開盤價**成交。盤中零股 09:10 起撮合，下單時已知開盤價，所以用開盤價決定股數不算偷看未來。
  - **零股整數股**（1 股為單位）：每檔股數 = 無條件捨去（總資產 × 目標權重 ÷ 開盤價）；買不到的零頭留成**現金，不計息**（零頭約占資產 0.1% 以下，屬保守假設）。成本付不出來時，從買進金額最大的那一檔少買 1 股，重算到現金 ≥ 0。
  - 每日淨值 = Σ 股數 × 當日收盤價 + 現金。
  - 價格是 TEJ 還原價（已調整除權息），和當時實際成交價不同；股數、升降單位都是近似值。
  - 和舊做法比較（風險分數 55，扣成本後年化）：從「小數股、前一日收盤成交」改成「整數股」，報酬少 0.003～0.015 個百分點；再改成「當日開盤成交」，再少 0.09～0.21 個百分點（前一日收盤成交有輕微前視偏誤：收盤後才做決定，不可能用同一個收盤價成交）。策略排名不變。
- **再平衡規則比較**（`portfolio/rebalance_compare.py` → `wf_rebalance_compare.csv`）：`backtest(rule=...)` 可切換
  日曆式（每季第一個交易日）、門檻式（任一檔偏離 ±5 個百分點，或目標的相對 ±10%）、混合式（每季檢查、超過 ±5 個百分點才調）；
  偏離用前一日收盤價計算（開盤前就知道）。另可開「不交易區間」：再平衡前先算成本，若風險改善 δ/2 × d′Σd × 0.25 年 × 總資產（d = 實際 − 目標權重，δ = 2.5）
  小於成本就不交易；建倉與每年重新估計不受影響。
  **引擎定版（2026-12-10）：預設日曆式（每季）、不開不交易區間**（`walk_forward.py` 的 `DEFAULT_RULE`、`USE_NO_TRADE`）。
  理由：在 δ = 2.5、好處算一季的設定下，風險改善只有幾元到幾十元，成本幾十到幾百元，不交易區間把所有季度再平衡都擋下，
  等於一年只交易一次，偏離變大（MPT 平均偏離 1.83% → 4.33%）；各規則的扣成本報酬差距很小（0.1～0.5 個百分點），不用回測報酬挑規則。
- **交易紀錄**：建倉與每次再平衡逐檔記錄日期、類型、買賣、交易前／目標權重、交易金額、成交價（當日開盤的還原價）、股數（整數）、手續費、證交稅、價差、成本合計與交易後淨值。網頁上成本率超過 1% 的列會標示（多半是小額交易被最低手續費吃掉）。
- **持股與現金明細**（`wf_holdings.csv`；網頁可下載 Excel）：每次交易後各檔的股數、成交價、市值、權重，以及現金；市值合計 + 現金 = 交易後淨值。權重的分母是扣成本後的交易後淨值，所以個股權重可能比 10% 上限高出不到 0.01 個百分點（目標權重仍 ≤ 10%）。
- 預期報酬用歷史平均，結果高度依賴資料期間，僅供教學，非投資建議。

### Walk-forward 回測（`portfolio/walk_forward.py`）

只用一個切點（例如 2024 年底）建模、回測不到兩年，結果受單一行情影響很大。⑦ 改成逐年滾動：

| 決策日（年底收盤後） | 估計期（擴張視窗） | 持有期 |
| --- | --- | --- |
| 2021-12-30 | 2018-01-02 ~ 2021-12-30 | 2022 |
| 2022-12-30 | 2018-01-02 ~ 2022-12-30 | 2023 |
| 2023-12-29 | 2018-01-02 ~ 2023-12-29 | 2024 |
| 2024-12-31 | 2018-01-02 ~ 2024-12-31 | 2025 |
| 2025-12-31 | 2018-01-02 ~ 2025-12-31 | 2026-01-02 ~ 2026-11-30 |

- 每個決策日只用當天以前的資料重新估計 μ、Σ、風險預算（同網站定義）、BL 均衡報酬與觀點，求出 MPT 與 BL 的目標權重；持有期間每季再平衡，換年時調到新權重（交易紀錄記為「重新估計」）。成本、績效指標、交易紀錄由同一檔的 `backtest()`、`metrics()` 計算。
- 比較策略：1/N、策略基準、MPT、BL（只用均衡 Π）、BL（觀點產生器）。
- 網頁：比較頁的「歷史驗證」區塊（`POST /api/walkforward` → `python portfolio/walk_forward.py --score <分數> --json`），顯示累積報酬圖、整段績效（點指標名稱看計算標準與前提假設）、各年度報酬、交易成本、每年決策的估計期、權重、觀點與事後結果，以及交易紀錄與持股明細（可切換 MPT／BL（只用均衡）／BL（動能觀點）；下載的 Excel 檔內含三個模型，各放一個工作表，由 `web/js/xlsx-writer.js` 在瀏覽器產生，不需外部套件）。
- `BL_Model.py`（④）保留為 BL 作業分析：站在 2024 年底、用手寫觀點建模；網頁不再使用這份結果。原本的單一切點回測 `BL_Backtest.py`（⑤）已於 2026-12-07 刪除，回測引擎併入 `walk_forward.py`，只保留 walk-forward 一種回測。
- **觀點產生器**（`portfolio/views.py`）：介面為 `generate(as_of, prices) -> [view]`，每個觀點含 `q`（預期報酬或差距）與 `confidence`（決定 Ω 的不確定性）。目前有：
  - `none`：不加觀點（對照組）
  - `momentum`：規則式基準。特徵是 12-1 動能；觀點為「動能第 k 名比倒數第 k 名未來 12 個月報酬高 q」；`q` 取決策日以前同一訊號的歷史平均報酬差。校準樣本的 12 個月標籤期間必須在決策日以前結束（purging）。每月一筆樣本、各看 12 個月，相鄰樣本重疊 11 個月，所以有效樣本數 = 樣本數 ÷ 12；命中率先做 Laplace 收縮 `(命中率 × 有效樣本數 + 1) ÷ (有效樣本數 + 2)`，信心 = 2 × 收縮後命中率 − 1（上限 80%）。
  - `ml`：Ridge 模型（`portfolio/ml_views.py`，見下一節）預測 8 檔未來 63 個交易日的相對報酬 → 第 1 名 vs 倒數第 1 名、第 2 名 vs 倒數第 2 名兩組相對觀點。
  - 新增產生器時寫一個函式並登記到 `PROVIDERS`，即可用 `--views <名稱>` 比較；三者並排見 `portfolio/views_compare.py`。
- **目前結果**（風險分數 55，2022-01-03 ~ 2026-11-30，扣成本後；個股上限 10%；零股整數股、當日開盤價成交；`views_compare.py`）：

  | 策略 | 年化報酬 | 夏普 | 最大回撤 |
  | --- | --- | --- | --- |
  | BL（ml 觀點） | 17.34% | 0.907 | −28.05% |
  | BL（只用均衡 Π，= none） | 15.79% | 0.848 | −28.05% |
  | MPT | 14.93% | 0.788 | −27.66% |
  | BL（momentum 觀點，Laplace 收縮後） | 13.78% | 0.728 | −28.00% |

  ML 在 2021、2022 年底不下觀點（決策日重做的今年考試 IC ≤ 0），所以 2022、2023 和 none 相同；2024～2026 各多 2.2～3.4 個百分點。

### 機器學習觀點與微調（`features.py`、`ml_cv.py`、`ml_views.py`、`tuning.py`、`robustness.py`）

> 完整實驗紀錄、每個模型的好壞、定案理由與報告講法：`docs/ml_report.md`

- **特徵**（`features.py`，說明見 `docs/features.md`）：動能 1／3／6／12 個月、63 日波動、252 日最大回撤、50／200 日均線乖離，各加同日 8 檔的橫斷面排名，再加資產類別虛擬變數，共 19 欄。**標籤**：未來 63 個交易日報酬 − 當天 8 檔平均（相對報酬）。
- **驗證**（`ml_cv.py`）：擴張視窗、每年一折（驗證 2021～2026）；purge（訓練樣本的標籤期不能碰到驗證期）＋ embargo 63 天，每折中間空 126 個交易日。指標：每日 Spearman IC 平均、方向命中率、MSE（和全部猜 0 比）。
- **接上 BL**（`ml_views.py`）：每個決策日只用當時以前的資料訓練；q = 一季預測差 × 4；決策日重做一次「今年的考試」，IC ≤ 0 就不下觀點；Ω = 2 × 樣本外 MSE × 4，換成 Idzorek 等效信心 c = τpΣpᵀ ÷ (τpΣpᵀ + Ω)，夾在 0～80%（BL_Model 換回 Ω 時剛好等於這個值）。和 Idzorek 命中率法比較見 `omega_compare.py`：命中率法信心 29～37%，MSE 法只有 1～7%，因為 Ridge 名次有參考價值但數字不準（MSE 比全部猜 0 還大）。
- **定案參數**（2026-12-15，之後不再調）：Ridge、alpha 1.0、標籤 63 天、全部 19 個特徵、2 組觀點、Ω 不縮放（omega_scale 1.0）、信心上限 80%（`ml_views.CONFIG`）。
- **為什麼選這組**：只用 6 折交叉驗證的平均 IC 選，walk-forward 夏普只記錄不挑選（17 筆試驗見 `portfolio/output/trials.csv`，失敗的也記）。
  - alpha 0.1～100 的 IC 都在 0.219～0.221（平原），alpha 1000 平均 0.223 但最差一折變差，依規則不追尖峰；
  - 標籤 21 天 IC 只剩 0.065；拿掉類別欄 IC 降到 0.150；LightGBM 最好也只有 0.128（越簡單越好）；
  - 不看特徵、只記每檔過去平均的「笨方法」IC 0.273，比所有模型都高 → **模型的訊號主要是「哪檔長期比較強」，不是擇時能力**。
- **穩健性**（`robustness.py`）：
  - Ω 乘 0.25～4 倍，夏普在 0.866～0.973 之間平滑變化，**每一個都高於 none（0.848）**；信心上限 50% 或 80% 結果相同（實際信心最高 24%，上限沒有作用）。Ω 越小（越相信 ML）回測越好，但這是用回測挑參數，所以維持用樣本外誤差算出的 1.0。
  - 夏普差距區塊 bootstrap（21 天一塊、5,000 次）：ML vs none 差 0.059，95% 區間 [0.003, 0.132]、單尾 p = 0.02；BL（none）vs MPT 差 0.060，區間 [−0.257, 0.341]、p = 0.42（不顯著）。ML 的差距只來自 3 個持有期，bootstrap 只考慮日報酬的抽樣誤差、沒考慮「只有 3 次決策」的不確定性，結論不要講太滿。
  - 分段：2022 空頭 ML 不下觀點，和 none 相同（−22.5%，MPT −24.1%）；2023～2026 ML 30.8%、none 28.6%、MPT 28.1%、momentum 25.4%。

### 輸出

| 檔案 | 內容 |
| --- | --- |
| `portfolio/data/processed/` | 清理後價格、日報酬、風險報酬表、相關係數、共變異數 |
| `portfolio/output/analysis/` | 相關係數熱圖、風險報酬散佈圖 |
| `portfolio/output/mpt/allocation_by_risk_type.csv` | 各類型權重、報酬、風險、夏普 |
| `portfolio/output/mpt/allocation_summary.txt` | 白話配置建議 |
| `portfolio/output/mpt/efficient_frontier_by_type.png` | 效率前緣與三類型配置點 |
| `portfolio/output/mpt/allocation_comparison.png` | 三類型配置比較 |
| `portfolio/output/mpt/Efficient_Frontier.png`、`MVP_Weights.png` | 機會集合、MVP（無權重上限） |
| `portfolio/output/bl/bl_*.csv`、`bl_*.png` | BL 預期報酬、觀點、配置、敏感度 |
| `portfolio/output/trials.csv` | 12/13 微調紀錄：每組設定的交叉驗證 IC、walk-forward 夏普與一句結論 |
| `portfolio/output/analysis/ridge_cv.csv`、`lgbm_cv.csv`、`omega_compare.csv`、`feature_label_corr.csv` | ML 交叉驗證、Ω 兩種算法比較、特徵與標籤相關 |
| `portfolio/output/walkforward/views_compare*.csv`、`robust_*.csv` | none／momentum／ml 三方比較；Ω 敏感度、bootstrap、分段績效 |
| `portfolio/output/walkforward/wf_*.csv`、`wf_nav.png` | Walk-forward：整段與逐年績效、各決策日權重與預期報酬、觀點與事後檢驗、指標定義、交易紀錄、持股與現金明細（`wf_holdings.csv`）、淨值與圖 |
| `data/submissions.json` | 問卷結果（`POST/GET /api/submissions`，僅本機、不提交） |

## 測試

安裝開發用套件（pytest，不進部署映像檔）並執行，在 `app` 資料夾：

```powershell
..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
..\.venv\Scripts\python.exe -m pytest -v
```

| 測試檔 | 檢查內容 |
| --- | --- |
| `tests/test_costs.py` | 手續費（最低手續費與費率，12/06 手算 286 元）、證交稅只在賣出時收、各類別稅率、小額交易略過 |
| `tests/test_allocation.py` | 個股 10%／ETF 40% 上限、`within_bounds` 會抓出超限、MPT 與 BL 三種風險類型的配置加總為 1 且在上下限內、保守型股票類 ≤ 50% |
| `tests/test_consistency.py` | 同一個風險分數，網頁投資組合頁與比較頁的 MPT 配置相同（分數 15、50、85） |

`pytest.ini` 的 `pythonpath = portfolio` 讓測試可以直接 `import costs`；`pyrefly.toml` 是編輯器（Pyrefly）的對應設定，並關閉 pandas／matplotlib 常見的型別誤判。

## 備註

僅供學校作業繳交使用，非商業用途；問卷題目參考國泰世華銀行「投資屬性分析」。
