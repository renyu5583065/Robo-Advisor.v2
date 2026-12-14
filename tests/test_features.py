"""防偷看測試：特徵只能用過去的資料；訓練樣本的標籤不能超過決策日"""
import pandas as pd
import pytest

import features as ft


@pytest.fixture(scope="module")  # fixture 是測試要用的材料、scope="module" 代表整個檔案只算一次 panel。整個測試檔只執行一次並共用結果，避免重複計算
def prices():
    return ft.load_prices()  # 載入還原收盤價資料


@pytest.fixture(scope="module")  # 整個測試檔共用同一份完整特徵 panel
def panel(prices):
    return ft.build_panel(prices)  # 由完整價格表建立特徵與標籤長表


@pytest.mark.parametrize("cut", ["2020-03-25", "2023-07-03", "2025-06-18"])  # 分別以三個日期作為截斷點測試
def test_features_use_only_past(prices, panel, cut):
    """把 cut 之後的價格砍掉重算，cut 當天的特徵必須完全相同 → 沒用到未來"""
    short = ft.build_panel(prices.loc[:cut])  # 只取 cut（含）以前的價格重算
    cols = [c for c in panel.columns if c != "label"]  # 排除 label（答案本來就需要未來資料），只留特徵欄
    pd.testing.assert_frame_equal(short.loc[cut, cols], panel.loc[cut, cols])  # 驗證 cut 當天的特徵值完全一致


@pytest.mark.parametrize("cut", ["2020-03-25", "2023-07-03"])  # 分別測試兩個截斷日期
def test_label_needs_future(prices, panel, cut):
    """反過來驗證：label 是答案，砍掉未來後 cut 當天就沒有 label"""
    short = ft.build_panel(prices.loc[:cut])  # 只保留 cut（含）以前的資料重算
    assert short.loc[cut, "label"].isna().all()  # 沒有未來價格時，cut 當天的 label 必須全部是 NaN
    assert panel.loc[cut, "label"].notna().all()  # 對照完整資料：cut 當天原本應該要有完整 label


@pytest.mark.parametrize("decision", ["2021-01-04", "2024-01-02"])  # 分別測試兩個模擬決策日
def test_training_label_end_before_decision(panel, decision):
    """訓練樣本最後一天的標籤結束日 ≤ 決策日；再多一天就會超過（沒有多砍）"""
    train = ft.training_rows(panel, decision)  # 取出在 decision 當天可安全用於訓練的樣本
    dates = panel.index.get_level_values("date").unique()  # 取得 panel 中所有不重複的交易日索引
    last = train.index.get_level_values("date").max()  # 找出訓練樣本中的最後一天日期
    i = dates.get_loc(last)  # 找出最後一天在交易日清單中的位置索引
    assert dates[i + ft.LABEL_DAYS] <= pd.Timestamp(decision)  # 往後第 63 個交易日（標籤結束日）不可超過決策日
    assert dates[i + 1 + ft.LABEL_DAYS] > pd.Timestamp(decision)  # 再多往後一天就會超過決策日，確認沒有多刪樣本
    assert train["label"].notna().all()  # 確認篩選出的訓練樣本都有有效的 label（無 NaN）