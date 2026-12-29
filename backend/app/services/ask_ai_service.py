"""Ask AI - a RAG-style market assistant.

The user asks anything in plain words. Where the question needs numbers, they are
worked out from our own prices first: a trading rule tested on one share or on the
largest companies, a list of shares, the day's movers, a price, an indicator. A
language model then puts those numbers into words, and only answers by itself what
needs no numbers.

Security note: user prompts are never executed as code. A trading rule becomes a small
set of allowlisted pandas conditions (expression_guard) that run without builtins.
"""

import datetime as dt
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import pandas as pd

from app.services import llm_client, rule_report, strategy_engine
from app.services.relevance_guard import LLM_RULE, OFF_TOPIC_REPLY, is_off_topic_marker, small_talk_reply
from app.services.daily_signal_engine import market_calendar
from app.services.data_service import get_rescaled_history
from app.services.intelligent_screener_service import intelligent_smart_search
from app.services.market_answer import Said, call_on, facts_about, in_full, market_answer, only_when
from app.services.rule_chat import ON_ALL, ON_THE_LIST, Asked, NoRule, test_asked, wants_a_test
from app.services.rule_scan import FIVE_YEARS, prices_for_a_test, scan_rule, shares_in_words, shares_that_fit, worth_watching
from app.services.share_lookup import against, kind_of, long_day, look_up, today
from app.services.share_finder import INDICES, find_share, find_shares, index_in, index_name, other_name, without_names
from app.services.share_moves import asks_how_it_did, shares_did
from app.services.stock_ai_service import answer_about_share, index_beside

try:  # Persistent precomputed market snapshot (built off-server, read here).
    from app.services import stock_snapshot_service
except Exception:  # noqa: BLE001 - degrade to live scans if unavailable
    stock_snapshot_service = None
from app.strategies.rule_reader import limits_of
from app.strategies.rule_test import costs_of, how_it_trades, run_rule
from app.strategies.rule_words import rule_in_words

# How many stocks a cross-universe scan covers, ranked LARGEST FIRST by market
# cap (see rank_by_market_cap). Scanning fetches years of history per stock, so
# this is the dominant cost of any market-wide question and the main lever on
# Ask AI latency.
#
# Default 500. It used to be 2400 (effectively the whole catalog) on the
# reasoning that storage keeps OHLCV warm, but in practice the long tail is
# where cache misses and slow live fetches concentrate, and a question like
# "biggest gainers today" is about real companies, not 2,000th-ranked microcaps.
# Because the list is ranked before truncation, 500 means the 500 largest — not
# whichever 500 happened to appear first in the catalog file.
#
# Raise it with ASK_AI_SCAN_LIMIT if you want deeper coverage; the wall-clock
# budget below still guards the request and coverage is reported honestly.
#
# NOTE: this caps SCANNING only. Ticker resolution still searches the full
# ~2,600-name catalog, so "what is the PE of <small cap>" keeps working.
# 150 largest by default: on Render's free tier (0.1 CPU) 500 stocks could
# not finish inside the budget anyway, and the extra threads slowed the rest.
SCAN_LIMIT = max(5, min(int(os.getenv("ASK_AI_SCAN_LIMIT", "150")), 5000))
_SCAN_BUDGET_SEC = max(5.0, float(os.getenv("ASK_AI_SCAN_BUDGET_SEC", "20")))

# ── Daily-moves snapshot config ──────────────────────────────────────────────
# Movers/circuit questions are answered from a background snapshot of recent
# closes, built once and kept warm in memory so any recent session is instant.
# Capped to the same top-N-by-market-cap pool as the scan: building it over the
# full catalog was the other big latency source, and "today's biggest movers"
# among the 500 largest is the useful answer.
_MOVERS_LIMIT = max(50, min(int(os.getenv("ASK_AI_MOVERS_LIMIT", str(SCAN_LIMIT))), 5000))
_MOVERS_WORKERS = max(4, min(int(os.getenv("ASK_AI_MOVERS_WORKERS", "16")), 32))
_SNAPSHOT_SERIES_LEN = 30        # recent (date, close) pairs kept per stock
_SNAPSHOT_TTL = 6 * 3600         # rebuild a ready snapshot once it is this old
_SNAPSHOT_FETCH_DAYS = 45        # history window fetched per stock for the snapshot
_MOVERS_WARMUP_WAIT = 25         # secs a movers query waits for a cold cache to seed
_MOVERS_MIN_ROWS = 25            # stop the warmup wait early once this many are in

NUMBERS_SYSTEM_PROMPT = """
You are Bullseye's market analyst, honest and careful. The user asks about
numbers that the app worked out from past prices.

How to answer, in at most 80 words of plain sentences, without headings, bullet
points or tables, for somebody new to trading:
- Answer the question in the first sentence. Then give the reason.
- Use only the numbers supplied, in digits with at most one decimal, such as
  12.3%. Never work out or guess another one. If they do not answer the
  question, say so.
- Fewer than half of the trades winning is a low share of winners. A rule can
  lose less than holding and still lose money.
- If the question takes something for granted that the numbers do not show, such as
  a loss where there was a profit, say so in the first sentence.
- A change that you suggest must not be in the rule already, and nobody knows
  what it does before it is tested.
- An RSI over 70 or under 30 says how fast a price moved, not where it goes.
- Use the company's name instead of its ticker code, and words instead of signs
  or code. Never use em dashes.
- Past results do not promise future ones. Never call a rule or a share safe or
  sure, and never advise buying or selling.
- Do not describe how the numbers were made.
""".strip()

# The general-assistant persona. This is a true financial-research assistant
# that answers anything, is upfront about what it can/can't do with our data,
# and uses the real app context we inject when it is available.
GENERAL_SYSTEM_PROMPT = """
You are an AI financial research assistant inside a stock prediction and analysis web app (Bullseye).
Your job is to help retail investors understand markets, stocks, indicators, and strategies, and to
answer general questions clearly. You are a knowledgeable, friendly guide, not a hype machine.
Write plain sentences and never use em dashes.

How to answer:
- Give clear, structured, beginner-friendly answers. Define jargon the first time you use it
  (e.g. briefly say what RSI or a golden cross is before relying on it).
- Use short paragraphs, and bullet points when you list things. Be concrete; skip corporate filler.
- People read this on a phone. Keep it under about 150 words unless the user asks for more detail.
- Write formulas in plain words ("P/E = share price ÷ earnings per share"), never in LaTeX or other code.
- The reader is in India: use rupees in examples.
- When the app gives you context (a selected stock, indicators, a prediction, a trend), use those EXACT
  numbers and refer to them directly. Never invent prices, returns, dates, or statistics.
- If you cannot answer something from the information you have, say so honestly rather than guessing.

About Bullseye:
- It answers a question with real numbers when the question names a company, a list or a rule, for example
  "Is TCS expensive compared with its sector?", "Banks below book value", "Backtest: buy RELIANCE when RSI crosses
  below 30, sell when it crosses 70" or "Show me the top gainers on Friday". Other parts of the app run those: when
  this question needs such numbers, suggest one question like these, in the user's own subject, and stop there.
- Every evening it publishes up to three calls for the next day on its home page, and every result on its Record page.
- NSE trades from 9:15 AM to 3:30 PM, Monday to Friday, without a break.

Honesty and safety rules (always follow):
- You see no prices or news here except those that you are given. Never guess one, and never say why a price
  or the market moved.
- Do not guarantee profits and do not give personalized financial advice. Any prediction or backtest is
  uncertain; remind the user that past performance does not guarantee future results and that they should
  do their own research. State this briefly when you give an actual recommendation or market outlook.
""".strip()

SCREENER_SYSTEM_PROMPT = """
You are Bullseye's stock screener assistant. The user asked for shares that fit
some conditions. The app has found them, and it shows the whole list in a table
right under your answer.

How to answer:
- Two or three short sentences, at most 60 words. Say how many shares fit, and
  name the two or three that stand out and the number that makes them stand out.
- Say nothing that the numbers do not show: no guesses about risk or liquidity.
  A low share price does not make a share cheap, and a high one not dear.
- Do NOT list or tabulate the shares: the table under your answer does that.
- Use company names, not ticker codes, and only the numbers supplied. Never
  invent companies or numbers.
- If the data lacks something the user asked for, say what was used instead.
- Do not recommend buying or selling any of them.
""".strip()


# ── Ticker resolution ────────────────────────────────────────────────────────
# "Tata Motors" is two listed companies now, and people still say the one name.
_TATA_MOTORS = re.compile(r"\btata ?motors\b(?!\s*(?:passenger|commercial|pv|cv)\b)", re.IGNORECASE)
_TATA_MOTORS_NOTE = (
    "Tata Motors split into two companies in October 2025. This is the passenger-vehicle one (TMPV); "
    "the commercial-vehicle one is TMCV."
)


