"""Rules that a daily email can watch: checked on every NSE share after the close.

A watched rule only knows what the nightly table stock_snapshot holds, so it is kept
as a short list of conditions on those columns instead of an expression. Its test on
past prices is the one that Ask uses for every rule."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from app.services import llm_client, stock_snapshot_service
from app.services.rule_scan import SECTORS, scan_rule, sector_named, shares_in_words, shares_that_fit, worth_watching
from app.strategies.rule_words import rule_in_words

DISCLAIMER = (
    "For learning only: Bullseye is not SEBI-registered, and this is not investment advice. "
    "It is your own rule, checked on each day's closing prices for the next morning's open. "
    "Past results do not promise future ones, and any trade can lose money."
)

# The averages that the table has, and the columns they are in.
_LINES = {
    ("price_vs_sma", 20): "sma20", ("price_vs_sma", 50): "sma50", ("price_vs_sma", 200): "sma200",
    ("price_vs_ema", 20): "ema20", ("price_vs_vwap", 10): "vwap10",
}  # fmt: skip
_USUAL_DAYS = {"price_vs_sma": 50, "price_vs_ema": 20, "price_vs_vwap": 10}
_EDGES = {"pct_below_52w_high": "high_52w", "pct_above_52w_low": "low_52w"}
_NUMBERS = {
    "rsi": ("rsi14", "df['RSI_14']"), "volume_ratio": ("vol_ratio", "df['vol_ratio']"), "change_pct": ("change_pct", "df['day_return']"),
    "change_1w_pct": ("ret_1w", "df['week_return']"), "change_1m_pct": ("ret_1m", "df['month_return']"),
}  # fmt: skip
ALLOWED_FIELDS = {"gap_pct", *_NUMBERS, *_USUAL_DAYS, *_EDGES}


class Predicate(BaseModel):
    field: str
    op: Literal["<", "<=", ">", ">=", "between", "crosses_above", "crosses_below"]
    value: float | None = None
    low: float | None = None
    high: float | None = None
    window: int | None = None

    @field_validator("field")
    @classmethod
    def validate_field(cls, value: str) -> str:
        clean = value.strip().lower()
        if clean not in ALLOWED_FIELDS:
            raise ValueError(f"unknown field: {value}")
        return clean

    @model_validator(mode="after")
    def validate_values(self):
        if self.field in _USUAL_DAYS:
            self.window = self.window or _USUAL_DAYS[self.field]
            if (self.field, self.window) not in _LINES:
                raise ValueError(f"no {self.window}-day line for {self.field}: only {sorted(days for name, days in _LINES if name == self.field)}")
            self.value = self.value or 0.0
        elif self.op.startswith("crosses"):
            raise ValueError(f"{self.op} only works with an average")
        elif self.field == "rsi" and self.window not in {None, 14}:
            raise ValueError("only the 14-day RSI is known")
        else:
            self.window = None
        if self.op == "between":
            if self.low is None or self.high is None or self.low > self.high:
                raise ValueError("between needs low and high, the smaller one first")
        elif self.value is None:
            raise ValueError("a condition needs a value")
        return self


class StrategyUniverse(BaseModel):
    exchange: Literal["NSE"] = "NSE"
    include_sectors: list[str] = Field(default_factory=list)
    exclude_sectors: list[str] = Field(default_factory=list)
    min_market_cap_cr: float | None = None
    max_market_cap_cr: float | None = None

    @field_validator("include_sectors", "exclude_sectors")
    @classmethod
    def validate_sectors(cls, value: list[str]) -> list[str]:
        named = [sector_named(name) for name in value]
        if None in named:
            raise ValueError(f"unknown sector: {value[named.index(None)]}")
        return list(dict.fromkeys(named))


class StrategyExit(BaseModel):
    stop_pct: float = 15
    target_pct: float | None = None
    max_hold_days: int = 20
    assumed: bool = False  # The user named no way out, so this one was added.

    @model_validator(mode="after")
    def clamp_exit(self):
        self.stop_pct = max(0.5, min(float(self.stop_pct), 50))
        if self.target_pct is not None:
            self.target_pct = max(0.5, min(float(self.target_pct), 200))
        self.max_hold_days = max(1, min(int(self.max_hold_days), 120))
        return self


class StrategySpec(BaseModel):
    entry: list[Predicate]
    universe: StrategyUniverse = Field(default_factory=StrategyUniverse)
    exit: StrategyExit = Field(default_factory=StrategyExit)

    @field_validator("entry")
    @classmethod
    def validate_entry(cls, value: list[Predicate]) -> list[Predicate]:
        if not value:
            raise ValueError("Add at least one condition for buying.")
        if len(value) > 8:
            raise ValueError("Use at most 8 conditions.")
        return value


def strategy_to_dict(strategy: StrategySpec | dict[str, Any]) -> dict[str, Any]:
    if isinstance(strategy, StrategySpec):
        return strategy.model_dump()
    return StrategySpec.model_validate(strategy).model_dump()


_PROMPT = f"""
You turn a trading rule in plain words into JSON. After each trading day the rule is checked on every NSE share, and an email names the shares it fires on, for buying at the next morning's open.

