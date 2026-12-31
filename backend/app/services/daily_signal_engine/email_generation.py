from __future__ import annotations

from html import escape
from typing import Any

from app.services import email_theme as theme


def _format_percent(value: float | None, digits: int = 0) -> str:
    if value is None:
        return "n/a"
    return f"{value:.{digits}%}"


def _detail_reason(signal: dict[str, Any]) -> tuple[str, str]:
    explanation = signal.get("explanation_json") or {}
    reasons = explanation.get("reasons") or signal.get("reasons") or []
    probabilities = explanation.get("probabilities") or {}
    validation = explanation.get("validation") or {}
    direction = signal.get("direction", "BUY")
    setup = str(signal.get("setup_type") or "model-ranked setup").replace("_", " ")
    relative_strength = explanation.get("relative_strength", signal.get("relative_strength"))
    sector_strength = explanation.get("sector_strength")
    confidence = signal.get("confidence")
    regime_alignment = signal.get("market_regime_alignment")

    lead = (
        f"Bullseye suggests {direction} because the setup scored well on "
        f"{', '.join(reasons[:3]) if reasons else 'trend, momentum, and risk filters'}."
    )
    technical = (
        "Indicators reviewed: EMA 20 / EMA 50 trend alignment, breakout or breakdown versus recent support and resistance, "
        "volume versus the 20-day average, RSI(14), ADX(14), relative strength versus the market index, sector strength, "
        "liquidity checks, volatility filters, and model confidence scoring."
    )
    metrics = f"Setup type: {setup}. Confidence: {_format_percent(confidence, 0)}. "
    metrics += (
        f"Relative strength vs index: {relative_strength:.2f}%. " if isinstance(relative_strength, (int, float)) else ""
    )
    metrics += (
        f"Sector strength: {sector_strength:.2f}. " if isinstance(sector_strength, (int, float)) else ""
    )
    metrics += (
        f"Market regime alignment: {regime_alignment:.2f}. " if isinstance(regime_alignment, (int, float)) else ""
    )
    quality = (
        "Data quality passed liquidity, stale-data, spread, and abnormal-volatility checks."
        if validation.get("is_valid", True)
        else f"Validation notes: {', '.join(validation.get('rejections') or [])}."
    )

    html_reason = (
        f"<div style='font-size:13px;line-height:1.65;color:#334155'>"
        f"<strong style='color:#0f172a'>{escape(lead)}</strong><br/>"
        f"{escape(technical)}<br/>"
        f"{escape(metrics + quality)}"
        f"</div>"
    )
    text_reason = f"{lead} {technical} {metrics}{quality}"
    return html_reason, text_reason


_CONVICTION_STYLE = {
    "high": ("#065f46", "#ecfdf5", "#a7f3d0"),
    "moderate": ("#92400e", "#fffbeb", "#fde68a"),
    "low": ("#9a3412", "#fff7ed", "#fed7aa"),
    "none": ("#9a3412", "#fff7ed", "#fed7aa"),
}


def _conviction_banner(conviction: dict[str, Any] | None) -> tuple[str, str]:
    if not conviction:
        return "", ""
    level = str(conviction.get("level") or "moderate").lower()
    note = str(conviction.get("note") or "")
    fg, bg, border = _CONVICTION_STYLE.get(level, _CONVICTION_STYLE["moderate"])
    label = f"Today's conviction: {level.upper()}"
    html = (
        f"<div style='margin:0 0 16px;padding:13px 15px;background:{bg};border:1px solid {border};"
        f"border-radius:14px;color:{fg};font-family:{theme.FONT};font-size:13px;line-height:1.6'>"
        f"<strong style='display:block;font-size:12px;letter-spacing:0.4px;text-transform:uppercase;margin-bottom:3px'>{escape(label)}</strong>"
        f"{escape(note)}"
        "</div>"
    )
    text = f"{label}\n{note}\n\n"
    return html, text


def _signed_pct(value: float) -> str:
    return f"{'+' if value >= 0 else '-'}{abs(value) * 100:.1f}%"


def order_price(price: float) -> float:
    """A price a broker will take: whole ticks, coarser for dearer stocks.

    NSE ticks run from 1 paisa to 5 rupees by price band; a multiple of the
    coarser steps here is valid under each band (and under the older 5 paise).
    """
    step = 0.05 if price < 1000 else 0.1 if price < 5000 else 0.5 if price < 10000 else 1.0 if price < 20000 else 5.0
    return round(round(price / step) * step, 2)


def _order_price(price: float) -> str:
    return f"₹{order_price(price):,.2f}"


def _pretty(iso: Any) -> str:
    """"Fri 06 Nov" from an ISO date."""
    from datetime import date as _date

    try:
        return _date.fromisoformat(str(iso)[:10]).strftime("%a %d %b")
    except (TypeError, ValueError):
        return str(iso or "")


