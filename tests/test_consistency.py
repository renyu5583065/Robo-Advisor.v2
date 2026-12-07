"""一致性測試：網頁兩個頁面對同一個分數，MPT 配置必須相同"""
import pytest

import compare
import Risk_Based_Allocation as rba


@pytest.mark.parametrize("score", [15, 50, 85])  #同一個測試，用三個不同的 score 各跑一次
                                                 #用迴圈的話，分數 15 失敗後整個測試就停了，你不知道 50 和 85 有沒有問題。
                                                 #用parametrize，每個分數各自回報結果。
def test_mpt_same_on_both_pages(score):
    """投資組合頁（portfolio_for_web）與比較頁（compare_for_web）的 MPT 權重相同"""
    page_compare = compare.compare_for_web(score)["mpt"]["weights"]          # {"0050": 0.12, ...}
    page_portfolio = {h["code"]: h["weight"]
                      for h in rba.portfolio_for_web(score)["holdings"]}     # 只列出權重 > 0 的
    for code, w in page_compare.items():
        assert page_portfolio.get(code, 0) == pytest.approx(w, abs=1e-6)