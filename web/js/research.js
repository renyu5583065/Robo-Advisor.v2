/*
 * research.js
 * 研究成果頁：讀 data/research.json（由 portfolio/export_web_data.py 產生），填表格、畫圖。
 *   1. 共用工具（格式化、建立表格列、畫圖）
 *   2. 頁首重點數字
 *   3. A. ML 觀點
 *   4. B. 回測驗證
 *   5. C. Shioaji 影子交易
 *   6. 載入資料
 */
(() => {
  // ---------- 1. 共用工具 ----------
  const el = (id) => document.getElementById(id);
  const pct = (x, d = 1) => (x === null || x === undefined ? "—" : `${(x * 100).toFixed(d)}%`);
  const num = (x, d = 2) => (x === null || x === undefined ? "—" : x.toLocaleString("zh-TW", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const signed = (x, d = 0) => `${x > 0 ? "+" : ""}${num(x, d)}`;

  // 策略名稱（後端英文 → 網頁中文）與顏色（沿用 app-portfolio.js 的配色）
  const STRATEGY = {
    MPT: { label: "MPT", color: "#18181B" },
    "BL (none views)": { label: "BL（只用均衡）", color: "#1F7A29" },
    "BL (momentum views)": { label: "BL（動能觀點）", color: "#0E7490" },
    "BL (ml views)": { label: "BL（ML 觀點）", color: "#7C3AED" },
  };
  const NAV_COLORS = { MPT: "#18181B", "BL（只用均衡）": "#1F7A29", "BL（ML 觀點）": "#7C3AED", 策略基準: "#8A94A6" };
  const label = (k) => (STRATEGY[k] ? STRATEGY[k].label : k);

  /** 把一列資料（字串陣列）加到 tbody；cls 是每格的 class（可省略） */
  function addRow(body, cells, cls = []) {
    const tr = document.createElement("tr");
    tr.innerHTML = cells.map((c, i) => `<td class="${cls[i] || ""}">${c}</td>`).join("");
    body.appendChild(tr);
  }

  /** Chart.js 共用設定：不維持比例、圖例在下方 */
  function chart(id, config) {
    if (!window.Chart) return;                         // Chart.js 沒載入就不畫，表格仍然看得到
    config.options = Object.assign({
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "bottom", labels: { boxWidth: 12 } } },
    }, config.options || {});
    new Chart(el(id), config);
  }

  // ---------- 2. 各分頁最上方的重點數字 ----------
  function renderKpi(d) {
    // ML 觀點分頁：Ridge 的交叉驗證 IC、觀點方向猜對幾次
    const ridge = d.ml.models.find((m) => m.name.startsWith("Ridge"));
    const lgbm = d.ml.models.find((m) => m.name.startsWith("LightGBM"));
    el("kpiIC").textContent = ridge.ic.toFixed(3);
    el("kpiICSub").textContent = `LightGBM ${lgbm.ic.toFixed(3)}；0 代表沒有預測力`;
    el("kpiHit").textContent = `${d.ml.views.filter((v) => v.correct).length} / ${d.ml.views.length}`;

    // 回測驗證、實際下單分頁
    const perf = Object.fromEntries(d.backtest.performance.map((r) => [r.strategy, r]));
    el("kpiSharpe").textContent = perf["BL (ml views)"]["Sharpe Ratio"].toFixed(3);
    el("kpiSharpeSub").textContent = `不下觀點 ${perf["BL (none views)"]["Sharpe Ratio"].toFixed(3)}、MPT ${perf.MPT["Sharpe Ratio"].toFixed(3)}`;
    const boot = d.backtest.bootstrap.find((r) => r.A === "BL (ml views)" && r.B === "BL (none views)");
    el("kpiP").textContent = `p = ${boot.p_one_sided.toFixed(2)}`;
    const ex = d.shioaji.execution;
    const filled = ex.reduce((s, r) => s + r.filled_shares, 0);
    const target = ex.reduce((s, r) => s + r.target_shares, 0);
    el("kpiFill").textContent = pct(filled / target, 0);
    el("kpiFillSub").textContent = `${filled.toLocaleString()} / ${target.toLocaleString()} 股，${ex.filter((r) => r.fill_rate >= 1).length} / ${ex.length} 檔買齊`;
    const paper = ex.reduce((s, r) => s + r.target_shares * r.decision_price, 0);
    const shortfall = ex.reduce((s, r) => s + r.shortfall, 0);
    el("kpiIS").textContent = `${Math.round(shortfall / paper * 1e4)} bps`;
  }

  // ---------- 3. A. ML 觀點 ----------
  function renderMl(ml) {
    chart("modelChart", {
      type: "bar",
      data: {
        labels: ml.models.map((m) => m.name),
        datasets: [{ data: ml.models.map((m) => m.ic), backgroundColor: ["#8A94A6", "#7C3AED", "#A78BFA"] }],
      },
      options: {
        indexAxis: "y",
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `IC ${c.parsed.x.toFixed(3)}` } } },
        scales: { x: { beginAtZero: true, title: { display: true, text: "平均 IC（越高越好）" } } },
      },
    });
    chart("foldChart", {
      type: "bar",
      data: {
        labels: ml.folds.map((f) => f.year),
        datasets: [
          { label: "Ridge", data: ml.folds.map((f) => f.ridge), backgroundColor: "#7C3AED" },
          { label: "LightGBM", data: ml.folds.map((f) => f.lgbm), backgroundColor: "#A78BFA" },
        ],
      },
      options: { scales: { y: { title: { display: true, text: "IC" } } } },
    });

    const tb = el("trialBody");
    ml.trials.forEach((t) => addRow(tb, [
      t.trial === "ridge_a1" ? `<strong>${t.trial}（定案）</strong>` : t.trial,
      t.n_features, num(t.cv_ic, 3), num(t.cv_ic_min, 3), t.wf_sharpe === null ? "—" : num(t.wf_sharpe, 3), t.note,
    ], ["", "num", "num", "num", "num", "note"]));

    const vb = el("viewBody");
    ml.views.forEach((v) => addRow(vb, [
      `${v.date}<br><small>持有到 ${v.until}</small>`,
      v.view.replace(" beats ", " 勝過 ").replace(" by ", "，差距 "),
      pct(v.confidence, 1), pct(v.realized, 1),
      v.correct ? '<span class="tag-ok">✔ 正確</span>' : '<span class="tag-bad">✘ 錯誤</span>',
    ], ["", "", "num", "num", ""]));
    const cur = ml.currentViews.map((v) => `${v.view.replace(" beats ", " 勝過 ").replace(" by ", "，差距 ")}（信心 ${pct(v.confidence, 1)}）`);
    el("currentViews").innerHTML = `最新觀點（決策日 ${ml.currentAsOf}，C 區影子交易使用）：${cur.join("；")}。
      信心只有 2% 左右，代表模型最近的誤差偏大，觀點只會輕輕調整配置。`;
  }

  // ---------- 4. B. 回測驗證 ----------
  function renderBacktest(b) {
    chart("navChart", {
      type: "line",
      data: {
        labels: b.nav.dates,
        datasets: Object.entries(b.nav.series).map(([name, values]) => ({
          label: name,
          data: values.map((v) => Number(((v - 1) * 100).toFixed(2))),
          borderColor: NAV_COLORS[name], backgroundColor: NAV_COLORS[name],
          borderWidth: name === "BL（ML 觀點）" ? 2.6 : 1.6,
          borderDash: name === "策略基準" ? [3, 3] : [],
          pointRadius: 0, tension: 0.1,
        })),
      },
      options: {
        interaction: { mode: "index", intersect: false },
        scales: { x: { ticks: { maxTicksLimit: 6, maxRotation: 0 }, grid: { display: false } }, y: { ticks: { callback: (v) => `${v}%` } } },
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12 } },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}：${c.parsed.y > 0 ? "+" : ""}${c.parsed.y.toFixed(1)}%` } },
        },
      },
    });

    // 整段績效：每欄最好的值加粗（波動、回撤越小越好）
    const rows = b.performance;
    const best = (k, dir) => (dir > 0 ? Math.max : Math.min)(...rows.map((r) => r[k]));
    const cols = [["Annualized Return", 1, pct], ["Annualized Volatility", -1, pct], ["Sharpe Ratio", 1, (x) => num(x, 3)], ["Max Drawdown", 1, pct]];
    const pb = el("perfBody");
    rows.forEach((r) => {
      const cells = cols.map(([k, dir, f]) => (r[k] === best(k, dir) ? `<strong>${f(r[k])}</strong>` : f(r[k])));
      // 策略名稱前放一個圖表同色的小圓點；文字本身用深色，淺色系（赭黃、暖灰）當文字會看不清楚
      addRow(pb, [`<span class="legend-dot" style="background:${STRATEGY[r.strategy].color}"></span><strong>${label(r.strategy)}</strong>`, ...cells],
        ["", "num", "num", "num", "num"]);
    });

    // 各年度報酬：欄 = 策略
    const keys = Object.keys(b.yearly[0]).filter((k) => k !== "period");
    el("yearlyHead").innerHTML = `<tr><th scope="col">持有期</th>${keys.map((k) => `<th scope="col" class="num">${label(k)}</th>`).join("")}</tr>`;
    const yb = el("yearlyBody");
    b.yearly.forEach((y) => addRow(yb, [y.period.slice(0, 4), ...keys.map((k) => pct(y[k]))], ["", ...keys.map(() => "num")]));

    const bb = el("bootBody");
    b.bootstrap.forEach((r) => addRow(bb, [
      `${label(r.A)} vs ${label(r.B)}`, signed(r.diff, 3),
      r.p_one_sided < 0.05 ? `<span class="tag-ok">${r.p_one_sided.toFixed(2)} 顯著</span>` : `${r.p_one_sided.toFixed(2)} 不顯著`,
    ], ["", "num", "num"]));

    // 分段：列 = 區段、欄 = 策略
    const segs = [...new Set(b.segments.map((s) => s.segment))];
    const strats = [...new Set(b.segments.map((s) => s.strategy))];
    el("segHead").innerHTML = `<tr><th scope="col">區段</th>${strats.map((s) => `<th scope="col" class="num">${label(s).replace("BL（", "").replace("）", "")}</th>`).join("")}</tr>`;
    const sb = el("segBody");
    segs.forEach((seg) => addRow(sb, [seg, ...strats.map((st) => num(b.segments.find((s) => s.segment === seg && s.strategy === st).sharpe, 2))],
      ["", ...strats.map(() => "num")]));

    const ob = el("omegaBody");
    b.omega.forEach((o) => addRow(ob, [o.omega_scale === 1 ? `<strong>${o.omega_scale}（定案）</strong>` : o.omega_scale, pct(o.annual_return), num(o.sharpe, 3)],
      ["", "num", "num"]));
  }

  // ---------- 5. C. Shioaji 影子交易 ----------
  function statusChip(r) {
    if (r.deal_quantity >= r.quantity) return '<span class="status status--filled">全部成交</span>';
    if (r.deal_quantity > 0) return '<span class="status status--part">部分成交</span>';
    return '<span class="status status--none">未成交（收盤失效）</span>';
  }

  function renderShioaji(s) {
    const ob = el("orderBody");
    s.orders.forEach((r) => addRow(ob, [
      r.date.slice(5).replace("-", "/"), r.code, num(r.order_price, 2), r.quantity.toLocaleString(),
      r.deal_quantity.toLocaleString(), r.avg_deal_price === null ? "—" : num(r.avg_deal_price, 2), statusChip(r),
    ], ["", "", "num", "num", "num", "num", ""]));

    const ex = s.execution;
    chart("weightChart", {
      type: "bar",
      data: {
        labels: ex.map((r) => r.code),
        datasets: [
          { label: "目標權重", data: ex.map((r) => +(r.target_weight * 100).toFixed(1)), backgroundColor: "#D6D4CB" },
          { label: "實際權重", data: ex.map((r) => +(r.actual_weight * 100).toFixed(1)), backgroundColor: "#18181B" },
        ],
      },
      options: {
        scales: { y: { ticks: { callback: (v) => `${v}%` } } },
        plugins: { legend: { position: "bottom" }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}：${c.parsed.y}%` } } },
      },
    });

    // 實施差額四個組成，換成 bps（除以「決策價全部買齊」的金額）
    const paper = ex.reduce((t, r) => t + r.target_shares * r.decision_price, 0);
    const parts = [["延遲", "delay_cost"], ["補單", "missed_fill_cost"], ["執行", "execution_cost"], ["機會", "opportunity_cost"]];
    const bps = parts.map(([, k]) => ex.reduce((t, r) => t + r[k], 0) / paper * 1e4);
    chart("isChart", {
      type: "bar",
      data: {
        labels: [...parts.map(([n]) => n), "合計"],
        datasets: [{
          data: [...bps, bps.reduce((a, b) => a + b, 0)].map((v) => +v.toFixed(1)),
          backgroundColor: ["#8A94A6", "#18181B", "#1F7A29", "#7C3AED", "#4B5563"],
        }],
      },
      options: {
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${c.parsed.y} bps` } } },
        scales: { y: { title: { display: true, text: "bps（萬分之一）" } } },
      },
    });

    const eb = el("execBody");
    ex.forEach((r) => addRow(eb, [
      r.code, r.target_shares.toLocaleString(),
      r.filled_shares < r.target_shares ? `<span class="warn">${r.filled_shares.toLocaleString()}</span>` : r.filled_shares.toLocaleString(),
      num(r.decision_price, 2), r.avg_fill_price === null ? "—" : num(r.avg_fill_price, 2),
      pct(r.target_weight), pct(r.actual_weight), signed(r.shortfall),
    ], ["", "num", "num", "num", "num", "num", "num", "num"]));
    const total = ex.reduce((t, r) => t + r.shortfall, 0);
    addRow(eb, ["<strong>合計</strong>", "", "", "", "",
      pct(ex.reduce((t, r) => t + r.target_weight, 0)), pct(ex.reduce((t, r) => t + r.actual_weight, 0)), `<strong>${signed(total)}</strong>`],
    ["", "num", "num", "num", "num", "num", "num", "num"]);

    el("spreadDays").textContent = `${s.spreadDays.join("、")}，每天 3 個時點`;
    const spb = el("spreadBody");
    s.spread.forEach((r) => addRow(spb, [
      r.code, r.market, r.n, r.ticks_avg > 1.05 ? `<span class="warn">${num(r.ticks_avg, 1)}</span>` : num(r.ticks_avg, 1),
      num(r.ticks_max, 0), num(r.bps_avg, 1), num(r.assumed_bps, 1),
    ], ["", "", "num", "num", "num", "num", "num"]));
  }

  // ---------- 6. 載入資料 ----------
  fetch("data/research.json")
    .then((r) => {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    })
    .then((d) => {
      el("loadStatus").remove();
      el("generatedAt").textContent = d.generatedAt;
      renderKpi(d);
      renderMl(d.ml);
      renderBacktest(d.backtest);
      renderShioaji(d.shioaji);
    })
    .catch(() => {
      el("loadStatus").textContent = "研究資料載入失敗，請稍後重新整理。";
    });
})();