def _the_close(day: Any) -> str:
    """"Thursday's close". The mail is read the evening before and again the next morning, so "yesterday" would mean two days."""
    from datetime import date as _date

    try:
        return f"{_date.fromisoformat(str(day)[:10]):%A}'s close"
    except (TypeError, ValueError):
        return "the last close"


def _side_heading(label: str, caption: str | None = None) -> str:
    return (
        f"<p style='margin:18px 0 8px;font-family:{theme.FONT};font-size:12px;font-weight:700;letter-spacing:1px;"
        f"text-transform:uppercase;color:{theme.MUTED}'>{escape(label)}</p>"
        + (
            f"<p style='margin:-4px 0 10px;font-family:{theme.FONT};font-size:12.5px;line-height:1.55;color:{theme.FAINT}'>{escape(caption)}</p>"
            if caption
            else ""
        )
    )


def _forecast_card(signal: dict[str, Any], *, digest: bool = False, close_day: str | None = None) -> tuple[str, str]:
    """One forecast call as an email card and as plain text.

    A sell with the tested plan shows the orders to place: the limit to sell with,
    the stop-loss, the target and when to buy back the rest, then how much the share
    usually moves, so nobody reads the target as a forecast. In the evening email
    (digest) every other call shows its entry, a stop at the 1-in-10 bad case and its
    exit, with no invented target; the older layout showed the likely range instead.
    `close_day` is the session whose close the prices are counted from.
    """
    symbol = str(signal["symbol"])
    direction = str(signal["direction"])
    horizon = int(((signal.get("explanation_json") or {}).get("forecast") or {}).get("horizon_days")
                  or (signal.get("explanation_json") or {}).get("horizon_days") or 1)
    company_name = str(signal.get("company_name") or symbol)
    reasons = (signal.get("explanation_json") or {}).get("reasons") or signal.get("reasons") or []
    setup_type = str(signal.get("setup_type") or "Model-ranked setup").replace("_", " ").title()
    why = "; ".join(str(r) for r in reasons[:2]) or setup_type
    forecast = (signal.get("explanation_json") or {}).get("forecast") or {}
    buy = direction == "BUY"
    chance = float(forecast.get("p_call", forecast["p_beat"] if buy else 1 - forecast["p_beat"]))
    label = "BUY" if buy else "SELL"
    odds = f"{round(chance * 100)}% chance it {'beats' if buy else 'trails'} the market"
    last = f"{float(forecast['reference_close']):,.2f}"
    tested = forecast.get("tested") or {}
    rate = tested.get("call_rate", tested.get("actual_beat_rate"))
    evidence = (
        f"In testing, calls like this were right {round(rate * 100)}% of the time ({tested['samples']:,} cases)."
        if tested and rate is not None
        else ""
    )
    # The forecast runs from the open, so its range is a move from the open,
    # not a price from the last close (the open can gap away from it).
    q10, q90 = float(forecast["q10"]), float(forecast["q90"])
    against = q10 if buy else q90
    exit_move = f"{_signed_pct(against)} from the open" if (against < 0) == buy else "outside the range"
    trade = forecast.get("plan")
    target_pct = float((trade or {}).get("target_pct") or 0.0)
    page = ""
    if trade:
        # The tested intraday sell plan, priced from the last close.
        stop_pct = float(trade["stop_pct"])
        in_part = target_pct > 0 and float(trade.get("target_share") or 1.0) < 1
        plan = [
            ("Sell at the open", f"Limit {_order_price(float(trade['skip_below']))}"),
            ("Stop-loss", f"{_order_price(float(trade['stop_price']))} (+{stop_pct * 100:.1f}%)"),
            ("Target (half)" if in_part else "Target",
             f"{_order_price(float(trade['target_price']))} (−{target_pct * 100:.1f}%)" if target_pct > 0 else "None"),
            ("Other half" if in_part else "Otherwise" if target_pct > 0 else "Exit", "Out by 3:15 PM"),
        ]
        levels = f"the stop {stop_pct * 100:.1f}% above it" + (f" and the target {target_pct * 100:.1f}% below it" if target_pct > 0 else "")
        usual, by_close = trade.get("day_range"), trade.get("usual_close_pct")
        evidence = (
            f"On a usual day this share moves about {float(usual) * 100:.1f}% between its lowest and highest price, and a call "
            f"like this typically closes about {float(by_close) * 100:.1f}% below its open. " if usual and by_close else ""
        ) + (
            f"The prices above are for an opening at {_the_close(close_day)}, ₹{last}. If your sell fills at another price, set {levels}."
        )
        page = f"{theme.SITE_URL}/stock/{symbol}.NS"
    elif digest:
        # No plan was tested for this call, so no profit target is invented: the
        # stop is the 1-in-10 bad case from the open, priced from the last close.
        stop = float(forecast.get("stop_price") or float(forecast["reference_close"]) * (1 + against))
        exit_at = "Sell by 3:15 PM" if horizon == 1 and buy else "Buy back by 3:15 PM" if horizon == 1 else f"Sell at the close on {_pretty(forecast.get('last_session'))}"
        plan = [
            ("Entry", f"{'Buy' if buy else 'Sell'} at the 9:15 AM open"),
            ("Stop-loss", f"{_order_price(stop)} ({_signed_pct(against)})"),
            ("Target and exit", f"No target; {exit_at[0].lower()}{exit_at[1:]}"),
            ("Right in testing", f"{round(rate * 100)}%" if rate is not None else "n/a"),
        ]
        evidence = (
            f"Counted from {_the_close(close_day)}, ₹{last}. If it opens elsewhere, keep the stop "
            f"{abs(against) * 100:.1f}% {'below' if buy else 'above'} your price. {evidence}"
        ).strip()
    else:
        plan = [
            ("Last close", last),
            ("Likely move from the open", f"{_signed_pct(q10)} to {_signed_pct(q90)}"),
            ("Exit if it moves", exit_move),
            ("Right in testing", f"{round(rate * 100)}%" if rate is not None else "n/a"),
        ]
    # The latest headline, as context: the model does not read news.
    news = forecast.get("news") or {}
    story = (news.get("stories") or [None])[0]
    news_line = ""
    if story:
        source = f" ({story['source']})" if story.get("source") else ""
        caution = "Big news in the last two days, so expect a wilder day. " if news.get("big_news") else ""
        news_line = f"{caution}In the news (not used by the model): {story['title']}{source}."
    html = (
        f"<table role='presentation' width='100%' style='border-collapse:separate;border:1px solid {theme.LINE};"
        "border-radius:16px;margin:0 0 12px'><tr><td style='padding:16px 16px 6px'>"
        "<table role='presentation' width='100%' style='border-collapse:collapse'><tr>"
        "<td style='vertical-align:top'>"
        f"<div style='font-family:{theme.FONT};font-size:19px;font-weight:700;letter-spacing:-0.3px;color:{theme.INK}'>{escape(symbol)}</div>"
        f"<div style='font-family:{theme.FONT};font-size:13px;line-height:1.5;color:{theme.MUTED}'>{escape(company_name)}<br>{escape(odds)}</div>"
        "</td>"
        "<td style='vertical-align:top;text-align:right'>"
        f"{theme.pill(label, 'up' if buy else 'down')}"
        "</td></tr></table>"
        "<div style='height:14px'></div>"
        + theme.metric_grid(plan)
        + f"<p style='margin:0 0 10px;font-family:{theme.FONT};font-size:13px;line-height:1.55;color:{theme.MUTED}'>"
        f"{escape(why)}. {escape(evidence)}"
        + (f" <a href='{escape(page)}' style='color:{theme.INK}'>Its page</a> shows them for the real opening price once the market is open." if page else "")
        + "</p>"
        + (
            f"<p style='margin:0 0 10px;font-family:{theme.FONT};font-size:12.5px;line-height:1.55;color:{theme.FAINT}'>{escape(news_line)}</p>"
            if news_line
            else ""
        )
        + "</td></tr></table>"
    )
    if trade:
        order = "; ".join(f"{name}: {value}" for name, value in plan)
    elif digest:
        order = "; ".join(f"{name}: {value}" for name, value in plan[:3])
    else:
        order = f"Last close {last}; likely move from the open {_signed_pct(q10)} to {_signed_pct(q90)}; exit if it moves {exit_move}"
    shown = f" Its page shows them for the real opening price once the market is open: {page}" if page else ""
    text = f"{symbol} {label}: {odds}\n{order}\n{why}. {evidence}{shown}\n" + (f"{news_line}\n" if news_line else "")
    return html, text


