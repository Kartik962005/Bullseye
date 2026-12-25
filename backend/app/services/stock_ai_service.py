"""Questions about one company, answered in words from its own prices and figures."""

import re
from statistics import median
from typing import Any

import pandas as pd

from app.services import llm_client, news_service
from app.services.data_service import get_rescaled_history
from app.services.intelligent_screener_service import nifty_multiples
from app.services.relevance_guard import LLM_RULE, OFF_TOPIC_REPLY, is_off_topic_marker
from app.services.share_finder import find_shares, index_in, index_name
from app.services.share_lookup import SECTOR_WORDS, SPANS, at_the_start, long_day, money, moves_said, number, prepared, price_of, rounded, rsi_reading, spans_meant, today, when_meant, with_indicators


def _pct_change(df: pd.DataFrame, sessions: int) -> float | None:
    if len(df) <= sessions:
        return None
    base = number(df["close"].iloc[-1 - sessions])
    last = number(df["close"].iloc[-1])
    if not base or last is None:
        return None
    return round((last / base - 1) * 100, 2)


def _market_context(df: pd.DataFrame) -> list[list[Any]]:
    """The stock's own price numbers, as label/value rows, for grounding an answer."""
    frame = with_indicators(df)
    latest = frame.iloc[-1]
    close = number(latest["close"])
    year = frame.tail(min(252, len(frame)))
    high_52 = rounded(year["high"].max())
    low_52 = rounded(year["low"].min())
    rsi = rounded(latest.get("RSI_14"), 1)
    atr = number(latest.get("ATR_14"))
    vol_ratio = None
    if number(latest.get("VOL_SMA_20")):
        vol_ratio = rounded(number(latest["volume"]) / number(latest["VOL_SMA_20"]), 2)

    def average(ma_key: str) -> str | None:
        ma = number(latest.get(ma_key))
        if not ma or close is None:
            return None
        return f"{rounded(ma)} (the price is {abs(close / ma - 1) * 100:.1f}% {'above' if close >= ma else 'below'} it)"

    macd = number(latest.get("MACD"))
    signal = number(latest.get("MACD_signal"))

    # Calendar periods, so "this year" and "in 2025" have real answers.
    latest_date = latest["date"]
    ytd = None
    this_year = frame[frame["date"].dt.year == latest_date.year]
    prior = frame[frame["date"].dt.year < latest_date.year]
    if not this_year.empty and not prior.empty and close:
        ytd = rounded((close / float(prior["close"].iloc[-1]) - 1) * 100)
    calendar_rows: list[list[Any]] = []
    for yr in (latest_date.year - 1, latest_date.year - 2):
        in_year = frame[frame["date"].dt.year == yr]
        before = frame[frame["date"].dt.year < yr]
        if len(in_year) > 150 and not before.empty:
            change = (float(in_year["close"].iloc[-1]) / float(before["close"].iloc[-1]) - 1) * 100
            calendar_rows.append([f"Return in calendar {yr}", rounded(change)])

    # How rough the ride has been over the last year.
    daily = year["close"].pct_change() * 100
    big_rows: list[list[Any]] = []
    if daily.notna().sum() > 20:
        worst_idx = daily.idxmin()
        best_idx = daily.idxmax()
        big_rows = [
            ["Biggest one-day fall (1y)", f"{rounded(daily[worst_idx])}% on {year.loc[worst_idx, 'day']}"],
            ["Biggest one-day rise (1y)", f"{rounded(daily[best_idx])}% on {year.loc[best_idx, 'day']}"],
            ["Days down more than 3% (1y)", int((daily < -3).sum())],
            ["Days up more than 3% (1y)", int((daily > 3).sum())],
        ]
        ytd_daily = this_year["close"].pct_change() * 100
        if len(ytd_daily) > 5:
            big_rows.append(["Days down more than 3% (this year)", int((ytd_daily < -3).sum())])

    rows: list[list[Any]] = [
        ["Last close", rounded(close)],
        ["As of", latest["day"]],
        ["1 week %", _pct_change(frame, 5)],
        ["1 month %", _pct_change(frame, 21)],
        ["3 months %", _pct_change(frame, 63)],
        ["6 months %", _pct_change(frame, 126)],
        ["1 year %", _pct_change(frame, 252)],
        [f"Year to date ({latest_date.year}) %", ytd],
        *calendar_rows,
        ["52-week high", high_52],
        ["52-week low", low_52],
        ["From 52-week high %", rounded((close / high_52 - 1) * 100) if close and high_52 else None],
        ["Above 52-week low %", rounded((close / low_52 - 1) * 100) if close and low_52 else None],
        ["RSI (14)", rsi],
        ["RSI reading", rsi_reading(rsi)],
        ["20-day average price", average("SMA_20")],
        ["50-day average price", average("SMA_50")],
        ["200-day average price", average("SMA_200")],
        ["MACD vs signal", None if macd is None or signal is None else ("above (bullish)" if macd >= signal else "below (bearish)")],
        ["Typical daily move (ATR %)", rounded(atr / close * 100) if atr and close else None],
        ["Volume vs 20-day avg (x)", vol_ratio],
        *big_rows,
    ]
    return [row for row in rows if row[1] is not None]


