"""Tests one trading rule on many shares, for a question about the whole market."""

from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeout
from typing import Any

import pandas as pd

from app.services.data_service import get_rescaled_history
from app.services.intelligent_screener_service import NIFTY_50
from app.services.scan_prices import packed_prices
from app.services.share_lookup import SECTOR_WORDS
from app.strategies.rule_test import costs_of, run_rule

RECENT_MONTHS = 18  # A rule that only worked years ago is of no use today.
_WORKERS = 8
_KEPT_RULES, _KEPT_SEC = 6, 1800
_kept: dict[str, tuple[float, dict[str, dict[str, Any] | None]]] = {}  # The shares done for the latest rules.
_lock = threading.Lock()

# Yahoo's sectors by the names used in India. Banks are told apart by their names.
SECTORS = ("Technology", "Financial Services", "Banks", "Healthcare", "Consumer Cyclical", "Consumer Defensive",
           "Basic Materials", "Industrials", "Energy", "Utilities", "Real Estate", "Communication Services")  # fmt: skip
_SAID_AS = {
    "it": "Technology", "tech": "Technology", "software": "Technology", "information technology": "Technology",
    "bank": "Banks", "banks": "Banks", "banking": "Banks", "finance": "Financial Services", "financial": "Financial Services",
    "financials": "Financial Services", "nbfc": "Financial Services", "nbfcs": "Financial Services", "pharma": "Healthcare",
    "hospital": "Healthcare", "auto": "Consumer Cyclical", "autos": "Consumer Cyclical", "fmcg": "Consumer Defensive",
    "metal": "Basic Materials", "metals": "Basic Materials", "mining": "Basic Materials", "cement": "Basic Materials",
    "power": "Utilities", "oil": "Energy", "oil and gas": "Energy", "realty": "Real Estate", "telecom": "Communication Services",
    **{name.lower(): name for name in SECTORS},
}  # fmt: skip
_NAMES = "|".join(sorted(map(re.escape, _SAID_AS), key=len, reverse=True))
_LEFT_OUT = re.compile(rf"\b(?:skip(?:ping)?|exclud(?:e|ing)|except|avoid(?:ing)?|without|not|no)\s+((?:{_NAMES})\b(?:(?:\s*,\s*|\s+(?:and|or)\s+)(?:{_NAMES})\b)*)", re.IGNORECASE)
_ONLY = re.compile(rf"\b({_NAMES})\s+(?:stocks?|shares?|compan(?:y|ies)|names|sector)\b|\b(banks)\b", re.IGNORECASE)
_SIZES = {"large": (100_000, None), "mid": (30_000, 100_000), "small": (None, 30_000)}  # Crore, as AMFI sorts them.
_SIZE = re.compile(r"\b(large|mid|small)[\s-]?cap", re.IGNORECASE)
_BIG = re.compile(r"\b(?:large|big|largest|biggest) (?:compan(?:y|ies)|stocks?|shares?|firms?)\b", re.IGNORECASE)


_OF_THE_NIFTY = re.compile(
    r"\bnifty(?:\s*50)?\s+(?:stocks?|shares?|compan(?:y|ies)|names)\b|\b(?:stocks?|shares?|compan(?:y|ies)) (?:in|of|from) (?:the )?nifty(?:\s*50)?\b(?!\s*(?:\d|next|mid|small|bank|it\b))", re.IGNORECASE
)


def sector_named(word: str) -> str | None:
    return _SAID_AS.get(word.strip().lower())


def shares_meant(text: str) -> dict[str, Any]:
    """The sectors and sizes that a question limits itself to, in the terms of strategy_engine."""
    meant: dict[str, Any] = {}
    left_out = _LEFT_OUT.search(text)
    if left_out:
        words = re.findall(rf"\b(?:{_NAMES})\b", left_out[1], re.IGNORECASE)
        meant["exclude_sectors"] = list(dict.fromkeys(_SAID_AS[word.lower()] for word in words))
        text = text.replace(left_out[0], " ")
    # "it" is a word before it is a sector: "test it" and "it falls" are no wish for software shares.
    only = [match[1] or match[2] for match in _ONLY.finditer(text) if (match[1] or "").lower() != "it" or match[1] == "IT"]
    if only:
        meant["include_sectors"] = list(dict.fromkeys(_SAID_AS[word.lower()] for word in only))
    size = _SIZE.search(text)
    if size or _BIG.search(text):
        meant["min_market_cap_cr"], meant["max_market_cap_cr"] = _SIZES[size[1].lower() if size else "large"]
    if _OF_THE_NIFTY.search(text):
        meant["nifty_50"] = True
    return meant