def build_signal_email(
    *,
    signal_date: str,
    market: str,
    signals: list[dict[str, Any]],
    unsubscribe_url: str,
    risk_level: str,
    signal_type: str,
    conviction: dict[str, Any] | None = None,
    experimental_note: str | None = None,
    empty_note: str | None = None,
    record_note: str | None = None,
    plan_note: str | None = None,
) -> tuple[str, str, str]:
    from datetime import date as _date

    from .config import horizon_from_signal_type

    horizon = horizon_from_signal_type(signal_type)
    held = "the same session" if horizon == 1 else f"up to {horizon} sessions"
    try:
        pretty_date = _date.fromisoformat(str(signal_date)[:10]).strftime("%a %d %b")
    except ValueError:
        pretty_date = str(signal_date)
    count_preview = len(signals)
    buys = sum(1 for s_ in signals if s_.get("direction") == "BUY")
    sells = count_preview - buys
    calls = ", ".join(part for part in (f"{buys} buy" if buys else "", f"{sells} sell" if sells else "") if part)
    subject = (
        f"Bullseye {'intraday' if horizon == 1 else f'{horizon}-session'} calls for {pretty_date}: {calls}"
        if any((s_.get("explanation_json") or {}).get("forecast") for s_ in signals) and count_preview
        else f"Bullseye: {count_preview} pick{'' if count_preview == 1 else 's'} for {pretty_date}, held {held}"
        if count_preview
        else f"Bullseye: no strong calls for {pretty_date}"
    )
    conviction_html, conviction_text = _conviction_banner(conviction)
    card_rows: list[str] = []
    text_rows: list[str] = []

    section_direction = None
    # Forecasts are grouped: buy calls first, then sell calls.
    if any((s_.get("explanation_json") or {}).get("forecast") for s_ in signals):
        signals = sorted(signals, key=lambda s_: (s_.get("direction") != "BUY", s_.get("signal_rank") or 0))
    for index, signal in enumerate(signals, 1):
        _, text_reason = _detail_reason(signal)
        symbol = str(signal["symbol"])
        direction = str(signal["direction"])
        company_name = str(signal.get("company_name") or symbol)
        # The order the picks are tested on: a limit at the edge of the entry
        # zone, valid for the first session only.
        entry_range = (
            f"up to {signal['entry_high']:.2f}" if direction == "BUY" else f"down to {signal['entry_low']:.2f}"
        )
        target_price = f"{signal['target_price']:.2f}"
        stop_loss = f"{signal['stop_loss']:.2f}"
        risk_reward = f"{signal['risk_reward']:.2f}"
        setup_type = str(signal.get("setup_type") or "Model-ranked setup").replace("_", " ").title()
        reasons = (signal.get("explanation_json") or {}).get("reasons") or signal.get("reasons") or []
        why = "; ".join(str(r) for r in reasons[:2]) or setup_type
        forecast = (signal.get("explanation_json") or {}).get("forecast")
        if forecast:
            buy = direction == "BUY"
            if section_direction != direction:
                section_direction = direction
                card_rows.append(_side_heading("Buy calls" if buy else "Sell calls"))
                text_rows.append("BUY CALLS" if buy else "SELL CALLS")
            card_html, card_text = _forecast_card(signal)
            card_rows.append(card_html)
            text_rows.append(card_text)
            continue
        card_rows.append(
            f"<table role='presentation' width='100%' style='border-collapse:separate;border:1px solid {theme.LINE};"
            "border-radius:16px;margin:0 0 12px'><tr><td style='padding:16px 16px 6px'>"
            "<table role='presentation' width='100%' style='border-collapse:collapse'><tr>"
            "<td style='vertical-align:top'>"
            f"<div style='font-family:{theme.FONT};font-size:12px;color:{theme.FAINT}'>{index:02d}</div>"
            f"<div style='font-family:{theme.FONT};font-size:19px;font-weight:700;letter-spacing:-0.3px;color:{theme.INK}'>{escape(symbol)}</div>"
            f"<div style='font-family:{theme.FONT};font-size:13px;color:{theme.MUTED}'>{escape(company_name)}</div>"
            "</td>"
            "<td style='vertical-align:top;text-align:right'>"
            f"{theme.pill(direction, 'up' if direction == 'BUY' else 'down')}"
            f"<div style='margin-top:6px'>{theme.pill(_format_percent(signal.get('confidence'), 0) + ' confidence')}</div>"
            "</td></tr></table>"
            "<div style='height:14px'></div>"
            + theme.metric_grid([("Entry (limit)", entry_range), ("Target", target_price), ("Stop loss", stop_loss), ("Risk / reward", risk_reward)])
            + f"<p style='margin:0 0 10px;font-family:{theme.FONT};font-size:13px;line-height:1.55;color:{theme.MUTED}'>"
            f"<strong style='color:{theme.INK}'>Why:</strong> {escape(why)}</p>"
            "</td></tr></table>"
        )

        text_rows.append(
            f"{index}. {symbol} {direction}\n"
            f"Entry (limit): {entry_range}\n"
            f"Target: {target_price}\n"
            f"Stop Loss: {stop_loss}\n"
            f"Confidence: {_format_percent(signal.get('confidence'), 0)}\n"
            f"Risk / Reward: {risk_reward}\n"
            f"Setup Type: {setup_type}\n"
            f"Why: {text_reason}\n"
        )

    count = len(signals)
    is_forecast = any((s_.get("explanation_json") or {}).get("forecast") for s_ in signals)
    title = (
        f"{count} forecast{'' if count == 1 else 's'} for {pretty_date}" if is_forecast and count
        else f"{count} pick{'' if count == 1 else 's'} for {pretty_date}" if count
        else f"No strong calls for {pretty_date}"
    )
    last_session = next(
        ((s_.get("explanation_json") or {}).get("forecast", {}).get("last_session") for s_ in signals
         if (s_.get("explanation_json") or {}).get("forecast", {}).get("last_session")),
        None,
    )
    try:
        last_pretty = _date.fromisoformat(str(last_session)[:10]).strftime("%a %d %b") if last_session else None
    except ValueError:
        last_pretty = None
    window = (
        f"from the open to the close on {pretty_date} (intraday)" if horizon == 1
        else f"from the open on {pretty_date} to the close on {last_pretty or f'session {horizon}'} ({horizon} trading sessions)"
    )
    has_plan = any(((s_.get("explanation_json") or {}).get("forecast") or {}).get("plan") for s_ in signals)
    how_to = (
        f"Each call runs {window}. A BUY is a stock the model rates most likely to beat the average Nifty 200 stock; "
        "a SELL (intraday only) is one most likely to lag it. Only calls at a strength that held up in testing are sent, "
        "and some will still miss. "
        + (
            " ".join(f"{when}: {what[0].lower()}{what[1:]}" for when, what in _SELL_STEPS)
            + (f" {plan_note}" if plan_note else "")
            if has_plan
            else "Moves are measured from the open; the likely range held 8 in 10 outcomes in testing, "
            "and the exit line is its 1-in-10 bad case."
        )
        + " Size each trade so a stop-out is a loss you can afford. These are forecasts, not advice."
    ) if is_forecast else (
        f"Place each order as a limit for the session on {pretty_date} only, and skip a pick that opens past its stop "
        f"or target. Exit at the target, at the stop, or at the close {'of that session' if horizon == 1 else f'of session {horizon}'}, "
        "whichever comes first. A SELL means exit or avoid; most retail accounts cannot hold a short overnight."
    )
    # The tested record beside the recent one, so a reader sees both before the calls.
    if record_note and count:
        how_to = f"{how_to} {record_note}"
    how_to_html = (
        f"<p style='margin:0 0 14px;font-family:{theme.FONT};font-size:13px;line-height:1.6;color:{theme.MUTED}'>"
        f"{escape(how_to)}</p>"
        if count
        else ""
    )
    note_html = (
        f"<p style='margin:0 0 14px;font-family:{theme.FONT};font-size:13px;line-height:1.6;color:{theme.MUTED}'>"
        f"<strong style='color:{theme.INK}'>Experimental:</strong> {escape(experimental_note)}</p>"
        if experimental_note and count
        else ""
    )
    body = conviction_html + note_html + how_to_html + (
        "".join(card_rows)
        if card_rows
        else f"<p style='margin:0 0 12px;font-family:{theme.FONT};font-size:14px;line-height:1.6;color:{theme.MUTED}'>"
        f"{escape(empty_note or 'No stock passed the quality filters for this session. On weak days, sending nothing is the honest answer.')}</p>"
    )
    detail = (
        ("an entry, a stop-loss, a target and an exit" if has_plan else "a likely move from the open and an exit line")
        if is_forecast
        else "entry, target and stop"
    )
    html = theme.email_shell(
        preheader=f"{count} {market} picks for {signal_date}, each with {detail}." if count else f"No {market} picks for {signal_date}.",
        eyebrow=f"Daily calls · {pretty_date}",
        title=title,
        subtitle=f"{risk_level} risk · held {held}. {detail[0].upper()}{detail[1:]} for each, ranked by the model.",
        body=body,
        footer=theme.footer_html(
            "Model-generated research, not investment advice. Returns are not guaranteed, and past results don't predict future ones.",
            [("Every call so far", f"{theme.SITE_URL}/record"), ("Change this email", f"{theme.SITE_URL}/?alerts=1"), ("Unsubscribe", unsubscribe_url)],
        ),
    )

    text = (
        f"Bullseye picks for {pretty_date}\n"
        f"Risk level: {risk_level} | Held {held}\n\n"
        + (f"Experimental: {experimental_note}\n\n" if experimental_note and count else "")
        + (how_to + "\n\n" if count else "")
        + conviction_text
        + ("\n".join(text_rows) if text_rows else (empty_note or "No signals passed the quality filters for the next trading day."))
        + "\nSignals are model-generated analysis. Returns are not guaranteed. Past performance does not guarantee future results.\n"
        + f"Unsubscribe: {unsubscribe_url}"
    )
    return subject, text, html


