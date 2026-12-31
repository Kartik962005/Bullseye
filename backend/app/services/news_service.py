"""Company headlines: beside each published call, and archived every evening.

The forecast engine does not read news. It can't yet: Yahoo serves no news for
NSE stocks, and no free source offers past Indian headlines dated well enough
to test whether they would have helped. So two things happen instead:

  * each published call carries up to three headlines about its company, those
    that tell an event first, shown as context and labelled as not used by the
    model;
  * every evening the day's headlines for all forecast stocks are saved (one
    gzip JSON file a day in Storage), so that after a few months news can be
    tested walk-forward like every other input before it is allowed to count.

Headlines come from Google News search, which the stock pages already use.
"""
from __future__ import annotations

import gzip
import json
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from app.core.bounded_cache import BoundedCache

BUCKET = "stock-prices"
PREFIX = "news"
_UA = {"User-Agent": "Mozilla/5.0 (compatible; BullseyeResearch/1.0)"}
# Only at the end: "Container Corporation of India" is not known as "Container of India".
_SUFFIX = re.compile(r"(\s+(ltd|limited|corporation|corp|co|inc|plc)\b\.?)+\s*$", re.IGNORECASE)
# A headline that tells an event a trader would want to know about before the open: a deal, a result,
# a ruling, an incident, a jump or a fall. A date for the next results is none.
_EVENT = re.compile(
    r"\b(merge[srd]?|merger|amalgamation|demerger|acqui(res?|red|ring|sitions?)|takeover|(majority|takes?|taking) control|"
    r"stake|joint venture|jv|deal|buyback|open offer|rights issue|qip|dilution|delist\w*|"
    r"profits?(?! booking)|loss(es)?|revenue|margins?|guidance|force majeure|"
    r"(wins?|bags?|secures?|signs?|awarded)\b.*\b(orders?|contracts?|agreement|project)|"
    r"penalty|fined|raids?|probe|fraud|bans?|banned|licen[cs]e|fda|recalls?|injunction|insolvency|default|"
    r"cyber|breach|fire|blast|shutdown|halts?|cancels?|cancelled|scraps?|collapses?|termination|"
    r"resign(s|ed|ation)?|steps? down|quits?|(appoints?|names?|joins)\b.*\b(ceo|cfo|chairman|managing director)|"
    r"tariffs?|dut(y|ies)|price (hike|cut)s?|"
    r"surges?|soars?|jumps?|plunges?|crash(es)?|tanks?|slumps?|sinks?|lifetime low)\b",
    re.IGNORECASE,
)
# First words shared by several companies, or that mean something else on their own: the next word is needed too.
_GROUP_NAMES = {"tata", "bajaj", "adani", "hindustan", "bharat", "indian", "aditya", "godrej", "mahindra", "jindal",
                "jsw", "max", "sbi", "hero", "hdfc", "icici", "idfc", "bank", "power", "state", "national", "united",
                "apollo", "ashok", "asian", "aurobindo", "avenue", "canara", "cochin", "federal", "godfrey", "hitachi",
                "indus", "jubilant", "kalyan", "motilal", "muthoot", "oberoi", "oracle", "persistent", "phoenix",
                "premier", "prestige", "punjab", "shriram", "siemens", "solar", "supreme", "torrent", "union", "varun",
                "vishal", "waaree"}