def _fundamental_context(ticker: str) -> list[list[Any]]:
    """Company and valuation figures from the daily snapshot, with sector medians."""
    try:
        from app.services.stock_snapshot_service import sector_peer_comparison, snapshot_by_ticker

        row = (snapshot_by_ticker([ticker], max_age_hours=None) or {}).get(ticker) or {}
        peers = sector_peer_comparison(ticker)
    except Exception as exc:  # noqa: BLE001 - answers still work on price data alone
        print(f"[StockAI] fundamentals unavailable for {ticker}: {exc}")
        return []
    if not row:
        return []
    medians = {m.get("key"): m.get("median") for m in (peers.get("metrics") or []) if peers.get("available")}

    def with_median(value: Any, key: str, digits: int = 2) -> Any:
        v = rounded(value, digits)
        if v is None:
            return None
        median = rounded(medians.get(key), digits)
        return f"{v} (sector median {median})" if median is not None else v

    def crore(rupees: Any) -> str | None:
        cr = (number(rupees) or 0) / 1e7
        return None if not cr else f"₹{cr / 100000:.2f} lakh crore" if cr >= 100000 else f"₹{cr:,.0f} crore"

    rows: list[list[Any]] = [
        ["Company", row.get("name")],
        ["Sector", row.get("sector")],
        ["Market cap", crore(row.get("market_cap"))],
        ["P/E (trailing)", with_median(row.get("trailing_pe"), "trailing_pe")],
        ["P/E (forward)", rounded(row.get("forward_pe"))],
        ["Price / book", with_median(row.get("price_to_book"), "price_to_book")],
        ["Return on equity %", with_median(row.get("roe"), "roe", 1)],
        ["Debt / equity", with_median(row.get("debt_to_equity"), "debt_to_equity")],
        ["Total debt", crore(row.get("total_debt"))],
        ["Cash", crore(row.get("total_cash"))],
        ["Dividend yield %", with_median(row.get("dividend_yield"), "dividend_yield")],
        ["Revenue growth % (yoy)", with_median(row.get("revenue_growth"), "revenue_growth", 1)],
        ["Profit growth % (yoy)", rounded(row.get("profit_growth"), 1)],
        ["Operating margin %", with_median(row.get("operating_margin"), "operating_margin", 1)],
        ["Profit margin %", with_median(row.get("profit_margin"), "profit_margin", 1)],
        ["Beta (vs market)", rounded(row.get("beta"))],
        ["Sector peers compared", peers.get("peer_count") if peers.get("available") else None],
    ]
    return [r for r in rows if r[1] not in (None, "")]


_THE_MARKET = re.compile(r"\b(?:than|beat\w*|versus|vs|against|like|with|outperform\w*|underperform\w*|behind|ahead of|compar\w+)\b[^.?!]{0,20}\b(?:market|index)\b", re.IGNORECASE)


def index_beside(question: str, ticker: str) -> str | None:
    """The index that a question compares a share with. For an Indian one "the market" is the Nifty 50."""
    return index_in(question) or ("^NSEI" if ticker.upper().endswith((".NS", ".BO")) and _THE_MARKET.search(question) else None)