# ── The evening email: every horizon in one ─────────────────────────────────

_HORIZON_TITLE = {1: "Intraday", 3: "3 days", 5: "5 days"}
_COUNT_WORD = {1: "intraday", 3: "3-day", 5: "5-day"}
# One order that enters a planned sell exactly as it was tested. NSE sets the
# official open in the pre-open session, where everything that matches fills at
# that one price. Since 7 Sep 2026 it takes market orders only until 9:05 AM, and
# limit orders until entry closes at random between 9:08 and 9:10. A limit at the
# skip price fills at the open, or stays unfilled if the stock opens lower. The
# first trade after 9:15 was about 0.1% under the official open (Oct to Dec 2026).
_SELL_STEPS = (
    ("From 9:00 to 9:08 AM",
     "Sell as an intraday (MIS) limit order at the limit shown, or place it the evening before as an after-market order if your "
     "broker takes them. It fills at the opening price, not at the limit. If the share opens below the limit, skip it: the "
     "order stays unfilled, so cancel it at 9:15."),
    ("Once it has filled",
     "Place a stop-loss order to buy back all of it, and a limit order to buy back half at the target. When the target fills, "
     "cut the stop-loss to the half that is left. If you sold a single share, leave the target out."),
    ("By 3:15 PM", "Buy back what is left, before brokers square off intraday trades."),
)
# A risk level is how much of the capital one stop-out may cost; the calls are the same at every level.
_RISK_SHARE = {"Conservative": 0.5, "Balanced": 1.0, "Aggressive": 2.0}


