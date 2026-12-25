"""Which company a question is about: "sbi", "State Bank of India" and "SBIN" are one share.

Whole words are compared, the longest name wins, and everyday words that are also
ticker codes only count when typed in capitals. Before, any code or name found
anywhere in the text won: "State Bank of India" gave Bank of India, "Hindustan
Unilever" gave Nile (it is in there: u-NILE-ver), and "low debt" gave Lowe's."""

from __future__ import annotations

import re
import unicodedata
from typing import Any, NamedTuple

# What people call companies whose listed name or code says something else.
CALLED: dict[str, tuple[str, ...]] = {
    "ADANIPORTS": ("adani ports", "adani port"),
    "ADANIENT": ("adani enterprise",),
    "ADANIENSOL": ("adani energy",),
    "APOLLOHOSP": ("apollo hospital", "apollo hospitals"),
    "ASIANPAINT": ("asian paint",),
    "ATGL": ("adani gas",),
    "AWL": ("adani wilmar",),
    "AXISBANK": ("axis",),
    "BAJAJ-AUTO": ("bajaj auto",),
    "BANKBARODA": ("bob", "baroda bank"),
    "BHARATFORG": ("bharat forge",),
    "BHARTIARTL": ("airtel", "bharti"),
    "BPCL": ("bharat petroleum",),
    "CANBK": ("canara",),
    "CENTRALBK": ("central bank of india",),
    "CONCOR": ("concor", "container corporation"),
    "DIVISLAB": ("divis", "divis lab"),
    "DMART": ("d mart", "avenue supermarts", "avenue supermart"),
    "DRREDDY": ("dr reddy", "dr reddys", "reddys lab"),
    "ETERNAL": ("zomato", "blinkit"),
    "GROWW": ("billionbrains",),
    "HAL": ("hindustan aeronautics",),
    "HCLTECH": ("hcl", "hcl tech"),
    "HDFCAMC": ("hdfc amc",),
    "HDFCBANK": ("hdfc",),
    "HDFCLIFE": ("hdfc life",),
    "HEROMOTOCO": ("hero moto", "hero honda"),
    "HINDPETRO": ("hpcl", "hindustan petroleum"),
    "HINDUNILVR": ("hul", "hindustan lever"),
    "HONASA": ("mamaearth",),
    "ICICIBANK": ("icici",),
    "ICICIPRULI": ("icici prudential life",),
    "IDEA": ("vodafone", "vi share"),
    "IDFCFIRSTB": ("idfc", "idfc first"),
    "INDHOTEL": ("ihcl", "taj hotels"),
    "INDIGO": ("interglobe", "interglobe aviation"),
    "IOC": ("iocl", "indian oil"),
    "IRFC": ("indian railway finance",),
    "JIOFIN": ("jio", "jio finance", "jio financial"),
    "JSWSTEEL": ("jsw steel",),
    "KOTAKBANK": ("kotak", "kotak bank", "kotak mahindra"),
    "LICHSGFIN": ("lic housing",),
    "LICI": ("lic",),
    "LODHA": ("macrotech",),
    "LT": ("l&t", "larsen", "larsen toubro"),
    "LTF": ("l&t finance",),
    "LTM": ("ltimindtree", "lti mindtree", "mindtree"),
    "LTTS": ("l&t technology",),
    "M&M": ("m&m", "mahindra", "mahindra mahindra"),
    "M&MFIN": ("mahindra finance",),
    "MARUTI": ("maruti suzuki",),
    "MAZDOCK": ("mazagon", "mazagon dock"),
    "MOTHERSON": ("motherson",),
    "MOTILALOFS": ("motilal oswal", "motilal"),
    "MUTHOOTFIN": ("muthoot",),
    "NATIONALUM": ("nalco",),
    "NAUKRI": ("info edge",),
    "NESTLEIND": ("nestle",),
    "NYKAA": ("fsn e commerce",),
    "OFSS": ("oracle financial",),
    "OIL": ("oil india",),
    "OLAELEC": ("ola", "ola electric"),
    "PAYTM": ("one97", "one 97"),
    "PFC": ("power finance",),
    "PNB": ("punjab national",),
    "POLICYBZR": ("policybazaar", "policy bazaar", "pb fintech"),
    "POWERGRID": ("power grid",),
    "RELIANCE": ("ril",),
    "RVNL": ("rail vikas",),
    "SBICARD": ("sbi card", "sbi cards"),
    "SBILIFE": ("sbi life",),
    "SBIN": ("sbi", "sbi bank", "state bank"),
    "STARHEALTH": ("star health",),
    "SUNPHARMA": ("sun pharma",),
    "TATACONSUM": ("tata consumer",),
    "TCS": ("tata consultancy",),
    "TMCV": ("tata motors cv", "tata motors commercial"),
    "TMPV": ("tata motors", "tatamotors", "tata motors pv", "tata motors passenger"),
    "TORNTPHARM": ("torrent pharma",),
    "ULTRACEMCO": ("ultratech",),
    "UNITDSPR": ("mcdowell",),
    "UTIAMC": ("uti amc",),
    "GOOGL": ("google", "alphabet"),
    "META": ("facebook",),
    "NVDA": ("nvidia",),
    "RTX": ("raytheon",),
}  # fmt: skip