def _comparison_context(prompt: str, current_ticker: str, known_stocks: list[dict[str, Any]] | None) -> tuple[str | None, list[list[Any]]]:
    """If the question names another stock, that stock's headline numbers. For the Nifty or the market, those of the index."""
    indian = current_ticker.upper().endswith((".NS", ".BO"))
    for other in find_shares(prompt, known_stocks)[:4]:
        if other == current_ticker.upper() or (indian and not other.endswith((".NS", ".BO"))):
            continue
        try:
            other_df = prepared(get_rescaled_history(other, days=420))
        except Exception:  # noqa: BLE001
            continue
        if other_df.empty:
            continue
        keep = {"Last close", "1 month %", "3 months %", "6 months %", "1 year %", "From 52-week high %", "RSI (14)", "200-day average price"}
        price_rows = [r for r in _market_context(other_df) if r[0] in keep or r[0].startswith("Year to date")]
        fund_rows = [r for r in _fundamental_context(other) if r[0] not in {"Sector", "P/E (forward)", "Beta (vs market)", "Sector peers compared"}]
        return other, price_rows + fund_rows
    index = index_beside(prompt, current_ticker)
    if index:
        try:
            rows = _market_context(prepared(get_rescaled_history(index, days=420)))
        except Exception:  # noqa: BLE001 - the share's own numbers still answer
            return None, []
        cost = nifty_multiples() if index == "^NSEI" else {}
        multiples = [[label, rounded(cost[name], 1)] for name, label in (("pe", "P/E of its companies together"), ("pb", "P/B of its companies together")) if name in cost]
        return index_name(index), [row for row in rows if row[0].endswith("%") and row[0][0].isdigit() or row[0].startswith("Year to date")] + multiples
    return None, []


_WHY_IT_MOVED = re.compile(
    r"\b(?:why|reasons?|cause[ds]?|what (?:made|happened)|behind)\b[^.?!]{0,60}\b(?:ris\w+|rose|fall\w*|fell|drop\w*|jump\w*|crash\w*|surg\w+|gain\w*|up|down|mov\w+|"
    r"tank\w*|rall\w+|soar\w*|plung\w+|slump\w*|declin\w+|climb\w*|sink\w*|sank|happen\w*)\b|^what happened\b|\b(?:any|latest|recent) news\b|\bin the news\b",
    re.IGNORECASE,
)
_MORE_THAN_WHY = re.compile(r"\b(?:should|will|would|buy|sell|hold|worth|(?:over|under)valued|expensive|cheap|good|bad|expect|next|future|compare|than|risks?)\b", re.IGNORECASE)
_UP = re.compile(r"\b(?:up|ris\w+|rose|gain\w*|jump\w*|surg\w+|rall(?:y|ies|ied|ying)|soar\w*|climb\w*)\b", re.IGNORECASE)
_DOWN = re.compile(r"\b(?:down|fall\w*|fell|drop\w*|crash\w*|tank\w*|plung\w+|slump\w*|slip\w*|declin\w+|sink\w*|sank)\b", re.IGNORECASE)
_A_CAUSE = re.compile(r"\b(?:because|due to|driven by|reflect\w*|on (?:the )?back of|owing to|amid|caused by|thanks to|in response to|as investors|as traders)\b", re.IGNORECASE)
_NEWS_DAYS = 7


def _stories(ticker: str, company: str | None) -> list[str]:
    """Last week's headlines about an Indian share, each once and with its paper and day."""
    if not company or not ticker.endswith((".NS", ".BO")):
        return []
    lines: dict[str, str] = {}
    for story in news_service.headlines_about(company, ticker.split(".")[0], days=_NEWS_DAYS, limit=12) or []:
        title, published = str(story["title"]), str(story.get("published") or "")[:10]
        if len(title) > 150:
            title = title[:150].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."
        lines.setdefault(title[:40].lower(), f"- {title} ({', '.join(filter(None, [story.get('source'), long_day(published) if published else '']))})")
    return list(lines.values())[:4]


def _sector_week(ticker: str) -> tuple[str, float] | None:
    """The sector of an NSE share, and what the middle share of it did over the past week."""
    from app.services.stock_snapshot_service import get_snapshot_rows

    rows = get_snapshot_rows(max_age_hours=None) or []
    sector = next((row.get("sector") for row in rows if row.get("ticker") == ticker), None)
    moves = [float(row["ret_1w"]) for row in rows if sector and row.get("sector") == sector and row.get("ret_1w") is not None]
    return (str(sector), median(moves)) if len(moves) >= 10 else None


def not_so(question: str, name: str, moves: dict[str, float | None]) -> str:
    """A question may ask why a share rose when it fell."""
    up, down = bool(_UP.search(question)), bool(_DOWN.search(question))
    if up == down:
        return ""
    span = next((span for span in ("year", "month", "week", "day") if span in moves and re.search(r"\btoday\b|\byesterday\b" if span == "day" else rf"\b{span}", question, re.IGNORECASE)), None)
    asked = [move or 0 for key, move in moves.items() if span in (None, key)]
    if any(move * (1 if up else -1) >= 0.05 for move in asked):
        return ""
    return f"{at_the_start(name)} has not {'risen' if up else 'fallen'} {'lately' if span in (None, 'day') else SPANS[span][2]}. "


