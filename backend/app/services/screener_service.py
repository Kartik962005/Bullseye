import re
import os
from typing import Any

import pandas as pd
import yfinance as yf

from app.core.bounded_cache import BoundedCache
from app.services.price_rescaling import rescale_history
from app.services.spans import move_over, year_from
from app.services.stock_snapshot_service import frontend_metric_row, snapshot_by_ticker

try:
    _yf_cache_dir = os.path.join(os.getcwd(), ".yfinance-cache")
    os.makedirs(_yf_cache_dir, exist_ok=True)
    yf.set_tz_cache_location(_yf_cache_dir)
except Exception:
    pass

SCREENER_DOWNLOAD_TTL = 900
# Each entry is a whole multi-stock yfinance download (megabytes), one per
# distinct set of stocks and period; unbounded, every screen ever run stayed.
_download_cache = BoundedCache(maxsize=6, max_age=SCREENER_DOWNLOAD_TTL)


def _clean_number(value: Any, fallback: float = 0.0) -> float:
    try:
        numeric = float(value)
        if pd.isna(numeric):
            return fallback
        return round(numeric, 4)
    except Exception:
        return fallback


def _hash_number(value: str, mod: int, offset: int = 0) -> int:
    hash_value = 2166136261
    for char in value:
        hash_value = ((hash_value * 31) + ord(char)) & 0xFFFFFFFF
    return offset + (hash_value % mod)


def _normalize_prompt(prompt: str) -> str:
    clean = prompt.lower()
    replacements = {
        "stockks": "stocks",
        "stocoks": "stocks",
        "stokcs": "stocks",
        "volumne": "volume",
        "avrage": "average",
        "consequtive": "consecutive",
        "circut": "circuit",
        "delivry": "delivery",
        "movile": "mobile",
        "listbanking": "list banking",
        "showbanking": "show banking",
        "bankingsector": "banking sector",
        "consective": "consecutive",
        "consectue": "consecutive",
        "consecutive dyas": "consecutive days",
        "volum": "volume",
        "avergae": "average",
        "avg": "average",
        "greather": "greater",
        "grater": "greater",
        "higer": "higher",
        "small-cap": "small cap",
        "mid-cap": "mid cap",
        "large-cap": "large cap",
        "geenral": "general",
        "questipons": "questions",
    }
    for wrong, right in replacements.items():
        clean = clean.replace(wrong, right)
    clean = clean.replace("volumee", "volume")
    return re.sub(r"\s+", " ", clean).strip()


def _extract_lookback_days(prompt: str) -> int | None:
    if re.search(r"\b(today|intraday)\b", prompt):
        return 1
    if re.search(r"\b(yesterday)\b", prompt):
        return 2
    if re.search(r"\b(this week|1 week|one week|7 days|last week)\b", prompt):
        return 7
    if re.search(r"\b(2 weeks|two weeks|fortnight)\b", prompt):
        return 14
    if re.search(r"\b(1 month|one month|last month)\b", prompt):
        return 30
    if re.search(r"\b(3 months|3-month|three months|quarter)\b", prompt):
        return 90
    if re.search(r"\b(6 months|six months|half year)\b", prompt):
        return 180
    if re.search(r"\b(1 year|one year|12 months|ytd)\b", prompt):
        return 252

    match = re.search(r"(?:last|past|recent)\s+(\d{1,3})\s+(?:trading\s+)?(?:days|sessions)", prompt)
    if match:
        return max(1, min(252, int(match.group(1))))
    return None


def _extract_days(prompt: str, default: int = 4) -> int:
    patterns = [
        r"(?:last|past|recent)\s+(\d{1,2})\s+(?:consecutive\s+)?(?:trading\s+)?(?:days|sessions)",
        r"(\d{1,2})\s+(?:consecutive\s+)(?:trading\s+)?(?:days|sessions)",
        r"(?:up|gained|green|higher|rising).{0,35}?(\d{1,2})\s+(?:trading\s+)?(?:days|sessions)",
    ]
    for pattern in patterns:
        match = re.search(pattern, prompt)
        if match:
            return max(1, min(20, int(match.group(1))))
    return default


def _extract_percent(prompt: str, default: float | None = None) -> float | None:
    match = re.search(r"(?:more than|above|over|greater than|up|gained|gain|return|returns).{0,24}?(\d+(?:\.\d+)?)\s*%", prompt)
    if match:
        return float(match.group(1))
    match = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:gain|return|up|higher)", prompt)
    if match:
        return float(match.group(1))
    return default


def _extract_metric_conditions(prompt: str) -> dict[str, dict[str, Any]]:
    aliases = {
        "trailing_pe": [r"p\/?e", r"pe ratio", r"\bpe\b", r"historical pe"],
        "roe": [r"return on equity", r"\broe\b"],
        "roce": [r"return on capital(?: employed)?", r"\broce\b"],
        "debt_to_equity": [r"debt[-\s]?to[-\s]?equity", r"debt equity", r"\bd\/e\b"],
        "operating_margin": [r"operating margins?", r"opm"],
        "revenue_growth": [r"revenue growth", r"sales growth", r"\brevenue\b", r"\bsales\b"],
        "profit_growth": [r"profit growth", r"earnings growth", r"eps growth"],
        "dividend_yield": [r"dividend yield"],
        "market_cap_cr": [r"market cap(?:italization|italisation)?", r"mcap"],
    }
    operator_words = {
        "below": "<",
        "under": "<",
        "less than": "<",
        "lower than": "<",
        "above": ">",
        "over": ">",
        "greater than": ">",
        "more than": ">",
        "at least": ">=",
        "minimum": ">=",
        "max": "<=",
        "maximum": "<=",
    }
    operator_pattern = r"<=|>=|<|>|=|below|under|less than|lower than|above|over|greater than|more than|at least|minimum|max|maximum"
    conditions: dict[str, dict[str, Any]] = {}
    sqlish_metric_names = [
        ("market_cap_cr", r"market\s+cap(?:italization|italisation)?|mcap"),
        ("revenue_growth", r"sales\s+growth(?:\s*3\s*years?)?|revenue\s+growth(?:\s*3\s*years?)?"),
        ("profit_growth", r"profit\s+growth(?:\s*3\s*years?)?|earnings\s+growth(?:\s*3\s*years?)?"),
        ("roce", r"roce|return\s+on\s+capital(?:\s+employed)?"),
        ("roe", r"roe|return\s+on\s+equity"),
        ("debt_to_equity", r"debt\s+to\s+equity|debt[-\s]?equity|d\/e"),
        ("dividend_yield", r"dividend\s+yield"),
        ("operating_margin", r"operating\s+margins?"),
        ("trailing_pe", r"p\/?e|pe\s+ratio|\bpe\b"),
    ]
    for clause in re.split(r"\bAND\b|,", prompt, flags=re.IGNORECASE):
        for key, metric_pattern in sqlish_metric_names:
            match = re.search(
                rf"\b(?:{metric_pattern})\b\s*(?:3\s*years?)?\s*({operator_pattern})\s*(?:rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)",
                clause,
                re.IGNORECASE,
            )
            if not match:
                continue
            operator = operator_words.get(match.group(1), match.group(1))
            conditions[key] = {"operator": operator, "value": float(match.group(2).replace(",", ""))}
            break
    for key, names in aliases.items():
        if key in conditions:
            continue
        name_pattern = "|".join(names)
        patterns = [
            rf"\b(?:{name_pattern})\b.{0,28}?({operator_pattern})\s*(?:rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:%|percent|crore|cr)?",
            rf"({operator_pattern})\s*(?:rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:%|percent|crore|cr)?.{0,28}\b(?:{name_pattern})\b",
        ]
        for pattern in patterns:
            match = re.search(pattern, prompt)
            if not match:
                continue
            groups = [group for group in match.groups() if group]
            raw_operator = next(
                (group for group in groups if group in operator_words or group in {"<", "<=", ">", ">=", "="}),
                None,
            )
            raw_value = next((group for group in reversed(groups) if re.fullmatch(r"\d+(?:,\d+)*(?:\.\d+)?", group)), None)
            if raw_operator is None or raw_value is None:
                continue
            operator = operator_words.get(raw_operator, raw_operator)
            conditions[key] = {"operator": operator, "value": float(raw_value.replace(",", ""))}
            break

    if re.search(r"\b(zero debt|debt[-\s]?free|no debt)\b", prompt):
        conditions["debt_to_equity"] = {"operator": "<=", "value": 0.05}
    elif re.search(r"\b(low debt|lower debt|conservative debt)\b", prompt):
        conditions["debt_to_equity"] = {"operator": "<=", "value": 0.5}
    if re.search(r"\b(increasing|expanding|improving|strong|high)\s+operating margins?\b|\boperating margins?\b", prompt):
        conditions.setdefault("operating_margin", {"operator": ">", "value": 12.0})
    if re.search(r"\b(high|strong|growing|consistent)\s+(profit|earnings|eps) growth\b|\bprofit growth\b|\bearnings growth\b", prompt):
        conditions.setdefault("profit_growth", {"operator": ">", "value": 15.0})
    if re.search(r"\b(high|strong|growing)\s+revenue\b|\brevenue growth\b|\bsales growth\b", prompt):
        conditions.setdefault("revenue_growth", {"operator": ">", "value": 20.0})
    if "below book" in prompt or "below book value" in prompt:
        conditions.setdefault("trailing_pe", {"operator": "<", "value": 15})
    return conditions


