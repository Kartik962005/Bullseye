"""A tested rule in plain words: "the RSI falls below 30" for
(df['RSI_14'] < 30) & (df['RSI_14'].shift(1) >= 30).

The tester works on pandas expressions, people read sentences. The expression is
only parsed here, never run. What has no words yet gives None."""

from __future__ import annotations

import ast
import re
from typing import Any, NamedTuple

_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_SPANS = {"day_return": 1, "week_return": 5, "month_return": 21}
_ENDS_THE_DAY = {True: "it ends the day higher", False: "it ends the day lower"}
_FACTS = {
    "gap_up": "it opens over 1% above the last close",
    "gap_down": "it opens over 1% below the last close",
    "is_green": "it closes above its opening price",
    "is_red": "it closes below its opening price",
}
_LINES = {
    "open": "the opening price", "close": "the price", "high": "the day's high", "low": "the day's low",
    "prev_close": "the last close", "prev_open": "the last opening price", "prev_high": "the last day's high",
    "prev_low": "the last day's low", "volume": "the volume", "VOL_SMA_20": "its 20-day average volume",
    **{f"RSI_{days}": f"the {days}-day RSI" for days in range(2, 51)}, "RSI_14": "the RSI",
    "MACD": "the MACD line", "MACD_signal": "its signal line", "MACD_hist": "the MACD histogram",
    "BBU": "the upper Bollinger band", "BBM": "the middle Bollinger band", "BBL": "the lower Bollinger band",
    "STOCH_K": "the stochastic", "STOCH_D": "its average", "ADX": "the ADX", "CCI": "the CCI",
    "WILLIAMS_R": "the Williams %R", "MFI": "the money flow index", "VWAP_10": "its 10-day volume-weighted average",
}  # fmt: skip
_SIGNS = {ast.Gt: ("above", False), ast.GtE: ("above", True), ast.Lt: ("below", False), ast.LtE: ("below", True), ast.Eq: ("equal", True)}


class _Value(NamedTuple):
    kind: str  # number, line, move, fact, weekday or volume
    name: str
    back: int = 0  # how many days before
    number: float = 0.0  # its own value, the days of a move, or how far beside a line in %


class _Test(NamedTuple):
    left: _Value
    sign: str  # above, below, equal
    or_equal: bool
    right: _Value


def _column(name: str) -> _Value | None:
    if name in _SPANS:
        return _Value("move", "move", 0, _SPANS[name])
    if name in _FACTS:
        return _Value("fact", name)
    if name == "vol_ratio":
        return _Value("volume", name)
    average = re.fullmatch(r"(SMA|EMA)_(\d+)", name)
    if average:
        return _Value("line", _average(average[1], average[2]))
    return _Value("line", _LINES[name]) if name in _LINES else None


def _average(kind: str, days: str) -> str:
    return f"the {days}-day {'exponential ' if kind == 'EMA' else ''}average"


def _number(node: ast.AST) -> float | None:
    try:
        value = ast.literal_eval(node)
    except ValueError:
        return None
    return float(value) if isinstance(value, (bool, int, float)) else None


def _span(days: float) -> str:
    return {1: "in a day", 5: "in a week", 21: "in a month", 252: "in a year"}.get(int(days), f"in {days:g} trading days")


