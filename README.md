# Robo-Advisor: KnowToTrade

> 從認識投資人，一路做到真的下單

**投資人風險評估 × MPT／Black–Litterman 資產配置 × 機器學習觀點 × Walk-forward 回測 × 永豐 Shioaji 模擬下單**

這是一個完整的機器人理財（robo-advisor）原型：先用兩階段問卷評估投資人的風險承受度與行為偏誤，再依風險分數用 Python 即時最佳化出資產配置；配置模型比較傳統的 MPT（歷史平均報酬）與 Black–Litterman（市場均衡＋投資觀點），其中 BL 的觀點由機器學習模型（Ridge 迴歸）自動產生。整套方法用 walk-forward 回測（每年底只用當時的資料重新估計、扣交易成本、零股整數股）驗證，最後用永豐金證券 Shioaji API 在模擬帳號實際下盤中零股單，量測回測沒有考慮到的執行成本。

- 線上版：<https://robo-advisor-v2.onrender.com/>（Render 免費方案，閒置後會休眠，第一次開啟需等待約 1 分鐘喚醒）
- 資料流程圖：[`docs/data_flow.png`](docs/data_flow.png)（由 [`docs/make_data_flow.py`](docs/make_data_flow.py) 產生）
- 機器學習完整實驗紀錄：[`docs/ml_report.md`](docs/ml_report.md)；特徵說明：[`docs/features.md`](docs/features.md)

---

## 目錄