Answer with JSON only:
{{"entry": [{{"field": "", "op": "", "value": 0, "window": null}}], "universe": {{"include_sectors": [], "exclude_sectors": [], "min_market_cap_cr": null, "max_market_cap_cr": null}}, "exit": {{"stop_pct": null, "target_pct": null, "max_hold_days": null}}, "cannot": ""}}

entry, where all conditions must hold:
- change_pct, change_1w_pct, change_1m_pct: the move in % over a day, a week, a month. A fall of 5% or more is op "<=" and value -5.
- gap_pct: how far it opened from the last close, in %.
- rsi: the 14-day RSI. Only its level is known, not a crossing: "RSI crosses below 30" becomes op "<", value 30.
- volume_ratio: the day's volume divided by its 20-day average.
- price_vs_sma (window 20, 50 or 200), price_vs_ema (window 20), price_vs_vwap (window 10): how far the price is above the average in %. Above it is op ">" and value 0, 5% below it is op "<=" and value -5. For "crosses above" and "crosses below" use op "crosses_above" and "crosses_below" with value 0.
- pct_below_52w_high, pct_above_52w_low: how far it is from its one-year high or low in %. Near the high is op "<=" and value 5.
op is one of < <= > >= between crosses_above crosses_below. "between" uses "low" and "high" instead of "value".

universe: sectors only from this list: {', '.join(SECTORS)}. IT is Technology, metals are Basic Materials, pharma is Healthcare, FMCG is Consumer Defensive, auto is Consumer Cyclical. Sizes in crore rupees: a large company is 100000 or more, a mid-sized one 30000 to 100000, a small one below 30000.

exit, all in % of the buying price or in trading days: null for what the text does not name.

cannot: when a condition for buying or selling needs anything else (MACD, results, news, valuation, a price during the day, one single company), leave entry empty and say in one short, friendly sentence which condition the daily emails cannot check. Never drop a condition without saying so, and never make one up.
When the text has several lines, the later ones change the rule of the first.