def without_groups(text: str) -> str:
    """The text without the sectors and sizes in it, for reading the rule itself."""
    for group in (_LEFT_OUT, _OF_THE_NIFTY, _ONLY, re.compile(rf"{_SIZE.pattern}s?(?: (?:stocks?|shares?|compan(?:y|ies)))?", re.IGNORECASE), _BIG):
        text = group.sub(lambda match: match[0] if match[0].lower().startswith("it ") and not match[0].startswith("IT ") else " stocks ", text)
    return text


def _is_in(row: dict[str, Any], sectors: list[str]) -> bool:
    name, sector = str(row.get("name") or "").lower(), row.get("sector")
    return sector in sectors or ("Banks" in sectors and sector == "Financial Services" and "bank" in name)


def shares_that_fit(rows: list[dict[str, Any]], meant: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    """The largest NSE companies among the rows of stock_snapshot, within those sectors and sizes."""
    least, most = meant.get("min_market_cap_cr"), meant.get("max_market_cap_cr")
    fit = [
        row
        for row in rows
        if str(row.get("ticker") or "").endswith(".NS")
        and (not meant.get("include_sectors") or _is_in(row, meant["include_sectors"]))
        and not (meant.get("exclude_sectors") and _is_in(row, meant["exclude_sectors"]))
        and (not meant.get("nifty_50") or row.get("symbol") in NIFTY_50)
        and (least is None or (row.get("market_cap_cr") or 0) >= least)
        and (most is None or 0 < (row.get("market_cap_cr") or 0) < most)
    ]
    fit.sort(key=lambda row: float(row.get("market_cap_cr") or 0), reverse=True)
    return fit[:limit]


def shares_in_words(meant: dict[str, Any]) -> str:
    """ "bank shares", "large companies without technology shares", or "" for the whole market."""

    def called(sectors: list[Any]) -> str:
        return " and ".join("bank" if sector == "Banks" else SECTOR_WORDS.get(str(sector), str(sector).lower()) for sector in sectors)

    size = next((name for name, ends in _SIZES.items() if ends == (meant.get("min_market_cap_cr"), meant.get("max_market_cap_cr"))), None)
    said = {"large": "large companies", "mid": "mid-sized companies", "small": "small companies"}.get(size or "", "")
    if not size and meant.get("min_market_cap_cr"):
        said = f"companies worth ₹{meant['min_market_cap_cr']:,.0f} crore or more"
    if meant.get("nifty_50"):
        said = "companies of the Nifty 50"
    if meant.get("include_sectors"):
        said = f"{called(meant['include_sectors'])} shares{f' among the {said}' if said else ''}"
    if meant.get("exclude_sectors"):
        said = f"{said or 'all shares'} without {called(meant['exclude_sectors'])} shares"
    return said


FIVE_YEARS = 1825


def prices_for_a_test(ticker: str, days: int = FIVE_YEARS) -> pd.DataFrame | None:
    """A share's prices for a test on it alone: the same ones that a scan uses, and the days since they were packed."""
    packed = packed_prices([ticker]).get(ticker) if days <= FIVE_YEARS else None
    try:
        own = get_rescaled_history(ticker, days=365 if packed is not None else days)
    except ValueError:  # Yahoo does not answer, or does not know the share.
        return packed
    if packed is None or own is None or own.empty:
        return packed if own is None or own.empty else own
    day, last = own["date"].dt.tz_localize(None).dt.normalize(), packed["date"].iloc[-1]
    common = own.loc[day == last, "close"]
    if common.empty or abs(common.iloc[0] / packed["close"].iloc[-1] - 1) > 0.005:  # A split since then.
        return get_rescaled_history(ticker, days=days)
    return pd.concat([packed, own.assign(date=day)[day > last][packed.columns]], ignore_index=True)


def _tested(ticker: str, rule: dict[str, Any], prices: pd.DataFrame | None) -> dict[str, Any] | None:
    """One share's row, or None without enough prices."""
    if prices is None:
        prices = get_rescaled_history(ticker, days=FIVE_YEARS)
    if prices is None or len(prices) < 60:
        return None
    result = run_rule(prices, rule, costs_of(ticker, rule))
    numbers, held = result["summary"] or {}, result["buy_and_hold_return_pct"]
    since = str((pd.Timestamp(result["to"]) - pd.DateOffset(months=RECENT_MONTHS)).date())
    done = [*result["trades"], *([result["open_trade"]] if result["open_trade"] else [])]
    recent = [trade["return_pct"] - result["cost_pct"] for trade in done if trade["buy_date"] >= since]
    return {
        "ticker": ticker,
        "total_trades": numbers.get("total_trades", 0),
        "wins": numbers.get("wins", 0),
        "win_rate": numbers.get("win_rate", 0),
        "total_return_pct": numbers.get("total_return_pct", 0),
        "avg_return_per_trade_pct": numbers.get("avg_return_per_trade_pct", 0),
        "max_drawdown_pct": numbers.get("max_drawdown_pct", 0),
        "buy_hold_pct": held,
        "alpha_pct": round(numbers.get("total_return_pct", 0) - held, 2),
        "recent_trades": len(recent),
        "recent_sum_pct": sum(recent),
        "from": result["from"],
        "to": result["to"],
    }


def _shares_done(rule: dict[str, Any]) -> dict[str, dict[str, Any] | None]:
    """What was worked out for this rule in the last half hour, so that asking again goes on from there."""
    key = json.dumps({name: rule[name] for name in sorted(rule) if name not in {"words", "assumed_exit"}}, sort_keys=True)
    with _lock:
        for old in [old for old, (at, _) in _kept.items() if time.time() - at > _KEPT_SEC]:
            del _kept[old]
        if key not in _kept:
            while len(_kept) >= _KEPT_RULES:
                _kept.pop(next(iter(_kept)))
            _kept[key] = (time.time(), {})
        return _kept[key][1]


def scan_rule(rule: dict[str, Any], stocks: list[dict[str, Any]], budget_sec: float) -> dict[str, Any]:
    """The rule on each share, for as long as the budget lasts. The largest shares, asked first, are done first.
    Without a budget only what is known already counts."""
    done = _shares_done(rule)
    names = {str(stock["ticker"]): stock for stock in stocks if stock.get("ticker")}
    waiting = [ticker for ticker in names if ticker not in done] if budget_sec > 0 else []
    until = time.time() + budget_sec
    packed = packed_prices(waiting) if waiting else {}
    pool = ThreadPoolExecutor(max_workers=_WORKERS)
    try:
        futures = {pool.submit(_tested, ticker, rule, packed.get(ticker)): ticker for ticker in waiting}
        for future in as_completed(futures, timeout=max(1.0, until - time.time())):
            try:
                done[futures[future]] = future.result()
            except Exception as exc:  # noqa: BLE001 - one share without prices must not end the scan
                print(f"[Rules] {futures[future]} could not be tested: {exc}")
                done[futures[future]] = None
    except FuturesTimeout:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    rows = [{**done[ticker], "symbol": stock.get("symbol"), "name": stock.get("name")} for ticker, stock in names.items() if done.get(ticker)]
    traded = sorted((row for row in rows if row["total_trades"]), key=lambda row: row["total_return_pct"], reverse=True)
    trades, recent = sum(row["total_trades"] for row in traded), sum(row["recent_trades"] for row in traded)

    def average(name: str) -> float:
        return round(sum(row[name] for row in traded) / len(traded), 2) if traded else 0.0

    return {
        "scanned": sum(1 for ticker in names if ticker in done),
        "universe": len(names),
        "partial": any(ticker not in done for ticker in names),
        "traded": len(traded),
        "profitable": sum(row["total_return_pct"] > 0 for row in traded),
        "beat_buy_hold": sum(row["alpha_pct"] > 0 for row in traded),
        "avg_total_return_pct": average("total_return_pct"),
        "avg_buy_hold_pct": average("buy_hold_pct"),
        "total_trades": trades,
        "win_rate": round(100 * sum(row["wins"] for row in traded) / trades, 1) if trades else 0.0,
        "avg_return_per_trade_pct": round(sum(row["avg_return_per_trade_pct"] * row["total_trades"] for row in traded) / trades, 2) if trades else 0.0,
        "recent_trades": recent,
        "recent_avg_pct": round(sum(row["recent_sum_pct"] for row in traded) / recent, 2) if recent else 0.0,
        "from": min((row["from"] for row in rows), default=None),
        "to": max((row["to"] for row in rows), default=None),
        "cost_pct": costs_of(next(iter(names), ""), rule),
        "rows": [{key: value for key, value in row.items() if not key.startswith("recent_")} for row in traded],
    }


def worth_watching(scan: dict[str, Any]) -> tuple[bool, str]:
    """Whether a rule did well enough for emails, and the reason in a sentence."""
    trades, each, recent, lately = (scan[name] for name in ("total_trades", "avg_return_per_trade_pct", "recent_trades", "recent_avg_pct"))
    if trades < 30 or recent < 10:
        return False, f"It made only {trades} trades{f', {recent} of them in the last {RECENT_MONTHS} months' if trades >= 30 else ''}: too few to judge it."
    if each <= 0:
        return False, f"It lost {abs(each):.2f}% a trade on average after costs, so it is not worth an email." if each else "It made nothing on average after costs, so it is not worth an email."
    if lately <= 0:
        return False, f"It made {each:.2f}% a trade over the whole time, but lost {abs(lately):.2f}% a trade in the last {RECENT_MONTHS} months."
    return True, f"It made {each:.2f}% a trade on average after costs, and {lately:.2f}% in the last {RECENT_MONTHS} months."
