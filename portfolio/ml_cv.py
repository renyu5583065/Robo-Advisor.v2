"""
ml_cv.py
機器學習的驗證架構：時間序列交叉驗證（擴張視窗、每年一折）＋ purge ＋ embargo，以及樣本外指標。
12/11 Ridge、12/12 LightGBM 共用這一套切法和指標，兩個模型才比得公平。

名詞：
  折（fold）     ：切一次「訓練期／驗證期」叫一折；這裡每個驗證年是一折（2021～2026，共 6 折）
  擴張視窗       ：訓練期起點固定在最早一天，每往後一折，訓練期就多包含一年
  樣本外         ：模型訓練時沒看過的資料（驗證期），在這裡算出來的指標才代表真實能力
  purge（清除）  ：訓練樣本的標籤期（樣本日 → 之後第 63 個交易日）只要碰到驗證期就刪掉，
                   否則訓練時的「答案」裡就含有驗證期的價格
  embargo（禁運）：purge 之後再多空 63 個交易日。特徵有自我相關（例如今天和明天的 mom_12m 幾乎一樣），
                   多空一段，驗證期的資訊才不會透過「很像的鄰居樣本」滲回訓練期
"""
import numpy as np                       # 數值運算：這裡用 np.sign 取正負號
import pandas as pd                      # 表格處理

from features import LABEL_DAYS          # 標籤看未來幾個交易日（63），和 features.py 用同一個數字

VAL_YEARS = range(2021, 2027)            # 驗證年：2021～2026；range 不含結尾，所以寫 2027
EMBARGO_DAYS = 63                        # embargo：purge 之後再空 63 個交易日（約一季）


def yearly_folds(panel, years=VAL_YEARS, days=LABEL_DAYS, embargo=EMBARGO_DAYS):
    """每個驗證年切一折。回傳 list，每個元素是一個字典：
    year = 驗證年、train = 訓練用的交易日、val = 驗證用的交易日、gap = 訓練最後一天到驗證第一天之間空了幾個交易日

    panel 要傳「完整」的 panel（含最後 63 天沒有 label 的列），用來數「第幾個交易日」。
    """
    # 所有交易日（不重複），包含沒有 label 的最後 63 天；只用來查「某天是第幾個交易日」
    all_dates = panel.index.get_level_values("date").unique()
    # dropna(subset=["label"])：刪掉 label 是 NaN 的列 → 只剩「有答案」的列，再取出不重複的日期
    labeled = panel.dropna(subset=["label"]).index.get_level_values("date").unique()

    folds = []                                     # 空 list，等一下每一折 append 一個字典進來
    for year in years:                             # 每個驗證年各做一次
        # labeled.year：每個日期的年份；== year 得到 True/False，用來篩出這一年的交易日
        val = labeled[labeled.year == year]
        if len(val) == 0:                          # 這一年完全沒有有答案的日子（資料還沒到）就跳過
            continue
        # get_loc：查 val[0]（驗證期第一天）在 all_dates 裡排第幾個（從 0 數），之後都用「位置」算交易日
        start = all_dates.get_loc(val[0])
        # 訓練樣本 t 的標籤結束日在位置 t + days。
        #   purge  ：t + days < start（標籤期不能碰到驗證期第一天）
        #   embargo：再多空 embargo 天 → t + days + embargo < start
        # 移項 → t 最大只能是 start - days - embargo - 1
        last_train = start - days - embargo - 1
        # 訓練期 = 有答案、而且日期 ≤ 允許的最後一天；擴張視窗，所以從最早一天開始全部都要
        train = labeled[labeled <= all_dates[last_train]]
        folds.append({                             # 把這一折的資訊存成字典放進 list
            "year": year,                          # 驗證年
            "train": train,                        # 訓練期的交易日（DatetimeIndex）
            "val": val,                            # 驗證期的交易日
            "gap": start - last_train - 1,         # 中間空了幾個交易日（應該 = days + embargo = 126）
        })
    return folds


def oos_metrics(y_true, y_pred):
    """樣本外指標。y_true（真正的 label）、y_pred（模型預測）都是 index 為 (date, asset) 的 Series。

    ic       ：每天 8 檔「預測排名」和「實際排名」的 Spearman 相關，再對所有日子平均
    ic_pos   ：IC > 0 的天數比例（排名猜對方向的天數有多少）
    hit      ：方向命中率：預測和實際同號（都比平均好、或都比平均差）的比例
    mse      ：均方誤差：(預測 − 實際)² 的平均，越小越好
    mse_zero ：全部猜 0（「8 檔一樣好」）的 MSE；模型的 mse 要比它小才算比什麼都不猜好
    """
    df = pd.DataFrame({"y": y_true, "p": y_pred})          # 兩條 Series 左右並排成表，依 (date, asset) 對齊
    # groupby(level="date")：每天 8 列一組；apply 裡的 lambda 對每一組算一次 Spearman 相關
    # d["p"].corr(d["y"], method="spearman")：先把兩欄換成排名，再算相關
    ic = df.groupby(level="date").apply(lambda d: d["p"].corr(d["y"], method="spearman"))
    return {
        "ic": ic.mean(),                                     # 所有日子 IC 的平均
        "ic_pos": (ic > 0).mean(),                           # True 當 1、False 當 0，平均就是比例
        "hit": (np.sign(df["p"]) == np.sign(df["y"])).mean(),  # np.sign：正數 → 1、負數 → −1；同號的比例
        "mse": ((df["p"] - df["y"]) ** 2).mean(),            # ** 2 是平方
        "mse_zero": (df["y"] ** 2).mean(),                   # 預測全部是 0 時，誤差就是 y 本身
    }


# 只有直接執行 python ml_cv.py 時才會跑；被 ml_ridge.py import 時不會跑
if __name__ == "__main__":
    import features as ft                              # 只有這裡用到 build_panel，所以在這裡才 import
    full = ft.build_panel(ft.load_prices())            # 完整 panel（含最後 63 天沒有 label 的列，數交易日要用）
    for f in yearly_folds(full):              # 每一折（字典）印一行
        print(f["year"],                                                            # 驗證年
              "| 訓練", f["train"][0].date(), "~", f["train"][-1].date(),  # 訓練期第一天 ~ 最後一天
              "| 驗證", f["val"][0].date(), "~", f["val"][-1].date(),               # 驗證期第一天 ~ 最後一天
              "| 中間空", f["gap"], "個交易日",                                       # purge + embargo
              "| 訓練天數", len(f["train"]))                                          # len：有幾個交易日
    # ---- 第 2 課：用 1 天 × 4 檔的假資料試算 oos_metrics ----
    # MultiIndex.from_product：把兩個清單「每個配每個」組合成兩層 index → (2024-01-02, A)、(2024-01-02, B)…共 4 組
    idx = pd.MultiIndex.from_product(
        [pd.to_datetime(["2024-01-02"]), ["A", "B", "C", "D"]],   # 第一層：日期（只有 1 天）；第二層：4 檔
        names=["date", "asset"])                                  # 兩層的名字，oos_metrics 裡 groupby(level="date") 要用
    y = pd.Series([0.10, 0.02, -0.04, -0.08], index=idx)          # 真正的答案（label）
    p = pd.Series([0.03, 0.05, -0.01, -0.02], index=idx)          # 模型的預測
    print("\n第 2 課試算：", oos_metrics(y, p))   # 印出 5 個分數（字典）



