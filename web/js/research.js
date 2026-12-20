/*
 * research.js
 * 研究成果頁：讀 data/research.json（由 portfolio/export_web_data.py 產生），填表格、畫圖。
 *   1. 共用工具（格式化、建立表格列、畫圖）
 *   2. 頁首重點數字
 *   3. A. ML 觀點
 *   4. B. 方法驗證（固定風險分數 55；「歷史回測」分頁由 app-portfolio.js 即時計算）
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
  // 顏色和 CSS 的 --model-*、app-portfolio.js 的 WF_SERIES 一致；dot 對應 CSS 的 .sdot--*
  const STRATEGY = {
    MPT: { label: "MPT", color: "#2A78C0", dot: "mpt" },
    "BL (none views)": { label: "BL（只用均衡）", color: "#C08A1A", dot: "blp" },
    "BL (momentum views)": { label: "BL（動能觀點）", color: "#8C837B", dot: "mom" },   // 落選：灰，只當對照
    "BL (ml views)": { label: "BL（ML 觀點）", color: "#A9524C", dot: "ml" },           // 建議：網站主色玫瑰
  };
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

    // 方法驗證、實際下單分頁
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
        datasets: [{ data: ml.models.map((m) => m.ic), backgroundColor: ["#E8C3B9", "#A9524C", "#D9867C"] /* 只記平均＝淺粉（對照）、Ridge＝深玫瑰、LightGBM＝玫瑰 */ }],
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
          { label: "Ridge", data: ml.folds.map((f) => f.ridge), backgroundColor: "#A9524C" },
          { label: "LightGBM", data: ml.folds.map((f) => f.lgbm), backgroundColor: "#D9867C" },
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

  // ---------- 4. B. 方法驗證 ----------
  // 圖表共用：格線、軸文字用淡色（資料比格線重要），文字一律用文字色、策略色只用在圖形上
  const INK = "#4A4238";          // 主要文字
  const INK_2 = "#6B6055";        // 次要文字
  const GRID = "#EFE3DF";         // 格線
  const SURFACE = "#FFFAF8";      // 卡片底色（重疊的點外圈留一圈底色，分得開）
  const ORDER = ["MPT", "BL (none views)", "BL (momentum views)", "BL (ml views)"];   // 全頁固定順序
  const dot = (k) => `<span class="sdot sdot--${STRATEGY[k].dot}"></span>`;
  const axis = (title, fmt) => ({
    title: { display: !!title, text: title, color: INK_2 },
    ticks: { color: INK_2, callback: fmt },
    grid: { color: GRID },
    border: { display: false },
  });

  /** 全頁共用的顏色記號：四組策略的圓點＋名稱，放在區塊最上面 */
  function renderLegend() {
    el("btLegend").innerHTML = ORDER.map((k) => `<li>${dot(k)}${label(k)}${k === "BL (ml views)" ? "<small>（建議）</small>" : ""}</li>`).join("");
    // 分段夏普值的圖例：MPT 是虛線（差距 0），其餘三組是點
    el("segLegend").innerHTML = ORDER.filter((k) => k !== "MPT").map((k) => `<li>${dot(k)}${label(k)}</li>`).join("")
      + `<li><span class="legend-dash" aria-hidden="true"></span>MPT（虛線＝0）</li>`;
  }

  /** 散點圖上直接標策略名稱（不用另外的圖例）：標在點的右邊，太靠右就改標左邊 */
  const pointLabels = {
    id: "pointLabels",
    afterDatasetsDraw(c) {
      const { ctx, chartArea } = c;
      ctx.save();
      ctx.font = '600 12px "Noto Sans TC", sans-serif';
      ctx.fillStyle = INK;
      ctx.textBaseline = "middle";
      c.data.datasets.forEach((ds, i) => {
        const p = c.getDatasetMeta(i).data[0];
        if (!p) return;
        const text = ds.label;
        const right = p.x + 12 + ctx.measureText(text).width < chartArea.right;
        ctx.textAlign = right ? "left" : "right";
        ctx.fillText(text, p.x + (right ? 12 : -12), p.y);
      });
      ctx.restore();
    },
  };

  /** ① 整段績效：報酬–波動散點圖＋表格（MPT 當基準列，下面三列是同一個 BL 換觀點） */
  function renderPerformance(rows) {
    const by = Object.fromEntries(rows.map((r) => [r.strategy, r]));
    const vols = rows.map((r) => r["Annualized Volatility"]);
    const rets = rows.map((r) => r["Annualized Return"]);
    // 軸的範圍取整數刻度（波動每 0.5%、報酬每 1%），刻度才不會重複或停在奇怪的小數
    const span = (xs, step) => [Math.floor((Math.min(...xs) * 100 - step / 2) / step) * step, Math.ceil((Math.max(...xs) * 100 + step / 2) / step) * step];
    const [x0, x1] = span(vols, 0.5);
    const [y0, y1] = span(rets, 1);
    chart("riskReturnChart", {
      type: "scatter",
      data: {
        datasets: ORDER.map((k) => ({
          label: label(k),
          data: [{ x: by[k]["Annualized Volatility"] * 100, y: by[k]["Annualized Return"] * 100 }],
          backgroundColor: STRATEGY[k].color,
          borderColor: SURFACE,
          borderWidth: 2,
          pointRadius: k === "BL (ml views)" ? 8 : 6.5,
          pointHoverRadius: 9,
        })),
      },
      options: {
        layout: { padding: { right: 8 } },
        scales: {
          x: { ...axis("年化波動（越左越穩）", (v) => `${v.toFixed(1)}%`), min: x0, max: x1, ticks: { color: INK_2, stepSize: 0.5, callback: (v) => `${v.toFixed(1)}%` } },
          y: { ...axis("年化報酬", (v) => `${v.toFixed(0)}%`), min: y0, max: y1, ticks: { color: INK_2, stepSize: 1, callback: (v) => `${v.toFixed(0)}%` } },
        },
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}：報酬 ${c.parsed.y.toFixed(1)}%、波動 ${c.parsed.x.toFixed(1)}%` } },
        },
      },
      plugins: [pointLabels],
    });

    // 表格：每欄最好的值加粗；MPT 下方加一條較粗的分隔線（基準 vs 三種 BL）
    const best = (k, dir) => (dir > 0 ? Math.max : Math.min)(...rows.map((r) => r[k]));
    const cols = [["Annualized Return", 1, pct], ["Annualized Volatility", -1, pct], ["Sharpe Ratio", 1, (x) => num(x, 3)], ["Max Drawdown", 1, pct]];
    const pb = el("perfBody");
    ORDER.forEach((k) => {
      const r = by[k];
      const cells = cols.map(([c, dir, f]) => (r[c] === best(c, dir) ? `<strong>${f(r[c])}</strong>` : f(r[c])));
      const tag = k === "MPT" ? ' <small class="row-tag">基準</small>' : "";
      addRow(pb, [`${dot(k)}<strong>${label(k)}</strong>${tag}`, ...cells], ["", "num", "num", "num", "num"]);
      if (k === "MPT") pb.lastElementChild.classList.add("perf-table__baseline");
    });

    // 一句話結論：從資料算，不寫死
    const ml = by["BL (ml views)"], mom = by["BL (momentum views)"];
    const sharpes = rows.map((r) => r["Sharpe Ratio"]);
    const top = ml["Sharpe Ratio"] === Math.max(...sharpes);
    el("perfTakeaway").innerHTML =
      `BL（ML 觀點）年化報酬 <strong>${pct(ml["Annualized Return"])}</strong>、夏普值 <strong>${num(ml["Sharpe Ratio"], 3)}</strong>` +
      `${top ? "，四組中最高" : ""}；四組的波動都在 ${pct(Math.min(...vols))}～${pct(Math.max(...vols))} 之間，` +
      `多出來的報酬不是靠多承擔風險換來的。動能觀點反而最差（夏普值 ${num(mom["Sharpe Ratio"], 3)}），所以沒有採用。`;
  }

  /** ② 各年度報酬：分組長條圖（年份 × 四組策略）＋可展開的數字表格 */
  function renderYearly(yearly) {
    const years = yearly.map((y) => y.period.slice(0, 4));
    chart("yearlyChart", {
      type: "bar",
      data: {
        labels: years,
        datasets: ORDER.map((k) => ({
          label: label(k),
          data: yearly.map((y) => y[k] * 100),
          backgroundColor: STRATEGY[k].color,
          borderRadius: 4,
          borderSkipped: "start",          // 只有離開基準線的那一端是圓角
          categoryPercentage: 0.72,
          barPercentage: 0.88,             // 同一年的長條之間留一點空隙
        })),
      },
      options: {
        scales: {
          x: { ticks: { color: INK_2 }, grid: { display: false }, border: { color: GRID } },
          y: axis("", (v) => `${v}%`),
        },
        plugins: {
          legend: { display: false },     // 圖例用圖下方的 #btLegend（HTML，和全站色點一致）
          tooltip: { callbacks: { label: (c) => `${c.dataset.label}：${c.parsed.y > 0 ? "+" : ""}${c.parsed.y.toFixed(1)}%` } },
        },
      },
    });

    const keys = ORDER.filter((k) => k in yearly[0]);
    el("yearlyHead").innerHTML = `<tr><th scope="col">持有期</th>${keys.map((k) => `<th scope="col" class="num">${dot(k)}${label(k)}</th>`).join("")}</tr>`;
    const yb = el("yearlyBody");
    yearly.forEach((y) => addRow(yb, [y.period.slice(0, 4), ...keys.map((k) => pct(y[k]))], ["", ...keys.map(() => "num")]));

    // 結論：ML 觀點跟只用均衡一樣的年份＝那年沒下觀點
    const same = yearly.filter((y) => Math.abs(y["BL (ml views)"] - y["BL (none views)"]) < 1e-9).map((y) => y.period.slice(0, 4));
    const wins = yearly.filter((y) => y["BL (ml views)"] - y["BL (none views)"] > 1e-9).map((y) => y.period.slice(0, 4));
    const mptBest = yearly.filter((y) => keys.every((k) => y.MPT >= y[k])).map((y) => y.period.slice(0, 4));
    el("yearlyTakeaway").innerHTML =
      `${same.length ? `${same.join("、")} 年 ML 模型沒有把握、沒下觀點，結果和只用均衡相同；` : ""}` +
      `有下觀點的 ${yearly.length - same.length} 年裡，<strong>${wins.length} 年勝過只用均衡</strong>（${wins.join("、")}）。` +
      (mptBest.length ? `但 MPT 在 ${mptBest.join("、")} 年是四組裡最好的，所以不是每一年都贏，要看整段。` : "");
  }

  /** ③-1 bootstrap 抽樣分布：每組比較一張小直方圖；差距 ≤ 0 的長條塗灰，灰色佔的比例就是 p 值 */
  function renderBootstrap(summary, hist) {
    const box = el("bootCharts");
    box.innerHTML = "";
    summary.forEach((r, i) => {
      const bins = hist.filter((h) => h.A === r.A && h.B === r.B);
      const sig = r.p_one_sided < 0.05;
      const fig = document.createElement("figure");
      fig.className = "boot-chart";
      fig.innerHTML = `
        <figcaption>${label(r.A)} <span class="muted">vs</span> ${label(r.B)}</figcaption>
        <div class="boot-chart__plot"><canvas id="bootChart${i}" role="img" aria-label="${label(r.A)} 減 ${label(r.B)} 夏普差距的抽樣分布"></canvas></div>
        <p class="boot-chart__stat">差距 <strong>${signed(r.diff, 3)}</strong>（95% 區間 ${signed(r.ci_low, 3)} ～ ${signed(r.ci_high, 3)}）・
          ${sig ? `<span class="tag-ok">p = ${r.p_one_sided.toFixed(2)} 顯著</span>` : `p = ${r.p_one_sided.toFixed(2)} 不顯著`}</p>`;
      box.appendChild(fig);
      chart(`bootChart${i}`, {
        type: "bar",
        data: {
          labels: bins.map((h) => ((h.left + h.right) / 2).toFixed(3)),
          datasets: [{
            data: bins.map((h) => h.count),
            backgroundColor: bins.map((h) => ((h.left + h.right) / 2 <= 0 ? "#D9D0C9" : STRATEGY[r.A].color)),
            categoryPercentage: 1,
            barPercentage: 0.9,
          }],
        },
        options: {
          scales: {
            x: { ticks: { color: INK_2, maxTicksLimit: 5, maxRotation: 0, callback: (v, idx) => signed(Number(bins[idx].left.toFixed(2)), 2) }, grid: { display: false }, border: { color: GRID } },
            y: { display: false },
          },
          plugins: {
            legend: { display: false },
            tooltip: { callbacks: {
              title: (items) => { const h = bins[items[0].dataIndex]; return `差距 ${signed(h.left, 3)} ～ ${signed(h.right, 3)}`; },
              label: (c) => `${c.parsed.y} 次（共 5,000 次）`,
            } },
          },
        },
      });
    });
  }

  /** 啞鈴圖：每個區段一條灰線，從最低到最高的夏普值；四組策略是線上的點 */
  const dumbbellLines = {
    id: "dumbbellLines",
    beforeDatasetsDraw(c) {
      const { ctx, scales: { x, y } } = c;
      ctx.save();
      ctx.strokeStyle = "#D9D0C9";
      ctx.lineWidth = 3;
      ctx.lineCap = "round";
      c.options.plugins.dumbbellLines.rows.forEach((vals, row) => {
        ctx.beginPath();
        ctx.moveTo(x.getPixelForValue(Math.min(...vals)), y.getPixelForValue(row));
        ctx.lineTo(x.getPixelForValue(Math.max(...vals)), y.getPixelForValue(row));
        ctx.stroke();
      });
      // 0 的參考線（MPT 的位置）
      ctx.strokeStyle = "#B8AFA3";
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(x.getPixelForValue(0), y.top);
      ctx.lineTo(x.getPixelForValue(0), y.bottom);
      ctx.stroke();
      ctx.restore();
    },
  };

  /**
   * ③-2 分段夏普值：啞鈴圖＋可展開的數字表格。
   * 各區段之間的夏普值差很多（2022 是 −1.4、高波動日是 2.6），畫原始值會讓同一列的點擠在一起；
   * 所以畫「和 MPT 的差距」：MPT 固定在 0 的虛線上，三種 BL 落在線的哪一邊、離多遠一眼就看得出來。
   */
  function renderSegments(segments) {
    const segs = [...new Set(segments.map((s) => s.segment))];
    const strats = ORDER.filter((k) => segments.some((s) => s.strategy === k));
    const val = (seg, st) => segments.find((s) => s.segment === seg && s.strategy === st).sharpe;
    const gap = (seg, st) => val(seg, st) - val(seg, "MPT");
    const bls = strats.filter((k) => k !== "MPT");
    chart("segChart", {
      type: "scatter",
      data: {
        datasets: bls.map((k) => ({
          label: label(k),
          data: segs.map((seg, row) => ({ x: gap(seg, k), y: row, raw: val(seg, k) })),
          backgroundColor: STRATEGY[k].color,
          borderColor: SURFACE,
          borderWidth: 2,
          pointRadius: k === "BL (ml views)" ? 7 : 5.5,
          pointHoverRadius: 8,
        })),
      },
      options: {
        scales: {
          x: axis("夏普值和 MPT 的差距（MPT＝0，右邊＝比 MPT 好）", (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)}`),
          y: { reverse: true, min: -0.6, max: segs.length - 0.4, grid: { display: false }, border: { display: false },
               afterBuildTicks: (sc) => { sc.ticks = segs.map((_, i) => ({ value: i })); },
               ticks: { color: INK, callback: (v) => segs[v] ?? "" } },
        },
        plugins: {
          legend: { display: false },
          dumbbellLines: { rows: segs.map((seg) => [0, ...bls.map((k) => gap(seg, k))]) },
          tooltip: { callbacks: {
            title: (items) => segs[items[0].parsed.y],
            label: (c) => `${c.dataset.label}：夏普值 ${c.raw.raw.toFixed(2)}（比 MPT ${c.parsed.x > 0 ? "+" : ""}${c.parsed.x.toFixed(2)}）`,
          } },
        },
      },
      plugins: [dumbbellLines],
    });

    el("segHead").innerHTML = `<tr><th scope="col">區段</th>${strats.map((k) => `<th scope="col" class="num">${dot(k)}${label(k).replace("BL（", "").replace("）", "")}</th>`).join("")}</tr>`;
    const sb = el("segBody");
    segs.forEach((seg) => addRow(sb, [seg, ...strats.map((st) => num(val(seg, st), 2))], ["", ...strats.map(() => "num")]));
  }

  function renderBacktest(b) {
    renderLegend();
    renderPerformance(b.performance);
    renderYearly(b.yearly);
    renderBootstrap(b.bootstrap, b.bootstrapHist || []);
    renderSegments(b.segments);
    // 分段夏普值的一句話結論：ML 觀點在幾段贏 MPT；哪幾段和只用均衡完全一樣（沒下觀點）
    const segNames = [...new Set(b.segments.map((r) => r.segment))];
    const segSharpe = (seg, k) => b.segments.find((r) => r.segment === seg && r.strategy === k).sharpe;
    const mlWins = segNames.filter((g) => segSharpe(g, "BL (ml views)") > segSharpe(g, "MPT"));
    const same = segNames.filter((g) => Math.abs(segSharpe(g, "BL (ml views)") - segSharpe(g, "BL (none views)")) < 1e-9);
    el("segTakeaway").innerHTML =
      `BL（ML 觀點）在 ${segNames.length} 段中有 <strong>${mlWins.length} 段</strong>夏普值高於 MPT` +
      `${mlWins.length < segNames.length ? `（輸的是：${segNames.filter((g) => !mlWins.includes(g)).join("、")}）` : ""}，` +
      `不是只靠某一段撐起來。` +
      (same.length ? `${same.join("、")}沒有下觀點，所以和只用均衡完全一樣。` : "");
    // Ω 敏感度的一句話結論：由資料算出夏普值範圍，和「只用均衡」比較
    const oSharpe = b.omega.map((o) => o.sharpe);
    const oLo = Math.min(...oSharpe), oHi = Math.max(...oSharpe);
    const priorSharpe = b.performance.find((p) => p.strategy === "BL (none views)")["Sharpe Ratio"];
    const oScales = b.omega.map((o) => o.omega_scale);
    const best = b.omega.find((o) => o.sharpe === oHi).omega_scale;
    el("omegaTakeaway").innerHTML =
      `Ω 從 ${Math.min(...oScales)} 倍調到 ${Math.max(...oScales)} 倍，夏普值都在 <strong>${num(oLo, 3)}～${num(oHi, 3)}</strong>，` +
      `${oLo > priorSharpe ? `全部高於只用均衡的 ${num(priorSharpe, 3)}` : `只用均衡是 ${num(priorSharpe, 3)}`}。` +
      `越相信觀點（Ω 越小）成績越好，但定案仍用 1 倍，沒有改成表現最好的 ${best} 倍：那樣等於用回測挑參數。`;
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
          { label: "目標權重", data: ex.map((r) => +(r.target_weight * 100).toFixed(1)), backgroundColor: "#E8C3B9" },
          { label: "實際權重", data: ex.map((r) => +(r.actual_weight * 100).toFixed(1)), backgroundColor: "#55654A" },
        ],
      },
      options: {
        scales: { y: { ticks: { callback: (v) => `${v}%` } } },
        plugins: { legend: { position: "bottom" }, tooltip: { callbacks: { label: (c) => `${c.dataset.label}：${c.parsed.y}%` } } },
      },
    });

    // 權重的一句話結論：最大落差是哪一檔、差幾個百分點
    const gaps = ex.map((r) => ({ code: r.code, gap: (r.actual_weight - r.target_weight) * 100 }));
    const worst = gaps.reduce((a, b) => (Math.abs(b.gap) > Math.abs(a.gap) ? b : a));
    el("weightTakeaway").innerHTML =
      `${ex.length} 檔的實際權重和目標最多只差 <strong>${Math.abs(worst.gap).toFixed(1)} 個百分點</strong>（${worst.code}，${worst.gap > 0 ? "多買" : "少買"}），整體配置和建議幾乎一樣。`;

    // 實施差額四個組成，換成 bps（除以「決策價全部買齊」的金額）
    const paper = ex.reduce((t, r) => t + r.target_shares * r.decision_price, 0);
    const parts = [["延遲", "delay_cost"], ["補單", "missed_fill_cost"], ["執行", "execution_cost"], ["機會", "opportunity_cost"]];
    const bps = parts.map(([, k]) => ex.reduce((t, r) => t + r[k], 0) / paper * 1e4);
    // 實施差額的一句話結論：最大的組成是哪一項、佔合計幾成
    const isTotal = bps.reduce((a, b) => a + b, 0);
    const top = bps.indexOf(Math.max(...bps));
    el("isTakeaway").innerHTML =
      `合計 <strong>${isTotal.toFixed(0)} bps</strong>（約 ${(isTotal / 100).toFixed(1)}%），其中「${parts[top][0]}」就佔 ${bps[top].toFixed(0)} bps。` +
      (parts[top][0] === "補單" ? `成本主要不是價差，而是第一天沒買到、隔天價格已經漲上去。` : "");
    chart("isChart", {
      type: "bar",
      data: {
        labels: [...parts.map(([n]) => n), "合計"],
        datasets: [{
          data: [...bps, bps.reduce((a, b) => a + b, 0)].map((v) => +v.toFixed(1)),
          backgroundColor: ["#B8AFA3", "#A9524C", "#55654A", "#B8834A", "#4A4238"],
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