def _parse_rules(prompt: str) -> dict[str, Any]:
    clean = _normalize_prompt(prompt)
    direction = None

    if re.search(r"\b(gain|gained|up|green|positive|rising|higher|increase|advanced|best performing|top performing|outperforming)\b", clean):
        direction = "up"
    if re.search(r"\b(loss|lost|down|red|negative|falling|fallen|fell|lower|decline|declined)\b", clean):
        direction = "down"

    lookback_days = _extract_lookback_days(clean)
    consecutive_days = _extract_days(clean) if "consecutive" in clean or "continuously" in clean or "every day" in clean or "in a row" in clean else None
    if "this week" in clean and "every day" in clean:
        consecutive_days = 5
    volume_compare_previous_week = bool(
        "volume" in clean
        and ("last week" in clean or "previous week" in clean or "week average" in clean)
        and re.search(r"\b(greater|above|higher|more|exceed)\b", clean)
    )
    volume_above_average = bool(
        "volume" in clean
        and re.search(r"\b(above|higher|greater|spike|unusual|surge)\b", clean)
        and not volume_compare_previous_week
    )
    volume_multiplier = None
    volume_window = 20
    volume_match = re.search(r"volume.{0,30}?(\d+(?:\.\d+)?)\s*(?:x|times)", clean)
    if volume_match:
        volume_multiplier = float(volume_match.group(1))
    window_match = re.search(r"(\d{1,3})[-\s]*(?:day|session).{0,20}average volume|volume.{0,30}?(\d{1,3})[-\s]*(?:day|session)", clean)
    if window_match:
        volume_window = int(window_match.group(1) or window_match.group(2))
    rising_price_volume = bool("volume" in clean and re.search(r"\b(rising price|price up|up today|positive trend)\b", clean) and re.search(r"\b(rising volume|volume up|high volume)\b", clean))
    falling_price_rising_volume = bool("volume" in clean and re.search(r"\b(falling price|price down|down today|negative)\b", clean) and re.search(r"\b(rising volume|volume up|high volume)\b", clean))

    near_high = bool(re.search(r"\b(52\s*week|yearly|one year).{0,30}\b(high|breakout)\b|\bnew high\b", clean))
    near_low = bool(re.search(r"\b(52\s*week|yearly|one year).{0,30}\b(low|breakdown)\b|\bnew low\b", clean))
    upper_circuit = "upper circuit" in clean
    lower_circuit = "lower circuit" in clean
    gap_up = "gap up" in clean or "opened gap up" in clean
    gap_down = "gap down" in clean or "opened gap down" in clean
    breakout = bool(re.search(r"\b(breakout|breaking out|broke|crossing above|resistance|previous day high|weekly resistance|monthly resistance)\b", clean))
    breakdown = bool(re.search(r"\b(breakdown|crossing below|previous day low|support broken)\b", clean))
    support = "support" in clean
    resistance = "resistance" in clean
    rsi_condition = _extract_indicator_condition(clean, ["rsi", "relative strength index"])
    mfi_condition = _extract_indicator_condition(clean, ["mfi", "money flow index"])
    metric_conditions = _extract_metric_conditions(clean)
    oversold = bool("oversold" in clean or (rsi_condition and rsi_condition["operator"] in {"<", "<="} and rsi_condition["value"] <= 35))
    overbought = bool("overbought" in clean or (rsi_condition and rsi_condition["operator"] in {">", ">="} and rsi_condition["value"] >= 70))
    rsi_cross_above = re.search(r"\brsi\b.{0,24}?cross(?:ing|ed)?\s+above\s+(\d+(?:\.\d+)?)", clean)
    rsi_cross_below = re.search(r"\brsi\b.{0,24}?cross(?:ing|ed)?\s+below\s+(\d+(?:\.\d+)?)", clean)
    if rsi_cross_above:
        rsi_condition = {"operator": "cross_above", "value": float(rsi_cross_above.group(1))}
    if rsi_cross_below:
        rsi_condition = {"operator": "cross_below", "value": float(rsi_cross_below.group(1))}

    ma_periods = [int(value) for value in re.findall(r"\b(?:sma|ema|dma|ma)\s*[- ]?(\d{2,3})\b", clean)]
    if "20 dma" in clean or "20 day moving average" in clean:
        ma_periods.append(20)
    if "50 dma" in clean or "50 day moving average" in clean:
        ma_periods.append(50)
    if "200 dma" in clean or "200 day moving average" in clean:
        ma_periods.append(200)
    above_ma = bool(re.search(r"\b(above|over|trading above)\b.{0,24}\b(?:sma|ema|dma|moving average|ma)\b", clean) or "trading above" in clean and ma_periods)
    below_ma = bool(re.search(r"\b(below|under|trading below)\b.{0,24}\b(?:sma|ema|dma|moving average|ma)\b", clean) or "trading below" in clean and ma_periods)
    golden_cross = "golden crossover" in clean or "50 dma crossed above 200" in clean
    death_cross = "death crossover" in clean or "50 dma crossed below 200" in clean
    ma_cross_20_50 = "20 dma crossed above 50" in clean or "20 ma crossed above 50" in clean

    requested_metrics = []
    if "rsi" in clean or "relative strength index" in clean or oversold:
        requested_metrics.append("rsi14")
    if "mfi" in clean or "money flow index" in clean:
        requested_metrics.append("mfi14")
    if re.search(r"\b(sma|simple moving average|dma|moving average)\b", clean):
        requested_metrics.extend(["sma20", "sma50"])
    if re.search(r"\b(ema|exponential moving average)\b", clean):
        requested_metrics.append("ema20")
    if near_high or "52" in clean:
        requested_metrics.extend(["high52Week", "priceVs52WeekHighPct"])
    if ma_periods or above_ma or below_ma or golden_cross or death_cross:
        requested_metrics.extend(["sma20", "sma50", "sma200", "ema20"])

    return_threshold_pct = _extract_percent(clean)
    doubled = bool(re.search(r"\b(doubled|double|2x)\b", clean) and not volume_multiplier)
    if doubled:
        return_threshold_pct = 100
    rank_by = None
    if re.search(r"\b(maximum|highest|best|top)\b.{0,30}\b(gain|return|performance|performing|momentum)\b", clean):
        rank_by = "return"
        direction = direction or "up"
    if re.search(r"\b(loss|losers|fallen|falling|down)\b", clean) and re.search(r"\b(maximum|highest|top|worst)\b", clean):
        rank_by = "loss"
        direction = "down"

    cap_bucket = None
    if "penny" in clean:
        cap_bucket = "penny"
    elif "micro cap" in clean or "microcap" in clean:
        cap_bucket = "micro"
    elif "small cap" in clean or "smallcap" in clean:
        cap_bucket = "small"
    elif "mid cap" in clean or "midcap" in clean:
        cap_bucket = "mid"
    elif "large cap" in clean or "largecap" in clean:
        cap_bucket = "large"

    candle_patterns = []
    for name in ["bullish engulfing", "bearish engulfing", "hammer", "shooting star", "doji", "morning star", "evening star", "inside bar", "triangle", "cup and handle"]:
        if name in clean:
            candle_patterns.append(name)
    volatility = bool(re.search(r"\b(volatility|atr|beta|narrow range|wide range|risk high return|high risk)\b", clean))
    relative_strength = bool(re.search(r"\b(relative strength|outperform|outperforming|stronger than|stronger than nifty|stronger than sensex|sector leader|recovered faster|stronger than index|nifty in falling market|falling market)\b", clean))
    falling_market = bool(re.search(r"\b(falling market|market falling|nifty down|sensex down|bear market|weak market|red market)\b", clean))
    positive_multi_period = bool("positive returns" in clean and ("1 week" in clean or "week" in clean) and ("1 month" in clean or "month" in clean) and ("3 months" in clean or "3 month" in clean))
    higher_highs_lows = "higher highs" in clean and "higher lows" in clean
    lower_highs_lows = "lower highs" in clean and "lower lows" in clean
    unavailable_data = []
    for label, pattern in [
        ("delivery data", r"\b(delivery|deliverable)\b"),
        ("F&O/OI data", r"\b(f&o|futures|open interest|\boi\b|put call|pcr|call writing|put writing|long buildup|short buildup|short covering|unwinding)\b"),
        ("corporate action/news calendar", r"\b(results?|dividend|bonus|split|buyback|rights issue|board meeting|merger|acquisition|order win|news|ex dividend|corporate action)\b"),
        ("shareholding data", r"\b(promoter|fii|dii|mutual fund|pledge|institutional)\b"),
    ]:
        if re.search(pattern, clean):
            unavailable_data.append(label)
    fundamental_proxy = bool(re.search(
        r"\b(undervalued|valuation|cheap|low pe|pe ratio|p/e|pb ratio|p/b|peg|book value|below book|debt free|debt-free|low debt|profit growth|sales growth|revenue growth|eps growth|roe|roce|margins?|cash flows?|dividend yield|quality|fundamentals?)\b",
        clean,
    ))

    rules = {
        "prompt": clean,
        "direction": direction,
        "lookback_days": lookback_days,
        "consecutive_days": consecutive_days,
        "volume_compare_previous_week": volume_compare_previous_week,
        "volume_above_average": volume_above_average,
        "volume_multiplier": volume_multiplier,
        "volume_window": max(2, min(120, volume_window)),
        "rising_price_volume": rising_price_volume,
        "falling_price_rising_volume": falling_price_rising_volume,
        "near_high": near_high,
        "near_low": near_low,
        "upper_circuit": upper_circuit,
        "lower_circuit": lower_circuit,
        "gap_up": gap_up,
        "gap_down": gap_down,
        "breakout": breakout,
        "breakdown": breakdown,
        "support": support,
        "resistance": resistance,
        "oversold": oversold,
        "overbought": overbought,
        "rsi_condition": rsi_condition,
        "mfi_condition": mfi_condition,
        "metric_conditions": metric_conditions,
        "ma_periods": sorted(set(ma_periods or ([20, 50, 200] if "moving average" in clean or "dma" in clean else []))),
        "above_ma": above_ma,
        "below_ma": below_ma,
        "golden_cross": golden_cross,
        "death_cross": death_cross,
        "ma_cross_20_50": ma_cross_20_50,
        "return_threshold_pct": return_threshold_pct,
        "doubled": doubled,
        "rank_by": rank_by,
        "cap_bucket": cap_bucket,
        "candle_patterns": candle_patterns,
        "volatility": volatility,
        "relative_strength": relative_strength,
        "falling_market": falling_market,
        "positive_multi_period": positive_multi_period,
        "higher_highs_lows": higher_highs_lows,
        "lower_highs_lows": lower_highs_lows,
        "unavailable_data": list(dict.fromkeys(unavailable_data)),
        "fundamental_proxy": fundamental_proxy,
        "requested_metrics": list(dict.fromkeys(requested_metrics)),
    }
    rules["recognized"] = bool(
        direction
        or lookback_days
        or volume_compare_previous_week
        or volume_above_average
        or volume_multiplier
        or rising_price_volume
        or falling_price_rising_volume
        or near_high
        or near_low
        or upper_circuit
        or lower_circuit
        or gap_up
        or gap_down
        or breakout
        or breakdown
        or support
        or resistance
        or oversold
        or overbought
        or rsi_condition
        or mfi_condition
        or metric_conditions
        or ma_periods
        or above_ma
        or below_ma
        or golden_cross
        or death_cross
        or return_threshold_pct is not None
        or cap_bucket
        or candle_patterns
        or volatility
        or relative_strength
        or falling_market
        or positive_multi_period
        or higher_highs_lows
        or lower_highs_lows
        or unavailable_data
        or fundamental_proxy
        or requested_metrics
    )
    return rules