def _sizing_note(risk_level: str) -> str:
    share = _RISK_SHARE.get(risk_level, 1.0)
    return (
        f"{risk_level} risk: size each trade so a stop-out costs at most about {share:g}% of your capital. All of these are "
        f"shorts on the same day, so a market-wide rally can stop several at once; if you take them all, risk about {share / 2:g}% on each. "
        "Never put more than a third of your capital in one trade, however close its stop is: a share that locks at its upper "
        "price limit can't be bought back that day."
    )


def _note_box(text: str) -> str:
    return (
        "<p style='margin:0 0 10px;padding:12px 14px;border:1px dashed #d9d6e4;border-radius:14px;"
        f"font-family:{theme.FONT};font-size:13px;line-height:1.6;color:{theme.MUTED}'>{escape(text)}</p>"
    )


def _titled_box(title: str, text: str) -> str:
    return (
        f"<div style='margin:0 0 14px;padding:14px 16px;border-radius:14px;background:{theme.WASH};font-family:{theme.FONT}'>"
        f"<div style='font-size:14px;font-weight:700;color:{theme.INK}'>{escape(title)}</div>"
        f"<div style='margin-top:4px;font-size:13.5px;line-height:1.6;color:{theme.INK}'>{escape(text)}</div></div>"
    )


