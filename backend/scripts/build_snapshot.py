"""Build the public stock_snapshot table from real OHLCV and fundamentals.

Run from backend:
    python scripts/build_snapshot.py             # nothing to do if the table is up to date
    python scripts/build_snapshot.py --dry-run   # says what it would do, writes nothing
    python scripts/build_snapshot.py --force     # builds it again anyway

.github/workflows/daily-snapshot.yml runs it on trading days. GitHub starts that hours
late, so the day's closes do not wait for it: the web server puts them in the table soon
after the close (app/services/closing_prices.py). This run then takes in the companies that
are new on the exchange (app/services/listed_companies.py), works the prices out again from
full histories, packs five years of prices of the largest companies for testing a rule on many
shares (app/services/scan_prices.py), and asks Yahoo for every company's own figures.
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services import listed_companies, scan_prices  # noqa: E402
from app.services.closing_prices import CLOSES_NEEDED, tell_site  # noqa: E402
from app.services.daily_signal_engine.market_calendar import IST, last_closed_session  # noqa: E402
from app.services.data_service import _completed_bars, get_snapshot_fundamentals  # noqa: E402
from app.services.screener_service import (  # noqa: E402
    _download_cache,
    _download_ohlcv,
    _technical_metrics,
    _ticker_frame,
)
from app.services.spans import move_over  # noqa: E402
from app.services.stock_snapshot_service import (  # noqa: E402
    CLOSING_SOURCE,
    FULL_SESSION_SHARE,
    has_close_of,
    load_frontend_stock_universe,
    read_stored,
    share_with_close_of,
    upsert_snapshot_rows,
)


DEFAULT_PERIOD = "18mo"
DEFAULT_BATCH_SIZE = 120
# Yahoo rate-limits the per-ticker .info (quoteSummary) endpoint hard in bulk, so
# keep fundamentals concurrency low; the lean fetch also paces itself with jitter.
DEFAULT_FUNDAMENTAL_WORKERS = 4
# If Yahoo is late with the day's closes, ask again every five minutes for half an hour.
CLOSE_TRIES = 7
CLOSE_WAIT_SECONDS = 300
# Yahoo gives the company figures of some 800 shares at once and after that of about 110 a
# minute; the rest it refuses. Those go to the back of the queue, after a pause.
COMPANY_GROUP = 40
COMPANY_TRIES = 3
COMPANY_PAUSE_SECONDS = 60
COMPANY_MINUTES = 35
# So many shares without any company figure are worth a run of their own. Yahoo has none for some 40 small ones.
MANY_WITHOUT_FIGURES = 120
# What _technical_metrics calls the figures that need a number of days, and those that look back to a date.
_DAYS_NEEDED = {
    "sma20": "sma20", "sma50": "sma50", "sma200": "sma200", "ema20": "ema20", "volume_sma20": "sma20", "volume_ratio_20": "sma20",
    "rsi14": "rsi14", "mfi14": "rsi14", "atr14": "rsi14",
}  # fmt: skip
_LOOKS_BACK = {"return_1w_pct": "week", "return_1m_pct": "month", "return_3m_pct": "quarter", "return_6m_pct": "half", "return_1y_pct": "year"}


class ClosesMissing(RuntimeError):
    """Yahoo doesn't have the closing prices of the last session."""


def _num(value: Any) -> float | None:
    try:
        if value is None or pd.isna(value):
            return None
        return round(float(value), 4)
    except Exception:
        return None


def _market_cap_values(summary: dict[str, Any]) -> tuple[float | None, float | None]:
    value = _num(summary.get("market_cap"))
    if value is None:
        return None, None
    if summary.get("market_cap_unit") == "crore":
        return value * 10_000_000, value
    return value, round(value / 10_000_000, 4)


def _fundamentals_for(stock: dict[str, Any]) -> dict[str, Any]:
    ticker = stock["ticker"]
    try:
        return get_snapshot_fundamentals(ticker, retries=1)
    except Exception as exc:
        print(f"[Snapshot] fundamentals failed for {ticker}: {exc}")
        return {"ticker": ticker, "company": {}, "summary": {}, "source": "unavailable"}


def _symbol(stock: dict[str, Any]) -> str:
    return stock.get("symbol") or stock["ticker"].replace(".NS", "")


