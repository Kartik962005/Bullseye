"""Questions about the market as a whole and about Bullseye itself, answered from the site's own numbers: is the
exchange open, how did the market or a sector do, what are the calls, and how have they done.

A language model answered these with a lunch break that NSE does not have, "I make no calls", and a list of
reasons for any fall."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from statistics import median
from typing import Any, NamedTuple

from app.services import news_service
from app.services.daily_signal_engine import market_calendar
from app.services.daily_signal_engine.email_generation import order_price
from app.services.data_service import get_latest_quote, get_rescaled_history
from app.services.intelligent_screener_service import THEMES, nifty_multiples
from app.services.rule_chat import wants_a_test
from app.services.share_finder import INDICES, index_in, index_name
from app.services.share_lookup import SECTOR_WORDS, at_the_start, kind_of, long_day, look_up, money, moves_said, prepared, spans_meant, this_year, when_meant
from app.services.spans import SPANS, move_over, year_from
from app.services.stock_ai_service import not_so
from app.services.stock_snapshot_service import get_snapshot_rows

OPENS, CLOSES = time(9, 15), time(15, 30)


class Said(NamedTuple):
    text: str
    suggestions: list[str]


_ITS = re.compile(r"\b(?:it|its|they|their|them)\b(?! (?:a |the )?(?:good|bad|right|best) time| (?:possible|true|legal|necessary|normal|better|matter|make sense)\b)", re.IGNORECASE)
_ONLY_WHEN = re.compile(
    r"(?:(?:and|so|ok|okay|what about|how about)[\s,]+)*(?P<when>(?:over|since|in|for|during|this|last|past|the last|the past) [\w ]*?(?:\d{4}|days?|weeks?|months?|quarters?|years?|decades?))\W*", re.IGNORECASE
)
_ONLY_ANOTHER = re.compile(r"^(?:(?:and|so|ok|okay|now|then|what about|how about|same for)[\s,]+)+(?:in |on |for |the )*(?P<what>[\w& -]+?)(?: stocks| shares| sector| companies)?\W*$", re.IGNORECASE)


def only_when(question: str) -> str | None:
    """The time in "And over the last 5 years?"."""
    found = _ONLY_WHEN.fullmatch(" ".join(question.split()))
    return found["when"] if found else None


def in_full(question: str, history: list[dict[str, Any]] | None) -> str:
    """The question with the index or the part of the market that it goes on about: "And banks?", "What is its RSI?"."""
    text, turns = " ".join(question.split()), list(history or [])
    while turns and turns[-1].get("role") != "user":
        turns.pop()
    only, when, its = _ONLY_ANOTHER.match(text), only_when(text), _ITS.search(text)
    if not turns or not (only or when or its) or (its and not only and _subject(text)):
        return question
    before = in_full(str(turns[-1].get("content") or ""), turns[:-1])
    subject, index = _subject(before), index_in(before)
    if not subject or wants_a_test(before) or not (index or _asks_how(before)):
        return question
    if only and _subject(only["what"]):
        return before.replace(subject, only["what"], 1) if _asks_how(before) else question
    name = INDICES[index or "^NSEI"][0] if index or _index_meant(before) else subject
    if when:
        return f"How has {name} done {when}?"
    return f"{text[:its.start()]}{name}{chr(39) + 's' if its[0].lower() in {'its', 'their'} else ''}{text[its.end():]}" if its else question


def _subject(text: str) -> str | None:
    """The words of a text that name an index, a part of the market, or the market."""
    index = index_in(text)
    part = None if index else _part_meant(text)
    whole = _THE_MARKET.search(text)
    return INDICES[index][1].search(text)[0] if index else part.words if part else whole[0] if whole else None


def market_answer(question: str) -> Said | None:
    """The answer, or None for a question of another kind. For questions that name no company."""
    text = " ".join(question.split())
    for answer in (_about_the_site, _how_they_went, _record, _calls, _hours, _what_it_costs, _index_looked_up, _how_it_did):
        said = answer(text)
        if said:
            return said
    return None


def this_moment() -> datetime:
    return datetime.now(market_calendar.IST)


def _day(day: date) -> str:
    return f"{day:%A} {long_day(day)}"


# ── Is the market open? ──────────────────────────────────────────────────────
_HOURS = re.compile(
    r"\b(?:market|nse|bse|exchange|trading)s?\b[^.?!]{0,30}\b(?:open|opens|closed|shut|timings?|hours|holidays?)\b"
    r"|\b(?:when|what time|till when|until when)\b[^.?!]{0,40}\b(?:market|nse|bse|exchange|trading)\b[^.?!]{0,20}\b(?:open|close|start|end|stop)s?\b"
    r"|\b(?:is|was|will)\b[^.?!]{0,30}\b(?:open|closed|shut|holiday)\b[^.?!]{0,40}\b(?:market|nse|bse|exchange|trading)\b"
    r"|\b(?:trading|market|nse|bse|stock) holidays?\b|\bnext (?:trading day|holiday)\b|\bis (?:today|tomorrow|(?:next )?\w+day) an? (?:trading |market )?(?:holiday|day off|trading day)\b",
    re.IGNORECASE,
)
_ABROAD = re.compile(r"\b(?:us|usa|america\w*|nasdaq|nyse|wall street|dow|s&p|europe\w*|japan\w*|china|chinese|hong kong|london|crypto|forex|commodit\w+|mcx)\b", re.IGNORECASE)
_HOLIDAYS = re.compile(r"\bholidays\b|\bnext holiday\b|\bholiday list\b|\blist of holidays?\b|\bnext (?:market|trading|nse|bse|stock) holiday\b", re.IGNORECASE)
YES_OR_NO = re.compile(r"^(?:so |and |hey |hi |ok |then )*(?:is|are|was|will|does|do)\b", re.IGNORECASE)
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = {name[:length].lower(): number for number, name in enumerate(("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"), 1) for length in (3, len(name))}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(rf"\b(?:(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH})|({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?)\b(?:,?\s+(20\d\d))?", re.IGNORECASE)


def _day_ahead(text: str, today: date) -> date | None:
    """The day that is asked about, or None for one that is long past or not named."""
    found = _DATE.search(text)
    if found:
        try:
            day = date(int(found[5] or today.year), _MONTHS[(found[2] or found[3]).lower()], int(found[1] or found[4]))
            return day if found[5] or day >= today else day.replace(year=day.year + 1)
        except ValueError:
            return None
    lower = text.lower()
    for word, days in (("day after tomorrow", 2), ("tomorrow", 1), ("yesterday", -1), ("today", 0), ("now", 0)):
        if re.search(rf"\b{word}\b", lower):
            return today + timedelta(days=days)
    named = re.search(rf"\b({'|'.join(_WEEKDAYS)})\b", lower)
    return today + timedelta(days=(_WEEKDAYS.index(named[1]) - today.weekday()) % 7) if named else None


def _why_closed(day: date) -> str:
    name = market_calendar.NSE_HOLIDAYS.get(day.isoformat())
    return f" for {name}" if name else ", as on every weekend" if day.weekday() > 4 else ""


def _hours(text: str) -> Said | None:
    if not _HOURS.search(text) or _ABROAD.search(text):
        return None
    now = this_moment()
    today, following = now.date(), market_calendar.next_trading_day(now.date())
    more = ["How did the market do this week?", "What are your calls for the next session?"]
    opens = f"It opens again on {_day(following)} at 9:15 AM."
    if _HOLIDAYS.search(text):
        year = re.search(r"\b20\d\d\b", text)
        ahead = [(date.fromisoformat(day), name) for day, name in sorted(market_calendar.NSE_HOLIDAYS.items()) if (day[:4] == year[0] if year else day >= today.isoformat())]
        if not ahead:
            return Said(f"I only know the exchange's holidays up to the end of {max(market_calendar.NSE_HOLIDAYS)[:4]}. NSE publishes the next year's list in December.", more)
        if not re.search(r"\bholidays\b|\blist\b", text, re.IGNORECASE):
            ahead = ahead[:2]
        return Said(f"Besides weekends, NSE is closed on these days{f' in {year[0]}' if year else ''}:\n\n" + "\n".join(f"- {_day(day)}: {name}" for day, name in ahead), more)
    day = _day_ahead(text, today)
    if day is None and not re.search(r"\b(?:is|are)\b[^.?!]*\b(?:open|closed|shut)\b", text, re.IGNORECASE):
        return Said(f"NSE trades from 9:15 AM to 3:30 PM India time, Monday to Friday, without a break. The next trading day is {_day(today if market_calendar.is_trading_day(today) and now.time() < CLOSES else following)}.", more)
    day = day or today
    if day.isoformat() > max(market_calendar.NSE_HOLIDAYS):
        return Said(f"I only know the exchange's holidays up to the end of {max(market_calendar.NSE_HOLIDAYS)[:4]}. NSE publishes the next year's list in December.", more)
    trades = market_calendar.is_trading_day(day)
    if day != today:
        yes = ("Yes. " if trades != bool(re.search(r"\b(?:closed|shut|holiday)\b", text, re.IGNORECASE)) else "No. ") if YES_OR_NO.search(text) else ""
        if day < today:
            return Said(f"{yes}NSE was {'open' if trades else 'closed'} on {_day(day)}{'' if trades else _why_closed(day)}.", more)
        return Said(f"{yes}NSE is open on {_day(day)} from 9:15 AM to 3:30 PM." if trades else f"{yes}NSE is closed on {_day(day)}{_why_closed(day)}. The next trading day after it is {_day(market_calendar.next_trading_day(day))}.", more)
    if not trades:
        return Said(f"NSE is closed today, {_day(today)}{_why_closed(today)}. {opens}", more)
    if now.time() < OPENS:
        return Said("NSE opens today at 9:15 AM and closes at 3:30 PM.", more)
    if now.time() < CLOSES:
        return Said("NSE is open right now, until 3:30 PM.", ["How is the market today?", "Show me today's biggest gainers"])
    return Said(f"NSE has closed for today. It was open from 9:15 AM to 3:30 PM. {opens}", more)


# ── How did the market, or a part of it, do? ─────────────────────────────────
_THE_MARKET = re.compile(r"\b(?:markets?|dalal street|nse)\b", re.IGNORECASE)
# A part of the market: how people call it, how the answer calls it, and which shares it is.
_PARTS: tuple[tuple[str, str, Any], ...] = (
    (r"psu banks?|public sector banks?|government banks?", "public sector bank", "PSU banks"),
    (r"banks?|banking", "bank", lambda row: row.get("sector") == "Financial Services" and "bank" in str(row.get("name") or "").lower()),
    (r"IT|tech|technology|software", "IT", "IT services"),
    (r"pharma\w*|healthcare|health care|drug ?makers?", "healthcare", "Healthcare"),
    (r"hospitals?", "hospital", "hospitals"),
    (r"defen[cs]e", "defence", "defence"),
    (r"autos?|car ?makers?|automobiles?|two[- ]wheelers?", "car and two-wheeler maker's", "carmakers / two-wheelers / trucks"),
    (r"metals?|steel|mining", "metal", "metals and mining"),
    (r"fmcg|consumer staples", "everyday-goods", "Consumer Defensive"),
    (r"nbfcs?|financials?|finance", "financial", "Financial Services"),
    (r"realty|real estate|property", "property", "Real Estate"),
    (r"power|utilit(?:y|ies)", "power and utility", "Utilities"),
    (r"energy|oil(?: and gas| & gas)?", "energy", "Energy"),
    (r"adani", "Adani group", "Adani group"),
    (r"tata group|tatas", "Tata group", "Tata group"),
    (r"small[- ]?caps?", "small company's", (0, 30_000)),
    (r"mid[- ]?caps?", "mid-sized company's", (30_000, 100_000)),
    (r"large[- ]?caps?", "large company's", (100_000, float("inf"))),
)
# The questions about how something did, once its name is "x" and the time and the filling words are gone.
# Whatever is left over makes it another question: "how do banks make money", "why do markets fall in October".
_DOING = r"(?:do|doing|done|perform(?:ed|ing|ance)?|mov(?:e|ed|ing)|look(?:ed|ing)?|far(?:e|ed|ing)|go(?:ing|ne)?|clos(?:e|ed|ing)|end(?:ed)?|trad(?:e|ed|ing)|behav(?:e|ed|ing))"
_CHANGED = (
    r"(?:in )?(?:up|down|fall(?:s|ing|en)?|fell|ris(?:e|es|ing|en)|rose|red|green|crash(?:ed|es|ing)?|drop(?:s|ped|ping)?|gain(?:s|ed|ing)?|rall(?:y|ies|ied|ying)|jump(?:s|ed|ing)?|surg(?:e|ed|ing)|"
    r"slip(?:ped|ping)?|slid(?:e|ing)?|sink(?:ing)?|sank|tank(?:ed|ing)?|bleed(?:ing)?|plung(?:e|ed|ing)|tumbl(?:e|ed|ing)|weak|strong|low|high)(?: or (?:up|down))?(?: (?:so|this) (?:much|badly|low|high)| a lot| like this)?"
)
ASKS_HOW = re.compile(
    rf"how(?:'?s| is| are| was| were)? x|how(?:'?s| is| are| was| were| did| do| does| has| have)? x {_DOING}(?: well| badly)?|how (?:much|far) (?:did|has|have|is|are|was|were) x {_CHANGED}|"
    rf"(?:what(?:'?s| is| was)?|where(?:'?s| is| was)?) x (?:at|doing|level|trading(?: at)?|standing|now)|what(?:'?s| is| was) level (?:of|for) x|"
    rf"what(?:'?s| is| was)?(?: happened| happening| going on| went on)(?: (?:to|in|with|on|at))? x|"
    rf"(?:why|how come|reasons? (?:for|behind|why|of))(?: (?:is|are|was|were|did|do|does|has|have))? x(?: is| are| was| were| has| have)? {_CHANGED}|(?:is|are|was|were|did|has|have) x {_CHANGED}|"
    rf"x (?:level|update|news|summary|performance|returns?|moves?|status|closing|value|price|{_DOING}|{_CHANGED})|(?:any |latest )?(?:news|update|updates)(?: (?:on|about|of|from))? x"
)
_WEEK_DAYS = "|".join(_WEEKDAYS[:5])
TIME_SAID = re.compile(
    rf"\b(?:(?:right |just )?now|currently|at the moment|at present|today|yesterday|this (?:morning|afternoon|evening)|lately|recently|these days|so far|again|year to date|ytd|(?:on |last |this |past )+(?:{_WEEK_DAYS})|"
    r"(?:(?:over|in|for|during|within|of) )?(?:the )?(?:this|last|past|previous) (?:(?:\d+|few|couple of|one|two|three|four|five|six|ten|twelve) )?(?:trading )?(?:days?|sessions?|weeks?|months?|quarters?|years?|yrs?)|(?:over|in) (?:the|a) (?:week|month|quarter|year))\b",
    re.IGNORECASE,
)
FILLING = re.compile(
    r"\b(?:the|stocks?|shares?|companies|indian?|india's|sectors?|segment|space|index|indices|overall|hey|hi|hello|so|ok|okay|please|(?:can|could) you tell me|tell me|do you know|and|then|been|as a whole|really|actually|all|big|major|group|exactly)\b",
    re.IGNORECASE,
)


def _asks_how(text: str) -> bool:
    """Whether a question asks how an index, a part of the market or the market did, and nothing else."""
    subject = _subject(text)
    if not subject:
        return False
    left = re.sub(rf"(?:\bnifty )?{re.escape(subject)}", " x ", text, count=1, flags=re.IGNORECASE)
    for _, said in INDICES.values():
        left = said.sub(" x ", left)
    timed = TIME_SAID.sub(" ", left)
    asked = " ".join(re.sub(r"[^\w' ]+", " ", FILLING.sub(" ", timed.replace("’", "'"))).lower().split())
    asked = re.sub(r"\bx(?: x)+\b", "x", asked)
    return bool(ASKS_HOW.fullmatch(asked)) or (asked == "x" and (bool(index_in(text)) or timed != left))


WHY = re.compile(r"\bwhy\b|\bhow come\b|\breasons?\b|\bwhat happened\b|\bnews\b", re.IGNORECASE)
_PEAK = re.compile(r"\ball[- ]time high|\b(?:record|life(?:time)?) high|\bhighest\b|\blowest\b|\b52[- ]?w(?:ee)?k[- ](?:high|low)|\ball[- ]time low", re.IGNORECASE)
_OLD_NEWS = {"DD News"}  # Its old stories come back with a new date.
_NO_NEWS = re.compile(r"\b(?:prediction|key levels|to buy|top \d+|best \d+|etf|nav|gift nifty|price and data|live updates|live:)\b", re.IGNORECASE)


def _index_meant(text: str) -> str | None:
    """The index that a question is about. "The market" is the Nifty 50."""
    return index_in(text) or ("^NSEI" if _THE_MARKET.search(text) and not _part_meant(text) else None)


def _middle(rows: list[dict[str, Any]], column: str) -> float | None:
    values = [float(row[column]) for row in rows if row.get(column) is not None]
    return median(values) if values else None


def _in_a_row(moves: dict[str, float | None], day: date) -> str:
    return moves_said([(move, SPANS[span].words or f"on {_day(day)}") for span, move in moves.items()])


def _moved(move: float | None) -> str:
    return moves_said([(move, "")]).strip()


class Part(NamedTuple):
    words: str  # As the question has it.
    called: str
    which: Any


def _part_meant(text: str) -> Part | None:
    for names, called, which in _PARTS:
        # "it" is a word before it is a sector.
        found = re.search(rf"\b(?:{names})\b", text, 0 if names.startswith("IT") and not text.isupper() else re.IGNORECASE)
        if found:
            return Part(found[0], called, which)
    return None


def _shares_of(which: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if callable(which):
        return [row for row in rows if which(row)]
    if isinstance(which, tuple):
        return [row for row in rows if which[0] < (row.get("market_cap_cr") or 0) < which[1]]
    if which in THEMES:
        return [row for row in rows if row.get("symbol") in THEMES[which]]
    return [row for row in rows if row.get("sector") == which]


def _headlines(query: str, about: str) -> str:
    """Up to four headlines of the last days whose titles name what was asked about."""
    try:
        found = news_service.headlines(query, days=3, limit=40)
    except Exception as exc:  # noqa: BLE001 - the numbers stand without them
        print(f"[Market] headlines unavailable: {exc}")
        return ""
    other = _NO_NEWS if "nifty" in about else re.compile(f"{_NO_NEWS.pattern}|{_ABROAD.pattern}", re.IGNORECASE)  # "Japanese bank stocks".
    fit = [story for story in found if re.search(about, story["title"], re.IGNORECASE) and not other.search(story["title"]) and story.get("source") not in _OLD_NEWS]
    lines = [f"- {story['title']} ({', '.join(filter(None, [story.get('source'), long_day(str(story.get('published') or '')[:10]) if story.get('published') else '']))})" for story in fit[:4]]
    return "Headlines of the last days:\n" + "\n".join(lines) if lines else ""


_COSTS = re.compile(r"\b(?:p/?e|pe ratio|price[- ]to[- ]earnings|p/?b|price[- ]to[- ]book|valuations?|(?:over|under|fairly |fair )-?valued?|expensive|cheap|costly)\b", re.IGNORECASE)


def _what_it_costs(text: str) -> Said | None:
    """ "Is the Nifty overvalued?": what its companies cost together, against their profits and their book value."""
    if not _COSTS.search(text) or _index_meant(text) != "^NSEI" or _ABROAD.search(text) or re.search(r"\b(?:stocks?|shares?|companies|which|list|explain|what does|than)\b", text, re.IGNORECASE):
        return None
    said = _cost_of_the_nifty()
    if not said:
        return None
    return Said(f"{said} That is what people pay today. Whether it is too much shows only later, and Bullseye keeps no older figures of it to compare with.", ["Which Nifty 50 stocks have the lowest P/E?", "What is a P/E ratio and what is a good one?", "How has Nifty done over the last 5 years?"])


def _cost_of_the_nifty() -> str:
    cost = nifty_multiples()
    if "pe" not in cost:
        return ""
    also = f", and {cost['pb']:.1f} times their book value (P/B)" if "pb" in cost else ""
    return (
        f"The companies of the Nifty 50 together cost about {cost['pe']:.0f} times their profits of the last 12 months (P/E){also}. "
        f"The typical one costs {cost['typical_pe']:.0f} times its profits. This is worked out from the figures of {cost['companies_pe']} of the 50."
    )


_ABOUT_NOW = re.compile(r"\b(?:now|today|tomorrow|next|outlook|invest\w*|enter|correction|crash\w*|bull\w*|bear\w*|fall\w*|ris\w+|time to)\b", re.IGNORECASE)


def facts_about(question: str) -> str:
    """The numbers of the index that a question is about, for an answer in a language model's words."""
    index = _index_meant(question)
    if not index or _ABROAD.search(question) or not (index_in(question) or _ABOUT_NOW.search(question)):
        return ""
    try:
        return " ".join(filter(None, [_index_did("over the last years", index, [], ""), _cost_of_the_nifty() if index == "^NSEI" else ""]))
    except Exception as exc:  # noqa: BLE001 - the answer then goes without numbers
        print(f"[Market] no numbers of {index}: {exc}")
        return ""