def _step(when: str, what: str) -> str:
    return (
        f"<p style='margin:0 0 10px;font-family:{theme.FONT};font-size:13px;line-height:1.6;color:{theme.MUTED}'>"
        f"<strong style='color:{theme.INK}'>{escape(when)}.</strong> {escape(what)}</p>"
    )


def _muted(text: str, margin: str = "0 0 12px") -> str:
    return (
        f"<p style='margin:{margin};font-family:{theme.FONT};font-size:13px;line-height:1.6;color:{theme.MUTED}'>"
        f"{escape(text)}</p>"
    )


def _section_heading(title: str, window: str) -> str:
    return (
        f"<div style='margin:26px 0 2px;padding-top:18px;border-top:1px solid {theme.LINE}'>"
        f"<div style='font-family:{theme.FONT};font-size:18px;font-weight:700;letter-spacing:-0.3px;color:{theme.INK}'>{escape(title)}</div>"
        f"<div style='margin-top:3px;font-family:{theme.FONT};font-size:13px;line-height:1.55;color:{theme.MUTED}'>{escape(window)}</div>"
        "</div>"
    )


def _gain(pct: float) -> str:
    """"made 0.6%", "lost 1.5%", "came out even"."""
    if abs(pct) < 0.05:
        return "came out even"
    return f"{'made' if pct > 0 else 'lost'} {abs(pct):.1f}%"


def _what_happened(call: dict[str, Any]) -> str:
    """One graded call in plain words: how the trade ended, and where the share closed."""
    move = call.get("move_pct")
    closed = ""
    if isinstance(move, (int, float)):
        closed = f"closed {abs(move):.1f}% {'above' if move > 0 else 'below'} its open" if abs(move) >= 0.05 else "closed where it opened"
    ended = {
        "stopped": "hit the stop-loss",
        "target": "reached the target, then the stop-loss" if call.get("plan_rest") == "stopped" else "reached the target",
        "skipped": "opened too low, so it was not sold",
    }.get(str(call.get("plan")), "")
    story = "; ".join(part for part in (ended, closed) if part)
    return f"{story[0].upper()}{story[1:]}." if story else ""


def _result(call: dict[str, Any]) -> tuple[str, str]:
    """What the trade made, or for a call without one whether it was right, and its colour."""
    pct = call.get("plan_pct")
    if call.get("plan") == "skipped":
        return "No trade", theme.MUTED
    if call.get("plan") and isinstance(pct, (int, float)):
        return _signed_pct(pct / 100).replace("-", "−"), (theme.UP if pct > 0 else theme.DOWN)[0]
    ok = call.get("moved") if call.get("moved") is not None else call.get("right")
    return ("Right", theme.UP[0]) if ok else ("Missed", theme.DOWN[0])


