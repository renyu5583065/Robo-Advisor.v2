"""配置權重的回歸測試：上下限規則、MPT 與 BL 三種風險類型的配置性質"""
import pytest

import BL_Model as blm
import Risk_Based_Allocation as rba


# ---------- 1. 上下限規則本身 ----------

def test_weight_bounds():
    """個股上限 10%、ETF（含債券 ETF）上限 40%（12/07 定案）"""
    bounds = rba.weight_bounds(["0050", "2330", "00679B"])
    assert bounds == [(0, 0.4), (0, 0.1), (0, 0.4)]


def test_within_bounds_catches_violation():
    """檢查函式本身要會抓錯：2330 放 30% 超過個股上限，應回傳 False"""
    assets = ["0050", "2330"]
    assert rba.within_bounds([0.4, 0.3], assets) == False
    assert rba.within_bounds([0.4, 0.1], assets) == True


# ---------- 2. 共用的檢查 ----------

def check_allocation(w, assets):
    """一組配置必須：加總 1、每檔都在自己的上下限內"""
    assert sum(w) == pytest.approx(1)
    assert rba.within_bounds(w, assets)


def stock_share(w, assets):
    """股票類的權重合計"""
    return sum(weight for weight, code in zip(w, assets) if rba.ASSET_CLASS[code] == "股票")


# ---------- 3. MPT（Risk_Based_Allocation）----------

def test_mpt_allocations():
    prices, mu, cov = rba.load_inputs()
    assets = list(mu.index)
    anchors = (rba.min_variance(mu, cov), rba.max_return(mu))
    for t in rba.RISK_TYPES:
        w, target = rba.allocation_for_score(t["score"], mu, cov, anchors)
        check_allocation(w, assets)
        if t["key"] == "conservative":
            assert stock_share(w, assets) <= rba.CONSERVATIVE_STOCK_CAP + 1e-6


# ---------- 4. BL（BL_Model）----------

def test_bl_allocations():
    model = blm.build_model()
    assets = model["assets"]
    for name in ("mvo", "bl_alloc"):
        for key, w in model[name].items():
            check_allocation(w.values, assets)
            if key == "conservative":
                assert stock_share(w.values, assets) <= rba.CONSERVATIVE_STOCK_CAP + 1e-6