def _index_looked_up(text: str) -> Said | None:
    """An old level of an index, what money put into it became, its averages and its highest level."""
    ticker = _index_meant(text)
    if not ticker or _ABROAD.search(text) or re.search(r"\b(?:stocks?|shares?|companies|which|list|will|should|explain)\b", text, re.IGNORECASE):
        return None
    name, short = index_name(ticker), INDICES[ticker][0].removesuffix(" 50")
    more = [f"Backtest: buy {short} when RSI crosses below 30, sell when it crosses 70", f"How has {short} done over the last 5 years?", f"What are the support and resistance levels of {short}?"]
    if _PEAK.search(text) and index_in(text):
        prices = prepared(get_rescaled_history(ticker, days=1825))
        year = bool(re.search(r"\b52\b|\byear", text, re.IGNORECASE))
        prices = prices.iloc[year_from(prices["day"]) if year else 0:]
        low = bool(re.search(r"\blow(?:est)?\b", text, re.IGNORECASE))
        peak, last = prices.loc[prices["low"].idxmin() if low else prices["high"].idxmax()], prices.iloc[-1]
        level, span = float(peak["low" if low else "high"]), "the last year" if year else f"the prices we hold, which start in {prices['date'].iloc[0]:%B %Y}"
        away = (float(last["close"]) / level - 1) * 100
        return Said(
            f"The {'lowest' if low else 'highest'} level of {name} in {span}{'' if year else ','} was {money(level, ticker)} on {long_day(peak['day'])}. "
            f"It closed at {money(last['close'], ticker)} on {long_day(last['day'])}, {abs(away):.1f}% {'above' if away > 0 else 'below'} that.",
            more,
        )
    kind, when = kind_of(text), when_meant(text)
    if index_in(text) and not kind and when and when.first <= this_moment().date() and not _asks_how(text):  # "Nifty on 5 March 2024".
        kind, text = "PRICE", f"{text} price"
    if not kind or (kind == "TECHNICAL" and not index_in(text)):
        return None
    return Said(look_up(text, ticker, name).answer, [question for question in more if question.lower() != text.lower()])