def _value(node: ast.AST) -> _Value | None:
    number = _number(node)
    if number is not None:
        return _Value("number", f"{number:g}", 0, number)
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return _column(str(node.slice.value))
    if isinstance(node, ast.Attribute) and node.attr == "weekday":
        return _Value("weekday", "weekday")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        # A line times a number, such as df['prev_close'] * 1.02, or .pct_change(10) * 100.
        sides = [_value(node.left), _value(node.right)]
        times = next((side for side in sides if side and side.kind == "number"), None)
        line = next((side for side in sides if side and side.kind in {"line", "move"}), None)
        if not times or not line or line.number and line.kind == "line":
            return None
        if line.kind == "move":
            return line if times.number == 100 else None
        return line._replace(number=round((times.number - 1) * 100, 6))
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
        return None
    inner, what = node.func.value, node.func.attr
    first = _number(node.args[0]) if node.args else None
    if what == "shift":
        value, back = _value(inner), first if node.args else 1
        return value._replace(back=value.back + int(back)) if value and back is not None else None
    if what == "pct_change":
        base = _value(inner)
        return _Value("move", "move", 0, first or 1) if base and base.name == _LINES["close"] else None
    # df['close'].rolling(100).mean(), df['low'].rolling(20).min(), df['close'].ewm(span=100).mean()
    if not (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Attribute)):
        return None
    base, over = _value(inner.func.value), inner.func.attr
    spans = [_number(arg) for arg in inner.args] + [_number(k.value) for k in inner.keywords if k.arg in {"span", "window"}]
    if not base or base.kind != "line":
        return None
    edge = {"min": "lowest", "max": "highest"}.get(what)
    if edge and over == "expanding":
        return _Value("line", f"its {edge} price so far")
    if not spans or spans[0] is None:
        return None
    days = f"{spans[0]:g}"
    if what == "mean" and base.name == _LINES["close"]:
        return _Value("line", _average("EMA" if over == "ewm" else "SMA", days))
    if edge and over == "rolling":
        return _Value("line", f"its one-year {'high' if edge == 'highest' else 'low'}" if spans[0] >= 250 else f"its {edge} price of the last {days} days")
    return None


def _test(node: ast.AST) -> _Test | None:
    if isinstance(node, ast.Subscript):  # A yes-or-no column by itself.
        fact = _value(node)
        return _Test(fact, "equal", True, _Value("number", "1", 0, 1.0)) if fact and fact.kind == "fact" else None
    if not isinstance(node, ast.Compare) or len(node.ops) != 1:
        return None
    left, right = _value(node.left), _value(node.comparators[0])
    sign = _SIGNS.get(type(node.ops[0]))
    return _Test(left, sign[0], sign[1], right) if left and right and sign and left.kind != "number" else None


def _said(test: _Test) -> str | None:
    """One comparison, without the day that it looks at."""
    left, right, over = test.left, test.right, test.sign == "above"
    number = right.number if right.kind == "number" else None
    if left.kind == "fact":
        return _FACTS[left.name] if test.sign == "equal" and number == 1 else None
    if left.kind == "weekday":
        return f"it is {_DAYS[int(number)]}" if test.sign == "equal" and number is not None and 0 <= number < 7 else None
    if test.sign == "equal":
        return None
    if left.kind == "move":
        if number is None:
            return None
        span = _span(left.number)
        if number and (number > 0) != over:
            return f"its move {span} is {test.sign} {number:g}%"
        size = f" {abs(number):g}% or more" if number and test.or_equal else f" more than {abs(number):g}%" if number else ""
        if not left.back:
            return f"it {'rises' if over else 'falls'}{size} {span}" if size or left.number > 1 else _ENDS_THE_DAY[over]
        up_to = "" if left.number == 1 else f"{span.replace(' a ', ' the ')} up to "
        return f"it {'rose' if over else 'fell'}{size} {up_to}{_when(left.back).strip()}"
    if left.kind == "volume":
        if number is None:
            return None
        return f"the volume is {'over' if over else 'under'} {'' if number == 1 else f'{number:g} times '}its 20-day average"
    if left.kind != "line" or left.number or right.kind not in {"number", "line"}:
        return None
    line = f"{right.name}{' before' if right.back > left.back and ' days' in right.name else ''}".replace(" of the last ", " of the " if right.back > left.back else " of the last ")
    if right.kind == "number" or not right.number:
        return f"{left.name} is {test.sign} {line}"
    # Beside a line: 2% above the last close.
    further, size = (right.number > 0) == over, f"{abs(right.number):g}%"
    far = f"{size} or more" if further and test.or_equal else f"{'more' if further else 'less'} than {size}"
    far += f" {'above' if right.number > 0 else 'below'} {line}"
    return f"it opens {far}" if left.name == _LINES["open"] else f"{left.name} is {far}"


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _together(tests: list[_Test]) -> str | None:
    said: list[str] = []
    left_over = list(tests)
    while left_over:
        test = left_over.pop(0)

        # Below today and not below the day before: it falls below.
        def crosses(other: _Test, test: _Test = test) -> bool:
            return (
                other.left == test.left._replace(back=test.left.back + 1)
                and other.right in {test.right._replace(back=test.right.back + 1), test.right}
                and {other.sign, test.sign} == {"above", "below"}
            )

        before = next((other for other in left_over if test.left.kind == "line" and crosses(other)), None)
        if before:
            left_over.remove(before)
            verb = "rises" if test.sign == "above" else "falls"
            if test.right.kind == "line" and test.left.name != _LINES["close"]:
                verb = "crosses"
            said.append(f"{test.left.name} {verb} {test.sign} {test.right.name}" + _when(test.left.back))
            continue

        # The same on the days before: 3 days in a row.
        days = [test.left.back]
        for other in list(left_over):
            if other == test._replace(left=test.left._replace(back=days[-1] + 1)):
                days.append(other.left.back)
                left_over.remove(other)
        words = _said(test._replace(left=test.left._replace(back=0)) if len(days) > 1 else test)
        if not words:
            return None
        if len(days) > 1:
            row = f"{len(days)} days in a row" if days[0] == 0 else f"on each of the {len(days)} days before"
            falls = {_ENDS_THE_DAY[False]: "it falls ", _ENDS_THE_DAY[True]: "it rises "}
            said.append(f"{falls.get(words) or f'{words}, '}{row}")
            continue
        # Above several lines at once.
        if test.left.kind == "line" and test.right.kind == "line" and not test.right.number:
            lines = [test.right.name]
            for other in list(left_over):
                if other.right.kind == "line" and other == test._replace(right=other.right) and not other.right.number:
                    lines.append(other.right.name)
                    left_over.remove(other)
            if len(lines) > 1:
                words = f"{test.left.name} is {test.sign} {_and(lines)}"
        said.append(words + ("" if test.left.kind == "move" else _when(test.left.back)))
    return _and(said)


