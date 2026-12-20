"""預先算好的網頁結果（output/web_cache/）必須和即時計算一樣；資料或參數改了卻忘記重跑 precompute_web.py，這裡會失敗"""

import json
import re
from pathlib import Path

import pytest

import precompute_web as pw

INDEX_HTML = Path(__file__).resolve().parent.parent / "web" / "index.html"


def test_type_scores_match_buttons():
    """三個代表分數要和網頁風險類型按鈕的 data-score 一致，伺服器才找得到檔案"""
    scores = tuple(int(s) for s in re.findall(r'class="risk-switch__btn"[^>]*data-score="(\d+)"', INDEX_HTML.read_text(encoding="utf-8")))
    assert scores == pw.TYPE_SCORES


@pytest.mark.parametrize("score", pw.TYPE_SCORES)
def test_compare_cache_is_fresh(score):
    cached = json.loads(pw.cache_path("compare", score).read_text(encoding="utf-8"))
    assert cached == json.loads(pw.compare_json(score))


@pytest.mark.parametrize("score", pw.TYPE_SCORES)
def test_walkforward_cache_is_fresh(score):
    cached = json.loads(pw.cache_path("walkforward", score).read_text(encoding="utf-8"))
    assert cached == json.loads(pw.walkforward_json(score))
