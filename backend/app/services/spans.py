"""How far back "the past month" goes: to the last close on or before the same date of the month before, as brokers and
the exchange count it. The table used to go back 252 sessions for a year, which on NSE is a year and twelve days."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from datetime import date
from functools import lru_cache
from typing import Any, NamedTuple

import pandas as pd


class Span(NamedTuple):
    back: pd.DateOffset | None  # None: to the close before.
    column: str  # Of the nightly table.
    words: str


SPANS = {
    "day": Span(None, "change_pct", ""),
    "week": Span(pd.DateOffset(days=7), "ret_1w", "over the past week"),
    "month": Span(pd.DateOffset(months=1), "ret_1m", "over the past month"),
    "quarter": Span(pd.DateOffset(months=3), "ret_3m", "over the past three months"),
    "half": Span(pd.DateOffset(months=6), "ret_6m", "over the past six months"),
    "year": Span(pd.DateOffset(years=1), "ret_1y", "over the past year"),
}


def _iso(day: Any) -> str:
    return str(day)[:10]


@lru_cache(maxsize=512)
def _start(span: str, day: str) -> date:
    return (pd.Timestamp(day) - SPANS[span].back).date()


def start_of(span: str, day: Any) -> date:
    """The date that a span ending on this day goes back to."""
    return _start(span, _iso(day))


def move_over(days: Iterable[Any], closes: Iterable[float], span: str) -> float | None:
    """How far the last of these closes is from where the span began, in percent. The days are dates, time stamps or
    ISO strings, oldest first. None where the closes do not go back that far."""
    days, closes = list(days), list(closes)
    if len(closes) < 2:
        return None
    known = len(closes) - 1 if span == "day" else bisect_right(days, start_of(span, days[-1]).isoformat(), key=_iso)
    return (float(closes[-1]) / float(closes[known - 1]) - 1) * 100 if known else None


def year_from(days: Iterable[Any]) -> int:
    """Where the past 52 weeks begin among these days. The exchange counts the same date of last year in."""
    days = list(days)
    return bisect_left(days, start_of("year", days[-1]).isoformat(), key=_iso) if days else 0
