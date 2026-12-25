"""Five years of daily prices of the larger NSE companies, packed for scans.

A scan tries one rule on up to 150 shares. Their own price files reach back four months
in one case and five years in the next, whatever was last asked for, and opening 150 of
them takes the small web server half a minute. So the nightly run on GitHub
(scripts/build_snapshot.py) packs the 900 largest companies into six files of 150, by
size. A scan of the largest companies then opens a single file, and every share in it
covers the same five years, or all of its life on the exchange. The files begin 300 days
earlier still, so that a 200-day average is known on the first day of a test.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterable
from datetime import date, datetime, timezone
from io import BytesIO
from typing import Any

import pandas as pd
import yfinance as yf

from app.core.supabase_client import supabase
from app.services import price_store
from app.services.price_rescaling import one_bar_a_day, rescale_history

SHARES, PER_FILE, YEARS, DAYS_BEFORE = 900, 150, 5, 300
PREFIX = "scan"
_PRICES = ["open", "high", "low", "close", "volume"]
_KEPT_SEC, _KEPT_FILES = 1800, 3  # A file takes about 6 MB of memory.

_lock = threading.Lock()
_index: tuple[float, dict[str, Any]] | None = None
_files: dict[int, tuple[float, dict[str, pd.DataFrame]]] = {}


# ── Reading, on the web server ───────────────────────────────────────────────
def _read_index() -> dict[str, Any]:
    """Which share is in which file, and the last day in them. Empty before the first run."""
    payload = price_store._download(f"{PREFIX}/index.json")
    return json.loads(payload) if payload else {}


def _read_file(number: int) -> dict[str, pd.DataFrame]:
    payload = price_store._download(f"{PREFIX}/{number}.parquet")
    if not payload:
        return {}
    return {str(ticker): frame for ticker, frame in pd.read_parquet(BytesIO(payload), engine="pyarrow").groupby("ticker", observed=True, sort=False)}


def packed_prices(tickers: Iterable[str]) -> dict[str, pd.DataFrame]:
    """The packed prices of those shares that have them: date, open, high, low, close, volume.
    Empty when the files cannot be read, so that a scan falls back to the shares' own ones."""
    global _index
    wanted, found = set(tickers), {}
    with _lock:
        try:
            if _index is None or time.time() - _index[0] > _KEPT_SEC:
                _index = (time.time(), _read_index())
                _files.clear()
            for number, inside in enumerate(_index[1].get("files") or [], 1):
                here = wanted.intersection(inside)
                if not here:
                    continue
                if number not in _files:
                    while len(_files) >= _KEPT_FILES:
                        _files.pop(next(iter(_files)))
                    _files[number] = (time.time(), _read_file(number))
                frames = _files[number][1]
                found.update({ticker: frames[ticker] for ticker in here if ticker in frames})
        except Exception as exc:  # noqa: BLE001 - a scan goes on without them, only slower
            print(f"[ScanPrices] the packed prices could not be read: {exc}")
    return {
        ticker: frame.drop(columns="ticker").astype(dict.fromkeys(_PRICES, "float64")).reset_index(drop=True)
        for ticker, frame in found.items()
    }


# ── Writing, in the nightly run ──────────────────────────────────────────────
def packed_to() -> date | None:
    """The last day in the stored files."""
    last = _read_index().get("to")
    return date.fromisoformat(last) if last else None


def _five_years(tickers: list[str]) -> pd.DataFrame:
    """Daily prices of these shares as the app keeps them: adjusted for splits, not for dividends."""
    start = pd.Timestamp.now() - pd.DateOffset(years=YEARS, days=DAYS_BEFORE)
    download = yf.download(tickers, start=f"{start:%Y-%m-%d}", interval="1d", group_by="ticker", threads=True, progress=False, auto_adjust=False)
    frames = []
    for ticker in tickers:
        if ticker not in download.columns.get_level_values(0):
            continue
        bars = download[ticker].rename(columns=str.lower)[_PRICES].dropna().rename_axis("date").reset_index()
        bars["date"] = pd.to_datetime(bars["date"]).dt.tz_localize(None).dt.normalize()
        bars = bars[(bars["close"] > 0) & (bars["open"] > 0)]
        if len(bars) >= 60:
            frames.append(rescale_history(one_bar_a_day(bars.reset_index(drop=True))).assign(ticker=ticker))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["date", *_PRICES, "ticker"])


def _as_parquet(bars: pd.DataFrame) -> bytes:
    small = bars.astype({**dict.fromkeys(_PRICES, "float32"), "ticker": "category"})
    small["date"] = small["date"].astype("datetime64[ms]")
    buffer = BytesIO()
    small.to_parquet(buffer, index=False, engine="pyarrow", compression="zstd")
    return buffer.getvalue()


def _store(name: str, payload: bytes) -> None:
    supabase.storage.from_(price_store.BUCKET).upload(
        f"{PREFIX}/{name}", payload, file_options={"content-type": "application/octet-stream", "cache-control": "60", "upsert": "true"}
    )


def pack(tickers: list[str], *, newer_than: date | None = None) -> dict[str, Any] | None:
    """Pack the prices of these shares, the largest first. None when Yahoo has nothing newer than
    `newer_than`: from midnight to about 07:30 IST it leaves the latest close empty."""
    files, last, size = [], None, 0
    for number, start in enumerate(range(0, len(tickers), PER_FILE), 1):
        bars = _five_years(tickers[start : start + PER_FILE])
        if bars.empty:
            raise RuntimeError(f"Yahoo gave no prices for file {number}")
        to = bars.groupby("ticker")["date"].max().mode().iloc[0].date()
        if number == 1 and newer_than and to <= newer_than:
            return None
        last = min(last or to, to)
        payload = _as_parquet(bars)
        _store(f"{number}.parquet", payload)
        files.append(list(dict.fromkeys(bars["ticker"])))
        size += len(payload)
        print(f"[ScanPrices] file {number}: {len(files[-1])} shares, {len(bars):,} days, {len(payload) / 1e6:.1f} MB, to {to}")
    index = {"built": datetime.now(timezone.utc).isoformat(timespec="seconds"), "to": str(last), "files": files}
    _store("index.json", json.dumps(index).encode())
    return {"shares": sum(map(len, files)), "files": len(files), "megabytes": round(size / 1e6, 1), "to": str(last)}
