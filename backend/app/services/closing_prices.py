"""The Stocks table at the day's close, minutes after the session.

The full table (`stock_snapshot`) is built by a GitHub job, which GitHub starts five to
nine hours late, so all evening the Stocks page showed the day before. This moves every
row on to the session that just closed, from one light Yahoo call per 20 shares: two
years of closes, and the day's range and volume. The call needs no cookie, so it also
works from the web server, where Yahoo refuses the richer ones.

Prices, moves, averages and RSI come out as the full build makes them. That build carries
a demerger back through the older closes and this one takes them as they were, so a stored
figure is not replaced: it is moved by as much as the same figure of these closes has moved
since its day. Company figures that hang on the price (P/E, market value, yield) move
with it. The opening price is not in the call, so the gap stays empty until the build.
"""
from __future__ import annotations

import os
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Any

import requests

from app.services import stock_snapshot_service as table
from app.services.data_service import YAHOO_HEADERS
from app.services.email_theme import SITE_URL
from app.services.spans import SPANS, start_of

ENABLED = os.getenv("CLOSING_PRICES_ENABLED", "true").strip().lower() not in {"0", "false", "no"}
# Yahoo is 15 minutes behind the exchange, and the closing price is an average of the last half hour.
_READY_MINUTE = 16 * 60 + 10
_RETRY_SECONDS = 600
# Yahoo has the close of a few shares only hours later: they are looked for again.
_NEXT_LOOK_SECONDS = 4 * 3600
_PER_CALL = 20  # the most Yahoo answers at once
_CALLS_AT_ONCE = 3
# A day's move past this is a demerger, bonus or split. Telling how much of it is the
# market takes the opening price, so the row waits for the full build.
_MAX_MOVE = 0.25

_LEVELS = ("sma20", "sma50", "sma200", "ema20")
_RETURNS = {span.column: name for name, span in SPANS.items() if name != "day"}
# The closes a figure needs before it means something: a company listed last month has no 50-day average.
CLOSES_NEEDED = {"sma20": 20, "ema20": 20, "sma50": 50, "sma200": 200, "rsi14": 15}
_WITH_PRICE = ("trailing_pe", "forward_pe", "price_to_book", "market_cap", "market_cap_cr")
_COLUMNS = ",".join((
    "ticker", "symbol", "price", "latest_date", "rsi14", "atr14", "vwap10", "high_52w", "low_52w", "volume_sma20",
    "dividend_yield", "enterprise_value", "total_debt", "total_cash", *_LEVELS, *_RETURNS, *_WITH_PRICE,
))


def _figures(days: list[int], closes: list[float], seen: int) -> tuple[dict[str, float], dict[str, float]]:
    """Averages, RSI and returns, worked out as screener_service does: after the first
    `seen` closes (what the stored row was made from), and after all of them. Without
    those that so few closes cannot give. The days are ordinals."""
    old: dict[str, float] = {}
    new: dict[str, float] = {}
    for out, count in ((old, seen), (new, len(closes))):
        for name, sessions in (("sma20", 20), ("sma50", 50), ("sma200", 200)):
            if count >= CLOSES_NEEDED[name]:
                out[name] = sum(closes[count - sessions:count]) / sessions
        for name, span in _RETURNS.items():
            if known := bisect_right(days, start_of(span, date.fromordinal(days[count - 1])).toordinal()):
                out[name] = closes[count - 1] / closes[known - 1]

    # Running averages soon forget where they began: 150 closes back no longer counts.
    first = max(0, seen - 150)
    average, gain, loss = closes[first], None, None
    for i in range(first + 1, len(closes)):
        close, move = closes[i], closes[i] - closes[i - 1]
        up, down = (move, 0.0) if move > 0 else (0.0, -move)
        average += (close - average) * 2 / 21
        gain = up if gain is None else gain + (up - gain) / 14
        loss = down if loss is None else loss + (down - loss) / 14
        if i == seen - 1 or i == len(closes) - 1:
            out = new if i == len(closes) - 1 else old
            if i + 1 >= CLOSES_NEEDED["ema20"]:
                out["ema20"] = average
            if loss and i + 1 >= CLOSES_NEEDED["rsi14"]:
                out["rsi14"] = 100 - 100 / (1 + gain / loss)
    return old, new


