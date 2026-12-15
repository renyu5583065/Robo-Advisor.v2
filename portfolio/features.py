"""
features.py
特徵工程：由 TEJ 還原價計算每檔、每天的特徵，8 檔疊成 panel（長表），給機器學習用。
原則：日期 t 的特徵只用到 t 當天（含）以前的價格，不偷看未來。
動能(momentum) = 今天的價格 ÷ N 個交易日前的價格 − 1  (回答模型這檔股票在過去N日內漲的有多兇)

名詞：
- 寬表（prices）：列 = 日期、欄 = 8 檔代號，一格是一個價格
- 長表（panel）：index 有兩層 (date, asset)，每一列是「某一天的某一檔」，欄 = 各個特徵
- 特徵 = 題目（只能用過去的資料）；標籤 label = 答案（未來 63 天的相對報酬）
"""
import pandas as pd                               # 表格處理（DataFrame、Series）
import paths                                      # 專案自己的路徑設定（資料檔放在哪裡）
import numpy as np                                # 數學運算（開根號、累計最大值）
from Risk_Based_Allocation import ASSET_CLASS     # 每檔的資產類別（股票／黃金／債券／不動產），是一個字典

# ---------------- 常數（參數集中放這裡，要改只改一個地方）----------------
TRADING_DAYS = 252                                # 一年約 252 個交易日，用來把日波動年化
MOMENTUM_WINDOWS = {"mom_1m": 21, "mom_3m": 63, "mom_6m": 126, "mom_12m": 252}   # 欄名 → 回看幾個交易日（1、3、6、12 個月）
VOL_WINDOW = 63                                   # 波動度：一季
DD_WINDOW = 252                                   # 最大回撤：一年
MA_WINDOWS = {"ma_gap_50": 50, "ma_gap_200": 200} # 欄名 → 移動平均線的天數
CLASS_EN = {"股票": "stock", "黃金": "gold", "債券": "bond", "不動產": "reit"}   # 中文類別 → 英文，欄名用英文
LABEL_DAYS = 63                                   # 標籤：預測未來一季（配合每季再平衡）


def load_prices():
    """讀 TEJ 還原收盤價：列是日期、欄是 8 檔代號"""
    # index_col=0：第 0 欄（日期）當作列的索引
    # parse_dates=True：把索引從文字 "2018-01-02" 轉成日期型態，之後才能用日期切片、比大小
    return pd.read_csv(paths.PRICE_FILE, index_col=0, parse_dates=True)


def momentum(prices, days):
    """過去 days 個交易日的報酬：P_t ÷ P_(t−days) − 1"""
    # prices.shift(days)：整張表往下移 days 列 → 每一列放的是 days 天「前」的價格
    # 兩張表相除時 pandas 會依「同日期、同代號」對齊，每格算 今天 ÷ days 天前 − 1
    # 前 days 列沒有「days 天前」可用 → 結果是 NaN
    return prices / prices.shift(days) - 1   #將N天前的價格和今天做對齊


def volatility(prices, days=VOL_WINDOW):
    """過去 days 天日報酬的標準差，年化（× √252）"""
    returns = prices.pct_change()                 # 日報酬：今天 ÷ 昨天 − 1（等於 prices / prices.shift(1) - 1）
    # rolling(days)：建立「最近 days 列」的滑動視窗，每天往後滑一格
    # .std()：每個視窗算標準差 → 日報酬的波動
    # × √252：日波動換成年波動（變異數和天數成正比，標準差和天數的平方根成正比）
    return returns.rolling(days).std() * np.sqrt(TRADING_DAYS)


def max_drawdown(prices, days=DD_WINDOW):
    """過去 days 天內的最大回撤：從期間內的高點跌到之後的低點，最多跌了幾 %（負數）"""
    def mdd(x):                                   # x：一段期間的價格（numpy 陣列）
        peak = np.maximum.accumulate(x)           # 到每一天為止的最高價，例如 [3,5,4,6] → [3,5,5,6]
        return (x / peak - 1).min()               # 每天距離高點跌了多少，取最深的那次
    # rolling(days).apply(mdd)：每個滑動視窗都丟進 mdd 函式算一次
    # raw=True：傳 numpy 陣列給 mdd（比傳 pandas Series 快很多）
    return prices.rolling(days).apply(mdd, raw=True)


