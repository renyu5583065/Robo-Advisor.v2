/**
 * app-portfolio.js
 *
 * 【功能說明】
 * 建議投資組合視圖模組：MPT vs Black–Litterman（BL）比較
 * 依使用者的「有效風險分數」呼叫後端 /api/compare，Python 會在同一個目標波動度下
 * 分別以「歷史平均報酬」（MPT）與「BL 後驗報酬」求出最適配置，並附上 2025 年起的樣本外回測。
 * 本模組把結果畫成：兩個並排圓環圖＋指標、各標的對照表、投資觀點卡片、回測淨值圖與績效表、交易成本明細，
 * 回測以「扣除交易成本後」為主（實線），不計成本的結果以虛線對照，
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

  // 2. 輔助函式
  const pct = (x, digits = 1) => `${(x * 100).toFixed(digits)}%`;
  const signedPct = (x, digits = 1) => `${x > 0 ? "+" : ""}${(x * 100).toFixed(digits)}%`;
  const money = (x) => `${Math.round(x).toLocaleString("zh-TW")} 元`;
  const el = (id) => document.getElementById(id);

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
      maxDrawdown: bt.maxDrawdown,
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

  /** 一列 MPT vs BL：較佳的一方加底色；dir = 1 越大越好、-1 越小越好、0 不比較 */
  function compareRow(body, label, m, b, fmt, dir) {
    const better = !dir ? null : (m - b) * dir > 1e-9 ? "mpt" : (b - m) * dir > 1e-9 ? "bl" : null;
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${label}</td>
      <td class="num col-mpt ${better === "mpt" ? "better" : ""}">${fmt(m)}</td>
      <td class="num col-bl ${better === "bl" ? "better" : ""}">${fmt(b)}</td>
    `;
    body.appendChild(tr);
  }

  /** 回測績效表：以扣成本後為主，另列不計成本與成本加倍的年化報酬（波動與回撤是越小越好） */
  function renderBacktest(result) {
    const rows = [
      ["累積報酬", "cumulativeReturn", pct, 1],
      ["年化報酬", "annualizedReturn", pct, 1],
      ["年化波動", "annualizedVolatility", pct, -1],
      ["夏普值", "sharpe", (x) => x.toFixed(2), 1],
      ["最大回撤", "maxDrawdown", pct, 1], // 回撤為負數，越接近 0 越好
    ];
    const body = el("backtestBody");
    body.innerHTML = "";
    rows.forEach(([label, key, fmt, dir]) => {
      compareRow(body, label, result.mpt.backtestNet[key], result.bl.backtestNet[key], fmt, dir);
    });
    compareRow(body, "年化報酬（不計成本）", result.mpt.backtest.annualizedReturn,
      result.bl.backtest.annualizedReturn, (x) => pct(x, 2), 0);
    compareRow(body, "年化報酬（成本加倍）", result.mpt.costs.netAnnualizedReturn2x,
      result.bl.costs.netAnnualizedReturn2x, (x) => pct(x, 2), 1);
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
      ["平均換手率（單邊／每次）", "avgTurnover", pct, -1],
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
    renderBacktest(result);
    renderCosts(result);
    drawNav(result);
    save(score, result);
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