def _extract_indicator_condition(prompt: str, names: list[str]) -> dict[str, Any] | None:
    name_pattern = "|".join(re.escape(name) for name in names)
    operator_words = {
        "below": "<",
        "under": "<",
        "less than": "<",
        "lower than": "<",
        "above": ">",
        "over": ">",
        "greater than": ">",
        "more than": ">",
        "at least": ">=",
        "minimum": ">=",
        "max": "<=",
        "maximum": "<=",
    }
    operator_pattern = r"<=|>=|<|>|=|below|under|less than|lower than|above|over|greater than|more than|at least|minimum|max|maximum"
    patterns = [
        rf"\b(?:{name_pattern})\b(?:\s+level|\s+score|\s+value)?\s*(?:is|are|of|at)?\s*({operator_pattern})\s*(-?\d+(?:\.\d+)?)",
        rf"\b(?:{name_pattern})\b.{0,24}?({operator_pattern})\s*(-?\d+(?:\.\d+)?)",
    ]
    for pattern in patterns:
        match = re.search(pattern, prompt)
        if not match:
            continue
        operator = operator_words.get(match.group(1), match.group(1))
        return {"operator": operator, "value": float(match.group(2))}
    return None


def _ticker_frame(download: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if isinstance(download.columns, pd.MultiIndex):
        if ticker in download.columns.get_level_values(0):
            frame = download[ticker].copy()
        elif ticker in download.columns.get_level_values(-1):
            frame = download.xs(ticker, level=-1, axis=1).copy()
        else:
            return pd.DataFrame()
    else:
        frame = download.copy()

    frame = frame.rename(columns={col: str(col).lower() for col in frame.columns})
    required = ["open", "high", "low", "close", "volume"]
    if not all(col in frame.columns for col in required):
        return pd.DataFrame()
    frame = frame[required].dropna().reset_index()
    date_col = "Date" if "Date" in frame.columns else frame.columns[0]
    frame = frame.rename(columns={date_col: "date"})
    return rescale_history(frame)


def _download_ohlcv(tickers: list[str], period: str) -> pd.DataFrame:
    cache_key = f"{period}:{','.join(sorted(tickers))}"
    now = pd.Timestamp.utcnow().timestamp()
    cached = _download_cache.get(cache_key)
    if cached and now - cached["ts"] < SCREENER_DOWNLOAD_TTL:
        return cached["data"]

    download = yf.download(
        tickers,
        period=period,
        interval="1d",
        group_by="ticker",
        threads=True,
        progress=False,
        # As traded. With dividends taken off, TCS had a 52-week high of 3,270 here and of 3,350 everywhere else.
        auto_adjust=False,
    )
    _download_cache[cache_key] = {"data": download, "ts": now}
    return download


def _benchmark_return(period: str, lookback_days: int) -> float | None:
    try:
        download = _download_ohlcv(["^NSEI"], period)
        frame = _ticker_frame(download, "^NSEI").dropna()
        if frame.empty and not isinstance(download.columns, pd.MultiIndex):
            frame = _ticker_frame(download, "").dropna()
        if len(frame) < 2:
            return None
        close = frame["close"].astype(float)
        index = max(0, len(close) - 1 - max(1, lookback_days))
        start = float(close.iloc[index])
        end = float(close.iloc[-1])
        return _clean_number(((end - start) / start) * 100 if start else 0)
    except Exception as exc:
        print(f"[Screener] benchmark return failed: {exc}")
        return None


def _passes_direction(frame: pd.DataFrame, direction: str | None, days: int | None) -> bool:
    if not direction or not days:
        return True
    if len(frame) < days + 1:
        return False
    closes = frame["close"].tail(days + 1).astype(float).tolist()
    moves = [closes[index] - closes[index - 1] for index in range(1, len(closes))]
    if direction == "up":
        return all(move > 0 for move in moves[-days:])
    return all(move < 0 for move in moves[-days:])


def _technical_metrics(frame: pd.DataFrame, days: int | None) -> dict[str, Any]:
    recent_days = days or 5
    latest = frame.iloc[-1]
    previous = frame.iloc[-2] if len(frame) > 1 else latest
    recent = frame.tail(recent_days)
    previous_week = frame.iloc[max(0, len(frame) - recent_days - 5): max(0, len(frame) - recent_days)]
    previous_week_volume = previous_week["volume"].mean() if len(previous_week) else 0
    recent_volume = recent["volume"].mean() if len(recent) else 0

    closes = frame["close"].astype(float).tolist()
    gain_streak = 0
    for index in range(len(closes) - 1, 0, -1):
        if closes[index] > closes[index - 1]:
            gain_streak += 1
        else:
            break

    first_recent_close = float(recent["close"].iloc[0]) if len(recent) else float(latest["close"])
    latest_close = float(latest["close"])
    close = frame["close"].astype(float)
    high = frame["high"].astype(float)
    low = frame["low"].astype(float)
    volume = frame["volume"].astype(float)
    # Wilder's running average, the RSI that brokers and charting sites show. A
    # plain 14-day average falls to 0 or 100 after two weeks in one direction.
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rs = gain / loss.replace(0, pd.NA)
    rsi = 100 - (100 / (1 + rs))
    typical_price = (high + low + close) / 3
    money_flow = typical_price * volume
    positive_flow = money_flow.where(typical_price.diff() > 0, 0).rolling(14).sum()
    negative_flow = money_flow.where(typical_price.diff() < 0, 0).rolling(14).sum()
    money_ratio = positive_flow / negative_flow.replace(0, pd.NA)
    mfi = 100 - (100 / (1 + money_ratio))
    days, a_year_ago = frame["date"].tolist(), year_from(frame["date"])
    high_52_week = _clean_number(high.iloc[a_year_ago:].max())
    low_52_week = _clean_number(low.iloc[a_year_ago:].min())
    sma20 = close.tail(20).mean()
    sma50 = close.tail(50).mean()
    sma200 = close.tail(200).mean()
    ema20 = close.ewm(span=20, adjust=False).mean().iloc[-1]
    true_range = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs(),
    ], axis=1).max(axis=1)
    atr14 = true_range.rolling(14).mean()

    def return_for(span: str) -> float:
        """Since the first close where the prices do not go back that far."""
        moved = move_over(days, closes, span)
        return _clean_number((latest_close / closes[0] - 1) * 100 if moved is None else moved)

    recent_highs = high.tail(10).tolist()
    recent_lows = low.tail(10).tolist()
    higher_highs_lows = (
        len(recent_highs) >= 5
        and recent_highs[-1] > recent_highs[-3] > recent_highs[-5]
        and recent_lows[-1] > recent_lows[-3] > recent_lows[-5]
    )
    lower_highs_lows = (
        len(recent_highs) >= 5
        and recent_highs[-1] < recent_highs[-3] < recent_highs[-5]
        and recent_lows[-1] < recent_lows[-3] < recent_lows[-5]
    )
    latest_volume = float(volume.iloc[-1]) if len(volume) else 0
    volume_sma10 = float(volume.tail(10).mean()) if len(volume) else 0
    volume_sma20 = float(volume.tail(20).mean()) if len(volume) else 0
    today_return = _clean_number(((latest_close - float(previous["close"])) / float(previous["close"])) * 100 if float(previous["close"]) else 0)
    gap_pct = _clean_number(((float(latest["open"]) - float(previous["close"])) / float(previous["close"])) * 100 if float(previous["close"]) else 0)
    return {
        "latest_close": latest_close,
        "previous_close": float(previous["close"]),
        "latest_date": str(latest["date"])[:10],
        "gain_streak_days": gain_streak,
        "recent_volume_avg": _clean_number(recent_volume),
        "previous_week_volume_avg": _clean_number(previous_week_volume),
        "volume_ratio_vs_previous_week": _clean_number(recent_volume / previous_week_volume if previous_week_volume else 0),
        "recent_return_pct": _clean_number(((latest_close - first_recent_close) / first_recent_close) * 100 if first_recent_close else 0),
        "return_1w_pct": return_for("week"),
        "return_1m_pct": return_for("month"),
        "return_3m_pct": return_for("quarter"),
        "return_6m_pct": return_for("half"),
        "return_1y_pct": return_for("year"),
        "today_return_pct": today_return,
        "gap_pct": gap_pct,
        "high_52_week": high_52_week,
        "low_52_week": low_52_week,
        "price_vs_52_week_high_pct": _clean_number(((latest_close - high_52_week) / high_52_week) * 100 if high_52_week else 0),
        "price_vs_52_week_low_pct": _clean_number(((latest_close - low_52_week) / low_52_week) * 100 if low_52_week else 0),
        "rsi14": _clean_number(rsi.dropna().iloc[-1] if len(rsi.dropna()) else None, 50),
        "previous_rsi14": _clean_number(rsi.dropna().iloc[-2] if len(rsi.dropna()) > 1 else None, 50),
        "mfi14": _clean_number(mfi.dropna().iloc[-1] if len(mfi.dropna()) else None, 50),
        "sma20": _clean_number(sma20),
        "sma50": _clean_number(sma50),
        "sma200": _clean_number(sma200),
        "previous_sma20": _clean_number(close.tail(21).head(20).mean()),
        "previous_sma50": _clean_number(close.tail(51).head(50).mean()),
        "previous_sma200": _clean_number(close.tail(201).head(200).mean()),
        "ema20": _clean_number(ema20),
        "atr14": _clean_number(atr14.dropna().iloc[-1] if len(atr14.dropna()) else 0),
        "atr_change_5d": _clean_number((atr14.dropna().iloc[-1] - atr14.dropna().iloc[-6]) / atr14.dropna().iloc[-6] * 100 if len(atr14.dropna()) > 6 and atr14.dropna().iloc[-6] else 0),
        "volume_sma10": _clean_number(volume_sma10),
        "volume_sma20": _clean_number(volume_sma20),
        "latest_volume": _clean_number(latest_volume),
        "volume_ratio_10": _clean_number(latest_volume / volume_sma10 if volume_sma10 else 0),
        "volume_ratio_20": _clean_number(latest_volume / volume_sma20 if volume_sma20 else 0),
        "higher_highs_lows_10d": higher_highs_lows,
        "lower_highs_lows_10d": lower_highs_lows,
        "broke_previous_high": bool(latest_close > float(previous["high"])),
        "broke_previous_low": bool(latest_close < float(previous["low"])),
        "upper_circuit_proxy": bool(today_return >= 8),
        "lower_circuit_proxy": bool(today_return <= -8),
    }


