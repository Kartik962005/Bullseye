"""Reads a trading rule out of a sentence: "buy when RSI falls below 30, sell at 70, 8% stop".

Usual wording is read here, part by part. Where one part is not understood, the whole
sentence goes to a language model instead, so that nothing the user typed is dropped.
What neither can read is refused with a reason: a rule is never made up."""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

from app.services import llm_client
from app.strategies.expression_guard import validate_expression

# Taken when a sentence names no size, and shown to the user as part of the rule.
USUAL_STOP, USUAL_TARGET, USUAL_HOLD = 8.0, 10.0, 5

_NUMBERS = {
    "two hundred": "200", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "ten": "10", "twelve": "12", "fifteen": "15", "twenty": "20", "thirty": "30", "fifty": "50", "hundred": "100",
}  # fmt: skip
_FALLS = r"(?:falls?|fell|fallen|falling|drops?|dropped|dropping|down|declin\w+|los(?:es?|ing|t)|dips?|dipped|slips?|correct(?:s|ed|ion)|crash\w*|decreas\w+)"
_RISES = r"(?:rises?|rose|risen|rising|up|gain\w*|jump\w*|surg\w+|rall(?:y|ies|ied)|climb\w*|bounc\w+|recover\w*|increas\w+|higher)"
_PASSES = rf"(?:{_FALLS}|{_RISES}|cross\w*|goes|go|going|went|gone|mov(?:es?|ed|ing)|breaks?|broken?|gets?|got|turn(?:s|ed)?|reclaim(?:s|ed)?|reach\w*|hits?|touch\w*)"
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday")
_LENGTH = {"day": 1, "session": 1, "week": 5, "month": 21, "year": 252}
_AVERAGE = re.compile(
    r"\b(?P<kind>[sed]?ma)[\s-]*(?P<days>\d{1,3})\b"
    r"|\b(?P<days_>\d{1,3})[\s-]*(?:(?:trading )?days?'?[\s-]*)?(?P<kind_>(?:simple |exponential )?(?:moving )?averages?|[sed]?ma)\b"
)
# What a part of a sentence can be about. Two at once are too much for one condition.
_TOPICS = {
    "rsi": re.compile(r"\b(?:rsi|oversold|overbought)\b"),
    "macd": re.compile(r"\bmacd\b"),
    "volume": re.compile(r"\bvolumes?\b"),
    "average": re.compile(r"\b(?:averages?|[sed]?ma|golden cross|death cross)\b|\b[sed]ma\d|\d[sed]ma\b"),
    "band": re.compile(r"\bbollinger|\bbands?\b"),
    "gap": re.compile(r"\bgap(?:s|ped)?\b|\bopens?\b[^.]*\b(?:higher|lower|above|below|up|down)\b"),
    "edge": re.compile(r"\b(?:support|resistance|highs?|lows?|breakouts?)\b"),
    "row": re.compile(r"\b(?:consecutive|straight|successive|in a row|candles?|(?:red|green) (?:days?|sessions?)|days? of (?:falls|falling|losses|declines|gains|rises))\b"),
    "weekday": re.compile(r"\b(?:" + "|".join(_DAYS) + r")s?\b"),
}
_SAYS_SOMETHING = re.compile(
    r"\d|[<>]|\b(?:when|if|is|are|has|have|becomes|after|before|once|whenever|near|trend\w*|stochastic\w*|adx|cci|atr|vwap|obv|mfi|"
    r"supertrend|ichimoku|fibonacci|pivot\w*|results|earnings|news|dividends?|" + "|".join(_DAYS) + rf")\b|\b{_PASSES}\b"
)
_JUST_ASKING = re.compile(r"^(?:does|do|did|is (?:it|this|that)|was|would|will|how|what|which|why|tell|show|please|can|could|should)\b")


# Every word of a sentence must be one that is taken into account, or one that changes nothing.
# "Weekly RSI", "in an uptrend" and "when the Nifty falls" are not, so they go to the model.
_COMMON = frozenset("""
a an the of to in on at by for with from as and or but so if when whenever once after soon is are was were be been has have had
do does did doing done make makes making made can could would should may might i we you me my our your it its that this these those
there which what how who only again still stays stay remains instead add adding change changed replace switch
any all every each some just also then than back please tell show find give try check see know want like use using take put
set let run test tests testing tested backtest backtested backtesting simulate scan strategy strategies rule rules idea system
method trade trades trading signal signals work works worked working well good best better profitable money perform performs
performed happen happens happened stock stocks share shares company companies nse bse india indian listed price prices value time
times day days daily session sessions past historically close closes closed closing more less higher lower above over below under
beneath greater equal exactly today
""".split())
_OF_A_TOPIC = {
    "rsi": "rsi relative strength index oversold overbought zone territory region area level levels mark line period periods until till",
    "macd": "macd signal line bullish bearish crossover crossovers positive negative zero histogram indicator until till",
    "volume": "volume volumes usual normal average averages twice double triple thrice x spike spikes surge high heavy huge big unusual unusually sudden",
    "average": "average averages moving simple exponential sma ema dma ma golden death cross crossover crossovers line until till",
    "band": "bollinger band bands upper lower middle mid line until till",
    "gap": "gap gaps gapped open opens opened opening up down previous last",
    "edge": "support resistance high highs low lows breakout breakouts breakdown new fresh week weeks month months year yearly one record recent previous prior last yesterday level levels until till",
    "row": "consecutive straight successive row red green candle candles negative positive bullish bearish falls falling losses declines gains rises",
    "weekday": " ".join((*_DAYS, *(f"{day}s" for day in _DAYS), "morning", "open", "opening")),
    "": "big sharp sharply steep large huge heavy major single one week weeks weekly month months monthly year yearly last past previous correction crash dip dips fall drop rise jump rally",
}
_OF_A_TOPIC = {topic: frozenset(words.split()) for topic, words in _OF_A_TOPIC.items()}


