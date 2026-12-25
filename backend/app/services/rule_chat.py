"""Which trading rule a chat is about: a new one, or a change to the one before.

"Add an 8% stop" and "what about Infosys?" say little by themselves. They are read
with the question that they follow, and the changed rule is tested afresh, so that
every number in an answer comes from a test."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, NamedTuple

from app.services.rule_scan import shares_meant, without_groups
from app.services.share_finder import without_names
from app.strategies.rule_reader import NoRule, changed_rule, drops_a_limit, has_condition, limits_of, rule_of


class Asked(NamedTuple):
    """What to test. The rule is only worked out when it is needed: reading it may take a language model."""

    texts: tuple[str, ...]  # The question with the rule, then the changes to it.
    ticker: str | None  # None: the largest companies.
    watch: bool = False  # An email when it fires.
    best: bool = False  # The share that did best in the scan.
    about: bool = False  # A question about the result, which stands above already.
    listed: str | None = None  # The question whose list of shares it is to be tested on.

    def rule(self, stocks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """The rule by itself, without the shares that it is for."""
        first, *changes = (without_groups(without_names(text, stocks)) for text in self.texts)
        rule = rule_of(first)
        for change, asked in zip(changes, self.texts[1:]):
            if not (shares_meant(asked) or ON_THE_LIST.search(asked)) or limits_of(change) or has_condition(change):
                rule = changed_rule(rule, change)
        return rule

    def shares(self) -> dict[str, Any]:
        """The sectors and sizes named on the way. The latest count."""
        return {name: value for text in self.texts for name, value in shares_meant(text).items()}


# ── Is it a test at all? ─────────────────────────────────────────────────────
_TESTS = re.compile(r"\b(?:back[\s-]?test\w*|simulat\w+)\b|^test\b|\btest (?:buying|selling|this|that|the|a|an|it|whether|if)\b", re.IGNORECASE)
_TRADES = re.compile(r"\b(?:buy(?:ing|s)?|bought|sell(?:ing|s)?|enter(?:ing)?|exit(?:ing)?|go(?:ing)? long|purchas(?:e|ing))\b", re.IGNORECASE)
_NO_ORDER = re.compile(
    r"\b(?:an?|strong|good|bad|best) (?:buy|sell)\b|\b(?:buy|sell)[\s-](?:call|rating|side|signal|back)s?\b|"
    r"\b(?:stocks?|shares?|companies|names|what|which)\b[^.?!]{0,30}\bto (?:buy|sell)\b|\bwhat should i\b",
    re.IGNORECASE,
)
_RULES = re.compile(r"\b(?:strateg(?:y|ies)|(?:trading|buying|selling) rules?|rule)\b", re.IGNORECASE)
_OWNS = re.compile(r"(?<!if )\b(?:i|we)(?:'ve|’ve| have| had)? (?:already |just )?(?:bought|own|hold|purchased|invested|sold)\b|\bmy (?:shares|holding|position|stocks?)\b", re.IGNORECASE)
_EXPLAINS = re.compile(
    r"^(?:please |can you |could you )?(?:explain|define|describe|why|tell me about|what(?:'s|’s| is| are| does)|how (?:does|do|to|is|are|can|should)|difference|is there|when (?:should|do|is))\b"
    r"(?! (?:the )?(?:result|return|outcome|win rate))",
    re.IGNORECASE,
)
# A wish for emails, and for the whole market.
WATCH = re.compile(
    r"\b(?:alert|notify|e-?mail|mail|message|ping|remind|warn) me\b|\b(?:daily|e-?mail) (?:alerts?|e-?mails?)\b|\bset (?:up )?an? alert\b|"
    r"\b(?:every|each) (?:morning|evening|night)\b|\bwatch (?:this|that|the|my) (?:rule|strategy)\b|\bwatch (?:it )?for me\b",
    re.IGNORECASE,
)
ON_ALL = re.compile(
    r"\b(?:all|every|each|across|whole|entire|any|other)\b[^.?!]{0,30}\b(?:stocks?|shares?|companies|market|nse|nifty|universe)\b|"
    r"\bwhich\b[^.?!]{0,20}\b(?:stocks?|shares?|companies)\b|\b(?:scan|rank)\b",
    re.IGNORECASE,
)

ON_THE_LIST = re.compile(r"\b(?:on|for|across|with|to) (?:(?:all|each|every one) of )?(?:them|these|those|(?:this|that|the) list)\b", re.IGNORECASE)


def wants_a_test(text: str) -> bool:
    """Whether a question holds a trading rule to try on past prices."""
    if _TESTS.search(text):
        return True
    if _NO_ORDER.search(text) or _OWNS.search(text) or _EXPLAINS.search(text) or not has_condition(text):
        return False
    return bool(_TRADES.search(text) or _RULES.search(text) or WATCH.search(text))


# ── Or does it go on from the last one? ──────────────────────────────────────
_THIS_RULE = re.compile(
    r"\b(?:this|that|the|same|my) (?:same )?(?:trading )?(?:rule|strategy|idea|test|backtest|stop(?:[\s-]loss)?|target)\b|"
    r"\b(?:re-?test|re-?run)\b|\b(?:test|try|run|backtest) (?:it|this|that)\b|\binstead\b",
    re.IGNORECASE,
)
_CHANGES = re.compile(
    r"\b(?:instead|change|make|use|try|set|switch|replace|add|also|only (?:when|if|on|for|in)|what (?:if|about)|how about|with|and|(?:how (?:did|does|would)|did|does|would) (?:it|this|that))\b",
    re.IGNORECASE,
)
_THE_BEST = re.compile(r"\b(?:best|top|first|winning|strongest)\b[^.?!]{0,20}\b(?:share|stock|one|company|performer|result)\b", re.IGNORECASE)
_THE_RESULT = re.compile(
    r"\b(?:trades?|rule|strategy|test|backtest|results?|costs?|charges|brokerage|slippage|buy[\s-]and[\s-]hold|(?:just|simply) holding|win rate|winners?|losers?|drawdown|deepest fall|overfit\w*)\b|"
    r"\b(?:why|how|is|was|did|does)\b[^.?!]{0,20}\b(?:it|this|that)\b[^.?!]{0,20}\b(?:los[et]\w*|win|won|fail\w*|work\w*|bad|good|better|worse|worth)\b",
    re.IGNORECASE,
)
_ANOTHER_SHARE = re.compile(r"^(?:(?:ok|okay|and|now|then|so)[, ]+)*(?:what about|how about|and|try|test|run|same|do|on|for|with|now|does (?:it|this|that) work)\b", re.IGNORECASE)
_OTHER_TOPIC = re.compile(
    r"\bp/?e\b|\b(?:ratio|debt|roe|roce|profits?|sales|revenue|results|earnings|news|prices?|dividends?|valuation|market cap|business|balance|cash|risks?|forecasts?|predictions?|today|yesterday|quarter|chart|support|resistance)\b",
    re.IGNORECASE,
)


def _follows(text: str, ticker: str | None, before: Asked, live: bool) -> Asked | None:
    """What a question makes of the test before it; `live` when that was the question just before."""
    named = bool(_THIS_RULE.search(text))
    if not (live or named):
        return None
    again = before._replace(watch=False, best=False, about=False)
    if WATCH.search(text):
        return again._replace(ticker=None, watch=True)
    if _THE_BEST.search(text) and before.ticker is None and not _EXPLAINS.search(text):
        return again._replace(best=True)
    listed = bool(ON_THE_LIST.search(text)) and not before.watch
    everywhere = bool(ON_ALL.search(text)) and not before.watch
    says_what = bool(limits_of(text)) or drops_a_limit(text) or (has_condition(text) and bool(_CHANGES.search(text) or _TRADES.search(text)))
    more = _CHANGES.search(text) and (shares_meant(text) or re.search(r"\d", text)) and (named or not _OTHER_TOPIC.search(text))
    more = more or (shares_meant(text) and re.search(r"\b(?:back)?test\b|\brun\b", text, re.IGNORECASE))  # "Test it on bank stocks."
    if (says_what or more) and (named or not _EXPLAINS.search(text)):
        kept = before.ticker if not (everywhere or listed or shares_meant(text)) else None
        return again._replace(texts=(*before.texts, text), ticker=ticker or kept, watch=before.watch)
    if listed:
        return again._replace(texts=(*before.texts, text), ticker=None)
    if everywhere and (named or live):
        return again._replace(ticker=None)
    if ticker and ticker != before.ticker and (named or _ANOTHER_SHARE.search(text)) and not _OTHER_TOPIC.search(text):
        return again._replace(ticker=ticker)
    if _THE_RESULT.search(text) and not (_EXPLAINS.search(text) and re.search(r"\b(?:an?|mean(?:s|ing)?)\b", text)) and not (ticker and ticker != before.ticker):
        return before._replace(about=True, best=False)
    return None


def next_test(text: str, ticker: str | None, before: Asked | None, live: bool) -> Asked | None:
    """What a question asks to test, given the last test of the chat. None: it asks for no test."""
    if before and (live or _THIS_RULE.search(text)):
        # "Sell at RSI 60 instead" and "only when it is above its average" are no rules by themselves.
        whole = wants_a_test(text) and re.search(r"\b(?:buy|bought|enter|strategy|cross)", text, re.IGNORECASE) and has_condition(text)
        if not whole or re.search(r"\binstead\b", text, re.IGNORECASE):
            return _follows(text, ticker, before, live)
    if not wants_a_test(text):
        return None
    watch = bool(WATCH.search(text))
    if not ticker and before and live and not watch and not (ON_ALL.search(text) or ON_THE_LIST.search(text)) and not shares_meant(text) and re.search(r"\b(?:it|its|now|also|again)\b|^(?:and|what if|or)\b", text, re.IGNORECASE):
        ticker = before.ticker  # "Now buy when it crosses its 200-day average."
    return Asked((text,), None if ON_ALL.search(text) or (shares_meant(text) and not ticker) else ticker, watch=watch)


def test_asked(
    text: str,
    ticker: str | None,
    history: list[dict[str, Any]] | None,
    share_in: Callable[[str], str | None],
) -> Asked | None:
    """What the latest question asks to test, after going through the chat. `share_in` finds the share that a text names."""
    turns = [(str(turn.get("role")), str(turn.get("content") or "")) for turn in history or []]
    last, live = None, False
    for i, (role, said) in enumerate(turns):
        if role != "user":
            continue
        found = next_test(said, share_in(said), last, live)
        if found and found.best:  # "The best share" is named in the answer.
            answer = next((text for who, text in turns[i + 1 :] if who == "assistant"), "")
            found = found._replace(best=False, ticker=share_in(answer))
        last, live = (found._replace(about=False), True) if found else (last, False)
    return next_test(text, ticker, last, live)


__all__ = ["Asked", "NoRule", "ON_ALL", "ON_THE_LIST", "WATCH", "test_asked", "wants_a_test"]