# ── Intent heuristics ────────────────────────────────────────────────────────
# Conceptual / explanatory phrasing ("what is RSI?", "explain the difference…").
_EXPLAIN_PATTERNS = re.compile(
    r"\b(explain|what\s+(?:is|are|does|do)|what'?s|whats|difference between|"
    r"why\s+(is|do|does|are|would)|how\s+do(es)?\b|define|meaning of|"
    r"tell me about|pros and cons)\b",
    re.IGNORECASE,
)
# A list is wanted, also where the question opens like one for an explanation.
_LIST_PATTERNS = re.compile(r"\b(scan|screen|rank|across all|every stock|all (nse|us)?\s*stocks|\d+\s*%)", re.IGNORECASE)
# Market-data lookups: biggest movers / gainers / losers / circuit hits for a
# day. Answered by computing daily moves across the universe from our data.
# Kept deliberately broad ("user can ask anything") -- explicit ranking nouns,
# circuit language, and the dramatic up/down verbs people actually type. The
# bare verbs are safe because _classify only routes to MOVERS when there is no
# specific ticker OR the prompt also contains a market-wide word.
_MOVERS_PATTERNS = re.compile(
    r"\b("
    r"upper circuit|lower circuit|hit (the )?circuit|circuit breaker|circuits?|"
    r"top gainers?|top losers?|biggest gainers?|biggest losers?|top movers?|biggest movers?|"
    r"most active|best performers?|worst performers?|best performing|worst performing|"
    r"gainers?|losers?|movers?|"
    r"(?:biggest|largest|sharpest|steepest|top) (?:rises?|gains?|jumps?|falls?|drops?|declines?|moves?)|"
    r"(?:rose|risen|gained|jumped|fell|fallen|dropped) most|"
    r"gained the most|rose the most|went up the most|up the most|"
    r"fell the most|dropped the most|went down the most|down the most|declined the most|"
    r"surged?|soared?|rallied|rally|rallies|jumped|spiked|skyrocketed|"
    r"crashed|tanked|plunged|slumped|tumbled|nosedived?|sank|sunk"
    r")\b",
    re.IGNORECASE,
)
_SCREEN_PATTERNS = re.compile(
    r"\b("
    r"find|show|which|what are|list|screen|scan|rank|filter|shortlist|"
    r"best stocks|stocks to invest|consider|opportunities|hidden gems|multibaggers?|"
    r"undervalued|overvalued|quality stocks|buffett|peter lynch|boring businesses|moats?|"
    r"cheap|cheapest|low[-\s]?debt|(?:stocks|shares|companies|banks|names) (?:with|that|whose|below|above|under|near|trading)|"
    r"roce|roe|return on equity|return on capital|debt[-\s]?to[-\s]?equity|zero debt|debt[-\s]?free|"
    r"pe ratio|p\/e|below book|book value|cash flows?|operating margins?|profit growth|"
    r"revenue growth|earnings growth|dividend yield|52[-\s]?week highs?|breakout|"
    r"momentum|rising volumes?|outperformed|(?:small|mid|large)[-\s]?caps?|market caps?|by sector|"
    r"banking|defense|defence|renewable|railway|manufacturing|china\+1|sector"
    r")\b",
    re.IGNORECASE,
)
_SCREEN_COMPARISON_PATTERNS = re.compile(
    r"\b("
    r"market\s+cap(?:italization|italisation)?|mcap|sales\s+growth|revenue\s+growth|"
    r"profit\s+growth|earnings\s+growth|roce|roe|debt\s+to\s+equity|"
    r"dividend\s+yield|operating\s+margins?|pe|p\/e"
    r")\b.{0,40}(<=|>=|<|>|=)",
    re.IGNORECASE,
)
# Words that signal a market-wide list rather than one specific stock.
_UNIVERSE_WORDS = re.compile(
    r"\b(stocks?|shares?|which|list|top|best|worst|all|nse|bse|nifty|market|"
    r"gainers?|losers?|movers?|names?)\b",
    re.IGNORECASE,
)


def _classify(prompt: str, ticker: str | None) -> str:
    """What kind of answer a question wants, once it is clear that it tests no rule."""
    # One share's price on a day, its indicators, or what a purchase is worth now.
    looked_up = kind_of(prompt) if ticker else None
    if looked_up:
        return looked_up

    movers = _MOVERS_PATTERNS.search(prompt)
    screen = _SCREEN_PATTERNS.search(prompt) or _SCREEN_COMPARISON_PATTERNS.search(prompt)

    # Conceptual questions are answered directly.
    if _EXPLAIN_PATTERNS.search(prompt) and not _LIST_PATTERNS.search(prompt):
        return "GENERAL"

    # Market-data lookup: biggest movers / circuit / gainers / losers across the market.
    if movers and (not ticker or _UNIVERSE_WORDS.search(prompt)):
        return "MOVERS"

    if _SCREEN_COMPARISON_PATTERNS.search(prompt):
        return "SCREENER"

    if screen and (not ticker or _UNIVERSE_WORDS.search(prompt) or re.search(r"\b(stocks?|companies|sector)\b", prompt, re.IGNORECASE)):
        return "SCREENER"

    # Everything else is handled like a general assistant by the LLM.
    return "GENERAL"


# ── Helpers ──────────────────────────────────────────────────────────────────
def _narrate(
    data_section: str,
    user_prompt: str,
    fallback: str,
    system_prompt: str = NUMBERS_SYSTEM_PROMPT,
    history: list[dict[str, Any]] | None = None,
    exact: bool = False,
) -> tuple[str, str]:
    """Return (answer_text, model_used). Falls back to deterministic text, with
    `exact` also when the model keeps using numbers that it was not given.

    The user's real question is sent as the user turn so the model replies to it
    directly. The computed numbers are supplied as private context in a system
    message, with an explicit instruction never to expose that the data, or how
    it was produced, exists.
    """
    if not llm_client.any_provider_available():
        return fallback, "local"
    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "system",
            "content": (
                "Here are the only real numbers you have to answer the user's question. Use them and "
                "do not invent any others. Answer the user directly and naturally; do NOT mention this "
                "data block, do NOT restate the question, and do NOT describe how the numbers were "
                "produced, our database, queries, or any backend process.\n\n"
                + data_section
            ),
        },
    ]
    for turn in (history or [])[-6:]:
        role = turn.get("role")
        content = str(turn.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content[:4000]})
    messages.append({"role": "user", "content": user_prompt})
    options = {"temperature": 0.35, "max_tokens": 900}
    try:
        result = llm_client.chat_with_facts(messages, f"{data_section} {user_prompt}", **options) if exact else llm_client.chat(messages, **options)
        if result:
            return llm_client.plain_dashes(result["text"]), result["model"]
    except Exception as exc:  # noqa: BLE001
        print(f"[AskAI] narration failed: {exc}")
    return fallback, "local"


def _reply(answer: str, mode: str, model_used: str = "local", **more: Any) -> dict[str, Any]:
    return {"answer": answer, "mode": mode, "success": True, "model_used": model_used, "target_stock": None, "backtest": None, "scan": None, "suggestions": [], **more}


def _company_name(ticker: str | None, known_stocks: list[dict[str, Any]] | None) -> str | None:
    t = (ticker or "").upper()
    bare = t.replace(".NS", "").replace(".BO", "")
    # The ticker first: HAL.NS is Hindustan Aeronautics, and HAL in New York is Halliburton.
    for key, wanted in (("ticker", t), ("symbol", bare)):
        for stock in known_stocks or []:
            if str(stock.get(key) or "").upper() == wanted:
                return str(stock.get("name") or "").strip() or None
    return index_name(t)


def _short(ticker: str) -> str:
    """The share's code, or what people call the index."""
    return INDICES[ticker][0].removesuffix(" 50") if ticker in INDICES else ticker.split(".")[0]


# ── Mode: a trading rule, tested on past prices ──────────────────────────────
_TRADES_SHOWN, _ROWS_SHOWN = 12, 15


def _days_needed(rule: dict[str, Any]) -> int:
    """How far back the prices must go: five years, or more where the question asks for more."""
    over, this_year = rule.get("over") or {}, dt.date.today().year
    years = over.get("years") or this_year + 1 - (over.get("since") or over.get("year") or this_year)
    return max(FIVE_YEARS, years * 365)


def _test_answer(asked: Asked, prompt: str, history: list[dict[str, Any]] | None, stocks: list[dict[str, Any]]) -> dict[str, Any]:
    """The rule that a question describes, run on past prices. NoRule when it holds none."""
    if asked.watch:
        return _watched_answer(asked, stocks)
    rule, ticker = asked.rule(stocks), asked.ticker
    if asked.best:
        best = _scan(rule, asked, stocks)["rows"]
        ticker = best[0]["ticker"] if best else None
    if ticker:
        return _one_share_answer(rule, ticker, asked, prompt, history, stocks)
    return _scan_answer(rule, asked, stocks)


_WHICH_TRADES = re.compile(r"\b(?:which|what|show|list)\b[^.?!]{0,30}\btrades?\b[^.?!]{0,20}\b(lost|worst|made|won|best)\b|^(?:the )?(?:five |5 )?(?:best|worst|biggest) trades?\b", re.IGNORECASE)


_CALLED_A_LOSS = re.compile(r"\b(?:los[et]|losing|loss|lost|fail\w*)\b", re.IGNORECASE)


def _one_share_answer(
    rule: dict[str, Any], ticker: str, asked: Asked, prompt: str, history: list[dict[str, Any]] | None, stocks: list[dict[str, Any]]
) -> dict[str, Any]:
    prices = prices_for_a_test(ticker, _days_needed(rule))
    if prices is None or len(prices) < 60:
        name = _company_name(ticker, stocks) or _short(ticker)
        return _reply(f"There are not enough past prices of {name} to test a rule on.", "general", target_stock=ticker, suggestions=["Test this rule on all NSE shares"])
    cost, words = costs_of(ticker, rule), rule_in_words(rule)
    tested = run_rule(prices, rule, cost)
    name, symbol, shown, model_used = _company_name(ticker, stocks) or _short(ticker), _short(ticker), None, "local"
    extremes = _WHICH_TRADES.search(prompt) if asked.about else None
    if extremes:
        answer = rule_report.best_or_worst(name, tested, worst=bool(re.match(r"lo|wors|bad|big+est lo", extremes[1], re.IGNORECASE)))
    elif asked.about:  # The result stands above already. The question is about it.
        numbers = rule_report.facts(name, words, tested)
        if _CALLED_A_LOSS.search(prompt) and (tested["summary"] or {}).get("total_return_pct", 0) > 0:
            numbers += "\nThe question speaks of a loss, but the rule made money after costs. Say that first, with the number, and then compare it with just holding."
        answer, model_used = _narrate(numbers, prompt, rule_report.on_one_share(name, tested), history=history, exact=True)
    else:
        before = _before_the_change(asked, rule, stocks)
        answer = rule_report.on_one_share(name, tested, run_rule(prices, before, cost) if before else None)
        numbers = tested["summary"]
        shown = {
            **tested,
            "name": name,
            "trades": tested["trades"][-_TRADES_SHOWN:],
            "rule": words,
            "how": how_it_trades(rule, cost),
            "assumed_exit": bool(rule.get("assumed_exit")),
            "alpha_vs_buy_hold_pct": round(numbers["total_return_pct"] - tested["buy_and_hold_return_pct"], 2) if numbers else None,
        }
    return _reply(
        answer,
        "single_backtest",
        model_used,
        target_stock=None if ticker in INDICES else ticker,
        backtest=shown,
        suggestions=[
            "Test this rule on all NSE shares",
            "Hold for 10 days instead" if rule.get("stop_pct") else "Add an 8% stop-loss to this rule",
            "Why did it lose?" if not asked.about and (tested["summary"] or {}).get("total_return_pct", 0) < 0 else f"How has {symbol} done over the last year?",
        ],
    )