# Ticker codes and company names that are ordinary words, places, months or whole
# groups of companies in a question. As a code they count when typed in capitals.
_ALSO_WORDS = frozenset("""
accuracy ace adani advance agi align all alltime alpha amber amt apex app arm avg axis bang bank banks best beta birla block
brigade cambridge campus capital care cash cat central century choice clean coal coastal coin container control cop cost
cotton credit crest crown cub cupid data day dec deep delhi delta den digital dis discover dollar dolphin dow dredging
east emr energy engineers entero escorts ester ethos everest excel exports fact fast feb first five flair focus food
foods fortune fox fusion future garuda gateway general global globe godrej gold good goodluck growth gujarat haryana has
health home honest hon hood hotels hum idea incredible india indian industrial info infra innovation insecticides
insurance intense investment iris it jan jindal jsw jul jun key kings kirloskar land landmark leading life lin linc live
lloyds lovable low madras maharashtra man mar marathon marine market master match max medico metal metals mid modern
monarch money motion national net network new next nile north now nucleus ocean oct oil omni on one onward orient page
panache paper par paramount peak persistent pine pioneer plug port power precision premier prime prestige pro
progressive prudent psa public pyramid quality rain rainbow real reliable responsive retail right rose route royal run
safari sail satellite sci sep shipping sigma signature signet silver simple sky small sms snap snow so solar south
southern spectrum sport square standard star steel sterling strong summit sun sunrise super superior supreme swan
symphony target tata team tech technology telecom tiger til tip titanium today total tourism trade transport triton tvs
union unique united universal updater ups urban us usb value vantage vardhman vertex veto victory vip vision water
wealth well welspun western wheels win wind wise world zen
""".split())
# Codes that mean something else even in capitals: "BSE share price", not "BSE stocks".
_TERMS = {"NSE", "BSE", "PEG", "CCI", "DE", "IPL", "SCI", "ED", "MS"}
_PLURAL = {"stocks", "shares", "companies", "names", "sector"}
# Two words that name a kind of company rather than one company.
_KINDS = {
    "life insurance", "general insurance", "small finance", "housing finance", "commercial vehicles", "central bank",
    "all time", "one point", "share india", "hi tech", "public service", "travel food", "investment trust",
    "energy development", "national standard", "modern threads", "oil natural", "oil natural gas",
}  # fmt: skip
_LEGAL = {"limited", "ltd", "inc", "incorporated", "corporation", "corp", "company", "co", "plc", "holding"}
_LOOSE_ENDS = {
    "industries", "industry", "enterprises", "technologies", "technology", "laboratories", "labs", "products", "services",
    "pharmaceuticals", "holdings", "international", "int", "systems", "solutions", "india", "group", "platforms",
    "wholesale", "suzuki",
}  # fmt: skip
_ONLY_IN_NAMES = {"holdings", "industries", "enterprises", "laboratories", "labs", "pharmaceuticals", "technologies"}
_JOINING = {"of", "the", "for", "in", "a"}
_WORD = re.compile(r"[a-z0-9]+(?:&[a-z0-9]+)*")


class _Index(NamedTuple):
    codes: dict[str, str]  # SBIN -> SBIN.NS
    # First word -> (all words, ticker, sure), longest first. A name that is also an ordinary
    # word or phrase ("Symphony", "General Insurance") is not sure.
    names: dict[str, list[tuple[tuple[str, ...], str, bool]]]


_indexes: dict[tuple[int, str, str], _Index] = {}