_JOINING_WORDS = {"&", "and", "of", "the"}
# Companies that headlines call something other than the start of their registered name.
# These names are searched for, and one of them has to be in the headline.
_SAID_AS = {
    "360ONE": ("360 ONE", "360ONE"),
    "ABCAPITAL": ("Aditya Birla Capital",),
    "BHARTIARTL": ("Airtel",),
    "BSE": ("BSE Ltd", "BSE Limited", "BSE shares", "BSE share price", "BSE stock", "BSE Q3", "BSE Q4"),
    "CONCOR": ("Concor", "Container Corporation"),
    "CUMMINSIND": ("Cummins India",),
    "DMART": ("DMart", "Avenue Supermarts"),
    "GROWW": ("Groww",),
    "GVT&D": ("GE Vernova T&D",),
    "HCLTECH": ("HCLTech", "HCL Tech"),
    "HDFCAMC": ("HDFC AMC", "HDFC Asset"),
    "HINDPETRO": ("HPCL", "Hindustan Petroleum"),
    "HYUNDAI": ("Hyundai Motor India", "Hyundai India"),
    "ICICIAMC": ("ICICI Prudential AMC", "ICICI Prudential Asset"),
    "INDHOTEL": ("IHCL", "Indian Hotels"),
    "INDIGO": ("IndiGo", "InterGlobe Aviation"),
    "IOC": ("IOCL", "Indian Oil Corp", "IndianOil"),
    "IRCTC": ("IRCTC",),
    "IRFC": ("IRFC", "Indian Railway Finance"),
    "LGEINDIA": ("LG Electronics India",),
    "LICI": ("LIC",),
    "LT": ("L&T", "Larsen & Toubro"),
    "LTM": ("LTM Ltd", "LTM Limited", "LTM shares", "LTM share price", "LTIMindtree"),
    "M&MFIN": ("Mahindra Finance", "M&M Financial", "Mahindra & Mahindra Financial"),
    "MAZDOCK": ("Mazagon Dock",),
    "MCX": ("MCX Ltd", "MCX shares", "MCX share price", "MCX stock", "Multi Commodity Exchange"),
    "NATIONALUM": ("NALCO", "National Aluminium"),
    "NESTLEIND": ("Nestle India",),
    "NYKAA": ("Nykaa", "FSN E-Commerce"),
    "OFSS": ("OFSS", "Oracle Financial Services"),
    "OIL": ("Oil India",),
    "ONGC": ("ONGC", "Oil & Natural Gas Corp", "Oil and Natural Gas Corp"),
    "PAYTM": ("Paytm", "One 97 Communications"),
    "PERSISTENT": ("Persistent Systems",),
    "POLICYBZR": ("PB Fintech", "Policybazaar"),
    "PRESTIGE": ("Prestige Estates", "Prestige Group"),
    "SAIL": ("SAIL", "Steel Authority"),
    "SBICARD": ("SBI Card",),
    "SBIN": ("SBI", "State Bank of India"),
    "SUNPHARMA": ("Sun Pharma",),
    "TORNTPHARM": ("Torrent Pharma",),
    "TRENT": ("Trent Ltd", "Trent Limited", "Trent shares", "Trent share price", "Trent stock"),
    "VAML": ("Vedanta Aluminium",),
}
# Names that are also people, ordinary words or other things: the headline has to read like business news too.
_ALSO_WORDS = {"ASTRAL", "BOSCHLTD", "DIXON", "ETERNAL", "FEDERALBNK", "LUPIN", "RECLTD", "SRF", "TITAN", "UPL"}
_BUSINESS = re.compile(
    r"₹|\b(shares?|stocks?|ltd|limited|crores?|cr|lakh|rs|nse|bse|nifty|sensex|q[1-4]|q[1-4]?fy\d\d|profit|revenue|"
    r"earnings|dividend|buyback|stake|brokerages?|ceo|cfo|company)\b",
    re.IGNORECASE,
)
_INPUT_TAX = re.compile(r"\b(c?gst|input tax|availment|section \d+)\b", re.IGNORECASE)
# What the search lists among the news without being any: quote pages, price forecasts, lists of shares, chart
# signals, routine notices; and namesakes: companies abroad, the railways' NTPC exam.
_NOT_NEWS = re.compile(
    r"\bmarket cap\W+\w+:|\bshare price\b.*\b(live|chart)\b|\bfutures contract prices|\binteractive stock chart|"
    r"\bstock price, news|\bseasonal returns|\btrader analysis|\b(asx|jse|nyse|nasdaq|lse|tsx|sgx|euronext)\s?:|"
    r"\bsevern trent|\brrb\b|"
    r"\b(share|stock) price($| (today|target|forecast|analysis|in \d{4}))|\bprice action\b|\bprice target|\btarget price|\bstock (analysis|heatmap|picks?)\b|"
    r"\bvaluation\b.*\bbalance sheet|\bbalance sheet\b.*\bvaluation|\bp/e at\b|\bstop[- ]loss|\bshould you (buy|trade)|\bbuy,? sell or hold|"
    r"\bstocks? (to|under|in focus|today)\b|\bstocks for today|\bbest\b.*\bstocks?\b|\btop (gainers|losers)|\btrade spotlight|"
    r"\boptions? chain|\bopen interest|\b(calls|puts) (on|draw)\b|\bmarubozu|\brsi\b|\bdmas?\b|\btechnical (momentum|strength)|"
    r"\bfutures\b.*\b(chart|price)|\badvanced charts?|\bshareholding\b|\btrading window|\brecord date|\binvestor meetings|"
    r"\bconference call|\bagm\b|\besops?\b|\boption grantees",
    re.IGNORECASE,
)
# Sites whose stories are written from price tables, and posts.
_NOT_A_PAPER = {"equitymaster", "facebook", "fourweekmba", "howl.link", "instagram", "linkedin", "marketsmojo", "reddit",
                "simply wall st", "stockinvest.us", "trade brains portal", "univest", "x.com", "youtube"}