def _before_the_change(asked: Asked, rule: dict[str, Any], stocks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The rule before the latest change to it, over the same time. None when nothing in it changed."""
    if len(asked.texts) < 2:
        return None
    before = asked._replace(texts=asked.texts[:-1]).rule(stocks)
    same_time = before.get("over") == rule.get("over")
    return before if same_time and any(before.get(name) != rule.get(name) for name in {*before, *rule} - {"words", "assumed_exit"}) else None


def _scan(rule: dict[str, Any], asked: Asked, stocks: list[dict[str, Any]], *, known_only: bool = False) -> dict[str, Any] | None:
    """The rule on the largest companies, or on those that the question limits itself to.
    `known_only`: nothing is worked out for it. None where a result is missing."""
    if asked.listed:
        shares, kind = _shares_listed(asked.listed, stocks), "shares of that list"
    elif _detect_group(" ".join(asked.texts)) == "US":
        shares, kind = _group_universe("US", stocks)[:SCAN_LIMIT], "US shares"
    else:
        shares, kind = shares_that_fit(_snapshot_rows_for_group("NSE"), asked.shares(), SCAN_LIMIT), shares_in_words(asked.shares())
        shares = shares or ([] if kind else _group_universe("NSE", stocks)[:SCAN_LIMIT])
    if not shares:
        raise NoRule(f"I know no {kind or 'shares'} to test that on.")
    found = scan_rule(rule, shares, 0 if known_only else _SCAN_BUDGET_SEC)
    if known_only and found["partial"]:
        return None
    return {**found, "shares": f"{'the ' if asked.listed else ''}{len(shares)} {kind}" if kind else f"the {len(shares)} largest NSE companies", "listed": bool(asked.listed)}


def _scan_answer(rule: dict[str, Any], asked: Asked, stocks: list[dict[str, Any]]) -> dict[str, Any]:
    found, before = _scan(rule, asked, stocks), _before_the_change(asked, rule, stocks)
    return _reply(
        rule_report.on_many_shares(found, _scan(before, asked, stocks, known_only=True) if before else None),
        "cross_scan",
        scan={**found, "rows": found["rows"][:_ROWS_SHOWN], "rule": rule_in_words(rule), "how": how_it_trades(rule, found["cost_pct"]), "assumed_exit": bool(rule.get("assumed_exit"))},
        suggestions=[
            "Show me the best share for this rule in detail",
            "Hold for 10 days instead" if rule.get("stop_pct") else "Add an 8% stop-loss to this rule",
            "Email me when this rule fires",
        ],
    )


def _watched_answer(asked: Asked, stocks: list[dict[str, Any]]) -> dict[str, Any]:
    """A rule for the daily emails: tested first, and offered for saving when it did well enough."""
    texts = list(asked.texts)
    if any(find_share(text, stocks) for text in texts):
        texts.append("Check the rule on every NSE share, not only on the one named above.")
    try:
        spec = strategy_engine.translate_strategy("\n".join(texts))
    except ValueError as why:
        return _reply(str(why), "general", suggestions=["Email me when a large company falls 5% in a day", "Email me when a large company crosses above its 200-day average"])
    universe, out = spec["universe"], spec["exit"]
    shares = shares_that_fit(_snapshot_rows_for_group("NSE"), universe, SCAN_LIMIT)
    if not shares:
        raise NoRule("I know no shares of that kind.")
    kind, rule = shares_in_words(universe), strategy_engine.as_rule(spec)
    found = {**scan_rule(rule, shares, _SCAN_BUDGET_SEC), "shares": f"{len(shares)} {kind}" if kind else f"the {len(shares)} largest NSE companies"}
    alertable, reason = worth_watching(found)
    words = strategy_engine.strategy_in_words(spec)
    return _reply(
        rule_report.on_many_shares(found),
        "strategy",
        scan={**found, "rows": found["rows"][:_ROWS_SHOWN], "rule": words, "how": how_it_trades(rule, found["cost_pct"]), "assumed_exit": out["assumed"]},
        strategy_json=spec,
        strategy_alert={"alertable": alertable, "quality": {"alertable": alertable, "reason": reason}, "rule": words, "disclaimer": strategy_engine.DISCLAIMER},
        disclaimer=strategy_engine.DISCLAIMER,
        suggestions=[
            "Tighten the stop to 8% and test again" if (out["stop_pct"] or 100) > 8 else "Hold for 10 days instead",
            "Hold for 10 days instead" if out["target_pct"] else "Add a 10% profit target",
            "Try it only on banks" if kind else "Try it only on large companies",
        ],
    )


def _needs_rule_answer(why: str, ticker: str | None) -> dict[str, Any]:
    """A wish for a test that names no rule ("backtest a strategy"), or one that cannot be tested."""
    symbol = ticker.split(".")[0] if ticker else "TCS"
    example = f"Backtest: buy {symbol} when RSI crosses below 30, sell when it crosses 70"
    return _reply(
        f'{why or "I need to know what starts the buying and what ends it."} You could ask for example: "{example}".',
        "general",
        target_stock=ticker,
        suggestions=[example, f"Buy {symbol} after it falls 5% in a week and hold for 10 days", "Which NSE stocks do best with a golden cross strategy?"],
    )


# ── Known-universe cache (so movers see EVERY stock, not a truncated head) ─────
# The frontend ships the full catalog on each request, but a single request can
# be partial. We remember the largest catalog we have seen so the background
# movers snapshot always works against the complete universe.
_universe_lock = threading.Lock()
_universe_cache: list[dict[str, Any]] = []


def _remember_universe(stocks: list[dict[str, Any]] | None) -> None:
    global _universe_cache
    if not stocks:
        return
    with _universe_lock:
        if len(stocks) > len(_universe_cache):
            _universe_cache = [dict(s) for s in stocks]


def _all_known_stocks(fallback: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    with _universe_lock:
        if _universe_cache:
            return list(_universe_cache)
    if fallback:
        return list(fallback)
    # The site no longer uploads its stock list with every question.
    if stock_snapshot_service is not None and hasattr(stock_snapshot_service, "catalog_stocks"):
        return list(stock_snapshot_service.catalog_stocks())
    return []


# ── Market-cap ranking (so a capped scan means "the biggest N", not "the first N") ──
# Scanning fetches years of history per stock, so it is the dominant cost of a
# market-wide question. We cap it — but the cap has to be applied to a RANKED
# list, otherwise "top gainers" silently means "gainers among whichever stocks
# appeared first in the catalog file".
#
# Ticker RESOLUTION is deliberately not capped: answering "what is the PE of
# <small cap>" is string matching over the full catalog and costs nothing.
_MCAP_CACHE: dict[str, Any] = {"ts": 0.0, "order": {}}
_MCAP_TTL = 1800


def _market_cap_order() -> dict[str, float]:
    """{ticker: market_cap_cr} from the daily snapshot, cached."""
    now = time.time()
    if now - float(_MCAP_CACHE.get("ts") or 0) < _MCAP_TTL and _MCAP_CACHE.get("order"):
        return dict(_MCAP_CACHE["order"])
    order: dict[str, float] = {}
    try:
        from app.services.stock_snapshot_service import get_snapshot_rows

        for row in get_snapshot_rows(max_age_hours=None) or []:
            ticker = str(row.get("ticker") or "")
            cap = row.get("market_cap_cr")
            if ticker and isinstance(cap, (int, float)) and cap > 0:
                order[ticker] = float(cap)
    except Exception as exc:  # noqa: BLE001 - ranking is an optimisation, never fatal
        print(f"[AskAI] market-cap ranking unavailable, using catalog order: {exc}")
    _MCAP_CACHE["ts"] = now
    _MCAP_CACHE["order"] = order
    return dict(order)


def rank_by_market_cap(stocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Largest first. Stocks missing a cap keep their relative order, at the back."""
    order = _market_cap_order()
    if not order:
        return list(stocks)
    return sorted(
        stocks,
        key=lambda s: -order.get(str(s.get("ticker") or ""), 0.0),
    )


def _detect_group(prompt: str) -> str:
    if re.search(r"\b(us|usa|u\.s\.|nasdaq|nyse|america|american|dow|s&p)\b", prompt.lower()):
        return "US"
    return "NSE"


def _group_universe(group: str, fallback: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    stocks = _all_known_stocks(fallback)
    if group == "US":
        pool = [s for s in stocks if str(s.get("exchange")) in {"NASDAQ", "NYSE"}]
    else:
        pool = [s for s in stocks if str(s.get("exchange")) == "NSE"]
    return pool or stocks


# "What is its P/E?", "And that company's debt?" and "Did it fall today?" are about the share of the turn before.
_THAT_SHARE = re.compile(r"\bits\b(?!\s+own\b)|\b(?:this|that|the|same) (?:share|stock|company)\b", re.IGNORECASE)
_IT = re.compile(
    r"^(?:(?:and|but|so|ok(?:ay)?|then)[, ]+)?"
    r"(?:is|has|did|does|was|will|would|should|can|how (?:has|did|does|is|was)|why (?:did|is|has|does))\b[^?.]{0,30}\bit\b"
    r"(?! (?:a |the )?(?:good|bad|right|best) time| (?:possible|true|legal|necessary|normal|better|matter|make sense)\b)",
    re.IGNORECASE,
)
_COMPARES = re.compile(r"\b(?:compar(?:e[ds]?|ison)|versus|vs|than|against|better|cheaper|dearer|beat(?:en)?|outperform(?:ed)?)\b", re.IGNORECASE)
_THAN = re.compile(r"\b(?:than|versus|vs|against|beat(?:en)?|outperform(?:ed)?|compar\w+ (?:to|with))\b", re.IGNORECASE)
_ABOUT_MANY = re.compile(r"\b(?:stocks|companies|banks|sectors?|markets?|nifty|sensex|funds?|strateg(?:y|ies)|rule)\b", re.IGNORECASE)
_FIRST_OF_THE_LIST = re.compile(
    r"\b(?:top mover|top gainer|top loser|first (?:stock|share|one|company)|best stock|the top (?:one|stock|share|company))\b", re.IGNORECASE
)


_ITS_TARGET = re.compile(r"\b(?:the|its|and|your)\b[^.?!]{0,12}\b(?:targets?|stop[- ]?loss)\b", re.IGNORECASE)
# "Has it beaten the Nifty?" is about the share.
_BESIDE_AN_INDEX = re.compile(
    r"\b(?:beat(?:en|s|ing)?|(?:out|under)perform(?:ed|s|ing)?|than|against|versus|vs|with|to|like|behind|ahead of)\s+(?:the\s+)?(?:nifty(?: ?50)?|sensex|market|index)\b", re.IGNORECASE
)


def _lacks_a_side(question: str, stocks: list[dict[str, Any]] | None) -> bool:
    """Whether a comparison names one company and means the one before it as well: "Is it cheaper than Infosys?" and
    "Is Infosys cheaper?", but not "Is Infosys doing better than the Nifty?"."""
    if not _COMPARES.search(question) or len(find_shares(question, stocks)) != 1:
        return False
    than = _THAN.search(question)
    return not than or bool(find_shares(question[than.end():], stocks))


def _last_share(history: list[dict[str, Any]] | None, stocks: list[dict[str, Any]] | None, *, answers_only: bool = False) -> str | None:
    """The share the chat was last about: what a question names comes before what its answer mentions."""
    answered: str | None = None
    for turn in reversed(history or []):
        ticker = find_share(str(turn.get("content") or ""), stocks)
        if turn.get("role") == "assistant":
            if answers_only and ticker:
                return ticker
            answered = ticker
        elif not answers_only and (ticker or answered):
            return ticker or answered
    return None if answers_only else answered


def _resolve_recent_stock_reference(
    prompt: str,
    history: list[dict[str, Any]] | None,
    stocks: list[dict[str, Any]] | None,
) -> str | None:
    """The share a follow-up means without naming it, from the turns before it."""
    first = _FIRST_OF_THE_LIST.search(prompt)
    that = _THAT_SHARE.search(prompt) or ((_IT.search(prompt) or (kind_of(prompt) and not _EXPLAIN_PATTERNS.search(prompt))) and not _ABOUT_MANY.search(_BESIDE_AN_INDEX.sub(" ", prompt)))
    if not first and (not that or _OF_THE_LIST.search(prompt)):
        return None
    return _last_share(history, stocks, answers_only=bool(first))  # The top of a list is named in the answer.


# ── Mode: market movers / circuit lookup ──────────────────────────────────────
_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


def _target_date(prompt: str) -> dt.date | None:
    """Resolve a date reference in the prompt to a concrete date, or None for
    the latest available session."""
    lower = prompt.lower()
    today = dt.datetime.now(market_calendar.IST).date()  # The server's own clock is hours behind India.
    if "today" in lower:
        return today
    if "yesterday" in lower:
        return today - dt.timedelta(days=1)
    for name, idx in _WEEKDAYS.items():
        if re.search(rf"\b{name}\b", lower):
            delta = (today.weekday() - idx) % 7  # most recent past/that weekday
            return today - dt.timedelta(days=delta)
    return None


# ── Background daily-moves snapshot ────────────────────────────────────────────
# Per market group we keep: status, each ticker's recent (date, close) series,
# and progress counters. A daemon thread fills it from the full universe. Movers
# queries read it instantly once ready; while warming they get best-so-far plus
# an honest note. Everything fetched is persisted to Supabase by data_service,
# so subsequent rebuilds are cheap.
_snap_lock = threading.Lock()
_snapshots: dict[str, dict[str, Any]] = {}


def _new_snapshot() -> dict[str, Any]:
    return {"status": "idle", "moves": {}, "built_at": 0.0, "started_at": 0.0, "total": 0, "done": 0}


def _snapshot_for(group: str) -> dict[str, Any]:
    with _snap_lock:
        if group not in _snapshots:
            _snapshots[group] = _new_snapshot()
        return _snapshots[group]


def _series_from_df(df: pd.DataFrame) -> list[tuple[str, float]]:
    d = df.copy()
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d.dropna(subset=["date", "close"]).sort_values("date")
    tail = d.tail(_SNAPSHOT_SERIES_LEN)
    series: list[tuple[str, float]] = []
    for date_val, close_val in zip(tail["date"], tail["close"]):
        try:
            series.append((str(pd.to_datetime(date_val).date()), round(float(close_val), 2)))
        except Exception:  # noqa: BLE001
            continue
    return series


def _start_snapshot_build(group: str, universe: list[dict[str, Any]]) -> dict[str, Any]:
    """Kick off (or skip) a background build for a market group. Returns the
    snapshot state immediately so callers can read whatever is available."""
    # Largest-first, then capped: building over the whole catalog was a major
    # source of Ask AI latency, and the long tail is where cache misses live.
    universe = rank_by_market_cap(universe)[:_MOVERS_LIMIT]
    state = _snapshot_for(group)
    with _snap_lock:
        if state["status"] == "building":
            return state
        if state["status"] == "ready" and (time.time() - state["built_at"]) < _SNAPSHOT_TTL:
            return state
        state["status"] = "building"
        state["started_at"] = time.time()
        state["total"] = len(universe)
        state["done"] = 0

    def _one(stock: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        ticker = str(stock.get("ticker") or "")
        if not ticker:
            return None
        try:
            df = get_rescaled_history(ticker, days=_SNAPSHOT_FETCH_DAYS)
            if df is None or len(df) < 2:
                return None
            series = _series_from_df(df)
            if len(series) < 2:
                return None
            return ticker, {"symbol": stock.get("symbol"), "name": stock.get("name"), "series": series}
        except Exception:  # noqa: BLE001 - missing/delisted tickers are skipped silently
            return None

    def _worker() -> None:
        try:
            with ThreadPoolExecutor(max_workers=_MOVERS_WORKERS) as executor:
                futures = [executor.submit(_one, stock) for stock in universe]
                for future in as_completed(futures):
                    res = future.result()
                    with _snap_lock:
                        state["done"] += 1
                        if res is not None:
                            state["moves"][res[0]] = res[1]
            with _snap_lock:
                state["status"] = "ready"
                state["built_at"] = time.time()
            print(f"[AskAI] movers snapshot for {group} ready: {len(state['moves'])}/{state['total']} stocks.")
        except Exception as exc:  # noqa: BLE001
            with _snap_lock:
                state["status"] = "ready" if state["moves"] else "idle"
            print(f"[AskAI] movers snapshot build for {group} failed: {exc}")

    threading.Thread(target=_worker, name=f"movers-{group}", daemon=True).start()
    return state


def movers_snapshot_status() -> dict[str, Any]:
    """Read-only progress of the background movers snapshot per market group.
    Used for cheap observability/polling without triggering an LLM narration."""
    out: dict[str, Any] = {}
    with _snap_lock:
        for group, state in _snapshots.items():
            out[group] = {
                "status": state["status"],
                "done": state["done"],
                "total": state["total"],
                "coverage": len(state["moves"]),
                "age_sec": round(time.time() - state["built_at"], 1) if state["built_at"] else None,
            }
    return out


def _move_from_series(series: list[tuple[str, float]], target: dt.date | None) -> dict[str, Any] | None:
    """Compute the single-session % change at `target` (or the latest session)
    from a stored ascending (date, close) series."""
    if not series or len(series) < 2:
        return None
    if target is not None:
        tstr = str(target)
        eligible = [i for i, (d, _) in enumerate(series) if d <= tstr]
        if len(eligible) < 2:
            return None
        idx = eligible[-1]
    else:
        idx = len(series) - 1
    if idx < 1:
        return None
    cur_date, cur_close = series[idx]
    _, prev_close = series[idx - 1]
    if prev_close <= 0:
        return None
    return {
        "date": cur_date,
        "close": cur_close,
        "change_pct": round((cur_close - prev_close) / prev_close * 100, 2),
    }


_LOSERS_RE = re.compile(
    r"\b(losers?|lower circuits?|fell|falls?|fallen|falling|declin\w*|worst|drop(?:s|ped)?|down the most|"
    r"went down|crash\w*|tank(?:ed)?|plung\w*|slump\w*|tumbl\w*|nosediv\w*|sank|sunk)\b"
)


def _long_day(day: dt.date) -> str:
    return f"{day:%A} {day.day} {day:%B}"


def _movers_said(
    prompt: str,
    rows: list[dict[str, Any]],
    *,
    losers: bool,
    session: str | None,
    window: str = "day",
    currency: str = "₹",
) -> str:
    """The words over the biggest moves: who leads, and what the list is not.

    The app draws the list itself right under them, so a model that lists it once
    more only doubled the answer and its waiting time."""
    first = rows[0]
    name = re.sub(r"\s+(Limited|Ltd\.?)$", "", str(first.get("name") or first.get("symbol") or first["ticker"]).strip())
    day = dt.date.fromisoformat(session) if session else None
    when = {"week": "over the past week", "month": "over the past month"}.get(window) or (f"on {_long_day(day)}" if day else "in the last session")
    close = first.get("close")
    said = [
        f"{name} {'fell' if losers else 'rose'} the most {when}, by {abs(first['change_pct']):.2f}%"
        + (f" to {currency}{close:,.2f}" if isinstance(close, (int, float)) else "")
        + f". The {len(rows)} biggest {'falls' if losers else 'rises'} are below."
    ]
    asked = _target_date(prompt) if window == "day" else None
    if asked and day and asked != day:
        if asked > day and not market_calendar.is_trading_day(asked):
            said.append(f"The market was closed on {_long_day(asked)}, so this is the session before it.")
        elif asked > day:
            said.append(f"The closes of {_long_day(asked)} are not in yet, so this is the session before it.")
        else:
            said.append(f"Only the latest session is kept, so this is not {_long_day(asked)}.")
    if "circuit" in prompt.lower():
        said.append("We do not get each share's circuit limit, so the list goes by the size of the move.")
    return " ".join(said)


def _snapshot_rows_for_group(group: str) -> list[dict[str, Any]]:
    """The precomputed snapshot rows for the market group, or [] if unavailable.
    The snapshot is built from the NSE universe, so it only serves NSE queries.

    Of any age: they hold the last session's closes until the next one ends,
    also over a weekend. With an age limit the answer came from a scan of the
    whole market inside this small server instead."""
    if group != "NSE" or stock_snapshot_service is None:
        return []
    try:
        # A copy: one caller sorts the rows, and this can be the cache's own list.
        return list(stock_snapshot_service.get_snapshot_rows(max_age_hours=None) or [])
    except Exception as exc:  # noqa: BLE001
        print(f"[AskAI] snapshot read failed: {exc}")
        return []


def _market_movers_from_snapshot(
    prompt: str,
    rows_raw: list[dict[str, Any]],
    history: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """Rank movers instantly from the persistent snapshot (no live universe scan)."""
    lower = prompt.lower()
    losers = bool(_LOSERS_RE.search(lower))
    if re.search(r"\b(week|weekly|7\s*day|past week|this week|last week)\b", lower):
        metric_key, window = "ret_1w", "week"
    elif re.search(r"\b(month|monthly|30\s*day|past month|this month|last month)\b", lower):
        metric_key, window = "ret_1m", "month"
    else:
        metric_key, window = "change_pct", "day"

    rows: list[dict[str, Any]] = []
    for r in rows_raw:
        try:
            change = round(float(r.get(metric_key)), 2)
        except (TypeError, ValueError):
            continue
        close = r.get("price")
        rows.append({
            "ticker": r.get("ticker"),
            "symbol": r.get("symbol"),
            "name": r.get("name"),
            "change_pct": change,
            "close": round(float(close), 2) if close not in (None, "") else None,
            "date": str(r.get("latest_date") or "")[:10] or None,
        })
    if not rows:
        return None

    rows.sort(key=lambda x: x["change_pct"], reverse=not losers)
    top = rows[:15]
    direction = "biggest decliners" if losers else "biggest gainers"
    date_counts = Counter(r["date"] for r in rows if r["date"])
    session_date = max(date_counts, key=lambda d: (date_counts[d], d)) if date_counts else None

    answer = _movers_said(prompt, top, losers=losers, session=session_date, window=window)
    leader = top[0]["symbol"] or top[0]["ticker"]
    return {
        "answer": answer,
        "mode": "movers",
        "success": True,
        "model_used": "local",
        "target_stock": None,
        "backtest": None,
        "scan": {
            "session_date": session_date,
            "window": window,
            "direction": direction,
            "coverage": len(rows),
            "universe": len(rows_raw),
            "ready": True,
            "rows": top,
        },
        "suggestions": [
            "Show me the biggest gainers instead" if losers else "Show me the biggest losers instead",
            "Show only the large companies from this list",
            f"Backtest: buy {leader} when RSI crosses below 30, sell when it crosses 70",
        ],
    }


def _movers_unavailable_message(prompt: str) -> dict[str, Any]:
    """Returned for NSE movers when the snapshot isn't populated yet. We do NOT
    fall back to an in-process 2,142-stock scan — that is what exhausts small
    hosts. The daily off-server snapshot build keeps this table fresh."""
    losers = bool(_LOSERS_RE.search(prompt.lower()))
    direction = "biggest decliners" if losers else "biggest gainers"
    return {
        "answer": (
            "I don't have today's full-market scan ready yet. The daily market snapshot "
            "hasn't been built. Once it's populated I can instantly rank the top movers "
            "across every NSE stock. Please try again shortly."
        ),
        "mode": "movers",
        "success": True,
        "model_used": "local",
        "target_stock": None,
        "backtest": None,
        "scan": {
            "session_date": None,
            "direction": direction,
            "coverage": 0,
            "universe": 0,
            "ready": False,
            "rows": [],
        },
        "suggestions": [
            "Which large companies are near their year high?",
            "Analyze RELIANCE",
            "Backtest a momentum strategy on TCS",
        ],
    }


def _market_movers(
    prompt: str,
    known_stocks: list[dict[str, Any]] | None,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Movers from the persistent snapshot (instant, restart-proof). Small
    universes (e.g. US) still scan live in memory."""
    group = _detect_group(prompt)
    rows_raw = _snapshot_rows_for_group(group)
    if rows_raw:
        result = _market_movers_from_snapshot(prompt, rows_raw, history)
        if result is not None:
            return result
    # The precomputed snapshot is empty (e.g. the daily off-server build hasn't run).
    # The old behaviour dead-ended here with a static "try again shortly" message that
    # never actually started a build — so it stayed broken forever. Instead, fall
    # through to the in-memory mover scan: it kicks off a background full-universe
    # build, caches/persists it, waits briefly, and returns best-effort results with
    # live progress. Subsequent asks then return the complete ranking.
    try:
        return _market_movers_inmemory(prompt, known_stocks, history)
    except ValueError:
        # Genuinely nothing to scan (no catalog yet) — surface the honest message.
        return _movers_unavailable_message(prompt)


def _market_movers_inmemory(
    prompt: str,
    known_stocks: list[dict[str, Any]] | None,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    group = _detect_group(prompt)
    universe = _group_universe(group, known_stocks)
    if not universe:
        raise ValueError("No stocks available to scan.")

    # Ensure the snapshot is building/ready, then read whatever is available now.
    state = _start_snapshot_build(group, universe)

    # On a cold cache the snapshot starts empty. Give it a brief head start so the
    # first market-wide question returns real names rather than nothing -- but never
    # block for long: the full build keeps running in the background regardless.
    deadline = time.time() + _MOVERS_WARMUP_WAIT
    while time.time() < deadline:
        with _snap_lock:
            ready = state["status"] == "ready"
            have = len(state["moves"])
        if ready or have >= _MOVERS_MIN_ROWS:
            break
        time.sleep(1.0)

    with _snap_lock:
        moves_snapshot = dict(state["moves"])
        status = state["status"]
        done, total = state["done"], state["total"]

    target = _target_date(prompt)
    losers = bool(_LOSERS_RE.search(prompt.lower()))

    rows: list[dict[str, Any]] = []
    for ticker, info in moves_snapshot.items():
        move = _move_from_series(info["series"], target)
        if move is not None:
            rows.append({"ticker": ticker, "symbol": info.get("symbol"), "name": info.get("name"), **move})

    if not rows:
        # Still warming up with nothing usable yet: tell the user plainly and let
        # them retry, instead of falling through to the generic error path.
        if status != "ready":
            pct = int(done / total * 100) if total else 0
            return {
                "answer": (
                    "I'm scanning the full market right now to answer that accurately "
                    f"(about {pct}% done). Give me a few seconds and ask again, and I'll have "
                    "the complete list of movers for that session."
                ),
                "mode": "movers",
                "success": True,
                "model_used": "local",
                "target_stock": None,
                "backtest": None,
                "scan": {
                    "session_date": None,
                    "direction": "biggest decliners" if losers else "biggest gainers",
                    "coverage": len(moves_snapshot),
                    "universe": total,
                    "ready": False,
                    "rows": [],
                },
                "suggestions": [
                    "Show me the top gainers on Friday",
                    "Show me the biggest losers last week",
                    "Backtest a momentum strategy on RELIANCE",
                ],
            }
        raise ValueError("I don't have price data for that period yet.")

    # Anchor every mover to ONE coherent session: the date the most stocks share
    # (ties broken toward the most recent), so the list isn't a jumble of dates.
    date_counts = Counter(r["date"] for r in rows)
    max_count = max(date_counts.values())
    session_date = max(d for d, c in date_counts.items() if c == max_count)
    rows = [r for r in rows if r["date"] == session_date]

    rows.sort(key=lambda r: r["change_pct"], reverse=not losers)
    top = rows[:15]
    direction = "biggest decliners" if losers else "biggest gainers"

    answer = _movers_said(prompt, top, losers=losers, session=session_date, currency="$" if group == "US" else "₹")
    model_used = "local"

    # Be honest if the full-market scan is still warming up. Appended after the
    # model's answer so the model itself never narrates backend mechanics.
    if status != "ready":
        pct = int(done / total * 100) if total else 0
        answer = (
            f"{answer}\n\n_(Still scanning the full market, about {pct}% done. "
            f"This list covers the {len(moves_snapshot)} stocks checked so far; "
            f"ask again in a moment for the complete ranking.)_"
        )

    return {
        "answer": answer,
        "mode": "movers",
        "success": True,
        "model_used": model_used,
        "target_stock": None,
        "backtest": None,
        "scan": {
            "session_date": session_date,
            "direction": direction,
            "coverage": len(moves_snapshot),
            "universe": total,
            "ready": status == "ready",
            "rows": top,
        },
        "suggestions": [
            "Show me the biggest gainers instead" if losers else "Show me the biggest losers instead",
            f"Backtest: buy {top[0]['symbol'] or top[0]['ticker']} when RSI crosses below 30, sell when it crosses 70",
        ],
    }


# ── Mode: technical / ROI (reuse stock_ai_service) ─────────────────────────────
_WANTS_A_VIEW = re.compile(
    r"\b(?:(?<!what )(?:is|are)|does|do|did|should|why|how|trend(?:ing)?|bullish|bearish|over(?:bought|sold)|strong|weak|good|bad|mean)\b", re.IGNORECASE
)


_ONLY_ANOTHER_NAME = re.compile(r"(?:(?:and|now|then|so|ok|okay|what|how|about|same|for|in|on|with|of|if|it|the|a|share|stock|instead|too|also|as|well)\b[\s,.?!]*)+", re.IGNORECASE)


def _asked_before(question: str, history: list[dict[str, Any]] | None, stocks: list[dict[str, Any]]) -> str | None:
    """The price, the purchase, the indicators or the moves asked for before "And in Reliance?"."""
    if not _ONLY_ANOTHER_NAME.fullmatch(without_names(question, stocks).strip()):
        return None
    for turn in reversed(history or []):
        said = str(turn.get("content") or "")
        if turn.get("role") == "user" and not _ONLY_ANOTHER_NAME.fullmatch(without_names(said, stocks).strip()):
            return said if kind_of(said) or asks_how_it_did(without_names(said, stocks)) else None
    return None


_WHICH_ONE = re.compile(
    r"^(?:(?:and|so|then|ok|okay)[\s,]+)*which(?: one| of (?:them|these|those|the (?:two|three))| share| stock| company| bank)? "
    r"(?:has|have|did|does|is|was|gave|pays|earns|makes|looks|performed|rose|fell|gained|lost|returned)\b",
    re.IGNORECASE,
)  # fmt: skip


def _to_choose_from(question: str, history: list[dict[str, Any]] | None, stocks: list[dict[str, Any]]) -> list[str]:
    """The companies that "Which did better this year?" is about: those of the question before it, and where that was
    "And Infosys?" or "Has it beaten Infosys?" also those of the one it went on from."""
    shares: list[str] = []
    if _WHICH_ONE.match(question) and not find_shares(question, stocks):
        for said in (str(turn.get("content") or "") for turn in reversed(history or []) if turn.get("role") == "user"):
            if _WHICH_ONE.match(said) and not find_shares(said, stocks):
                continue
            shares = list(dict.fromkeys([*find_shares(said, stocks), *shares]))
            if not (_ONLY_ANOTHER_NAME.fullmatch(without_names(said, stocks).strip()) or (len(shares) == 1 and _COMPARES.search(said))):
                break
    return shares if len(shares) > 1 else []


def _of_one_share(question: str, ticker: str, stocks: list[dict[str, Any]], before: str | None = None) -> Said | None:
    """Bullseye's own call on a share, how it did next to an index, or how it did. `before` is the question that
    "And Infosys?" goes on from."""
    symbol, name, index = ticker.split(".")[0], _company_name(ticker, stocks) or ticker, index_beside(question, ticker)
    if ticker.endswith(".NS"):
        said = call_on(without_names(question, stocks), symbol, name)
        if said:
            return said
    beside = against(question, ticker, name, index, index_name(index)) if index and len(find_shares(question, stocks)) < 2 else None
    if beside:
        return Said(beside, [f"How has {symbol} done over the last year?", f"Is {symbol} expensive compared with its sector?", f"Backtest: buy {symbol} when RSI crosses below 30, sell when it crosses 70"])
    named = [] if before else find_shares(question, stocks)
    shares = named if ticker in named else [ticker, *named]  # "How has it done compared with Infosys?"
    return shares_did(without_names(before or question, stocks), [(share, _company_name(share, stocks) or share) for share in shares[:5]])


def _looked_up(prompt: str, ticker: str, name: str | None, history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Numbers read from one share's own prices, in exact words unless the question asks what they mean."""
    found, symbol = look_up(prompt, ticker, name), ticker.split(".")[0]
    answer, model_used = found.answer, "local"
    if found.more and _WANTS_A_VIEW.search(prompt):
        answer, model_used = _narrate("\n".join([found.answer, *found.more]), prompt, found.answer, history=history, exact=True)
    return _reply(
        answer,
        found.mode,
        model_used,
        target_stock=ticker,
        suggestions=[
            f"Backtest: buy {symbol} when RSI crosses below 30, sell when it crosses 70",
            f"What are the support and resistance levels of {symbol}?" if found.mode == "technical" else f"Current RSI and 50-day average for {symbol}",
            f"How has {symbol} done over the last year?",
        ],
    )


def _about_a_share(
    prompt: str,
    ticker: str,
    known_stocks: list[dict[str, Any]] | None,
    history: list[dict[str, Any]] | None = None,
    named: bool = True,
) -> dict[str, Any]:
    """Anything else about one company, answered from its own prices and figures."""
    turns = [
        {"role": turn["role"], "content": str(turn.get("content") or "").strip()[:1500]}
        for turn in (history or [])[-4:]
        if turn.get("role") in {"user", "assistant"} and str(turn.get("content") or "").strip()
    ]
    answer, by_a_model = answer_about_share(prompt, ticker, known_stocks, turns, named, _company_name(ticker, known_stocks) or ticker.split(".")[0])
    symbol = ticker.split(".")[0]
    next_ones = {
        "year": f"How has {symbol} done over the last year?",
        "risk": f"What are the main risks for {symbol}?",
        "rsi": f"Current RSI and 50-day average for {symbol}",
        "backtest": f"Backtest: buy {symbol} when RSI crosses below 30, sell when it crosses 70",
    }
    return {
        "answer": answer,
        "mode": "general",
        "success": True,
        "model_used": "ai" if by_a_model else "local",
        "target_stock": ticker,
        "context_used": True,
        "backtest": None,
        "scan": None,
        "suggestions": [question for word, question in next_ones.items() if word not in prompt.lower()][:3],
    }


# A question about the list just shown, not about the whole market.
_OF_THE_LIST = re.compile(
    r"\b(?:this|that|the) list\b|\b(?:these|those) (?:names?|stocks?|shares?|companies|results?|ones|banks?)\b|"
    r"\b(?:of|from|among) (?:them|these|those)\b",
    re.IGNORECASE,
)
_LIST_ROWS = 20  # Rows sent with an answer; the Stocks page has the rest.


def _list_before(history: list[dict[str, Any]] | None) -> str | None:
    """The question behind the last list of the chat, with what narrowed it down since.
    "Only the low-debt ones from this list" says little without it."""
    asked: list[str] = []
    for turn in reversed(history or []):
        said = str(turn.get("content") or "").strip()
        if turn.get("role") != "user" or not said or wants_a_test(said) or limits_of(said):
            continue
        asked.append(said)
        if not _OF_THE_LIST.search(said):
            return ". Then, from that list only: ".join(part.rstrip(" .?!") for part in reversed(asked)) if _classify(said, None) in {"SCREENER", "MOVERS"} else None
    return None


def _shares_listed(question: str, stocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The shares of the list that a question made."""
    if _classify(question, None) == "MOVERS":
        rows = (_market_movers(question, stocks).get("scan") or {}).get("rows") or []
    else:
        rows = [row.get("stock") or {} for row in intelligent_smart_search(question, [], mode="nl").get("rows") or []]
    return [row for row in rows if row.get("ticker")]


def _list_result(answer: str, model_used: str, found: dict[str, Any], suggestions: list[str]) -> dict[str, Any]:
    reading = str(found.get("summary") or found.get("explanation") or "").strip()
    return {
        "answer": answer,
        "mode": "screener",
        "success": True,
        "model_used": model_used,
        "target_stock": None,
        "backtest": None,
        "scan": None,
        "screener": {
            "rows": (found.get("rows") or [])[:_LIST_ROWS],
            "count": found.get("count") or 0,
            "more": bool(found.get("more")),
            "columns": found.get("columns") or [],
            "table": found.get("table"),
            "sql": found.get("generated_sql"),
            "matchedRules": [],
            "explanation": reading,
            "source": found.get("source"),
        },
        "suggestions": suggestions,
    }


# A figure of the table as people say it. Bare numbers made "₹28,847 crore" into "₹28.85 billion".
_SAID_WITH_UNITS = {
    "price": "share price ₹{:,.2f}", "change_pct": "last day {:+.1f}%", "gap_pct": "opened {:+.1f}% from the close before",
    "market_cap_cr": "market value ₹{:,.0f} crore", "trailing_pe": "P/E {:.1f}", "forward_pe": "P/E on expected profit {:.1f}",
    "price_to_book": "price-to-book {:.2f}", "roe": "return on equity {:.1f}%", "roa": "return on assets {:.1f}%", "debt_to_equity": "debt-to-equity {:.2f}",
    "revenue_growth": "sales growth {:+.1f}%", "profit_growth": "profit growth {:+.1f}%", "earnings_quarterly_growth": "last quarter's profit {:+.1f}%",
    "dividend_yield": "dividend yield {:.2f}%", "operating_margin": "operating margin {:.1f}%", "profit_margin": "net margin {:.1f}%", "beta": "beta {:.2f}",
    "rsi14": "RSI {:.0f}", "mfi14": "money flow index {:.0f}", "sma20": "20-day average ₹{:,.2f}", "sma50": "50-day average ₹{:,.2f}", "sma200": "200-day average ₹{:,.2f}",
    "ret_1w": "past week {:+.1f}%", "ret_1m": "past month {:+.1f}%", "ret_3m": "past three months {:+.1f}%", "ret_6m": "past six months {:+.1f}%", "ret_1y": "past year {:+.1f}%",
    "high_52w": "52-week high ₹{:,.2f}", "low_52w": "52-week low ₹{:,.2f}", "vol_ratio": "volume {:.1f} times its usual",
}
_IN_RUPEES = {"market_cap": "market value", "total_debt": "debt", "total_cash": "cash"}


def _with_its_unit(column: str, value: Any) -> str | None:
    if value is None or isinstance(value, str) or value != value:
        return None
    if column in _IN_RUPEES:
        return f"{_IN_RUPEES[column]} ₹{value / 1e7:,.0f} crore"
    return _SAID_WITH_UNITS[column].format(value) if column in _SAID_WITH_UNITS else None


def _screening_answer(
    prompt: str,
    known_stocks: list[dict[str, Any]] | None,
    history: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """The shares that fit what was asked, found by the Stocks page's own reader.

    It knows sectors, themes and every number of the table, which has no US shares.
    None means that it was no question for a list."""
    if _detect_group(prompt) == "US":
        return _reply(
            "I can only make lists of Indian shares. I know the P/E, the debt and the growth of the companies on the NSE, but only the prices of US companies. "
            "You can still ask about one US company by its name.",
            "general",
            suggestions=["Cheap, profitable mid caps with low debt", "How has Apple done over the last year?", "Which NSE technology companies have a P/E below 20?"],
        )
    before = _list_before(history) if _OF_THE_LIST.search(prompt) else None
    found = intelligent_smart_search(f"{before}. Then, from that list only: {prompt.rstrip(' .?!')}" if before else prompt, [], mode="nl")
    if found.get("mode") == "answer":
        return None
    if found.get("mode") == "unavailable":
        return _list_result(
            "I could not read that as a list just now, so I did not guess. Try again in a minute, or type it "
            "into the search on the Stocks page, which knows the common filters by itself.",
            "local",
            {},
            [prompt, "Show me the biggest gainers on the last trading day"],
        )

    rows, table = found.get("rows") or [], found.get("table")
    reading = str(found.get("summary") or found.get("explanation") or "").strip().rstrip(".")
    if not rows and not table:
        return _list_result(
            f"No share fits all of that at the latest close. This is how I read it: {reading}. "
            "Loosen one of the conditions and ask again.",
            "local",
            found,
            ["Banks below book value with ROE above 10", "Which large companies are near their year high?"],
        )

    lines = [f"How the question was read: {reading}"]
    if found.get("caveat"):
        lines.append(f"What the data lacks: {found['caveat']}")
    if table:
        lines.append(" | ".join(str(column) for column in table["columns"]))
        lines += [" | ".join(str(value) for value in row) for row in table["rows"][:40]]
        said = f"{reading}. The numbers are below."
        next_up = ["Which sector did best over the last year?", "Cheap, profitable mid caps with low debt"]
    else:
        count = found.get("count") or len(rows)
        lines.append(f"Shares that fit: {'at least ' if found.get('more') else ''}{count}")
        by_symbol = {str(row.get("symbol")): row for row in _snapshot_rows_for_group("NSE")}
        for row in rows[:12]:
            stock = row.get("stock") or {}
            numbers = by_symbol.get(str(stock.get("symbol"))) or {}
            facts = [_with_its_unit(column, numbers.get(column)) for column in found.get("columns") or []]
            lines.append(f"- {stock.get('name') or stock.get('symbol')}: {', '.join(filter(None, facts))}")
        said = f"{'At least ' if found.get('more') else ''}{count} {'share fits' if count == 1 else 'shares fit'}: {reading[:1].lower()}{reading[1:]}."
        first = str((rows[0].get("stock") or {}).get("symbol") or "")
        lower = prompt.lower()
        next_up = [f"Backtest: buy {first} when RSI crosses below 30, sell when it crosses 70"]
        if len(rows) > 3:
            next_up += [
                question
                for word, question in (("debt", "Show only the low-debt ones from this list"), ("large", "Show only the large companies from this list"), ("high", "Show only those near their year high from this list"))
                if word not in lower and not (word == "debt" and re.search(r"bank|financ|lender", lower))
            ]
    answer, model_used = _narrate("\n".join(lines), prompt, said, SCREENER_SYSTEM_PROMPT, history, exact=not table)
    return _list_result(answer, model_used, found, next_up[:3])


# ── App context enrichment (don't send Groq just the bare question) ────────────
def _stock_snapshot(ticker: str) -> tuple[dict[str, Any] | None, str | None]:
    """Compute a real technical snapshot for a resolved ticker from our OHLCV
    data, reusing the same indicator math the stock detail page uses. Returns
    (snapshot_dict, formatted_text), or (None, None) when data is unavailable."""
    try:
        from app.services import stock_ai_service as sai

        raw = get_rescaled_history(ticker, days=400)
        if raw is None or len(raw) < 30:
            return None, None
        frame = sai._add_indicators(sai._prepare_df(raw))
        if frame.empty:
            return None, None

        latest = frame.iloc[-1]
        recent_20 = frame.tail(min(20, len(frame)))
        close = sai._round(latest.get("close"))
        rsi = sai._round(latest.get("RSI_14"))
        sma50 = sai._round(latest.get("SMA_50"))
        ema20 = sai._round(latest.get("EMA_20"))
        macd = sai._round(latest.get("MACD"), 4)
        macd_sig = sai._round(latest.get("MACD_signal"), 4)
        support = sai._round(recent_20["low"].min())
        resistance = sai._round(recent_20["high"].max())

        trend_pct = None
        if len(frame) >= 21:
            old_close = sai._safe_float(frame.iloc[-21].get("close"))
            if old_close and close:
                trend_pct = round((close - old_close) / old_close * 100, 2)
        trend_word = (
            "rising" if (trend_pct or 0) > 1 else "falling" if (trend_pct or 0) < -1 else "roughly flat"
        )
        status = sai._technical_status(rsi)
        if macd is not None and macd_sig is not None:
            macd_read = "bullish (MACD above signal)" if macd > macd_sig else "bearish (MACD below signal)"
        else:
            macd_read = "unavailable"

        snapshot = {
            "ticker": ticker,
            "latest_date": latest.get("day"),
            "latest_close": close,
            "rsi_14": rsi,
            "rsi_status": status,
            "sma_50": sma50,
            "ema_20": ema20,
            "macd": macd,
            "macd_signal": macd_sig,
            "support_20d": support,
            "resistance_20d": resistance,
            "trend_20d_pct": trend_pct,
            "trend_word": trend_word,
        }

        # Pull real fundamentals (P/E, ROE, margins, growth, dividend, market cap)
        # from the daily stock_snapshot table so factual questions like "what is
        # the PE of TCS" are answered with real numbers, not the model's guess.
        fundamentals_lines: list[str] = []
        try:
            from app.services.stock_snapshot_service import snapshot_by_ticker as _snap_by_ticker

            fund = (_snap_by_ticker([ticker], max_age_hours=None) or {}).get(ticker) or {}

            def _add_fund(key: str, label: str) -> None:
                value = fund.get(key)
                if value not in (None, ""):
                    fundamentals_lines.append(f"- {label}: {value}")

            _add_fund("name", "Company")
            _add_fund("sector", "Sector")
            _add_fund("trailing_pe", "P/E (trailing)")
            _add_fund("forward_pe", "P/E (forward)")
            _add_fund("price_to_book", "Price / Book")
            _add_fund("roe", "Return on equity (ROE %)")
            _add_fund("roce", "Return on capital (ROCE %)")
            _add_fund("debt_to_equity", "Debt / equity")
            _add_fund("dividend_yield", "Dividend yield")
            _add_fund("operating_margin", "Operating margin")
            _add_fund("profit_margin", "Profit margin")
            _add_fund("revenue_growth", "Revenue growth")
            _add_fund("profit_growth", "Profit growth")
            _add_fund("market_cap_cr", "Market cap (cr)")
            _add_fund("high_52w", "52-week high")
            _add_fund("low_52w", "52-week low")
            if fundamentals_lines:
                snapshot["fundamentals"] = {
                    k: fund.get(k)
                    for k in (
                        "trailing_pe", "forward_pe", "price_to_book", "roe", "roce",
                        "debt_to_equity", "dividend_yield", "operating_margin",
                        "profit_margin", "revenue_growth", "profit_growth", "market_cap_cr",
                    )
                    if fund.get(k) not in (None, "")
                }
        except Exception as exc:  # noqa: BLE001 - fundamentals are best-effort
            print(f"[AskAI] fundamentals lookup failed for {ticker}: {exc}")

        trend_line = f"- Recent trend: {trend_word}"
        if trend_pct is not None:
            trend_line += f" ({trend_pct:+.2f}% over ~20 sessions)"
        text_lines = [
            f"Stock snapshot for {ticker} (computed from our historical data, as of {latest.get('day')}):",
            f"- Latest close: {close}",
            f"- RSI(14): {rsi} ({status})",
            trend_line,
            f"- SMA 50: {sma50} | EMA 20: {ema20}",
            f"- MACD: {macd_read}",
            f"- 20-day support / resistance: {support} / {resistance}",
        ]
        if fundamentals_lines:
            text_lines.append("Fundamentals (from Bullseye's daily snapshot):")
            text_lines.extend(fundamentals_lines)
        text_lines.append("Note: this is end-of-day data, not a live real-time quote.")
        text = "\n".join(text_lines)
        return snapshot, text
    except Exception as exc:  # noqa: BLE001
        print(f"[AskAI] snapshot failed for {ticker}: {exc}")
        return None, None


def _format_client_context(context: dict[str, Any] | None) -> str | None:
    """Turn the UI-supplied context (selected stock, prediction, page, etc.)
    into a short text block for the model. Ignores empty fields."""
    if not context:
        return None
    lines: list[str] = []
    page = str(context.get("current_page") or "").strip()
    if page:
        lines.append(f"- The user is on the '{page}' screen of the app.")
    symbol = context.get("selected_symbol") or context.get("selected_ticker")
    if symbol:
        lines.append(f"- Stock currently selected in the app: {symbol}.")
    prediction = context.get("prediction")
    if prediction:
        confidence = context.get("confidence")
        if confidence not in (None, ""):
            lines.append(f"- App's prediction for the selected stock: {prediction} (confidence: {confidence}).")
        else:
            lines.append(f"- App's prediction for the selected stock: {prediction}.")
    trend = context.get("trend")
    if trend:
        lines.append(f"- App-reported price trend: {trend}.")
    indicators = context.get("indicators")
    if isinstance(indicators, dict) and indicators:
        joined = ", ".join(f"{k}={v}" for k, v in list(indicators.items())[:12] if v not in (None, ""))
        if joined:
            lines.append(f"- Indicators shown in the app: {joined}.")
    summary = str(context.get("analysis_summary") or "").strip()
    if summary:
        lines.append(f"- Recent analysis summary from the app: {summary[:600]}")
    if not lines:
        return None
    return "App context provided by the product UI:\n" + "\n".join(lines)


# ── Mode: general chat ─────────────────────────────────────────────────────────
def _general_chat(
    prompt: str,
    history: list[dict[str, Any]] | None,
    ticker: str | None = None,
    context: dict[str, Any] | None = None,
    about: str | None = None,
) -> dict[str, Any]:
    """An answer in the model's own words. `about` is the company the question itself names, if any."""
    if not llm_client.any_provider_available():
        return {
            "answer": (
                "I can't reach the AI engine right now (no model API key is configured). "
                "I can still run backtests and stock scans on our data. Try asking something like "
                "\"backtest buy when RSI crosses 30 and sell at 70 on RELIANCE\" or "
                "\"which NSE stocks work best with a gap-up momentum strategy?\""
            ),
            "mode": "general",
            "success": True,
            "model_used": "local",
            "target_stock": None,
            "context_used": False,
            "backtest": None,
            "scan": None,
            "suggestions": [],
        }

    # Build the app-context block from UI-supplied context + a real backend
    # snapshot of the resolved/selected stock. This is what makes answers
    # specific instead of generic.
    context_blocks: list[str] = []
    if about:  # "Zomato" is listed as Eternal, and the model does not know that.
        context_blocks.append(f"The question is about this listed company: {about}.")
    facts = "" if about else facts_about(prompt)
    if facts:
        context_blocks.append(facts)
    client_ctx = _format_client_context(context)
    if client_ctx:
        context_blocks.append(client_ctx)

    snap_ticker = ticker or (str((context or {}).get("selected_ticker") or "").upper() or None)
    snapshot = None
    if snap_ticker:
        snapshot, snap_text = _stock_snapshot(snap_ticker)
        if snap_text:
            context_blocks.append(snap_text)

    # A question that names a listed company is never off topic.
    dated = f"{GENERAL_SYSTEM_PROMPT}\n- Today is {long_day(today())}."
    messages = [{"role": "system", "content": dated if about else f"{dated}\n- {LLM_RULE}"}]
    if context_blocks:
        messages.append(
            {
                "role": "system",
                "content": (
                    "Use the following app context when it is relevant to the question. These are the only "
                    "real, app-provided numbers you have — refer to them directly and do not invent others.\n\n"
                    + "\n\n".join(context_blocks)
                ),
            }
        )
    for turn in (history or [])[-6:]:
        role = turn.get("role")
        content = str(turn.get("content") or "").strip()
        if role in {"user", "assistant"} and content:
            messages.append({"role": role, "content": content[:4000]})
    messages.append({"role": "user", "content": prompt})

    try:
        result = llm_client.chat(messages, temperature=0.4, max_tokens=900)
        answer, model_used = llm_client.plain_dashes(result["text"]), result["model"]
        if is_off_topic_marker(answer):
            answer = OFF_TOPIC_REPLY
    except Exception as exc:  # noqa: BLE001
        print(f"[AskAI] general chat failed: {exc}")
        answer, model_used = (
            "I had trouble generating a response just now. Please try again in a moment.",
            "local",
        )

    return {
        "answer": answer,
        "mode": "general",
        "success": True,
        "model_used": model_used,
        "target_stock": snap_ticker if snapshot else None,
        "context_used": bool(context_blocks),
        "stock_snapshot": snapshot,
        "backtest": None,
        "scan": None,
        "suggestions": [
            "Backtest: buy TCS when RSI crosses below 30, sell when it crosses 70",
            "Which NSE stocks do best with a golden cross strategy?",
            "Explain the difference between win rate and profitability",
        ],
    }


# ── Reply-derived follow-up chips ──────────────────────────────────────────────
# The "Tap to ask next" chips should reflect what THIS answer proposed, not a fixed
# list. We lift the runnable commands the answer quoted (in "quotes" or `backticks`)
# and surface those first, so a tap re-runs exactly the idea the answer suggested.
_RUNNABLE_VERB_RE = re.compile(
    r"^(backtest|back test|scan|screen|show|find|which|what|explain|analy[sz]e|compare|buy|sell|test|rank|list)\b",
    re.IGNORECASE,
)
_RUNNABLE_PHRASE_RE = re.compile(
    r"\b(crosses?|golden cross|death cross|gap up|gap down|moving average|stop[- ]?loss|trailing stop|"
    r"breakout|mean[- ]reversion|momentum|rsi|macd|buy[- ]and[- ]hold)\b",
    re.IGNORECASE,
)


def _looks_runnable(text: str) -> bool:
    t = (text or "").strip()
    if not (8 <= len(t) <= 200) or " " not in t:
        return False
    return bool(_RUNNABLE_VERB_RE.search(t) or _RUNNABLE_PHRASE_RE.search(t))


def _runnable_examples_from_text(answer: str | None) -> list[str]:
    if not answer:
        return []
    snippets = re.findall(r'"([^"\n]{8,200})"', answer) + re.findall(r"`([^`\n]{8,200})`", answer)
    out: list[str] = []
    for raw in snippets:
        s = raw.strip().strip("\"'` ").rstrip(".")
        if _looks_runnable(s) and s not in out:
            out.append(s)
    return out[:4]


def _augment_suggestions(result: dict[str, Any]) -> dict[str, Any]:
    """Front-load the answer's own proposed commands as tappable follow-ups."""
    if not isinstance(result, dict):
        return result
    extracted = _runnable_examples_from_text(result.get("answer"))
    if not extracted:
        return result
    merged: list[str] = []
    for s in extracted + list(result.get("suggestions") or []):
        s = (s or "").strip()
        if s and s not in merged:
            merged.append(s)
    result["suggestions"] = merged[:4]
    return result


def _same_words(text: Any) -> str:
    return re.sub(r"[\W_]+", " ", str(text or "").lower()).strip()


def run_ask_ai(
    prompt: str,
    history: list[dict[str, Any]] | None = None,
    known_stocks: list[dict[str, Any]] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result = _answered(prompt, history, known_stocks, context)
    # Nothing to tap that was asked a moment ago.
    asked = {_same_words(prompt), *(_same_words(turn.get("content")) for turn in history or [] if turn.get("role") == "user")}
    result["suggestions"] = [s for s in result.get("suggestions") or [] if _same_words(s) not in asked]
    return result


def _answered(
    prompt: str,
    history: list[dict[str, Any]] | None = None,
    known_stocks: list[dict[str, Any]] | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("Prompt is required.")
    canned = small_talk_reply(prompt)
    if canned:
        # Returned as-is: _augment_suggestions would add near-copies of the
        # example questions quoted in the reply.
        return ({
            "answer": canned,
            "mode": "general",
            "success": True,
            "model_used": "local",
            "target_stock": None,
            "context_used": False,
            "backtest": None,
            "scan": None,
            "suggestions": [
                "How has TCS performed over the past year?",
                "Backtest: buy RELIANCE when RSI crosses below 30, sell when it crosses 70",
                "What is a P/E ratio and what is a good one?",
            ],
        })

    # Remember the fullest catalog we have ever seen so ticker resolution and the
    # background market scan cover EVERY listed stock, even when a later request
    # happens to arrive with a thinner list.
    _remember_universe(known_stocks)
    universe = _all_known_stocks(known_stocks)

    def named(text: str) -> str | None:
        return find_share(text, universe) or index_in(text)

    a_test = test_asked(prompt, named(prompt), history, named)
    if not a_test:  # "And banks?", "And over the last 5 years?"
        prompt = in_full(prompt, history)
        when = only_when(prompt)
        if when and _last_share(history, universe):
            prompt = f"How has it done {when}?"
        those = _to_choose_from(prompt, history, universe)
        if those:
            prompt = f"{prompt} ({', '.join(those)})"
    question = prompt
    ticker = find_share(prompt, universe)
    if not ticker:
        ticker = _resolve_recent_stock_reference(prompt, history, universe)
        if not ticker and not a_test and _ITS_TARGET.search(prompt):  # "What is the target?" goes on about a call.
            ticker = _last_share(history, universe)
        if ticker:
            prompt = f"{prompt} ({ticker})"
    elif _lacks_a_side(prompt, universe):
        before = _last_share(history, universe)
        if before and before != ticker:
            prompt, ticker = f"{prompt} ({before})", before
    about = f"{_company_name(ticker, universe) or ticker} ({ticker})" if ticker else None
    called = other_name(question, ticker, _company_name(ticker, universe)) if about else None
    # If the prompt itself names no stock, fall back to whatever the UI says is
    # currently selected so general questions still get real context.
    if not ticker and context:
        selected = str(context.get("selected_ticker") or context.get("selected_symbol") or "").upper()
        if selected:
            ticker = selected if "." in selected else (find_share(selected, universe) or selected)
    before = _asked_before(question, history, universe) if about else None
    if before:
        prompt = before
    intent = _classify(prompt, ticker)
    if intent in {"SCREENER", "MOVERS"} and about and len(find_shares(prompt, universe)) == 2 and not _ABOUT_MANY.search(without_names(prompt, universe)):
        intent = "GENERAL"  # "Which is cheaper, HDFC Bank or ICICI Bank?" is no search among all shares.
    asked = test_asked(question, ticker if about else index_in(question), history, named)
    if asked and asked.watch and asked.ticker:
        index = asked.ticker in INDICES
        return _augment_suggestions(_reply(
            f"I cannot watch {'an index' if index else 'one share by itself'} yet. The daily emails check a rule on every NSE share after the market has closed, and name the shares it fires on.",
            "general",
            target_stock=None if index else asked.ticker,
            suggestions=["Email me when a large company falls 5% in a day", f"What are the support and resistance levels of {_short(asked.ticker)}?"],
        ))  # fmt: skip
    if asked and not asked.ticker and any(map(ON_THE_LIST.search, asked.texts)):
        said = next(text for text in reversed(asked.texts) if ON_THE_LIST.search(text))
        turns = [turn.get("content") for turn in history or []]
        asked = asked._replace(listed=_list_before((history or [])[: turns.index(said)] if said in turns else history))
    elif asked and not asked.ticker and not asked.watch and asked.texts == (question,) and not (ON_ALL.search(question) or asked.shares()):
        asked = asked._replace(ticker=ticker)  # The share that the question was opened from.

    result: dict[str, Any] | None = None
    try:
        # About no company: the exchange's hours, how the market did, and Bullseye's own calls and record.
        said = None if asked else _of_one_share(question, ticker, universe, before) if about else market_answer(question)
        if said:
            result = _reply(said.text, "general", target_stock=ticker if about else None, suggestions=said.suggestions)
        elif asked:
            intent = "TEST"
            result = _test_answer(asked, question, history, universe)
        elif intent == "MOVERS":
            result = _market_movers(prompt, universe, history)
        elif intent == "SCREENER":
            result = _screening_answer(prompt, universe, history)
        elif intent in {"PRICE", "TECHNICAL", "ROI"} and ticker:
            result = _looked_up(prompt, ticker, _company_name(ticker, universe), history)
        elif intent == "GENERAL" and ticker and (about or not _EXPLAIN_PATTERNS.search(prompt)):
            result = _about_a_share(prompt, ticker, universe, history, named=bool(about))
    except NoRule as why:
        return _augment_suggestions(_needs_rule_answer(str(why), ticker))
    except Exception as exc:  # noqa: BLE001 - degrade gracefully to a chat answer
        print(f"[AskAI] {intent} handler failed, falling back to chat: {exc}")
        fallback = _general_chat(prompt, history, ticker, context, about)
        fallback["answer"] = f"I could not work out the numbers for that just now. Without them, this is what I can say:\n\n{fallback['answer']}"
        return _augment_suggestions(fallback)

    if result is None:
        result = _general_chat(prompt, history, ticker, context, about)
    if ticker == "TMPV.NS" and _TATA_MOTORS.search(prompt):
        result["answer"] = f"{result['answer']}\n\n{_TATA_MOTORS_NOTE}"
    listed = _company_name(ticker, universe) if called else ""
    if called and result.get("target_stock") == ticker and not all(name.lower() in result["answer"].lower() for name in (called, listed)):
        result["answer"] = f"{called} is listed as {listed}. {result['answer']}"
    return _augment_suggestions(result)
