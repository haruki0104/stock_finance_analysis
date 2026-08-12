import abc
import pandas as pd
import yfinance as yf
from src.data.free_data_client import FreeDataClient

class MarketClient(abc.ABC):
    @abc.abstractmethod
    def stock_price(self, symbol: str, start: str, end: str) -> pd.DataFrame:
        pass

class TaiwanMarketClient(FreeDataClient):
    pass

class USMarketClient(MarketClient):
    def stock_price(self, symbol: str, start: str, end: str) -> pd.DataFrame:
        ticker = yf.Ticker(symbol)
        df = ticker.history(start=start, end=end)
        df.reset_index(inplace=True)
        df.columns = [c.capitalize() for c in df.columns]
        df = df.rename(columns={"Date": "date"})
        return df

class JapanMarketClient(MarketClient):
    def stock_price(self, symbol: str, start: str, end: str) -> pd.DataFrame:
        # JP stocks in yfinance use suffix like .T
        ticker = yf.Ticker(f"{symbol}.T")
        df = ticker.history(start=start, end=end)
        df.reset_index(inplace=True)
        df.columns = [c.capitalize() for c in df.columns]
        df = df.rename(columns={"Date": "date"})
        return df
