import pandas as pd
import pytest

import walk_forward as wf


def run_small_case():
    # 2 檔、4 天的小例子：03-29 建倉，04-01 是新一季第一天 → 再平衡
    dates = pd.to_datetime(["2024-03-28", "2024-03-29", "2024-04-01", "2024-04-02"])
    prices = pd.DataFrame({"0050": [150.0, 152.0, 149.0, 151.0],
                           "2330": [780.0, 790.0, 770.0, 800.0]}, index=dates)
    opens = pd.DataFrame({"0050": [149.0, 151.0, 150.0, 150.0],
                          "2330": [775.0, 785.0, 772.0, 795.0]}, index=dates)
    test_returns = prices.pct_change().dropna()
    target = pd.Series({"0050": 0.6, "2330": 0.4})
    return wf.backtest(test_returns, target, prices, opens, cost_multiplier=1.0)


def test_build_then_rebalance():
    _, stats = run_small_case()
    assert [e["type"] for e in stats["events"]] == ["建倉", "再平衡"]


def test_holdings_plus_cash_equals_nav_after():
    _, stats = run_small_case()
    for e in stats["events"]:
        stock_value = sum(h["value"] for h in e["holdings"])
        assert stock_value + e["cashAfter"] == pytest.approx(e["navAfter"])   # 帳要對得起來
        assert e["cashAfter"] >= 0
        assert all(isinstance(h["shares"], int) for h in e["holdings"])      # 沒有小數股