def ma_gap(prices, days):
    """均線乖離：價格比 days 日移動平均高（正）或低（負）幾 %"""
    # prices.rolling(days).mean()：最近 days 天的平均價 = 移動平均線
    return prices / prices.rolling(days).mean() - 1


def relative_label(prices, days=LABEL_DAYS):
    """標籤（答案）：未來 days 天的報酬 − 當天 8 檔的平均。只能當答案，不能當特徵！"""
    # shift(-days)：負號 → 往上移，把 days 天「後」的價格拉到今天這列（偷看未來，所以只能當答案）
    # 最後 days 列沒有未來價格 → NaN
    fwd = prices.shift(-days) / prices - 1          # 未來報酬 #把 63 天後的價格拉到今天這列
    # fwd.mean(axis=1)：每一列（每天）橫著算 8 檔的平均 → 每天一個數字
    # .sub(..., axis=0)：減法，axis=0 表示「平均」依列（日期）對齊，那一列的 8 個值都減掉同一個平均
    # 結果：每天 8 檔的 label 加起來 = 0（只剩相對強弱）
    return fwd.sub(fwd.mean(axis=1), axis=0)    # 每一列（每天）減掉 8 檔平均  #axis=0 是直著算，axis=1 是橫著算
                                                #fwd.sub(..., axis=0)：把「每天一個平均」對齊到每一列，從那列的 8 個值中減掉


def training_rows(panel, decision_date, days=LABEL_DAYS):
    """決策日可以拿來訓練的樣本：標籤結束日（樣本日之後第 days 個交易日）≤ 決策日"""
    # get_level_values("date")：從兩層 index 取出 date 那一層（每天重複 8 次）
    # .unique()：去掉重複 → 每個交易日只出現一次
    dates = panel.index.get_level_values("date").unique()    #panel 裡所有交易日，不重複
    # 做一個「index 是日期、值也是日期」的 Series，再把值往上移 days 格
    # → 每個樣本日 t 對到第 t+days 個交易日（用交易日算，假日不會算錯）
    label_end = pd.Series(dates, index=dates).shift(-days)      # 每個樣本日對上它的標籤結束日
    # label_end <= 決策日：得到 True/False 的 Series；用它篩選後取 .index → 合格的樣本日
    # pd.Timestamp(...)：把 "2024-01-02" 這種文字轉成日期，才能和日期比大小
    ok = label_end[label_end <= pd.Timestamp(decision_date)].index  #標籤結束日沒有超過決策日的那些樣本日
    # isin(ok)：每一列的日期在不在 ok 裡（True/False），用它篩出這些日期的所有列（每天 8 檔）
    return panel[panel.index.get_level_values("date").isin(ok)]


def build_panel(prices, label_days=LABEL_DAYS):
    """算出所有特徵，疊成長表：index 是 (date, asset)，每欄一個特徵；刪掉還湊不滿視窗的日子
    label_days：標籤看未來幾個交易日（預設 63；12/13 微調時試 21）"""
    # 字典推導式：對 MOMENTUM_WINDOWS 的每一組 (欄名, 天數) 算一張動能寬表
    # 結果 feats = {"mom_1m": 寬表, "mom_3m": 寬表, ...}
    feats = {name: momentum(prices, d) for name, d in MOMENTUM_WINDOWS.items()}
    feats["vol_63"] = volatility(prices)          # 字典新增一個 key：波動度寬表
    feats["mdd_252"] = max_drawdown(prices)       # 最大回撤寬表
    for name, d in MA_WINDOWS.items():            # 兩條均線各算一張乖離寬表
        feats[name] = ma_gap(prices, d)

    # f.stack()：寬表 → 長條 Series，index 變成 (日期, 代號) 兩層
    # pd.concat({...}, axis=1)：把 8 條 Series 左右並排，字典的 key 變成欄名
    panel = pd.concat({name: f.stack() for name, f in feats.items()}, axis=1)
    panel.index.names = ["date", "asset"]         # 替兩層 index 取名字，之後可以用 level="date" 指定
    panel = panel.dropna()            # 先刪掉湊不滿視窗的日子，排名才是 8 檔互比
    panel = add_ranks(panel)                      # 加 8 個 _rank 欄
    panel = add_class_dummies(panel)              # 加 3 個 cls_ 欄
    label = relative_label(prices, label_days).stack()   # 標籤寬表 → 長條 Series
    label.index.names = ["date", "asset"]         # index 名字要和 panel 一樣才能對齊
    # rename("label")：Series 取名 label，join 後就是欄名
    # join：依 (date, asset) 把 label 接到右邊；預設保留 panel 所有列，對不到的就是 NaN
    return panel.join(label.rename("label"))      # 最後 63 天沒有答案 → label 是 NaN，但列要留著

