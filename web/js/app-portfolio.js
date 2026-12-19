/**
 * app-portfolio.js
 *
 * 【功能說明】
 * 建議投資組合視圖模組：MPT vs Black–Litterman（BL）
 * 1. 目前建議（/api/compare）：用到最新一天的全部資料，在同一個目標波動度下求 MPT 與 BL 的配置；
 *    BL 目前只用市場均衡報酬，自動產生的觀點（views.py）列出供參考、標明「若採用」的效果。
 * 2. 歷史驗證（/api/walkforward）：同一套方法每年底重新估計的 walk-forward 回測，比較結果畫完後才載入：
 *    累積報酬圖、整段績效（每個指標附計算標準與前提假設）、逐年報酬、交易成本、每年的權重與觀點、
 *    交易紀錄（可切換模型並下載 CSV）。
 * 結果摘要（不含每日淨值與逐筆交易）存入 localStorage，便於匯出評估報告。
 */

// 確保全域命名空間物件 RoboAdvisor 存在（若尚未建立則初始化為空物件）
window.RoboAdvisor = window.RoboAdvisor || {};

RoboAdvisor.portfolioView = (function () {
  // 1. 常數與色盤設定
  const STORAGE_KEY = "roboAdvisorProfile";
  // 每檔標的固定一個顏色（依後端回傳的資產順序），兩張圓環圖的同一檔顏色才會一致
  // 試驗版（stockable 規格）：曜石黑、品牌綠、青、赭、靛、石板灰、莓紅、淺灰；紫色保留給 ML 模型輸出
  const PALETTE = ["#18181B", "#2F9E44", "#0E7490", "#A16207", "#6366F1", "#64748B", "#BE185D", "#94A3B8"];
  // walk-forward 四條線：MPT、BL（只用均衡）、BL（動能觀點）、策略基準
  const WF_SERIES = [
    { key: "mpt", label: "MPT", color: "#18181B", dash: [] },
    { key: "blPrior", label: "BL（只用均衡）", color: "#1F7A29", dash: [] },
    { key: "blViews", label: "BL（動能觀點）", color: "#0E7490", dash: [6, 3] },
    { key: "benchmark", label: "策略基準", color: "#8A94A6", dash: [2, 3] },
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
    const summary = (m) => ({
      holdings: m.holdings.map((h) => ({ code: h.code, name: h.name, weight: Number(h.weight.toFixed(4)) })),
      expectedReturn: m.expectedReturn,
      volatility: m.volatility,
      sharpe: m.sharpe,
    });
    profile.portfolio = {
      effectiveScore: score,
      asOf: result.asOf,
      targetVolatility: result.targetVolatility,
      estimationPeriod: result.estimationPeriod,
      viewProvider: result.viewProvider,
      viewsApplied: result.viewsApplied,
      views: result.views.map(({ diagnostics, ...v }) => v),
      mpt: summary(result.mpt),
      bl: summary(result.bl),
      blWithViews: summary(result.blWithViews),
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

  // 圓環圖外側標籤：每一塊旁邊直接寫標的名稱與權重，不用把滑鼠移上去看 tooltip
  const LABEL_NAME_FONT = '700 12px "Noto Sans TC", "Manrope", sans-serif';
  const LABEL_PCT_FONT = '500 11px ui-monospace, Menlo, Consolas, monospace';   // 權重用等寬字
  const LABEL_LINE_H = 30;   // 一個標籤兩行（名稱＋權重）的高度；相鄰標籤至少隔這麼遠才不會重疊
  const LABEL_GAP = 22;      // 標籤文字離圓環外緣的距離
  const LABEL_MIN_WIDTH = 360;  // 畫布比這窄（手機）就不畫外側標籤，改用圖下方的清單（.donut-legend）

  /** 量出最長的標的名稱有多寬，決定圓環左右要留多少空間給標籤 */
  function labelSpace(names) {
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.font = LABEL_NAME_FONT;
    const widest = Math.max(...names.map((n) => ctx.measureText(n).width), 40);
    return Math.ceil(widest) + LABEL_GAP + 8;
  }

  /**
   * Chart.js 外掛：圓環畫完後，在每一塊的外側畫「引線＋名稱＋權重」。
   * 左右兩邊各自由上到下排序，太近就往下推、超出畫布就往上推，避免小塊標籤擠在一起。
   */
  const sliceLabels = {
    id: "sliceLabels",
    afterDatasetsDraw(chart) {
      // 同一個條件決定「畫外側標籤」或「顯示下方清單」，兩者剛好一個出現
      const narrow = chart.width < LABEL_MIN_WIDTH;
      const legend = chart.canvas.closest(".compare-col")?.querySelector(".donut-legend");
      if (legend) legend.hidden = !narrow;
      if (narrow) return;
      const dataset = chart.data.datasets[0];
      const names = dataset.names || [];
      const items = chart.getDatasetMeta(0).data.map((arc, i) => {
        const { x, y, startAngle, endAngle, outerRadius } =
          arc.getProps(["x", "y", "startAngle", "endAngle", "outerRadius"], true);
        const mid = (startAngle + endAngle) / 2;   // 這一塊的中間角度
        const cos = Math.cos(mid);
        const sin = Math.sin(mid);
        return { i, x, y, r: outerRadius, cos, sin, right: cos >= 0, labelY: y + sin * (outerRadius + 12) };
      });

      const top = LABEL_LINE_H / 2;
      const bottom = chart.height - LABEL_LINE_H / 2;
      for (const side of [true, false]) {
        const group = items.filter((it) => it.right === side).sort((a, b) => a.labelY - b.labelY);
        // 由上往下：和上一個太近就往下推
        for (let k = 0; k < group.length; k++) {
          const min = k === 0 ? top : group[k - 1].labelY + LABEL_LINE_H;
          group[k].labelY = Math.max(group[k].labelY, min);
        }
        // 由下往上：超出畫布底部就往上推
        for (let k = group.length - 1; k >= 0; k--) {
          const max = k === group.length - 1 ? bottom : group[k + 1].labelY - LABEL_LINE_H;
          group[k].labelY = Math.min(group[k].labelY, max);
        }
      }

      const { ctx } = chart;
      ctx.save();
      for (const it of items) {
        const dir = it.right ? 1 : -1;
        const edgeX = it.x + it.cos * it.r;              // 引線起點：圓環外緣
        const edgeY = it.y + it.sin * it.r;
        const elbowX = it.x + it.cos * (it.r + 8);       // 往外延伸一小段
        const elbowY = it.y + it.sin * (it.r + 8);
        const textX = it.x + dir * (it.r + LABEL_GAP);   // 標籤文字的水平位置（左右兩欄對齊）

        ctx.strokeStyle = dataset.backgroundColor[it.i];
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(edgeX, edgeY);
        ctx.lineTo(elbowX, elbowY);
        ctx.lineTo(textX - dir * 4, it.labelY);
        ctx.stroke();

        ctx.textAlign = it.right ? "left" : "right";
        ctx.textBaseline = "middle";
        ctx.fillStyle = "#111827";
        ctx.font = LABEL_NAME_FONT;
        ctx.fillText(names[it.i], textX, it.labelY - 7);
        ctx.fillStyle = "#636A77";
        ctx.font = LABEL_PCT_FONT;
        ctx.fillText(`${dataset.data[it.i].toFixed(1)}%`, textX, it.labelY + 8);
      }
      ctx.restore();
    },
  };

  /** 圓環圖：只畫權重 > 0 的標的，顏色依 colorOf 對應；每一塊旁邊直接標出名稱與權重 */
  function drawDoughnut(canvasId, holdings, colorOf) {
    const names = holdings.map((h) => h.name);
    const side = labelSpace(names);
    // 螢幕報讀器讀不到畫在畫布上的字，所以把完整配置也寫進 aria-label
    const canvas = el(canvasId);
    if (canvas) {
      const title = canvasId.startsWith("mpt") ? "MPT" : "Black–Litterman";
      canvas.setAttribute("aria-label",
        `${title} 配置：` + holdings.map((h) => `${h.name} ${(h.weight * 100).toFixed(1)}%`).join("、"));
    }
    // 手機用的名稱清單（CSS 只在窄螢幕顯示），依權重由大到小，和圓環圖同色
    const legend = el(canvasId.replace("Canvas", "Legend"));
    if (legend) {
      legend.innerHTML = holdings.map((h) =>
        `<li><span class="donut-legend__dot" style="background:${colorOf(h.code)}"></span>` +
        `<span>${escapeHtml(h.name)}</span><span>${(h.weight * 100).toFixed(1)}%</span></li>`).join("");
    }
    makeChart(canvasId, {
      type: "doughnut",
      data: {
        labels: holdings.map((h) => `${h.name}（${h.code}）`),
        datasets: [{
          data: holdings.map((h) => Number((h.weight * 100).toFixed(2))),
          names,                           // 給 sliceLabels 外掛用的短名稱
          backgroundColor: holdings.map((h) => colorOf(h.code)),
          borderColor: "#FFFFFF",          // 扇形之間的分隔線用卡片的白色
          borderWidth: 2,
        }],
      },
      plugins: [sliceLabels],
      options: {
        // 尺寸由 CSS 容器（.compare-col__chart 的 aspect-ratio）決定，避免圖表越縮越小
        responsive: true,
        maintainAspectRatio: false,
        cutout: "55%",
        // 左右留給外側標籤；畫布太窄（手機）不畫標籤，也就不用留
        layout: { padding: ({ chart }) => (chart.width < LABEL_MIN_WIDTH ? 4 : { left: side, right: side, top: 14, bottom: 14 }) },
        plugins: {
          legend: { display: false },
          tooltip: { callbacks: { label: (c) => `${c.label}：${c.parsed.toFixed(1)}%` } },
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

  /** 把後端的觀點轉成中文敘述 */
  function viewTitle(v, nameOf) {
    const [a, b] = v.assets.map(nameOf);
    return v.type === "absolute"
      ? `${a} 年化報酬約 ${pct(v.q, 1)}`
      : `${a} 未來一年報酬比 ${b} 高 ${pct(v.q, 1)}`;
  }

  function renderViews(result) {
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const applied = result.viewsApplied;
    el("viewsTitle").textContent = applied ? "BL 採用的投資觀點（自動產生）" : "BL 投資觀點（自動產生，目前未採用）";
    el("viewsIntro").textContent =
      `觀點由動能訊號在 ${result.asOf} 自動產生：比較各標的過去 12 個月（跳過最近 1 個月）的漲幅，預測強勢標的未來一年勝過弱勢標的；` +
      "預期差距與信心用過去同一訊號的實際結果校準，信心決定 BL 的不確定性 Ω。" +
      (applied ? "" : "下方 walk-forward 顯示這類觀點過去沒有改善績效，所以目前的 BL 配置只用市場均衡，觀點僅供參考；之後改用機器學習產生的觀點，驗證有效後再採用。");
    const list = el("viewList");
    list.innerHTML = "";
    if (!result.views.length) {
      const li = document.createElement("li");
      li.className = "view-item";
      li.textContent = "目前沒有觀點：訊號在歷史資料中無效（命中率未超過 50%）。";
      list.appendChild(li);
    }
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
            → 觀點 <strong>${pct(v.q)}</strong> → ${applied ? "BL 後驗" : "若採用，BL 後驗"} <strong>${pct(v.posterior)}</strong></span>
        </div>
      `;
      li.querySelector(".view-item__title").textContent = viewTitle(v, nameOf);
      li.querySelector(".view-item__reason").textContent = v.reason;
      list.appendChild(li);
    });
    const other = applied ? null : result.blWithViews;
    el("viewsWhatIf").textContent = other
      ? "若採用這些觀點，BL 配置會變成：" +
      other.holdings.map((h) => `${h.name} ${pct(h.weight)}`).join("、") +
      `（預期報酬 ${pct(other.expectedReturn)}，波動 ${pct(other.volatility)}）。`
      : "";
  }

  /** 表頭上方的共同前提：資料頻率、期間、年化因子、無風險利率、MAR、初始資金、再平衡規則 */
  function basisText(b) {
    const parts = [
      `資料頻率：${b.frequency}報酬`,
      `期間 ${b.start} ~ ${b.end}（${b.days} 個交易日，約 ${b.years.toFixed(2)} 年）`,
      `年化因子 ${b.annualizationFactor}`,
      `無風險利率 ${pct(b.riskFree, 2)}`,
      `Sortino MAR ${pct(b.mar, 2)}`,
      `初始資金 ${money(b.capital)}`,
      `${b.rebalanceRule}（共 ${b.rebalances} 次）`,
      "除特別標示外，皆為扣除交易成本後",
    ];
    if (!b.annualized) parts.push("回測期未滿一年，年化指標不顯示（GIPS 原則）");
    return parts.join("｜");
  }

  /** 交易成本明細（四個策略）與成本假設說明 */
  function renderCosts(wf) {
    const keys = WF_SERIES.map((s) => s.key);
    const body = el("costBody");
    body.innerHTML = "";
    [
      ["交易成本合計", "total", money, -1],
      ["　建倉（首次買進）", "initial", money, 0],
      ["　再平衡與重新估計", "rebalance", money, 0],
      ["　手續費", "fee", money, 0],
      ["　證交稅", "tax", money, 0],
      ["　買賣價差", "spread", money, 0],
      ["成本占初始資金", "shareOfCapital", (x) => pct(x, 2), -1],
    ].forEach(([label, field, fmt, dir]) =>
      multiRow(body, label, keys.map((k) => wf.strategies[k].costs[field]), fmt, dir));
    multiRow(body, "年化報酬（成本加倍）", keys.map((k) => wf.strategies[k].netAnnualizedReturn2x),
      (x) => pct(x, 2), 1);

    const a = wf.costAssumptions;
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
      "「成本加倍」為各項成本 × 2 的敏感度分析。ETF 管理費已反映在價格中，不另外扣除；資金規模小，市場衝擊忽略不計。";
  }

  // 4-1. 交易紀錄（walk-forward）
  const HIGH_COST_RATE = 0.01; // 成本率超過 1% 時標示（多半是小額交易被最低手續費吃掉）
  const TRADE_MODELS = { mpt: "MPT", blPrior: "BL（只用均衡）", blViews: "BL（動能觀點）" };
  const TRADE_TYPE_CLASS = { 建倉: "init", 再平衡: "rebal", 重新估計: "reest" };
  let tradeModel = "mpt";
  let current = { score: null, result: null, wf: null };

  /** 依日期分組顯示：摘要列（類型、筆數、換手率、成本、交易後淨值），展開看逐檔明細 */
  function renderTrades(wf, result) {
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const events = wf.strategies[tradeModel].trades;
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
          <span class="trade-event__type trade-event__type--${TRADE_TYPE_CLASS[e.type] || "rebal"}">${e.type}</span>
          <span>${e.trades.length} 筆</span>
          <span>換手率（單邊）${turnover}</span>
          <span>成本 ${money(e.cost)}</span>
          <span>交易後淨值 ${money(e.navAfter)}</span>
          <span>現金 ${money(e.cashAfter)}</span>
        </summary>
        <div class="table-scroll">
          <table class="compare-table trade-table">
            <thead>
              <tr>
                <th scope="col">標的</th><th scope="col">買賣</th>
                <th scope="col" class="num">交易前權重</th><th scope="col" class="num">目標權重</th>
                <th scope="col" class="num">交易金額</th><th scope="col" class="num">成交價</th>
                <th scope="col" class="num">股數</th><th scope="col" class="num">手續費</th>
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
          tr.title = `成本率 ${pct(rate, 1)}：交易金額小，手續費以最低 ${wf.costAssumptions.minFee} 元計`;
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

    const countOf = (type) => events.filter((e) => e.type === type).length;
    const count = events.reduce((n, e) => n + e.trades.length, 0);
    const cost = events.reduce((n, e) => n + e.cost, 0);
    const highCost = events.reduce((n, e) => n + e.trades.filter((t) => t.total / t.amount > HIGH_COST_RATE).length, 0);
    el("tradeSummary").textContent =
      `${TRADE_MODELS[tradeModel]}：共 ${events.length} 次交易日（建倉 ${countOf("建倉")} 次、再平衡 ${countOf("再平衡")} 次、` +
      `重新估計 ${countOf("重新估計")} 次）、${count} 筆買賣，成本合計 ${money(cost)}` +
      (highCost ? `；成本率超過 1% 的有 ${highCost} 筆` : "");
  }

  /** 共用：檔名後段（風險分數與回測期間） */
  const fileSuffix = (wf, score) => `score${score}_${wf.backtestPeriod[0]}_${wf.backtestPeriod[1]}`;

  /** 下載三個模型的交易紀錄 Excel：每個模型一個工作表 */
  function downloadTradesXlsx(wf, result, score) {
    const header = ["日期", "類型", "標的", "名稱", "買賣", "交易前權重", "目標權重", "交易金額(元)",
      "成交價(當日開盤、還原價)", "股數", "手續費(元)", "證交稅(元)", "價差成本(元)", "成本合計(元)",
      "成本率", "當次換手率(單邊)", "交易後淨值(元)"];
    const formats = ["text", "text", "text", "text", "text", "pct", "pct", "int",
      "num", "int", "num", "num", "num", "num", "pct", "pct", "int"];
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const sheets = Object.entries(TRADE_MODELS).map(([key, label]) => {
      const rows = [];
      wf.strategies[key].trades.forEach((e) => {
        e.trades.forEach((t) => {
          rows.push([e.date, e.type, t.code, nameOf(t.code), t.side, t.weightBefore, t.weightTarget, t.amount,
            t.price, t.shares, t.fee, t.tax, t.spread, t.total, t.total / t.amount, e.turnover, e.navAfter]);
        });
      });
      return { name: label, header, formats, rows };
    });
    XlsxWriter.download(`walkforward_trade_log_${fileSuffix(wf, score)}.xlsx`, sheets);
  }

  /** 下載三個模型每次交易後的持股與現金明細 Excel：每檔一列，最後一列現金；市值合計 + 現金 = 交易後淨值 */
  function downloadHoldingsXlsx(wf, result, score) {
    const header = ["日期", "類型", "標的", "名稱", "股數", "成交價(當日開盤、還原價)", "市值(元)", "權重", "交易後淨值(元)"];
    const formats = ["text", "text", "text", "text", "int", "num", "int", "pct", "int"];
    const nameOf = (code) => (result.assets.find((a) => a.code === code) || { name: code }).name;
    const sheets = Object.entries(TRADE_MODELS).map(([key, label]) => {
      const rows = [];
      wf.strategies[key].trades.forEach((e) => {
        e.holdings.forEach((h) => {
          rows.push([e.date, e.type, h.code, nameOf(h.code), h.shares, h.price, h.value, h.value / e.navAfter, e.navAfter]);
        });
        rows.push([e.date, e.type, "現金", "現金", null, null, e.cashAfter, e.cashAfter / e.navAfter, e.navAfter]);
      });
      return { name: label, header, formats, rows };
    });
    XlsxWriter.download(`walkforward_holdings_${fileSuffix(wf, score)}.xlsx`, sheets);
  }

  /** 頁籤與下載按鈕只綁一次，透過 current 取得最新結果 */
  document.querySelectorAll(".trade-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      tradeModel = btn.dataset.model;
      document.querySelectorAll(".trade-tab").forEach((b) => {
        const active = b === btn;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-selected", String(active));
      });
      if (current.wf) renderTrades(current.wf, current.result);
    });
  });
  const tradesBtn = el("tradeXlsxBtn");
  if (tradesBtn) tradesBtn.addEventListener("click", () => current.wf && downloadTradesXlsx(current.wf, current.result, current.score));
  const holdingsBtn = el("holdingsXlsxBtn");
  if (holdingsBtn) holdingsBtn.addEventListener("click", () => current.wf && downloadHoldingsXlsx(current.wf, current.result, current.score));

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
        strategies: Object.fromEntries(Object.entries(wf.strategies).map(([k, { trades, ...v }]) => [k, { ...v, metrics: strip(v.metrics) }])),
        decisions: wf.decisions,
      };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(profile));
    } catch (e) {
      /* 瀏覽器限制寫入時，不影響畫面顯示 */
    }
  }

  // 每個分數算過一次就記住，切換風險類型再切回來時不用重算
  const wfCache = new Map();

  async function fetchWalkForward(score) {
    if (wfCache.has(score)) return wfCache.get(score);
    const res = await fetch("/api/walkforward", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ score }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const result = await res.json();
    wfCache.set(score, result);
    return result;
  }

  /** 比較頁畫完後再載入 walk-forward（約需數秒），失敗時只影響這一區塊 */
  async function loadWalkForward(score, result, token, isMine) {
    const status = el("wfStatus");
    const content = el("wfContent");
    if (!status || !content) return;
    status.textContent = "正在計算 walk-forward 回測（每年重新估計，約需數秒）…";
    status.classList.remove("hidden", "portfolio-status--error");
    content.classList.add("hidden");
    let wf;
    try {
      wf = await fetchWalkForward(score);
      if (token !== renderToken) return;   // 等待中使用者又切了別的類型，這份結果已經過時
    } catch (e) {
      if (token !== renderToken) return;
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
    renderCosts(wf);
    renderWfDecisions(wf, result);
    current = { score, result, wf };
    renderTrades(wf, result);
    if (isMine) saveWalkForward(wf);      // 只有自己的分數才存進評估報告
  }

  // 5. 向後端取得比較結果（同一分數只算一次）
  const cache = new Map();

  async function fetchCompare(score) {
    if (cache.has(score)) return cache.get(score);
    const res = await fetch("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ score }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const result = await res.json();
    cache.set(score, result);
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

  // 6. 風險類型切換
  // selected：目前選的按鈕（mine = 自己的分數；其他 = 三種類型的代表分數，見 index.html 的 data-score）
  let selected = "mine";
  const riskButtons = Array.from(document.querySelectorAll(".risk-switch__btn"));
  const TYPE_NAMES = { conservative: "保守型", moderate: "穩健型", aggressive: "積極型" };

  /** 讀問卷結果的投資人類型（conservative / moderate / aggressive），沒做過問卷回傳 null */
  function readInvestorType() {
    try {
      const profile = JSON.parse(localStorage.getItem(STORAGE_KEY)) || {};
      return profile.phase1 ? profile.phase1.investorType : null;
    } catch (e) {
      return null;
    }
  }

  /** 更新按鈕外觀：哪顆被選、「我的分數」顯示多少、哪一型是使用者自己的類型 */
  function updateRiskButtons(myScore) {
    const hasMine = myScore !== null && !Number.isNaN(myScore);
    const myType = readInvestorType();
    for (const btn of riskButtons) {
      const key = btn.dataset.risk;
      btn.setAttribute("aria-pressed", String(key === selected));
      btn.classList.toggle("is-mine-type", key === myType);   // 使用者自己的類型加一個小標記
      if (key === "mine") btn.disabled = !hasMine;            // 沒做問卷就不能選「我的分數」
    }
    el("riskMineScore").textContent = hasMine ? `分數 ${myScore}` : "未作答";
  }

  /** 依目前選的按鈕決定要用哪個分數；回傳 { score, isMine, label } */
  function currentChoice(myScore) {
    if (selected === "mine") return { score: myScore, isMine: true, label: "你的風險分數" };
    const btn = riskButtons.find((b) => b.dataset.risk === selected);
    return { score: Number(btn.dataset.score), isMine: false, label: `${TYPE_NAMES[selected]}的代表分數` };
  }

  /** 切換按鈕下方的提醒：看的不是自己的分數時，說清楚這只是示範、不會存進報告 */
  function updateNote(choice, hasMine) {
    const note = el("riskSwitchNote");
    let text = "";
    if (!choice.isMine) {
      text = `目前看的是${TYPE_NAMES[selected]}的代表分數（取該類型分數區間的中點），` +
        (hasMine ? "不是你的問卷結果，也不會存進你的評估報告。" : "你還沒做問卷，先看示範。");
    }
    note.textContent = text;
    note.classList.toggle("hidden", !text);
  }

  riskButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.disabled || btn.dataset.risk === selected) return;
      selected = btn.dataset.risk;
      render();
    });
  });

  // 7. 畫面渲染主函式
  // renderToken：每次 render 加一；非同步結果回來時若 token 已經變了，代表使用者又切了別的類型，丟掉舊結果
  let renderToken = 0;

  async function render() {
    if (!el("portfolioBlock")) return;
    const token = ++renderToken;

    const myScore = readEffectiveScore();
    const hasMine = myScore !== null && !Number.isNaN(myScore);
    if (!hasMine && selected === "mine") selected = "moderate";   // 沒做問卷：先顯示穩健型當示範
    updateRiskButtons(myScore);
    const choice = currentChoice(myScore);
    updateNote(choice, hasMine);
    const score = choice.score;

    setStatus(`正在由 Python 計算${choice.isMine ? "" : TYPE_NAMES[selected]}的 MPT 與 Black–Litterman 兩種配置…`, false);
    let result;
    try {
      result = await fetchCompare(score);
    } catch (e) {
      if (token !== renderToken) return;
      console.error("取得投資組合比較失敗", e);
      setStatus("暫時無法計算建議投資組合，請稍後再試。", true);
      return;
    }
    if (token !== renderToken) return;   // 等待中又切換了，不畫這份過時的結果
    setStatus("", false);

    const colorIndex = Object.fromEntries(result.assets.map((a, i) => [a.code, i]));
    const colorOf = (code) => PALETTE[(colorIndex[code] ?? 0) % PALETTE.length];

    el("portfolioScoreLabel").textContent = choice.label;
    el("portfolioScore").textContent = Number.isInteger(score) ? score : score.toFixed(1);
    // 保守型（分數 < 33.5）後端另外限制股票類合計 ≤ 50%（Risk_Based_Allocation.py 的 CONSERVATIVE_STOCK_CAP）
    el("portfolioClassCap").textContent = score < 33.5 ? "；保守型另限股票類合計不超過 50%" : "";
    el("portfolioTarget").textContent = pct(result.targetVolatility);
    for (const key of ["mpt", "bl"]) {
      const m = result[key];
      el(`${key}Return`).textContent = pct(m.expectedReturn);
      el(`${key}Risk`).textContent = pct(m.volatility);
      el(`${key}Sharpe`).textContent = m.sharpe.toFixed(2);
      drawDoughnut(`${key}Canvas`, m.holdings, colorOf);
    }

    el("asOf").textContent = result.asOf;
    el("estPeriod").textContent = `${result.estimationPeriod[0]} ~ ${result.estimationPeriod[1]}`;
    el("blSub").textContent = result.viewsApplied ? "預期報酬＝市場均衡＋自動產生的觀點" : "預期報酬＝市場均衡（目前不採用觀點）";

    renderAssetTable(result, colorOf);
    renderViews(result);
    if (choice.isMine) save(score, result);   // 只有自己的分數才存進評估報告
    loadWalkForward(score, result, token, choice.isMine);
    renderedScore = myScore; // 記住這次畫面對應的問卷分數，切回這個分頁時不用重算
  }

  // 問卷分數；null 代表還沒畫過（或上次失敗）
  let renderedScore = null;

  /** 切到「建議配置」分頁時呼叫：問卷分數和上次一樣就沿用畫好的畫面；重新測驗後分數變了，切回「我的分數」重算 */
  function renderIfChanged() {
    const score = readEffectiveScore();
    const hasMine = score !== null && !Number.isNaN(score);
    if (hasMine && score !== renderedScore) selected = "mine";   // 新的問卷結果：先給使用者看自己的
    if (renderedScore === null || score !== renderedScore) render();
  }

  // 8. 頁面切換：「評估結果」與「建議配置」分屬兩個分頁，交給 app-tabs.js 切換
  el("toPortfolioBtn").addEventListener("click", () => RoboAdvisor.tabs.select("portfolio"));
  el("backToResultsBtn").addEventListener("click", () => RoboAdvisor.tabs.select("assess"));

  return { render, renderIfChanged };
})();