def _passes_volume(frame: pd.DataFrame, rules: dict[str, Any], days: int | None) -> bool:
    if not rules["volume_compare_previous_week"] and not rules["volume_above_average"] and not rules.get("volume_multiplier"):
        return True
    if len(frame) < 12:
        return False

    metrics = _technical_metrics(frame, days)
    if rules["volume_compare_previous_week"]:
        return metrics["previous_week_volume_avg"] > 0 and metrics["recent_volume_avg"] > metrics["previous_week_volume_avg"]

    latest_volume = float(frame["volume"].iloc[-1])
    window = int(rules.get("volume_window") or 20)
    average_volume = float(frame["volume"].tail(window).mean())
    if rules.get("volume_multiplier"):
        return average_volume > 0 and latest_volume >= average_volume * float(rules["volume_multiplier"])
    return average_volume > 0 and latest_volume > average_volume


def _passes_extra_rules(frame: pd.DataFrame, rules: dict[str, Any]) -> bool:
    latest_close = float(frame["close"].iloc[-1])
    previous_close = float(frame["close"].iloc[-2]) if len(frame) > 1 else latest_close
    latest_open = float(frame["open"].iloc[-1])
    metrics = None
    if rules["near_high"]:
        high_52_week = float(frame["high"].iloc[year_from(frame["date"]):].max())
        if high_52_week <= 0 or latest_close < high_52_week * 0.9:
            return False
    if rules["near_low"]:
        low_52_week = float(frame["low"].iloc[year_from(frame["date"]):].min())
        if low_52_week <= 0 or latest_close > low_52_week * 1.15:
            return False
    if rules.get("upper_circuit") and ((latest_close - previous_close) / previous_close * 100 if previous_close else 0) < 8:
        return False
    if rules.get("lower_circuit") and ((latest_close - previous_close) / previous_close * 100 if previous_close else 0) > -8:
        return False
    if rules.get("gap_up") and ((latest_open - previous_close) / previous_close * 100 if previous_close else 0) < 1:
        return False
    if rules.get("gap_down") and ((latest_open - previous_close) / previous_close * 100 if previous_close else 0) > -1:
        return False
    if rules.get("breakout") and latest_close <= float(frame["high"].iloc[-2]):
        return False
    if rules.get("breakdown") and latest_close >= float(frame["low"].iloc[-2]):
        return False
    if rules.get("rising_price_volume") and not (latest_close > previous_close and float(frame["volume"].iloc[-1]) > float(frame["volume"].tail(20).mean())):
        return False
    if rules.get("falling_price_rising_volume") and not (latest_close < previous_close and float(frame["volume"].iloc[-1]) > float(frame["volume"].tail(20).mean())):
        return False
    if rules["oversold"] or rules.get("overbought") or rules.get("rsi_condition") or rules.get("mfi_condition") or rules.get("above_ma") or rules.get("below_ma") or rules.get("golden_cross") or rules.get("death_cross") or rules.get("ma_cross_20_50") or rules.get("return_threshold_pct") is not None or rules.get("rank_by") or rules.get("volatility") or rules.get("relative_strength") or rules.get("falling_market") or rules.get("positive_multi_period") or rules.get("higher_highs_lows") or rules.get("lower_highs_lows"):
        metrics = _technical_metrics(frame, rules.get("consecutive_days"))
    if rules["oversold"] and not _compare_metric(metrics["rsi14"], "<", 30):
        return False
    if rules.get("overbought") and not _compare_metric(metrics["rsi14"], ">", 70):
        return False
    if rules.get("rsi_condition"):
        condition = rules["rsi_condition"]
        if not _compare_metric(metrics["rsi14"], condition["operator"], condition["value"], metrics.get("previous_rsi14")):
            return False
    if rules.get("mfi_condition"):
        condition = rules["mfi_condition"]
        if not _compare_metric(metrics["mfi14"], condition["operator"], condition["value"]):
            return False
    for period in rules.get("ma_periods") or []:
        key = f"sma{period}"
        if rules.get("above_ma") and latest_close <= metrics.get(key, 0):
            return False
        if rules.get("below_ma") and latest_close >= metrics.get(key, 0):
            return False
    if rules.get("golden_cross") and not (metrics.get("sma50", 0) > metrics.get("sma200", 0) and metrics.get("previous_sma50", 0) <= metrics.get("previous_sma200", 0)):
        return False
    if rules.get("death_cross") and not (metrics.get("sma50", 0) < metrics.get("sma200", 0) and metrics.get("previous_sma50", 0) >= metrics.get("previous_sma200", 0)):
        return False
    if rules.get("ma_cross_20_50") and not (metrics.get("sma20", 0) > metrics.get("sma50", 0) and metrics.get("previous_sma20", 0) <= metrics.get("previous_sma50", 0)):
        return False
    if rules.get("return_threshold_pct") is not None and not rules.get("rank_by"):
        lookback = int(rules.get("lookback_days") or rules.get("consecutive_days") or 7)
        ret = _return_for_lookback(metrics, lookback)
        if rules.get("direction") == "down":
            if ret > -abs(float(rules["return_threshold_pct"])):
                return False
        elif ret < float(rules["return_threshold_pct"]):
            return False
    if rules.get("volatility") and metrics.get("atr14", 0) <= 0:
        return False
    if rules.get("relative_strength") or rules.get("falling_market"):
        lookback = int(rules.get("lookback_days") or 7)
        stock_return = _return_for_lookback(metrics, lookback)
        benchmark_return = rules.get("benchmark_return_pct")
        if benchmark_return is not None and stock_return <= float(benchmark_return):
            return False
        if benchmark_return is None and stock_return <= 0:
            return False
    if rules.get("positive_multi_period") and not (metrics.get("return_1w_pct", 0) > 0 and metrics.get("return_1m_pct", 0) > 0 and metrics.get("return_3m_pct", 0) > 0):
        return False
    if rules.get("higher_highs_lows") and not metrics.get("higher_highs_lows_10d"):
        return False
    if rules.get("lower_highs_lows") and not metrics.get("lower_highs_lows_10d"):
        return False
    return True


