"""What the test of a trading rule showed, in a few exact sentences.

A language model wrote them once. It spelled numbers out, advised what had just been
tested, and counted trades wrong. Everything worth saying can be worked out."""

from __future__ import annotations

from typing import Any

import pandas as pd

_FEW_TRADES = 15  # So few can be luck.


def _pct(value: float) -> str:
    return f"{abs(value):,.1f}%"


def _made(value: float) -> str:
    return "ended where it began" if abs(value) < 0.05 else f"{'made' if value > 0 else 'lost'} {_pct(value)}"


def _month(day: str) -> str:
    return pd.Timestamp(day).strftime("%B %Y")


def _day(day: str) -> str:
    when = pd.Timestamp(day)
    return f"{when.day} {when:%B %Y}"


def _period(first: str, last: str) -> str:
    """ "between December 2021 and December 2026", or "in 2024" for a whole year."""
    if first[:4] == last[:4] and first[5:7] == "01" and last[5:7] == "12":
        return f"in {first[:4]}"
    return f"in {_month(last)}" if first[:7] == last[:7] else f"between {_month(first)} and {_month(last)}"


def _against(made: float, held: float, what: str) -> str:
    """The rest of a first sentence: "..., more than the 12.1% from just holding the share."."""
    close = abs(made - held) < 1
    if made > 0 and held > 0:
        return f", about as much as just holding {what} ({_pct(held)})." if close else f", {'more' if made > held else 'less'} than the {_pct(held)} from just holding {what}."
    if (made > 0) != (held > 0):
        return f", while just holding {what} {_made(held)}."
    return f". Just holding {what} lost {'about as much' if close else 'more' if held < made else 'less'}, {_pct(held)}."


def _winners(numbers: dict[str, Any]) -> str:
    count, won, lost, total = numbers["total_trades"], numbers["wins"], numbers["losses"], numbers["total_return_pct"]
    gain, loss = _pct(numbers["avg_win_pct"]), _pct(numbers["avg_loss_pct"])
    if count == 1:
        return "It made only one trade."
    if won in {0, count}:
        return f"All of its {count} trades made money, {gain} on average." if won else f"None of its {count} trades made money. They lost {loss} on average."
    winner, loser = ("winner" if won == 1 else "average winner"), ("loser" if lost == 1 else "average loser")
    if total > 0 and won * 2 < count:
        return f"Only {won} of its {count} trades made money, but the gains were bigger: the {winner} made {gain}, the {loser} lost {loss}."
    if total <= 0 and won * 2 >= count:
        return f"{won} of its {count} trades made money, but the losses were bigger: the {loser} lost {loss}, the {winner} made {gain}."
    return f"{'Only ' if won * 5 < count * 2 else ''}{won} of its {count} trades made money. The {winner} made {gain}, the {loser} lost {loss}."


def _one_trade_did_it(numbers: dict[str, Any]) -> str:
    """A result that hangs on a single trade."""
    total, count = numbers["total_return_pct"], numbers["total_trades"]
    name, trade = ("best", numbers["best_trade_pct"]) if total > 0 else ("worst", numbers["worst_trade_pct"])
    if count < 3 or trade <= -99:
        return ""
    without = ((1 + total / 100) / (1 + trade / 100) - 1) * 100
    if (total > 0) == (without > 0) or abs(without) < 0.05:
        return ""
    return f"It hangs on one trade: without its {name}, which {_made(trade)}, the rule would have {_made(without)}."


def _costs(numbers: dict[str, Any]) -> str:
    before, after, count = numbers["return_before_costs_pct"], numbers["total_return_pct"], numbers["total_trades"]
    if before > 0.05 and after <= 0:
        return f"Costs turned it into a loss: before them it {_made(before)}."
    return f"The costs of {count} trades weigh on it: before them it {_made(before)}." if count >= 20 and before - after >= 3 else ""


def on_one_share(name: str, tested: dict[str, Any], before: dict[str, Any] | None = None) -> str:
    """What a rule did on one share. `before`: the same without the change that was asked for."""
    numbers, held, period = tested["summary"], tested["buy_and_hold_return_pct"], _period(tested["from"], tested["to"])
    it = "the index" if name.startswith("the ") else "the share"
    if not numbers:
        return f"This rule never bought {name} {period}: what it waits for never happened. Just holding {it} {_made(held)}."
    made = numbers["total_return_pct"]
    verdict = [f"On {name} this rule **{_made(made)}** after costs {period}{_against(made, held, it)}"]
    earlier = (before or {}).get("summary")
    if earlier:
        same = (earlier["total_return_pct"], earlier["total_trades"]) == (made, numbers["total_trades"])
        verdict.append("The change made no difference: every trade ended as before." if same else f"Before this change it {_made(earlier['total_return_pct'])} over {_trades(earlier['total_trades'])}.")
    elif before:
        verdict.append("Before this change it never bought at all.")
    more = [_winners(numbers), _one_trade_did_it(numbers) or _costs(numbers)]
    if numbers["max_drawdown_pct"] <= -10:
        more.append(f"At its worst it was down {_pct(numbers['max_drawdown_pct'])}.")
    if numbers["still_open"]:
        more.append("The last trade is still open and counts at the latest price.")
    if 1 < numbers["total_trades"] < _FEW_TRADES:
        more.append(f"With only {numbers['total_trades']} trades, luck counts for a lot.")
    return f"{' '.join(verdict)}\n\n{' '.join(filter(None, more))}"