_OTHER_SCRIPT = re.compile(r"[\u0900-\u0dff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")
_CACHE_SECONDS = 3 * 3600
_CACHE = BoundedCache(maxsize=600, max_age=_CACHE_SECONDS)


def company_query(company: str) -> str:
    """The company's name as an exact phrase, without its legal suffix."""
    name = _SUFFIX.sub("", company.replace("&amp;", "&")).replace("(India)", "").strip(" .,")
    return f'"{re.sub(r"\s+", " ", name)}"'


def headlines(query: str, *, days: int = 1, limit: int = 15, timeout: float = 8.0) -> list[dict[str, Any]]:
    """Newest first: title, source, link and publish time (UTC ISO) of matching stories."""
    key = (f"{query}|{limit}", days)
    cached = _CACHE.get(key)
    if cached and time.time() - cached[0] < _CACHE_SECONDS:
        return cached[1]
    q = urllib.parse.quote(f"{query} when:{days}d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"
    with urllib.request.urlopen(urllib.request.Request(url, headers=_UA), timeout=timeout) as response:
        root = ET.fromstring(response.read())
    stories: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in root.findall(".//item"):
        raw = (item.findtext("title") or "").strip()
        title, _, source = raw.rpartition(" - ") if " - " in raw else (raw, "", "")
        title = " ".join((title or raw).split())
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "").astimezone(timezone.utc).isoformat(timespec="minutes")
        except (TypeError, ValueError):
            published = None
        stories.append({"title": title, "source": source.strip() or (item.findtext("source") or "").strip(),
                        "url": (item.findtext("link") or "").strip() or None, "published": published})
    stories.sort(key=lambda s: s["published"] or "", reverse=True)
    stories = stories[:limit]
    _CACHE[key] = (time.time(), stories)
    return stories


def name_key(company: str) -> str:
    """The shortest part of a company's name that identifies it in a headline:
    "Patanjali", but "IDFC First" and "Tata Power"."""
    words = company_query(company).strip('"').split()
    if not words:
        return ""
    first = words[0]
    if (len(first) < 5 or first.lower() in _GROUP_NAMES) and len(words) > 1:
        take = 2
        while take < len(words) and words[take - 1].lower() in _JOINING_WORDS:
            take += 1
        return " ".join(words[:take])
    return first


def _says(title: str, name: str) -> bool:
    """One word has to stand on its own ("Titan", not "Titans"), and in capitals when it is a short
    abbreviation ("GAIL", not "Gail") or a bank called Indian Bank. The last of several may go on
    ("Sun Pharma" in "Sun Pharmaceutical")."""
    pattern = r"(?<![\w&-])" + re.escape(name) + ("" if " " in name else r"(?![\w&-])")
    exact = (name.isupper() and len(name) < 5) or name == "Indian Bank"
    return bool(re.search(pattern, title, 0 if exact else re.IGNORECASE))


def names_company(title: str, company: str, symbol: str = "") -> bool:
    """Is the headline about this company? The search also returns stories that only mention it inside."""
    plain = title.replace("\u2019", "'").replace("Dr.", "Dr").replace("é", "e")
    if _NOT_NEWS.search(plain):
        return False
    said = _SAID_AS.get(symbol) or (name_key(company).replace("Dr.", "Dr"), symbol)
    if not any(name and _says(plain, name) for name in said):
        return False
    if symbol == "ITC" and _INPUT_TAX.search(plain):  # the tax credit, not the company
        return False
    return symbol not in _ALSO_WORDS or bool(_BUSINESS.search(plain))


