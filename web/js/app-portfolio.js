/**
 * app-portfolio.js
 *
 * 【功能說明】
 * 建議投資組合視圖模組：MPT vs Black–Litterman（BL）比較
 * 依使用者的「有效風險分數」呼叫後端 /api/compare，Python 會在同一個目標波動度下
 * 分別以「歷史平均報酬」（MPT）與「BL 後驗報酬」求出最適配置，並附上估計期之後的樣本外回測。
 * 本模組把結果畫成：兩個並排圓環圖＋指標、各標的對照表、投資觀點卡片、回測淨值圖與績效表、交易成本明細、交易紀錄，
 * 回測以「扣除交易成本後」為主（實線），不計成本的結果以虛線對照；
 * 績效表每個指標都附「計算標準與前提假設」，表頭上方列出共同的資料頻率與期間；
 * 交易紀錄依日期分組（建倉、每次再平衡），可切換 MPT／BL 並下載 CSV；
 * 最後另外呼叫 /api/walkforward，顯示每年重新估計的 walk-forward 回測（整段與逐年績效、每年的權重與觀點），
 * 並將結果（不含每日淨值）存入 localStorage，便於匯出評估報告。
 */

// 確保全域命名空間物件 RoboAdvisor 存在（若尚未建立則初始化為空物件）
window.RoboAdvisor = window.RoboAdvisor || {};