def _unknown(said: str, topics: set[str]) -> set[str]:
    words = {word.removesuffix("'s").strip("'") for word in re.findall(r"[a-z']+", said)}
    known = _COMMON.union(*(_OF_A_TOPIC[topic] for topic in topics or {""}))
    return {word for word in words - known if word and not re.fullmatch(_PASSES, word)}


class _Found(NamedTuple):
    test: str  # the condition as an expression
    undo: str = ""  # what usually ends such a trade, where the sentence does not say


def _plain(text: str) -> str:
    said = re.sub(r"\s+", " ", text.lower().replace("’", "'"))
    said = re.sub(r"\b(" + "|".join(_NUMBERS) + r")\b", lambda word: _NUMBERS[word[1]], said)
    said = re.sub(r"\bone(?=[\s-]*(?:day|week|month|year|percent|per cent|%))", "1", said)
    said = re.sub(r"(\d)\s*(?:%|(?:percent|per cent|pct|percnt|prcnt)\b)", r"\1% ", said)
    said = re.sub(r"\bat ?least (\d+(?:\.\d+)?%)|(\d%)\s+(?:or (?:more|higher|above|greater|over)|plus)\b", lambda m: m[1] or m[2], said)
    said = re.sub(r"\bcons\w*c\w*t\w*ve\w*\b", "consecutive", said)
    said = said.replace("from below", "above").replace("from above", "below")
    said = re.sub(r"\bbuy[\s-]and[\s-]hold(?:ing)?\b", "holding", said)
    said = re.sub(r"\b\d+ (?:shares?|units?|lots?)\b(?: of)?", " ", said)
    return re.sub(r"\s+", " ", said).strip()


# ── Stops, targets, holding times and the length of the test ─────────────────
_PCT = r"(\d+(?:\.\d+)?)%"
_STOP = r"(?:trailing )?(?:stop[\s-]?loss(?:es)?|stop|sl|safety net)"
_PAID = r"(?:(?:the|my) )?(?:purchase|buy|buying|entry|cost|bought)"
_AWAY = r"(?:\b(?:the|a|an|my|its?|this|that|to|at|of|with|and|or|on|then|when|if|once|after|is|goes|sell|exit|book) )*"
_TARGET = r"(?:profit[\s-]target|target|take[\s-]?profit|profit[\s-]booking|tp)"
_TIMES = r"(day|session|week|month|year)s?"
_LIMITS: list[tuple[str, str]] = [
    ("stop_pct", rf"{_PCT} (?:trailing )?{_STOP}\b"),
    ("stop_pct", rf"{_AWAY}{_PCT} (?:below {_PAID}(?: price)?|loss)\b"),
    ("stop_pct", rf"\b{_STOP}\b[^\d%;,.]{{0,25}}{_PCT}"),
    ("take_profit_pct", rf"{_AWAY}{_PCT} (?:{_TARGET}|profits?|above {_PAID}(?: price)?)\b"),
    ("take_profit_pct", rf"\b(?:{_TARGET}|profits?)\b[^\d%;,.]{{0,15}}{_PCT}"),
]
_HOLDS = [
    rf"\b(?:hold(?:ing|s)?|held|keep(?:ing)?)\b(?: (?:it|them|on|for|the (?:share|stock)s?|at most|up to|about|a max(?:imum)? of))* (\d+|a|1)[\s-](?:trading )?{_TIMES}\b",
    rf"\b(?:sell(?:ing)?|exit(?:ing)?|sold)\b(?: (?:it|them|the (?:share|stock)s?))? (?:after|in|within) (\d+|a|1) (?:trading )?{_TIMES}\b(?! (?:in|of|low|high|down|up|straight|below|above|that|which|when|where|with|if))",
    rf"\b(\d+|a) (?:trading )?{_TIMES} (?:later|afterwards)\b",
    rf"\b(?:sell(?:ing)?|exit(?:ing)?)\b(?: (?:it|them))?(?: (?:on|at))? (the )?next {_TIMES}\b(?:'s (?:open|close))?",
]
_SAME_DAY = re.compile(
    r"\b(?:sell(?:ing)?|exit(?:ing)?|square(?: off)?)\b(?: (?:it|them))? (?:on |at |by |in |before )*(?:the )?(?:same day(?:'s close)?|end of (?:the )?day|day'?s close|close(?: of (?:the )?(?:same )?day)?|market close|evening)\b"
)
_OVER = re.compile(
    r"\b(?:(?:over|in|for|during|within|using|on|across|of) )?(?:the )?(?:last|past|previous) (?:(\d+) )?(?:trading )?(year|month|day|session)s?\b(?: of (?:data|prices|history))?"
    r"|\b(since|in|during|for)(?: the year| january)? (20\d\d)\b"
)