def add_ranks(panel):
    """橫斷面排名：同一天 8 檔互相比較，每個特徵換成 0～1 的排名（最大 = 1）"""
    # groupby(level="date")：依日期分組，每天 8 列一組
    # .rank(pct=True)：組內每一欄各自排名，最小 = 1/8 = 0.125、最大 = 8/8 = 1；同分取平均名次
    ranks = panel.groupby(level="date").rank(pct=True)  #把名次變成百分比
    return panel.join(ranks.add_suffix("_rank"))  #替每個欄名加上後綴，例如 mom_1m 變成 mom_1m_rank，這樣才不會和原本的欄位撞名。


def add_class_dummies(panel):
    """資產類別虛擬變數：以股票為基準，黃金／債券／不動產各一欄 0 或 1"""
    # .map(字典)：每個值依字典換掉，"00712" → "不動產" → "reit"
    cls = panel.index.get_level_values("asset").map(ASSET_CLASS).map(CLASS_EN)  #先把代號換成中文類別（"00712" → "不動產"），再換成英文（→ "reit"）
    # get_dummies：每個類別一欄，是那一類就填 1、不是填 0；dtype=int 讓它填 0/1 而不是 True/False
    dummies = pd.get_dummies(cls, prefix="cls", dtype=int)  #把類別變成 0/1 欄位，欄名是 cls_stock、cls_gold、cls_bond、cls_reit
    dummies.index = panel.index  #產生的表沒有我們的 (日期, 代號) index，要補上才能 join。
    # 拿掉 cls_stock 當基準：三欄都是 0 就代表股票（避免 4 欄加總永遠 = 1 的虛擬變數陷阱）
    return panel.join(dummies.drop(columns="cls_stock"))


 #確認了特徵工程「時間軸對齊有沒有錯」且「數學公式沒寫錯」
# 只有直接執行 python features.py 時才會跑下面這段；被別的檔案 import 時不會跑
if __name__ == "__main__":
    prices = load_prices()                        # 讀價格寬表
    panel = build_panel(prices)                   # 算出 panel 長表（20 欄）
    pd.set_option("display.max_columns", None)    # 印表格時所有欄都顯示，不用 ... 省略
    pd.set_option("display.width", 200)           # 一行最多 200 個字元，避免折行
    print(list(panel.columns))                    # 印出所有欄名
    day = panel.loc["2020-03-25"]                    # 挑 00712 崩盤那天看看
    print(day[["mom_3m", "mom_3m_rank", "label"]].round(4))   # 雙層中括號 = 選多個欄；round(4) 四捨五入到小數 4 位
    # notna()：不是 NaN 的格子為 True；.sum() 把 True 當 1 加總 → 有幾列有標籤
    print("有標籤的列數：", panel["label"].notna().sum(), "／沒有標籤：", panel["label"].isna().sum())
    # 每天 8 檔 label 加總 → 取絕對值 → 找最大的那天；理論上是 0，只剩浮點數誤差
    print("每天 8 檔 label 加總（應該是 0）最大誤差：", panel["label"].groupby(level="date").sum().abs().max())
    print(f"\n共 {len(panel)} 列（{panel.index.get_level_values('date').nunique()} 天 × "   #取出日期這一層，算有幾個不同的日期
            f"{panel.index.get_level_values('asset').nunique()} 檔），"
            f"從 {panel.index[0][0].date()} 到 {panel.index[-1][0].date()}")   #panel.index[0]:結果會是一個 tuple：(Timestamp('2019-01-09 00:00:00'), '0050')
    out = paths.PROCESSED_DIR / "features_panel.csv"                          #第二個[0]取出tuple的日期
    # 「/」在路徑物件（pathlib）上是「接資料夾／檔名」的意思，不是除法
    panel.to_csv(out, encoding="utf-8-sig")       # utf-8-sig：Excel 開啟中文才不會亂碼
    print(f"[檔案輸出] {out}")
