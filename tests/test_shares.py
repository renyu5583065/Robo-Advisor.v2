import numpy as np
import pytest

import walk_forward as wf


def test_whole_shares_and_leftover_cash():
    # 10 萬元，60% 買股價 150 元的 A、40% 買股價 33 元的 B
    shares, cash = wf.to_shares(100_000, np.array([0.6, 0.4]), np.array([150.0, 33.0]))
    assert list(shares) == [400, 1212]     # 自己手算 A、B 各買幾股
    assert cash == pytest.approx(4)          # 自己手算剩多少現金


def test_too_expensive_stays_cash():
    # 只分到 500 元，但股價 1,000 元，連 1 股都買不起 → 這筆錢應該留成現金
    shares, cash = wf.to_shares(100_000, np.array([0.005, 0.995]), np.array([1000.0, 50.0]))
    assert list(shares) == [0, 1990]
    assert cash == pytest.approx(500)
    assert cash >= 0                         # 不管怎樣都不能把錢花超過


def test_float_error_does_not_lose_a_share():
    # 數學上 100,000 × 0.29 ÷ 29 = 1000 股剛好，但浮點數會算成 999.9999…；
    # 沒有加 FLOOR_EPS 時，np.floor 會捨成 999 股
    shares, cash = wf.to_shares(100_000, np.array([0.29]), np.array([29.0]))
    assert list(shares) == [1000]
    assert cash == pytest.approx(71_000)     # 只投 29%（29,000 元），剩下 71,000 元是現金

# 只有現金 10,000 元，全部買股價 80 元的 2330：先買 125 股（10000/80）剛好花光，
# 付不出手續費 + 價差，所以少買 1 股，變成 124 股
def test_reduce_one_share_when_cost_exceeds_cash():
    shares, cash, items = wf.trade_to_target(
        np.array([0]), 10_000.0, np.array([1.0]), np.array([80.0]), ["2330"])
    assert list(shares) == [124]
    assert cash == pytest.approx(70.9728)


#隨機抽 200 種情況，現金都不能是負的
def test_cash_never_negative():
    rng = np.random.default_rng(0)            # 固定亂數種子，每次跑的結果都一樣
    codes = ["0050", "00679B", "2330", "2412"]
    for _ in range(200):
        weights = rng.dirichlet(np.ones(4))   # 隨機產生 4 個加總 = 1 的權重
        prices = rng.uniform(10, 1200, 4)     # 隨機股價 10～1,200 元
        before = rng.integers(0, 500, 4)      # 隨機的調整前股數
        cash0 = float(rng.uniform(0, 5000))   # 隨機的調整前現金
        shares, cash, _ = wf.trade_to_target(before, cash0, weights, prices, codes)
        assert cash >= 0
        assert (shares >= 0).all()            # 不能有負的股數（不能放空）