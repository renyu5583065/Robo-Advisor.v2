"""ML 觀點快取的測試：讀快取和重算的結果一樣；實驗用的設定不碰快取；資料一變 key 就不同"""

import copy

import pandas as pd
import pytest

import features as ft
import ml_views as mv

AS_OF = pd.Timestamp("2024-12-31")     # 有下觀點的決策日（IC > 0）


@pytest.fixture(scope="module")
def prices():
    return ft.load_prices()


@pytest.fixture
def tmp_cache(tmp_path, monkeypatch):
    """快取改寫到暫存資料夾，不動到 output/ml_views_cache.json"""
    path = tmp_path / "cache.json"
    monkeypatch.setattr(mv, "CACHE_FILE", path)
    return path


def test_cached_equals_computed(prices, tmp_cache):
    first = mv.ml_views(AS_OF, prices)              # 第一次：沒有快取 → 重算並寫入
    assert tmp_cache.exists()
    second = mv.ml_views(AS_OF, prices)             # 第二次：從快取讀
    assert second == first
    assert second == mv.compute_views(AS_OF, prices)
    assert len(second) == 2                          # 2 組相對觀點


def test_experiment_config_skips_cache(prices, tmp_cache):
    cfg = copy.deepcopy(mv.CONFIG)
    cfg["omega_scale"] = 2.0                         # robustness.py 會這樣改
    mv.ml_views(AS_OF, prices, cfg)
    assert not tmp_cache.exists()                    # 實驗設定不寫快取


def test_key_changes_with_data(prices):
    key = mv.cache_key(AS_OF, prices.loc[:AS_OF], mv.CONFIG)
    changed = prices.loc[:AS_OF].copy()
    changed.iloc[-1, 0] *= 1.01                      # 決策日當天某一檔價格改一點
    assert key != mv.cache_key(AS_OF, changed, mv.CONFIG)
    other_cfg = {**mv.CONFIG, "alpha": 10.0}
    assert key != mv.cache_key(AS_OF, prices, other_cfg)   # 參數變了 key 也不同
    assert key == mv.cache_key(AS_OF, prices, mv.CONFIG)   # 決策日之後的資料不影響 key