def _why_it_moved(question: str, ticker: str, name: str, prices: pd.DataFrame) -> str:
    """The answer to "why did it fall?": how far it moved, and whether its sector did too.
    A language model took an average, or any headline, for the reason."""
    when = when_meant(question)
    if when and (today() - when.last).days > _NEWS_DAYS:
        return f"{price_of(ticker, when, prices, name)}\n\nPrices show the move and not the reason, and I can only look up the headlines of the last week."
    moves = {span: _pct_change(prices, SPANS[span][0]) for span in spans_meant(question)}
    corrected, last, week = not_so(question, name, moves), long_day(prices["day"].iloc[-1]), moves.get("week")
    said = [f"{corrected}{'It' if corrected else name} {moves_said([(move, SPANS[span][2] or f'on {last}') for span, move in moves.items()])}."]
    sector = _sector_week(ticker)
    if sector and week is not None:
        together = week * sector[1] > 0 and abs(sector[1]) >= abs(week) / 2
        verdict = "" if abs(week) < 1 else ", so much of the move came with its sector" if together else ", so this was mostly its own move"
        said.append(f"The typical {SECTOR_WORDS.get(sector[0], sector[0])} share {moves_said([(sector[1], 'over that week')])}{verdict}.")
    return " ".join([*said, "Prices show the move and not the reason."])


def _without_reasons(answer: str) -> str:
    """Without the sentences that say why a price moved, which nothing in the numbers shows."""
    paragraphs = [" ".join(line for line in re.split(r"(?<=[.!?])\s+", part) if not (_A_CAUSE.search(line) and (_UP.search(line) or _DOWN.search(line)))) for part in answer.split("\n\n")]
    return "\n\n".join(part for part in paragraphs if part.strip())


def _context_text(rows: list[list[Any]]) -> str:
    return "\n".join(f"{label}: {value}" for label, value in rows)


_ANSWER_SYSTEM = (
    "You are Bullseye's stock research assistant for Indian (NSE) equities. Prices are in rupees (₹).\n"
    "Write plain sentences and never use em dashes.\n"
    "How to answer:\n"
    "1. Answer the exact question first, in the opening sentence. 'How has it performed this year?' starts "
    "with the year-to-date return; 'is it overvalued?' starts with the P/E against the sector median.\n"
    "2. Then add only the 2-3 facts that matter for THAT question. Do not recite every number you were given, "
    "and do not mention MACD, RSI or volume unless the question is about momentum, timing or trading.\n"
    "3. Explain any technical term in plain words the first time (e.g. 'RSI of 36, meaning sellers have been "
    "in control but it is not extreme'). Write for a smart non-expert.\n"
    "4. Use ONLY the data provided for numbers and events. Never invent news, earnings, management commentary or "
    "numbers. What the company does, how it earns money and the usual risks of that kind of business you may explain "
    "from general knowledge, in general terms: no figures, dates, deals or rivals' names, which may be out of date. "
    "If neither can answer the question, say so in one sentence and say what the data does show. Never say why the "
    "price moved: an average, the RSI or the volume is no reason.\n"
    "5. Never predict a future price, give a price target, suggest a price to buy or sell at, or project past "
    "returns forward. If asked, say plainly that you can't, then describe the trend and the range it has traded "
    "in so the reader can judge.\n"
    "6. 'Should I buy/sell/hold' is not personal advice: give the balanced picture (what supports it, the main "
    "risk) and leave the decision to the reader.\n"
    "7. Reply in English. Only if the question itself is written in Hinglish or Hindi, reply in that language and "
    "the same script (Hinglish in English letters gets Hinglish in English letters, never Devanagari).\n"
    "8. Format: one paragraph of 3-5 complete sentences (two short paragraphs at most for comparisons). Plain "
    "text: no headings, no bullet points, no bold, no disclaimer (the page shows one). Vary your wording; do not "
    "end with a stock phrase like 'a cautious investor might watch'.\n"
    "9. Never mention 'the data provided', these rules, or how you got the numbers."
)
_ONLY_MARKETS = "\n10. " + LLM_RULE
_THE_REST = (
    "The reader has already been told this about the move: \"{said}\" Answer only the other part of the question. "
    "Do not repeat those moves, and do not say or guess why the price moved."
)


_HINGLISH_WORDS = {
    "kya", "hai", "hain", "karu", "karun", "karna", "kare", "lena", "chahiye", "abhi", "kab", "kitna",
    "kitne", "kaisa", "kaise", "mein", "nahi", "nahin", "bhai", "yaar", "ye", "yeh", "wo", "woh", "jayega",
    "jaayega", "hoga", "becho", "bechu", "khareed", "kharidu", "kharidna", "paisa", "acha", "accha", "sahi",
}


