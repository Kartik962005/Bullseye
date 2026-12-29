"""Follows a rule through past prices, the way somebody could have traded it.

What a rule reads in a day's close is known once the market has shut, so it is
acted on at the next day's open. Every trade was once made at the open of the day
that gave the signal, hours too early: a losing average-crossing rule then came
out 600% ahead.

A rule is a dict with "buy_expr" (a condition on the day's columns) and at least
one way out: "sell_expr", "stop_pct" (with "trailing", from the highest price
since), "take_profit_pct", both in % of the buying price, or "hold_days", in
trading days, where 0 sells at the close of the day it was bought."""

from __future__ import annotations

import ast
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

from app.strategies.expression_guard import ExpressionValidationError, validate_expression
from app.strategies.rule_columns import columns_used, with_columns

# Buying a share on an Indian exchange and selling it later, in % of its price: securities
# tax, stamp duty, exchange fees and GST. Selling it the same day is taxed far less.
INDIAN_COSTS_PCT = 0.25
INDIAN_SAME_DAY_COSTS_PCT = 0.1
_KNOWN_AT_THE_OPEN = {"date", "open", "prev_close", "prev_open", "prev_high", "prev_low", "gap_up", "gap_down"}


class Trade(NamedTuple):
    bought: int  # the row of the day
    sold: int | None  # None while it is still open
    paid: float
    got: float  # the latest close while it is still open

    @property
    def gain(self) -> float:
        """In %, before costs."""
        return (self.got / self.paid - 1) * 100


def costs_of(ticker: str, rule: dict[str, Any]) -> float:
    """What one buy and one sell cost together, in %."""
    if not ticker.upper().endswith((".NS", ".BO")) and not ticker.startswith("^"):  # An index is bought through a fund.
        return 0.0
    return INDIAN_SAME_DAY_COSTS_PCT if rule.get("hold_days") == 0 else INDIAN_COSTS_PCT


def days_when(expression: str, df: pd.DataFrame) -> pd.Series:
    """The days on which a condition holds.

    The text comes from a model that read untrusted words, so it is checked against
    the allowlist of expression_guard first. Emptying __builtins__ alone would not
    be safe: pandas and numpy have loaders that run code. Neither is in scope here."""
    tree = validate_expression(expression)
    code = compile(tree, filename="<strategy-expression>", mode="eval")
    result = eval(code, {"__builtins__": {}}, {"df": df})  # noqa: S307 - guarded above
    if not isinstance(result, pd.Series):
        raise ExpressionValidationError("expression must produce a column of true/false values")
    return result.fillna(False).astype(bool)


def known_at_the_open(expression: str) -> bool:
    """Whether a condition reads only the calendar, the opening price or earlier days."""
    tree = ast.parse(expression.strip(), mode="eval")
    earlier: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "shift":
            back = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else 1
            if back >= 1:
                earlier.update(id(inner) for inner in ast.walk(node.func.value))
    return all(
        id(node) in earlier or getattr(node.slice, "value", None) in _KNOWN_AT_THE_OPEN
        for node in ast.walk(tree)
        if isinstance(node, ast.Subscript)
    )


def how_it_trades(rule: dict[str, Any], cost_pct: float = 0.0) -> str:
    """When the trades of a rule are made and what they cost, in words for its result."""
    sell, ends = rule.get("sell_expr"), [name for name, key in (("stop-loss", "stop_pct"), ("profit target", "take_profit_pct")) if rule.get(key)]
    if known_at_the_open(rule["buy_expr"]):
        said = ["It buys at the opening price of that same day" + (", and sells at the opening price after the close that says so." if sell and not known_at_the_open(sell) else ".")]
    elif rule.get("hold_days") == 0:
        said = ["It buys at the next morning's opening price."]
    else:
        said = ["What a day's close shows is traded at the next morning's opening price."]
    if ends:
        said.append(f"A {' or a '.join(ends)} sells during the day, or at the opening price if the share opens beyond it.")
    if cost_pct:
        said.append(f"{cost_pct:g}% is taken off each trade for costs.")
    return " ".join(said)


