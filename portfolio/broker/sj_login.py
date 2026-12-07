"""
sj_login.py
用永豐shioaji模擬環境登入，確認金鑰可以使用。
"""
import os
from pathlib import Path

import shioaji as sj
from dotenv import load_dotenv


#.env 放在 app/底下。這個檔案在app/protfolop/broker，所以要往上兩層
APP_DIR = Path(__file__).resolve().parents[2]
load_dotenv(APP_DIR/".env")

def login():
    """登入模擬環境、回傳api物件。"""
    api = sj.Shioaji(simulation=True) # True=模擬環境
    accounts = api.login(
        api_key=os.environ["SJ_API_KEY"],
        secret_key=os.environ["SJ_SEC_KEY"],
    )
    print(f"登入成功，共{len(accounts)}個帳戶:")
    for acc in accounts:
        print(" ", acc)
    return api

if __name__=="__main__":
    api = login()
    api.logout() #用完一定要登出，把連線還回去
    print("已登出")

    