def _how_it_did(text: str) -> Said | None:
    if _ABROAD.search(text) or not _asks_how(text):
        return None
    index = _index_meant(text)
    part = None if index else _part_meant(text)
    rows = [row for row in get_snapshot_rows(max_age_hours=None) or [] if str(row.get("ticker") or "").endswith(".NS")]
    newest = max((str(row.get("latest_date") or "")[:10] for row in rows), default="")
    rows = [row for row in rows if str(row.get("latest_date") or "")[:10] == newest]
    said = _index_did(text, index, rows, newest) if index else _part_did(text, part, rows, newest)
    if not said:
        return None
    for ticker, (short, pattern) in INDICES.items():  # "How are Nifty and Sensex doing?"
        if index and ticker != index and pattern.search(text):
            said += f"\n\n{_index_did(short, ticker, rows, newest)}"
    if WHY.search(text):
        said += " Prices show the move and not the reason."
        word = "Nifty" if index else part.called.split()[0]
        news = _headlines("Nifty OR Sensex", r"\b(?:nifty|sensex)\b") if index else _headlines(f'"{word} stocks" OR "Nifty {word}"', rf"\b{re.escape(word)}")
        said = "\n\n".join(filter(None, [said, news]))
    return Said(said, ["Show me the biggest gainers on the last trading day", "Which sector did best over the last month?", "How are banks doing?" if index else "How did the market do this week?"])


