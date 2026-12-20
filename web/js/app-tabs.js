/**
 * app-tabs.js
 *
 * 【功能說明】
 * 1. 分頁標籤：頁首下方六個分頁（風險評估、建議配置、ML 觀點、歷史回測、方法驗證、實際下單），一次只顯示一個分頁。
 *    - 網址的 #hash 會跟著分頁改變（例如 #ml），重新整理或直接分享網址都會停在同一個分頁。
 *    - 頁首的重點數字與頁面內的 <a href="#..."> 連結，點了也會切到對應分頁。
 *    - 子清單：左側專案流程裡「建議配置」「ML 觀點」「歷史回測」「方法驗證」「實際下單」底下可收合的標題清單，點了跳到該段落，捲動時亮起目前段落。
 *      要幫其他分頁加子清單，只要在 index.html 照同樣結構加一組 .main-tab-group，並在標題加上 id 與 section-anchor。
 * 2. 步驟條：在「風險評估」分頁裡，標示目前在暱稱、風險問卷、行為問卷、評估結果哪一步。
 *    - 不用改原本的問卷程式：用 MutationObserver 監看四個區塊的 hidden class，哪一個顯示就是目前步驟。
 *
 * 這個檔案放在 index.html 最後載入，其他模組（portfolioView 等）都準備好了才開始運作。
 */