def _compare_metric(value: float, operator: str, target: float, previous_value: float | None = None) -> bool:
    if operator == "cross_above":
        return previous_value is not None and previous_value <= target and value > target
    if operator == "cross_below":
        return previous_value is not None and previous_value >= target and value < target
    if operator == ">":
        return value > target
    if operator == ">=":
        return value >= target
    if operator == "<":
        return value < target
    if operator == "<=":
        return value <= target
    return value == target


def _return_for_lookback(metrics: dict[str, Any], lookback: int) -> float:
    if lookback <= 7:
        return float(metrics.get("return_1w_pct", 0))
    if lookback <= 35:
        return float(metrics.get("return_1m_pct", 0))
    if lookback <= 100:
        return float(metrics.get("return_3m_pct", 0))
    if lookback <= 190:
        return float(metrics.get("return_6m_pct", 0))
    return float(metrics.get("return_1y_pct", 0))


def _market_cap_bucket(row: dict[str, Any]) -> str:
    cap = float(row.get("marketCapCr") or 0)
    price = float(row.get("cmp") or 0)
    if price < 50:
        return "penny"
    if cap < 500:
        return "micro"
    if cap < 5000:
        return "small"
    if cap < 20000:
        return "mid"
    return "large"


def _passes_market_cap(row: dict[str, Any], bucket: str | None) -> bool:
    if not bucket:
        return True
    return _market_cap_bucket(row) == bucket


