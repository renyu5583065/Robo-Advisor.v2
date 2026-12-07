"""
paths.py

所有分析腳本共用的資料夾位置（不受執行位置影響）：
  data/raw/          各標的原始歷史價格（UTF-16、Tab 分隔，檔名即資產代號）
  data/processed/    清理後的價格、報酬、共變異數等中間資料
  output/analysis/   報酬與風險分析的圖表
  output/mpt/        MPT（機會集合、MVP、風險類型配置）的報表與圖表
  output/bl/         Black–Litterman 模型與回測的報表與圖表
  output/walkforward/ walk-forward 回測（逐年重新估計）的報表與圖表
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent

RAW_DIR = HERE / "data" / "raw"
PROCESSED_DIR = HERE / "data" / "processed"
PRICE_FILE = PROCESSED_DIR / "clean_prices.csv"
OPEN_FILE = PROCESSED_DIR / "clean_open.csv"     # 開盤價（回測成交價）

OUTPUT_ANALYSIS = HERE / "output" / "analysis"
OUTPUT_MPT = HERE / "output" / "mpt"
OUTPUT_BL = HERE / "output" / "bl"
OUTPUT_WF = HERE / "output" / "walkforward"

for _d in (PROCESSED_DIR, OUTPUT_ANALYSIS, OUTPUT_MPT, OUTPUT_BL, OUTPUT_WF):
    _d.mkdir(parents=True, exist_ok=True)
