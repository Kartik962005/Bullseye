"""How one share or a few did: "How has TCS done this year?", "Is Zomato up this month?", "Infosys share price",
"Which did better this year, TCS or Infosys?".

Worked out from the prices and said in exact words: where nothing is left to explain, a language model can only
take one number for another."""

from __future__ import annotations

import re
from datetime import date, time, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

import pandas as pd

from app.services import market_answer as market
from app.services import share_lookup as lookup
from app.services.data_service import get_latest_quote, get_rescaled_history
from app.services.market_answer import Said
from app.services.share_finder import index_name
from app.services.share_lookup import MONTH, at_the_start, long_day, money, moves_said, prepared, this_year, when_meant
from app.services.spans import SPANS, move_over, start_of, year_from
from app.services.stock_ai_service import SAYS_DOWN, SAYS_UP

# ── Does a question ask how a share did, and nothing else? ───────────────────
# "it" stands for the share. Without the time and the filling words, what is left must be one of these.
_IT = re.compile(r"\b(?:it|its|they|their|them)\b(?:'s\b)?(?:\s+(?:shares?|stocks?|scrips?)\b)?(?P<price>\s+(?:(?:share|stock|market|current|live|closing)\s+)?(?:prices?|rates?|quotes?)\b)?", re.IGNORECASE)
_PRICE_OF = re.compile(r"\b(?:(?:share|stock|market)\s+)?(?:prices?|rates?|quotes?)\s+(?:of|for)\s+(?:the\s+)?x\b", re.IGNORECASE)
_A_DATE = re.compile(
    rf"\b(?:(?:since|from|after|in|during|for|on|of)\s+)?(?:(?:the\s+)?(?:start|beginning|end|whole)\s+of\s+)?(?:last\s+)?"
    rf"(?:\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:{MONTH})|(?:{MONTH})(?:\s+\d{{1,2}}(?:st|nd|rd|th)?)?)\b(?:,?\s+(?:of\s+)?(?:19|20)\d\d\b)?"
    r"|\b(?:since|from|after|in|during|for|of)\s+(?:(?:the\s+)?(?:start|beginning|end|whole)\s+of\s+)?(?:(?:the\s+)?year\s+)?(?:19|20)\d\d\b"
    r"|\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b",
    re.IGNORECASE,
)
_PRICE_ALONE = re.compile(r"(?:(?:what(?:'?s| is| was)?|show(?: me)?|give(?: me)?|check|get) )?(?:(?:current|latest|live|last|closing|present) )*x(?: at)?|how much is x(?: worth)?")
_RETURNS = r"(?:returns?|performance|gains?|change)"
_ALSO = re.compile(
    rf"(?:what(?:'?s| is| was| were)? )?(?:x {_RETURNS}|{_RETURNS} (?:of|for|in|on|from) x)|how much {_RETURNS} (?:has|did|does|have) x (?:give|given|gave|make|made|deliver(?:ed)?)|"
    r"(?:how|how much|how far|what)(?: (?:has|have|did|is|was|were))? x (?:return(?:ed)?|grown?|grew|lost|lose|chang(?:e|ed)|mov(?:e|ed)|given|gone|come)(?: (?:up|down))?|"
    r"(?:has|have|did|is|are) x (?:gone?|going|moved?|come) (?:up|down)"
)
# Two or more next to each other. "Is x better than x?" is about the companies, "Is x doing better than x?" about their prices.
_DID = r"(?:do|does|did|done|doing|perform(?:s|ed|ing)?|fared?)"
_BESIDE = re.compile(
    rf"(?:(?:how )?(?:has|have|did|is|are) x {_DID} |x )(?P<vs>compared? (?:to|with)|relative to|next to|against|versus|vs) x|"
    rf"(?:x (?:or x )*)?(?:which|who)(?: one| of x)?(?: (?:has|have|is|are|was))? (?:{_DID}|gained|returned|rose|risen|fell|fallen|lost) (?:better|best|worse|worst|more|most|less|least)(?: x(?: or x)*)?|"
    rf"(?:has|have|did|does|is|are) x (?:{_DID} (?:better|(?P<worse>worse)) than|beat|beaten|outperform(?:ed)?) x|compare (?:{_RETURNS} (?:of |for )?)?x(?P<returns> {_RETURNS})?(?: (?:to|with|against|or) x)?"
)
# "The 6-month return" and "over 2 years" as "the last 6 months" and "the last 2 years".
_SO_LONG = re.compile(r"(?<!last )(?<!past )(?<!this )(?<!previous )\b(\d{1,2}|one|two|three|four|five|six|nine|ten|twelve)[\s-]?(day|session|week|month|year|yr|m|y)s?\b(?!\s+(?:ago|back|earlier|high|low|average|old))", re.IGNORECASE)
_A_VIEW = re.compile(r"\b(?:weak|strong|low|high)\b")  # "Is TCS strong?" is about the company.


