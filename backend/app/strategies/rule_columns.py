"""The columns that a rule can read, worked out from a share's daily prices.

Each is made only when a rule asks for it: a scan runs one rule on 150 shares, and
making all of them for every share took most of its time."""

from __future__ import annotations

import re
from collections.abc import Callable

import pandas as pd

_ALIASES = {"rsi": "RSI_14", "macd": "MACD", "atr": "ATR_14", "sma50": "SMA_50", "sma200": "SMA_200", "ema20": "EMA_20"}


def _ta(path: str, *columns: str, **settings: int) -> Callable[[pd.DataFrame], pd.Series]:
    """An indicator of the ta library, such as momentum.rsi, on the given columns."""

    def make(df: pd.DataFrame) -> pd.Series:
        import ta

        module, name = path.split(".")
        return getattr(getattr(ta, module), name)(*(df[column] for column in columns), **settings)

    return make


_BANDS = {"window": 20, "window_dev": 2}
_COLUMNS: dict[str, Callable[[pd.DataFrame], pd.Series]] = {
    "day_return": lambda df: df["close"].pct_change() * 100,
    "week_return": lambda df: df["close"].pct_change(5) * 100,
    "month_return": lambda df: df["close"].pct_change(21) * 100,
    **{f"prev_{name}": (lambda df, name=name: df[name].shift(1)) for name in ("open", "high", "low", "close")},
    "body": lambda df: (df["close"] - df["open"]).abs(),
    "upper_wick": lambda df: df["high"] - df[["close", "open"]].max(axis=1),
    "lower_wick": lambda df: df[["close", "open"]].min(axis=1) - df["low"],
    "is_green": lambda df: (df["close"] > df["open"]).astype(int),
    "is_red": lambda df: (df["close"] < df["open"]).astype(int),
    "gap_up": lambda df: df["open"] > df["close"].shift(1) * 1.01,
    "gap_down": lambda df: df["open"] < df["close"].shift(1) * 0.99,
    "vol_ratio": lambda df: df["volume"] / df["volume"].rolling(20).mean(),
    "VOL_SMA_20": lambda df: df["volume"].rolling(20).mean(),
    **{f"SMA_{days}": (lambda df, days=days: df["close"].rolling(days).mean()) for days in (5, 10, 20, 50, 200)},
    **{f"EMA_{days}": (lambda df, days=days: df["close"].ewm(span=days, adjust=False).mean()) for days in (9, 20, 50)},
    "VWAP_10": lambda df: ((df["high"] + df["low"] + df["close"]) / 3 * df["volume"]).rolling(10).sum() / df["volume"].rolling(10).sum(),
    **{f"RSI_{days}": _ta("momentum.rsi", "close", window=days) for days in range(2, 51)},
    "MACD": _ta("trend.macd", "close"),
    "MACD_signal": _ta("trend.macd_signal", "close"),
    "MACD_hist": _ta("trend.macd_diff", "close"),
    "ATR_14": _ta("volatility.average_true_range", "high", "low", "close", window=14),
    "BBU": _ta("volatility.bollinger_hband", "close", **_BANDS),
    "BBM": _ta("volatility.bollinger_mavg", "close", window=20),
    "BBL": _ta("volatility.bollinger_lband", "close", **_BANDS),
    "BB_width": lambda df: _ta("volatility.bollinger_wband", "close", **_BANDS)(df) / 100,
    "STOCH_K": _ta("momentum.stoch", "high", "low", "close"),
    "STOCH_D": _ta("momentum.stoch_signal", "high", "low", "close"),
    "ADX": _ta("trend.adx", "high", "low", "close"),
    "CCI": _ta("trend.cci", "high", "low", "close"),
    "WILLIAMS_R": _ta("momentum.williams_r", "high", "low", "close"),
    "OBV": _ta("volume.on_balance_volume", "close", "volume"),
    "MFI": _ta("volume.money_flow_index", "high", "low", "close", "volume"),
}  # fmt: skip


def columns_used(*expressions: str | None) -> set[str]:
    """The columns that conditions read, e.g. {"RSI_14", "SMA_50"}."""
    return {name for text in expressions for name in re.findall(r"['\"](\w+)['\"]", text or "")}


def with_columns(prices: pd.DataFrame, names: set[str]) -> pd.DataFrame:
    """The days in their order, with the columns that a rule reads added."""
    df = prices if "date" in prices.columns else prices.reset_index(names="date")
    df = df.rename(columns=str.lower)
    df["date"] = pd.to_datetime(df["date"])
    df = df.dropna(subset=["close"]).sort_values("date").reset_index(drop=True)
    for name in sorted(names - set(df.columns)):
        df[name] = _COLUMNS[_ALIASES.get(name, name)](df)
    return df