def _metrics_from_snapshot(row: dict[str, Any]) -> dict[str, Any]:
    price = _clean_number(row.get("price"))
    high_52 = _clean_number(row.get("high_52w"))
    low_52 = _clean_number(row.get("low_52w"))
    return {
        "latest_close": price,
        "previous_close": _clean_number(row.get("previous_close")),
        "latest_date": str(row.get("latest_date") or row.get("updated_at") or "")[:10],
        "gain_streak_days": 0,
        "recent_volume_avg": _clean_number(row.get("latest_volume")),
        "previous_week_volume_avg": 0,
        "volume_ratio_vs_previous_week": _clean_number(row.get("vol_ratio")),
        "recent_return_pct": _clean_number(row.get("ret_1w")),
        "return_1w_pct": _clean_number(row.get("ret_1w")),
        "return_1m_pct": _clean_number(row.get("ret_1m")),
        "return_3m_pct": _clean_number(row.get("ret_3m")),
        "return_6m_pct": _clean_number(row.get("ret_6m")),
        "return_1y_pct": _clean_number(row.get("ret_1y")),
        "today_return_pct": _clean_number(row.get("change_pct")),
        "gap_pct": 0,
        "high_52_week": high_52,
        "low_52_week": low_52,
        "price_vs_52_week_high_pct": _clean_number(((price - high_52) / high_52) * 100 if price and high_52 else 0),
        "price_vs_52_week_low_pct": _clean_number(((price - low_52) / low_52) * 100 if price and low_52 else 0),
        "rsi14": _clean_number(row.get("rsi14"), 50),
        "previous_rsi14": None,
        "mfi14": _clean_number(row.get("mfi14"), 50),
        "sma20": _clean_number(row.get("sma20")),
        "sma50": _clean_number(row.get("sma50")),
        "sma200": _clean_number(row.get("sma200")),
        "previous_sma20": None,
        "previous_sma50": None,
        "previous_sma200": None,
        "ema20": _clean_number(row.get("ema20")),
        "atr14": _clean_number(row.get("atr14")),
        "atr_change_5d": 0,
        "volume_sma10": None,
        "volume_sma20": _clean_number(row.get("volume_sma20")),
        "latest_volume": _clean_number(row.get("latest_volume")),
        "volume_ratio_10": None,
        "volume_ratio_20": _clean_number(row.get("vol_ratio")),
        "higher_highs_lows_10d": False,
        "lower_highs_lows_10d": False,
        "broke_previous_high": False,
        "broke_previous_low": False,
        "upper_circuit_proxy": _clean_number(row.get("change_pct")) >= 8,
        "lower_circuit_proxy": _clean_number(row.get("change_pct")) <= -8,
        "trailing_pe": _clean_number(row.get("trailing_pe")),
        "roe": _clean_number(row.get("roe")),
        "roce": _clean_number(row.get("roce")),
        "debt_to_equity": _clean_number(row.get("debt_to_equity")),
        "operating_margin": _clean_number(row.get("operating_margin")),
        "revenue_growth": _clean_number(row.get("revenue_growth")),
        "profit_growth": _clean_number(row.get("profit_growth")),
        "dividend_yield": _clean_number(row.get("dividend_yield")),
        "market_cap_cr": _clean_number(row.get("market_cap_cr")),
    }


def _passes_snapshot_rules(metrics: dict[str, Any], rules: dict[str, Any], days: int | None) -> bool:
    latest_close = float(metrics.get("latest_close") or 0)
    if latest_close <= 0:
        return False
    lookback = int(rules.get("lookback_days") or days or 5)
    lookback_return = _return_for_lookback(metrics, lookback)
    if rules.get("direction") == "up" and lookback_return <= 0:
        return False
    if rules.get("direction") == "down" and lookback_return >= 0:
        return False
    if rules.get("volume_compare_previous_week") or rules.get("volume_above_average"):
        if float(metrics.get("volume_ratio_20") or metrics.get("volume_ratio_vs_previous_week") or 0) <= 1:
            return False
    if rules.get("volume_multiplier"):
        if float(metrics.get("volume_ratio_20") or 0) < float(rules["volume_multiplier"]):
            return False
    if rules.get("rising_price_volume") and not (float(metrics.get("today_return_pct") or 0) > 0 and float(metrics.get("volume_ratio_20") or 0) > 1):
        return False
    if rules.get("falling_price_rising_volume") and not (float(metrics.get("today_return_pct") or 0) < 0 and float(metrics.get("volume_ratio_20") or 0) > 1):
        return False
    if rules["near_high"] and float(metrics.get("price_vs_52_week_high_pct") or -100) < -10:
        return False
    if rules["near_low"] and float(metrics.get("price_vs_52_week_low_pct") or 100) > 15:
        return False
    if rules.get("upper_circuit") and float(metrics.get("today_return_pct") or 0) < 8:
        return False
    if rules.get("lower_circuit") and float(metrics.get("today_return_pct") or 0) > -8:
        return False
    if rules["oversold"] and not _compare_metric(metrics["rsi14"], "<", 30):
        return False
    if rules.get("overbought") and not _compare_metric(metrics["rsi14"], ">", 70):
        return False
    if rules.get("rsi_condition"):
        condition = rules["rsi_condition"]
        if condition["operator"].startswith("cross_"):
            if not _compare_metric(metrics["rsi14"], ">" if condition["operator"] == "cross_above" else "<", condition["value"]):
                return False
        elif not _compare_metric(metrics["rsi14"], condition["operator"], condition["value"]):
            return False
    if rules.get("mfi_condition"):
        condition = rules["mfi_condition"]
        if not _compare_metric(metrics["mfi14"], condition["operator"], condition["value"]):
            return False
    for period in rules.get("ma_periods") or []:
        key = f"sma{period}"
        average = float(metrics.get(key) or 0)
        if rules.get("above_ma") and (average <= 0 or latest_close <= average):
            return False
        if rules.get("below_ma") and (average <= 0 or latest_close >= average):
            return False
    if rules.get("golden_cross") and not (float(metrics.get("sma50") or 0) > float(metrics.get("sma200") or 0) > 0):
        return False
    if rules.get("death_cross") and not (0 < float(metrics.get("sma50") or 0) < float(metrics.get("sma200") or 0)):
        return False
    if rules.get("ma_cross_20_50") and not (float(metrics.get("sma20") or 0) > float(metrics.get("sma50") or 0) > 0):
        return False
    if rules.get("return_threshold_pct") is not None and not rules.get("rank_by"):
        threshold = abs(float(rules["return_threshold_pct"]))
        if rules.get("direction") == "down":
            if lookback_return > -threshold:
                return False
        elif lookback_return < threshold:
            return False
    if rules.get("volatility") and float(metrics.get("atr14") or 0) <= 0:
        return False
    if rules.get("relative_strength") or rules.get("falling_market"):
        benchmark_return = rules.get("benchmark_return_pct")
        if benchmark_return is not None and lookback_return <= float(benchmark_return):
            return False
        if benchmark_return is None and lookback_return <= 0:
            return False
    if rules.get("positive_multi_period") and not (
        float(metrics.get("return_1w_pct") or 0) > 0
        and float(metrics.get("return_1m_pct") or 0) > 0
        and float(metrics.get("return_3m_pct") or 0) > 0
    ):
        return False
    for key, condition in (rules.get("metric_conditions") or {}).items():
        value = metrics.get(key)
        if value is None or not _compare_metric(float(value), condition["operator"], float(condition["value"])):
            return False
    return True