def _scorecard(record: dict[str, Any] | None) -> tuple[str, str]:
    """The last five graded sessions, call by call, then the running totals."""
    record = record or {}
    sessions = record.get("sessions") or ([record["latest"]] if record.get("latest") else [])
    if not sessions:
        return "", ""
    intro = "Every published call, right or wrong. The number on the right is what the trade made or lost, after costs."
    html = [_section_heading("How recent calls did", intro)]
    text = ["HOW RECENT CALLS DID", intro]
    for session in sessions:
        calls = session.get("calls") or []
        sells = [c for c in calls if c.get("direction") == "SELL"]
        buys = [c for c in calls if c.get("direction") == "BUY"]
        parts = []
        if sells:
            parts.append(f"{sum(1 for c in sells if c.get('moved'))} of {len(sells)} sells fell")
        if buys:
            parts.append(f"{sum(1 for c in buys if c.get('moved'))} of {len(buys)} buys rose")
        if isinstance(session.get("plan_avg_pct"), (int, float)):
            result = _gain(session["plan_avg_pct"])
            parts.append(f"the trades {result}" + ("" if result.startswith("came") else " on average"))
        headline = f"{_pretty(session.get('date'))}: {', '.join(parts)}" if parts else _pretty(session.get("date"))
        text.append(headline)
        rows = []
        for call in calls:
            side = "" if call.get("direction") == "SELL" else f" {str(call.get('direction')).lower()}"
            result, colour = _result(call)
            rows.append(
                "<tr>"
                f"<td style='padding:7px 12px 7px 0;border-top:1px solid {theme.LINE};font-family:{theme.FONT};font-size:14px;color:{theme.INK}'>"
                f"<strong>{escape(str(call.get('symbol')))}</strong>{escape(side)}"
                f"<div style='margin-top:1px;font-size:13px;line-height:1.5;color:{theme.MUTED}'>{escape(_what_happened(call))}</div></td>"
                f"<td style='padding:7px 0;border-top:1px solid {theme.LINE};font-family:{theme.FONT};font-size:14px;font-weight:700;"
                f"text-align:right;vertical-align:top;white-space:nowrap;color:{colour}'>{escape(result)}</td>"
                "</tr>"
            )
            text.append(f"  {call.get('symbol')}{side}: {_what_happened(call)} {result}")
        html.append(
            f"<div style='margin:18px 0 8px;font-family:{theme.FONT};font-size:14px;font-weight:600;color:{theme.INK}'>{escape(headline)}</div>"
            f"<table role='presentation' width='100%' style='border-collapse:collapse'>{''.join(rows)}</table>"
        )
    totals = []
    for side, moved_word, versus in (("sell", "fell", "worse"), ("buy", "rose", "better")):
        stats = record.get(side) or {}
        if stats.get("calls"):
            known = stats.get("moved_calls") or stats["calls"]
            totals.append(
                f"{stats.get('moved', 0)} of {known} {side}s {moved_word} ({round(100 * stats.get('moved', 0) / known)}%) "
                f"and {stats.get('right', 0)} of {stats['calls']} did {versus} than the market"
            )
    plan = record.get("plan") or {}
    if plan.get("taken") and isinstance(plan.get("avg_pct"), (int, float)):
        result = _gain(plan["avg_pct"])
        totals.append(
            f"placed as the email said, {plan['taken']} trades {result}{'' if result.startswith('came') else ' each on average'} after costs"
            f" ({plan.get('stopped', 0)} hit the stop-loss, {plan.get('targets') or 0} reached the target), and "
            f"{plan.get('skipped', 0)} opened too low and {'was' if plan.get('skipped') == 1 else 'were'} left out"
        )
    if totals:
        joined = "; ".join(totals)
        line = f"Since {_pretty(record['since'])}: {joined}." if record.get("since") else f"{joined[0].upper()}{joined[1:]}."
        html.append(_muted(line, "16px 0 0"))
        text.append(line)
    return "".join(html), "\n".join(text) + "\n"


