import numpy as np
import pandas as pd
import pytest

import walk_forward as wf

TARGET = np.array([0.6, 0.4])


@pytest.mark.parametrize("rule, quarter_start, w_now, expected", [
    ("calendar", True, [0.6, 0.4], True),        # 日曆式：季初就調，不管偏離
    ("calendar", False, [0.8, 0.2], False),      # 日曆式：不是季初就不調
    ("threshold-abs", False, [0.66, 0.34], True),   # 偏離 6 個百分點 > 5 → 調
    ("threshold-abs", False, [0.64, 0.36], False),  # 偏離 4 個百分點 → 不調
    ("threshold-rel", False, [0.635, 0.365], False),  # 0.035 < 0.4 × 10% = 0.04 → 不調（不測剛好 0.04：浮點數誤差）
    ("threshold-rel", False, [0.65, 0.35], True),   # 0.05 > 0.04 → 調
    ("hybrid", False, [0.8, 0.2], False),        # 混合式：偏離大但不是季初 → 不調
    ("hybrid", True, [0.62, 0.38], False),       # 混合式：季初但偏離小 → 不調
    ("hybrid", True, [0.7, 0.3], True),          # 混合式：季初且偏離大 → 調
])
def test_should_rebalance(rule, quarter_start, w_now, expected):
    assert wf.should_rebalance(rule, quarter_start, np.array(w_now), TARGET) == expected


def test_unknown_rule_raises():
    with pytest.raises(ValueError):
        wf.should_rebalance("weekly", True, TARGET, TARGET)


def test_no_trade_benefit_hand_calc():
    # 偏離 d = [0.1, −0.1]，Σ = diag(0.04, 0.01) → d'Σd = 0.0004 + 0.0001 = 0.0005
    # 好處 = δ/2 × d'Σd × 期間 × 總資產 = 2.5/2 × 0.0005 × 0.25 × 1,000,000 = 156.25 元
    cov = np.diag([0.04, 0.01])
    assert wf.no_trade_benefit(np.array([0.7, 0.3]), TARGET, cov, 1_000_000, delta=2.5, horizon=0.25) == pytest.approx(156.25)
    assert wf.no_trade_benefit(TARGET, TARGET, cov, 1_000_000) == 0          # 沒有偏離 → 沒有好處


def small_case(**kwargs):
    # 同 test_backtest.py 的小例子：03-29 建倉，04-01 新一季第一天
    dates = pd.to_datetime(["2024-03-28", "2024-03-29", "2024-04-01", "2024-04-02"])
    prices = pd.DataFrame({"0050": [150.0, 152.0, 149.0, 151.0],
                           "2330": [780.0, 790.0, 770.0, 800.0]}, index=dates)
    opens = pd.DataFrame({"0050": [149.0, 151.0, 150.0, 150.0],
                          "2330": [775.0, 785.0, 772.0, 795.0]}, index=dates)
    test_returns = prices.pct_change().dropna()
    target = pd.Series({"0050": 0.6, "2330": 0.4})
    return wf.backtest(test_returns, target, prices, opens, cost_multiplier=1.0, **kwargs)


def test_threshold_rule_skips_small_drift():
    # 價格只動 1～3%，偏離遠小於 5 個百分點 → 門檻式只有建倉，季初也不調
    _, stats = small_case(rule="threshold-abs")
    assert [e["type"] for e in stats["events"]] == ["建倉"]


def test_no_trade_region_blocks_small_rebalance():
    # 日曆式季初會觸發；開了不交易區間，偏離小 → 好處 < 成本 → 擋下
    covs = np.tile(np.diag([0.04, 0.09]), (3, 1, 1))
    _, stats = small_case(rule="calendar", covs=covs)
    assert [e["type"] for e in stats["events"]] == ["建倉"]
    assert stats["skipped"] == 1


def test_drift_recorded_every_day():
    nav, stats = small_case()
    assert len(stats["drift"]) == len(nav)
    assert all(0 <= d < 0.05 for d in stats["drift"])
