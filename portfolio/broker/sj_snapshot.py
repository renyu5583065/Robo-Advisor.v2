"""
取得投資組合8檔標的合約與快照"""

from sj_login import login #重複使用寫好的登入程式
CODES = ["0050", "00635U", "00662", "00679B", "00712", "2330", "2412", "2882"]

import unicodedata
def pad(text, width):
    """補空白到指定的『顯示寬度』，中文算 2 格。"""
    w = sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)
    return text + " " * max(width - w, 0)

def get_contracts(api, codes):
    """把代號清單轉成合約清單，找不到任何一檔就報錯。"""
    contracts = []
    for code in codes:
        c = api.contracts.get(code)    
        if c is None:
            raise LookupError(f"找不到{code}")
        contracts.append(c)
    return contracts

if __name__=="__main__":
    api = login()
    try:
        contracts = get_contracts(api, CODES)
        snaps =  api.snapshots(contracts)
        
        print(f"{'代號':<8}{pad('名稱', 12)}{'收盤':>9}{'買價':>9}{'賣價':>9}")
        for c, s in zip(contracts, snaps):
            info = api.contracts.info(c)
            print(f"{s.code:<8}{pad(info.name, 18)}{s.close:>9.2f}{s.buy_price:>9}{s.sell_price:>9}")
    finally:
        api.logout()
        print("已登出")