def best_or_worst(name: str, tested: dict[str, Any], *, worst: bool) -> str:
    """The five closed trades that lost, or made, the most."""
    ranked = sorted((trade for trade in tested["trades"] if (trade["return_pct"] < 0) == worst), key=lambda trade: trade["return_pct"], reverse=not worst)[:5]
    if not ranked:
        return f"None of its trades on {name} {'lost' if worst else 'made'} money."
    lines = [f"- {_day(trade['buy_date'])} to {_day(trade['sell_date'])}: **{trade['return_pct']:+.1f}%** ({trade['buy_price']:,.2f} to {trade['sell_price']:,.2f})" for trade in ranked]
    return "\n".join([f"{'The trade' if len(ranked) == 1 else 'The trades'} on {name} that {'lost' if worst else 'made'} the most, before costs:", "", *lines])


def _trades(count: int) -> str:
    return "1 trade" if count == 1 else f"{count:,} trades"


def on_many_shares(scan: dict[str, Any], before: dict[str, Any] | None = None) -> str:
    """What a rule did across many shares."""
    on = f"{scan['scanned']} of {scan['shares']}" if scan["partial"] else scan["shares"]
    if not scan["traded"]:
        return f"This rule never bought any of {on}: what it waits for never happened."
    made, held, traded = scan["avg_total_return_pct"], scan["avg_buy_hold_pct"], scan["traded"]
    verdict = [f"On {on} this rule **{_made(made)}** a share on average after costs {_period(scan['from'], scan['to'])}{_against(made, held, 'the same shares')}"]
    if before and before["traded"]:
        same = (before["avg_total_return_pct"], before["total_trades"]) == (made, scan["total_trades"])
        verdict.append("The change made no difference." if same else f"Before this change it {_made(before['avg_total_return_pct'])} on average.")
    best, worst = scan["rows"][0], scan["rows"][-1]
    more = [f"It did better than holding on {scan['beat_buy_hold']} of {traded} shares, and ended in profit on {scan['profitable']}."]
    more.append(f"{scan['win_rate']:.0f}% of its {_trades(scan['total_trades'])} made money, and the average trade {_made(scan['avg_return_per_trade_pct'])}.")
    if traded > 1:
        more.append(f"It did best on {best['name'] or best['symbol']} ({best['total_return_pct']:+,.1f}%) and worst on {worst['name'] or worst['symbol']} ({worst['total_return_pct']:+,.1f}%).")
    if scan.get("listed"):
        more.append("The list comes from today's numbers, which nobody had at the start, so a buyer back then would have held other shares.")
    elif held > 0:
        more.append("These are the largest companies of today, so just holding them looks better here than anybody could have known at the start.")
    if scan["partial"]:
        more.append("There was no time for the rest. Ask again and they are tested too.")
    return f"{' '.join(verdict)}\n\n{' '.join(more)}"


# ── The same numbers for a language model, when a question is about a result ──
def facts(name: str, words: str | None, tested: dict[str, Any]) -> str:
    numbers, held = tested["summary"], tested["buy_and_hold_return_pct"]
    it = "the index" if name.startswith("the ") else "the share"
    lines = [f"Tested on {name}, {_period(tested['from'], tested['to'])}", f"Rule: {words or 'as described before'}", f"Just holding {it} {_made(held)}."]
    if not numbers:
        return "\n".join([*lines, "The rule never bought in this time."])
    lines += [
        f"The rule {_made(numbers['total_return_pct'])} after costs, and {_made(numbers['return_before_costs_pct'])} before them. Each buy and sell together costs {numbers['cost_pct']:g}%.",
        f"{numbers['wins']} of {numbers['total_trades']} trades made money: {numbers['win_rate']:.1f}%.",
        f"Average winner: +{_pct(numbers['avg_win_pct'])}. Average loser: -{_pct(numbers['avg_loss_pct'])}. A trade lasted {numbers['avg_holding_days']:.0f} days on average.",
        f"At its worst it was down {_pct(numbers['max_drawdown_pct'])}.",
        _one_trade_did_it(numbers),
    ]
    ranked = sorted(tested["trades"], key=lambda trade: trade["return_pct"])
    shown = ranked if len(ranked) <= 8 else [*ranked[:4], *ranked[-4:]]
    lines.append("All of its closed trades" if shown == ranked else "Its four worst and its four best trades")
    lines += [f"- {_day(trade['buy_date'])} at {trade['buy_price']:,.2f} to {_day(trade['sell_date'])} at {trade['sell_price']:,.2f}: {trade['return_pct']:+.1f}%" for trade in shown]
    if tested["open_trade"]:
        lines.append(f"- still open: bought on {_day(tested['open_trade']['buy_date'])} at {tested['open_trade']['buy_price']:,.2f}, now {tested['open_trade']['return_pct']:+.1f}%")
    return "\n".join(filter(None, lines))
