"""Check the rules people saved, once stock_snapshot is refreshed, and mail what fits.

This script is intended for GitHub Actions, not Render. It reads enabled
strategies and today's stock_snapshot rows from Supabase, writes deduped
strategy_signals, and sends capped educational emails.

The job can run several times a day. user_strategies.last_run_date holds the
last session a strategy was done for, so nobody gets the same email twice.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import textwrap
from datetime import date, datetime, time, timezone
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote

from dotenv import load_dotenv
from supabase import create_client

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services import email_theme as theme  # noqa: E402
from app.services.alert_service import _send_email  # noqa: E402
from app.services.daily_signal_engine.email_generation import order_price  # noqa: E402
from app.services.daily_signal_engine.market_calendar import IST, last_closed_session, next_trading_day  # noqa: E402
from app.services.stock_snapshot_service import FULL_SESSION_SHARE, has_close_of  # noqa: E402
from app.services.strategy_engine import DISCLAIMER, entry_plan, evaluate_snapshot_row, strategy_in_words, today_signal_date  # noqa: E402

load_dotenv()

MAX_TRIGGERS = int(os.getenv("STRATEGY_ALERT_MAX_TRIGGERS", "15"))
MARKET_OPENS = time(9, 15)


def _connect():
    url = os.getenv("SUPABASE_URL") or os.getenv("NEXT_PUBLIC_SUPABASE_URL")
    key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        sys.exit("Need SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY for strategy alerts.")
    return create_client(url, key)


def _safe_num(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except Exception:
        return None


def _load_all(sb, table: str, select: str = "*") -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    start = 0
    page_size = 1000
    while True:
        response = sb.table(table).select(select).range(start, start + page_size - 1).execute()
        page = getattr(response, "data", None) or []
        rows.extend(page)
        if len(page) < page_size:
            break
        start += page_size
    return rows


def _trigger_score(row: dict[str, Any]) -> float:
    cap = _safe_num(row.get("market_cap_cr")) or 0
    gap = abs(_safe_num(row.get("gap_pct")) or 0)
    vol = _safe_num(row.get("vol_ratio")) or 0
    return round(min(cap / 10000, 80) + min(gap * 4, 20) + min(vol * 5, 20), 4)


def _preference_by_user(sb) -> dict[str, dict[str, Any]]:
    return {str(row.get("user_id")): row for row in _load_all(sb, "notification_preferences")}


def _rule_email(strategy: dict[str, Any], signals: list[dict[str, Any]], names: dict[str, str], found: int, session: date) -> tuple[str, str, str]:
    """Subject, text and HTML of the email for one saved rule, in the look of the daily calls."""
    many = f"{found} share{'' if found == 1 else 's'} fit{'s' if found == 1 else ''} your rule"
    name = " ".join(str(strategy.get("name") or "").split())
    try:
        rule = strategy_in_words(strategy.get("strategy_json") or {})
    except Exception:
        rule = name
    plans = [signal.get("entry_plan") or {} for signal in signals]
    # A stop or a target is named only when the rule has one.
    parts = [(label, key) for label, key in (("Close", "entry"), ("Stop", "stop"), ("Target", "target")) if any(plan.get(key) for plan in plans)]
    closes = f"These are the closing prices of {session:%a %d %b}, for the next morning's open."
    if len(parts) > 1:
        closes += " A stop or a target counts from the price you get, so work it out again from there."
    shown = "" if found <= len(signals) else f"The {len(signals)} largest companies among them are listed."

    def price(plan: dict[str, Any], key: str) -> str:
        value = _safe_num(plan.get(key))
        return "-" if value is None else f"\u20b9{value if key == 'entry' else order_price(value):,.2f}"

    rows, lines = [], []
    for signal, plan in zip(signals, plans):
        ticker, symbol = str(signal.get("ticker") or ""), str(signal.get("symbol") or signal.get("ticker") or "")
        share = names.get(ticker) or symbol
        # The prices stand under the name: beside it, four columns are wider than a phone.
        rows.append(
            f"<tr><td style='padding:12px 0;border-top:1px solid {theme.LINE};font-family:{theme.FONT};font-size:14px;line-height:1.6;color:{theme.MUTED}'>"
            f"<a href='{theme.SITE_URL}/stock/{quote(ticker)}' style='font-size:16px;font-weight:600;color:{theme.INK};text-decoration:underline'>{escape(share)}</a><br>"
            + " ".join(f"<span style='display:inline-block;margin-right:14px;white-space:nowrap'>{label} <span style='color:{theme.INK}'>{price(plan, key)}</span></span>" for label, key in parts)
            + "</td></tr>"
        )
        lines.append(f"{share} ({symbol}): " + ", ".join(f"{label.lower()} {price(plan, key)}" for label, key in parts))
    note = f"margin:0 0 16px;font-family:{theme.FONT};font-size:14px;line-height:1.6;color:{theme.MUTED}"
    guide = " ".join(part for part in (closes, shown) if part)
    body = f"<p style='{note}'>{escape(guide)}</p><table role='presentation' width='100%' style='border-collapse:collapse'>{''.join(rows)}</table>"
    html = theme.email_shell(
        preheader=", ".join(names.get(str(signal.get("ticker"))) or str(signal.get("symbol")) for signal in signals[:4]) + (" and more" if found > 4 else ""),
        eyebrow=f"Your rule \u00b7 {next_trading_day(session):%a %d %b}",
        title=many,
        subtitle=rule,
        body=body,
        footer=theme.footer_html(DISCLAIMER, [("Remove this rule or turn emails off", f"{theme.SITE_URL}/?alerts=1")]),
    )
    text = "\n".join([many, rule, "", guide, "", *lines, "", DISCLAIMER, f"Remove this rule or turn emails off: {theme.SITE_URL}/?alerts=1"])
    # The rule's own name tells two rules of one evening apart.
    short = textwrap.shorten(name, 72, placeholder="\u2026")
    return f"{many}: {short}" if short else f"{many} on {session:%a %d %b}", text, html


def _save_signals(sb, strategy: dict[str, Any], rows: list[dict[str, Any]], *, dry_run: bool) -> list[dict[str, Any]]:
    signals = []
    for row in rows:
        payload = {
            "strategy_id": strategy["id"],
            "user_id": strategy["user_id"],
            "ticker": row.get("ticker"),
            "symbol": row.get("symbol"),
            "signal_date": today_signal_date(row),
            "entry_plan": entry_plan(row, strategy.get("strategy_json") or {}),
            "score": _trigger_score(row),
            "outcome": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        if not dry_run:
            try:
                sb.table("strategy_signals").upsert(payload, on_conflict="strategy_id,ticker,signal_date").execute()
            except Exception as exc:
                # The code only: the full error holds the row with the user's id, and this log is public.
                print(f"[StrategyAlerts] signal write failed for {row.get('ticker')}: {getattr(exc, 'code', None) or type(exc).__name__}")
                continue
        signals.append(payload)
    return signals


def _email_signals(strategy: dict[str, Any], signals: list[dict[str, Any]], names: dict[str, str], found: int, email: str, session: date) -> bool:
    """True once the email is out."""
    if not os.getenv("RESEND_API_KEY"):
        print("[StrategyAlerts] RESEND_API_KEY is not set: no email sent")
        return False
    subject, text, html = _rule_email(strategy, signals, names, found, session)
    result = _send_email(email, subject, text, html=html, idempotency_key=f"strategy-{strategy['id']}-{session}")
    if result.get("status") != "sent":
        print("[StrategyAlerts] an email was not sent; the next run tries again (Resend's own log says why)")
    return result.get("status") == "sent"


def run(*, dry_run: bool = False, max_triggers: int = MAX_TRIGGERS, now: datetime | None = None) -> dict[str, Any]:
    sb = _connect()
    now = now or datetime.now(IST)
    session = last_closed_session(now)
    result = {"session": session.isoformat(), "strategies": 0, "due": 0, "signals": 0, "emails": 0, "dry_run": dry_run}
    if now >= datetime.combine(next_trading_day(session), MARKET_OPENS, IST):
        print(f"[StrategyAlerts] too late for the signals of {session}: they were for this morning's open")
        return result
    try:
        response = sb.table("user_strategies").select("*").eq("enabled", True).execute()
        strategies = getattr(response, "data", None) or []
        preferences = _preference_by_user(sb)
    except Exception as exc:
        print(f"[StrategyAlerts] strategies or preferences unavailable: {exc}")
        return {**result, "error": str(exc)}

    # Each strategy is done once per session, however often the job runs.
    due = [strategy for strategy in strategies if str(strategy.get("last_run_date") or "") < session.isoformat()]
    result.update(strategies=len(strategies), due=len(due))
    if not due:
        print(f"[StrategyAlerts] nothing to do for the session of {session}")
        return result

    # Yesterday's prices would give yesterday's signals, sent as new ones.
    snapshots = _load_all(sb, "stock_snapshot")
    current = [row for row in snapshots if has_close_of(row, session)]
    if not current or len(current) < FULL_SESSION_SHARE * len(snapshots):
        print(f"[StrategyAlerts] the table has the closes of {session} for {len(current)} of {len(snapshots)} shares: nothing sent")
        return result

    for strategy in due:
        strategy_json = strategy.get("strategy_json") or {}
        candidates = []
        for row in current:
            try:
                if evaluate_snapshot_row(row, strategy_json):
                    candidates.append(row)
            except Exception:
                continue
        candidates.sort(key=lambda row: _safe_num(row.get("market_cap_cr")) or 0, reverse=True)
        signals = _save_signals(sb, strategy, candidates[:max(1, max_triggers)], dry_run=dry_run)
        result["signals"] += len(signals)

        preference = preferences.get(str(strategy["user_id"])) or {}
        email = preference.get("email") if preference.get("daily_stock_email_enabled") else None
        if dry_run:
            if signals and email:
                print(f"[StrategyAlerts] would send one email with {len(signals)} signals")
            continue
        if signals and email:
            names = {str(row.get("ticker")): str(row.get("name") or row.get("symbol")) for row in candidates}
            if not _email_signals(strategy, signals, names, len(candidates), email, session):
                continue  # still due
            result["emails"] += 1
        try:
            sb.table("user_strategies").update({"last_run_date": session.isoformat()}).eq("id", strategy["id"]).execute()
        except Exception as exc:
            print(f"[StrategyAlerts] last_run_date update failed: {exc}")

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run AI strategy alert detection and emails.")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--max-triggers", type=int, default=MAX_TRIGGERS)
    args = parser.parse_args()
    # Anyone can read this log on GitHub, and the sender's messages name the address.
    logging.getLogger("app.services.alert_service").setLevel(logging.CRITICAL + 1)
    print(run(dry_run=args.dry_run, max_triggers=args.max_triggers))


if __name__ == "__main__":
    main()