_EPOCH = date(1970, 1, 1).toordinal()


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def moved_row(row: dict[str, Any], answer: dict[str, Any], day: date) -> dict[str, Any] | None:
    """A stored row on this session's close. None if the share did not trade that day, or
    its price jumped by more than trading can explain."""
    response = (answer.get("response") or [{}])[0]
    meta = response.get("meta") or {}
    price, traded, zone = meta.get("regularMarketPrice"), meta.get("regularMarketTime"), meta.get("gmtoffset") or 0
    today, made = day.toordinal(), date.fromisoformat(str(row.get("latest_date"))[:10]).toordinal()

    def on(stamp: float) -> int:  # the exchange's own date
        return _EPOCH + int(stamp + zone) // 86400

    quote = ((response.get("indicators") or {}).get("quote") or [{}])[0]
    bars = [(on(stamp), close) for stamp, close in zip(response.get("timestamp") or [], quote.get("close") or []) if close]
    if not traded or on(traded) != today:
        # For one share in 150 the header is stuck on an old trade; the closes go on.
        meta, price = {}, next((close for when, close in bars if when == today), None)
    if not price or not row.get("price"):
        return None
    past = [(when, close) for when, close in bars if when < today]
    seen = sum(when <= made for when, _ in past)  # the closes the stored figures were made from
    closes = [close for _, close in past] + [price]
    if seen < 2 or any(abs(close / before - 1) > _MAX_MOVE for before, close in zip(closes[seen - 1:], closes[seen:])):
        return None

    # A split or bonus since then: Yahoo has already carried it back through its closes.
    scale = closes[seen - 1] / row["price"]
    if abs(scale - 1) < 0.005:
        scale = 1.0
    old, new = _figures([*(when for when, _ in past), today], closes, seen)
    factor = price / (row["price"] * scale)

    out: dict[str, Any] = {
        "ticker": row["ticker"],
        "symbol": row["symbol"],
        "price": _round(price),
        "previous_close": _round(closes[-2]),
        "change_pct": _round((price / closes[-2] - 1) * 100),
        "today_open": None,
        "gap_pct": None,
    }
    for name in _LEVELS:
        stored, now = row.get(name), new.get(name)
        if stored is not None:
            now = stored * scale * (now / old[name] if now and name in old else 1)
        out[name] = _round(now)
    for name in _RETURNS:
        stored, now = row.get(name), new.get(name)
        if stored is not None:
            now = (1 + stored / 100) * (now / old[name] if now and name in old else 1)
        out[name] = None if now is None else _round((now - 1) * 100)
    stored_rsi, rsi = row.get("rsi14"), new.get("rsi14")
    if stored_rsi is not None and rsi is not None and "rsi14" in old:
        rsi = min(100.0, max(0.0, stored_rsi + rsi - old["rsi14"]))
    out["rsi14"] = _round(stored_rsi if rsi is None else rsi)
    for name in ("atr14", "vwap10"):
        out[name] = _round(None if row.get(name) is None else row[name] * scale)
    out["high_52w"] = _round(max((row.get("high_52w") or 0) * scale, meta.get("regularMarketDayHigh") or 0, price))
    lows = (row.get("low_52w") and row["low_52w"] * scale, meta.get("regularMarketDayLow"), price)
    out["low_52w"] = _round(min(low for low in lows if low))

    volume, usual = meta.get("regularMarketVolume"), row.get("volume_sma20")
    if volume is not None and usual is not None:
        usual = (usual / scale * 19 + volume) / 20  # the day that leaves the average is not known
    out["latest_volume"], out["volume_sma20"] = volume, _round(usual)
    out["vol_ratio"] = _round(volume / usual) if volume is not None and usual else None

    for name in _WITH_PRICE:
        out[name] = _round(None if row.get(name) is None else row[name] * factor)
    out["dividend_yield"] = _round(None if row.get("dividend_yield") is None else row["dividend_yield"] / factor)
    value, whole = row.get("market_cap"), row.get("enterprise_value")
    if value is None and whole is not None and row.get("total_debt") is not None and row.get("total_cash") is not None:
        value = whole - row["total_debt"] + row["total_cash"]
    out["enterprise_value"] = _round(whole + value * (factor - 1) if whole is not None and value is not None else whole)

    out["latest_date"] = day.isoformat()
    out["source"] = table.CLOSING_SOURCE
    out["updated_at"] = datetime.now(timezone.utc).isoformat()
    return out