def _latest(ticker: str) -> tuple[list[str], list[float], bool]:
    """The days and closes of the last year, and whether the session of the last day is still on."""
    bars, quote, now = prepared(get_rescaled_history(ticker, days=400)), get_latest_quote(ticker) or {}, this_moment()
    days, closes, quoted = bars["day"].tolist(), bars["close"].tolist(), str(quote.get("day") or "")
    on = quoted == now.date().isoformat() and OPENS <= now.time() < CLOSES
    # The quote counts while the market is open and where the day's bar is missing. After the close the bar is exact.
    if quote.get("price") and (quoted > days[-1] or (quoted == days[-1] and on)):
        kept = -1 if quoted == days[-1] else None
        days, closes = [*days[:kept], quoted], [*closes[:kept], float(quote["price"])]
    return days, closes, on


def _index_did(text: str, ticker: str, rows: list[dict[str, Any]], newest: str) -> str:
    days, closes, on = _latest(ticker)
    day, spans, name = date.fromisoformat(days[-1]), spans_meant(text), index_name(ticker)
    moves = {span: move_over(days, closes, span) for span in spans}
    started, so_far = this_year(text), None
    if started:
        before = [close for when, close in zip(days, closes) if when <= started.isoformat()]
        so_far = (closes[-1] / before[-1] - 1) * 100 if before else None
    if so_far is not None:
        moves["year"] = so_far
    corrected, level = not_so(text, name, moves), money(closes[-1], ticker)
    it = "It" if corrected else at_the_start(name)
    if on:
        said = [f"{corrected}{it} is at {level} now.{f' So far today it {_moved(moves.pop('day'))}.' if 'day' in moves else ''}"]
    elif "day" in moves:
        said = [f"{corrected}{it} {moves_said([(moves.pop('day'), f'on {_day(day)}')])} and closed at {level}."]
    else:
        said = [f"{corrected}{it} closed at {level} on {_day(day)}."]
    in_a_row = _in_a_row(moves, day)
    said.append(f"It {in_a_row if so_far is None else in_a_row.replace(SPANS['year'].words, f'so far in {day.year}')}.")
    changes = [float(row["change_pct"]) for row in rows if row.get("change_pct") is not None]
    # Who asks "what is Nifty at?" wants the number.
    if not re.search(r"\bmarkets?\b|\bwhy\b|\bhow\b|\bwhat happened\b", text, re.IGNORECASE) or ticker not in {"^NSEI", "^BSESN"} or len(changes) < 500:
        return " ".join(said)
    if "day" in spans and not on:
        up, down = sum(change > 0 for change in changes), sum(change < 0 for change in changes)
        said.append(f"{'That day' if newest == day.isoformat() else f'On {long_day(newest)}'} {up:,} NSE shares rose and {down:,} fell. The typical one {_moved(median(changes))}.")
    span = "week" if "week" in spans else spans[-1]
    sectors = {str(row["sector"]) for row in rows if row.get("sector")}
    did = sorted((move, sector) for sector in sectors if (move := _middle([row for row in rows if row.get("sector") == sector], SPANS[span].column)) is not None)
    if len(did) > 5:
        best, worst = (f"{SECTOR_WORDS.get(sector, sector)} shares did {how} ({_moved(move)})" for (move, sector), how in ((did[-1], "best"), (did[0], "worst")))
        said.append(f"{SPANS[span].words.replace('over', 'Over', 1)} {best} and {worst}.")
    return " ".join(said)


