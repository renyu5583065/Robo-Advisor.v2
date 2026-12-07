"""
sj_api_test.py
永豐 API 簽署後的 Python 測試：模擬環境登入 + 2890 模擬下單（證券）。
"""
import shioaji as sj

from sj_login import login   # 重複使用寫好的登入程式（登入測試）

if __name__ == "__main__":
    api = login()
    try:
        contract = api.contracts.get("2890")
        if contract is None:
            raise LookupError("找不到 2890")
        info = api.contracts.info(contract)   # 取得平盤價等資訊

        trade = api.place_order(contract, sj.StockOrder(
            price=info.reference,               # 用平盤價下單
            quantity=1,
            action=sj.Action.Buy,         # 買進
            price_type=sj.StockPriceType.LMT,   # 限價單
            order_type=sj.OrderType.ROD,        # 當日有效
            order_lot=sj.StockOrderLot.Common,  # 整股（1 張）
            account=api.stock_account,          # 用證券帳戶下單
        ))
        print("委託狀態：", trade.status.status)
    finally:
        api.logout()
        print("已登出")