def _ask(tickers: list[str]) -> list[dict[str, Any]] | None:
    """Yahoo's answers for up to 20 shares, or None if it gave none."""
    params = {"symbols": ",".join(tickers), "range": "2y", "interval": "1d"}
    error: Exception | None = None
    for host in ("query1", "query2"):
        try:
            response = requests.get(f"https://{host}.finance.yahoo.com/v7/finance/spark", params=params, headers=YAHOO_HEADERS, timeout=20)
            response.raise_for_status()
            return (response.json().get("spark") or {}).get("result") or []
        except Exception as exc:  # noqa: BLE001 - the other host, then a later try
            error = exc
    print(f"[ClosingPrices] Yahoo did not answer for {tickers[0]} and {len(tickers) - 1} more: {error}")
    return None


def refresh(day: date) -> dict[str, Any]:
    """Move every row that is behind this session on to its close. Safe to repeat.

    Only rows of that very session are written. A table saved after the close counts as
    proof of the newest session (data_service._published_session), so saving older rows
    then would tell the evening forecasts that the market had been shut.
    """
    behind = table.read_stored(_COLUMNS, before=day)
    groups = [behind[i:i + _PER_CALL] for i in range(0, len(behind), _PER_CALL)]

    def move(group: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
        answers = _ask([row["ticker"] for row in group])
        if answers is None:
            return None
        by_ticker = {answer.get("symbol"): answer for answer in answers}
        moved = []
        for row in group:
            try:
                if new := moved_row(row, by_ticker.get(row["ticker"]) or {}, day):
                    moved.append(new)
            except (ArithmeticError, TypeError, ValueError) as exc:  # one odd answer must not cost the other rows
                print(f"[ClosingPrices] {row['ticker']} left as it was: {exc}")
        return moved

    with ThreadPoolExecutor(max_workers=_CALLS_AT_ONCE) as pool:
        answers = list(pool.map(move, groups))
    rows = [row for answer in answers for row in answer or []]
    if len(behind) > 200 and len(rows) < len(behind) / 2:
        raise RuntimeError(f"Yahoo has the close of {day} for only {len(rows)} of {len(behind)} shares so far")
    written = table.upsert_snapshot_rows(rows) if rows else 0
    if written:
        tell_site()
    return {"day": day.isoformat(), "behind": len(behind), "written": written, "failed_calls": sum(answer is None for answer in answers)}


def tell_site() -> None:
    """Ask the website to read the table again now instead of at its next half hour."""
    try:
        # The second call has it make the new copy, so that no visitor waits for that.
        for path in ("/api/market/refresh", "/api/market"):
            requests.get(f"{SITE_URL}{path}", timeout=30).raise_for_status()
    except Exception as exc:  # noqa: BLE001 - the pages catch up by themselves
        print(f"[ClosingPrices] the website was not told: {exc}")


_done_for: date | None = None
_next_try = 0.0


def refresh_if_due(now: datetime, day: date) -> dict[str, Any] | None:
    """The evening job's step, soon after each session: tried again every ten minutes while
    Yahoo does not answer, and after that every four hours for the few shares still behind."""
    global _done_for, _next_try
    if not ENABLED or not table.snapshot_available():
        return None
    if now.date() == day and now.hour * 60 + now.minute < _READY_MINUTE:
        return None
    if time.time() < _next_try and (_done_for is None or _done_for == day):
        return None
    _done_for, _next_try = None, time.time() + _RETRY_SECONDS
    try:
        result = refresh(day)
    except Exception as exc:  # noqa: BLE001 - never let this break the evening's other work
        print(f"[ClosingPrices] not done yet: {exc}")
        return None
    if not result["failed_calls"]:
        _done_for, _next_try = day, time.time() + _NEXT_LOOK_SECONDS
    print(f"[ClosingPrices] {result}")
    return result