def _looks_hinglish(text: str) -> bool:
    words = re.findall(r"[a-z]+", text.lower())
    return sum(1 for w in words if w in _HINGLISH_WORDS) >= 2 or bool(re.search(r"[ऀ-ॿ]", text))


def _llm_answer(
    question: str,
    ticker: str,
    rows: list[list[Any]],
    note: str | None = None,
    max_tokens: int = 700,
    history: list[dict[str, Any]] | None = None,
    named: bool = False,
) -> str | None:
    """`named`: the question itself names this company, so it is on topic whatever else it says."""
    if not llm_client.any_provider_available():
        return None
    company = next((value for label, value in rows if label == "Company"), None)
    # "Zomato" is listed as Eternal, and the model would refuse to mix the two up.
    same = (
        f"\nThe company in the question is {company}. If the question uses another name, that is its brand or former "
        f"name: treat them as one and the same company, and use the question's name in your answer."
        if company and named
        else ""
    )
    content = f"Stock: {ticker}{same}\nQuestion: {question}\n\nData for {ticker}:\n{_context_text(rows)}"
    if note:
        content += f"\n\n{note}"
    content += (
        "\n\nThe question is written in Hinglish: reply in Hinglish using English letters."
        if _looks_hinglish(question)
        else "\n\nReply in English."
    )
    try:
        result = llm_client.chat(
            [
                {"role": "system", "content": _ANSWER_SYSTEM if named else _ANSWER_SYSTEM + _ONLY_MARKETS},
                *(history or []),
                {"role": "user", "content": content},
            ],
            temperature=0.25,
            max_tokens=max_tokens,
        )
        text = llm_client.plain_dashes((result.get("text") or "").strip())
        if is_off_topic_marker(text):
            return OFF_TOPIC_REPLY
        # Belt and braces: the page renders plain text.
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        text = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.MULTILINE)
        return text or None
    except Exception as exc:  # noqa: BLE001 - fall back to the deterministic summary
        print(f"[StockAI] answer generation failed: {exc}")
        return None


def _deterministic_answer(ticker: str, rows: list[list[Any]]) -> str:
    data = {label: value for label, value in rows}
    parts = [f"{ticker.split('.')[0]} last closed at {money(data.get('Last close'), ticker)} ({data.get('As of')})."]
    if data.get("1 month %") is not None:
        parts.append(f"It is {data['1 month %']:+.2f}% over the past month and {data.get('1 year %', 0):+.2f}% over the year.")
    if data.get("RSI (14)") is not None:
        parts.append(f"RSI is {data['RSI (14)']} ({data.get('RSI reading', 'neutral').lower()}).")
    if data.get("50-day average price"):
        parts.append(f"The price is {'above' if 'above' in data['50-day average price'] else 'below'} its 50-day average.")
    return " ".join(parts)


def answer_about_share(
    question: str,
    ticker: str,
    known_stocks: list[dict[str, Any]] | None = None,
    history: list[dict[str, Any]] | None = None,
    named: bool = True,
    name: str | None = None,
) -> tuple[str, bool]:
    """A question about one share that no lookup answers, and whether a language model wrote the words."""
    prices = prepared(get_rescaled_history(ticker, days=1095))
    if prices.empty:
        raise ValueError(f"No prices of {ticker}.")
    asks_why = bool(_WHY_IT_MOVED.search(question))
    said = _why_it_moved(question, ticker, name or ticker.split(".")[0], prices) if asks_why else ""
    fundamentals = _fundamental_context(ticker)
    company = next((str(value) for label, value in fundamentals if label == "Company"), name)
    # A question about an older month is answered without this week's news.
    stories = _stories(ticker, company) if asks_why and "headlines of the last week" not in said else []
    headlines = "Headlines of the last week:\n" + "\n".join(stories) if stories else ""
    if asks_why and not _MORE_THAN_WHY.search(question):
        return "\n\n".join(filter(None, [said, headlines])), False
    rows = _market_context(prices) + fundamentals
    other, other_rows = _comparison_context(question, ticker, known_stocks)
    note = f"Data for {other} (what the question compares against):\n{_context_text(other_rows)}" if other_rows else None
    if said:
        note = "\n\n".join(filter(None, [note, _THE_REST.format(said=said)]))
    answer, by_a_model = _llm_answer(question, ticker, rows, note=note, history=history, named=named), True
    if not answer:
        answer, by_a_model = _deterministic_answer(ticker, rows), False
    if said and answer != OFF_TOPIC_REPLY:
        answer = "\n\n".join(filter(None, [said, _without_reasons(answer), headlines]))
    return answer, by_a_model