def _part_did(text: str, part: Part, rows: list[dict[str, Any]], newest: str) -> str | None:
    shares, spans = _shares_of(part.which, rows), spans_meant(text)
    if len(shares) < 3:
        return None
    moves = {span: _middle(shares, SPANS[span].column) for span in spans}
    what = f"The typical {part.called} share"
    corrected = not_so(text, what, moves)
    said = [f"{corrected}{'It' if corrected else what} {_in_a_row(moves, date.fromisoformat(newest))}."]
    span = "week" if "week" in spans else spans[-1]
    column = SPANS[span].column
    known = sorted((row for row in sorted(shares, key=lambda row: float(row.get("market_cap_cr") or 0), reverse=True)[:20] if row.get(column) is not None), key=lambda row: float(row[column]))
    if len(known) > 3:
        best, worst = known[-1], known[0]
        among = f"Among the {len(known)} largest" if len(shares) > len(known) else f"Among these {len(known)}"
        said.append(f"{among}, {_company(best)} did best {SPANS[span].words} ({_moved(float(best[column]))}) and {_company(worst)} worst ({_moved(float(worst[column]))}).")
    return " ".join(said)


def _company(row: dict[str, Any]) -> str:
    return re.sub(r"\s+(?:ltd|limited)\.?$", "", str(row.get("name") or row.get("symbol")), flags=re.IGNORECASE)


# ── Bullseye's own calls ─────────────────────────────────────────────────────
_CALLS = re.compile(
    r"\b(?:your|bullseye'?s?|today'?s|tomorrow'?s|tonight'?s|latest|next|current|any|the)\b[^.?!]{0,25}\b(?:calls?|picks?|signals?|tips?|recommendations?|predictions?|forecasts?)\b(?!\s+options?\b)"
    r"|\b(?:which|what)\b[^.?!]{0,20}\b(?:should|to|can|do)\b[^.?!]{0,10}\b(?:buy|sell|short|trade)\b[^.?!]{0,25}\b(?:today|tomorrow|now|(?:on |for )?(?:monday|tuesday|wednesday|thursday|friday)|intraday|this week)\b"
    r"|\b(?:stocks?|shares?) (?:to|for) (?:buy|sell|short|trade|intraday)\b[^.?!]{0,25}\b(?:today|tomorrow|now|monday|tuesday|wednesday|thursday|friday|intraday)\b|\bintraday (?:calls?|tips?|picks?|stocks?)\b",
    re.IGNORECASE,
)
_RECORD = re.compile(
    r"\b(?:accura(?:te|cy)|track record|success rate|hit rate|win rate|strike rate|reliab\w+|trust\w*)\b[^.?!]{0,40}\b(?:you|your|bullseye'?s?|calls?|predictions?|picks?|site|website|app|model)\b"
    r"|\b(?:you|your|bullseye'?s?|the) (?:calls?|predictions?|picks?|model|site|signals?|track record)?\b[^.?!]{0,30}\b(?:accura(?:te|cy)|track record|success rate|hit rate|win rate|reliab\w+|made money|make money|right|correct|wrong|perform\w*|done|did|doing)\b",
    re.IGNORECASE,
)
_ABOUT_CALLS = re.compile(r"\b(?:calls?|predictions?|picks?|signals?|accura(?:te|cy)|track record|model|bullseye|(?:web)?site|app)\b", re.IGNORECASE)


def _list_of_the_evening() -> dict[str, Any]:
    from app.services.daily_trade_service import get_signals_today

    return get_signals_today(market="NSE", risk_level="Aggressive", signal_type="1-day")


