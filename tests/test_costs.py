"""costs.py 的回歸測試：手續費、證交稅、小額交易"""
import pytest

import costs


def test_fee_min_and_rate():
    """351 元收最低 1 元；100 萬元收 1,000,000 × 0.1425% × 0.2 = 285 元；合計 286 元（12/06 手算）"""
    result = costs.trade_cost([351, 1_000_000], [100, 100], ["2330", "0050"])
    assert result["fee"] == pytest.approx(286)  #assert 條件：條件成立就什麼都不做，不成立就讓測試失敗

def test_tax_only_on_sell():
    """證交稅只在賣出時收：2330 買 10 萬元不收稅；賣 10 萬元收 0.3%"""
    buy = costs.trade_cost([100_000], [1000], ["2330"])
    sell = costs.trade_cost([-100_000], [1000], ["2330"])
    assert buy["tax"] == pytest.approx(0)
    assert sell["tax"] == pytest.approx(300)


def test_tax_rate_by_type():
    """各類別賣出 10 萬元的稅：ETF 0.1%、債券 ETF 停徵"""
    etf = costs.trade_cost([-100_000], [100], ["0050"])
    bond = costs.trade_cost([-100_000], [30], ["00679B"])
    assert etf["tax"] == pytest.approx(100)
    assert bond["tax"] == pytest.approx(0)


def test_tiny_trade_skipped():
    """金額小於 MIN_TRADE（1 元）的交易視為不交易：沒有任何成本"""
    items = costs.trade_cost_items([0.5], [100], ["0050"])
    assert len(items) == 0