"""The companies that the nightly table covers.

frontend/app/stocks.ts holds the exchange's list of May 2026, and that list changes every week:
companies are listed, come over from the BSE, or get a new code. By December 2026 the site did
not know 550 companies that trade every day (Jio Platforms, Sterlite Technologies), and showed
twelve under codes that no longer moved (ICICIPRULI has been ICICILIFE since October). So the
build reads Yahoo's list of the exchange each night. Every company in it gets a row, and a code
that is no longer in it is left as it is, until the site drops it (stock_snapshot_service).
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

import yfinance as yf

from app.services.stock_snapshot_service import GONE_AFTER_DAYS, everyday_name

_PAGE = 250  # the most Yahoo gives at once
# A list much shorter than ours is a broken answer, not a sign that half of the exchange closed down.
_ENOUGH = 2000
# How a company's name ends. The exchange cuts names after 24 letters: "KARAMTARA ENGINEERING L".
# Funds and test codes have another ending, or no name.
_COMPANY = re.compile(r"\s(?:l|lt|ltd|limited)\.?$", re.IGNORECASE)
# DALMIASUG-BL, OLAPP-E1, CAMLIN-RE1: block deals, partly paid shares, rights. The small-company board is -SM.
_NOT_THE_SHARE = re.compile(r"-\w{1,3}$")


def on_yahoo() -> dict[str, dict[str, Any]]:
    """Everything Yahoo lists for the NSE, by ticker. Empty when it does not answer."""
    query = yf.EquityQuery("and", [yf.EquityQuery("eq", ["region", "in"]), yf.EquityQuery("eq", ["exchange", "NSI"])])
    found: dict[str, dict[str, Any]] = {}
    start, total = 0, 1
    try:
        while start < total:
            page = yf.screen(query, offset=start, size=_PAGE, sortField="intradaymarketcap", sortAsc=False)
            quotes, total = page.get("quotes") or [], int(page.get("total") or 0)
            if not quotes:
                break
            found.update({str(quote["symbol"]): quote for quote in quotes})
            start += len(quotes)
    except Exception as exc:  # noqa: BLE001 - tonight's table is then built for the companies that are known
        print(f"[Companies] Yahoo's list of the exchange could not be read: {exc}")
        return {}
    if len(found) < _ENOUGH:
        print(f"[Companies] Yahoo's list has only {len(found)} codes; it is not used")
        return {}
    return found


def _company(quote: dict[str, Any]) -> dict[str, Any] | None:
    """The company behind an entry of Yahoo's list, or None for a fund, a right or a test code."""
    ticker = str(quote.get("symbol") or "")
    long, short = (str(quote.get(key) or "").strip() for key in ("longName", "shortName"))
    if _NOT_THE_SHARE.search(ticker.removesuffix(".NS")) or not (_COMPANY.search(long) or _COMPANY.search(short)):
        return None
    name = _COMPANY.sub(" Limited", long or short)
    return {"name": name, "symbol": ticker.removesuffix(".NS"), "exchange": "NSE", "ticker": ticker, "currency": "₹"}


def known(listed: list[dict[str, Any]], stored: dict[str, dict[str, Any]], day: date) -> list[dict[str, Any]]:
    """The companies of stocks.ts, and those that an earlier night added to the table and that still trade."""
    companies = {stock["ticker"]: stock for stock in listed}
    left = {f"{stock['was']}.NS" for stock in listed if stock.get("was")}
    lately = (day - timedelta(days=GONE_AFTER_DAYS)).isoformat()
    for ticker, row in stored.items():
        if ticker.endswith(".NS") and ticker not in companies and ticker not in left and str(row.get("latest_date") or "")[:10] >= lately:
            symbol = str(row.get("symbol") or ticker.removesuffix(".NS"))
            companies[ticker] = {"name": everyday_name(row.get("name") or symbol), "symbol": symbol, "exchange": "NSE", "ticker": ticker, "currency": "₹"}
    return list(companies.values())


def as_listed_now(companies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """These companies with the ones that are new on the exchange, and without the codes that it dropped."""
    found = on_yahoo()
    if not found:
        return companies
    ours = {stock["ticker"] for stock in companies}
    new = [company for ticker, quote in found.items() if ticker not in ours and (company := _company(quote))]
    gone = [stock for stock in companies if stock["ticker"] not in found]
    if len(gone) > len(companies) / 10:
        print(f"[Companies] Yahoo's list lacks {len(gone)} of our {len(companies)} companies; none is dropped")
        gone = []
    for word, some in (("new", new), ("no longer listed", gone)):
        if some:
            print(f"[Companies] {len(some)} {word}: {', '.join(stock['symbol'] for stock in some[:60])}{' ...' if len(some) > 60 else ''}")
    dropped = {stock["ticker"] for stock in gone}
    return [stock for stock in companies if stock["ticker"] not in dropped] + new
