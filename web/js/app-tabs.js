/**
 * app-tabs.js
 *
 * 【功能說明】
 * 1. 分頁標籤：頁首下方五個分頁（風險評估、建議配置、ML 觀點、回測驗證、實際下單），一次只顯示一個分頁。
 *    - 網址的 #hash 會跟著分頁改變（例如 #ml），重新整理或直接分享網址都會停在同一個分頁。
 *    - 頁首的重點數字與頁面內的 <a href="#..."> 連結，點了也會切到對應分頁。
 * 2. 步驟條：在「風險評估」分頁裡，標示目前在暱稱、風險問卷、行為問卷、評估結果哪一步。
 *    - 不用改原本的問卷程式：用 MutationObserver 監看四個區塊的 hidden class，哪一個顯示就是目前步驟。
 *
 * 這個檔案放在 index.html 最後載入，其他模組（portfolioView 等）都準備好了才開始運作。
 */
(function () {

  // ---------- 1. 分頁標籤 ----------

  const TABS = ["assess", "portfolio", "ml", "backtest", "shioaji"]; // 分頁代號，順序和畫面上一樣
  const tabButtons = document.querySelectorAll(".main-tab");         // 五個分頁按鈕
  const navEl = document.querySelector(".main-tabs");                // 分頁列本身（固定在畫面上方）
  let current = null;                                                // 目前顯示的分頁代號

  /** 分頁列不是「頁首下方橫的一排」時（theme-stockable.css 改成左側導覽或手機底部分頁列），捲動方式不同 */
  function isSideOrBottomNav() {
    const style = getComputedStyle(navEl);
    return style.position === "fixed" || style.flexDirection === "column";
  }

  /**
   * 切換到指定分頁
   * @param {string} name 分頁代號（TABS 其中一個）
   * @param {object} options updateHash：是否改網址 #hash；scroll：是否捲到分頁列
   */
  function select(name, { updateHash = true, scroll = true } = {}) {
    if (!TABS.includes(name)) name = "assess";                       // 不認識的代號一律回到第一個分頁

    // 顯示選到的分頁、隱藏其他分頁
    TABS.forEach((tab) => {
      document.getElementById(`panel-${tab}`).classList.toggle("hidden", tab !== name);
    });

    // 更新分頁按鈕的樣式與無障礙屬性（螢幕閱讀器會念出「已選取」）
    tabButtons.forEach((btn) => {
      const active = btn.dataset.tab === name;                       // 這顆按鈕是不是目前分頁
      btn.classList.toggle("is-active", active);                     // 加上 / 移除選取樣式
      btn.setAttribute("aria-selected", String(active));             // aria-selected="true" / "false"
      btn.tabIndex = active ? 0 : -1;                                // 鍵盤 Tab 只停在目前分頁上，其他用方向鍵切換
    });

    // 建議配置分頁：分頁顯示之後才畫圖（Chart.js 要量得到容器尺寸）
    if (name === "portfolio" && RoboAdvisor.portfolioView) {
      RoboAdvisor.portfolioView.renderIfChanged();                   // 風險分數沒變就不重算，切來切去不會一直等
    }

    // 網址改成 #分頁代號；用 replaceState 不會多一筆瀏覽紀錄，也不會讓瀏覽器自己跳動捲軸
    if (updateHash && location.hash !== `#${name}`) {
      history.replaceState(null, "", `#${name}`);
    }

    // 換分頁時讓新分頁從頭開始看：
    // 分頁列在頁首下方（橫的）→ 已經捲過頁首才捲回分頁列；分頁列是側邊導覽或手機底部列 → 直接回到頁面最上方
    if (scroll && current !== null && current !== name) {
      if (isSideOrBottomNav()) window.scrollTo({ top: 0 });
      else if (navEl.getBoundingClientRect().top <= 1) navEl.scrollIntoView({ block: "start" });
    }

    current = name;                                                  // 記住目前分頁
  }

  // 點分頁按鈕 → 切換分頁
  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => select(btn.dataset.tab));
  });

  // 鍵盤操作：在分頁列上按左右方向鍵切換分頁（無障礙的標準做法）
  navEl.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return; // 只處理左右鍵
    const step = event.key === "ArrowRight" ? 1 : -1;                    // 右鍵往後、左鍵往前
    const next = TABS[(TABS.indexOf(current) + step + TABS.length) % TABS.length]; // 頭尾循環
    select(next);
    document.querySelector(`.main-tab[data-tab="${next}"]`).focus();    // 焦點移到新分頁按鈕
  });

  // 點頁面上任何 href="#分頁代號" 的連結（例如頁首的重點數字）→ 切換分頁，不讓瀏覽器自己跳
  document.addEventListener("click", (event) => {
    const link = event.target.closest('a[href^="#"]');                 // 往上找最近的 <a href="#...">
    if (!link) return;
    const name = link.getAttribute("href").slice(1);                   // 去掉 # 取得代號
    if (!TABS.includes(name)) return;                                  // 不是分頁代號的錨點，照瀏覽器原本行為
    event.preventDefault();
    select(name);
    if (isSideOrBottomNav()) window.scrollTo({ top: 0, behavior: "smooth" });
    else navEl.scrollIntoView({ behavior: "smooth", block: "start" });  // 從頁首點過來，捲到分頁列
  });

  // 使用者按瀏覽器的上一頁 / 下一頁、或手動改網址的 #hash 時，同步切換分頁
  window.addEventListener("hashchange", () => select(location.hash.slice(1), { updateHash: false }));

  // ---------- 2. 步驟條 ----------

  const steps = document.querySelectorAll(".stepper__item");           // 四個步驟
  const stepIds = [...steps].map((li) => li.dataset.step);             // 對應的區塊 id：nicknameStep、wizard、wizard2、results

  /** 找出目前顯示的區塊，更新步驟條：之前的步驟打勾、目前步驟反白 */
  function updateStepper() {
    // 第一個沒有 hidden class 的區塊就是目前步驟
    const currentIndex = stepIds.findIndex((id) => !document.getElementById(id).classList.contains("hidden"));
    steps.forEach((li, i) => {
      li.classList.toggle("is-done", currentIndex > i);                // 目前步驟之前的都算完成
      li.classList.toggle("is-current", currentIndex === i);           // 目前步驟
      if (currentIndex === i) li.setAttribute("aria-current", "step"); // 告訴螢幕閱讀器「目前步驟」
      else li.removeAttribute("aria-current");
    });
  }

  // 監看四個區塊的 class 屬性：原本的問卷程式加減 hidden 時，步驟條自動更新
  const observer = new MutationObserver(updateStepper);
  stepIds.forEach((id) => observer.observe(document.getElementById(id), { attributes: true, attributeFilter: ["class"] }));

  // ---------- 3. 初始化與對外介面 ----------

  updateStepper();                                                    // 一開始先畫一次步驟條
  select(location.hash.slice(1), { updateHash: false, scroll: false }); // 依網址的 #hash 決定第一個分頁（沒有就是風險評估）

  // 讓其他模組（例如「查看建議投資組合」按鈕）可以切換分頁
  RoboAdvisor.tabs = { select };
})();
