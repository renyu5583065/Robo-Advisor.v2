"""
precompute_web.py
12/20：把網頁「保守／穩健／積極」三個代表分數的建議配置與歷史回測先算好，存成 JSON。
伺服器（server/server.js）收到這三個分數的請求時直接讀檔回傳，不用每次都跑 Python；
Render 免費方案 CPU 很慢，一次 walk-forward 要十幾秒，先算好之後切換風險類型是立即的。

輸出：output/web_cache/compare_<分數>.json、walkforward_<分數>.json
內容和 `python portfolio/compare.py --score <分數> --json`（walk_forward.py 同理）印出來的完全一樣。

什麼時候要重跑：價格資料（data/raw）、模型參數（ml_views.CONFIG）、權重上限、成本、回測規則有任何修改之後。
tests/test_web_cache.py 會檢查這些檔案和即時計算的結果一致，忘了重跑測試就會失敗。

執行：python portfolio/precompute_web.py（約 10 秒）
"""

import json

import compare                                       # 建議配置（/api/compare）
import paths                                         # output/ 資料夾位置
import walk_forward as wf                            # 歷史回測（/api/walkforward）

# 三種類型的代表分數：必須和 web/index.html 風險類型按鈕的 data-score 一樣（tests/test_web_cache.py 會檢查）
TYPE_SCORES = (17, 50, 84)
CACHE_DIR = paths.HERE / "output" / "web_cache"


def compare_json(score):
    """和 compare.py --json 印出的字串相同（score 用 float，CLI 的 argparse 也是 float）"""
    return json.dumps(compare.compare_for_web(float(score)), ensure_ascii=False)


def walkforward_json(score):
    """和 walk_forward.py --json 印出的字串相同"""
    score = float(score)
    result = wf.web_result(wf.run(score, wf.WEB_VIEWS, wf.FIRST_DECISION), score, wf.WEB_VIEWS)
    return json.dumps(result, ensure_ascii=False)


def cache_path(kind, score):
    """檔名用整數分數，例如 compare_50.json；server.js 用同樣的規則找檔案"""
    return CACHE_DIR / f"{kind}_{score:g}.json"


def main():
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    for score in TYPE_SCORES:
        for kind, make in (("compare", compare_json), ("walkforward", walkforward_json)):
            path = cache_path(kind, score)
            path.write_text(make(score), encoding="utf-8")
            print(f"已輸出 {path.relative_to(paths.HERE)}（{path.stat().st_size / 1024:.0f} KB）")


if __name__ == "__main__":
    main()