def _count(number: int) -> str:
    return ("no", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")[number] if number <= 10 else f"{number:,}"


_OTHER_CALLS = re.compile(r"\b(?:call options?|put options?|earnings call|margin call|conference call|rule|backtest|test)\b", re.IGNORECASE)


def _is_over(target: date) -> bool:
    now = this_moment()
    return target < now.date() or (target == now.date() and now.time() >= CLOSES)


def _named(signal: dict[str, Any]) -> str:
    return _company({"name": signal.get("company_name") or signal.get("symbol")})


def _forecast(signal: dict[str, Any]) -> dict[str, Any]:
    return (signal.get("explanation_json") or {}).get("forecast") or {}


def _chance(signal: dict[str, Any]) -> float:
    return float(_forecast(signal).get("p_call") or signal.get("confidence") or 0) * 100


# "it" stands for the share: "Why is it a sell?", "What is your call on it?", "Will it fall tomorrow?".
_A_CALL_ON_IT = re.compile(
    r"\b(?:calls?|signals?|picks?|predictions?|forecasts?|predict)\b|\b(?:price )?targets?\b"
    r"|\bwhy\b[^.?!]{0,30}\b(?:sell(?:ing)?|short(?:ing)?|buy(?:ing)?|pick(?:ed)?|chosen?|on (?:the|your|today's) list)\b"
    r"|\bwill\b[^.?!]{0,20}\b(?:go|rise|fall|be|move|open|close|drop|gain|jump|crash)\b[^.?!]{0,30}\b(?:tomorrow|today|next (?:session|week|month)|monday|tuesday|wednesday|thursday|friday)\b",
    re.IGNORECASE,
)
_ITS_PLAN = re.compile(r"\b(?:targets?|stop[- ]?loss|entry|exit)\b", re.IGNORECASE)
_OF_THE_COMPANY = re.compile(r"\b(?:revenues?|profits?|earnings|sales|dividends?|results?|growth|margins?)\b", re.IGNORECASE)  # "Its revenue forecast".
_WHY_IT = re.compile(r"\W*(?:(?:and|so|but|ok)\W+)*(?:why|how come)(?: (?:is|did you (?:pick|choose|call|select)|have you (?:picked|chosen)))? (?:only )?it\W*", re.IGNORECASE)


def call_on(question: str, symbol: str, name: str) -> Said | None:
    """Bullseye's own call on one share and what stood out in its prices, or that there is none. The question says "it" for the share."""
    went = _how_they_went(question, symbol, name)
    if went:
        return went
    if _OTHER_CALLS.search(question) or _OF_THE_COMPANY.search(question) or not (_A_CALL_ON_IT.search(question) or _WHY_IT.fullmatch(question) or _ITS_PLAN.search(question)):
        return None
    listed = _list_of_the_evening()
    run, signals = listed.get("model_run") or {}, listed.get("signals") or []
    if not run.get("target_date"):
        return None
    target, plan_only = date.fromisoformat(str(run["target_date"])[:10]), bool(_ITS_PLAN.search(question)) and not re.search(r"\bwhy\b", question, re.IGNORECASE)
    over, mine = _is_over(target), next((signal for signal in signals if signal.get("symbol") == symbol), None)
    more = ["What are your calls for the next session?", "How accurate are your calls?", f"How has {symbol} done over the last year?"]
    if not mine:
        if not _A_CALL_ON_IT.search(question):
            return None  # "Why TCS?" and "Which stop-loss for TCS?" are about something else.
        nobody = "Nobody can know that. " if re.search(r"\bwill\b|\bpredict", question, re.IGNORECASE) else ""
        others = f" Its call{'s' * (len(signals) != 1)} for that day {'were' if over and len(signals) != 1 else 'was' if over else 'are' if len(signals) != 1 else 'is'} on {in_a_list([_named(signal) for signal in signals])}." if signals else ""
        return Said(f"{nobody}Bullseye {'had' if over else 'has'} no call on {name} for {_day(target)}.{others} It reads 200 large shares every evening, calls at most three of them, and gives a target only for those.", more)
    sell, forecast = mine.get("direction") == "SELL", _forecast(mine)
    plan, seen = forecast.get("plan") or {}, [str(reason) for reason in forecast.get("context") or []]
    target_at, stop_at, limit = (money(order_price(float(plan[key]))) if plan.get(key) else None for key in ("target_price", "stop_price", "skip_below" if sell else "skip_above"))
    halves = float(plan.get("target_share") or 1) < 1
    levels = f" The target{' for half of the shares' if halves else ''} is {target_at} and the stop-loss {stop_at}." if plan_only and plan.get("target_price") and plan.get("stop_price") else ""
    said = [
        f"Bullseye {'had' if over else 'has'} a {'sell' if sell else 'buy'} call on {name} for {_day(target)}."
        + (levels or f" The model {'gave' if over else 'gives'} it a {_chance(mine):.0f}% chance of {'trailing' if sell else 'beating'} the market that day.")
    ]
    if seen and not levels:
        evening = f"on {long_day(run['run_date'])}" if run.get("run_date") else "the evening before"
        said.append(f"What stood out in its prices {evening}: {'; '.join(_small_start(reason) for reason in seen)}. The model weighs many such numbers together, so none of them alone is the reason.")
    if plan.get("target_price") and plan.get("stop_price") and not over:
        first, last, skip, worse, better = ("sell", "buy back", "below", "above", "below") if sell else ("buy", "sell", "above", "below", "above")
        out = f"{last.capitalize()} half at {target_at} if it gets there and the rest at the close" if halves else f"{last.capitalize()} at {target_at} or at the close"
        said.append(
            f"The plan: {first} at the 9:15 open{f', unless it opens {skip} {limit}' if limit else ''}. {out}, and get out at {stop_at} if it {'rises' if sell else 'falls'} instead."
            + (
                f" Those two prices are for an opening at the last close. From another price, set the stop {float(plan['stop_pct']) * 100:.1f}% {worse} it and the target "
                f"{float(plan['target_pct']) * 100:.1f}% {better} it. The target is a price to take some profit at, not a forecast."
                if halves and plan.get("stop_pct") and plan.get("target_pct")
                else ""
            )
        )
    said.append("The model is often wrong, and this is research, not advice.")
    return Said("\n\n".join(said), more)


def _small_start(text: str) -> str:
    """ "Up 12.6%" inside a sentence, but "RSI 17" as it is."""
    return text if text[:2].isupper() else text[:1].lower() + text[1:]


def _calls(text: str) -> Said | None:
    if not _CALLS.search(text) or _OTHER_CALLS.search(text):
        return None
    listed = _list_of_the_evening()
    run, signals = listed.get("model_run") or {}, listed.get("signals") or []
    if not run.get("target_date"):
        return None
    now, target = this_moment(), date.fromisoformat(str(run["target_date"])[:10])
    over = _is_over(target)
    sells, buys = ([_named(signal) for signal in signals if signal.get("direction") == side] for side in ("SELL", "BUY"))
    chances = [_chance(signal) for signal in signals]
    sides = [f"{_count(len(names))} {side} call{'s' * (len(names) != 1)}: {in_a_list(names)}" for side, names in (("buy", buys), ("sell", sells)) if names]
    when = "today" if target == now.date() else f"for {_day(target)}"
    if over:
        lead = f"The last list was {'today' if target == now.date() else _day(target)}'s and that session is over. The next one comes out this evening, after the market has closed."
        said = [lead if market_calendar.is_trading_day(now.date()) else lead.replace("this evening, after the market has closed", "after the next session")]
        if sides:
            said.append(f"It had {' and '.join(sides)}.")
    elif sides:
        spread = f"{min(chances):.0f}%" if max(chances) - min(chances) < 0.5 else f"{min(chances):.0f} to {max(chances):.0f}%"
        said = [f"{when[:1].upper()}{when[1:]} Bullseye has {' and '.join(sides)}.", f"The model gives {'it' if len(signals) == 1 else 'each'} a {spread} chance of {'trailing' if sells and not buys else 'beating' if buys and not sells else 'beating (buy) or trailing (sell)'} the market that day."]
        if sells:
            said.append("A sell means selling at the 9:15 open and buying back the same day; the stop-loss and the target are on the home page.")
    else:
        note = (run.get("summary") or {}).get("withheld_reason")
        said = [f"Bullseye has no call {when}. {note or 'No share passed the bar that a call has to pass.'}"]
    if not buys and not over and re.search(r"\bbuy\b", text, re.IGNORECASE):
        said.insert(0, "There are no buy calls at the moment: in testing, even the strongest buys were right too rarely.")
    said.append("These come from a model that is often wrong, and they are research, not advice.")
    return Said(" ".join(said), ["How accurate are your calls?", *([f"How has {(sells or buys)[0]} done over the last year?"] if sells or buys else []), "How did the market do this week?"])


def in_a_list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _record(text: str) -> Said | None:
    if not _RECORD.search(text) or not _ABOUT_CALLS.search(text) or re.search(r"\b(?:rule|strategy|backtest|test|rsi|macd|average)\b", text, re.IGNORECASE):
        return None
    summary = (_list_of_the_evening().get("model_run") or {}).get("summary") or {}
    record, tested = summary.get("live_record") or {}, (((summary.get("publish") or {}).get("sell") or {}).get("plan")) or {}
    plan = record.get("plan") or {}
    if not plan.get("taken"):
        return None
    average = float(plan.get("avg_pct") or 0)
    said = [
        f"Since {long_day(record.get('since'))}, {plan['taken']:,} calls could be traded as planned and {plan['wins']:,} of them made money ({plan['wins'] / plan['taken'] * 100:.0f}%).",
        f"After costs a call {'made' if average >= 0 else 'lost'} {abs(average):.2f}% on average.",
    ]
    sessions = record.get("sessions") or []
    counted = [call for session in sessions for call in session.get("calls") or [] if call.get("plan") not in (None, "skipped") and call.get("plan_pct") is not None]
    if counted:
        said.append(f"In the last {_count(len(sessions))} sessions it was {sum(call['plan_pct'] > 0 for call in counted)} of {len(counted)}.")
    if tested.get("win_rate"):
        said.append(f"On past prices, from {long_day(tested.get('first_day'))} to {long_day(tested.get('last_day'))}, {tested['win_rate'] * 100:.0f}% of the newer model's calls made money.")
    said.append("So a call is a little better than a coin toss, not a sure thing. The Record page lists every one, good and bad.")
    return Said(" ".join(said), ["What are your calls for the next session?", "How did the market do this week?", "Explain the difference between win rate and profitability"])


# ── How the last calls ended ─────────────────────────────────────────────────
_A_CALL = (
    r"(?:(?:the|your|bullseye'?s|\w+day'?s|week'?s|evening'?s|those|these|last|recent|latest|all) (?:(?:last|recent|latest|past|few|two|three|five|intraday|new|other|\d+) ){0,2}(?:sells|buys|shorts)"
    r"|(?:(?:sell|buy|short|intraday) )?calls?|picks?|predictions?|signals?|tips?|recommendations?)"
)
_ENDED = r"(?:do|doing|done|go|going|gone|went|work(?:ed|ing)?|turn(?:ed)? out|perform\w*|right|wrong|correct|end(?:ed)?|f[ae]ll|fallen|hit|reach(?:ed)?|make|made|lose|lost)"
_HOW_THEY_WENT = re.compile(
    rf"\b(?:did|were|was|have|has|had)\b[^.?!]{{0,40}}\b{_A_CALL}\b[^.?!]{{0,40}}\b{_ENDED}\b"
    rf"|\b{_A_CALL}\b[^.?!]{{0,20}}\b(?:did|were|was|went|fell|hit|made|lost|worked|results?|outcomes?|performance)\b"
    rf"|\b(?:results?|outcomes?|performance|what happened)\b[^.?!]{{0,30}}\b{_A_CALL}\b",
    re.IGNORECASE,
)
_NOT_OURS = re.compile(r"\b(?:rules?|strateg\w+|backtest\w*|test\w*|rsi|macd|averages?|crossovers?|bollinger|supertrend|indicators?|analysts?|brokers?|brokerages?|experts?|options?|rbi|budget)\b", re.IGNORECASE)


def _how_they_went(text: str, symbol: str | None = None, name: str | None = None) -> Said | None:
    """ "How did the sells do this week?", "Were yesterday's calls right?", "Did your call on it work?": each call of the
    sessions that are asked about, with what the share did and what the trade made."""
    if not _HOW_THEY_WENT.search(text) or _OTHER_CALLS.search(text) or _NOT_OURS.search(text):
        return None
    record = ((_list_of_the_evening().get("model_run") or {}).get("summary") or {}).get("live_record") or {}
    sessions = sorted(((date.fromisoformat(str(session["date"])[:10]), session.get("calls") or []) for session in record.get("sessions") or []), key=lambda session: session[0], reverse=True)
    if not sessions:
        return None
    chosen, when = _sessions_meant(text, sessions)
    if symbol:
        chosen = [(day, [call for call in calls if call.get("symbol") == symbol]) for day, calls in chosen]
    calls = [call for _, some in chosen for call in some]
    more = ["What are your calls for the next session?", "How accurate are your calls?", "How did the market do this week?"]
    if not calls:
        return Said(f"{when} Bullseye had no call{f' on {name}' if name else ''}.", more)
    names = {} if symbol else {str(row.get("symbol")): _company(row) for row in get_snapshot_rows(max_age_hours=None)}
    sells = all(call.get("direction") == "SELL" for call in calls)
    traded = [float(call["plan_pct"]) for call in calls if call.get("plan") not in (None, "skipped") and call.get("plan_pct") is not None]
    went = f"{sum(bool(call.get('moved')) for call in calls)} of {len(calls)}{f' calls on {name}' if name else ' sell calls' if sells else ' calls'} {'fell' if sells else 'went the right way'} from the open to the close."
    said = [f"{when} {went}"]
    if traded:
        average = sum(traded) / len(traded)
        said[0] += f" Traded as planned, {sum(made > 0 for made in traded)} of {len(traded)} made money, and a trade {'made' if average >= 0 else 'lost'} {abs(average):.2f}% on average after costs."
    said.append("\n".join(f"- {day:%A} {day.day} {day:%B}: {'. '.join(_how_it_ended(call, names.get(str(call.get('symbol'))) or (name if symbol else None)) for call in some)}." for day, some in chosen if some))
    plan = record.get("plan") or {}
    if plan.get("taken"):
        average = float(plan.get("avg_pct") or 0)
        said.append(
            f"Since {long_day(record.get('since'))}, {plan['wins']:,} of {plan['taken']:,} trades made money ({plan['wins'] / plan['taken'] * 100:.0f}%), and a trade {'made' if average >= 0 else 'lost'} {abs(average):.2f}% on average. "
            "So a call is a little better than a coin toss, not a sure thing."
        )
    return Said("\n\n".join(said), more)


def _sessions_meant(text: str, sessions: list[tuple[date, list[dict[str, Any]]]]) -> tuple[list[tuple[date, list[dict[str, Any]]]], str]:
    """The sessions that a question is about, and the words for them. The record holds the last five, newest first."""
    lower, today, newest = text.lower(), this_moment().date(), sessions[0]
    monday = today - timedelta(days=today.weekday())

    def one(session: tuple[date, list[dict[str, Any]]], before: str = "") -> tuple[list[tuple[date, list[dict[str, Any]]]], str]:
        return [session], f"{before}On {_day(session[0])}"

    if re.search(r"\b(?:today|tonight)\b", lower):
        return one(newest, "" if newest[0] == today else "Today's calls have no result yet. " if market_calendar.is_trading_day(today) else "NSE is closed today. ")
    named = re.search(rf"\b({'|'.join(_WEEKDAYS)})\b", lower)
    before = [session for session in sessions if (session[0] < today if "yesterday" in lower else named and session[0].weekday() == _WEEKDAYS.index(named[1]))]
    if before:
        return one(before[0])
    if re.search(r"\b(?:last|latest) (?:session|trading day|calls?|picks?|sells|buys)\b", lower):
        return one(newest)
    for words, first in (("this week", monday), ("last week", monday - timedelta(days=7))):
        days = {first + timedelta(days=i) for i in range(7)}
        some = [session for session in sessions if session[0] in days]
        # Only a week that the record holds in full: of last week its first days may be gone.
        if words in lower and some and all(day in {session[0] for session in some} or not market_calendar.is_trading_day(day) for day in days if day < today):
            return some, words.capitalize()
    return sessions, f"In the last {_count(len(sessions))} sessions" if len(sessions) > 1 else f"On {_day(newest[0])}"


def _how_it_ended(call: dict[str, Any], name: str | None) -> str:
    """ "Swiggy fell 0.7% and the trade made 0.6%"."""
    move, made, plan = call.get("move_pct"), call.get("plan_pct"), call.get("plan")
    who = name or str(call.get("symbol"))
    said = f"{who} was called" if move is None else f"{who} hardly moved" if abs(move) < 0.05 else f"{who} {'fell' if move < 0 else 'rose'} {abs(move):.1f}%"
    if plan == "skipped":
        return f"{said}, not traded because it opened too {'low to sell' if call.get('direction') == 'SELL' else 'high to buy'}"
    if plan is None or made is None:
        return said
    at = {"stopped": " (stopped out)", "target": " (target reached, the rest stopped out)" if call.get("plan_rest") == "stopped" else " (target reached)"}.get(plan, "")
    return f"{said} and the trade {'made' if made >= 0 else 'lost'} {abs(made):.1f}%{at}"


# ── Bullseye itself ──────────────────────────────────────────────────────────
_WHO = re.compile(r"\bwho\b[^.?!]{0,30}\b(?:made|built|build|created|owns?|runs?|developed|behind|designed)\b[^.?!]{0,20}\b(?:this|the|bullseye|you|it)\b(?!\s+(?:company|stock|share|bank)\b)", re.IGNORECASE)
_SEBI = re.compile(r"\b(?:are you|is (?:bullseye|this|it|the (?:site|website|app)))\b[^.?!]{0,30}\b(?:sebi|registered|licen[cs]ed|legal|scam|fake|fraud)\b|\bsebi[- ]registered\b", re.IGNORECASE)
_FREE = re.compile(r"\b(?:is|are)\b[^.?!]{0,20}\b(?:bullseye|this|it|site|website|app|you)\b[^.?!]{0,20}\b(?:free|paid)\b|\b(?:price|cost|charges?|fees?|subscription)\b[^.?!]{0,20}\b(?:bullseye|this (?:site|website|app)|using this)\b", re.IGNORECASE)
_WHAT = re.compile(
    r"^(?:so |hey |hi |ok )*(?:what (?:is|does) (?:bullseye|this (?:site|website|app)|the (?:site|website|app))\b[^.?!]{0,15}|what (?:all )?can (?:you|i) (?:do|ask)[^.?!]{0,20}|how (?:do|can|to) (?:i )?use (?:this|bullseye|it)[^.?!]{0,20}|help(?: me)?|what do you do|how does (?:this|bullseye)(?: (?:site|website|app))? work)\W*$",
    re.IGNORECASE,
)
_ONE_PERSON = "Bullseye is an independent project, built and run by one person in India."
_NO_ADVICE = "It is not SEBI-registered, so nothing here is advice to buy or sell."


def _about_the_site(text: str) -> Said | None:
    more = ["What are your calls for the next session?", "How accurate are your calls?", "Banks below book value"]
    if _WHO.search(text):
        return Said(f"{_ONE_PERSON} {_NO_ADVICE}", more)
    if _SEBI.search(text):
        return Said(f"No, Bullseye is not SEBI-registered. {_ONE_PERSON} It shows research and past results, and nothing here is advice to buy or sell.", more)
    if _FREE.search(text):
        return Said("Bullseye is free to use, and there is nothing to buy on it.", more)
    if _WHAT.search(text):
        return Said(
            "Bullseye is a research site for Indian shares. Every evening it reads 200 large ones and picks up to three that are most likely to fall behind the market the next day. Here you can ask for:\n\n"
            "- a list of shares: \"Banks below book value\"\n"
            "- one company: \"Is TCS expensive compared with its sector?\"\n"
            "- an old price: \"Reliance on 5 March 2024\"\n"
            "- a rule tested on past prices: \"Buy SBI when it crosses its 50-day average\"\n"
            "- an email when a rule comes true: \"Email me when a large company falls 5% in a day\"\n\n"
            "It is research, not advice.",
            more,
        )
    return None
