"""
sj_spread_job.py
排程用：依序執行 sj_spread.py（整股）和 sj_odd_spread.py（零股），
把兩支程式印出來的內容連同時間存進 broker/logs/spread_YYYYMMDD.log（一天一個檔）。
由 run_spread.bat 呼叫，Windows 工作排程器再定時執行 run_spread.bat。
"""
import os                                            # os.environ：環境變數
import subprocess                                    # 在 Python 裡執行另一支程式
import sys                                           # sys.executable：目前這個 Python 的路徑（就是 .venv 的）
from datetime import datetime, time                  # 現在時間、盤中時段
from pathlib import Path                             # 處理路徑

HERE = Path(__file__).resolve().parent               # broker/ 資料夾
LOG_DIR = HERE / "logs"                              # log 放這裡（*.log 已在 .gitignore，不會 commit）
SCRIPTS = ["sj_spread.py", "sj_odd_spread.py"]       # 先整股、再零股，兩張表時間才接近
MARKET_OPEN, MARKET_CLOSE = time(9, 0), time(13, 30)  # 盤中時段


def log(f, text):
    """同時印在畫面上、寫進 log 檔"""
    print(text)
    f.write(text + "\n")
    f.flush()                                        # 馬上寫進檔案，程式中途當掉也留得住


def main():
    now = datetime.now()
    LOG_DIR.mkdir(exist_ok=True)                     # 第一次執行時建立 logs 資料夾
    path = LOG_DIR / f"spread_{now:%Y%m%d}.log"
    with open(path, "a", encoding="utf-8") as f:     # "a"：接在後面，同一天跑 3 次都在同一個檔
        log(f, f"\n===== {now:%Y-%m-%d %H:%M:%S} 開始 =====")
        if now.weekday() >= 5 or not (MARKET_OPEN <= now.time() <= MARKET_CLOSE):   # weekday 5、6 = 六、日
            log(f, "不在盤中時段（週一～五 09:00～13:30），不執行")
            return
        for script in SCRIPTS:
            log(f, f"--- {script} ---")
            r = subprocess.run([sys.executable, script], cwd=HERE,          # 在 broker/ 裡執行，import 才找得到 sj_login
                               capture_output=True, text=True, encoding="utf-8",
                               env={**os.environ, "PYTHONIOENCODING": "utf-8"})   # 子程式輸出用 UTF-8，中文不會亂碼
            lines = r.stdout.replace("\r", "\n").splitlines()               # 零股的進度列用 \r 覆蓋，拆成一行一行
            waiting = [x for x in lines if x.startswith("等待零股報價")]
            lines = [x for x in lines if x and not x.startswith("等待零股報價")] + waiting[-1:]   # 進度列只留最後一行
            log(f, "\n".join(lines))
            if r.returncode != 0:                    # 不是 0 = 程式出錯
                log(f, f"！！ {script} 失敗（代碼 {r.returncode}）\n{r.stderr.strip()}")
        log(f, f"===== {datetime.now():%H:%M:%S} 結束 =====")


if __name__ == "__main__":
    main()