def follow(df: pd.DataFrame, rule: dict[str, Any], start: int = 0) -> list[Trade]:
    """The trades the rule would have made from row `start` on, one at a time. The last may still be open.

    A stop or a target is an order waiting in the market: it fills at its own price, or
    at the open on a day that opens past it. Where a day touches both, the stop counts."""

    def at_the_open(expression: str) -> np.ndarray:
        true = days_when(expression, df).to_numpy()
        return true if known_at_the_open(expression) else np.concatenate(([False], true[:-1]))

    sell, hold, trailing = rule.get("sell_expr"), rule.get("hold_days"), bool(rule.get("trailing"))
    enter = at_the_open(rule["buy_expr"])
    leave = at_the_open(sell) if sell else np.zeros(len(df), dtype=bool)
    down = 1 - abs(float(rule.get("stop_pct") or 100)) / 100  # A stop 100% down is never reached.
    up = 1 + abs(float(rule.get("take_profit_pct") or 0)) / 100
    closes = df["close"].to_numpy(dtype=float)
    opens = df["open"].to_numpy(dtype=float)
    opens = np.where(np.isfinite(opens) & (opens > 0), opens, closes)
    highs, lows = df["high"].to_numpy(dtype=float), df["low"].to_numpy(dtype=float)

    trades: list[Trade] = []
    bought: int | None = None
    paid = top = 0.0
    for i in range(start, len(df)):
        got = None
        if bought is None:
            if not enter[i]:
                continue
            bought, paid = i, float(opens[i])
            top = paid
        elif leave[i] or (hold and i - bought >= hold) or opens[i] <= top * down or (up > 1 and opens[i] >= paid * up):
            got = float(opens[i])
        if got is None and lows[i] <= top * down:
            got = top * down
        if got is None and up > 1 and highs[i] >= paid * up:
            got = paid * up
        if got is None and trailing and highs[i] > top:
            top = float(highs[i])
            if closes[i] <= top * down:  # Back down through the raised stop before the close.
                got = top * down
        if got is None and hold == 0:
            got = float(closes[i])
        if got is not None:
            trades.append(Trade(bought, i, paid, got))
            bought = None
    if bought is not None:
        trades.append(Trade(bought, None, paid, float(closes[-1])))
    return trades


def summary(df: pd.DataFrame, trades: list[Trade], cost_pct: float = 0.0) -> dict[str, Any] | None:
    """The result in numbers, after `cost_pct` for each buy and sell together.

    A trade still open counts as if it were sold at the latest close: just holding the
    share is measured up to that day too."""
    if not trades:
        return None
    before_costs = np.array([trade.gain for trade in trades])
    gains = before_costs - cost_pct
    worth = np.cumprod(1 + gains / 100)
    closes, dates = df["close"].to_numpy(dtype=float), _days(df)

    # Day by day, so that a deep fall in the middle of a trade shows too.
    curve, before = [1.0], 1.0
    for trade, after in zip(trades, worth):
        curve.extend(before * closes[trade.bought : trade.sold] / trade.paid)
        curve.append(after)
        before = after
    line = np.array(curve)
    won, lost = gains[gains > 0], gains[gains <= 0]
    held = [_days_held(dates, trade) for trade in trades]

    def pct(value: Any) -> float:
        return round(float(value), 2)

    return {
        "total_trades": len(trades),
        "still_open": int(trades[-1].sold is None),
        "wins": len(won),
        "losses": len(lost),
        "win_rate": round(100 * len(won) / len(trades), 1),
        "total_return_pct": pct((worth[-1] - 1) * 100),
        "return_before_costs_pct": pct((np.prod(1 + before_costs / 100) - 1) * 100),
        "avg_return_per_trade_pct": pct(gains.mean()),
        "avg_win_pct": pct(won.mean()) if len(won) else 0.0,
        "avg_loss_pct": pct(lost.mean()) if len(lost) else 0.0,
        "best_trade_pct": pct(gains.max()),
        "worst_trade_pct": pct(gains.min()),
        "avg_holding_days": round(float(np.mean(held)), 1),
        "max_drawdown_pct": pct((line / np.maximum.accumulate(line) - 1).min() * 100),
        "profit_factor": pct(won.sum() / -lost.sum()) if lost.sum() < 0 else None,
        "cost_pct": cost_pct,
    }