(function () {

  // ---------- 1. 分頁標籤與各分頁的區塊導覽（子清單） ----------

  const TABS = ["assess", "portfolio", "ml", "backtest", "method", "shioaji"]; // 分頁代號，順序和畫面上一樣
  const tabButtons = document.querySelectorAll(".main-tab");         // 五個分頁按鈕
  const navEl = document.querySelector(".main-tabs");                // 分頁列本身（寬螢幕為左側專案流程）

  // 子清單：index.html 裡每個 .main-tab-group[data-tab-group] 就是一個分頁的區塊清單（目前有建議配置、ML 觀點）
  // 每一組記住：屬於哪個分頁、收合箭頭、清單本身、清單裡的連結、對應的標題 id
  const subnavs = Array.from(document.querySelectorAll(".main-tab-group[data-tab-group]")).map((group) => {
    const sub = group.querySelector(".main-tab-sub");
    const links = Array.from(group.querySelectorAll(".main-tab-sub__link"));
    return {
      tab: group.dataset.tabGroup,
      name: group.querySelector(".main-tab__label").textContent,  // 分頁名稱，給箭頭的 aria-label 用
      sub,
      toggle: group.querySelector(".main-tab__toggle"),
      links,
      sections: links.map((a) => a.dataset.section),
    };
  });
  const subnavOf = (tab) => subnavs.find((n) => n.tab === tab);                 // 某個分頁的子清單（沒有就是 undefined）
  const subnavOfSection = (id) => subnavs.find((n) => n.sections.includes(id));  // 某個標題 id 屬於哪個分頁的子清單

  let current = null;                                                // 目前顯示的分頁代號
  let pendingSectionId = null;                                       // 若目標在尚未載入的區塊（例如 walk-forward），載完後自動跳過去
  let scrollSpyLockedUntil = 0;                                      // 點選快速跳轉後暫停 scroll-spy 一小段時間，避免平滑捲動中閃動
  let realignSectionId = null;                                       // 研究資料還在載入時跳過去的標題：載完、版面長高後再對齊一次

  /** 分頁列不是「頁首下方橫的一排」時（theme-stockable.css 改成左側導覽或手機底部分頁列），捲動方式不同 */
  function isSideOrBottomNav() {
    const style = getComputedStyle(navEl);
    return style.position === "fixed" || style.flexDirection === "column";
  }

  /** 是否為寬螢幕左側直向「專案流程」導覽 */
  function isSideNav() {
    return getComputedStyle(navEl).flexDirection === "column";
  }

  /** 展開或收合某個分頁底下的標題區塊清單 */
  function setSubExpanded(nav, expanded) {
    if (!nav || !nav.sub || !nav.toggle) return;
    nav.sub.classList.toggle("is-collapsed", !expanded);
    nav.toggle.setAttribute("aria-expanded", String(expanded));
    nav.toggle.setAttribute("aria-label", `${expanded ? "收合" : "展開"}${nav.name}區塊清單`);
  }

  const isSubExpanded = (nav) => nav.toggle.getAttribute("aria-expanded") === "true";

  /** 標示目前對應的子區塊連結 */
  function setActiveSection(nav, sectionId) {
    nav.links.forEach((link) => {
      const active = link.dataset.section === sectionId;
      link.classList.toggle("is-current", active);
      if (active) link.setAttribute("aria-current", "location");
      else link.removeAttribute("aria-current");
    });
  }

  let scrollSpyUnlockTimer = null;
  function lockScrollSpy(ms) {
    scrollSpyLockedUntil = Date.now() + ms;
    // 暫停結束時再算一次：平滑捲動停下來之後不一定還有 scroll 事件，不補算的話亮起的項目可能停在舊的
    clearTimeout(scrollSpyUnlockTimer);
    scrollSpyUnlockTimer = setTimeout(updateScrollSpy, ms + 50);
  }

  /** 跳轉到指定標題區塊（會先切到它所屬的分頁）；若區塊還在計算（例如建議配置的回測），先記住、載入後自動捲過去 */
  function jumpToSection(sectionId) {
    const nav = subnavOfSection(sectionId);
    if (!nav) return;
    if (current !== nav.tab) select(nav.tab, { scroll: false });
    setActiveSection(nav, sectionId);
    const target = document.getElementById(sectionId);
    if (!target) return;

    if (target.offsetParent !== null) {
      pendingSectionId = null;
      lockScrollSpy(900);
      target.scrollIntoView({ behavior: "smooth", block: "start" });
      // 研究分頁（ML 觀點、歷史回測、方法驗證、實際下單）的數字和圖表是 research.js 載入後才填進去，上方內容會長高；
      // 還在載入（#loadStatus 還在，它放在 ML 觀點分頁裡）就記住，載完再對齊一次
      const isResearch = document.getElementById(`panel-${nav.tab}`).classList.contains("research-page");
      realignSectionId = isResearch && document.getElementById("loadStatus") ? sectionId : null;
      return;
    }

    // 目標在尚未顯示的容器內（例如 #wfContent 計算中）：先捲到看得到的狀態區塊，等顯示後立刻跳轉
    pendingSectionId = sectionId;
    lockScrollSpy(900);
    const fallback = target.closest("#wfContent")
      ? (document.getElementById("bt-wf") || document.getElementById("wfPage"))
      : document.getElementById(`panel-${nav.tab}`);
    if (fallback && fallback.offsetParent !== null) {
      fallback.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  /** 依目前捲動位置，更新左側專案流程裡目前分頁亮起的區塊 */
  function updateScrollSpy() {
    const nav = subnavOf(current);
    if (!nav || !nav.links.length) return;
    if (Date.now() < scrollSpyLockedUntil) return;

    const visible = nav.sections
      .map((id) => document.getElementById(id))
      .filter((el) => el && el.offsetParent !== null);
    if (!visible.length) {
      setActiveSection(nav, nav.sections[0]);
      return;
    }

    // 捲到頁面最底時，高亮最後一個可見區塊（避免最後一段較短時亮不到）
    if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 8) {
      setActiveSection(nav, visible[visible.length - 1].id);
      return;
    }

    const topOffset = 110;
    let activeId = visible[0].id;
    for (const el of visible) {
      if (el.getBoundingClientRect().top <= topOffset) activeId = el.id;
      else break;
    }
    setActiveSection(nav, activeId);
  }

  /**
   * 切換到指定分頁
   * @param {string} name 分頁代號（TABS 其中一個）
   * @param {object} options updateHash：是否改網址 #hash；scroll：是否捲到分頁列
   */
  function select(name, { updateHash = true, scroll = true } = {}) {
    if (!TABS.includes(name)) name = "assess";                       // 不認識的代號一律回到第一個分頁
    const changed = current !== name;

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

    // 進入有子清單的分頁時自動展開它的區塊清單，其他分頁的清單自動收合
    if (changed) {
      subnavs.forEach((nav) => setSubExpanded(nav, nav.tab === name));
      if (pendingSectionId && subnavOfSection(pendingSectionId)?.tab !== name) pendingSectionId = null;
    }

    // 建議配置分頁：分頁顯示之後才畫圖（Chart.js 要量得到容器尺寸）
    if (name === "portfolio" && RoboAdvisor.portfolioView) {
      RoboAdvisor.portfolioView.renderIfChanged();                   // 風險分數沒變就不重算，切來切去不會一直等
    }
    // 歷史回測分頁：即時回測和建議配置共用同一份計算（沒算過就先算，算過就重畫圖）
    if (name === "backtest" && RoboAdvisor.portfolioView) {
      RoboAdvisor.portfolioView.showWalkForward();
    }

    // 網址改成 #分頁代號；用 replaceState 不會多一筆瀏覽紀錄，也不會讓瀏覽器自己跳動捲軸
    if (updateHash && location.hash !== `#${name}`) {
      history.replaceState(null, "", `#${name}`);
    }

    // 換分頁時讓新分頁從頭開始看：
    // 分頁列在頁首下方（橫的）→ 已經捲過頁首才捲回分頁列；分頁列是側邊導覽或手機底部列 → 直接回到頁面最上方
    if (scroll && current !== null && changed) {
      if (isSideOrBottomNav()) window.scrollTo({ top: 0 });
      else if (navEl.getBoundingClientRect().top <= 1) navEl.scrollIntoView({ block: "start" });
    }

    current = name;                                                  // 記住目前分頁
    if (subnavOf(name)) requestAnimationFrame(updateScrollSpy);
  }

  // 點分頁按鈕 → 切換分頁（已在這個分頁、而且是左側流程導覽時，再點一次可收合／展開它的子清單）
  tabButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetTab = btn.dataset.tab;
      const nav = subnavOf(targetTab);
      if (nav && nav.toggle && current === targetTab && isSideNav()) {
        setSubExpanded(nav, !isSubExpanded(nav));
        return;
      }
      select(targetTab);
    });
  });

  subnavs.forEach((nav) => {
    // 點收合箭頭 → 展開或收合這個分頁的子清單（不切換分頁，在其他分頁也能先展開再直接跳過去）
    if (nav.toggle) {
      nav.toggle.addEventListener("click", (event) => {
        event.stopPropagation();
        setSubExpanded(nav, !isSubExpanded(nav));
      });
    }
    // 點子清單連結（例如「交易成本」）→ 切到該分頁並平滑捲到那個標題
    nav.links.forEach((link) => {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        jumpToSection(link.dataset.section);
      });
    });
  });

  // 監看會晚一點才顯示的內容（建議配置的配置結果、walk-forward 回測）：顯示後若有待跳轉的區塊就自動捲過去
  const asyncObserver = new MutationObserver(() => {
    if (pendingSectionId) {
      const target = document.getElementById(pendingSectionId);
      if (target && target.offsetParent !== null) {
        const id = pendingSectionId;
        pendingSectionId = null;
        requestAnimationFrame(() => {
          lockScrollSpy(900);
          setActiveSection(subnavOfSection(id), id);
          target.scrollIntoView({ behavior: "smooth", block: "start" });
        });
        return;
      }
    }
    requestAnimationFrame(updateScrollSpy);
  });
  ["portfolioContent", "wfContent"].forEach((id) => {
    const node = document.getElementById(id);
    if (node) asyncObserver.observe(node, { attributes: true, attributeFilter: ["class"] });
  });

  // 研究資料載入完成時 research.js 會移除 #loadStatus：如果剛剛跳到研究分頁的某個標題，版面長高後再對齊一次
  const loadStatus = document.getElementById("loadStatus");
  if (loadStatus) {
    const researchObserver = new MutationObserver(() => {
      if (document.getElementById("loadStatus")) return;            // 還沒載完（或載入失敗、訊息還在）
      researchObserver.disconnect();
      const id = realignSectionId;
      realignSectionId = null;
      if (!id || subnavOfSection(id)?.tab !== current) return;      // 使用者已經切到別的分頁，就不要再捲
      requestAnimationFrame(() => {
        lockScrollSpy(600);
        document.getElementById(id).scrollIntoView({ block: "start" });
      });
    });
    researchObserver.observe(loadStatus.parentElement, { childList: true });
  }

  // 捲動時更新左側亮起的區塊（用 requestAnimationFrame 節流，一個畫面最多算一次）
  let scrollSpyRaf = null;
  window.addEventListener("scroll", () => {
    if (!subnavOf(current) || scrollSpyRaf !== null) return;
    scrollSpyRaf = requestAnimationFrame(() => {
      scrollSpyRaf = null;
      updateScrollSpy();
    });
  }, { passive: true });

  // 鍵盤操作：在分頁列上按左右方向鍵切換分頁（無障礙的標準做法）
  navEl.addEventListener("keydown", (event) => {
    if (!event.target.closest(".main-tab")) return;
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

  /** 依網址 #hash 切換分頁（也支援直接開 #portfolio-cost、#ml-tuning 等子清單的標題錨點） */
  function applyHash(rawHash, { scroll = true } = {}) {
    const hash = rawHash.replace(/^#/, "");
    const nav = subnavOfSection(hash);
    if (nav) {
      select(nav.tab, { updateHash: false, scroll: false });
      jumpToSection(hash);
      return;
    }
    select(hash, { updateHash: false, scroll });
  }

  // 使用者按瀏覽器的上一頁 / 下一頁、或手動改網址的 #hash 時，同步切換分頁
  window.addEventListener("hashchange", () => applyHash(location.hash));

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
  applyHash(location.hash, { scroll: false });                        // 依網址的 #hash 決定第一個分頁（沒有就是風險評估）

  // 讓其他模組（例如「查看建議投資組合」按鈕）可以切換分頁
  RoboAdvisor.tabs = { select, jumpToSection };
})();