def _limits_in(said: str) -> tuple[dict[str, Any], str]:
    """The stop, the target and the holding time in a plain sentence, and what is left of it."""
    found: dict[str, Any] = {}

    def take(match: re.Match[str] | None) -> None:
        nonlocal said
        if match:  # A number has one job. "Sell after 5 days or when ...": what follows is about selling too.
            sells = _SELLS.search(match[0]) or re.match(r"[\s,;]*or\b", said[match.end() :])
            said = f"{said[: match.start()]} ; {'sell ; ' if sells else ''}{said[match.end() :]}"

    trailing = "trailing" in said
    for name, pattern in _LIMITS:
        match = None if name in found else re.search(pattern, said)
        if match:
            found[name] = float(match.group(1))
            take(match)
    for name, word, usual in (("stop_pct", _STOP, USUAL_STOP), ("take_profit_pct", _TARGET, USUAL_TARGET)):
        match = re.search(rf"\b(?:with|add|use|put|and|a|an|the) (?:\w+ )?{word}\b", said)
        if match and name not in found:
            found[name] = usual
            take(match)
    if trailing and "stop_pct" in found:
        found["trailing"] = True
    match = _SAME_DAY.search(said)
    if match:
        found["hold_days"] = 0
        take(match)
    for pattern in _HOLDS:
        match = None if "hold_days" in found else re.search(pattern, said)
        if match:
            many = match.group(1) or "1"
            found["hold_days"] = max(1, (int(many) if many.isdigit() else 1) * _LENGTH[match.group(2)])
            take(match)
    return found, said


def limits_of(text: str) -> dict[str, Any]:
    """The stop, the target and the holding time that a sentence names."""
    return _limits_in(_plain(text))[0]


def has_condition(text: str) -> bool:
    """Whether a text names something that a price chart can show, such as "RSI below 30" or "falls 5%"."""
    said = _over_in(_plain(text))[1]
    if re.search(r"\b(?:jump|spik|surg|rall|bounc|recover|crash|dip)\w*\b|\bweak", said):
        return True
    return any(topic.search(said) for topic in _TOPICS.values()) or any(_move(part) for part in re.split(r"[,;.?!](?!\d)|\b(?:and|or|then|sell\w*|buy\w*|with)\b", said))


def _over_in(said: str) -> tuple[dict[str, int] | None, str]:
    """How far back a test should go, and the sentence without it. "In the last 5 days" is part of a condition."""
    match = _OVER.search(said)
    if not match:
        return None, said
    many, unit, how, year = int(match.group(1) or 1), match.group(2), match.group(3), match.group(4)
    if unit in {"day", "session"} and many < 30:
        return None, said
    if unit in {"month", "year"} and re.search(rf"{_PCT}\s*$", said[: match.start()]) and re.match(r"\s*(?:over|in|during|within)\b", match[0]):
        return None, said  # "Fell 20% in the last year" is a condition.
    over = {"since" if how == "since" else "year": int(year)} if year else {"sessions": many} if unit in {"day", "session"} else {f"{unit}s": many}
    return over, f"{said[: match.start()]} ; {said[match.end() :]}"


# ── One condition ────────────────────────────────────────────────────────────
def _side(said: str) -> str | None:
    """Which side of a line is meant: "below", "above", or None where the words do not say."""
    low = re.search(r"\b(?:below|under|beneath|less than|lower than)\b|<", said)
    high = re.search(r"\b(?:above|over|more than|greater than|higher than|exceeds?)\b|>", said)
    if not low and not high:
        low = re.search(rf"\b(?:{_FALLS}|bearish\w*|negative|breakdown)\b", said)
        high = re.search(rf"\b(?:{_RISES}|bullish\w*|positive|breakout|reclaims?|cross\w*)\b", said)
    return None if bool(low) == bool(high) else "below" if low else "above"


def _passes(line: str, side: str, other: str, now: bool) -> str:
    """`line` below or above `other`; with `now`, on the first such day only."""
    sign, before = ("<", ">=") if side == "below" else (">", "<=")
    first = f"({line} {sign} {other})"
    the_day_before = f"{other}.shift(1)" if "df" in other else other
    return f"{first} & ({line}.shift(1) {before} {the_day_before})" if now else first


def _with_undo(line: str, side: str, other: str, now: bool, back: str | None = None) -> _Found:
    return _Found(_passes(line, side, other, now), _passes(line, "above" if side == "below" else "below", back or other, now))


def _line_of(kind: str, days: int) -> str | None:
    if not 2 <= days <= 250:
        return None
    if kind.startswith("e"):
        return f"df['EMA_{days}']" if days in {9, 20, 50} else f"df['close'].ewm(span={days}, adjust=False).mean()"
    return f"df['SMA_{days}']" if days in {5, 10, 20, 50, 200} else f"df['close'].rolling({days}).mean()"


def _span(said: str) -> tuple[int | None, str]:
    """The trading days that a stretch of time covers ("in a week" is 5), and the words without it."""
    match = re.search(r"\b(\d+)[\s-]*(?:trading )?(day|session|week|month|year)s?\b", said)
    if match:
        return int(match[1]) * _LENGTH[match[2]], said.replace(match[0], " ", 1)
    match = re.search(r"\b(day|daily|today|session|single|week|weekly|month|monthly|year|yearly)\b", said)
    if not match:
        return None, said
    length = {"w": 5, "m": 21, "y": 252}.get(match[1][0], 1)
    return length, said.replace(match[0], " ", 1)


def _move(said: str) -> tuple[str, float, bool, int | None] | None:
    """A rise or a fall in %: its direction, its size, whether that size itself counts, and the days it is measured over."""
    size = re.search(_PCT, said)
    if re.search(r"\b(?:from|average|buying|entry|purchase|profits?|returns?|margin|growth|yield)\b", said):
        return None
    span, rest = _span(said.replace(size[0], " ", 1) if size else said)
    low, high = re.search(rf"\b{_FALLS}\b", rest), re.search(rf"\b{_RISES}\b", rest)
    if bool(low) == bool(high) or re.search(r"\d", rest):
        return None
    side = "below" if low else "above"
    if size:
        return side, float(size[1]), not re.search(r"\b(?:more than|over|above|beyond)\b|>", rest), span
    if re.search(r"\b(?:big|sharp|steep|large|huge|heavy|major|crash\w*)\b", rest):
        return side, 5.0, True, span or 1
    return (side, 5.0, True, span or 5) if re.search(r"\bdips?\b", rest) else None


