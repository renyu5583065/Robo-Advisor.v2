"""驗證架構測試：每一折的訓練期和驗證期沒有重疊（purge + embargo 有做到），指標算法正確"""
import pandas as pd
import pytest

import features as ft
import ml_cv


@pytest.fixture(scope="module")  # 整個測試檔只算一次完整 panel，所有測試共用
def panel():
    return ft.build_panel(ft.load_prices())  # 含最後 63 天沒有 label 的列（切折要用完整 panel）


@pytest.fixture(scope="module")  # 切折結果也只算一次
def folds(panel):
    return ml_cv.yearly_folds(panel)  # list：每一折一個字典（year、train、val、gap）


def test_fold_years(folds):
    """驗證年是 2021～2026，每一折的驗證日都落在那一年"""
    assert [f["year"] for f in folds] == list(range(2021, 2027))  # 6 折，依序
    for f in folds:
        assert (f["val"].year == f["year"]).all()  # 驗證期每一天的年份都等於驗證年


def test_label_window_never_touches_validation(panel, folds):
    """每一折：訓練樣本的標籤結束日 + embargo 都在驗證期第一天之前（沒有重疊）"""
    all_dates = panel.index.get_level_values("date").unique()  # 所有交易日，用來查位置
    for f in folds:
        last = all_dates.get_loc(f["train"][-1])   # 訓練期最後一天的位置
        start = all_dates.get_loc(f["val"][0])     # 驗證期第一天的位置
        label_end = last + ft.LABEL_DAYS           # 訓練期最後一個樣本的標籤結束日位置
        assert label_end < start                                   # purge：標籤期碰不到驗證期
        assert label_end + ml_cv.EMBARGO_DAYS < start              # embargo：再多空 63 天
        assert label_end + ml_cv.EMBARGO_DAYS + 1 == start         # 剛好空這麼多，沒有多砍
        assert f["gap"] == ft.LABEL_DAYS + ml_cv.EMBARGO_DAYS      # 中間空 126 個交易日


def test_train_before_val_and_disjoint(folds):
    """訓練日全部早於驗證日，兩組日期沒有交集；擴張視窗起點固定、訓練期逐折變長"""
    for f in folds:
        assert f["train"].max() < f["val"].min()               # 訓練期整段在驗證期之前
        assert f["train"].intersection(f["val"]).empty         # intersection：交集，必須是空的
    assert len({f["train"][0] for f in folds}) == 1            # set 去重後只剩一個 → 起點都一樣
    sizes = [len(f["train"]) for f in folds]                   # 每一折的訓練天數
    assert sizes == sorted(sizes)                              # 由小到大 → 每折越來越長


# 預測全部是 0 時排名全部同分，Spearman 無法定義會跳警告（IC 變 NaN），這是預期中的，這個測試只看 mse，所以忽略警告
@pytest.mark.filterwarnings("ignore:An input array is constant")
def test_oos_metrics_perfect_and_zero():
    """完美預測：IC = 1、命中率 = 1、MSE = 0；全部猜 0 時 mse = mse_zero"""
    idx = pd.MultiIndex.from_product(                          # 做一個 2 天 × 3 檔的 (date, asset) index
        [pd.to_datetime(["2024-01-02", "2024-01-03"]), ["A", "B", "C"]], names=["date", "asset"])
    y = pd.Series([0.1, -0.05, -0.05, 0.02, 0.03, -0.05], index=idx)   # 假的 label
    perfect = ml_cv.oos_metrics(y, y)                          # 預測 = 答案
    assert perfect["ic"] == pytest.approx(1.0)                 # approx：允許極小的浮點誤差
    assert perfect["hit"] == 1.0
    assert perfect["mse"] == 0.0
    zero = ml_cv.oos_metrics(y, y * 0)                         # 預測全部是 0
    assert zero["mse"] == pytest.approx(zero["mse_zero"])