class Asked(NamedTuple):
    """The time a question is about: one of SPANS, or from the close of a day on, to that of another."""

    words: str
    span: str | None = None
    first: date | None = None
    last: date | None = None

    def start(self, sessions: pd.DataFrame) -> date:
        return self.first or start_of(self.span, sessions["day"].iloc[-1])


def _span(name: str) -> Asked:
    return Asked(SPANS[name].words, name)


def _in_so_many(question: str) -> str:
    return _SO_LONG.sub(lambda time: f"last {time[1]} { {'m': 'month', 'y': 'year'}.get(time[2].lower(), time[2])}s", question)


def asks_how_it_did(question: str) -> bool:
    return _asks_that(question) is not None


def _asks_that(question: str) -> str | None:
    """What a question asks of the share and nothing else: for its "move", only for its "price", or how it did "beside"
    another one. None for every other question."""
    if market.WHY.search(question):
        return None
    said = _IT.sub(lambda it: " x price " if it["price"] else " x ", _in_so_many(question).replace("’", "'"))
    said = _PRICE_OF.sub(" x price ", said)
    price = " x price " in said
    said = said.replace(" x price ", " x ")
    timed = _A_DATE.sub(" ", market.TIME_SAID.sub(" ", said))
    words = " ".join(re.sub(r"[^\w' ]+", " ", market.FILLING.sub(" ", timed)).lower().split())
    words = re.sub(r"\bx(?: x)+\b", "x", words)
    if _A_VIEW.search(words):
        return None
    if price and _PRICE_ALONE.fullmatch(words):
        return "price"
    if market.ASKS_HOW.fullmatch(words) or _ALSO.fullmatch(words) or (words == "x" and timed != said):
        return "move"
    beside = _BESIDE.fullmatch(words)
    # "TCS vs Infosys" and "Compare TCS and Infosys" are about everything, unless they name a time or the returns.
    everything = beside and (words.startswith("x ") and beside["vs"] or words.startswith("compare ")) and timed == said and not re.search(_RETURNS, words)
    return "beside" if beside and not everything else None


# The days that a month and so on back can be, for "over the last 3 months" in place of a date.
_DAYS_BACK = {"week": (7, 7), "month": (28, 31), "quarter": (89, 92), "half": (181, 184), "year": (365, 366)}


def _time_meant(question: str) -> Asked | None:
    """None where a question names no time, or only today."""
    started = this_year(question)
    if started:
        return Asked(f"so far in {started.year + 1}", first=started)
    when, since = when_meant(question), re.search(r"\b(?:since|from|after)\b", question, re.IGNORECASE)
    if not when:
        over = re.search(r"\b(?:over|in|for|this) (?:(?:the|a|one) )?(week|month|quarter|year)\b", question, re.IGNORECASE)
        return _span(over[1].lower()) if over else None
    if when.whole:
        start = when.first - timedelta(days=1)
        return Asked(f"since the start of {when.whole}", first=start) if since else Asked(f"in {when.whole}", first=start, last=when.last)
    back = (lookup.today() - when.first).days
    if not since and lookup.counts_back(question):
        span = next((span for span, (least, most) in _DAYS_BACK.items() if least <= back <= most), None)
        return _span(span) if span else Asked(f"since {long_day(when.first)}", first=when.first)
    if since:
        return Asked(f"since {long_day(when.first)}", first=when.first)
    return None if not back else Asked("", first=when.first, last=when.first)


# ── The prices ───────────────────────────────────────────────────────────────
def _until_now(ticker: str, days: int) -> tuple[pd.DataFrame, bool]:
    """The sessions of a share, with the price of this moment while its exchange is open."""
    sessions, now = lookup.sessions_of(prepared(get_rescaled_history(ticker, days=days))), market.this_moment()
    if sessions.empty:
        return sessions, False
    opens, closes = market.OPENS, market.CLOSES
    if not (ticker.upper().endswith((".NS", ".BO")) or ticker.startswith("^")):
        now, opens, closes = now.astimezone(ZoneInfo("America/New_York")), time(9, 30), time(16)
    quote = get_latest_quote(ticker) or {}
    last, quoted, on = str(sessions["day"].iloc[-1]), str(quote.get("day") or ""), opens <= now.time() < closes
    if quote.get("price") and (quoted > last or (quoted == last and on)):
        price = float(quote["price"])
        if quoted > last:
            sessions = pd.concat([sessions, pd.DataFrame([{**dict.fromkeys(("open", "high", "low", "close"), price), "day": quoted, "volume": 1.0}])], ignore_index=True)
        else:
            sessions = sessions.reset_index(drop=True)
            sessions.loc[len(sessions) - 1, "close"] = price
        last = quoted
    return sessions, on and last == now.date().isoformat()