def _days(df: pd.DataFrame) -> np.ndarray:
    """The dates as plain days: a scan reads them tens of thousands of times, and a column of a table is slow at that."""
    return df["date"].dt.tz_localize(None).to_numpy().astype("datetime64[D]")


def _days_held(dates: np.ndarray, trade: Trade) -> int:
    return int((dates[-1 if trade.sold is None else trade.sold] - dates[trade.bought]).astype(int))


def in_full(dates: np.ndarray, trade: Trade) -> dict[str, Any]:
    """One trade with its dates and prices, before costs."""
    row = {
        "buy_date": str(dates[trade.bought]),
        "buy_price": round(trade.paid, 2),
        "holding_days": _days_held(dates, trade),
        "return_pct": round(trade.gain, 2),
        "result": "WIN" if trade.gain > 0 else "LOSS",
    }
    if trade.sold is None:
        return {**row, "current_price": round(trade.got, 2)}
    return {**row, "sell_date": str(dates[trade.sold]), "sell_price": round(trade.got, 2)}


def just_holding(df: pd.DataFrame, start: int = 0, cost_pct: float = 0.0) -> float:
    """What buying at the first open and keeping the share to the latest close made, in %."""
    first, last = float(df["open"].iat[start]), float(df["close"].iat[-1])
    first = first if np.isfinite(first) and first > 0 else float(df["close"].iat[start])
    return round((last / first - 1) * 100 - cost_pct, 2) if first > 0 else 0.0


def _first_day(dates: pd.Series, over: dict[str, int] | None) -> int:
    """The row where a test begins: five years back, or what the question asked for."""
    over = over or {"years": 5}
    if "sessions" in over:
        return max(0, len(dates) - over["sessions"])
    year = over.get("since") or over.get("year")
    begins = pd.Timestamp(year, 1, 1) if year else dates.iat[-1] - pd.DateOffset(**over)
    return min(int(np.searchsorted(dates.to_numpy(), begins.to_datetime64())), len(dates) - 1)


def _with_trades(prices: pd.DataFrame) -> pd.DataFrame:
    """Without the days on which nobody traded. Yahoo shows some exchange holidays as such a
    day, at the last price, and takes them out later: a stored file has more of them than a new one."""
    traded = (prices["volume"] > 0) | (prices["high"] > prices["low"])
    return prices if traded.all() else prices[traded].reset_index(drop=True)


def run_rule(prices: pd.DataFrame, rule: dict[str, Any], cost_pct: float = 0.0) -> dict[str, Any]:
    """The numbers, the trades, and what just holding the share made over the same days.

    The test covers the last five years unless the rule has "over": stored prices go back
    further for some shares than for others. Averages may use the days before."""
    df = with_columns(_with_trades(prices), columns_used(rule["buy_expr"], rule.get("sell_expr")))
    over = rule.get("over") or {}
    if "year" in over and (df["date"].dt.year == over["year"]).any():  # That year alone, without the ones after it.
        df = df[df["date"].dt.year <= over["year"]]
    start = _first_day(df["date"], over)
    trades = follow(df, rule, start)
    holding, dates = bool(trades) and trades[-1].sold is None, _days(df)

    def came_true_at_the_last_close(expression: str | None) -> bool:
        return bool(expression) and not known_at_the_open(expression) and bool(days_when(expression, df).iat[-1])

    return {
        "summary": summary(df, trades, cost_pct),
        "trades": [in_full(dates, trade) for trade in trades if trade.sold is not None],
        "open_trade": in_full(dates, trades[-1]) if holding else None,
        "current_signal": "SELL" if holding and came_true_at_the_last_close(rule.get("sell_expr"))
        else "BUY" if not holding and came_true_at_the_last_close(rule["buy_expr"]) else "HOLD",
        "buy_and_hold_return_pct": just_holding(df, start, cost_pct),
        "from": str(dates[start]),
        "to": str(dates[-1]),
        "cost_pct": cost_pct,
    }