def _build_metric_row(stock: dict[str, Any], ticker: str, metrics: dict[str, Any], rules: dict[str, Any], days: int | None, relaxed: bool = False) -> dict[str, Any]:
    symbol = stock.get("symbol", ticker)
    lookback = int(rules.get("lookback_days") or days or 5)
    ret = _return_for_lookback(metrics, lookback)
    volume_ratio = metrics["volume_ratio_vs_previous_week"]
    score = 65 + min(18, int(max(volume_ratio, 0) * 6)) + min(16, int(abs(ret))) + min(8, int(abs(metrics.get("today_return_pct", 0))))
    if rules.get("rank_by") == "return":
        score += int(max(ret, 0))
    if rules.get("rank_by") == "loss":
        score += int(abs(min(ret, 0)))
    reason_prefix = "Closest available proxy match" if relaxed else "Matched live OHLCV screen"
    return frontend_metric_row(
        {"ticker": ticker, "symbol": symbol, "name": stock.get("name"), "price": metrics["latest_close"], "change_pct": metrics["today_return_pct"]},
        stock,
        score=min(max(score, 50), 99),
        reason=(
            f"{reason_prefix}: close {metrics['latest_close']:.2f} on {metrics['latest_date']}; "
            f"{lookback} day return {ret:.2f}%; RSI {metrics['rsi14']:.2f}; "
            f"volume ratio vs previous week {metrics['volume_ratio_vs_previous_week']:.2f}."
        ),
    ) | {
        "technical": {
            "latestDate": metrics["latest_date"],
            "gainStreakDays": metrics["gain_streak_days"],
            "recentVolumeAvg": metrics["recent_volume_avg"],
            "previousWeekVolumeAvg": metrics["previous_week_volume_avg"],
            "volumeRatioVsPreviousWeek": metrics["volume_ratio_vs_previous_week"],
            "recentReturnPct": metrics["recent_return_pct"],
            "return1wPct": metrics["return_1w_pct"],
            "return1mPct": metrics["return_1m_pct"],
            "return3mPct": metrics["return_3m_pct"],
            "return6mPct": metrics["return_6m_pct"],
            "return1yPct": metrics["return_1y_pct"],
            "todayReturnPct": metrics["today_return_pct"],
            "gapPct": metrics["gap_pct"],
            "rsi14": metrics["rsi14"],
            "mfi14": metrics["mfi14"],
            "sma20": metrics["sma20"],
            "sma50": metrics["sma50"],
            "sma200": metrics["sma200"],
            "ema20": metrics["ema20"],
            "atr14": metrics["atr14"],
            "atrChange5d": metrics["atr_change_5d"],
            "latestVolume": metrics["latest_volume"],
            "volumeSma10": metrics["volume_sma10"],
            "volumeSma20": metrics["volume_sma20"],
            "volumeRatio10": metrics["volume_ratio_10"],
            "volumeRatio20": metrics["volume_ratio_20"],
            "high52Week": metrics["high_52_week"],
            "low52Week": metrics["low_52_week"],
            "priceVs52WeekHighPct": metrics["price_vs_52_week_high_pct"],
            "priceVs52WeekLowPct": metrics["price_vs_52_week_low_pct"],
            "higherHighsLows10d": metrics["higher_highs_lows_10d"],
            "lowerHighsLows10d": metrics["lower_highs_lows_10d"],
            "requestedMetrics": rules["requested_metrics"],
        },
    }


def _relaxed_rows(download: pd.DataFrame, tickers: list[str], stock_by_ticker: dict[str, dict[str, Any]], rules: dict[str, Any], days: int | None) -> list[dict[str, Any]]:
    rows = []
    loose_rows = []
    for ticker in tickers:
        frame = _ticker_frame(download, ticker).dropna()
        if len(frame) < 8:
            continue
        stock = stock_by_ticker[ticker]
        metrics = _technical_metrics(frame, days or rules.get("lookback_days"))
        row = _build_metric_row(stock, ticker, metrics, rules, days, relaxed=True)
        loose_rows.append(row)
        if _passes_market_cap(row, rules.get("cap_bucket")):
            rows.append(row)
    return rows or loose_rows