def _when(back: int) -> str:
    return "" if back == 0 else " the day before" if back == 1 else f" {back} days before"


def _parts(node: ast.AST, joined_by: type) -> list[ast.AST]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, joined_by):
        return _parts(node.left, joined_by) + _parts(node.right, joined_by)
    return [node]


def words_of(expression: str | None) -> str | None:
    """A buy or sell condition in words, or None."""
    try:
        tree = ast.parse(str(expression or "").strip(), mode="eval").body
    except (SyntaxError, ValueError):
        return None
    ways = [[_test(part) for part in _parts(either, ast.BitAnd)] for either in _parts(tree, ast.BitOr)]
    if not all(all(tests) for tests in ways):
        return None
    first = ways[0][0]
    if len(ways) > 1 and all(len(tests) == 1 and tests[0].left == first.left and tests[0].sign == first.sign and tests[0].right.kind == "line" for tests in ways):
        said = [_said(first), *(tests[0].right.name for tests in ways[1:])]  # Below one line or another.
    else:
        said = [_together(tests) for tests in ways]
    return " or ".join(said) if all(said) else None


def _limits(stop: float | None, target: float | None, trailing: bool = False) -> str:
    """Where a stop-loss and a profit target sell: "falls 8% below the buying price or is 20% above it"."""
    ends = []
    if stop:
        ends.append(f"falls {stop:g}% from its highest price since" if trailing else f"falls {stop:g}% below the buying price")
    if target:
        ends.append(f"is {target:g}% above {'it' if ends and not trailing else 'the buying price'}")
    return " or ".join(ends)


def _sells(ways: list[str], days: int | None) -> str:
    """All the ways out, the last of them the longest that a share is kept."""
    if days == 0:
        ways = [*ways, "at the close of the same day"]
    elif days:
        ways = [*ways, f"after {days} trading day{'' if days == 1 else 's'}{' at the latest' if ways else ''}"]
    return ways[0] if len(ways) == 1 else f"{', '.join(ways[:-1])}, or {ways[-1]}"


def rule_in_words(rule: dict[str, Any]) -> str | None:
    """The whole rule as one sentence. Where a part has no words here, the sentence of the model that wrote it."""
    bought, sell = words_of(rule.get("buy_expr")), rule.get("sell_expr")
    sold = words_of(sell) if sell else None
    if not bought or (sell and not sold):
        return rule.get("words") or None
    limits = _limits(rule.get("stop_pct"), rule.get("take_profit_pct"), bool(rule.get("trailing")))
    ways = [f"when {sold}"] * bool(sold) + [f"once it {limits}"] * bool(limits)
    return f"Buys when {bought}, and sells {_sells(ways, rule.get('hold_days'))}."