Example: "Buy NSE stocks that gap up 2% or more but are still below their 10-day VWAP, skip IT and metals, 15% stop, hold 20 days"
{{"entry": [{{"field": "gap_pct", "op": ">=", "value": 2}}, {{"field": "price_vs_vwap", "op": "<", "value": 0, "window": 10}}], "universe": {{"include_sectors": [], "exclude_sectors": ["Technology", "Basic Materials"], "min_market_cap_cr": null, "max_market_cap_cr": null}}, "exit": {{"stop_pct": 15, "target_pct": null, "max_hold_days": 20}}, "cannot": ""}}
""".strip()
_CANNOT = (
    "I could not turn that into a rule for the daily emails. They can check a share's move over a day, a week or a month, "
    "its gap at the open, its RSI, its volume, its 20, 50 and 200-day averages, and its one-year high and low."
)
_written: dict[str, dict[str, Any]] = {}


def translate_strategy(nl_text: str) -> dict[str, Any]:
    """The rule in a text, ready to be watched. ValueError says in plain words what cannot be."""
    text = (nl_text or "").strip()
    if not text:
        raise ValueError("Type a rule in plain words first.")
    if text in _written:
        return _written[text]
    messages = [{"role": "system", "content": _PROMPT}, {"role": "user", "content": text}]
    for _ in range(2):
        try:
            answer = str(llm_client.chat(messages, temperature=0.0, max_tokens=1200)["text"] or "")
        except Exception as exc:  # noqa: BLE001
            print(f"[Strategy] no model could read a rule: {exc}")
            raise ValueError("I could not read that rule just now. Please try again in a minute.") from exc
        try:
            found = json.loads((re.search(r"\{.*\}", answer, re.DOTALL) or [""])[0])
            if not found.get("entry"):
                raise ValueError(str(found.get("cannot") or "").strip() or _CANNOT)
            named = {name: value for name, value in (found.get("exit") or {}).items() if value is not None}
            found["exit"] = {**named, "assumed": not named}
            strategy = strategy_to_dict(found)
        except (json.JSONDecodeError, ValidationError, TypeError, AttributeError) as exc:
            messages += [{"role": "assistant", "content": answer}, {"role": "user", "content": f"That cannot be used: {str(exc)[:400]}. Send the corrected JSON only."}]
            continue
        if len(_written) >= 64:
            _written.pop(next(iter(_written)))
        _written[text] = strategy
        return strategy
    raise ValueError(_CANNOT)


def _expressions(test: Predicate) -> list[str]:
    """A condition in the terms of the tester. Two for "between" and for a crossing."""

    def far(line: str, op: str, percent: float) -> str:
        return f"(df['close'] {op} {line}{f' * {1 + percent / 100:g}' if percent else ''})"

    flipped = {"<": ">", "<=": ">=", ">": "<", ">=": "<="}
    if test.op.startswith("crosses"):
        line, over = _line(test), test.op == "crosses_above"
        return [f"(df['close'] {'>' if over else '<'} {line})", f"(df['close'].shift(1) {'<=' if over else '>='} {line}.shift(1))"]
    found = []
    for op, value in [(">=", test.low), ("<=", test.high)] if test.op == "between" else [(test.op, test.value)]:
        if test.field in _NUMBERS:
            found.append(f"({_NUMBERS[test.field][1]} {op} {value:g})")
        elif test.field == "gap_pct":
            found.append(f"(df['open'] {op} df['prev_close']{f' * {1 + value / 100:g}' if value else ''})")
        elif test.field == "pct_below_52w_high":
            found.append(far("df['high'].rolling(252, min_periods=60).max()", flipped[op], -value))
        elif test.field == "pct_above_52w_low":
            found.append(far("df['low'].rolling(252, min_periods=60).min()", op, value))
        else:
            found.append(far(_line(test), op, value))
    return found


def _line(test: Predicate) -> str:
    return f"df['{ {'price_vs_sma': 'SMA', 'price_vs_ema': 'EMA', 'price_vs_vwap': 'VWAP'}[test.field] }_{test.window}']"


def as_rule(strategy_json: StrategySpec | dict[str, Any]) -> dict[str, Any]:
    """The same rule for the tester of past prices."""
    strategy = StrategySpec.model_validate(strategy_json)
    rule = {
        "buy_expr": " & ".join(expression for test in strategy.entry for expression in _expressions(test)),
        "sell_expr": "",
        "stop_pct": strategy.exit.stop_pct,
        "hold_days": strategy.exit.max_hold_days,
    }
    return {**rule, "take_profit_pct": strategy.exit.target_pct} if strategy.exit.target_pct else rule


def strategy_in_words(strategy_json: dict[str, Any]) -> str:
    shares = shares_in_words(strategy_to_dict(strategy_json)["universe"])
    return f"{rule_in_words(as_rule(strategy_json))}{f' It looks at {shares}.' if shares else ''}"


def backtest_strategy(strategy_input: StrategySpec | dict[str, Any], *, cap: int = 60, time_budget_sec: float = 18.0) -> dict[str, Any]:
    """The rule on the largest companies it is meant for, and whether it did well enough to be watched."""
    strategy = strategy_to_dict(strategy_input)
    rows = stock_snapshot_service.get_snapshot_rows(max_age_hours=None)
    scan = scan_rule(as_rule(strategy), shares_that_fit(rows, strategy["universe"], cap), time_budget_sec)
    alertable, reason = worth_watching(scan)
    return {"scan": scan, "alertable": alertable, "quality": {"alertable": alertable, "reason": reason}, "disclaimer": DISCLAIMER}


def backtest_nl_strategy(nl_text: str) -> dict[str, Any]:
    strategy_json = translate_strategy(nl_text)
    return {"strategy_json": strategy_json, "rule": strategy_in_words(strategy_json), **backtest_strategy(strategy_json)}


# ── The nightly check, on a row of stock_snapshot ────────────────────────────
def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _fires(row: dict[str, Any], test: Predicate) -> bool:
    price, before = _number(row.get("price")), _number(row.get("previous_close"))
    if test.field in _USUAL_DAYS or test.field in _EDGES:
        line = _number(row.get(_LINES.get((test.field, test.window)) or _EDGES.get(test.field, "")))
        if not price or not line:
            return False
        if test.op.startswith("crosses"):
            return before is not None and (before <= line < price if test.op == "crosses_above" else before >= line > price)
        now = (price / line - 1) * 100 * (-1 if test.field == "pct_below_52w_high" else 1)
    else:
        now = _number(row.get(_NUMBERS[test.field][0] if test.field in _NUMBERS else test.field))
    if now is None:
        return False
    if test.op == "between":
        return test.low <= now <= test.high
    return {"<": now < test.value, "<=": now <= test.value, ">": now > test.value, ">=": now >= test.value}[test.op]


def evaluate_snapshot_row(row: dict[str, Any], strategy_json: dict[str, Any]) -> bool:
    """Whether the rule fires on this share at the latest close."""
    strategy = StrategySpec.model_validate(strategy_json)
    return bool(shares_that_fit([row], strategy.universe.model_dump(), 1)) and all(_fires(row, test) for test in strategy.entry)


def entry_plan(row: dict[str, Any], strategy_json: dict[str, Any]) -> dict[str, Any]:
    out = StrategySpec.model_validate(strategy_json).exit
    entry = _number(row.get("price"))
    return {
        "entry": entry,
        "stop_pct": out.stop_pct,
        "stop": round(entry * (1 - out.stop_pct / 100), 2) if entry else None,
        "target_pct": out.target_pct,
        "target": round(entry * (1 + out.target_pct / 100), 2) if entry and out.target_pct else None,
        "max_hold_days": out.max_hold_days,
    }


def today_signal_date(row: dict[str, Any] | None = None) -> str:
    return str((row or {}).get("latest_date") or date.today().isoformat())[:10]