def _has_figures(row: dict[str, Any]) -> bool:
    return any(row.get(name) is not None for name in ("market_cap", "trailing_pe", "price_to_book"))


def _company_record(stock: dict[str, Any], fundamentals: dict[str, Any], row: dict[str, Any]) -> dict[str, Any] | None:
    """The company's own figures for a row that is in the table, or None if Yahoo has none.

    `updated_at` is left out, so it stays: a table saved after the close counts as proof
    of the newest session (data_service._published_session), and this says nothing of prices.
    """
    summary = fundamentals.get("summary") or {}
    company = fundamentals.get("company") or {}
    market_cap, market_cap_cr = _market_cap_values(summary)
    record = {
        "ticker": stock["ticker"],
        "symbol": _symbol(stock),
        "name": company.get("name") or row.get("name") or stock.get("name"),
        "sector": company.get("sector") or row.get("sector"),
        "trailing_pe": _num(summary.get("trailing_pe")),
        "forward_pe": _num(summary.get("forward_pe")),
        "price_to_book": _num(summary.get("price_to_book")),
        "market_cap": market_cap,
        "market_cap_cr": market_cap_cr,
        "roe": _num(summary.get("return_on_equity")),
        "roce": _num(summary.get("return_on_capital")),
        "roa": _num(summary.get("return_on_assets")),
        "debt_to_equity": _num(summary.get("debt_to_equity")),
        "revenue_growth": _num(summary.get("revenue_growth")),
        "profit_growth": _num(summary.get("earnings_growth")),
        "earnings_quarterly_growth": _num(summary.get("earnings_quarterly_growth")),
        "dividend_yield": _num(summary.get("dividend_yield")),
        "operating_margin": _num(summary.get("operating_margins")),
        "profit_margin": _num(summary.get("profit_margins")),
        "beta": _num(summary.get("beta")),
        "enterprise_value": _num(summary.get("enterprise_value")),
        "total_cash": _num(summary.get("total_cash")),
        "total_debt": _num(summary.get("total_debt")),
    }
    return record if _has_figures(record) else None