def _words(text: str) -> list[str]:
    """Lower-case words: no accents, "&", "and" or "'s", and initials joined ("J. B." is "jb", "L & T" is "l&t")."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))
    joined: list[str] = []
    initials = False
    plain = re.sub(r"\b([a-z]) ?& ?([a-z])\b", r"\1&\2", re.sub(r"['’]s\b", "", plain))
    for word in _WORD.findall(re.sub(r"['’]", "", plain)):
        if word == "and":
            continue
        if initials and len(word) == 1:
            joined[-1] += word
        else:
            joined.append(word)
        initials = len(word) == 1 and word not in {"a", "i"}
    return joined


def _names_of(name: str) -> tuple[list[tuple[str, ...]], list[tuple[str, ...]]]:
    """The whole name, and the shorter ways people say it: "Reliance Industries Limited" is also
    "Reliance Industries" and "Reliance"; "Adani Green Energy Limited" is also "Adani Green"."""
    inside = [part for part in re.findall(r"\(([^)]+)\)", name.lower()) if part not in {"india", "i", "e"}]
    outside = re.sub(r"\([^)]*\)", " ", re.sub(r"^the\s", "", name.lower()))
    listed = tuple(w for w in _words(outside) if w not in {"limited", "ltd"})
    bare = tuple(w for w in listed if w not in _LEGAL)
    whole = [listed, bare, *([(*listed, *_words(inside[0]))] if inside else [])]
    short = [*(tuple(_words(part)) for part in inside), *(listed[:n] for n in range(2, len(listed)))]
    while len(bare) > 1 and bare[-1] in _LOOSE_ENDS:
        bare = bare[: -2 if bare[-2] == "of" else -1]  # "Railtel Corporation of India"
        short.append(bare)
    return whole, short


def _says_enough(name: tuple[str, ...], *, whole: bool = False) -> bool:
    """Whether these words can only mean a company, and not an ordinary phrase."""
    if not name or name[-1] in _JOINING or " ".join(name) in _KINDS:
        return False
    if len(name) == 1:
        return len(name[0]) > 2 and name[0].upper() not in _TERMS and name[0] not in _ALSO_WORDS | _LOOSE_ENDS | _LEGAL
    # "Supreme Holdings" is a company, "digital services" is not.
    return whole or name[-1] in _ONLY_IN_NAMES or not (_ALSO_WORDS | _LOOSE_ENDS | _LEGAL | _JOINING).issuperset(name)


def _index_of(stocks: list[dict[str, Any]]) -> _Index:
    key = (len(stocks), str(stocks[0].get("ticker")), str(stocks[-1].get("ticker")))
    kept = _indexes.get(key)
    if kept:
        return kept
    codes: dict[str, str] = {}
    wholes: dict[tuple[str, ...], str] = {}
    shorts: dict[tuple[str, ...], set[str]] = {}
    # Indian shares first (HAL is Hindustan Aeronautics here, not Halliburton), and of those the ones in our table.
    for stock in sorted(stocks, key=lambda s: (str(s.get("exchange") or "NSE") not in {"NSE", "BSE"}, "full_name" not in s)):
        code, ticker = str(stock.get("symbol") or "").upper(), str(stock.get("ticker") or stock.get("symbol") or "").upper()
        if not code:
            continue
        codes.setdefault(code, ticker)
        if "DVR" in code:  # A second kind of share of the same company.
            continue
        for name in {str(stock.get("name") or ""), str(stock.get("full_name") or "")}:
            whole, short = _names_of(name)
            for one in filter(None, whole):
                wholes.setdefault(one, ticker)
            for one in filter(_says_enough, short):
                shorts.setdefault(one, set()).add(ticker)
    owners = {name: (next(iter(tickers)), True) for name, tickers in shorts.items() if len(tickers) == 1}
    owners.update({name: (ticker, _says_enough(name, whole=True)) for name, ticker in wholes.items()})
    for code, names in CALLED.items():
        if code in codes:
            owners.update({tuple(_words(name)): (codes[code], True) for name in names})
    by_first: dict[str, list[tuple[tuple[str, ...], str, bool]]] = {}
    for name, (ticker, sure) in owners.items():
        by_first.setdefault(name[0], []).append((name, ticker, sure))
    for same in by_first.values():
        same.sort(key=lambda item: -len(item[0]))
    index = _Index(codes, by_first)
    _indexes.clear()  # One list at a time is enough, and memory is tight.
    _indexes[key] = index
    return index


def find_shares(text: str, stocks: list[dict[str, Any]] | None) -> list[str]:
    """The tickers of the companies the text names, in the order it names them."""
    index = _index_of(stocks) if stocks else _Index({}, {})
    if text.strip().upper() in index.codes:  # Nothing but a code: "SAIL", "idea".
        return [index.codes[text.strip().upper()]]
    found: list[tuple[int, int, int, str]] = []  # where, how long, a code before a name, which

    shouted = text == text.upper()  # Capitals say nothing when everything is in capitals.
    clean = re.sub(r"(?<=\w)['’](?=\w)", "", re.sub(r"['’]s\b", "", text))
    for match in re.finditer(r"(?<![\w&/-])([A-Za-z0-9]+(?:[&-][A-Za-z0-9]+)*)(\.(?:NS|BO)\b)?(?![\w&/])", clean, re.IGNORECASE):
        typed = match.group(1)
        if match.group(2):  # TCS.NS in full.
            found.append((len(_words(clean[: match.start()])), len(_words(typed)), 0, match.group(0).upper()))
            continue
        ticker = index.codes.get(typed.upper())
        if not ticker:
            continue
        unsure = typed.upper() in _TERMS or len(typed) == 1
        if unsure or typed.lower() in _ALSO_WORDS or (len(typed) == 2 and typed.upper() != "LT"):
            meant = re.match(r"\s+(?:ltd|limited|(?:share|stock) price)\b", clean[match.end():], re.IGNORECASE)
            if not meant and (unsure or shouted or typed != typed.upper()):
                continue
        found.append((len(_words(clean[: match.start()])), len(_words(typed)), 0, ticker))

    words = _words(clean)
    for at, word in enumerate(words):
        for name, ticker, sure in index.names.get(word, ()):
            if tuple(words[at : at + len(name)]) != name:
                continue
            after = " ".join(words[at + len(name) : at + len(name) + 2])
            if sure:  # "Indian bank stocks" are many, "Indian Bank" is one; "Mahindra group" is many too.
                many = after.startswith("group") or (after.split(" ")[0] in _PLURAL and _ALSO_WORDS.issuperset(name))
                counts = not many
            else:
                counts = len(name) == len(words) or re.match(r"(?:ltd|limited|(?:share|stock) price)\b", after) is not None
            if counts:
                found.append((at, len(name), 1, ticker))
                break

    # Of two that overlap the longer one is meant.
    clear = [a for a in found if not any(b[1] > a[1] and b[0] < a[0] + a[1] and a[0] < b[0] + b[1] for b in found)]
    at_once: dict[int, str] = {}
    for where, _, _, ticker in sorted(clear):
        at_once.setdefault(where, ticker)
    return list(dict.fromkeys(at_once.values()))


# The indices that a question can be about: their names, and how people write them.
INDICES: dict[str, tuple[str, re.Pattern[str]]] = {
    "^NSEBANK": ("Bank Nifty", re.compile(r"\b(?:the )?(?:bank ?nifty|nifty ?bank)\b", re.IGNORECASE)),
    "^CNXIT": ("Nifty IT", re.compile(r"\b(?:the )?nifty ?it\b", re.IGNORECASE)),
    "^BSESN": ("Sensex", re.compile(r"\b(?:the )?(?:bse )?sensex\b", re.IGNORECASE)),
    "^NSEI": ("Nifty 50", re.compile(
        r"(?<!bank )\b(?:the )?nifty(?: ?50)?\b(?! ?(?:\d|next|mid|small|micro|large|total|auto|pharma|health|fmcg|metal|media|realty|energy|power|oil|psu|private|pvt|fin|infra|commodit|consum|defen|it\b|bank))",
        re.IGNORECASE,
    )),
}  # fmt: skip
_OF_ITS_SHARES = re.compile(r"\b(?:stocks?|shares?|companies|constituents?|members?|weights?|weightage|etfs?|funds?|futures?|options?|lots?)\b", re.IGNORECASE)


def index_in(text: str) -> str | None:
    """The ticker of the index that a text is about. "Nifty 50 stocks with low debt" is about shares."""
    return None if _OF_ITS_SHARES.search(text) else next((ticker for ticker, (_, said) in INDICES.items() if said.search(text)), None)


def index_name(ticker: str | None) -> str | None:
    """ "the Nifty 50", or None for a share."""
    return f"the {INDICES[ticker][0]}" if ticker in INDICES else None


def without_names(text: str, stocks: list[dict[str, Any]] | None) -> str:
    """The text with "it" for every company and index in it: a rule does not depend on whose it is."""
    if index_in(text):
        for _, said in INDICES.values():
            text = said.sub("it", text)
    named = set(find_shares(text, stocks))
    if not named or not stocks:
        return text
    index = _index_of(stocks)
    said = {(code.lower(),) for code, ticker in index.codes.items() if ticker in named}
    said |= {name for same in index.names.values() for name, ticker, _ in same if ticker in named}
    for name in sorted(said, key=lambda words: -sum(map(len, words))):
        words = (r"\s*&\s*".join(map(re.escape, word.split("&"))) for word in name)
        text = re.sub(rf"(?<![\w&]){r'[^a-z0-9]+(?:and[^a-z0-9]+)?'.join(words)}(?:\.(?:NS|BO))?(?:\s+(?:limited|ltd))?(?![\w&])", "it", text, flags=re.IGNORECASE)
    return text


def find_share(text: str, stocks: list[dict[str, Any]] | None) -> str | None:
    """The ticker of the first company the text names, or None."""
    return next(iter(find_shares(text, stocks)), None)