1. [成果摘要](#1-成果摘要)
2. [資料流程與系統架構](#2-資料流程與系統架構)
3. [網站導覽（六個分頁）](#3-網站導覽六個分頁)
4. [方法說明](#4-方法說明)
   - 4.1 [風險評估問卷](#41-風險評估問卷)
   - 4.2 [資料](#42-資料)
   - 4.3 [資產配置：MPT 與 Black–Litterman](#43-資產配置mpt-與-blacklitterman)
   - 4.4 [機器學習觀點](#44-機器學習觀點)
   - 4.5 [回測引擎](#45-回測引擎)
   - 4.6 [穩健性檢查](#46-穩健性檢查)
   - 4.7 [Shioaji 價差量測與影子交易](#47-shioaji-價差量測與影子交易)
5. [安裝與執行](#5-安裝與執行)
6. [重跑整條分析流程](#6-重跑整條分析流程)
7. [API](#7-api)
8. [專案結構](#8-專案結構)
9. [輸出檔案對照](#9-輸出檔案對照)
10. [測試](#10-測試)
11. [限制與未來工作](#11-限制與未來工作)
12. [備註](#12-備註)

---

## 1. 成果摘要

**回測結果**（風險分數 55，持有期 2022-01-03 ～ 2026-11-30，約 4.7 年；每年底重新估計、每季再平衡、扣交易成本、零股整數股、當日開盤價成交；`views_compare.csv`、`wf_performance.csv`）：

| 策略 | 年化報酬 | 年化波動 | 夏普值 | 最大回撤 |
| --- | --- | --- | --- | --- |
| **BL（ML 觀點）← 網站建議** | **17.34%** | 17.45% | **0.907** | −28.05% |
| BL（只用均衡 Π） | 15.79% | 17.02% | 0.848 | −28.05% |
| MPT（歷史平均報酬） | 14.93% | 17.48% | 0.788 | −27.66% |
| BL（動能觀點，規則式對照組） | 13.78% | 17.53% | 0.728 | −28.00% |
| 1/N 等權重 | 13.85% | 13.96% | 0.879 | −25.44% |
| 策略基準（股 60／債 25／金 10／REITs 5） | 13.85% | 14.33% | 0.859 | −25.67% |

**重點發現**

1. **ML 觀點有用，但要講清楚有用在哪**：BL 加上 ML 觀點後夏普值 0.848 → 0.907；區塊 bootstrap 檢定差距 0.059，95% 區間 [0.003, 0.132]、單尾 p = 0.02。但 BL 是否勝過 MPT 不顯著（p = 0.42）。
2. **模型的訊號主要是「哪幾檔長期比較強」，不是擇時能力**：不看特徵、只記每檔過去平均的笨方法 IC 0.273，比 Ridge（0.220）和 LightGBM（0.128）都高。
3. **越簡單越好**：Ridge alpha 0.1～100 的 IC 都在 0.219～0.221（平原），LightGBM 怎麼調都比 Ridge 差；參數只用交叉驗證選，不用回測選（17 組試驗都記錄在 `output/trials.csv`）。
4. **實際下單的成本主要來自「沒成交」，不是價差**：Shioaji 模擬帳號用 10 萬元買 7 檔零股，實施差額 378 bps，其中 366 bps 是第一天限價掛在賣價、遇上漲沒買到、隔天補單多付的；真正的執行成本是 −7 bps，比回測假設的半個價差還小。

---

## 2. 資料流程與系統架構

![資料流程](docs/data_flow.png)

整個專案分成四條泳道，由左到右就是使用者在網站上看到的順序：

| 泳道 | 在哪裡執行 | 做什麼 | 產出 |
| --- | --- | --- | --- |
| ① 風險評估 | 瀏覽器（`web/js/`） | 暱稱 → 10 題選擇題算風險分數 → 上限檢核得到**有效分數 S_eff** → 6 題開放式問答 → LLM（或關鍵字備援）分析 7 項行為指標 | 投資人類型、S_eff、行為指標（存 `localStorage`，並送 `/api/submissions` 備份） |
| ② 建議配置與回測 | Node 伺服器收到請求後，**即時**呼叫 Python | `/api/compare`：用到最新一天的資料估計 μ、Σ、目標波動 σ*、BL 均衡報酬 Π 與 ML 觀點，用 SLSQP 求三組權重；`/api/walkforward`：同一套方法每年重做一次的歷史回測 | 建議配置頁、歷史回測頁（含 Excel 下載） |
| ③ 資料與模型 | 本機離線（Python） | TEJ 還原價清理 → 特徵工程 → 時間序列交叉驗證 → 微調定案 → 穩健性檢查 | `clean_prices.csv`、`clean_open.csv`、`ml_views.CONFIG`、`output/**/*.csv` |
| ④ 研究成果與實際下單 | 本機（Shioaji 只在這裡執行） | 價差量測、影子交易下單清單、模擬帳號下單與補單、執行分析；最後把所有研究 CSV 匯出成一份 JSON | `web/data/research.json` → ML 觀點／方法驗證／實際下單三個分頁 |

**兩種資料路徑**

- **即時計算**（泳道 ②）：每個使用者的風險分數不同，所以「建議配置」和「歷史回測」不是事先算好的。瀏覽器送出分數 → `server.js` 用 `execFile`（不經 shell，分數已驗證是 0–100 的數字）執行 `python portfolio/compare.py --score <分數> --json` → Python 在 1～3 秒內完成最佳化並印出 JSON → 回到瀏覽器畫圖。
- **結果快取**（12/20）：同一個分數的結果永遠一樣，所以「保守 17／穩健 50／積極 84」三個代表分數由 `portfolio/precompute_web.py` 先算好（`portfolio/output/web_cache/`），伺服器直接讀檔回傳，切換風險類型不必跑 Python；其他分數第一次跑 Python 後記在伺服器記憶體裡。另外第一階段問卷一做完，網頁就在背景先算使用者自己的分數，回答第二階段的幾分鐘內就會算好。
- **事先算好的靜態檔**（泳道 ④）：ML 交叉驗證、17 組微調、bootstrap 5,000 次重抽樣、Shioaji 下單結果都很花時間或只能在本機跑，因此離線算好後由 `export_web_data.py` 寫成 `web/data/research.json`，網站只讀這個檔。**網站本身完全不會登入 Shioaji，訪客無法觸發下單。**

**一次「看建議配置」請求的順序**

```mermaid
sequenceDiagram
    participant B as 瀏覽器（app-portfolio.js）
    participant N as Node（server/server.js）
    participant P as Python（portfolio/）
    B->>B: 從 localStorage 讀 S_eff（沒做問卷就用三種類型的代表分數）
    B->>N: POST /api/compare {score}
    N->>N: 驗證 0–100、每 IP 每分鐘 60 次限流
    N->>P: compare.py --score S --json（逾時 90 秒）
    P->>P: 讀 clean_prices.csv → estimate_at()：μ、Σ、σ*、Π、ML 觀點（讀快取）→ SLSQP
    P-->>N: JSON（MPT、BL（ML 觀點）、BL（只用均衡）的權重與預期報酬）
    N-->>B: 200 JSON
    B->>B: 畫圓環圖與持股清單
    B->>N: POST /api/walkforward {score}
    N->>P: walk_forward.py --score S --json
    P->>P: 5 個決策日重新估計 → backtest()（開盤價、整數股、成本）→ metrics()
    P-->>N: JSON（淨值、績效、逐年報酬、交易紀錄、持股）
    N-->>B: 200 JSON → 歷史回測頁、過去表現對照表
```

**設計原則**

1. **不偷看未來**：每個決策日只用當天收盤以前的資料估計；ML 訓練樣本的標籤期必須在決策日以前結束（purge），交叉驗證再加 embargo；`tests/test_features.py` 用「截斷資料後特徵不變」來檢查。
2. **同一套函式**：網站建議配置、walk-forward 回測、Shioaji 下單清單都呼叫 `walk_forward.estimate_at()`，權重上限都來自 `Risk_Based_Allocation.weight_bounds()`，成本都來自 `costs.py`。`tests/test_consistency.py` 確認兩個入口算出的 MPT 相同。
3. **參數不用回測挑**：個股上限、再平衡規則、ML 超參數都依事先講好的理由或交叉驗證決定；回測結果只記錄、不拿來選（避免對回測過度擬合）。
4. **金鑰不進版本控制**：`LLM_API_KEY`、`SJ_API_KEY`、`SJ_SEC_KEY` 只放 `.env`（已在 `.gitignore`）；含證券帳號的 Shioaji 原始回報 `shadow_events.csv` 也不提交。

---

## 3. 網站導覽（六個分頁）

頁首下方有六個分頁（`app-tabs.js`），網址的 `#hash` 會跟著分頁改變，可以直接分享某個分頁的網址。左側「專案流程」可以點，跳到對應分頁，並展開該分頁的段落清單。

| 分頁 | 網址 | 內容 | 資料來源 |
| --- | --- | --- | --- |
| 風險評估 | `#assess` | 暱稱 → 風險問卷 → 行為問卷 → 評估結果（步驟條標示目前在哪一步）；結果頁有投資人類型、兩張雷達圖、行為指標與偏誤警示，並註明行為分析是 LLM 還是關鍵字、用哪個模型 | 瀏覽器計分；`/api/analyze`；`/api/submissions` |
| 建議配置 | `#portfolio` | 你的建議配置（BL＋ML 觀點）與 MPT 並排的圓環圖、持股清單、預期報酬／波動／夏普；可切換「我的分數／保守／穩健／積極」；「過去表現」四策略對照表 | `/api/compare`、`/api/walkforward` |
| ML 觀點 | `#ml` | 三種方法的預測能力（IC）、每年的驗證結果、17 組微調與定案參數、每年產生的觀點與事後是否猜對、目前的觀點 | `research.json` |
| 歷史回測 | `#backtest` | 用你的分數做 walk-forward：累積報酬圖、整段績效（點指標名稱看計算標準）、各年度報酬、交易成本、每年權重與觀點、交易紀錄與持股明細（可下載 Excel，三個模型各一個工作表） | `/api/walkforward` |
| 方法驗證 | `#method` | 為什麼 BL 要加 ML 觀點：none／momentum／ml 三種觀點比較、各年度報酬、bootstrap 抽樣分布、分段夏普值、Ω 敏感度（固定分數 55，事先算好） | `research.json` |
| 實際下單 | `#shioaji` | 四天下單流程圖、委託與成交紀錄、目標 vs 實際權重、實施差額拆解、價差「假設 vs 實際」、Shioaji 終端截圖 | `research.json`、`web/img/` |

---

## 4. 方法說明

### 4.1 風險評估問卷

**第一階段：10 題選擇題**（`web/js/questions.js`、`scoring.js`；題目參考國泰世華銀行「投資屬性分析」）

每題 5 個選項，1 分最保守、5 分最積極，依權重加權平均：

| 構面 | 權重 | 客觀能力題 | 單題硬性上限 |
| --- | --- | --- | --- |
| 投資期限 | 15% | ✓ | 1 年內要動用 → 最高穩健型 |
| 損失承受能力 | 15% | ✓ | 下跌 20% 嚴重影響生活 → 最高穩健型 |
| 提款需求 | 15% | ✓ | 沒有備用金、必須從此帳戶提款 → 最高穩健型 |
| 年齡 | 10% | ✓ | |
| 收入 | 10% | ✓ | |
| 資產 | 10% | ✓ | |
| 投資目標 | 7.5% | | |
| 風險偏好 | 7.5% | | |
| 金融商品知識 | 5% | | |
| 投資經驗 | 5% | | |

權重的理由：決定「賠不賠得起」的硬性條件最重；年齡、資產、收入是財務緩衝；主觀意向次之；知識與經驗只作輔助。

**計分步驟**

1. 加權平均 `avg`（1～5）→ **基準分數** `= (avg − 1) ÷ 4 × 100`（0～100）。
2. 初判類型：`avg < 2.34` 保守型、`< 3.68` 穩健型、其餘積極型（換成 0～100 分就是 33.5 與 67）。
3. **兩條「只降不升」的上限**：
   - 客觀能力上限：6 題客觀能力題另算加權平均，對應的類型就是上限（防止「很想冒險但其實賠不起」）。
   - 單題硬性上限：上表三種情況任一成立，最高只能是穩健型（防止致命條件被其他題的高分稀釋）。
4. **有效分數** `S_eff = min(基準分數, 最終類型區間上緣)`：類型被調降時，送去最佳化的分數夾在最終類型的區間內（保守 ≤ 33.5、穩健 ≤ 67），確保配置與顯示的類型一致。結果頁同時顯示兩個分數。
5. 三種類型的代表分數（區間中點）：保守 16.75、穩健 50.25、積極 83.5；「建議配置」頁的類型切換按鈕用這三個分數。

**第二階段：6 題開放式情境題**（`questions-phase2.js`）

| 情境 | 主要觀察的指標 |
| --- | --- |
| 市場大跌時的反應 | 損失規避、焦慮 |
| 面對市場波動時的感受 | 焦慮、自信 |
| 看到別人獲利時 | 從眾、過度自信 |
| 對自身投資判斷的評估 | 自信、過度自信 |
| 面對反面意見時 | 確認偏誤、過度自信 |
| 套牢時的處理 | 處置效應、損失規避 |

作答時只顯示中性的情境標題，指標名稱到結果頁才揭曉，避免填答者產生防備心。每題附 4 個範例回答，方便示範。

- **LLM 分析**（`server/llm.js`，長庚大學 CGU LLM API，OpenAI 相容的 `/responses`）：把 6 則回答一起送出，要求只輸出 JSON：7 項指標各 1–5 分、依據原句（120 字內）、信心度 high／medium／low。Prompt 中明訂每個分數的定義、要注意否定語境（「我不會賣」不是損失規避），並把回答包在 `<answer>` 標籤內、聲明其中的指令一律忽略（防 prompt injection）。回傳後逐欄驗證，格式不對重試 1 次。
- **關鍵字備援**（`web/js/sentiment.js`）：沒設金鑰、限流、逾時或 LLM 失敗時自動使用；每項指標從 3 分起算，命中「提高／降低」關鍵字各 ±0.8。
- 行為指標**只顯示與記錄、不改變配置**：問卷只有 6 題，用來調整資產配置的證據不足。

### 4.2 資料

| 項目 | 內容 |
| --- | --- |
| 來源 | TEJ 還原股價（已調整除權息），`portfolio/data/raw/<代號>.csv`，UTF-16、Tab 分隔，欄位「年月日」（YYYYMMDD）、「開盤價(元)」、「收盤價(元)」 |
| 期間 | 2018-01-02 ～ 2026-11-30，8 檔共同交易日 **2,167 天**（起始日自動取 8 檔都有資料的第一天） |
| 清理 | `Return_and_Risk_Analysis.py`：合併成寬表、只留共同交易日、缺值最多向前填 5 天 |

**8 檔標的**（`Risk_Based_Allocation.py` 的 `ASSET_CLASS`、`ASSET_NAME`）

| 代號 | 名稱 | 類別 | 證交稅 | 權重上限 | 策略基準權重 |
| --- | --- | --- | --- | --- | --- |
| 0050 | 元大台灣50 | 股票（ETF） | 0.1% | 40% | 25% |
| 00662 | 富邦NASDAQ | 股票（ETF） | 0.1% | 40% | 15% |
| 2330 | 台積電 | 股票（個股） | 0.3% | 10% | 10% |
| 2882 | 國泰金 | 股票（個股） | 0.3% | 10% | 5% |
| 2412 | 中華電 | 股票（個股） | 0.3% | 10% | 5% |
| 00679B | 元大美債20年 | 債券 | 停徵 | 40% | 25% |
| 00635U | 元大S&P黃金 | 黃金 | 0.1% | 40% | 10% |
| 00712 | 復華富時不動產 | 不動產（REITs） | 0.1% | 40% | 5% |

**為什麼用 TEJ 還原價而不是 Shioaji 的歷史 K 棒**：`broker/sj_compare_tej.py` 比對兩者的日收盤價，Shioaji 是原始價，遇到除權息、分割時價格會跳動，直接算報酬會把配息當成虧損（`output/analysis/sj_vs_tej_*.csv`）。

**換股**：把新標的的 CSV 放進 `data/raw/`（舊的刪掉），在 `Risk_Based_Allocation.py` 的 `ASSET_CLASS`／`ASSET_NAME`、`costs.py` 的 `ASSET_TYPE`、`BL_Model.py` 的 `BENCHMARK` 補上新代號，再照 [第 6 節](#6-重跑整條分析流程) 重跑。

### 4.3 資產配置：MPT 與 Black–Litterman

網站採「**同風險、換報酬**」的比較：兩個模型用同一個 Σ、同一個目標波動度、同一組限制，**唯一的差別是預期報酬 μ**（`walk_forward.estimate_at()`）。

```text
各檔收盤價 ─ 日報酬 ─ 年化 μ_hist（均值 × 252）、Σ（共變異數 × 252）
                                   │
目標波動 σ* = σ_MVP + S_eff/100 × (σ_最大報酬 − σ_MVP)          ← 風險分數只決定 σ*
                                   │
          ┌────────── MPT：μ = μ_hist（歷史平均報酬）
   μ ─────┤
          └────────── BL ：μ = μ_BL（市場均衡 Π ＋ ML 觀點）
                                   │
   max μᵀw   s.t.  √(wᵀΣw) ≤ σ*,  Σw = 1,  0 ≤ w_個股 ≤ 10%,  0 ≤ w_ETF ≤ 40%     (scipy SLSQP)
                   保守型（S_eff < 33.5）另加：Σ w_股票類 ≤ 50%
```

- σ_MVP：最小變異數組合的波動；σ_最大報酬：在權重上限內預期報酬最高組合的波動。分數 0 → MVP，分數 100 → 最高報酬組合，中間線性內插，所以每個分數都落在效率前緣上。
- 無風險利率 `RISK_FREE` = 1.70%（五大銀行一年期定存固定利率），年化天數 252。

**Black–Litterman**（`BL_Model.py`、`ml_views.py`）

| 步驟 | 公式 | 設定 |
| --- | --- | --- |
| 市場均衡先驗 | Π = δ Σ w_基準 | δ = 2.5（市場風險趨避係數，文獻常用值）；w_基準 = 股 60／債 25／金 10／REITs 5（台股市值無法代表這 8 檔的「市場」，所以用策略基準） |
| 觀點 | P（挑選矩陣）、Q（觀點報酬） | ML 產生 2 組相對觀點：「第 1 名比倒數第 1 名多 q」「第 2 名比倒數第 2 名多 q」 |
| 觀點不確定性 | Ω = 2 × 樣本外 MSE × 4 | 換成 Idzorek 等效信心 c = τpΣpᵀ ÷ (τpΣpᵀ + Ω)，夾在 0～80% |
| 後驗報酬 | μ_BL = Π + τΣPᵀ(PτΣPᵀ + Ω)⁻¹(Q − PΠ) | τ = 0.025；程式中和精度加權形式交叉驗證過 |

**權重上限的理由**（`Risk_Based_Allocation.py` 頂端，MPT、BL、回測、網頁、下單清單共用 `weight_bounds()`、`class_constraints()`）

- **個股 10%**（`STOCK_CAP`）：參考《證券投資信託基金管理辦法》第 10 條「基金投資單一公司股票不超過淨資產 10%」的精神；機器人理財服務一般散戶，個股不宜集中。比較過 10%／15%／20%：上限越高報酬越高，但最大回撤沒有改善；回測期間台積電大漲、標的又是事後挑選，回測必然偏好高上限（後見之明偏誤），所以不以回測結果挑參數。代價：積極型 MPT 年化報酬少約 2.8%（相對 20%）。
- **ETF 40%**（`ETF_CAP`）：ETF 本身已分散，上限比個股寬。
- **保守型股票類合計 50%**（`CONSERVATIVE_STOCK_CAP`）：未設限時 MPT 保守型股票占 58%，不符合保守型的直覺。數字不能低於 MVP 的股票比例（約 41%），否則低分數會無解。代價：保守型樣本內預期報酬少約 0.38%/年。

**目前的建議配置**（風險分數 55、資料截至 2026-11-30；`python portfolio/compare.py --score 55`）

| 代號 | MPT | BL（ML 觀點，建議） | BL（只用均衡，對照） |
| --- | --- | --- | --- |
| 0050 | 36.9% | 35.3% | 36.9% |
| 00635U | 21.6% | 8.4% | 7.1% |
| 00662 | 17.4% | 17.1% | 17.9% |
| 00679B | 3.2% | 16.9% | 18.1% |
| 00712 | 0.0% | 3.6% | 6.3% |
| 2330 | 10.0% | 10.0% | 10.0% |
| 2412 | 10.0% | 0.0% | 0.0% |
| 2882 | 0.9% | 8.6% | 3.7% |

目標波動 15.36%。ML 觀點：2882 > 00679B（等效信心 1.7%）、0050 > 00712（2.0%）。MPT 的預期報酬（18.5%）直接來自過去 9 年的平均，追逐過去的贏家（黃金、中華電）；BL 從均衡出發，配置比較分散、更接近基準。

> `BL_Model.py`（④）是**作業用的 BL 單點分析**：站在 2024 年底、用 3 個手寫觀點（美債 4%、台積電勝國泰金 5%、黃金勝 REITs 3%），另外做信心水準、δ、τ 的敏感度分析與三型效用最大化配置（δ_i = 5／2.5／1.25）。網站不使用這份結果。

### 4.4 機器學習觀點

> 完整的實驗紀錄、每個模型的優缺點、定案理由與報告講法見 [`docs/ml_report.md`](docs/ml_report.md)。

**問題設計**

| 項目 | 設定 | 理由 |
| --- | --- | --- |
| 預測目標（標籤） | 未來 63 個交易日報酬 − 當天 8 檔平均（**相對報酬**） | 63 天 = 一季，和再平衡頻率一致；BL 用的是「A 比 B 好」的相對觀點，不需要預測大盤 |
| 特徵（19 欄，`features.py`） | 8 個原始值：動能 1／3／6／12 個月、63 日波動、252 日最大回撤、50／200 日均線乖離；8 個同日橫斷面排名；3 個資產類別虛擬變數 | 說明見 [`docs/features.md`](docs/features.md)；特徵只用當天（含）以前的價格 |
| 資料形狀 | panel 長表：index =（日期, 資產），每列是某天某一檔 | 8 檔一起訓練，樣本數 ×8 |

**驗證架構**（`ml_cv.py`）

- 擴張視窗、每年一折，驗證年 2021～2026 共 6 折。
- **purge**：訓練樣本的標籤期（樣本日 → 之後 63 天）碰到驗證期就刪掉；**embargo**：再多空 63 天（特徵有自我相關）。每折訓練期和驗證期之間空 126 個交易日。`tests/test_ml_cv.py` 檢查每一折都沒有重疊。
- 指標：每日 Spearman **IC**（8 檔預測排名和實際排名的相關，取平均）、方向命中率、MSE（和「全部猜 0」比）。

**模型比較**（6 折平均）

| 模型 | 平均 IC | 結論 |
| --- | --- | --- |
| 只記每檔過去平均（naive，`naive_baseline.py`） | **0.273** | 不看特徵也能排出「誰長期比較強」→ 模型的訊號主要來自這裡 |
| **Ridge 嶺迴歸**（`ml_ridge.py`，定案） | 0.220 | 係數穩定，對高度相關的特徵（mom_6m 與 ma_gap_200 相關 0.94）特別有用 |
| LightGBM 淺層樹（`ml_lgbm.py`） | 0.128 | 怎麼調都比 Ridge 差；8 檔、幾千筆樣本，樹模型容易過度擬合 |

**接上 BL**（`ml_views.py` → `views.py` 的 `ml` 產生器）

1. 站在決策日，只用「標籤已揭曉」的樣本訓練（`features.training_rows`），預測 8 檔的相對報酬，由強到弱排序。
2. 第 1 vs 倒數第 1、第 2 vs 倒數第 2 → 兩組相對觀點，q = 一季預測差 × 4（年化）。
3. 站在決策日重做一次「今年的考試」（purge＋embargo）：**IC ≤ 0 就不下觀點**（2021、2022 年底都不下，所以 2022、2023 和只用均衡相同）。
4. Ω = 2 × 今年考試的樣本外 MSE × 4，換成 Idzorek 等效信心（定案設定下實際信心只有約 1～7%：Ridge 排名有參考價值但數字不準，MSE 比全部猜 0 還大）。`omega_compare.py` 比較過用命中率算信心的 Idzorek 法（29～37%）。

**微調與定案**（`tuning.py` → `output/trials.csv`，17 組試驗，失敗的也記錄）

- **挑選規則（先講好再看結果）**：只用交叉驗證平均 IC 選；差距 < 0.01 時選最差一折較好、較簡單的那組；walk-forward 夏普只記錄、不挑（只有 3 個有觀點的年份，用它挑等於對回測過度擬合）。
- **定案（2026-12-15）**：`ml_views.CONFIG` = Ridge、alpha 1.0、標籤 63 天、全部 19 個特徵、2 組觀點、Ω 不縮放、信心上限 80%。
- 試驗重點：alpha 0.1～100 的 IC 都在 0.219～0.221（平原），alpha 1000 平均 0.223 但最差一折變差，依規則不追尖峰；標籤改 21 天 IC 只剩 0.065；拿掉類別欄 IC 降到 0.150；LightGBM 最好只有 0.128。

**規則式對照組 `momentum`**（`views.py`）：12-1 動能第 k 名 vs 倒數第 k 名，q 取決策日以前同一訊號的歷史平均報酬差；樣本每月一筆、各看 12 個月、相鄰重疊 11 個月，所以有效樣本數 = 樣本數 ÷ 12，命中率先做 Laplace 收縮 `(命中率 × 有效樣本數 + 1) ÷ (有效樣本數 + 2)`，信心 = 2 × 收縮後命中率 − 1（上限 80%）。回測反而比不下觀點差（夏普 0.728）。

新增觀點產生器：寫一個 `generate(as_of, prices) -> [view]` 函式登記到 `views.PROVIDERS`，即可用 `walk_forward.py --views <名稱>` 比較；網站使用哪一個由 `walk_forward.WEB_VIEWS`（目前 `ml`）與 `compare.APPLY_VIEWS`（目前 `True`）決定。

### 4.5 回測引擎

**Walk-forward（滾動式樣本外回測，`walk_forward.py`）**

| 決策日（年底收盤後） | 估計期（擴張視窗） | 持有期 |
| --- | --- | --- |
| 2021-12-30 | 2018-01-02 ～ 2021-12-30 | 2022 |
| 2022-12-30 | 2018-01-02 ～ 2022-12-30 | 2023 |
| 2023-12-29 | 2018-01-02 ～ 2023-12-29 | 2024 |
| 2024-12-31 | 2018-01-02 ～ 2024-12-31 | 2025 |
| 2025-12-31 | 2018-01-02 ～ 2025-12-31 | 2026-01-02 ～ 2026-11-30 |

每個決策日只用當天以前的資料重新估計 μ、Σ、σ*、Π 與觀點，求出各策略目標權重；持有期間每季第一個交易日再平衡，換年時調到新權重（交易紀錄記為「重新估計」）。比較策略：1/N、策略基準、MPT、BL（只用均衡）、BL（觀點產生器）。

**成交慣例**（`backtest()`）

- 決策日收盤後決定目標權重；建倉、再平衡、重新估計都以**當日開盤價**成交（`clean_open.csv`）。盤中零股 09:10 起撮合，下單時已知開盤價，所以用開盤價決定股數不算偷看未來。
- **零股整數股**：股數 = 無條件捨去（總資產 × 目標權重 ÷ 開盤價）；零頭留成**現金、不計息**（約占資產 0.1% 以下）。成本付不出來時，從買進金額最大的那一檔少買 1 股，重算到現金 ≥ 0。
- 每日淨值 = Σ 股數 × 當日收盤價 + 現金；初始資金 100 萬元。
- 和舊做法比較（分數 55，扣成本後年化）：從小數股改成整數股少 0.003～0.015 個百分點；從「前一日收盤成交」改成「當日開盤成交」再少 0.09～0.21 個百分點（前者有輕微前視偏誤）。策略排名不變。

**交易成本**（`costs.py`）：每筆 = 手續費 + 證交稅 + 半個買賣價差

| 項目 | 設定 | 出處／理由 |
| --- | --- | --- |
| 手續費 | 0.1425% × 2 折，每筆最低 1 元，買賣都收（`FEE_SCHEDULE = "dahutou"`）；保守情境 `"list"` 為牌告不打折、最低 20 元 | [永豐金證券費率](https://www.sinotrade.com.tw/newweb/Fee_Rate/?market=S)（查詢日 2026-12-06），大戶投電子下單 |
| 證交稅 | 只在賣出時收：個股 0.3%、ETF 0.1%、債券 ETF 停徵（至 2026-12-31） | 證券交易稅條例 |
| 買賣價差 | 假設 1 個升降單位，每次成交付半個 | 證交所升降單位；Shioaji 實測驗證（見 4.7） |
| 不計 | ETF 管理費（已反映在價格）、市場衝擊（資金規模小） | 避免重複計算 |

`COST_MULTIPLIER` 可做「成本加倍」敏感度分析；網頁同時顯示費前／費後績效。

**再平衡規則**（`rebalance_compare.py` → `wf_rebalance_compare.csv`）：比較過日曆式（每季）、門檻式（絕對 ±5 個百分點／相對 ±10%）、混合式，以及「不交易區間」（風險改善 δ/2 × d′Σd × 0.25 年 × 總資產小於成本就不交易）。**定版：每季日曆式、不開不交易區間**（`DEFAULT_RULE`、`USE_NO_TRADE`）。理由：不交易區間把所有季度再平衡都擋下，偏離變大（MPT 平均偏離 1.83% → 4.33%）；各規則扣成本後報酬差距只有 0.1～0.5 個百分點，不用回測報酬挑規則。

**績效指標**（`metrics()`、`METRIC_DEFS`；皆以日頻淨值、扣成本後計算，年化因子 252）

| 指標 | 計算標準與前提假設 |
| --- | --- |
| 累積報酬 | 期末淨值 ÷ 期初淨值 − 1；建倉成本從第一天扣除 |
| 年化報酬 | 幾何年化：(1 + 累積報酬)^(252 ÷ 交易日數) − 1 |
| 年化波動 | 日報酬標準差 × √252 |
| 夏普值 | 日超額報酬平均 ÷ 日報酬標準差 × √252；無風險利率 1.70% 換成日頻 |
| Sortino | 日報酬超過 MAR 的平均 ÷ 下行偏差 × √252；MAR = 1.70%；下行偏差 = √平均(min(r − MAR, 0)²) |
| 最大回撤 | 日頻淨值相對歷史最高點（含期初）的最大跌幅 |
| Calmar | 年化報酬 ÷ \|最大回撤\|（業界常用 36 個月，本回測期間較短） |
| 換手率（單邊／每次平均） | Σ\|目標權重 − 漂移後權重\| ÷ 2，對各次再平衡取平均；不含建倉 |
| 換手率（單邊／累計、雙邊／累計、單邊／年化） | 各次加總；雙邊 = 單邊 × 2；年化 = 累計 ÷ 回測年數 |

回測期短於一年時不顯示年化類指標（GIPS 原則）。

**交易紀錄與持股明細**：逐筆記錄日期、類型（建倉／再平衡／重新估計）、買賣、交易前／目標權重、金額、成交價、股數、手續費、證交稅、價差、成本合計與交易後淨值；每次交易後各檔股數、市值、權重與現金（市值合計 + 現金 = 交易後淨值）。網頁成本率超過 1% 的列會標示（多半是小額交易被最低手續費吃掉），可下載 Excel（`web/js/xlsx-writer.js` 在瀏覽器直接產生 .xlsx，不需外部套件）。

### 4.6 穩健性檢查

（`robustness.py`、`bootstrap_hist.py`，分數 55）

**各年度報酬**（`views_compare_yearly.csv`）

| 持有期 | MPT | BL（只用均衡） | BL（動能觀點） | BL（ML 觀點） |
| --- | --- | --- | --- | --- |
| 2022 | −23.6% | −22.1% | −21.2% | −22.1%（不下觀點） |
| 2023 | 26.3% | 25.1% | 27.9% | 25.1%（不下觀點） |
| 2024 | 32.2% | 32.1% | 32.6% | **34.3%** |
| 2025 | 32.7% | 25.0% | 27.0% | 27.5% |
| 2026（至 11/30） | 14.0% | 23.9% | 8.4% | **27.3%** |

**區塊 bootstrap 檢定夏普值差距**（每塊 21 個交易日、5,000 次，兩策略用同一組抽樣）

| 比較 | 差距 | 95% 區間 | 單尾 p 值 | 結論 |
| --- | --- | --- | --- | --- |
| BL（ML）vs BL（只用均衡） | 0.059 | [0.003, 0.132] | 0.020 | 顯著 |
| BL（只用均衡）vs MPT | 0.060 | [−0.257, 0.341] | 0.422 | 不顯著 |
| BL（ML）vs MPT | 0.119 | [−0.190, 0.387] | 0.268 | 不顯著 |

注意：ML 的差距只來自 3 個持有期；bootstrap 只考慮日報酬的抽樣誤差，沒考慮「只有 3 次決策」的不確定性，結論不要講太滿。

**Ω 敏感度**：Ω 乘 0.25～4 倍，夏普在 0.866～0.973 之間平滑變化，**每一個都高於只用均衡（0.848）**——是平原不是尖峰。Ω 越小（越相信觀點）回測越好，但這是用回測挑參數，所以維持用樣本外誤差算出的 1 倍。信心上限 50% 或 80% 結果相同（即使 Ω 乘 0.25，實際信心最高也只有 24%，上限沒有作用）。

**分段績效**：2022 空頭 ML 不下觀點，和只用均衡相同（−22.5%，MPT −24.1%）；2023～2026 ML 年化 30.8%、只用均衡 28.6%、MPT 28.1%、動能 25.4%；高波動日與其他日子也分開比較（`robust_segments.csv`）。

### 4.7 Shioaji 價差量測與影子交易

全部在**永豐模擬帳號**（`simulation=True`）、由開發者在本機執行；送單前程式列出每一筆，必須輸入 `YES` 才會下單。程式下的單在 Shioaji Pro（模擬環境）的委託／持倉面板都看得到（`web/img/shioaji_terminal.png`）。

**① 價差量測：回測的成本假設對不對？**

- `sj_spread.py`：快照抓 8 檔整股最佳買／賣價 → 價差（bps）vs `costs.py` 假設的 1 個升降單位。
- `sj_odd_spread.py`：訂閱盤中零股五檔（零股不能用快照，只能訂閱即時報價）。
- `run_spread.bat` ＋ `sj_spread_job.py`：Windows 工作排程器週一～五 10:00／11:00／13:00 自動量測，累積寫入 `spread_snapshot.csv`、`spread_odd.csv`，log 在 `broker/logs/`。
- 結果：0050、00712、2330 整股零股都穩定 1 格（假設成立）；00635U 整股 1～5 格、零股 1～6 格；零股開盤後不久價差明顯較大，10:00～11:00 縮回 1 格。

**② 影子交易：照模型真的買一次**

| 日期 | 腳本 | 做了什麼 | 結果 |
| --- | --- | --- | --- |
| 12/15 | `sj_shadow_plan.py` | 決策日 2026-11-30（TEJ 最後一天），沿用 `estimate_at` 算 BL（ML 觀點）目標權重，資金 10 萬元，用 `trade_to_target` 換成零股整數股 | `shadow_plan.csv`（不登入、不下單） |
| 12/16 | `sj_shadow_order.py` | 7 筆盤中零股限價 ROD 買單，限價 = 當下零股賣價 | 只成交 2 檔（00679B、00712），1,170／2,690 股（43%）；當天一路上漲 |
| 12/17 | `sj_shadow_refill.py` | 剩下 5 檔用「零股賣價 + 2 格」補單 | 4 檔成交（成交價都 ≤ 下單當下賣價：零股集合競價在撮合價成交，限價只是上限） |
| 12/18 | `sj_shadow_refill.py` | 最後的 00662 再補單 | 7 檔全部買齊 |

`sj_shadow_status.py` 查成交並寫入 `shadow_orders.csv`（Shioaji 只查得到當天委託，所以保留前幾天的列）。

**③ 執行分析**（`sj_shadow_report.py` → `shadow_execution.csv`）

實施差額（implementation shortfall）= 實際花費 − 用決策價全部買到的紙上投組（99,807 元），拆成四塊（正數 = 成本）：

| 組成 | 定義 | bps |
| --- | --- | --- |
| 延遲成本 | 決策價 → 第一次下單時的賣價 | 18.5 |
| **補單成本** | 第一次沒買到 → 補單那天的賣價更高 | **366.4** |
| 執行成本 | 成交均價 − 下單當下賣價 | −7.4 |
| 機會成本 | 沒買到的股數 × 錯過的漲幅 | 0 |
| **合計** | | **377.5** |

**發現**

1. **限價掛在當下賣價，遇到上漲日會買不到**：回測假設全部成交，看不到這種「沒成交」的成本；對小資零股投資人，**有沒有成交比價差多少重要得多**。
2. **掛高 2 格幾乎不會多付 2 格**：盤中零股是集合競價，成交在撮合價；所以「可成交限價單」是零股保證成交的低成本做法（零股只能下限價 ROD，不能用市價單）。
3. **股價低、要買的股數多、零股掛單少的標的最難一次買齊**：00662 一股約 22 元、要 779 股，但最佳賣價只掛 106 股，花了三天才買齊。
4. **買不齊會讓投組偏離模型**：例如 0050 因漲價買貴，實際權重比目標高 2.0 個百分點。
5. 收盤後下單會被拒絕（`74009 非委託時間`）；API 下單與交易終端同步。

---

## 5. 安裝與執行

### 需求

| 軟體 | 版本 | 用途 |
| --- | --- | --- |
| Node.js | ≥ 20.12（開發用 24） | 網站伺服器；只用內建模組，**不需要 `npm install`**（`process.loadEnvFile` 需要 20.12 以上） |
| Python | 3.11 以上（開發用 3.13） | 最佳化、回測、ML、Shioaji |
| Python 套件 | `requirements.txt`：numpy、pandas、scipy、scikit-learn、matplotlib、python-dotenv、shioaji、lightgbm | |

### 本機執行

在 `app` 資料夾：

```powershell
# 1. 建立虛擬環境並安裝套件（專案慣例放在上一層的 .venv）
python -m venv ..\.venv
..\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 設定環境變數（可全部留空，網站照常運作）
copy .env.example .env

# 3. 啟動網站 → http://127.0.0.1:3000
npm start
```

### 環境變數（`.env`）

| 變數 | 必填 | 預設 | 說明 |
| --- | --- | --- | --- |
| `PYTHON_BIN` | 建議 | Windows `python`、其他 `python3` | 投資組合計算用的 Python；系統的 python 可能缺 lightgbm，建議指向 `.venv`（例如 `C:/dev/robo-advisor.v2/.venv/Scripts/python.exe`） |
| `LLM_API_KEY` | 否 | — | 長庚大學 CGU LLM API 金鑰（[申請](https://air.cgu.edu.tw/workspace4/LLMAPI/index.php)）；沒填時第二階段改用關鍵字分析，結果頁會標示 |
| `LLM_BASE_URL` | 否 | `https://air.cgu.edu.tw/cgullmapi/v1` | OpenAI 相容 API 位址 |
| `LLM_MODEL` | 否 | `gpt-6-luna` | 模型名稱 |
| `SJ_API_KEY`、`SJ_SEC_KEY` | 只有跑 `broker/` 時 | — | 永豐 Shioaji API 金鑰（[申請](https://www.sinotrade.com.tw/newweb/PythonAPIKey/)）；網站不會讀取 |
| `PORT` | 否 | `3000` | 設了 `PORT`（例如 Render）就改聽 `0.0.0.0` |
| `HOST` | 否 | `127.0.0.1` | 覆寫監聽位址 |

金鑰只存在後端，`.env` 不會被提交。Windows 終端機執行 Python 腳本若出現 `UnicodeEncodeError`，先設 `$env:PYTHONUTF8 = "1"`（伺服器呼叫 Python 時已自動設定）。

### 部署（Render）

前端與後端都放在 Render，用 `Dockerfile` 建成同一個 Node + Python 容器（`node:22-slim` ＋ python3 venv ＋ `libgomp1`，後者是 LightGBM 需要的 OpenMP 函式庫）。Node 伺服器同時提供 `web/` 靜態檔與 `/api/*`，前端不需另設 API 網址。`LLM_API_KEY` 只設在 Render 的環境變數；Shioaji 金鑰不放上雲端。

**伺服器的安全設定**（`server/server.js`）：只公開白名單路徑（`PUBLIC_PATHS`），`server/`、`data/`、`.git` 讀不到；請求本文上限 100 KB；每 IP 每分鐘限流（LLM 分析 10 次、配置與回測 60 次，分開計數）；`GET /api/submissions` 只允許本機直接連線；呼叫 Python 用 `execFile`（不經 shell），分數已驗證為 0–100 的數字；靜態檔回 `Cache-Control: no-cache`，改了 CSS／JS 重新整理就看得到。

---

## 6. 重跑整條分析流程

腳本可在任何目錄執行（路徑由 `portfolio/paths.py` 統一管理）。以下在 `app` 資料夾、用 `..\.venv\Scripts\python.exe`（簡寫為 `python`）：

```powershell
# ── A. 資料與傳統配置 ──────────────────────────────────────
python portfolio/Return_and_Risk_Analysis.py        # 清理價格、報酬、共變異數、相關係數（其他腳本都讀它的輸出）
python portfolio/MPT_Opportunity_Set_MVP.py         # 蒙地卡羅機會集合、MVP、效率前緣（無權重上限，教學用）
python portfolio/Risk_Based_Allocation.py           # 三種風險類型的 MPT 配置；--score 55 只算一組
python portfolio/BL_Model.py                        # BL 作業分析（站在 2024 年底、手寫觀點、敏感度）
python portfolio/compare.py --score 55              # 網站「建議配置」的同一份計算

# ── B. 特徵與機器學習 ──────────────────────────────────────
python portfolio/features.py                        # 建 panel，印出特徵摘要
python portfolio/feature_corr.py                    # 特徵與標籤的相關、IC → feature_label_corr.csv
python portfolio/ml_ridge.py                        # Ridge 6 折交叉驗證 → ridge_cv.csv
python portfolio/ml_lgbm.py                         # LightGBM 6 折 → lgbm_cv.csv
python portfolio/naive_baseline.py                  # 只記平均的笨方法
python portfolio/ml_views.py                        # 5 個決策日的 ML 觀點
python portfolio/omega_compare.py                   # Ω 的兩種算法 → omega_compare.csv
python portfolio/tuning.py                          # 17 組微調 → output/trials.csv（數分鐘）

# ── C. 回測與穩健性 ────────────────────────────────────────
python portfolio/walk_forward.py --score 55         # walk-forward（--views none|momentum|ml）→ wf_*.csv、wf_nav.png
python portfolio/views_compare.py                   # none／momentum／ml 三方比較
python portfolio/rebalance_compare.py               # 再平衡規則比較
python portfolio/baseline_snapshot.py               # 引擎定版時的基準 → wf_baseline.csv
python portfolio/robustness.py                      # Ω 敏感度、bootstrap、分段
python portfolio/bootstrap_hist.py                  # bootstrap 抽樣分布直方圖（約 30 秒）

# ── D. Shioaji（只在本機、需要 SJ 金鑰；下單類只能在盤中 09:00–13:30） ──
python portfolio/broker/sj_login.py                 # 確認金鑰可登入模擬環境
python portfolio/broker/sj_spread.py                # 整股價差快照
python portfolio/broker/sj_odd_spread.py            # 零股五檔價差（盤中）
python portfolio/broker/sj_shadow_plan.py           # 下單清單（不登入）
python portfolio/broker/sj_shadow_order.py          # 模擬帳號送單（需輸入 YES）
python portfolio/broker/sj_shadow_refill.py         # 補單（需輸入 YES）
python portfolio/broker/sj_shadow_status.py         # 查成交
python portfolio/broker/sj_shadow_report.py         # 執行分析（不登入）

# ── E. 更新網站用的資料 ────────────────────────────────────
python portfolio/export_web_data.py                 # → web/data/research.json
python portfolio/precompute_web.py                  # 三個代表分數的建議配置與回測 → output/web_cache/（約 10 秒）
```

**價格資料、ML 參數、權重上限、成本或回測規則改過之後，一定要重跑 `precompute_web.py`**，否則網站的三個代表分數會顯示舊結果（`tests/test_web_cache.py` 會抓到）。只有要移動 BL 作業分析的建模時間點時才改 `BL_Model.py` 的 `ESTIMATION_END`；其他腳本的期間都由資料自動決定。

---

## 7. API

| 路由 | 方法 | 請求 | 回應 |
| --- | --- | --- | --- |
| `/api/compare` | POST | `{"score": 0–100}` | 建議配置：`asOf`、`targetVolatility`、`estimationPeriod`、`assets`（各檔歷史／均衡／BL 預期報酬與基準權重）、`views`（觀點、信心、理由、先驗與後驗值）、`viewsApplied`、`mpt`、`bl`（ML 觀點）、`blPrior`（只用均衡），每個模型含 `holdings`、`weights`、`expectedReturn`、`volatility`、`sharpe` |
| `/api/walkforward` | POST | `{"score": 0–100}` | Walk-forward 回測：MPT、BL（只用均衡）、BL（ML 觀點）、策略基準的淨值、整段與逐年績效（含指標定義）、交易成本、每年權重與觀點事後檢驗、交易紀錄與持股（數秒） |
| `/api/analyze` | POST | `{"responses": [{"prompt", "text"}, …]}`（1～10 則） | 7 項指標的 `score`、`evidence`、`confidence`；未設 `LLM_API_KEY` 回 503、失敗回 502，前端改用關鍵字 |
| `/api/submissions` | POST | `{"nickname", "phase1", "phase2"}` | 201 `{id}`；寫入 `data/submissions.json`（暱稱最多 20 字，只留白名單欄位） |
| `/api/submissions` | GET | — | 所有紀錄；只允許本機直接連線，其餘 403 |
| `/api/portfolio` | POST | `{"score": 0–100}` | 只有 MPT 的配置（`Risk_Based_Allocation.py`）；網頁已改用 `/api/compare`，保留給測試與舊版相容 |

共同錯誤：400 格式錯誤、405 方法不支援、413 內容過大、429 請求太頻繁、502 Python 或 LLM 失敗。Python 計算逾時 90 秒。

**限流**：每個 IP 每分鐘，`/api/analyze` 最多 10 次（保護 LLM 額度）；`/api/compare`、`/api/walkforward`、`/api/portfolio` 另外計數，最多 60 次（每切換一次風險類型會呼叫兩支）。前端遇到 429 會顯示「操作太頻繁，請稍等約一分鐘再試」。

**結果快取**（`server.js` 的 `getResult()`）：`/api/compare`、`/api/walkforward`、`/api/portfolio` 先找 `portfolio/output/web_cache/<種類>_<分數>.json`（三個代表分數，`precompute_web.py` 產生），再找記憶體快取（最多 60 筆，伺服器重啟清空），都沒有才跑 Python。快取存的是還在算的 Promise，同一個分數同時有兩個請求只會跑一次 Python。前端（`app-portfolio.js` 的 `cachedPost()`）也用同樣的方式避免重送，並提供 `prefetch(score)` 讓第一階段一結束就在背景計算。本機實測：三個代表分數切換約 0.4 秒顯示完成（原本每次 2～4 秒，Render 上十幾秒）。

**ML 觀點快取**（`portfolio/output/ml_views_cache.json`）：ML 觀點只和決策日以前的價格與 `ml_views.CONFIG` 有關、和風險分數無關，所以算過一次就存起來；key 是「決策日｜價格指紋｜設定指紋」，資料或參數一變就自動重算。`tuning.py`、`robustness.py` 換設定跑實驗時不讀也不寫快取。有快取後 walk-forward 本機由 4.7 秒降到 2.2 秒（Render 免費方案約由 30 秒降到 15 秒）；模型套件（scikit-learn、LightGBM）也改成要訓練時才載入。

---

## 8. 專案結構

```text
app/
├─ server/
│  ├─ server.js                 靜態檔（web/）＋ API；零相依套件；限流、白名單路徑、execFile 呼叫 Python
│  └─ llm.js                    CGU LLM 呼叫：prompt、JSON 驗證、格式錯誤重試
├─ web/                         前端（純 HTML／CSS／JS，無建置步驟）
│  ├─ index.html                單頁、六個分頁
│  ├─ research.html             舊網址，自動轉到 index.html#ml
│  ├─ css/                      style.css（基礎）、theme-stockable.css（粉色主題）、research.css（研究分頁）
│  ├─ js/
│  │  ├─ questions.js           第一階段 10 題、權重、硬性上限
│  │  ├─ questions-phase2.js    第二階段 6 題情境與範例回答
│  │  ├─ scoring.js             加權計分、類型判定、上限、有效分數
│  │  ├─ sentiment.js           關鍵字行為分析（LLM 的備援）、LLM 結果格式化
│  │  ├─ app-nickname.js        暱稱步驟
│  │  ├─ app.js                 第一階段問卷精靈
│  │  ├─ app-phase2.js          第二階段問卷、呼叫 /api/analyze、結果頁、/api/submissions
│  │  ├─ app-portfolio.js       建議配置與歷史回測（/api/compare、/api/walkforward）、風險類型切換
│  │  ├─ research.js            ML 觀點／方法驗證／實際下單（讀 data/research.json）
│  │  ├─ app-tabs.js            分頁、網址 #hash、左側段落清單、步驟條
│  │  ├─ chart.js               Chart.js 雷達圖封裝
│  │  └─ xlsx-writer.js         瀏覽器端 .xlsx 產生器（無外部套件）
│  ├─ data/research.json        研究成果（export_web_data.py 產生）
│  ├─ img/shioaji_terminal.png  Shioaji Pro 模擬帳號委託截圖
│  └─ vendor/chartjs/           Chart.js（本機載入，不依賴 CDN）
├─ portfolio/                   Python 分析
│  ├─ paths.py                  共用資料夾位置
│  ├─ Return_and_Risk_Analysis.py   清理價格、報酬、共變異數、相關係數
│  ├─ MPT_Opportunity_Set_MVP.py    機會集合、MVP、效率前緣
│  ├─ Risk_Based_Allocation.py      MPT：風險分數 → 目標波動 → 配置；權重上限與資產名稱（全專案共用）
│  ├─ BL_Model.py                   BL：均衡報酬、Idzorek 信心、後驗報酬、敏感度（作業分析）
│  ├─ compare.py                    網站建議配置（/api/compare）
│  ├─ walk_forward.py               Walk-forward、回測引擎、績效指標、交易紀錄（/api/walkforward）
│  ├─ costs.py                      交易成本模型
│  ├─ views.py                      BL 觀點產生器：none／momentum／ml
│  ├─ features.py                   19 個特徵＋標籤（panel）
│  ├─ ml_cv.py                      時間序列交叉驗證（purge＋embargo）與樣本外指標
│  ├─ ml_ridge.py / ml_lgbm.py / naive_baseline.py   三個模型的交叉驗證
│  ├─ ml_views.py                   ML 預測 → BL 觀點；定案參數 CONFIG
│  ├─ feature_corr.py / omega_compare.py              特徵相關、Ω 算法比較
│  ├─ tuning.py                     17 組微調 → trials.csv
│  ├─ views_compare.py / rebalance_compare.py / baseline_snapshot.py   回測比較
│  ├─ robustness.py / bootstrap_hist.py               穩健性檢查
│  ├─ export_web_data.py            研究 CSV → web/data/research.json
│  ├─ precompute_web.py             三個代表分數的建議配置與回測先算好 → output/web_cache/
│  ├─ broker/                       永豐 Shioaji（只在本機執行）
│  │  ├─ sj_login.py / sj_api_test.py / sj_snapshot.py    登入、測試單、合約與快照
│  │  ├─ sj_fetch.py / sj_compare_tej.py                  歷史 K 棒、與 TEJ 還原價比對
│  │  ├─ sj_spread.py / sj_odd_spread.py                  整股、零股價差量測
│  │  ├─ sj_spread_job.py / run_spread.bat                排程（Windows 工作排程器）
│  │  └─ sj_shadow_plan / order / refill / status / report.py   影子交易全流程
│  ├─ data/raw/                     TEJ 原始價格（8 個 CSV）
│  ├─ data/processed/               清理後資料（clean_prices、clean_open、features_panel 等）
│  └─ output/                       analysis/、mpt/、bl/、walkforward/、web_cache/、shadow_*.csv、trials.csv、ml_views_cache.json
├─ tests/                       pytest（53 項）
├─ docs/
│  ├─ data_flow.png             資料流程圖
│  ├─ make_data_flow.py         產生資料流程圖
│  ├─ ml_report.md              機器學習實驗紀錄與報告講法
│  └─ features.md               特徵說明表
├─ data/submissions.json        問卷紀錄（僅本機，不提交）
├─ Dockerfile                   Node + Python 合併映像（Render 部署）
├─ .env.example                 環境變數範本
├─ requirements.txt / requirements-dev.txt   Python 套件（執行／測試）
├─ package.json                 npm start；engines node ≥ 20.12
├─ pytest.ini / pyrefly.toml    測試與編輯器型別檢查設定
└─ README.md
```

---

## 9. 輸出檔案對照

| 檔案 | 產生者 | 內容 |
| --- | --- | --- |
| `data/processed/clean_prices.csv`、`clean_open.csv` | Return_and_Risk_Analysis | 共同交易日的收盤／開盤還原價 |
| `data/processed/return_matrix.csv`、`covariance_*.csv`、`correlation_matrix.csv`、`risk_return_table.csv` | Return_and_Risk_Analysis | 日報酬、共變異數（日／年）、相關係數、風險報酬表 |
| `data/processed/features_panel.csv` | features | 特徵 panel |
| `output/analysis/correlation_heatmap.png`、`risk_return_scatter.png` | Return_and_Risk_Analysis | 相關係數熱圖、風險報酬散佈圖 |
| `output/mpt/allocation_by_risk_type.csv`、`allocation_summary.txt` | Risk_Based_Allocation | 三型權重、報酬、風險、夏普；白話建議 |
| `output/mpt/efficient_frontier_by_type.png`、`allocation_comparison.png` | Risk_Based_Allocation | 效率前緣與三型配置點、配置比較 |
| `output/mpt/Efficient_Frontier.png`、`MVP_Weights.png` | MPT_Opportunity_Set_MVP | 機會集合、MVP（無上限） |
| `output/bl/bl_*.csv`、`bl_*.png` | BL_Model | 預期報酬、觀點、配置、信心與 δ 敏感度 |
| `output/analysis/ridge_cv.csv`、`lgbm_cv.csv`、`feature_label_corr.csv`、`omega_compare.csv` | ML 各腳本 | 交叉驗證、特徵相關、Ω 比較 |
| `output/trials.csv` | tuning | 17 組試驗：IC、最差一折、命中率、MSE 比、walk-forward 夏普與說明 |
| `output/walkforward/wf_*.csv`、`wf_nav.png` | walk_forward | 績效、逐年、權重、預期報酬、觀點、指標定義、交易紀錄、持股、淨值 |
| `output/walkforward/views_compare*.csv` | views_compare | 三種觀點整段與逐年 |
| `output/walkforward/wf_rebalance_compare.csv`、`wf_baseline.csv` | rebalance_compare、baseline_snapshot | 再平衡規則比較、引擎定版基準 |
| `output/walkforward/robust_*.csv` | robustness、bootstrap_hist | Ω 敏感度、bootstrap 摘要與直方圖、分段 |
| `output/analysis/spread_snapshot.csv`、`spread_odd.csv` | sj_spread、sj_odd_spread | 整股、零股價差量測 |
| `output/analysis/sj_vs_tej_*.csv` | sj_compare_tej | Shioaji 原始價 vs TEJ 還原價 |
| `output/shadow_plan.csv`、`shadow_orders.csv` | sj_shadow_plan、sj_shadow_order／status | 下單清單、委託與成交 |
| `output/analysis/shadow_execution.csv` | sj_shadow_report | 目標 vs 實際、實施差額 |
| `web/data/research.json` | export_web_data | 網站三個研究分頁的資料 |
| `output/web_cache/compare_*.json`、`walkforward_*.json` | precompute_web | 保守 17／穩健 50／積極 84 的建議配置與回測（伺服器直接回傳） |
| `output/ml_views_cache.json` | ml_views | 各決策日的 ML 觀點快取 |
| `data/submissions.json` | server.js | 問卷紀錄（不提交） |

---

## 10. 測試

在 `app` 資料夾：

```powershell
..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
..\.venv\Scripts\python.exe -m pytest -v
```

目前 **53 項全部通過**。

| 測試檔 | 檢查內容 |
| --- | --- |
| `test_costs.py` | 手續費（最低 1 元與費率，手算 286 元）、證交稅只在賣出時收、各類別稅率、小額交易略過 |
| `test_allocation.py` | 個股 10%／ETF 40% 上限、`within_bounds` 抓得到超限、MPT 與 BL 三型配置加總為 1 且在上下限內、保守型股票類 ≤ 50% |
| `test_consistency.py` | 同一個分數（15、50、85），兩個網頁入口算出的 MPT 配置相同 |
| `test_shares.py` | 零股整數股與零頭現金（手算 400 股、1,212 股、剩 4 元）、股價太貴買不到 1 股就留現金、浮點誤差不會少算 1 股、成本付不出來時少買 1 股、現金永不為負 |
| `test_backtest.py` | 2 檔 4 天的小例子：建倉後在新一季第一天再平衡；交易後持股市值 + 現金 = 淨值 |
| `test_rebalance_rules.py` | 日曆式、門檻式（絕對／相對）、混合式的觸發條件；不交易區間的好處手算；小偏離不觸發門檻、不交易區間擋下小額再平衡；每天都記錄偏離 |
| `test_features.py` | 防偷看：截斷未來資料後當天特徵不變；標籤一定要用到未來；訓練樣本的標籤期在決策日以前結束 |
| `test_ml_cv.py` | 每一折的訓練期與驗證期沒有重疊（purge＋embargo）、IC 與命中率算法 |
| `test_ml_views_cache.py` | ML 觀點快取：讀快取和重算結果相同；實驗設定不寫快取；價格或參數一變 key 就不同 |
| `test_web_cache.py` | 預先算好的三個代表分數和即時計算相同（資料或參數改了卻忘記重跑 `precompute_web.py` 會失敗）；代表分數和網頁按鈕的 `data-score` 一致 |

`pytest.ini` 的 `pythonpath = portfolio` 讓測試可直接 `import costs`；`pyrefly.toml` 是編輯器（Pyrefly）的對應設定。

---

## 11. 限制與未來工作

**限制（報告時主動說明）**

- **標的是事後挑選的 8 檔**：回測期間台積電、NASDAQ 大漲，任何偏重股票的策略都會好看；結果有存活者／後見之明偏誤。
- **回測期間短**：只有 5 個決策日、約 4.7 年，ML 真正下觀點的只有 3 年；bootstrap 只考慮日報酬的抽樣誤差。
- **ML 的優勢不是擇時**：IC 主要來自「誰長期比較強」，naive 方法的 IC 還更高；定案設定下 ML 觀點的信心只有約 1～7%，對配置的影響有限。
- **預期報酬用歷史資料估計**，結果依賴資料期間；還原價與當時實際成交價不同，升降單位、股數都是近似值。
- **實際下單只做了一次**、資金 10 萬元、在模擬帳號，執行成本的結論不能推廣到所有市況。
- **行為指標不影響配置**；LLM 分析只有 6 題文字，作為參考。

**未來工作**：更多標的與更長的資料（減少選股偏誤）、月頻或事件驅動的觀點更新、把實測的零股成交率納入回測成本、行為指標調整配置（例如高損失規避者降低目標波動）、定期自動再平衡與實盤監控。

---

## 12. 備註

- 僅供學校課程作業使用，非商業用途，**不構成任何投資建議**；所有下單均使用永豐金證券模擬帳號。
- 問卷題目參考國泰世華銀行「投資屬性分析」；價格資料來自 TEJ 台灣經濟新報。
- 每次修改的時間、內容、理由與檔案記錄在專案上一層的 `CHANGELOG.md`；期末計畫與每日進度在 `PLAN.md`（兩者在 git repo 外）。