def _moved(side: str, size: float, or_equal: bool, days: int) -> _Found:
    named = {1: "day_return", 5: "week_return", 21: "month_return"}.get(days)
    line = f"df['{named}']" if named else f"(df['close'].pct_change({days}) * 100)"
    return _Found(f"({line} {'<' if side == 'below' else '>'}{'=' if or_equal else ''} {'-' if side == 'below' else ''}{size:g})")


def _condition(said: str) -> _Found | None:
    """One condition in usual wording. None where it is not understood in full."""
    said = re.sub(r"\b([sed]?ma) ?\( ?(\d+) ?\)", r"\1 \2", said)
    said = re.sub(r"\brsi ?(?:\( ?(\d+) ?\)|-(\d+)\b|(\d+)(?= ?(?:is\b|[<>]|above|below|over|under|" + _PASSES + r")))", lambda m: f"{m[1] or m[2] or m[3]}-day rsi", said)
    said = re.sub(r"(?<=macd) ?\( ?12 ?, ?26 ?(?:, ?9 ?)?\)|(?<=bands) ?\( ?20 ?, ?2 ?\)", "", said)
    topics = {name for name, pattern in _TOPICS.items() if pattern.search(said)}
    if topics == {"volume", "edge"} and not re.search(r"\d|\b(?:support|resistance|breakouts?|breakdown|week|month|year|day)\b", said):
        topics = {"volume"}  # "High volume" is no new high.
    if _unknown(said, topics):
        return None
    now = bool(re.search(rf"\b{_PASSES}\b", said))
    side = _side(said)
    numbers = re.findall(r"\d+(?:\.\d+)?%?", said)

    if topics == {"average"} and re.search(r"\babove all\b", said) and not numbers:
        lines = ("SMA_50", "SMA_200", "EMA_20", "EMA_50")
        return _Found(" & ".join(f"(df['close'] > df['{name}'])" for name in lines), "(df['close'] < df['SMA_50']) | (df['close'] < df['EMA_20'])")
    if topics == {"average"} and re.search(r"\b(?:golden|death) cross", said):
        return _with_undo("df['SMA_50']", "above" if "golden" in said else "below", "df['SMA_200']", True) if not numbers else None

    if topics == {"average"}:
        lines = [_line_of(m["kind"] or m["kind_"], int(m["days"] or m["days_"])) for m in _AVERAGE.finditer(said)]
        beside = re.findall(r"\d+(?:\.\d+)?%?", _AVERAGE.sub(" ", said))
        side = _side(_AVERAGE.sub(" ", said))
        if not lines or not all(lines) or len(lines) > 2 or not side or len(beside) > (len(lines) == 1):
            return None
        if len(lines) == 2:
            return _with_undo(lines[0], side, lines[1], now)
        if not _side(said[: _AVERAGE.search(said).start()]):  # "The 50-day average is rising" is about the average itself.
            return None
        if beside:
            if not beside[0].endswith("%"):
                return None
            far = 1 + float(beside[0][:-1]) / 100 * (-1 if side == "below" else 1)
            return _with_undo("df['close']", side, f"{lines[0]} * {far:g}", False, back=lines[0])
        return _with_undo("df['close']", side, lines[0], now)

    if topics in ({"volume"}, {"volume", "average"}):
        words = {"twice": 2.0, "double": 2.0, "triple": 3.0, "thrice": 3.0}
        times = re.search(r"\b(\d+(?:\.\d+)?) ?(?:x|times)\b", said)
        many = float(times[1]) if times else next((n for word, n in words.items() if re.search(rf"\b{word}\b", said)), None)
        rest = [n for n in re.findall(r"\d+(?:\.\d+)?%?", re.sub(r"\b20[\s-]*days?\b", " ", said)) if not times or n != times[1]]
        if rest or side == "below" or re.search(r"\blow\b", said):
            return None
        if many is None:
            many = 2.0 if re.search(r"\b(?:spikes?|surges?|jumps?|high|heavy|huge|big|unusual\w*|sudden)\b", said) else 1.0 if side and "average" in topics else None
        return _Found(f"(df['vol_ratio'] > {many:g})") if many else None

    if topics == {"macd"} and not numbers:
        if "histogram" in said:
            return _with_undo("df['MACD_hist']", side, "0", now) if side and re.search(r"\bzero\b|\bpositive\b|\bnegative\b", said) else None
        if re.search(r"\bzero\b|\bpositive\b|\bnegative\b", said):
            return _with_undo("df['MACD']", side, "0", now) if side else None
        return _with_undo("df['MACD']", side or "above", "df['MACD_signal']", True) if re.search(r"\bsignal|cross|bullish|bearish|strategy", said) else None

    if topics == {"rsi"}:
        days = re.search(r"\b(\d{1,2})[\s-](?:trading )?(?:day|period)s? (?=rsi)", said)
        line = f"df['RSI_{days[1] if days else 14}']"
        numbers = re.findall(r"\d+(?:\.\d+)?%?", said.replace(days[0], "", 1) if days else said)
        if days and not 2 <= int(days[1]) <= 50:
            return None
        if not numbers and re.search(r"\bstrategy\b", said) and not re.search(r"\bover(?:sold|bought)\b", said):
            return _Found(_passes(line, "below", "30", True), _passes(line, "above", "70", True))
        if not numbers and "oversold" in said:
            leaves = re.search(rf"\b(?:from|out of|leaves|exits|{_RISES})\b", said)
            return _Found(_passes(line, "above", "30", True) if leaves else _passes(line, "below", "30", now), _passes(line, "above", "70", False))
        if not numbers and "overbought" in said:
            return _with_undo(line, "above", "70", now, back="50")
        if len(numbers) != 1 or numbers[0].endswith("%"):
            return None
        level = float(numbers[0])
        if not side or re.search(r"\b(?:reach\w*|hits?|touch\w*)\b", said) and not re.search(r"\b(?:below|above|under|over)\b", said):
            side = "above" if "cross" in said or level > 50 else "below"
        if side == "below" or level <= 40:
            return _Found(_passes(line, side, f"{level:g}", now), _passes(line, "above", "70", False))
        return _with_undo(line, side, f"{level:g}", now, back=f"{min(level, 50):g}")

    if topics in ({"band"}, {"band", "edge"}) and not numbers and not re.search(r"\b(?:highs?|lows?|support|resistance)\b", said):
        side = _side(re.sub(r"\b(?:lower|upper|middle|mid)\b", " ", said))
        band = next((name for name in ("middle", "mid", "lower", "upper") if re.search(rf"\b{name}\b", said)), "lower" if side == "below" else "upper")
        side = side or {"lower": "below", "upper": "above"}.get(band)
        if not side or re.search(r"\b(?:bounc\w+|touch\w*|squeeze\w*|width)\b", said):
            return None
        line = {"lower": "df['BBL']", "upper": "df['BBU']"}.get(band, "df['BBM']")
        return _with_undo("df['close']", side, line, now, back="df['BBM']")

    if topics == {"gap"}:
        side = "below" if re.search(r"\b(?:down|lower|below)\b", said) else "above" if re.search(r"\b(?:up|higher|above)\b", said) else None
        if not side or len(numbers) > 1 or numbers and not numbers[0].endswith("%"):
            return None
        if not numbers:
            return _Found(f"(df['gap_{'up' if side == 'above' else 'down'}'] == True)")
        far = 1 + float(numbers[0][:-1]) / 100 * (-1 if side == "below" else 1)
        return _Found(f"(df['open'] {'<=' if side == 'below' else '>='} df['prev_close'] * {far:g})")

    if topics == {"row"}:
        count = re.search(r"\b(\d+)(?!%)\b", said)
        many = int(count[1]) if count else 1
        size = re.search(_PCT, said)
        low, high = re.search(rf"\b(?:{_FALLS}|red|negative|bearish)\b", said), re.search(rf"\b(?:{_RISES}|green|positive|bullish)\b", said)
        if not 1 <= many <= 10 or bool(low) == bool(high) or len(numbers) > bool(count) + bool(size) or (many == 1 and not re.search(r"\bcandle|\b(?:red|green)\b", said)):
            return None
        if size:
            test = f"df['day_return']{{}} {'<=' if low else '>='} {'-' if low else ''}{float(size[1]):g}"
        elif "candle" in said:
            test = f"df['is_{'red' if low else 'green'}']{{}} == 1"
        else:
            test = f"df['day_return']{{}} {'<' if low else '>'} 0"
        return _Found(" & ".join(f"({test.format(f'.shift({i})' if i else '')})" for i in range(many)))

    if topics == {"edge"}:
        if "%" in said or re.search(r"\b(?:near|close to|within|from|off|bounc\w+|holds?)\b", said):
            return None
        low = bool(re.search(r"\b(?:support|lows?|breakdown)\b", said))
        if low and re.search(r"\b(?:resistance|highs?|breakouts?)\b", said) or side and (side == "below") != low:
            return None
        if re.search(r"\ball[\s-]time\b", said):
            return _Found("(df['close'] > df['high'].expanding().max().shift(1))", "(df['close'] < df['low'].rolling(50).min().shift(1))") if not low else None
        days, rest = _span(said.replace("52", "52 ", 1)) if "52" in said else _span(said)
        if re.search(r"\b(?:previous|prior|last|yesterday'?s?)\b", said) and days in {None, 1}:
            return _Found(f"(df['close'] {'<' if low else '>'} df['prev_{'low' if low else 'high'}'])")
        days = 252 if days == 260 else days or (20 if re.search(r"\b(?:support|resistance|breakouts?)\b", said) else None)
        if not days or not 2 <= days <= 252 or re.search(r"\d", rest):
            return None
        out = max(5, min(days, 100) // 2)  # A new high is held until a shorter low, as breakout traders do.
        if low:
            return _Found(f"(df['close'] < df['low'].rolling({days}).min().shift(1))")
        return _Found(f"(df['close'] > df['high'].rolling({days}).max().shift(1))", f"(df['close'] < df['low'].rolling({out}).min().shift(1))")

    if topics == {"weekday"} and not numbers and "clos" not in said:  # Trades are made at the open.
        named = [i for i, day in enumerate(_DAYS) if day in said]
        return _Found(f"(df['date'].dt.weekday == {named[0]})") if len(named) == 1 else None

    if not topics:
        move = _move(said)
        if move:
            side, size, or_equal, days = move
            return _moved(side, size, or_equal, days or 1) if (days or 1) <= 252 else None
    return None


# ── A whole sentence ─────────────────────────────────────────────────────────
_BUYS = re.compile(r"\b(?:buy(?:ing|s)?|bought|enter(?:ing|s)?|entry|go(?:ing)? long|purchas(?:e[sd]?|ing)|accumulat(?:e|ing))\b")
_SELLS = re.compile(r"\b(?:hold(?:ing)?(?: it| them)? (?:until|till)|sell(?:ing|s)?|sold|exit(?:ing|s)?|book(?:ing)?(?! value)|squar(?:e|ing)[ -]?off|get(?:ting)? out|close (?:the |my |your )?(?:position|trade))\b")
_SHORT = re.compile(r"\b(?:short[\s-]?sell(?:ing|s)?|(?:go(?:ing)? )?short(?:ing|s|ed)?\b(?![\s-]*(?:term|lived|list|squeeze|cover))|cover (?:when|at|if))")


_BACK_AGAIN = re.compile(
    r"(?:(?:when|if|once|after|as soon as|it|the|price|that|this|then|is|does|goes|falls?|drops?|comes?|cross(?:es)?|moves?|closes?|breaks?|rises?|above|below|under|over|back|again|down|up|"
    r"opposite|reverse[sd]?|happens|on|at|signal|crossover)\b[ ,;]*)+"
)


def _halves(said: str) -> tuple[str, str]:
    """The words about buying and the words about selling."""
    buy, sell = _BUYS.search(said), _SELLS.search(said)
    if buy and sell and buy.start() > sell.start():
        return said[buy.end() :], said[sell.end() : buy.start()]
    end = sell.start() if sell else len(said)
    bought, before = said[buy.end() if buy else 0 : end], said[: buy.start()] if buy else ""
    if not _parts(bought) and _parts(before):  # "When RSI falls below 30 buy TCS".
        bought = before
    return bought, said[sell.end() :] if sell else ""


def _parts(said: str) -> list[str]:
    """The parts of a half that say something, without names, politeness and "does it work?"."""
    return [part for part in _pieces(said) if _says_something(part)]


def _pieces(said: str) -> list[str]:
    joined = r"[,;.](?!\d)|&|\b(?:and|while|but|plus|then)\b|\b(?:with|on|at) (?=(?:\w+ )?volumes?\b)|\bwith (?=(?:\w+ )?(?:rsi|macd|price)\b)"
    return [part.strip(" :-?!'\"") for part in re.split(joined, said)]


def _says_something(part: str) -> bool:
    topical = any(topic.search(part) for topic in _TOPICS.values())
    return topical or bool(_SAYS_SOMETHING.search(part)) and not (_JUST_ASKING.search(part) and not re.search(r"\d", part))


def _leaves_out(said: str) -> bool:
    """Whether a part that names no condition holds words that may still matter, such as "in a bull market"."""
    return any(_unknown(part, {"weekday"}) for part in _pieces(re.sub(r"\bor\b", ";", said)) if not _says_something(part))


_TURNS = re.compile(r"\b(?:positive|negative|zero|signal|bullish|bearish)\b")
_GOES_ON_ABOUT = {
    "rsi": re.compile(rf"(?<![\d.])\d+(?:\.\d+)?(?![\d.]*(?:\d|%|[\s-]*(?:trading )?{_TIMES}\b|[\s-]*(?:x|times|candles?)\b))"),
    "macd histogram": _TURNS,
    "macd": _TURNS,
}
_LATEST = re.compile(rf"(?:(?:when|if|once|at|in|by|for|the|it|is|has|been|held|within|after|most|latest|max(?:imum)?) )*(\d+|a) (?:trading )?{_TIMES}(?: (?:have |has )?(?:passed|later|at (?:the )?(?:latest|most)))?")


def _half(said: str, *, selling: bool = False, about: str = "") -> tuple[str, str, dict[str, Any]] | None:
    """One half of a rule: its expression, what usually ends such a trade, and the limits in it. None
    where a part is not understood. `about`: the other half was about the RSI, say, so "at 70" is too."""
    ways: list[str] = []
    undo, limits = "", {}
    for way in re.split(r"\bor\b", said):
        parts = _parts(way)
        tests = []
        for part in parts:
            topics = any(topic.search(part) for topic in _TOPICS.values())
            if about and not topics and _GOES_ON_ABOUT[about].search(part) and not re.search(r"₹|\brs\b", part):
                part = f"{about} {part}"
            latest = _LATEST.fullmatch(part) if selling and len(parts) == 1 else None
            if latest:  # "At a 12% profit or after 30 days."
                limits["hold_days"] = (int(latest[1]) if latest[1].isdigit() else 1) * _LENGTH[latest[2]]
                continue
            move = _move(part) if selling and not topics and re.search(_PCT, part) else None
            if move and move[3] is None:  # "Sell when it is up 10%": from the buying price.
                if len(parts) > 1:
                    return None
                limits["stop_pct" if move[0] == "below" else "take_profit_pct"] = move[1]
                continue
            found = _condition(part)
            if not found:
                return None
            tests.append(found.test)
            undo = undo or found.undo
        if tests:
            ways.append(" & ".join(tests))
    return " | ".join(f"({way})" if len(ways) > 1 else way for way in ways), undo, limits


def _about(said: str) -> str:
    said = said.lower().replace("macd_hist", "macd histogram")
    return next((name for name in _GOES_ON_ABOUT if name in said), "")


def _said_before(said: str, buying: str) -> bool:
    """Whether the words in front of "buy" hold something that neither half has: "The RSI is 28 now. Buy when ..."."""
    before = re.split(rf"(?:{_BUYS.pattern})|(?:{_SELLS.pattern})", said)[0]
    if before == said or before == buying:
        return False
    return any(topic.search(before) for topic in _TOPICS.values()) or bool(re.search(r"\d", before) or _unknown(before, {"weekday"}))


def read_rule(text: str) -> dict[str, Any] | None:
    """The rule in a sentence of usual wording, or None where a part of it is not understood."""
    said = _plain(text)
    if _SHORT.search(said):
        return None
    over, said = _over_in(said)
    limits, said = _limits_in(said)
    buying, selling = _halves(said)
    averages = [match[0] for match in _AVERAGE.finditer(buying)]
    if len(averages) == 1 and not _AVERAGE.search(selling):  # "... sell when it is back above the average."
        selling = re.sub(r"\b(?:(?:the|its|that|this|same) )+(?:moving )?average\b", averages[0], selling)
    if _leaves_out(f"{buying} ; {selling}") or _said_before(said, buying):
        return None
    # Every share is bought at an open, the next one after the signal.
    bought = _half(re.sub(r"\b(?:at|on) (?:the )?(?:next )?(?:(?:day|morning|session)(?:'s)? )?open(?:ing)?\b(?! price)", " ", buying), about=_about(selling))
    if not bought or not bought[0]:
        return None
    if bought[1] and _BACK_AGAIN.fullmatch(selling.strip(" ,;.?!")):  # "Sell when it crosses back below."
        side = _side(selling)
        sold = (bought[1], "", {}) if side in {None, "below" if "<" in bought[1].partition(")")[0] else "above"} else None
    else:
        sold = _half(selling, selling=True, about=_about(bought[0]))
    if not sold:
        return None
    rule = {"buy_expr": bought[0], "sell_expr": sold[0], **sold[2], **limits, **({"over": over} if over else {})}
    return _with_a_way_out(rule, bought[1])


def _with_a_way_out(rule: dict[str, Any], undo: str = "") -> dict[str, Any]:
    """The rule, with the usual end of such a trade where none was named."""
    if rule.get("sell_expr") or any(rule.get(name) is not None for name in ("stop_pct", "take_profit_pct", "hold_days")):
        return rule
    return {**rule, "assumed_exit": True, **({"sell_expr": undo} if undo else {"hold_days": USUAL_HOLD})}


# ── The language model, for other wording ────────────────────────────────────
_PROMPT = f"""
You turn a trading rule in plain words into JSON for a tester that works on one share's daily prices. The tester buys the share, sells it, and only then may buy again. It acts at the next morning's open.

Answer with JSON only:
{{"buy_expr": "", "sell_expr": "", "stop_pct": null, "trailing": false, "take_profit_pct": null, "hold_days": null, "words": "", "cannot": ""}}

- buy_expr, sell_expr: one-line pandas conditions on the columns below. sell_expr is "" when the text names no condition for selling.
- stop_pct, take_profit_pct: a stop-loss and a profit target in percent of the buying price. "Sell when it is up 10%" is a target of 10. trailing: true for a stop that follows the highest price.
- hold_days: trading days until the share is sold. "Sell after a week" is 5, "sell at the close of the same day" is 0.
- words: the whole rule in one plain sentence that begins with "Buys when". It says exactly what the other fields do, without code.
- cannot: when the text holds no rule for buying, needs what is not here (news, results, valuation, other shares, prices within a day), or sells short, leave buy_expr "" and say in one short, friendly sentence what cannot be tested. Never make up a rule.
- A well-known signal without its numbers takes the usual ones: RSI below 30 and above 70, the 50 and 200-day averages, 5% in a day for a big fall or a jump, 5% in a week for a dip or a weak share, a stop of {USUAL_STOP:g} for a safety net, a target of {USUAL_TARGET:g} for a profit target. An idea without any signal, such as "a momentum strategy", is no rule: ask in "cannot" what should start the buying.

Columns of df: open, high, low, close, volume, date; day_return, week_return, month_return (moves in %, over 1, 5 and 21 days); prev_open, prev_high, prev_low, prev_close; is_green, is_red (1 or 0); body, upper_wick, lower_wick; gap_up, gap_down (true when it opens over 1% away from the last close); vol_ratio (volume by its 20-day average), VOL_SMA_20; SMA_5, SMA_10, SMA_20, SMA_50, SMA_200, EMA_9, EMA_20, EMA_50; RSI_14, RSI_9, MACD, MACD_signal, MACD_hist, ATR_14, BBU, BBM, BBL, BB_width, STOCH_K, STOCH_D, ADX, CCI, WILLIAMS_R, OBV, MFI.
Allowed besides df['column']: comparisons, & | ~ with every comparison in parentheses, + - * /, .shift(n), .pct_change(n), .diff(n), .abs(), .rolling(n) and .ewm(span=n, adjust=False) and .expanding() followed by .mean(), .min(), .max(), .sum() or .std(), and df['date'].dt.weekday (Monday is 0), .month, .day.
Nothing may look at a later day: no negative numbers in .shift(), and no .max() of a whole column.

Crosses above 30: (df['RSI_14'] > 30) & (df['RSI_14'].shift(1) <= 30)
Near its one-year high: df['close'] >= df['high'].rolling(252).max() * 0.95

Example: "buy when it is 20% below its yearly high and starts rising, book profit at 15%"
{{"buy_expr": "(df['close'] <= df['high'].rolling(252).max() * 0.8) & (df['day_return'] > 0)", "sell_expr": "", "stop_pct": null, "trailing": false, "take_profit_pct": 15, "hold_days": null, "words": "Buys when the price is 20% or more below its one-year high and rises on the day, and sells once it is 15% above the buying price.", "cannot": ""}}
Example: "buy before good results"
{{"buy_expr": "", "sell_expr": "", "stop_pct": null, "trailing": false, "take_profit_pct": null, "hold_days": null, "words": "", "cannot": "I can only test rules on past prices and volume, not on company results."}}
""".strip()
_written: dict[str, dict[str, Any]] = {}  # Follow-ups ask for the same rule again.


def _checked(answer: str) -> dict[str, Any]:
    """The model's JSON as a rule. ValueError says what is wrong with it."""
    found = json.loads((re.search(r"\{.*\}", answer, re.DOTALL) or [""])[0])
    rule: dict[str, Any] = {name: str(found.get(name) or "").strip() for name in ("buy_expr", "sell_expr")}
    if not rule["buy_expr"]:
        return {"cannot": str(found.get("cannot") or "").strip()}
    for expression in filter(None, rule.values()):
        validate_expression(expression)
    for name, most in (("stop_pct", 95.0), ("take_profit_pct", 1000.0), ("hold_days", 2500)):
        if found.get(name) is not None and found[name] is not False:
            size = type(most)(found[name])
            if not (0 <= size <= most) or (size == 0 and name != "hold_days"):
                raise ValueError(f"{name} is out of range")
            rule[name] = size
    if found.get("trailing") and rule.get("stop_pct"):
        rule["trailing"] = True
    return {**rule, "words": str(found.get("words") or "").strip()}


def _translated(text: str) -> dict[str, Any]:
    if text in _written:
        return _written[text]
    messages = [{"role": "system", "content": _PROMPT}, {"role": "user", "content": text}]
    problem = "no answer"
    for _ in range(2):
        answer = str(llm_client.chat(messages, temperature=0.0, max_tokens=1600)["text"] or "")
        try:
            rule = _checked(answer)
        except (ValueError, TypeError, AttributeError) as exc:
            problem = str(exc)
            messages += [{"role": "assistant", "content": answer}, {"role": "user", "content": f"That cannot be used: {problem}. Send the corrected JSON only."}]
            continue
        if len(_written) >= 64:
            _written.pop(next(iter(_written)))
        _written[text] = rule
        return rule
    print(f"[Rules] no usable rule for a question: {problem}")
    return {"cannot": ""}


class NoRule(ValueError):
    """The sentence holds no rule that can be tested. Its text is for the user, and may be empty."""


def rule_of(text: str) -> dict[str, Any]:
    """The rule that a sentence describes, in the terms of rule_test."""
    rule = read_rule(text)
    if rule:
        return rule
    rule = _translated(text)
    if "cannot" in rule:
        raise NoRule(rule["cannot"])
    over = _over_in(_plain(text))[0]
    return _with_a_way_out({**rule, **({"over": over} if over else {})})


_NO_MORE = re.compile(rf"\b(?:remove|drop|without|no|take (?:off|out|away)|skip|delete)\b (?:(?:the|a|an|any|my|that|this) )?(?:({_STOP})|({_TARGET}))\b")


def drops_a_limit(text: str) -> bool:
    return bool(_NO_MORE.search(_plain(text)))


def changed_rule(rule: dict[str, Any], text: str) -> dict[str, Any]:
    """The rule after a follow-up, such as "add an 8% stop" or "sell at RSI 60 instead"."""
    said = _plain(text)
    over, said = _over_in(said)
    new = {name: value for name, value in rule.items() if name != "words"}
    if over:
        new["over"] = over
    dropped = _NO_MORE.search(said)
    if dropped:
        for name in ("stop_pct", "trailing") if dropped[1] else ("take_profit_pct",):
            new.pop(name, None)
        return _with_a_way_out(new)
    if "trailing" in said and not re.search(r"\d", said) and rule.get("stop_pct"):
        return {**new, "trailing": True}

    limits, rest = _limits_in(said)
    buying, selling = _halves(rest)
    sold = None if _leaves_out(rest) else _half(selling, selling=True, about=_about(rule["buy_expr"]))
    if not _parts(buying) and sold and (sold[0] or sold[2] or limits or over):
        limits = {**sold[2], **limits}
        replaces = "instead" in said or (rule.get("assumed_exit") and not re.search(r"\badd", said))
        other_way = sold[0] or (replaces and any(name in limits for name in ("take_profit_pct", "hold_days")))
        if other_way and not re.search(r"\b(?:also|too|as well)\b", said):
            for name in ("sell_expr", "take_profit_pct", "hold_days", "assumed_exit"):
                new.pop(name, None)
        both = [f"({way})" for way in (new.get("sell_expr"), sold[0]) if way]
        return _with_a_way_out({**new, "sell_expr": " | ".join(both) if len(both) > 1 else sold[0] or new.get("sell_expr", ""), **limits})

    ends = ("sell_expr", "stop_pct", "trailing", "take_profit_pct", "hold_days")
    so_far = json.dumps({name: rule[name] for name in ("buy_expr", *ends) if name in rule})
    found = _translated(f"The rule so far: {so_far}\nChange it as asked here, and keep everything else as it is: {text}")
    if "cannot" in found:
        raise NoRule(found["cannot"])
    same_end = rule.get("assumed_exit") and all((found.get(name) or None) == (rule.get(name) or None) for name in ends)
    kept = {name: new[name] for name in ("over",) if name in new}
    return _with_a_way_out({**found, **kept, **({"assumed_exit": True} if same_end else {})})