def _price_record(stock: dict[str, Any], metrics: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """Everything in a row that comes from its price history. The company's figures stay as they are."""
    price = _num(metrics.get("latest_close"))
    previous_close = _num(metrics.get("previous_close"))
    change_pct = _num(metrics.get("today_return_pct"))
    if change_pct is None and price is not None and previous_close:
        change_pct = round(((price - previous_close) / previous_close) * 100, 4)
    return {
        "ticker": stock["ticker"],
        "symbol": _symbol(stock),
        "name": row.get("name") or stock.get("name"),
        "price": price,
        "previous_close": previous_close,
        "today_open": _num(metrics.get("today_open")),
        "gap_pct": _num(metrics.get("gap_pct")),
        "vwap10": _num(metrics.get("vwap10")),
        "change_pct": change_pct,
        "rsi14": _num(metrics.get("rsi14")),
        "mfi14": _num(metrics.get("mfi14")),
        "sma20": _num(metrics.get("sma20")),
        "sma50": _num(metrics.get("sma50")),
        "sma200": _num(metrics.get("sma200")),
        "ema20": _num(metrics.get("ema20")),
        "atr14": _num(metrics.get("atr14")),
        "ret_1w": _num(metrics.get("return_1w_pct")),
        "ret_1m": _num(metrics.get("return_1m_pct")),
        "ret_3m": _num(metrics.get("return_3m_pct")),
        "ret_6m": _num(metrics.get("return_6m_pct")),
        "ret_1y": _num(metrics.get("return_1y_pct")),
        "high_52w": _num(metrics.get("high_52_week")),
        "low_52w": _num(metrics.get("low_52_week")),
        "vol_ratio": _num(metrics.get("volume_ratio_20")),
        "latest_volume": _num(metrics.get("latest_volume")),
        "volume_sma20": _num(metrics.get("volume_sma20")),
        "latest_date": str(metrics.get("latest_date") or "")[:10] or None,
        "source": "Yahoo Finance + NSE",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _technical_rows_for_batch(batch: list[dict[str, Any]], period: str) -> dict[str, dict[str, Any]]:
    tickers = [stock["ticker"] for stock in batch]
    download = _download_ohlcv(tickers, period)
    rows: dict[str, dict[str, Any]] = {}
    for stock in batch:
        ticker = stock["ticker"]
        try:
            # Today's price is not a close until the session is over.
            frame = _completed_bars(_ticker_frame(download, ticker).dropna())
            if len(frame) < 2:
                print(f"[Snapshot] skipped {ticker}: {len(frame)} days of prices")
                continue
            metrics = _technical_metrics(frame, 5)
            metrics.update({name: None for name, like in _DAYS_NEEDED.items() if len(frame) < CLOSES_NEEDED[like]})
            metrics.update({name: None for name, span in _LOOKS_BACK.items() if move_over(frame["date"], frame["close"], span) is None})
            latest = frame.iloc[-1]
            prev = frame.iloc[-2] if len(frame) >= 2 else None
            today_open = _num(latest.get("Open") if "Open" in latest else latest.get("open"))
            prev_close = _num(prev.get("Close") if prev is not None and "Close" in prev else prev.get("close") if prev is not None else None)
            high = pd.to_numeric(frame["High"] if "High" in frame.columns else frame["high"], errors="coerce")
            low = pd.to_numeric(frame["Low"] if "Low" in frame.columns else frame["low"], errors="coerce")
            close = pd.to_numeric(frame["Close"] if "Close" in frame.columns else frame["close"], errors="coerce")
            volume = pd.to_numeric(frame["Volume"] if "Volume" in frame.columns else frame["volume"], errors="coerce")
            typical = (high + low + close) / 3
            vol_sum = volume.rolling(10, min_periods=2).sum()
            vwap10 = ((typical * volume).rolling(10, min_periods=2).sum() / vol_sum).iloc[-1]
            metrics.update(
                {
                    "today_open": today_open,
                    "gap_pct": round(((today_open - prev_close) / prev_close) * 100, 4) if today_open is not None and prev_close else None,
                    "vwap10": _num(vwap10),
                }
            )
            rows[ticker] = metrics
        except Exception as exc:
            print(f"[Snapshot] technicals failed for {ticker}: {exc}")
    return rows


def build_price_records(
    stocks: list[dict[str, Any]],
    stored: dict[str, dict[str, Any]],
    *,
    period: str = DEFAULT_PERIOD,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> list[dict[str, Any]]:
    """The price columns of every share, but never older prices than the table already has."""
    records: list[dict[str, Any]] = []
    total = len(stocks)
    for start in range(0, total, batch_size):
        batch = stocks[start:start + batch_size]
        print(f"[Snapshot] OHLCV batch {start + 1}-{start + len(batch)} of {total}")
        technicals = _technical_rows_for_batch(batch, period)
        for stock in batch:
            ticker = stock["ticker"]
            if ticker not in technicals:
                continue
            row = stored.get(ticker) or {}
            record = _price_record(stock, technicals[ticker], row)
            if str(record["latest_date"] or "") >= str(row.get("latest_date") or "")[:10]:
                records.append(record)
    return records


def refresh_company_figures(
    stocks: list[dict[str, Any]],
    stored: dict[str, dict[str, Any]],
    *,
    workers: int = DEFAULT_FUNDAMENTAL_WORKERS,
) -> int:
    """Store what Yahoo says of each company: P/E, market value, margins, debt, sector.

    A share that Yahoo refuses keeps the figures it has. They used to be emptied: on
    24 Dec 2026 a quarter of the table had no P/E, sector or market value that way.
    """
    waiting = deque((stock, 1) for stock in stocks)
    stop = time.time() + COMPANY_MINUTES * 60
    written = refusals = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        while waiting and time.time() < stop:
            group = [waiting.popleft() for _ in range(min(COMPANY_GROUP, len(waiting)))]
            answers = list(pool.map(_fundamentals_for, [stock for stock, _ in group]))
            records, refused = [], 0
            for (stock, tries), answer in zip(group, answers):
                if answer.get("source") == "unavailable":
                    refused += 1
                    if tries < COMPANY_TRIES:
                        waiting.append((stock, tries + 1))
                elif record := _company_record(stock, answer, stored[stock["ticker"]]):
                    records.append(record)
            if records:
                written += upsert_snapshot_rows(records)
            refusals += refused
            if waiting and refused > len(group) / 2:
                print(f"[Snapshot] company figures: {written} stored, {len(waiting)} to go; Yahoo refuses, waiting a minute")
                time.sleep(COMPANY_PAUSE_SECONDS)
    print(f"[Snapshot] company figures stored for {written} of {len(stocks)} shares; Yahoo refused {refusals} times")
    return written


def _yahoo_share(tickers: list[str], session: date) -> float:
    """The part of these shares whose close of this session Yahoo has right now."""
    _download_cache.clear()
    download = _download_ohlcv(tickers, "5d")
    frames = [_ticker_frame(download, ticker) for ticker in tickers]
    return sum(not frame.empty and frame["date"].iloc[-1].date() >= session for frame in frames) / len(tickers)


def _wait_for_closes(stocks: list[dict[str, Any]], session: date, now: datetime) -> None:
    """Return once Yahoo has the session's closing prices; raise if they don't come.

    They are there by 16:00 IST, but from midnight to about 07:30 Yahoo leaves the
    newest close empty again. A build at that hour would put every share back a
    day, and waiting half an hour would not help.
    """
    sample = [stock["ticker"] for stock in stocks[:: max(1, len(stocks) // 100)]]
    tries = CLOSE_TRIES if now.date() == session else 1
    for attempt in range(1, tries + 1):
        share = _yahoo_share(sample, session)
        print(f"[Snapshot] Yahoo has the closes of {session} for {share:.0%} of {len(sample)} sampled shares")
        if share >= FULL_SESSION_SHARE:
            return
        if attempt < tries:
            time.sleep(CLOSE_WAIT_SECONDS)
    raise ClosesMissing(f"Yahoo doesn't have the closing prices of {session}, or the exchange was closed that day.")


def _is_built(row: dict[str, Any] | None, session: date) -> bool:
    """True once this script has worked the row out, not only the evening's quick refresh."""
    return row is not None and has_close_of(row, session) and row.get("source") != CLOSING_SOURCE


def _packs_due(session: date) -> bool:
    """Whether the prices packed for scans stop before this session."""
    try:
        return (scan_prices.packed_to() or date.min) < session
    except Exception as exc:  # noqa: BLE001 - the table does not depend on them
        print(f"[Snapshot] the prices for scans could not be read: {exc}")
        return False


def _pack_for_scans(stocks: list[dict[str, Any]], stored: dict[str, dict[str, Any]], *, force: bool) -> None:
    def market_value(stock: dict[str, Any]) -> float:
        return float((stored.get(stock["ticker"]) or {}).get("market_cap") or 0)

    largest = sorted((stock for stock in stocks if market_value(stock)), key=market_value, reverse=True)[: scan_prices.SHARES]
    try:
        packed = scan_prices.pack([stock["ticker"] for stock in largest], newer_than=None if force else scan_prices.packed_to())
        print(f"[Snapshot] prices for scans: {packed or 'Yahoo has nothing newer'}")
    except Exception as exc:  # noqa: BLE001 - yesterday's files still serve
        print(f"[Snapshot] prices for scans left as they are: {exc}")


def run_snapshot_build(
    *,
    limit: int | None = None,
    tickers: list[str] | None = None,
    period: str = DEFAULT_PERIOD,
    batch_size: int = DEFAULT_BATCH_SIZE,
    fundamental_workers: int = DEFAULT_FUNDAMENTAL_WORKERS,
    dry_run: bool = False,
    force: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    started = time.time()
    now = now or datetime.now(IST)
    session = last_closed_session(now)
    whole_table = limit is None and not tickers
    stocks = load_frontend_stock_universe(REPO_ROOT, exchange="NSE")
    if tickers:
        wanted = {ticker.upper() for ticker in tickers}
        wanted |= {f"{ticker.upper()}.NS" for ticker in tickers if "." not in ticker}
        stocks = [stock for stock in stocks if stock["ticker"].upper() in wanted or stock["symbol"].upper() in wanted]
    if limit is not None:
        stocks = stocks[:limit]

    stored = {str(row["ticker"]): row for row in read_stored()}
    if whole_table:
        stocks = listed_companies.known(stocks, stored, session)
    built = sum(_is_built(stored.get(stock["ticker"]), session) for stock in stocks)
    empty = {ticker for ticker, row in stored.items() if not _has_figures(row)}.intersection(stock["ticker"] for stock in stocks)
    print(
        f"[Snapshot] last closed session: {session:%A} {session}. Of {len(stocks)} shares, {built} are built for it "
        f"and {len(empty)} have no company figures."
    )
    prices_due = force or not whole_table or built < FULL_SESSION_SHARE * len(stocks)
    packs_due = whole_table and (force or _packs_due(session))
    if not (prices_due or packs_due) and len(empty) < MANY_WITHOUT_FIGURES:
        print("[Snapshot] nothing to do (--force builds it again)")
        return {"requested": 0, "written": 0, "up_to_date": True}

    written, missing = 0, None
    if prices_due:
        try:
            if whole_table:
                _wait_for_closes(stocks, session, now)
                stocks = listed_companies.as_listed_now(stocks)
            records = build_price_records(stocks, stored, period=period, batch_size=batch_size)
            # Some of the new companies have no prices yet, which says nothing about the closes.
            expected = {stock["ticker"] for stock in stocks if stock["ticker"] in stored} or {stock["ticker"] for stock in stocks}
            current = sum(has_close_of(record, session) for record in records if record["ticker"] in expected)
            print(f"[Snapshot] {current} of {len(expected)} have the closing price of {session}, and {len(records)} of {len(stocks)} have prices")
            if whole_table and current < FULL_SESSION_SHARE * len(expected):
                raise ClosesMissing(f"Yahoo gave the closing price of {session} for only {current} of {len(expected)} shares.")
            if not dry_run:
                written = upsert_snapshot_rows(records)
            stored.update({record["ticker"]: {**stored.get(record["ticker"], {}), **record} for record in records})
            print(f"[Snapshot] prices: {len(records)} rows {'ready' if dry_run else 'stored'} after {time.time() - started:.0f}s")
        except ClosesMissing as exc:
            missing = exc
            print(f"[Snapshot] prices left as they are: {exc}")

    if packs_due and not dry_run:
        _pack_for_scans(stocks, stored, force=force)

    # Shares without figures first; the others in a new order each day, in case time runs out.
    due = [stock for stock in stocks if stock["ticker"] in stored and (prices_due or stock["ticker"] in empty)]
    random.Random(session.toordinal()).shuffle(due)
    due.sort(key=lambda stock: _has_figures(stored[stock["ticker"]]))
    if dry_run:
        print(f"[Snapshot] dry run: company figures of {len(due)} shares would be asked for; nothing was written")
        return {"requested": len(stocks), "written": 0, "company_figures": 0, "dry_run": True}
    figures = refresh_company_figures(due, stored, workers=fundamental_workers)
    if written or figures:
        tell_site()
    if missing and share_with_close_of(session) < FULL_SESSION_SHARE:
        raise missing
    return {"requested": len(stocks), "written": written, "company_figures": figures, "elapsed_seconds": round(time.time() - started, 2)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Supabase stock_snapshot rows.")
    parser.add_argument("--limit", type=int, default=None, help="Limit stocks for smoke tests.")
    parser.add_argument("--tickers", default="", help="Comma-separated ticker/symbol allowlist.")
    parser.add_argument("--period", default=DEFAULT_PERIOD)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--fundamental-workers", type=int, default=DEFAULT_FUNDAMENTAL_WORKERS)
    parser.add_argument("--dry-run", action="store_true", help="Say what is to do and work out the prices, but write nothing.")
    parser.add_argument("--force", action="store_true", help="Build even if the table already holds the last session.")
    args = parser.parse_args()
    tickers = [item.strip() for item in args.tickers.split(",") if item.strip()] or None
    try:
        run_snapshot_build(
            limit=args.limit,
            tickers=tickers,
            period=args.period,
            batch_size=args.batch_size,
            fundamental_workers=args.fundamental_workers,
            dry_run=args.dry_run,
            force=args.force,
        )
    except ClosesMissing as exc:
        # The table is still on an older day: the workflow must not go on to the alerts.
        sys.exit(f"[Snapshot] the table has no closes of the last session: {exc}")


if __name__ == "__main__":
    main()
