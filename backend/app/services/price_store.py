from __future__ import annotations

from io import BytesIO
import os
import threading
from typing import Iterable

import pandas as pd
import requests

from app.core.supabase_client import supabase, supabase_key, supabase_url
from app.services.price_rescaling import one_bar_a_day

BUCKET = "stock-prices"
PRICE_PREFIX = "prices"
OHLCV_COLUMNS = ["date", "open", "high", "low", "close", "volume"]
FREE_TIER_FILE_CAP_BYTES = 50 * 1024 * 1024
WARN_FILE_BYTES = 45 * 1024 * 1024
STORAGE_WRITES_OK = bool(os.getenv("SUPABASE_SERVICE_ROLE_KEY"))


def _object_path(ticker: str) -> str:
    return f"{PRICE_PREFIX}/{str(ticker).strip()}.parquet"


# Storage answers HTTP 400 for several different things. Only these mean there is no
# file to read: it was never stored, or its name can't be (the ^ of an index).
_NO_FILE = {"NoSuchKey", "not_found", "InvalidKey"}


def _is_missing(response: requests.Response) -> bool:
    try:
        body = response.json()
    except ValueError:
        return False
    return isinstance(body, dict) and bool({body.get("code"), body.get("error")} & _NO_FILE)


def _key_headers(key: str) -> dict[str, str]:
    """Supabase's new keys (sb_...) go on the apikey header alone. The legacy ones
    are JWTs, which storage reads only from Authorization."""
    headers = {"apikey": key}
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _normalize_prices(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=OHLCV_COLUMNS)

    out = df.copy()
    keep = [col for col in OHLCV_COLUMNS if col in out.columns]
    out = out[keep]
    for col in OHLCV_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA

    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    for col in ["open", "high", "low", "close", "volume"]:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=OHLCV_COLUMNS)
    out = out[OHLCV_COLUMNS].drop_duplicates(subset=["date"], keep="last")
    return one_bar_a_day(out.sort_values("date").reset_index(drop=True))


_thread_local = threading.local()


def _download(path: str) -> bytes | None:
    """Fetch one object over a per-thread HTTP session.

    The shared supabase client multiplexes every thread over one HTTP/2
    connection, and parallel scans made it drop ("ConnectionTerminated"); each
    failed read then fell back to a slow Yahoo download. Returns None only if
    the object doesn't exist; anything else that goes wrong raises.
    """
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        _thread_local.session = session
    url = f"{supabase_url.rstrip('/')}/storage/v1/object/{BUCKET}/{path}"
    headers = _key_headers(supabase_key)
    for attempt in range(2):
        try:
            response = session.get(url, headers=headers, timeout=15)
        except requests.RequestException:
            if attempt:
                raise
            continue
        if response.ok:
            return response.content
        if response.status_code in (400, 404) and _is_missing(response):
            return None
        # Storage doesn't say a key was refused; it says the bucket isn't there.
        hint = " Is the Supabase key still valid?" if "Bucket not found" in response.text else ""
        raise RuntimeError(f"HTTP {response.status_code} {response.text[:200]}{hint}")
    return None


def _read_stored(ticker: str) -> pd.DataFrame | None:
    """The stored prices, or None if there are none. Raises if they can't be read."""
    payload = _download(_object_path(ticker))
    if payload is None:
        return None
    df = _normalize_prices(pd.read_parquet(BytesIO(payload), engine="pyarrow"))
    return None if df.empty else df


def read_prices(ticker: str) -> pd.DataFrame | None:
    if supabase is None:
        print("[PriceStore] Supabase client unavailable; check SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY/SUPABASE_KEY.")
        return None

    try:
        return _read_stored(ticker)
    except Exception as exc:
        print(f"[PriceStore] Storage read failed for {ticker}: {exc}")
        return None


def read_many(tickers: Iterable[str]) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for ticker in tickers:
        df = read_prices(ticker)
        if df is None or df.empty:
            continue
        with_ticker = df.copy()
        with_ticker["ticker"] = ticker
        frames.append(with_ticker[["ticker", *OHLCV_COLUMNS]])
    if not frames:
        return pd.DataFrame(columns=["ticker", *OHLCV_COLUMNS])
    return pd.concat(frames, ignore_index=True)


def write_prices(ticker: str, df: pd.DataFrame) -> None:
    if supabase is None:
        print("[PriceStore] Storage write skipped; check SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY.")
        return
    if not STORAGE_WRITES_OK:
        print("[PriceStore] Storage write skipped; SUPABASE_SERVICE_ROLE_KEY is required for private bucket writes.")
        return

    incoming = _normalize_prices(df)
    if incoming.empty:
        return

    try:
        existing = _read_stored(ticker)
    except Exception as exc:
        # Saving now would replace the whole stored history with just these rows.
        print(f"[PriceStore] Storage write skipped for {ticker}; its stored prices could not be read: {exc}")
        return

    try:
        if existing is not None:
            merged = pd.concat([existing, incoming], ignore_index=True)
            merged = _normalize_prices(merged)
        else:
            merged = incoming

        buffer = BytesIO()
        merged.to_parquet(buffer, index=False, engine="pyarrow")
        payload = buffer.getvalue()
        if len(payload) >= WARN_FILE_BYTES:
            mb = len(payload) / (1024 * 1024)
            cap = FREE_TIER_FILE_CAP_BYTES / (1024 * 1024)
            print(f"[PriceStore] Warning: {ticker} Parquet file is {mb:.1f}MB near the {cap:.0f}MB Storage upload cap.")

        supabase.storage.from_(BUCKET).upload(
            _object_path(ticker),
            payload,
            file_options={
                "content-type": "application/octet-stream",
                "upsert": "true",
            },
        )
        print(f"[PriceStore] Saved {len(merged)} merged rows for {ticker} to Supabase Storage.")
    except Exception as exc:
        print(f"[PriceStore] Storage write failed for {ticker}: {exc}")
