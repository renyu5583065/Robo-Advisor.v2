/**
 * questions.js
 *
 * 每題的 weight 是計入風險分數的權重（百分比，全部加總為 100）：
 * 決定「賠不賠得起」的硬性條件（損失承受能力、提款需求、投資期限）
 * 各 15%；財務緩衝（年齡、資產、收入）各 10%；主觀意向（投資目標、
 * 風險偏好）各 7.5%；知識與經驗只作輔助，各 5%。
 *
 * group: "capacity" 標記「客觀承受能力」題（年齡、收入、資產、投資期限、
 * 提款需求、損失承受能力），計分時會另外算一個能力分數當類型上限。
 * hardCap 是單題硬性上限：選到 triggerScore 以下的選項時，不管其他題
 * 答什麼，投資人類型最高只能到 maxType。
 *
 * 每個選項都有 1–5 分：1 分代表最保守／能力或意願最低，
 * 5 分代表最積極／能力或意願最高，各構面標準一致，方便加總與平均。
 */

window.RoboAdvisor = window.RoboAdvisor || {};

RoboAdvisor.questions = {
  phase1: [
    {
      id: "age",
      dimension: "年齡",
      weight: 10,
      group: "capacity",
      question: "你的年齡是？",
      options: [
        { text: "25 歲以下", score: 5 },
        { text: "25–34 歲", score: 5 },
        { text: "35–44 歲", score: 4 },
        { text: "45–54 歲", score: 3 },
        { text: "55–64 歲", score: 2 },
        { text: "65 歲以上", score: 1 },
      ],
    },
    {
      id: "income",
      dimension: "收入",
      weight: 10,
      group: "capacity",
      question: "你的收入相對於支出的穩定程度為何？",
      options: [
        { text: "非常穩定且遠高於支出", score: 5 },
        { text: "穩定且能舒適地涵蓋支出", score: 4 },
        { text: "足夠，但沒有太多餘裕", score: 3 },
        { text: "不太穩定或略顯緊張", score: 2 },
        { text: "不穩定或目前不足", score: 1 },
      ],
    },
    {
      id: "wealth",
      dimension: "資產",
      weight: 10,
      group: "capacity",
      question: "你目前大約有多少可投資資產（存款、基金、股票，不含自住房產）？",
      options: [
        { text: "新台幣 10 萬元以下", score: 1 },
        { text: "新台幣 10 萬–50 萬元", score: 2 },
        { text: "新台幣 50 萬–200 萬元", score: 3 },
        { text: "新台幣 200 萬–500 萬元", score: 4 },
        { text: "新台幣 500 萬元以上", score: 5 },
      ],
    },
    {
      id: "horizon",
      dimension: "投資期限",
      weight: 15,
      group: "capacity",
      hardCap: { triggerScore: 1, maxType: "moderate", reason: "你預計 1 年以內就會動用這筆資金，短期內沒有時間等待市場回升" },
      question: "你預計何時會需要動用這筆資金？",
      options: [
        { text: "1 年以內", score: 1 },
        { text: "1–3 年", score: 2 },
        { text: "3–5 年", score: 3 },
        { text: "5–10 年", score: 4 },
        { text: "10 年以上", score: 5 },
      ],
    },
    {
      id: "goal",
      dimension: "投資目標",
      weight: 7.5,
      question: "以下何者最能描述你的主要投資目標？",
      options: [
        { text: "保本／緊急預備金", score: 1 },
        { text: "產生穩定收入", score: 2 },
        { text: "兼顧成長與收入", score: 3 },
        { text: "追求長期成長", score: 4 },
        { text: "追求最大成長，能接受波動", score: 5 },
      ],
    },
    {
      id: "lossCapacity",
      dimension: "損失承受能力",
      weight: 15,
      group: "capacity",
      hardCap: { triggerScore: 1, maxType: "moderate", reason: "投資組合下跌 20% 會嚴重影響你的日常生活需求" },
      question: "如果你的投資組合一年內下跌 20%，會如何影響你的生活？",
      options: [
        { text: "會嚴重影響我的日常生活需求", score: 1 },
        { text: "會有困難，但我能應付", score: 2 },
        { text: "只是造成不便，僅此而已", score: 3 },
        { text: "對我的生活影響很小", score: 4 },
        { text: "幾乎沒有影響，我還有其他資源", score: 5 },
      ],
    },
    {
      id: "riskTolerance",
      dimension: "風險偏好",
      weight: 7.5,
      question: "如果你的投資組合在一個月內突然下跌 20%，你最可能怎麼做？",
      options: [
        { text: "立刻全部賣出以停止損失", score: 1 },
        { text: "賣出部分持股以降低風險", score: 2 },
        { text: "繼續持有並等待市場回升", score: 3 },
        { text: "視為加碼機會，小額買進", score: 4 },
        { text: "趁低價大幅加碼買進", score: 5 },
      ],
    },
    {
      id: "liquidityNeed",
      dimension: "提款需求",
      weight: 15,
      group: "capacity",
      hardCap: { triggerScore: 1, maxType: "moderate", reason: "你沒有其他備用金可應付臨時現金需求，必須從此投資帳戶提款" },
      question: "萬一突然急需一大筆現金，你需要從這個投資帳戶提款嗎？",
      note: "提款包含中途解約或贖回投資商品，提前贖回可能造成本金虧損。",
      options: [
        { text: "沒有其他備用金，必須從這裡提款", score: 1 },
        { text: "有其他資金，但仍需提走大部分", score: 2 },
        { text: "有其他資金，只需提走一部分", score: 3 },
        { text: "有其他資金，不太會動到這裡", score: 4 },
        { text: "有足夠備用金，完全不需要動到這裡", score: 5 },
      ],
    },
    {
      id: "productKnowledge",
      dimension: "金融商品知識",
      weight: 5,
      question: "你對各類金融商品的了解程度如何？",
      note: "一般商品如股票、ETF、債券、基金、投資型保險；進階商品如權證、選擇權、期貨、結構型商品等。",
      options: [
        { text: "完全不了解，但想開始認識", score: 1 },
        { text: "僅略懂一般商品", score: 2 },
        { text: "對一般商品有基本了解", score: 3 },
        { text: "對一般與進階商品都有一定了解", score: 4 },
        { text: "對一般與進階商品都很熟悉", score: 5 },
      ],
    },
    {
      id: "investmentExperience",
      dimension: "投資經驗",
      weight: 5,
      question: "你實際投資過哪些金融商品，經驗大概如何？",
      note: "一般商品與進階商品的分類同上一題。",
      options: [
        { text: "幾乎沒有經驗（只用過活存、定存或貨幣型基金）", score: 1 },
        { text: "有一些經驗，僅限一般商品", score: 2 },
        { text: "有相當經驗，僅限一般商品", score: 3 },
        { text: "有相當經驗，涵蓋一般與進階商品", score: 4 },
        { text: "經驗豐富，涵蓋一般與進階商品", score: 5 },
      ],
    },
  ],
};