def build_daily_digest_email(
    *,
    target_date: str,
    market: str,
    risk_level: str,
    horizons: list[dict[str, Any]],
    unsubscribe_url: str,
    data_date: str | None = None,
    record: dict[str, Any] | None = None,
    plan_note: str | None = None,
) -> tuple[str, str, str]:
    """The evening email: intraday buy and sell calls, then 3-day and 5-day calls,
    then how the last five sessions' calls did.

    Each item in `horizons` is {"horizon", "signals", "notes" (why a side has no
    calls), "captions" (each side's tested record), "last_session", "withheld"}.
    A horizon with nothing to publish still gets its section, saying why, so the
    email always reads the same way.
    """
    pretty_date = _pretty(target_date)
    counts: list[tuple[int, str, int]] = []
    body_html: list[str] = []
    body_text: list[str] = []
    has_target = False
    for item in sorted(horizons, key=lambda entry: int(entry["horizon"])):
        horizon = int(item["horizon"])
        last = item.get("last_session")
        signals = [s for s in item.get("signals") or [] if (s.get("explanation_json") or {}).get("forecast")]
        if horizon == 1:
            title = f"{_HORIZON_TITLE[1]} · {pretty_date}"
            planned = not item.get("withheld") and any(s["explanation_json"]["forecast"].get("plan") for s in signals)
            window = (
                "Sold at the open and bought back the same day. How to place the orders is below the calls."
                if planned
                else "Enter at the 9:15 AM open and close out by 3:15 PM, before brokers square off intraday trades."
            )
        elif last:
            title = f"{_HORIZON_TITLE[horizon]} · {pretty_date} to {_pretty(last)}"
            window = f"Buy at the 9:15 AM open on {pretty_date} and sell at the close on {_pretty(last)}: {horizon} trading sessions."
        else:
            title = f"{_HORIZON_TITLE[horizon]} · from {pretty_date}"
            window = f"Buy at the open and hold for {horizon} trading sessions."
        body_html.append(_section_heading(title, window))
        body_text.append(f"\n{title.upper()}\n{window}")
        if item.get("withheld"):
            body_html.append(_note_box(str(item["withheld"])))
            body_text.append(str(item["withheld"]))
            continue
        notes = item.get("notes") or {}
        captions = item.get("captions") or {}
        sides = ("sell", "buy") if horizon == 1 else ("buy",)
        listed = [side for side in sides if any(s.get("direction") == side.upper() for s in signals)]
        for side in listed:
            mine = sorted((s for s in signals if s.get("direction") == side.upper()), key=lambda s: s.get("signal_rank") or 0)
            counts.append((horizon, side, len(mine)))
            label = f"{'Sell' if side == 'sell' else 'Buy'} calls ({len(mine)})"
            shorts = side == "sell" and horizon == 1
            # What to expect says more than the caption, and says it of real calls too.
            caption = None if shorts and plan_note else captions.get(side)
            body_html.append(_side_heading(label, caption))
            body_text.append(label.upper() + (f"\n{caption}" if caption else ""))
            if shorts and plan_note:
                body_html.append(_titled_box("What to expect", plan_note))
                body_text.append(f"WHAT TO EXPECT\n{plan_note}\n")
            for signal in mine:
                has_target = has_target or bool((((signal.get("explanation_json") or {}).get("forecast") or {}).get("plan") or {}).get("target_pct"))
                card_html, card_text = _forecast_card(signal, digest=True, close_day=data_date)
                body_html.append(card_html)
                body_text.append(card_text)
            if shorts:
                steps = (_SELL_STEPS if planned else ()) + (("How much", _sizing_note(risk_level)),)
                body_html.append(_side_heading("How to place them"))
                body_html.extend(_step(when, what) for when, what in steps)
                body_text.append("HOW TO PLACE THEM\n" + "\n".join(f"{when}: {what}" for when, what in steps) + "\n")
        for side in sides:
            if side in listed:
                continue
            note = notes.get(side) or f"No {side} call passed its tested bar for this session."
            body_html.append(_side_heading(f"{'Sell' if side == 'sell' else 'Buy'} calls · none today"))
            body_html.append(_note_box(note))
            body_text.append(f"{side.upper()} CALLS: none today. {note}")
        if horizon != 1:
            line = f"No sell calls for {horizon}-day holds: a short can't be carried overnight in the cash market."
            body_html.append(_muted(line, "2px 0 4px"))
            body_text.append(line)

    score_html, score_text = _scorecard(record)
    total = sum(n for _, _, n in counts)
    parts = [f"{n} {_COUNT_WORD[h]} {side}{'' if n == 1 else 's'}" for h, side, n in counts]
    if total:
        subject = f"Bullseye calls for {pretty_date}: {', '.join(parts)}"
        title = f"{total} call{'' if total == 1 else 's'} for {pretty_date}"
        listed_text = ", ".join(parts)
        order = "an entry, a stop-loss, a target and an exit" if has_target else "an entry, a stop-loss and an exit"
        preheader = f"{listed_text[0].upper()}{listed_text[1:]}, each with {order}. Then how recent calls did."
    else:
        subject = f"Bullseye for {pretty_date}: no call passed the bar"
        title = f"No calls for {pretty_date}"
        preheader = "No call passed its tested bar for this session. Here's why, and how recent calls did."
    built = f" · built from the {_pretty(data_date)} close" if data_date else ""
    subtitle = f"{risk_level} risk{built}. Intraday, 3-day and 5-day calls below, then how recent calls did."
    html = theme.email_shell(
        preheader=preheader,
        eyebrow=f"Daily calls · {pretty_date}",
        title=title,
        subtitle=subtitle,
        body="".join(body_html) + score_html,
        footer=theme.footer_html(
            "Model-generated research, not investment advice. Bullseye is not registered with SEBI. "
            "Returns are not guaranteed, and past results don't predict future ones.",
            [("Every call so far", f"{theme.SITE_URL}/record"), ("Change this email", f"{theme.SITE_URL}/?alerts=1"), ("Unsubscribe", unsubscribe_url)],
        ),
    )
    text = (
        f"Bullseye calls for {pretty_date}\n{subtitle}\n"
        + "\n".join(body_text)
        + ("\n\n" + score_text if score_text else "\n")
        + "\nModel-generated research, not investment advice. Returns are not guaranteed.\n"
        + f"Unsubscribe: {unsubscribe_url}"
    )
    return subject, text, html
