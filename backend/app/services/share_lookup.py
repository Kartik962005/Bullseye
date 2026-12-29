"""One share's price on a day, its indicators, and what an earlier purchase is worth now.

All of it is read from the share's own prices and said in exact words. A language
model that was given these numbers once multiplied them wrong."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any, NamedTuple

import pandas as pd
import ta

from app.services.daily_signal_engine import market_calendar
from app.services.data_service import get_rescaled_history


# ── Prices and numbers ───────────────────────────────────────────────────────
def number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def rounded(value: Any, digits: int = 2) -> float | None:
    result = number(value)
    return None if result is None else round(result, digits)


def money(value: Any, ticker: str = ".NS", digits: int = 2) -> str:
    """₹1,24,500.00 for an Indian share, $124,500.00 for an American one, and 24,500.00 for an index."""
    amount, index = number(value), ticker.startswith("^")
    if amount is None:
        return "–"
    if not index and not ticker.upper().endswith((".NS", ".BO")):
        return f"${amount:,.{digits}f}"
    whole, dot, part = f"{abs(amount):.{digits}f}".partition(".")
    return f"{'-' if amount < 0 else ''}{'' if index else '₹'}{re.sub(r'(?<=[0-9])(?=(?:[0-9]{2})*[0-9]{3}$)', ',', whole)}{dot}{part}"


def long_day(day: Any) -> str:
    when = pd.to_datetime(day, errors="coerce")
    return str(day) if pd.isna(when) else f"{when.day} {when:%B %Y}"


def spans_meant(question: str) -> tuple[str, str, str]:
    text = question.lower()
    if re.search(r"\byears?\b|\byearly\b|\bannual|\b(?:12|twelve) months\b|\bytd\b", text):
        return "month", "half", "year"
    return ("month", "quarter", "half") if re.search(r"\bquarter|\bhalf[- ]year\b|\b(?:3|three|6|six) months\b", text) else ("day", "week", "month")


def this_year(question: str) -> date | None:
    """The day that "this year" is counted from: the last one of the year before."""
    return date(today().year - 1, 12, 31) if re.search(r"\bthis year\b|\bytd\b|\byear[- ]to[- ]date\b", question, re.IGNORECASE) else None


def moves_said(moves: list[tuple[float | None, str]]) -> str:
    """ "fell 0.4% on 24 December, 1.5% over the past week and rose 16.3% over the past month"."""
    said, verb = [], ""
    for move, when in moves:
        if move is None:
            continue
        now = "did not move" if abs(move) < 0.05 else "rose" if move > 0 else "fell"
        size = "" if now == "did not move" else f"{abs(move):.1f}% "
        said.append(f"{'' if now == verb and size else f'{now} '}{size}{when}")
        verb = now
    return said[0] if len(said) == 1 else f"{', '.join(said[:-1])} and {said[-1]}" if said else "has no earlier prices"


# Yahoo's sectors as people call them, as in frontend/lib/server/share.ts.
SECTOR_WORDS = {
    "Technology": "technology", "Financial Services": "financial", "Healthcare": "healthcare", "Consumer Cyclical": "consumer", "Consumer Defensive": "everyday-goods",
    "Basic Materials": "materials", "Industrials": "industrial", "Energy": "energy", "Utilities": "power and utility", "Real Estate": "property", "Communication Services": "telecom and media",
}


def prepared(prices: pd.DataFrame) -> pd.DataFrame:
    frame = prices.copy()
    frame.columns = [str(column).lower() for column in frame.columns]
    if "date" not in frame.columns:
        frame = frame.reset_index().rename(columns={frame.columns[0]: "date"})
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    for column in ("open", "high", "low", "close", "volume"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["date", "open", "high", "low", "close"]).sort_values("date").reset_index(drop=True)
    frame["day"] = frame["date"].dt.strftime("%Y-%m-%d")
    return frame


def with_indicators(prices: pd.DataFrame) -> pd.DataFrame:
    frame = prices.copy()
    close, high, low = frame["close"], frame["high"], frame["low"]
    for days in (20, 50, 200):
        frame[f"SMA_{days}"] = close.rolling(days).mean()
    frame["RSI_14"] = ta.momentum.rsi(close, window=14)
    frame["MACD"] = ta.trend.macd(close)
    frame["MACD_signal"] = ta.trend.macd_signal(close)
    frame["ATR_14"] = ta.volatility.average_true_range(high, low, close, window=14)
    frame["VOL_SMA_20"] = frame["volume"].fillna(0).rolling(20).mean()
    return frame


def rsi_reading(rsi: float | None) -> str:
    return "Unavailable" if rsi is None else "Overbought" if rsi >= 70 else "Oversold" if rsi <= 30 else "Neutral"


# ── Which day a question means ───────────────────────────────────────────────
_MONTHS = {name: i + 1 for i, name in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"))}
_MONTHS |= {name[:3]: month for name, month in _MONTHS.items()} | {"sept": 9}
MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_COUNTS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "fifteen": 15, "twenty": 20,
}  # fmt: skip
_COUNT = rf"(?:\d{{1,4}}|{'|'.join(_COUNTS)})"
_UNIT = r"(?P<unit>day|session|week|month|year|yr|decade)s?"
_DAYS = (
    re.compile(rf"\b(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<month>{MONTH})\b,?(?:\s+(?P<year>\d{{4}}))?"),
    re.compile(rf"\b(?P<month>{MONTH})\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\b,?(?:\s+(?P<year>\d{{4}}))?"),
    re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{1,2})-(?P<day>\d{1,2})\b"),
    re.compile(r"\b(?P<day>\d{1,2})[/-](?P<month>\d{1,2})(?:[/-](?P<year>\d{4}|\d{2}))?\b"),
)
_AGO = re.compile(rf"\b(?P<half>half )?(?:(?P<count>{_COUNT})\s+)?{_UNIT}\s+(?:ago|back|earlier)\b")
_THE_LAST = re.compile(rf"\b(?:last|past|previous)\s+(?:(?P<count>{_COUNT})\s+)?{_UNIT}\b")
_IN_A_MONTH = re.compile(rf"\b(?P<month>{MONTH})\s*,?\s*(?:of\s+)?(?P<year>(?:19|20)\d\d)\b")
_THE_LATEST = re.compile(rf"\b(?:since|from|in|during|after|of|last)\s+(?:(?:the\s+)?(?:start|beginning|end)\s+of\s+|early\s+|late\s+)?(?P<month>{MONTH})\b(?!\s*,?\s*\d)")
_IN_A_YEAR = re.compile(r"\b(?P<how>since|in|from|during|early|start of|beginning of|end of|for|of)\s+(?:the\s+)?(?:year\s+)?(?P<year>(?:19|20)\d\d)\b")


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday")
_THIS_WEEK = re.compile(rf"\b(?:(today|yesterday)|(?:on|last|this|past) ({'|'.join(_WEEKDAYS)}))\b")


class When(NamedTuple):
    """The day that a question means, or the first and the last day of the month or the year."""

    first: date
    last: date

    @property
    def whole(self) -> str | None:
        """How a month or a year is called."""
        days = (self.last - self.first).days
        return None if not days else str(self.first.year) if days > 31 else f"{self.first:%B %Y}"


def today() -> date:
    return datetime.now(market_calendar.IST).date()


def when_meant(question: str) -> When | None:
    text, now = question.lower(), today()
    for pattern in _DAYS:
        for found in pattern.finditer(text):
            month, year = found["month"], found["year"]
            try:
                day = date(int(year) + (2000 if len(year) == 2 else 0) if year else now.year, _MONTHS.get(month) or int(month), int(found["day"]))
                day = day if year or day <= now else day.replace(year=day.year - 1)
            except ValueError:
                continue
            return When(day, day)
    ago = _AGO.search(text) or _THE_LAST.search(text)
    if ago:
        named, half = ago["count"], ago.groupdict().get("half")
        count = int(named) if (named or "").isdigit() else _COUNTS.get(named or "", 1)
        unit = {"session": "day", "yr": "year"}.get(ago["unit"], ago["unit"])
        unit, count = ("year", count * 10) if unit == "decade" else (unit, count)
        back = pd.DateOffset(months=6) if half and unit == "year" else pd.DateOffset(**{f"{unit}s": min(count, 60 if unit == "year" else 9999)})
        day = (pd.Timestamp(now) - back).date()
        return When(day, day)
    month = _IN_A_MONTH.search(text) or _THE_LATEST.search(text)
    if month:
        number, year = _MONTHS[month["month"]], month.groupdict().get("year")
        first = pd.Timestamp(int(year) if year else now.year - (number > now.month), number, 1)
        return When(first.date(), (first + pd.offsets.MonthEnd(0)).date())
    year = _IN_A_YEAR.search(text)
    if year:
        first, last = date(int(year["year"]), 1, 1), date(int(year["year"]), 12, 31)
        return When(last, last) if year["how"] == "end of" else When(first, last)
    near = _THIS_WEEK.search(text)
    if near:
        back = (now.weekday() - _WEEKDAYS.index(near[2])) % 7 if near[2] else int(near[1] == "yesterday")
        day = now - timedelta(days=back)
        return When(day, day)
    return None


def counts_back(question: str) -> bool:
    """Whether it says how long ago: "over the last 3 months", and not "on 3 March"."""
    return bool(_AGO.search(question.lower()) or _THE_LAST.search(question.lower()))


# ── What kind of lookup a question is ────────────────────────────────────────
_PRICE = re.compile(r"\b(?:price|open(?:ed|ing)?|clos(?:e|ed|ing)|high(?:est)?|low(?:est)?|ohlc|candle|trad(?:ed|ing) at|cost|quote)\b", re.IGNORECASE)
_YEAR_RANGE = re.compile(r"\b52\s*-?\s*w(?:ee)?k|\byear(?:ly)? (?:high|low)", re.IGNORECASE)
_INDICATOR = re.compile(
    r"\b(?:rsi|[se]ma|macd|bollinger|indicators?|moving averages?|\d+[- ]day averages?|overbought|oversold)\b|"
    r"\b(?:support|resistance)\b.*\b(?:levels?|zones?|and)\b|\b(?:support|resistance)\b\s*/",
    re.IGNORECASE,
)
_A_STRATEGY = re.compile(r"\b(?:back-?test|test|simulate|strategy|strategies)\b", re.IGNORECASE)
_NO_PRICE = re.compile(r"\b(?:why|should|good|right|cheap|expensive|better|per ?cent)\b|%", re.IGNORECASE)
_MOVED = re.compile(r"\b(?:returned|returns?|gain(?:ed)?|ris(?:e|en)|rose|fall(?:en)?|fell|dropped|grown?|grew|lost|moved?|performed|done|do|changed?|gone up|gone down|up|down)\b", re.IGNORECASE)
_SINCE = re.compile(r"\b(?:since|from|ago|back|last|past)\b", re.IGNORECASE)
_BOUGHT = re.compile(r"\b(?:bought|purchased|invested|put|held|buy)\b")
_SUPPOSES = re.compile(r"\b(?:i|we|you|someone|if|had|would|my)\b|^bought\b")
_WANTS_ADVICE = re.compile(r"\b(?:should|why|good|right|wise|better|sell|every|each|per|sip|monthly|will|when)\b")
_SCALE = {"k": 1e3, "thousand": 1e3, "lakh": 1e5, "lac": 1e5, "crore": 1e7, "cr": 1e7, "million": 1e6}
_SUM = re.compile(rf"(?P<sign>₹|\brs\.?|\binr|\$)?\s*(?P<number>\d+(?:\.\d+)?)\s*(?:(?P<scale>{'|'.join(_SCALE)})s?\b)?\s*(?P<word>rupees?|rs|inr|dollars?|bucks)?\b")
_SHARES = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:shares?|stocks?|qty|quantity|units?)\b|\b(?:bought|purchased|held|buy)\s+(\d+(?:\.\d+)?)\b")
_PAID = re.compile(r"(?:\bat|@)\s*(?:₹|rs\.?|inr|\$)?\s*(\d+(?:\.\d+)?)\b(?!\s*(?:%|k\b|lakh|lac|crore|am\b|pm\b|weeks?|days?|months?|years?))")


class Purchase(NamedTuple):
    """An earlier purchase, as far as the question describes it."""

    when: When | None
    shares: float | None
    amount: float | None
    paid: float | None  # For one share.


def purchase_meant(question: str) -> Purchase | None:
    """What "if I had put ₹50,000 into it in January 2022" supposes. None for any other question."""
    text = re.sub(r"(?<=\d),(?=\d)", "", question.lower())
    if not _SUPPOSES.search(text) or _WANTS_ADVICE.search(text) or _A_STRATEGY.search(text):
        return None
    when, paid = when_meant(text), _PAID.search(text)
    text = _PAID.sub(" ", text)
    amount = next((float(found["number"]) * _SCALE.get(found["scale"] or "", 1) for found in _SUM.finditer(text) if found["sign"] or found["scale"] or found["word"]), None)
    bare = re.search(r"\b(?:invest\w*|put)\s+(\d+(?:\.\d+)?)\b(?!\s*shares)", text)
    amount = amount or (float(bare[1]) if bare else None)
    shares = None if amount else _SHARES.search(text)
    if not (when or paid) or not (_BOUGHT.search(text) or amount):
        return None
    if when and when.first >= today():
        return None
    return Purchase(when, float(shares[1] or shares[2]) if shares else None, amount, float(paid[1]) if paid else None)


def _long_way_back(question: str) -> When | None:
    """The time in "how much has it risen since 2021?". The written answers know the last year and two calendar years themselves."""
    when = when_meant(question)
    return when if when and _MOVED.search(question) and not _NO_PRICE.search(question) and (today() - when.first).days > 372 else None


def kind_of(question: str) -> str | None:
    """PRICE, TECHNICAL or ROI for what this module answers, None for everything else."""
    if purchase_meant(question):
        return "ROI"
    if _A_STRATEGY.search(question):
        return None
    when, before = when_meant(question), _long_way_back(question)
    if before:
        return "ROI" if _SINCE.search(question) else "PRICE"
    if when and when.first <= today() and _PRICE.search(question) and not (_YEAR_RANGE.search(question) or _NO_PRICE.search(question)):
        return "PRICE"
    return "TECHNICAL" if _INDICATOR.search(question) else None


# ── The answers ──────────────────────────────────────────────────────────────
# An old price can differ from what a paper printed that day.
_TODAYS_SCALE = " Prices from before a split or a bonus are on today's scale."


def on_todays_scale(ticker: str) -> str:
    return "" if ticker.startswith("^") else _TODAYS_SCALE


def at_the_start(name: str) -> str:
    """ "the Nifty 50" opens a sentence as "The Nifty 50"."""
    return f"T{name[1:]}" if name.startswith("the ") else name


class Found(NamedTuple):
    mode: str
    answer: str
    more: tuple[str, ...] = ()  # Further numbers, for a question that asks what they mean.


def look_up(question: str, ticker: str, name: str | None = None) -> Found:
    kind, when, purchase = kind_of(question), when_meant(question), purchase_meant(question)
    if kind == "ROI" and not purchase:
        purchase = Purchase(when, None, None, None)
    when = when if kind in {"ROI", "PRICE"} else None
    days = min(max(1095, (today() - when.first).days + 40), 9000) if when else 1095
    prices = prepared(get_rescaled_history(ticker, days=days))
    if prices.empty:
        raise ValueError(f"No prices of {ticker}.")
    if purchase:
        return Found("roi", worth_now(ticker, purchase, prices, name))
    if when:
        return Found("historical_price", price_of(ticker, when, prices, name))
    return technical(ticker, prices, name, question)


def _name(ticker: str) -> str:
    return ticker.upper().removesuffix(".NS").removesuffix(".BO")


def sessions_of(prices: pd.DataFrame) -> pd.DataFrame:
    """On some holidays Yahoo repeats the last close as a day of its own, without a single trade."""
    return prices[(prices["high"] > prices["low"]) | (prices["volume"].fillna(0) > 0)]


def _was_closed(day: date, ticker: str) -> bool:
    """Whether the share's exchange had no session that day, as far as we know: weekends, and NSE's holidays from 2026 on."""
    return not market_calendar.is_trading_day(day) if ticker.upper().endswith((".NS", ".BO")) or ticker.startswith("^") else day.weekday() >= 5


def _session_for(ticker: str, name: str, asked: date, sessions: pd.DataFrame) -> tuple[pd.Series, str]:
    """The session of a day or the one before it, and what to say when they differ."""
    day = asked.isoformat()
    until = sessions[sessions["day"] <= day]
    if until.empty:
        first = sessions.iloc[0]
        return first, f"The prices we hold for {name} start on {long_day(first['day'])}."
    row = until.iloc[-1]
    if row["day"] == day:
        return row, ""
    if _was_closed(asked, ticker):
        return row, f"The market {'is' if asked == today() else 'was'} closed on {long_day(day)}."
    if row["day"] == sessions.iloc[-1]["day"]:
        return row, f"There is no close for {long_day(day)} yet."
    return row, f"We have no price of {name} for {long_day(day)}."


def price_of(ticker: str, when: When, prices: pd.DataFrame, name: str | None = None) -> str:
    sessions, name = sessions_of(prices), name or _name(ticker)
    if when.whole:
        within = sessions[(sessions["day"] >= when.first.isoformat()) & (sessions["day"] <= when.last.isoformat())]
        if not within.empty:
            start, end = within.iloc[0], within.iloc[-1]
            before = sessions[sessions["day"] < start["day"]]
            from_price = float(before.iloc[-1]["close"]) if len(before) else float(start["open"])
            change = (float(end["close"]) / from_price - 1) * 100
            moved = f"{'rose' if change >= 0 else 'fell'} {abs(change):.1f}%"
            ends = "is" if when.last > today() else "ended"
            return (
                f"In {when.whole} {name} {moved}{' so far' if ends == 'is' else ''}. It traded between {money(within['low'].min(), ticker)} and "
                f"{money(within['high'].max(), ticker)}, and {ends} at {money(end['close'], ticker)} on {long_day(end['day'])}.{on_todays_scale(ticker)}"
            )
    row, why = _session_for(ticker, name, when.first, sessions)
    day = long_day(row["day"])
    if not why:
        lead = f"On {day}, {name}"
    elif why.startswith("The prices we hold"):
        lead = f"{why} That day it"
    elif why.endswith("yet."):
        lead = f"{why} On the latest session, {day}, {name}"
    else:
        lead = f"{why} On the session before it, {day}, {name}"
    return (
        f"{lead} opened at {money(row['open'], ticker)}, traded between {money(row['low'], ticker)} and "
        f"{money(row['high'], ticker)}, and closed at {money(row['close'], ticker)}.{on_todays_scale(ticker)}"
    )


_THAN_THE_INDEX = re.compile(r"\b(?:beat(?:s|en|ing)?|outperform\w*|underperform\w*|(?:better|worse|more|less) than|versus|vs|against|compar\w+|ahead of|behind)\b", re.IGNORECASE)
_NOT_ITS_PRICE = re.compile(r"\b(?:why|should|will|would|p/?e|valu\w+|expensive|cheap\w*|dear\w*|risk\w*|volatil\w*|beta|safe\w*|dividends?|profits?|sales|correlat\w*|buy|sell|hold)\b", re.IGNORECASE)


def against(question: str, ticker: str, name: str, index: str, called: str) -> str | None:
    """How a share did next to an index over the same days: over the time asked about, else over one year and over five."""
    if not _THAN_THE_INDEX.search(question) or _NOT_ITS_PRICE.search(question):
        return None
    mine, other = (sessions_of(prepared(get_rescaled_history(code, days=1825))) for code in (ticker, index))
    latest = min(mine["day"].iloc[-1], other["day"].iloc[-1])

    def moved(first: str, last: str) -> tuple[float, float] | None:
        """What each made from the close on or before the first day to the one on or before the last."""
        moves = []
        for prices in (mine, other):
            start, end = prices[prices["day"] <= first], prices[prices["day"] <= last]
            if start.empty:
                return None
            moves.append((float(end["close"].iloc[-1]) / float(start["close"].iloc[-1]) - 1) * 100)
        return moves[0], moves[1]

    when, started = when_meant(question), this_year(question)
    if started or when:
        first = started or (when.first - timedelta(days=1) if when.whole else when.first)
        ended = when and when.whole and not started and not re.search(r"\bsince\b|\bfrom\b", question, re.IGNORECASE)  # "In 2024", not "since 2024".
        last = min(when.last.isoformat(), latest) if ended else latest
        spans = [(f"From {long_day(first)} to {long_day(last)}", first.isoformat(), last)]
    else:
        spans = [(f"Over the past {words}", (pd.Timestamp(latest) - pd.DateOffset(years=years)).strftime("%Y-%m-%d"), latest) for words, years in (("year", 1), ("five years", 5))]
    said, ahead = [], []
    for words, first, last in spans:
        moves = moved(first, last)
        if moves:
            said.append(f"{words} {name} {moves_said([(moves[0], '')]).strip()} and {called} {moves_said([(moves[1], '')]).strip()}.")
            ahead.append(moves[0] > moves[1])
    if not said:
        start = mine["day"].iloc[0]
        moves = moved(start, latest)
        if not moves:
            return None
        said, ahead = [f"The prices we hold for {name} start on {long_day(start)}. Since then {name} {moves_said([(moves[0], '')]).strip()} and {called} {moves_said([(moves[1], '')]).strip()}."], [moves[0] > moves[1]]
    if len(set(ahead)) > 1:
        verdict = f"So {name} did better than {called} over one year and worse over five." if ahead[0] else f"So {name} did worse than {called} over one year and better over five."
    else:
        verdict = f"So {name} did {'better' if ahead[0] else 'worse'} than {called}{' both times' if len(ahead) > 1 else ''}."
    return f"{' '.join(said)} {verdict} Dividends are not counted."


def worth_now(ticker: str, bought: Purchase, prices: pd.DataFrame, name: str | None = None) -> str:
    sessions, name = sessions_of(prices), name or _name(ticker)
    last, why, day, rupees = sessions.iloc[-1], "", "", ".NS" if ticker.startswith("^") else ticker
    price = bought.paid
    if bought.when:
        later = sessions[sessions["day"] >= bought.when.first.isoformat()]
        if bought.when.whole and not later.empty and later.iloc[0]["day"] <= bought.when.last.isoformat():
            row = later.iloc[0]
        else:
            row, why = _session_for(ticker, name, bought.when.first, sessions)
        day, price = f" on {long_day(row['day'])}", price or float(row["close"])
        why = f"{why} " if why else ""
    now, close = float(last["close"]), f"the close of {money(last['close'], ticker)} on {long_day(last['day'])}"
    shares = bought.shares or (bought.amount / price if bought.amount else 1.0)
    change, up = (now - price) * shares, now >= price
    if bought.paid and not bought.when and not bought.amount and not bought.shares:
        shares, bought = 1.0, bought._replace(shares=1.0)
    if bought.amount:
        said = f"{money(bought.amount, rupees, 0)} put into {name} at {money(price, ticker)}{'' if ticker.startswith('^') else ' a share'}{day} would be worth {money(now * shares, rupees, 0)} at {close}."
    elif bought.shares and not ticker.startswith("^"):
        one = shares == 1
        said = (
            f"{shares:g} {'share' if one else 'shares'} of {name} bought at {money(price, ticker)}{'' if one else ' each'}{day} cost {money(price * shares, ticker, 0 if shares > 1 else 2)} "
            f"and {'is' if one else 'are'} worth {money(now * shares, ticker, 0 if shares > 1 else 2)} at {close}."
        )
    else:
        return (
            f"{why}{at_the_start(name)} closed at {money(price, ticker)}{day} and at {money(now, ticker)} on {long_day(last['day'])}. "
            f"That is {'a rise' if up else 'a fall'} of {abs(now / price - 1) * 100:.1f}%, before any dividends.{on_todays_scale(ticker)}"
        )
    scale = " That holds if there was no split or bonus since you bought." if bought.paid else on_todays_scale(ticker)
    return (
        f"{why}{said} That is a {'profit' if up else 'loss'} of {money(abs(change), rupees, 0 if abs(change) >= 1000 else 2)} "
        f"({(now / price - 1) * 100:+.1f}%), before brokerage, taxes and any dividends received.{scale}"
    )


_AGAINST_AN_AVERAGE = re.compile(r"\b(?:is|are|has|does|did)\b[^.?!]*\b(?P<side>above|over|below|under|crossed)\b[^.?!]*?\b(?P<days>20|50|200)[- ]?(?:day|dma|ma|sma)\b", re.IGNORECASE)


def _yes_or_no(question: str, name: str, ticker: str, latest: pd.Series) -> str:
    """ "Is it above its 200-day average?" wants a yes or a no first."""
    asked = _AGAINST_AN_AVERAGE.search(question)
    average = number(latest[f"SMA_{asked['days']}"]) if asked else None
    if not average:
        return ""
    away = (float(latest["close"]) / average - 1) * 100
    side = asked["side"].lower()
    yes = "" if side == "crossed" else "Yes. " if (away >= 0) == (side in {"above", "over"}) else "No. "
    return f"{yes}{at_the_start(name)} is {abs(away):.1f}% {'above' if away >= 0 else 'below'} its {asked['days']}-day average of {money(average, ticker)}. "


def technical(ticker: str, prices: pd.DataFrame, name: str | None = None, question: str = "") -> Found:
    frame = with_indicators(prices)
    latest = frame.iloc[-1]
    ranges = {days: (frame.tail(days)["low"].min(), frame.tail(days)["high"].max()) for days in (20, 50)}
    rsi = rounded(latest["RSI_14"])
    direct = _yes_or_no(question, name or _name(ticker), ticker, latest)
    answer = f"{direct}{'It' if direct else at_the_start(name or _name(ticker))} closed at {money(latest['close'], ticker)} on {long_day(latest['day'])}. "
    if rsi is not None:
        reading = {"Overbought": "high: over 70 means it rose fast", "Oversold": "low: under 30 means it fell fast"}.get(rsi_reading(rsi), "neither high nor low")
        answer += f"Its RSI is {rsi:.0f}, {reading}. "
    if direct:
        return Found("technical", answer.rstrip())
    averages = [f"the {days}-day average is {money(latest[f'SMA_{days}'], ticker)}" for days in (20, 50, 200) if number(latest[f"SMA_{days}"]) is not None]
    if averages:
        said = averages[0] if len(averages) == 1 else f"{', '.join(averages[:-1])} and {averages[-1]}"
        answer += f"{said[0].upper()}{said[1:]}. "
    answer += f"In the last 20 sessions it traded between {money(ranges[20][0], ticker)} (support) and {money(ranges[20][1], ticker)} (resistance)."
    more = [f"In the last 50 sessions it traded between {money(ranges[50][0], ticker)} and {money(ranges[50][1], ticker)}."]
    line, signal = number(latest["MACD"]), number(latest["MACD_signal"])
    if line is not None and signal is not None:
        more.append(f"The MACD line ({line:.2f}) is {'above' if line > signal else 'below'} its signal line ({signal:.2f}).")
    return Found("technical", answer, tuple(more))