RoboAdvisor.portfolioView = (function () {
  // 1. 常數與色盤設定
  const STORAGE_KEY = "roboAdvisorProfile";
  // 每檔標的固定一個顏色（依後端回傳的資產順序），兩張圓環圖的同一檔顏色才會一致
  const PALETTE = ["#1d2e5c", "#14b8a6", "#c97c13", "#6d5bd0", "#d1495b", "#3b8ea5", "#8a9a5b", "#9aa3b5"];
  const MODEL_COLOR = { mpt: "#91203e", bl: "#1f7f8a" };
  // walk-forward 四條線：MPT、BL（只用均衡）、BL（動能觀點）、策略基準
  const WF_SERIES = [
    { key: "mpt", label: "MPT", color: "#91203e", dash: [] },
    { key: "blPrior", label: "BL（只用均衡）", color: "#1f7f8a", dash: [] },
    { key: "blViews", label: "BL（動能觀點）", color: "#1d2e5c", dash: [6, 3] },
    { key: "benchmark", label: "策略基準", color: "#9aa3b5", dash: [2, 3] },
  ];

  // 2. 輔助函式
  const pct = (x, digits = 1) => `${(x * 100).toFixed(digits)}%`;
  const signedPct = (x, digits = 1) => `${x > 0 ? "+" : ""}${(x * 100).toFixed(digits)}%`;
  const money = (x) => `${Math.round(x).toLocaleString("zh-TW")} 元`;
  const el = (id) => document.getElementById(id);
  const ratio = (x) => x.toFixed(2);
  const num = (x, digits = 0) => x.toLocaleString("zh-TW", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  /** 指標為 null（回測期未滿一年不年化）時顯示破折號 */
  const orDash = (fmt) => (x) => (x === null || x === undefined ? "—" : fmt(x));
  const escapeHtml = (text) => String(text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /** 從 localStorage 讀取第一階段的有效風險分數；舊資料沒有 effectiveScore 時退回基準分數 */
  function readEffectiveScore() {
    try {
      const profile = JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
      if (!profile.phase1) return null;
      const p = profile.phase1;
      return Number(p.effectiveScore ?? p.baselineScore);
    } catch (e) {
      return null;
    }
  }

  /** 把兩個模型的配置摘要存入 profile.portfolio（不存每日淨值，避免報告檔過大） */
  function save(score, result) {
    let profile = {};
    try {
      profile = JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
    } catch (e) {
      profile = {};
    }
    const metricsOf = (bt) => ({
      cumulativeReturn: bt.cumulativeReturn,
      annualizedReturn: bt.annualizedReturn,
      annualizedVolatility: bt.annualizedVolatility,
      sharpe: bt.sharpe,
      sortino: bt.sortino,
      maxDrawdown: bt.maxDrawdown,
      calmar: bt.calmar,
      turnoverOneWayAvg: bt.turnoverOneWayAvg,
      turnoverOneWayTotal: bt.turnoverOneWayTotal,
      turnoverTwoWayTotal: bt.turnoverTwoWayTotal,
      turnoverOneWayAnnual: bt.turnoverOneWayAnnual,
    });
    const summary = (m) => ({
      holdings: m.holdings.map((h) => ({ code: h.code, name: h.name, weight: Number(h.weight.toFixed(4)) })),
      expectedReturn: m.expectedReturn,
      volatility: m.volatility,
      sharpe: m.sharpe,
      backtest: metricsOf(m.backtest),
      backtestNet: metricsOf(m.backtestNet),
      costs: m.costs,
    });
    profile.portfolio = {
      effectiveScore: score,
      targetVolatility: result.targetVolatility,
      estimationPeriod: result.estimationPeriod,
      backtestPeriod: result.backtestPeriod,
      costAssumptions: result.costAssumptions,
      metricBasis: result.metricBasis,
      metricDefinitions: result.metricDefinitions,
      mpt: summary(result.mpt),
      bl: summary(result.bl),
      computedAt: new Date().toISOString(),
    };
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(profile));
    } catch (e) {
      /* 瀏覽器限制寫入時，不影響畫面顯示 */
    }
  }

  // 3. 圖表（Chart.js）
  /** 建立圖表前先銷毀同一個 canvas 上的舊圖，避免重疊與記憶體洩漏；Chart.js 沒載入時隱藏 canvas */
  function makeChart(canvasId, config) {
    const canvas = el(canvasId);
    if (!canvas) return;
    if (typeof Chart === "undefined") {
      canvas.classList.add("hidden");
      return;
    }
    canvas.classList.remove("hidden");
    RoboAdvisor.chartInstances = RoboAdvisor.chartInstances || {};
    const inst = RoboAdvisor.chartInstances[canvasId];
    if (inst) inst.destroy();
    try {
      RoboAdvisor.chartInstances[canvasId] = new Chart(canvas.getContext("2d"), config);
    } catch (e) {
      console.error(`圖表繪製失敗：${canvasId}`, e);
      canvas.classList.add("hidden");
    }
  }

  /** 圓環圖：只畫權重 > 0 的標的，顏色依 colorOf 對應 */
  function drawDoughnut(canvasId, holdings, colorOf) {
    makeChart(canvasId, {
      type: "doughnut",
      data: {
        labels: holdings.map((h) => `${h.name}（${h.code}）`),
        datasets: [{
          data: holdings.map((h) => Number((h.weight * 100).toFixed(2))),
          backgroundColor: holdings.map((h) => colorOf(h.code)),
          borderColor: "#fff",
          borderWidth: 2,
        }],
      },
      options: {
        cutout: "58%",
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: (c) => `${c.label}：${c.parsed.toFixed(1)}%` } },
        },
      },
    });
  }

  /** 回測淨值走勢：以累積報酬（%）呈現；實線為扣成本後，虛線為不計成本 */
  function drawNav(result) {
    const line = (key, label, net) => ({
      label: net ? label : `${label}（不計成本）`,
      data: result[key][net ? "backtestNet" : "backtest"].nav.map((v) => Number(((v - 1) * 100).toFixed(2))),
      borderColor: MODEL_COLOR[key],
      backgroundColor: MODEL_COLOR[key],
      borderWidth: net ? 2 : 1.2,
      borderDash: net ? [] : [5, 4],
      pointRadius: 0,
      tension: 0.1,
    });
    makeChart("navCanvas", {
      type: "line",
      data: { labels: result.backtestDates, datasets: [
        line("mpt", "MPT", true), line("bl", "Black–Litterman", true),
        line("mpt", "MPT", false), line("bl", "Black–Litterman", false),
      ] },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        scales: {
          x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
          y: { ticks: { callback: (v) => `${v}%` } },
        },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12 } },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}：${c.parsed.y > 0 ? "+" : ""}${c.parsed.y.toFixed(1)}%` } },
        },
      },
    });
  }

  // 4. 表格與卡片
  /** 各標的對照表：權重差異大的排前面，讓使用者先看到兩個模型分歧最大的地方 */
  function renderAssetTable(result, colorOf) {
    const body = el("compareTableBody");
    body.innerHTML = "";
    const rows = result.assets
      .map((a) => ({ ...a, mpt: result.mpt.weights[a.code] || 0, bl: result.bl.weights[a.code] || 0 }))
      .sort((x, y) => Math.abs(y.bl - y.mpt) - Math.abs(x.bl - x.mpt));

    rows.forEach((a) => {
      const diff = a.bl - a.mpt;
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td><span class="asset-cell"><span class="holding__dot" style="background:${colorOf(a.code)}"></span><span class="asset-cell__name"></span></span></td>
        <td class="num col-mpt">${a.mpt > 0 ? pct(a.mpt) : "—"}</td>
        <td class="num col-bl">${a.bl > 0 ? pct(a.bl) : "—"}</td>
        <td class="num">${Math.abs(diff) < 0.0005 ? "—" : signedPct(diff)}</td>
        <td class="num muted">${pct(a.historicalReturn)}</td>
        <td class="num muted">${pct(a.blReturn)}</td>
      `;
      // 名稱用 textContent 填入，避免資料中的特殊字元被當成 HTML
      const name = tr.querySelector(".asset-cell__name");
      name.textContent = `${a.name}（${a.code}）`;
      const cls = document.createElement("small");
      cls.textContent = a.assetClass;
      name.after(cls);
      body.appendChild(tr);
    });
  }

  /** 把後端的觀點（英文 label）轉成中文敘述 */
  function viewTitle(v, nameOf) {
    const [a, b] = v.assets.map(nameOf);
    return v.type === "absolute"
      ? `${a} 年化報酬約 ${pct(v.q, 0)}`
      : `${a} 每年報酬比 ${b} 高 ${pct(v.q, 0)}`;
  }

  function renderViews(result) {
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const list = el("viewList");
    list.innerHTML = "";
    result.views.forEach((v) => {
      const li = document.createElement("li");
      li.className = "view-item";
      li.innerHTML = `
        <p class="view-item__title"></p>
        <p class="view-item__reason"></p>
        <div class="view-item__meta">
          <span class="view-item__conf">信心 ${pct(v.confidence, 0)}
            <span class="view-item__conf-track"><span class="view-item__conf-fill" style="width:${v.confidence * 100}%"></span></span>
          </span>
          <span class="view-item__flow">市場均衡隱含 <strong>${pct(v.prior)}</strong>
            → 觀點 <strong>${pct(v.q)}</strong> → BL 後驗 <strong>${pct(v.posterior)}</strong></span>
        </div>
      `;
      li.querySelector(".view-item__title").textContent = viewTitle(v, nameOf);
      li.querySelector(".view-item__reason").textContent = v.reason;
      list.appendChild(li);
    });
  }

  /**
   * 一列 MPT vs BL：較佳的一方加底色；dir = 1 越大越好、-1 越小越好、0 不比較。
   * def 有值時多一欄「計算標準與前提假設」；手機版改成點指標名稱展開。
   */
  function compareRow(body, label, m, b, fmt, dir, def) {
    const comparable = dir && m !== null && b !== null;
    const better = !comparable ? null : (m - b) * dir > 1e-9 ? "mpt" : (b - m) * dir > 1e-9 ? "bl" : null;
    const tr = document.createElement("tr");
    const labelCell = def
      ? `<span class="metric-label">${label}</span>
         <details class="metric-def-toggle"><summary>${label}</summary><p>${escapeHtml(def)}</p></details>`
      : label;
    tr.innerHTML = `
      <td>${labelCell}</td>
      <td class="num col-mpt ${better === "mpt" ? "better" : ""}">${fmt(m)}</td>
      <td class="num col-bl ${better === "bl" ? "better" : ""}">${fmt(b)}</td>
      ${def ? `<td class="metric-def">${escapeHtml(def)}</td>` : ""}
    `;
    body.appendChild(tr);
  }

  /** 表頭上方的共同前提：資料頻率、期間、年化因子、無風險利率、MAR、初始資金、再平衡規則 */
  function basisText(b) {
    const parts = [
      `資料頻率：${b.frequency}報酬`,
      `期間 ${b.start} ~ ${b.end}（${b.days} 個交易日，約 ${b.years.toFixed(2)} 年）`,
      `年化因子 ${b.annualizationFactor}`,
      `無風險利率 ${pct(b.riskFree, 0)}`,
      `Sortino MAR ${pct(b.mar, 0)}`,
      `初始資金 ${money(b.capital)}`,
      `${b.rebalanceRule}（共 ${b.rebalances} 次）`,
      "除特別標示外，皆為扣除交易成本後",
    ];
    if (!b.annualized) parts.push("回測期未滿一年，年化指標不顯示（GIPS 原則）");
    return parts.join("｜");
  }

  function renderMetricBasis(result) {
    el("metricBasis").textContent = basisText(result.metricBasis);
  }

  /** 回測績效表：以扣成本後為主，另列不計成本與成本加倍的年化報酬；每列附計算標準與前提假設 */
  function renderBacktest(result) {
    const defs = result.metricDefinitions;
    const rows = [
      // [名稱, 欄位, 格式, 方向（1 越大越好、-1 越小越好、0 不比較）]
      ["累積報酬", "cumulativeReturn", pct, 1],
      ["年化報酬", "annualizedReturn", pct, 1],
      ["年化波動", "annualizedVolatility", pct, -1],
      ["夏普值", "sharpe", ratio, 1],
      ["Sortino", "sortino", ratio, 1],
      ["最大回撤", "maxDrawdown", pct, 1], // 回撤為負數，越接近 0 越好
      ["Calmar", "calmar", ratio, 1],
      ["換手率（單邊／每次平均）", "turnoverOneWayAvg", pct, 0],
      ["換手率（單邊／回測期累計）", "turnoverOneWayTotal", pct, 0],
      ["換手率（雙邊／回測期累計）", "turnoverTwoWayTotal", pct, 0],
      ["換手率（單邊／年化）", "turnoverOneWayAnnual", pct, 0],
    ];
    const body = el("backtestBody");
    body.innerHTML = "";
    rows.forEach(([label, key, fmt, dir]) => {
      compareRow(body, label, result.mpt.backtestNet[key], result.bl.backtestNet[key], orDash(fmt), dir, defs[key]);
    });
    compareRow(body, "年化報酬（不計成本）", result.mpt.backtest.annualizedReturn,
      result.bl.backtest.annualizedReturn, orDash((x) => pct(x, 2)), 0,
      "計算方式同年化報酬，但淨值不扣交易成本（費前）");
    compareRow(body, "年化報酬（成本加倍）", result.mpt.costs.netAnnualizedReturn2x,
      result.bl.costs.netAnnualizedReturn2x, orDash((x) => pct(x, 2)), 1,
      "計算方式同年化報酬，手續費、證交稅、價差全部 × 2（成本敏感度分析）");
  }

  /** 交易成本明細與成本假設說明 */
  function renderCosts(result) {
    const body = el("costBody");
    body.innerHTML = "";
    const rows = [
      ["交易成本合計", "total", money, -1],
      ["　建倉（首次買進）", "initial", money, 0],
      ["　再平衡", "rebalance", money, 0],
      ["　手續費", "fee", money, 0],
      ["　證交稅", "tax", money, 0],
      ["　買賣價差", "spread", money, 0],
      ["成本占初始資金", "shareOfCapital", (x) => pct(x, 2), -1],
    ];
    rows.forEach(([label, key, fmt, dir]) => {
      compareRow(body, label, result.mpt.costs[key], result.bl.costs[key], fmt, dir);
    });

    const a = result.costAssumptions;
    const taxGroups = {};
    a.taxRates.forEach((t) => {
      const k = `${t.type} ${t.rate ? pct(t.rate, 1) : "停徵"}`;
      (taxGroups[k] = taxGroups[k] || []).push(t.code);
    });
    const tax = Object.entries(taxGroups).map(([k, codes]) => `${k}（${codes.join("、")}）`).join("；");
    const discount = a.feeDiscount === 1 ? "不打折" : `${(a.feeDiscount * 10).toFixed(1).replace(/\.0$/, "")} 折`;
    el("costAssumptions").textContent =
      `成本假設：初始資金 ${money(a.capital)}；手續費 ${pct(a.feeRate, 4)}（${discount}），每筆最低 ${a.minFee} 元，買賣都收；` +
      `證交稅只在賣出時收：${tax}；買賣價差假設為 ${a.spreadTicks} 個升降單位，每次成交付出半個價差。` +
      `回測期共再平衡 ${result.mpt.costs.rebalances} 次。ETF 管理費已反映在價格中，不另外扣除；資金規模小，市場衝擊忽略不計。`;
  }

  // 4-1. 交易紀錄
  const HIGH_COST_RATE = 0.01; // 成本率超過 1% 時標示（多半是小額交易被最低手續費吃掉）
  let tradeModel = "mpt";

  /** 依日期分組顯示：摘要列（類型、筆數、換手率、成本、交易後淨值），展開看逐檔明細 */
  function renderTrades(result) {
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const events = result[tradeModel].trades;
    const log = el("tradeLog");
    log.innerHTML = "";

    events.forEach((e, i) => {
      const details = document.createElement("details");
      details.className = "trade-event";
      if (i === 0) details.open = true;
      const turnover = e.turnover === null ? "—" : pct(e.turnover);
      details.innerHTML = `
        <summary class="trade-event__summary">
          <span class="trade-event__date">${e.date}</span>
          <span class="trade-event__type trade-event__type--${e.type === "建倉" ? "init" : "rebal"}">${e.type}</span>
          <span>${e.trades.length} 筆</span>
          <span>換手率（單邊）${turnover}</span>
          <span>成本 ${money(e.cost)}</span>
          <span>交易後淨值 ${money(e.navAfter)}</span>
        </summary>
        <div class="table-scroll">
          <table class="compare-table trade-table">
            <thead>
              <tr>
                <th scope="col">標的</th><th scope="col">買賣</th>
                <th scope="col" class="num">交易前權重</th><th scope="col" class="num">目標權重</th>
                <th scope="col" class="num">交易金額</th><th scope="col" class="num">決策價</th>
                <th scope="col" class="num">估計股數</th><th scope="col" class="num">手續費</th>
                <th scope="col" class="num">證交稅</th><th scope="col" class="num">價差</th>
                <th scope="col" class="num">成本合計</th><th scope="col" class="num">成本率</th>
              </tr>
            </thead>
            <tbody></tbody>
          </table>
        </div>
      `;
      const body = details.querySelector("tbody");
      e.trades.forEach((t) => {
        const rate = t.total / t.amount;
        const tr = document.createElement("tr");
        if (rate > HIGH_COST_RATE) {
          tr.className = "trade-row--high-cost";
          tr.title = `成本率 ${pct(rate, 1)}：交易金額小，手續費以最低 ${result.costAssumptions.minFee} 元計`;
        }
        tr.innerHTML = `
          <td>${escapeHtml(nameOf(t.code))}（${t.code}）</td>
          <td class="trade-side trade-side--${t.side === "買" ? "buy" : "sell"}">${t.side}</td>
          <td class="num">${pct(t.weightBefore)}</td>
          <td class="num">${pct(t.weightTarget)}</td>
          <td class="num">${num(t.amount)}</td>
          <td class="num">${num(t.price, 2)}</td>
          <td class="num">${num(t.shares, 0)}</td>
          <td class="num">${num(t.fee, 1)}</td>
          <td class="num">${num(t.tax, 1)}</td>
          <td class="num">${num(t.spread, 1)}</td>
          <td class="num">${num(t.total, 1)}</td>
          <td class="num">${pct(rate, 2)}</td>
        `;
        body.appendChild(tr);
      });
      log.appendChild(details);
    });

    const count = events.reduce((n, e) => n + e.trades.length, 0);
    const cost = events.reduce((n, e) => n + e.cost, 0);
    const highCost = events.reduce((n, e) => n + e.trades.filter((t) => t.total / t.amount > HIGH_COST_RATE).length, 0);
    el("tradeSummary").textContent =
      `${tradeModel === "mpt" ? "MPT" : "Black–Litterman"}：共 ${events.length} 次交易日（建倉 1 次、再平衡 ${events.length - 1} 次）、` +
      `${count} 筆買賣，成本合計 ${money(cost)}` + (highCost ? `；成本率超過 1% 的有 ${highCost} 筆` : "");
  }

  /** 下載目前模型的交易紀錄 CSV（含 BOM，Excel 開啟中文不會亂碼） */
  function downloadTradesCsv(result, score) {
    const header = ["模型", "日期", "類型", "標的", "名稱", "買賣", "交易前權重", "目標權重", "交易金額(元)",
      "決策價(前一日收盤、還原價)", "估計股數", "手續費(元)", "證交稅(元)", "價差成本(元)", "成本合計(元)",
      "成本率", "當次換手率(單邊)", "交易後淨值(元)"];
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const label = tradeModel === "mpt" ? "MPT" : "BL";
    const rows = [];
    result[tradeModel].trades.forEach((e) => {
      e.trades.forEach((t) => {
        rows.push([label, e.date, e.type, t.code, nameOf(t.code), t.side, t.weightBefore, t.weightTarget, t.amount,
          t.price, t.shares, t.fee, t.tax, t.spread, t.total, (t.total / t.amount).toFixed(6),
          e.turnover === null ? "" : e.turnover.toFixed(6), e.navAfter]);
      });
    });
    const cell = (v) => {
      const text = String(v);
      return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
    };
    const csv = [header, ...rows].map((r) => r.map(cell).join(",")).join("\r\n");
    const blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `trade_log_${label}_score${score}_${result.backtestPeriod[0]}_${result.backtestPeriod[1]}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  /** 頁籤與下載按鈕只綁一次，透過 current 取得最新結果 */
  let current = { score: null, result: null };
  document.querySelectorAll(".trade-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      tradeModel = btn.dataset.model;
      document.querySelectorAll(".trade-tab").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", String(active));
      });
      if (current.result) renderTrades(current.result);
    });
  });
  const csvBtn = el("tradeCsvBtn");
  if (csvBtn) csvBtn.addEventListener("click", () => current.result && downloadTradesCsv(current.result, current.score));

  // 4-2. Walk-forward 回測（每年底重新估計）
  /** 多欄比較列：在前 compareCount 欄（三個模型）中標出最佳者；def 有值時加「計算標準與前提假設」 */
  function multiRow(body, label, values, fmt, dir, def, compareCount = 3) {
    const pool = values.slice(0, compareCount).filter((v) => v !== null && v !== undefined);
    const best = !dir || !pool.length ? null : dir > 0 ? Math.max(...pool) : Math.min(...pool);
    const tr = document.createElement("tr");
    const labelCell = def
      ? `<span class="metric-label">${label}</span>
         <details class="metric-def-toggle"><summary>${label}</summary><p>${escapeHtml(def)}</p></details>`
      : label;
    const cls = ["col-mpt", "col-bl", "col-blv", "muted"];
    tr.innerHTML = `<td>${labelCell}</td>` + values.map((v, i) => {
      const isBest = best !== null && i < compareCount && v !== null && Math.abs(v - best) < 1e-12;
      return `<td class="num ${cls[i] || ""} ${isBest ? "better" : ""}">${orDash(fmt)(v)}</td>`;
    }).join("") + (def ? `<td class="metric-def">${escapeHtml(def)}</td>` : "");
    body.appendChild(tr);
  }

  function drawWfNav(wf) {
    makeChart("wfNavCanvas", {
      type: "line",
      data: {
        labels: wf.backtestDates,
        datasets: WF_SERIES.map((s) => ({
          label: s.label,
          data: wf.strategies[s.key].metrics.nav.map((v) => Number(((v - 1) * 100).toFixed(2))),
          borderColor: s.color,
          backgroundColor: s.color,
          borderWidth: s.key === "benchmark" ? 1.2 : 2,
          borderDash: s.dash,
          pointRadius: 0,
          tension: 0.1,
        })),
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        scales: {
          x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } },
          y: { ticks: { callback: (v) => `${v}%` } },
        },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12 } },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}：${c.parsed.y > 0 ? "+" : ""}${c.parsed.y.toFixed(1)}%` } },
        },
      },
    });
  }

  function renderWfMetrics(wf) {
    const defs = wf.metricDefinitions;
    const keys = WF_SERIES.map((s) => s.key);
    const val = (field) => keys.map((k) => wf.strategies[k].metrics[field]);
    const body = el("wfMetricsBody");
    body.innerHTML = "";
    [
      ["累積報酬", "cumulativeReturn", pct, 1],
      ["年化報酬", "annualizedReturn", pct, 1],
      ["年化波動", "annualizedVolatility", pct, -1],
      ["夏普值", "sharpe", ratio, 1],
      ["Sortino", "sortino", ratio, 1],
      ["最大回撤", "maxDrawdown", pct, 1],
      ["Calmar", "calmar", ratio, 1],
      ["換手率（單邊／每次平均）", "turnoverOneWayAvg", pct, 0],
      ["換手率（雙邊／回測期累計）", "turnoverTwoWayTotal", pct, 0],
    ].forEach(([label, field, fmt, dir]) => multiRow(body, label, val(field), fmt, dir, defs[field]));
    multiRow(body, "年化報酬（不計成本）", keys.map((k) => wf.strategies[k].grossAnnualizedReturn),
      (x) => pct(x, 2), 0, "計算方式同年化報酬，但淨值不扣交易成本（費前）");
    multiRow(body, "交易成本合計", keys.map((k) => wf.strategies[k].costTotal), money, -1,
      "建倉、每季再平衡與每年重新估計的手續費、證交稅、價差合計（初始資金 100 萬元）");
  }

  function renderWfYearly(wf) {
    const keys = WF_SERIES.map((s) => s.key);
    const body = el("wfYearlyBody");
    body.innerHTML = "";
    const periods = wf.strategies.mpt.periods;
    const wins = { blPrior: 0, blViews: 0 };
    periods.forEach((p, i) => {
      const values = keys.map((k) => wf.strategies[k].periods[i].return);
      if (values[1] > values[0]) wins.blPrior += 1;
      if (values[2] > values[0]) wins.blViews += 1;
      // 持有到年底只寫年份；最後一段未滿一年時註明截止日
      const year = p.start.slice(0, 4) + (p.end.slice(5, 7) === "12" ? "" : `（至 ${p.end.slice(5)}）`);
      multiRow(body, year, values, pct, 1);
    });
    el("wfYearlyNote").textContent =
      `${periods.length} 個持有期中，BL（只用均衡）勝過 MPT ${wins.blPrior} 次；BL（動能觀點）勝過 MPT ${wins.blViews} 次。` +
      "每列底色為三個模型中報酬最高者。";
  }

  function renderWfDecisions(wf, result) {
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const box = el("wfDecisions");
    box.innerHTML = "";
    wf.decisions.forEach((d) => {
      const hits = d.views.filter((v) => v.correct).length;
      const details = document.createElement("details");
      details.className = "trade-event";
      const viewText = d.views.length ? `觀點 ${d.views.length} 個（事後正確 ${hits} 個）` : "沒有觀點（訊號過去無效）";
      details.innerHTML = `
        <summary class="trade-event__summary">
          <span class="trade-event__date">${d.asOf.slice(0, 4)} 年底決策</span>
          <span>估計期 ${d.estimationPeriod[0]} ~ ${d.estimationPeriod[1]}（${d.estimationDays} 天）</span>
          <span>目標波動 ${pct(d.targetVolatility)}</span>
          <span>${viewText}</span>
        </summary>
        <div class="wf-decision">
          <p class="wf-decision__holding">持有期 ${d.holdingPeriod}</p>
          <ul class="wf-views"></ul>
          <div class="table-scroll">
            <table class="compare-table trade-table">
              <thead><tr>
                <th scope="col">標的</th>
                <th scope="col" class="num col-mpt">MPT</th>
                <th scope="col" class="num col-bl">BL（只用均衡）</th>
                <th scope="col" class="num col-blv">BL（動能觀點）</th>
              </tr></thead>
              <tbody></tbody>
            </table>
          </div>
        </div>
      `;
      const list = details.querySelector(".wf-views");
      d.views.forEach((v) => {
        const li = document.createElement("li");
        li.className = `wf-view ${v.correct ? "wf-view--hit" : "wf-view--miss"}`;
        const title = v.type === "relative"
          ? `${nameOf(v.assets[0])}（${v.assets[0]}）報酬比 ${nameOf(v.assets[1])}（${v.assets[1]}）高 ${pct(v.q)}`
          : `${nameOf(v.assets[0])}（${v.assets[0]}）年報酬 ${pct(v.q)}`;
        li.innerHTML = `
          <p class="wf-view__title"><span class="wf-view__badge">${v.correct ? "✓ 方向正確" : "✗ 方向錯誤"}</span><span></span></p>
          <p class="wf-view__meta">信心 ${pct(v.confidence, 0)}｜持有期實際差距 ${signedPct(v.realized)}</p>
          <p class="wf-view__reason"></p>
        `;
        li.querySelector(".wf-view__title span:last-child").textContent = title;
        li.querySelector(".wf-view__reason").textContent = v.reason;
        list.appendChild(li);
      });
      if (!d.views.length) list.remove();

      const body = details.querySelector("tbody");
      result.assets
        .filter((a) => ["mpt", "blPrior", "blViews"].some((k) => (d.weights[k][a.code] || 0) > 0.0005))
        .forEach((a) => {
          const tr = document.createElement("tr");
          const cell = (k, cls) => {
            const w = d.weights[k][a.code] || 0;
            return `<td class="num ${cls}">${w > 0.0005 ? pct(w) : "—"}</td>`;
          };
          tr.innerHTML = `<td>${escapeHtml(a.name)}（${a.code}）</td>${cell("mpt", "col-mpt")}${cell("blPrior", "col-bl")}${cell("blViews", "col-blv")}`;
          body.appendChild(tr);
        });
      box.appendChild(details);
    });
  }

  /** 把 walk-forward 摘要（不含淨值）存進 profile.portfolio.walkForward，便於匯出報告 */
  function saveWalkForward(wf) {
    try {
      const profile = JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
      if (!profile.portfolio) return;
      const strip = ({ nav, ...rest }) => rest;
      profile.portfolio.walkForward = {
        viewProvider: wf.viewProvider,
        backtestPeriod: wf.backtestPeriod,
        metricBasis: wf.metricBasis,
        strategies: Object.fromEntries(Object.entries(wf.strategies).map(([k, v]) => [k, { ...v, metrics: strip(v.metrics) }])),
        decisions: wf.decisions,
      };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(profile));
    } catch (e) {
      /* 瀏覽器限制寫入時，不影響畫面顯示 */
    }
  }

  let wfCache = { score: null, result: null };

  async function fetchWalkForward(score) {
    if (wfCache.score === score && wfCache.result) return wfCache.result;
    const res = await fetch("/api/walkforward", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ score }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const result = await res.json();
    wfCache = { score, result };
    return result;
  }

  /** 比較頁畫完後再載入 walk-forward（約需數秒），失敗時只影響這一區塊 */
  async function loadWalkForward(score, result) {
    const status = el("wfStatus");
    const content = el("wfContent");
    if (!status || !content) return;
    status.textContent = "正在計算 walk-forward 回測（每年重新估計，約需數秒）…";
    status.classList.remove("hidden", "portfolio-status--error");
    content.classList.add("hidden");
    let wf;
    try {
      wf = await fetchWalkForward(score);
    } catch (e) {
      console.error("取得 walk-forward 回測失敗", e);
      status.textContent = "暫時無法計算 walk-forward 回測，請稍後再試。";
      status.classList.add("portfolio-status--error");
      return;
    }
    status.classList.add("hidden");
    content.classList.remove("hidden");   // 先顯示容器，Chart.js 才量得到尺寸
    el("wfBasis").textContent = basisText(wf.metricBasis);
    drawWfNav(wf);
    renderWfMetrics(wf);
    renderWfYearly(wf);
    renderWfDecisions(wf, result);
    saveWalkForward(wf);
  }

  // 5. 向後端取得比較結果（同一分數只算一次）
  let cache = { score: null, result: null };

  async function fetchCompare(score) {
    if (cache.score === score && cache.result) return cache.result;
    const res = await fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ score }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const result = await res.json();
    cache = { score, result };
    return result;
  }

  /** 顯示「計算中」或錯誤訊息；message 為空字串時隱藏狀態列，顯示結果內容 */
  function setStatus(message, isError) {
    const status = el("portfolioStatus");
    status.textContent = message;
    status.classList.toggle("hidden", !message);
    status.classList.toggle("portfolio-status--error", Boolean(isError));
    el("portfolioContent").classList.toggle("hidden", Boolean(message));
  }

  // 6. 畫面渲染主函式
  async function render() {
    if (!el("portfolioBlock")) return;

    const score = readEffectiveScore();
    if (score === null || Number.isNaN(score)) {
      setStatus("找不到風險分數，請先完成問卷。", true);
      return;
    }

    setStatus("正在由 Python 計算 MPT 與 Black–Litterman 兩種配置…", false);
    let result;
    try {
      result = await fetchCompare(score);
    } catch (e) {
      console.error("取得投資組合比較失敗", e);
      setStatus("暫時無法計算建議投資組合，請稍後再試。", true);
      return;
    }
    setStatus("", false);

    const colorIndex = Object.fromEntries(result.assets.map((a, i) => [a.code, i]));
    const colorOf = (code) => PALETTE[(colorIndex[code] ?? 0) % PALETTE.length];

    el("portfolioScore").textContent = score;
    el("portfolioTarget").textContent = pct(result.targetVolatility);
    for (const key of ["mpt", "bl"]) {
      const m = result[key];
      el(`${key}Return`).textContent = pct(m.expectedReturn);
      el(`${key}Risk`).textContent = pct(m.volatility);
      el(`${key}Sharpe`).textContent = m.sharpe.toFixed(2);
      drawDoughnut(`${key}Canvas`, m.holdings, colorOf);
    }

    el("viewsAsOf").textContent = result.estimationPeriod[1];
    el("estPeriod").textContent = `${result.estimationPeriod[0]} ~ ${result.estimationPeriod[1]}`;
    el("btPeriod").textContent = `${result.backtestPeriod[0]} ~ ${result.backtestPeriod[1]}`;

    renderAssetTable(result, colorOf);
    renderViews(result);
    renderMetricBasis(result);
    renderBacktest(result);
    renderCosts(result);
    current = { score, result };
    renderTrades(result);
    drawNav(result);
    save(score, result);
    loadWalkForward(score, result);
  }

  // 7. 頁面切換：評估結果頁 ↔ 建議投資組合頁
  function show(pageId) {
    const results = el("results");
    const page = el("portfolioPage");
    results.classList.toggle("hidden", pageId !== "results");
    page.classList.toggle("hidden", pageId !== "portfolio");
    // 頁面解除隱藏後 Chart.js 才量得到容器尺寸，所以先切換再 render
    if (pageId === "portfolio") render();
    (pageId === "portfolio" ? page : results).scrollIntoView({ behavior: "smooth", block: "start" });
  }

  el("toPortfolioBtn").addEventListener("click", () => show("portfolio"));
  el("backToResultsBtn").addEventListener("click", () => show("results"));

  return { render };
})();