def _is_about(title: str, company: str, symbol: str) -> bool:
    """`names_company`, and the company finder of the Ask page agrees: it tells "SBI Life" from SBI,
    "Vedanta Aluminium" from Vedanta, and a central bank from the Central Bank of India."""
    if not names_company(title, company, symbol):
        return False
    try:
        from app.services.share_finder import find_shares
        from app.services.stock_snapshot_service import catalog_stocks

        stocks = catalog_stocks()
        found = find_shares(title, stocks) if symbol and stocks else None
    except Exception as exc:  # noqa: BLE001 - a call is published with or without its headlines
        print(f"[News] companies could not be told apart: {exc}")
        found = None
    # The names in _SAID_AS were chosen by hand: they count unless the finder sees another company.
    return found is None or f"{symbol}.NS" in found or (symbol in _SAID_AS and not found)


def _from_a_paper(story: dict[str, Any]) -> bool:
    """In English, and from neither a price site nor a social network."""
    return str(story.get("source") or "").lower() not in _NOT_A_PAPER and not _OTHER_SCRIPT.search(story.get("title") or "")


def tells_an_event(story: dict[str, Any]) -> bool:
    return bool(_EVENT.search(story.get("title") or ""))


def beside_a_call(stories: list[dict[str, Any]], company: str, symbol: str = "", limit: int = 3) -> dict[str, Any]:
    """The headlines to show with a call: about its own company, those that tell an event first, else the
    newest first. `big_news` says whether the first one tells an event."""
    own = [story for story in stories if _from_a_paper(story) and names_company(story.get("title") or "", company, symbol)]
    shown = sorted(own, key=lambda story: not tells_an_event(story))[:limit]
    return {"stories": shown, "big_news": bool(shown) and tells_an_event(shown[0])}


def _call_query(company: str, symbol: str) -> str:
    said = _SAID_AS.get(symbol)
    query = " OR ".join(f'"{name}"' for name in said) if said else company_query(company)
    return f"({query}) (shares OR stock OR crore OR NSE)" if symbol in _ALSO_WORDS else query


def headlines_about(company: str, symbol: str = "", *, days: int, limit: int) -> list[dict[str, Any]] | None:
    """The latest headlines that name a company. None when the news cannot be reached."""
    try:
        found = headlines(_call_query(company, symbol), days=days, limit=40)
    except Exception as exc:  # noqa: BLE001 - whatever they stand beside is shown without them
        print(f"[News] headlines unavailable for {company}: {exc}")
        return None
    return [story for story in found if _from_a_paper(story) and _is_about(story["title"], company, symbol)][:limit]


def call_headlines(company: str, symbol: str = "", limit: int = 3) -> dict[str, Any] | None:
    """What the news of the last three days has to say about a called company."""
    stories = headlines_about(company, symbol, days=3, limit=40)
    return None if stories is None else beside_a_call(stories, company, symbol, limit)


def archive_path(day: date) -> str:
    return f"{PREFIX}/{day.isoformat()}.json.gz"


def archive_day(day: date, companies: list[tuple[str, str]], *, storage: Any, pause: float = 0.4) -> dict[str, int]:
    """Save the day's headlines for every (ticker, company) and for the market as a whole."""
    stocks: dict[str, Any] = {}
    failed = 0
    for ticker, company in companies:
        try:
            stocks[ticker] = headlines(company_query(company), days=1, limit=15)
        except Exception:  # noqa: BLE001 - keep going; a gap is recorded as None
            stocks[ticker] = None
            failed += 1
        time.sleep(pause)
    try:
        market = headlines("Nifty OR Sensex OR \"stock market\"", days=1, limit=40)
    except Exception:  # noqa: BLE001
        market = None
    payload = gzip.compress(json.dumps({
        "day": day.isoformat(),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Google News search, last 24 hours, per company name",
        "market": market,
        "stocks": stocks,
    }, ensure_ascii=False).encode("utf-8"))
    # The same content type the price files use, which the bucket already accepts.
    storage.from_(BUCKET).upload(archive_path(day), payload, file_options={"content-type": "application/octet-stream", "upsert": "true"})
    return {"stocks": len(companies), "failed": failed, "stories": sum(len(v or []) for v in stocks.values()), "bytes": len(payload)}