def screen_stocks(prompt: str, stocks: list[dict[str, Any]]) -> dict[str, Any]:
    rules = _parse_rules(prompt)
    if not rules["recognized"]:
        return {
            "rows": [],
            "matchedRules": [],
            "explanation": "I could not map that prompt to supported stock data yet, so I did not return random matches.",
            "source": "No screener run",
        }

    tickers = [stock.get("ticker") for stock in stocks if stock.get("ticker")]
    if not tickers:
        return {"rows": [], "matchedRules": [], "explanation": "No tickers were supplied.", "source": "No screener run"}

    max_window = max(
        int(rules.get("lookback_days") or 0),
        int(rules.get("volume_window") or 0),
        max(rules.get("ma_periods") or [0]),
        252 if rules["near_high"] or rules["near_low"] else 0,
    )
    period = "1y" if max_window > 90 or rules["oversold"] or rules["requested_metrics"] else "3mo"
    if rules.get("relative_strength") or rules.get("falling_market"):
        rules["benchmark_name"] = "Nifty 50"
        rules["benchmark_return_pct"] = _benchmark_return(period, int(rules.get("lookback_days") or 7))

    matched_rows = []
    stock_by_ticker = {stock["ticker"]: stock for stock in stocks if stock.get("ticker")}
    days = rules["consecutive_days"]
    snapshot_rows = snapshot_by_ticker(tickers, max_age_hours=None)
    snapshot_used = bool(snapshot_rows) and len(snapshot_rows) >= max(1, min(len(tickers), int(len(tickers) * 0.5)))
    download = None

    if snapshot_used:
        for ticker in tickers:
            snapshot = snapshot_rows.get(ticker)
            if not snapshot:
                continue
            metrics = _metrics_from_snapshot(snapshot)
            if not _passes_snapshot_rules(metrics, rules, days):
                continue
            stock = stock_by_ticker[ticker]
            lookback = int(rules.get("lookback_days") or days or 5)
            row = frontend_metric_row(
                snapshot,
                stock,
                reason=(
                    f"Snapshot match: close {metrics['latest_close']:.2f} on {metrics['latest_date']}; "
                    f"{lookback} day return {_return_for_lookback(metrics, lookback):.2f}%; "
                    f"RSI {metrics['rsi14']:.2f}; volume ratio {metrics['volume_ratio_20']:.2f}."
                ),
            )
            row["technical"]["requestedMetrics"] = rules["requested_metrics"]
            if not _passes_market_cap(row, rules.get("cap_bucket")):
                continue
            matched_rows.append(row)
    else:
        download = _download_ohlcv(tickers, period)
        for ticker in tickers:
            frame = _ticker_frame(download, ticker).dropna()
            if len(frame) < 8:
                continue
            if not _passes_direction(frame, rules["direction"], days):
                continue
            if not _passes_volume(frame, rules, days):
                continue
            if not _passes_extra_rules(frame, rules):
                continue

            stock = stock_by_ticker[ticker]
            metrics = _technical_metrics(frame, days)
            row = _build_metric_row(stock, ticker, metrics, rules, days)
            if not _passes_market_cap(row, rules.get("cap_bucket")):
                continue
            matched_rows.append(row)

    labels = []
    if rules["direction"] and days:
        labels.append(f"{days} consecutive {'up' if rules['direction'] == 'up' else 'down'} trading days")
    elif rules.get("direction") and rules.get("lookback_days"):
        labels.append(f"{'Positive' if rules['direction'] == 'up' else 'Negative'} return over {rules['lookback_days']} day lookback")
    if rules.get("return_threshold_pct") is not None:
        labels.append(f"Return threshold: {rules['return_threshold_pct']:g}% over {rules.get('lookback_days') or days or 7} days")
    if rules.get("rank_by") == "return":
        labels.append(f"Ranked by strongest return over {rules.get('lookback_days') or days or 7} days")
    if rules.get("rank_by") == "loss":
        labels.append(f"Ranked by weakest return over {rules.get('lookback_days') or days or 7} days")
    if rules.get("cap_bucket"):
        labels.append(f"Market-cap bucket: {rules['cap_bucket']}")
    if rules["volume_compare_previous_week"]:
        labels.append(f"average volume over the recent {days or 5} sessions above the previous 5-session average")
    if rules["volume_above_average"]:
        labels.append(f"latest volume above its {rules.get('volume_window') or 20}-session average")
    if rules.get("volume_multiplier"):
        labels.append(f"latest volume above {rules['volume_multiplier']:g}x its {rules.get('volume_window') or 20}-session average")
    if rules.get("rising_price_volume"):
        labels.append("price up with rising volume")
    if rules.get("falling_price_rising_volume"):
        labels.append("price down with rising volume")
    if rules["near_high"]:
        labels.append("latest close within 10% of the 52-week high")
    if rules["near_low"]:
        labels.append("latest close within 15% of the 52-week low")
    if rules.get("upper_circuit"):
        labels.append("upper-circuit proxy: today return at least 8%")
    if rules.get("lower_circuit"):
        labels.append("lower-circuit proxy: today return below -8%")
    if rules.get("gap_up"):
        labels.append("gap-up open proxy")
    if rules.get("gap_down"):
        labels.append("gap-down open proxy")
    if rules.get("breakout"):
        labels.append("close above previous high / resistance proxy")
    if rules.get("breakdown"):
        labels.append("close below previous low / breakdown proxy")
    if rules["oversold"]:
        labels.append("RSI below 30")
    if rules.get("overbought"):
        labels.append("RSI above 70")
    elif rules.get("rsi_condition"):
        condition = rules["rsi_condition"]
        labels.append(f"RSI {condition['operator']} {condition['value']:g}")
    if rules.get("mfi_condition"):
        condition = rules["mfi_condition"]
        labels.append(f"MFI {condition['operator']} {condition['value']:g}")
    elif "mfi14" in rules["requested_metrics"]:
        labels.append("MFI column requested")
    if rules.get("above_ma"):
        labels.append(f"close above moving averages {rules.get('ma_periods') or []}")
    if rules.get("below_ma"):
        labels.append(f"close below moving averages {rules.get('ma_periods') or []}")
    if rules.get("golden_cross"):
        labels.append("golden crossover proxy")
    if rules.get("death_cross"):
        labels.append("death crossover proxy")
    if rules.get("ma_cross_20_50"):
        labels.append("20 DMA above 50 DMA crossover proxy")
    if rules.get("candle_patterns"):
        labels.append(f"candlestick pattern requested: {', '.join(rules['candle_patterns'])}")
    if rules.get("volatility"):
        labels.append("volatility / ATR proxy")
    if rules.get("relative_strength"):
        if rules.get("benchmark_return_pct") is not None:
            labels.append(f"relative strength: stock return above Nifty 50 return {rules['benchmark_return_pct']:.2f}%")
        else:
            labels.append("relative strength proxy using recent return")
    if rules.get("falling_market"):
        if rules.get("benchmark_return_pct") is not None:
            labels.append(f"falling-market strength: stock return above Nifty 50 return {rules['benchmark_return_pct']:.2f}%")
        else:
            labels.append("falling-market strength proxy: weekly return better than -1%")
    if rules.get("positive_multi_period"):
        labels.append("positive returns across 1 week, 1 month, and 3 months")
    if rules.get("higher_highs_lows"):
        labels.append("higher highs and higher lows over recent 10 day proxy")
    if rules.get("lower_highs_lows"):
        labels.append("lower highs and lower lows over recent 10 day proxy")
    if rules.get("unavailable_data"):
        labels.append("Proxy used for unavailable live data: " + ", ".join(rules["unavailable_data"]))
    if rules.get("fundamental_proxy"):
        labels.append("fundamental proxy: valuation, growth, debt, ROE/ROCE, margin, cash-flow, or dividend language detected")
    for field, condition in (rules.get("metric_conditions") or {}).items():
        label = field.replace("_", " ").upper() if field in {"roe", "roce"} else field.replace("_", " ")
        labels.append(f"{label} {condition['operator']} {condition['value']:g}")

    def sort_key(row: dict[str, Any]):
        technical = row.get("technical", {})
        lookback = int(rules.get("lookback_days") or days or 5)
        def n(value: Any) -> float:
            try:
                return float(value or 0)
            except Exception:
                return 0.0
        if rules.get("rank_by") == "return":
            return (_return_for_lookback({
                "return_1w_pct": n(technical.get("return1wPct")),
                "return_1m_pct": n(technical.get("return1mPct")),
                "return_3m_pct": n(technical.get("return3mPct")),
                "return_6m_pct": n(technical.get("return6mPct")),
                "return_1y_pct": n(technical.get("return1yPct")),
            }, lookback), n(technical.get("volumeRatioVsPreviousWeek")), n(row.get("score")))
        if rules.get("rank_by") == "loss":
            return (-_return_for_lookback({
                "return_1w_pct": n(technical.get("return1wPct")),
                "return_1m_pct": n(technical.get("return1mPct")),
                "return_3m_pct": n(technical.get("return3mPct")),
                "return_6m_pct": n(technical.get("return6mPct")),
                "return_1y_pct": n(technical.get("return1yPct")),
            }, lookback), n(technical.get("volumeRatioVsPreviousWeek")), n(row.get("score")))
        if rules.get("volume_multiplier") or rules.get("volume_above_average") or rules.get("volume_compare_previous_week"):
            return (n(technical.get("volumeRatio20")), n(technical.get("volumeRatioVsPreviousWeek")), n(row.get("score")))
        if rules.get("near_high"):
            return (-abs(n(technical.get("priceVs52WeekHighPct"))), n(technical.get("return1wPct")), n(row.get("score")))
        if rules.get("near_low"):
            return (-abs(n(technical.get("priceVs52WeekLowPct"))), n(technical.get("todayReturnPct")), n(row.get("score")))
        if rules.get("relative_strength") or rules.get("falling_market"):
            return (n(technical.get("return1wPct")), n(technical.get("return1mPct")), n(technical.get("return3mPct")), n(row.get("score")))
        return (n(technical.get("volumeRatioVsPreviousWeek")), n(technical.get("recentReturnPct")), n(row.get("score")))

    matched_rows.sort(key=sort_key, reverse=True)
    exact_count = len(matched_rows[:80])
    if not matched_rows:
        if snapshot_used:
            return {
                "rows": [],
                "matchedRules": labels or ["snapshot screen"],
                "explanation": (
                    "Screened the precomputed stock_snapshot table and found no exact matches. "
                    f"Checked {len(snapshot_rows)} fresh snapshot rows from {len(tickers)} supplied tickers."
                ),
                "source": "Supabase stock_snapshot",
            }
        matched_rows = sorted(_relaxed_rows(download, tickers, stock_by_ticker, rules, days), key=sort_key, reverse=True)[:80]
        return {
            "rows": matched_rows,
            "matchedRules": labels or ["broad intent recognized"],
            "explanation": (
                "No exact live-data match was found, so Bullseye returned the closest available proxy matches "
                "from price, volume, RSI, moving-average, market-cap, and cached fundamentals. "
                f"Screened {len(tickers)} supplied tickers."
            ),
            "source": "Yahoo Finance daily OHLCV + Bullseye proxy ranking",
        }
    return {
        "rows": matched_rows[:80],
        "matchedRules": labels,
        "explanation": (
            f"Screened {len(snapshot_rows) if snapshot_used else len(tickers)} "
            f"{'precomputed snapshot rows' if snapshot_used else 'supplied tickers with live daily OHLCV candles'} "
            f"and returned {exact_count} matches."
        ),
        "source": "Supabase stock_snapshot" if snapshot_used else "Yahoo Finance daily OHLCV via backend",
    }