def _move(sessions: pd.DataFrame, asked: Asked) -> float | None:
    """In percent. None where the prices do not go back that far."""
    closes = sessions["close"]
    if asked.span:
        return move_over(sessions["day"], closes, asked.span)
    before = closes[sessions["day"] <= asked.first.isoformat()]
    until = closes[sessions["day"] <= asked.last.isoformat()] if asked.last else closes
    return (float(until.iloc[-1]) / float(before.iloc[-1]) - 1) * 100 if len(before) and len(until) > len(before) else None


def _row(sessions: pd.DataFrame, spans: list[Asked]) -> str | None:
    """ "rose 2.1% over the past week and fell 4% over the past month"."""
    moves = [(move, span.words) for span in spans if (move := _move(sessions, span)) is not None]
    return moves_said(moves) if moves else None


# ── The words ────────────────────────────────────────────────────────────────
def _shorter(days: int) -> list[Asked]:
    """What to add to a time of so many days, so that a good year with a bad month is seen as that."""
    return [_span(name) for name in (("half", "month") if days >= 300 else ("month", "week") if days > 45 else ("week",) if days > 11 else ())]


def _place_in_the_year(sessions: pd.DataFrame, ticker: str) -> str:
    begins, close = year_from(sessions["day"]), float(sessions["close"].iloc[-1])
    year = sessions.iloc[begins:]
    high, low = float(year["high"].max()), float(year["low"].min())
    since = "of the past 52 weeks" if begins else f"since {long_day(year['day'].iloc[0])}"
    from_high, above_low = (1 - close / high) * 100, (close / low - 1) * 100
    if from_high < 0.05 or above_low < 0.05:
        return f"That is its {'highest' if from_high < 0.05 else 'lowest'} price {since}."
    return f"It is {from_high:.1f}% below its highest price {since} ({money(high, ticker)}) and {above_low:.1f}% above its lowest ({money(low, ticker)})."


def _nifty(shares: list[tuple[str, str]], asked: Asked, days: int, words: str = "in that time") -> str:
    if not all(ticker.endswith((".NS", ".BO")) for ticker, _ in shares):
        return ""
    try:
        move = _move(_until_now("^NSEI", days)[0], asked)
    except Exception as exc:  # noqa: BLE001 - the share's own numbers still answer
        print(f"[ShareMoves] no prices of the Nifty: {exc}")
        return ""
    return "" if move is None else f"{at_the_start(index_name('^NSEI'))} {moves_said([(move, words)])}."


_YES_OR_NO = re.compile(r"^(?:so |and |hey |hi |ok |then )*(?:is|are|was|did|has|have)\b", re.IGNORECASE)


def _premise(question: str, name: str, move: float) -> tuple[str, str]:
    """What comes first where the question names a direction, and what the next sentence calls the share."""
    up, down = bool(SAYS_UP.search(question)), bool(SAYS_DOWN.search(question))
    if up == down:
        return "", at_the_start(name)
    right = move * (1 if up else -1) >= 0.05
    if _YES_OR_NO.match(question):
        return "Yes. " if right else "No. ", at_the_start(name)
    return ("", at_the_start(name)) if right else (f"{at_the_start(name)} has not {'risen' if up else 'fallen'}. ", "It")


