"""NSE trading calendar: weekends and exchange holidays (equity segment).

Every date the engine forecasts for, and every date range the app shows, comes
from here. frontend/lib/market-calendar.ts carries the same list; a backend
test checks the two match.

Add a year when NSE publishes its circular (usually in December), or set
INDIA_MARKET_HOLIDAYS=YYYY-MM-DD,YYYY-MM-DD on the server to add dates without
a deploy. Special sessions such as Diwali Muhurat trading on a weekend are not
regular sessions and are ignored here; list them in WEEKEND_SESSIONS in
app/services/price_rescaling.py.
"""
from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
# The market closes at 15:30 IST; Yahoo's closing prices are final by four.
CLOSE_IS_FINAL = time(16, 0)

NSE_HOLIDAYS: dict[str, str] = {
    # 2026, NSE equity segment (weekday closures only)
    "2026-01-15": "the municipal elections in Maharashtra",
    "2026-01-26": "Republic Day",
    "2026-03-03": "Holi",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-28": "Bakri Id",
    "2026-06-26": "Muharram",
    "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-10": "Diwali Balipratipada",
    "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev",
    "2026-12-25": "Christmas",
    # 2027, NSE equity segment (weekday closures only), from NSE circular
    # NSE/CMTR/78111 of 22 Dec 2026, checked against BSE notice 20261222-8.
    # 29 Oct has only a Muhurat session, so it counts as closed.
    "2027-01-26": "Republic Day",
    "2027-03-10": "Id-Ul-Fitr",
    "2027-03-22": "Holi",
    "2027-03-26": "Good Friday",
    "2027-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2027-04-15": "Shri Ram Navami",
    "2027-04-19": "Shri Mahavir Jayanti",
    "2027-05-17": "Bakri Id",
    "2027-06-16": "Muharram",
    "2027-10-29": "Diwali Laxmi Pujan",
}


def holidays() -> set[str]:
    extra = {d.strip() for d in os.getenv("INDIA_MARKET_HOLIDAYS", "").split(",") if d.strip()}
    return set(NSE_HOLIDAYS) | extra


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in holidays()


def next_trading_day(day: date) -> date:
    current = day + timedelta(days=1)
    while not is_trading_day(current):
        current += timedelta(days=1)
    return current


def previous_trading_day(day: date) -> date:
    current = day - timedelta(days=1)
    while not is_trading_day(current):
        current -= timedelta(days=1)
    return current


def last_closed_session(now: datetime | None = None) -> date:
    """The newest trading day whose closing prices are final."""
    now = (now or datetime.now(IST)).astimezone(IST)
    today = now.date()
    if is_trading_day(today) and now.time() >= CLOSE_IS_FINAL:
        return today
    return previous_trading_day(today)


def session_after(start: date, sessions: int) -> date:
    """The date of the `sessions`-th trading session counting `start` as the first."""
    day = start if is_trading_day(start) else next_trading_day(start)
    for _ in range(max(0, sessions - 1)):
        day = next_trading_day(day)
    return day
