"""
ridge_demo.py（第 3 課小實驗）
用「身高（公分）」和「幾乎一樣的身高（量兩次，有一點誤差）」兩個特徵預測體重，
比較一般線性迴歸和 Ridge 的係數：兩個特徵幾乎一樣時，誰的係數比較穩定？
"""

'''一句話總結： 特徵高度相關時，一般線性迴歸的係數會被雜訊推成大正大負，
遇到新資料容易出錯；Ridge 用懲罰把係數壓小、分配得比較平均，
預測比較穩定。
'''
import numpy as np                                         # 產生亂數
import pandas as pd                                        # 表格
from sklearn.linear_model import LinearRegression, Ridge   # 一般線性迴歸、嶺迴歸

rng = np.random.default_rng(1)                 # 亂數產生器；種子固定 = 1，每次跑出來的亂數都一樣
height = rng.normal(170, 8, 40)                # 40 個人的身高：平均 170、標準差 8
X = pd.DataFrame({                             # 特徵表：2 欄
    "身高": height,
    "身高_再量一次": height + rng.normal(0, 0.3, 40),   # 幾乎一樣，只差 ±0.3 公分的誤差 → 兩欄高度相關
})
weight = 0.9 * height - 90 + rng.normal(0, 3, 40)      # 真實規律：體重 = 0.9 × 身高 − 90，再加一點雜訊

# 把 40 人拆成「前 20 人」「後 20 人」各訓練一次：資料稍微不同，係數會不會差很多？
for name, rows in [("前 20 人", slice(0, 20)), ("後 20 人", slice(20, 40))]:   # slice(0, 20) = 第 0～19 列
    lr = LinearRegression()                    # 一般線性迴歸（沒有懲罰）
    rg = Ridge(alpha=10)            # 嶺迴歸，懲罰強度 alpha
    lr.fit(X.iloc[rows], weight[rows])         # fit(特徵, 答案)：訓練；iloc[rows] 依位置取出那 20 列
    rg.fit(X.iloc[rows], weight[rows])
    # coef_：訓練好的係數（每個特徵一個）；round(2) 四捨五入到小數 2 位
    print(f"{name}  線性迴歸係數 {lr.coef_.round(2)}   Ridge 係數 {rg.coef_.round(2)}")