def _one(question: str, ticker: str, name: str, asked: Asked | None, only_price: bool, days: int) -> str | None:
    sessions, on = _until_now(ticker, days)
    if len(sessions) < 2:
        return None
    if asked and asked.first and not asked.last and asked.first.isoformat() >= str(sessions["day"].iloc[-1]):
        asked = None  # "This year", on its first morning.
    price, day, first = money(sessions["close"].iloc[-1], ticker), long_day(sessions["day"].iloc[-1]), str(sessions["day"].iloc[0])
    stands = f"is at {price} now" if on else f"closed at {price} on {day}"

    if asked and asked.last:  # A month, a year or a day that is over.
        when = lookup.When(asked.last if not asked.words else asked.first + timedelta(days=1), asked.last)
        said, scale = lookup.price_of(ticker, when, sessions, name), lookup.on_todays_scale(ticker)
        if asked.words:
            more = _nifty([(ticker, name)], asked, days)
        else:
            until = sessions[sessions["day"] <= asked.last.isoformat()]
            more = f"It {moves_said([(_move(until, _span('day')), 'that day')])}." if len(until) > 1 else ""
        return f"{said.removesuffix(scale)} {more}".rstrip() + scale

    if not asked:
        moved = _move(sessions, _span("day")) or 0.0
        lead, it = _premise(question, name, moved)
        said = [f"{lead}{it} {stands}. So far today it {moves_said([(moved, '')]).strip()}." if on else f"{lead}{it} {moves_said([(moved, f'on {day}')])} and closed at {price}."]
        row = _row(sessions, [_span("week"), _span("month"), _span("year")])
        said += [f"It {row}."] if row else []
        if only_price:
            return " ".join(said)
        beside = next((span for span in ("year", "month") if _move(sessions, _span(span)) is not None), None)
        nifty = _nifty([(ticker, name)], _span(beside), days, "over that year" if beside == "year" else "over that month") if beside else ""
        return " ".join(filter(None, [*said, nifty, _place_in_the_year(sessions, ticker)]))

    move, lead = _move(sessions, asked), ""
    if move is None:  # It was not listed yet.
        lead, asked = f"The prices we hold for {name} start on {long_day(first)}. ", Asked(f"since {long_day(first)}", first=date.fromisoformat(first))
        move = _move(sessions, asked)
    premise, it = _premise(question, name, move)
    said = [f"{lead}{premise}{it} {moves_said([(move, asked.words)])} and {stands}.", _nifty([(ticker, name)], asked, days)]
    days = (date.fromisoformat(sessions["day"].iloc[-1]) - asked.start(sessions)).days
    row, it = _row(sessions, _shorter(days)), "The share" if said[1] else "It"
    return " ".join(filter(None, [*said, f"{it} {row}." if row else "", _place_in_the_year(sessions, ticker), "Dividends are not counted." if days > 150 else ""]))


def _the_better_one(question: str, moves: dict[str, float]) -> tuple[str, str]:
    """ "Yes. " or "No. " where a question asks for that, and which of them did better."""
    order = sorted(moves, key=moves.get, reverse=True)
    ahead = moves[order[0]] - moves[order[1]] >= 0.05
    verdict = "They did about the same." if len(moves) == 2 and not ahead else f"{order[0]} did better." if len(moves) == 2 else f"{order[0]} did best and {order[-1]} worst."
    if not _YES_OR_NO.match(question):
        return "", verdict
    first = next(iter(moves))
    worse = bool(re.search(r"\bworse\b", question, re.IGNORECASE))
    return "Yes. " if ahead and first == (order[-1] if worse else order[0]) else "No. ", verdict


def _several(question: str, shares: list[tuple[str, str]], asked: Asked | None, days: int, beside: bool) -> str | None:
    if asked and asked.last and not asked.words:  # A single day.
        asked = asked._replace(words=f"on {long_day(asked.last)}", first=asked.first - timedelta(days=1))
    prices = {name: _until_now(ticker, days)[0] for ticker, name in shares}
    said = []
    for span in [asked] if asked else [_span("month"), _span("year")]:
        moves = {name: _move(sessions, span) for name, sessions in prices.items()}
        known = {name: move for name, move in moves.items() if move is not None}
        if len(known) < 2:
            continue
        lead, verdict = _the_better_one(question, known) if beside else ("", "")
        each = market.in_a_list([f"{name} {moves_said([(move, '')]).strip()}" for name, move in known.items()])
        said.append(" ".join(filter(None, [f"{'' if said else lead}{span.words[0].upper()}{span.words[1:]} {each}.", verdict, _nifty(shares, span, days)])))
        said += [f"{name} has no prices from that far back." for name, move in moves.items() if move is None]
    return " ".join([*said, "Dividends are not counted."]) if said else None


def how_it_is(ticker: str, name: str) -> str | None:
    """The last day, the last week, month and year of a share, and where it stands in that year."""
    return _one("", ticker, name, None, False, 1095)


def shares_did(question: str, shares: list[tuple[str, str]]) -> Said | None:
    """The answer to "How has it done this year?" for each share (ticker and name) that the question says "it" for.
    None for every other question."""
    asks = _asks_that(question)
    if not asks or (asks == "beside" and len(shares) < 2):
        return None
    asked = _time_meant(_in_so_many(question))
    if asked and asked.first and asked.first >= lookup.today():
        return None
    days = min(max(1095, (lookup.today() - asked.first).days + 40), 9000) if asked and asked.first else 1095
    text = _several(question, shares, asked, days, asks == "beside") if len(shares) > 1 else _one(question, *shares[0], asked, asks == "price", days)
    if not text:
        return None
    code = shares[0][0].split(".")[0]
    return Said(text, [f"Is {code} expensive compared with its sector?", f"Current RSI and 50-day average for {code}", f"Backtest: buy {code} when RSI crosses below 30, sell when it crosses 70"])
