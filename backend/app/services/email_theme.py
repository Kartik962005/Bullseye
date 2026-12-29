"""Shared look for Bullseye emails and the unsubscribe page.

The colours are the site's (frontend/app/globals.css). Emails use a light,
minimal layout (dark emails render badly in many mail apps): near-black text,
one deep blue, tables for layout and inline styles only, since that is all
Gmail and Outlook reliably support. The logo is drawn with two styled circles
because mail clients don't render SVG.
"""

from __future__ import annotations

import os
from html import escape

SITE_URL = os.getenv("PUBLIC_SITE_URL", "https://www.bullseye.help").rstrip("/")

INK = "#0d1322"
MUTED = "#535c6d"
FAINT = "#697283"
LINE = "#e1e5eb"
WASH = "#f3f5f8"
ACCENT = "#17388c"
UP = ("#0a7549", "#e7f5ee")
DOWN = ("#bd2439", "#fcebee")
# Double quotes only: these go inside single-quoted style attributes.
FONT = '-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Helvetica,Arial,sans-serif'


def logo_html() -> str:
    """Ring with an off-centre dot, plus the wordmark."""
    mark = (
        "<span style='display:inline-block;vertical-align:middle;width:16px;height:16px;"
        f"border:3.5px solid {INK};border-radius:50%;line-height:0;text-align:left'>"
        f"<span style='display:inline-block;width:7px;height:7px;margin:2px 0 0 7px;border-radius:50%;background:{INK}'></span>"
        "</span>"
    )
    word = (
        f"<span style='display:inline-block;vertical-align:middle;margin-left:9px;font-family:{FONT};"
        f"font-size:19px;font-weight:700;letter-spacing:-0.4px;color:{INK}'>Bullseye</span>"
    )
    return f"<a href='{SITE_URL}' style='text-decoration:none'>{mark}{word}</a>"


def pill(text: str, tone: str = "neutral") -> str:
    fg, bg = {"up": UP, "down": DOWN}.get(tone, (MUTED, WASH))
    return (
        f"<span style='display:inline-block;padding:3px 10px;border-radius:999px;background:{bg};"
        f"color:{fg};font-family:{FONT};font-size:12px;font-weight:600;white-space:nowrap'>{escape(text)}</span>"
    )


def metric_grid(items: list[tuple[str, str]]) -> str:
    """Label/value pairs, two per row so it fits a phone without reflowing."""
    rows = []
    for i in range(0, len(items), 2):
        cells = []
        for label, value in items[i:i + 2]:
            cells.append(
                "<td style='width:50%;padding:0 10px 12px 0;vertical-align:top'>"
                f"<div style='font-family:{FONT};font-size:11px;letter-spacing:0.4px;text-transform:uppercase;color:{FAINT}'>{escape(label)}</div>"
                f"<div style='font-family:{FONT};font-size:15px;line-height:1.4;color:{INK};margin-top:3px'>{escape(value)}</div>"
                "</td>"
            )
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table role='presentation' width='100%' style='border-collapse:collapse'>{''.join(rows)}</table>"


def email_shell(*, preheader: str, eyebrow: str, title: str, subtitle: str, body: str, footer: str) -> str:
    return (
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<meta name='color-scheme' content='light'><meta name='supported-color-schemes' content='light'></head>"
        f"<body style='margin:0;padding:0;background:{WASH}'>"
        # Inbox preview text, hidden in the body.
        f"<div style='display:none;max-height:0;overflow:hidden;opacity:0'>{escape(preheader)}</div>"
        f"<table role='presentation' width='100%' style='border-collapse:collapse;background:{WASH}'><tr><td align='center' style='padding:24px 12px'>"
        "<table role='presentation' width='100%' style='max-width:600px;border-collapse:separate;background:#ffffff;"
        f"border:1px solid {LINE};border-radius:20px'>"
        f"<tr><td style='padding:24px 26px 6px'>{logo_html()}</td></tr>"
        "<tr><td style='padding:18px 26px 6px'>"
        f"<div style='font-family:{FONT};font-size:12px;letter-spacing:0.6px;text-transform:uppercase;color:{ACCENT};font-weight:600'>{escape(eyebrow)}</div>"
        f"<h1 style='margin:8px 0 0;font-family:{FONT};font-size:26px;line-height:1.25;letter-spacing:-0.5px;color:{INK}'>{escape(title)}</h1>"
        f"<p style='margin:8px 0 0;font-family:{FONT};font-size:14px;line-height:1.6;color:{MUTED}'>{escape(subtitle)}</p>"
        "</td></tr>"
        f"<tr><td style='padding:18px 26px 8px'>{body}</td></tr>"
        f"<tr><td style='padding:6px 26px 26px;border-top:1px solid {LINE}'>{footer}</td></tr>"
        "</table>"
        f"<p style='margin:16px 0 0;font-family:{FONT};font-size:11px;color:{FAINT}'>Bullseye · AI-assisted research for Indian equities</p>"
        "</td></tr></table></body></html>"
    )


def footer_html(note: str, links: list[tuple[str, str]]) -> str:
    link_html = " &nbsp;·&nbsp; ".join(
        f"<a href='{escape(url)}' style='color:{MUTED};text-decoration:underline'>{escape(label)}</a>" for label, url in links
    )
    return (
        f"<p style='margin:16px 0 10px;font-family:{FONT};font-size:12px;line-height:1.6;color:{FAINT}'>{escape(note)}</p>"
        f"<p style='margin:0;font-family:{FONT};font-size:12px;line-height:1.6'>{link_html}</p>"
    )


def status_page_html(*, title: str, body: str, ok: bool = True) -> str:
    """Branded standalone page (unsubscribe confirmation), in the site's look."""
    mark = ACCENT if ok else DOWN[0]
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)} · Bullseye</title>"
        "<style>"
        f"body{{margin:0;min-height:100vh;display:grid;align-items:center;background:#fff;color:{INK};"
        "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Inter,Helvetica,Arial,sans-serif;padding:24px;box-sizing:border-box}"
        "main{width:100%;max-width:520px;margin:0 auto}"
        "h1{margin:26px 0 12px;font-size:38px;line-height:1.08;letter-spacing:-1.2px;font-weight:400}"
        f"p{{margin:0;font-size:17px;line-height:1.55;color:{MUTED}}}"
        ".go{display:flex;flex-wrap:wrap;align-items:center;gap:8px 24px;margin:30px 0 44px}"
        f"a{{color:{INK};font-size:17px;padding:12px 0;text-underline-offset:.28em}}"
        f"a.btn{{padding:15px 24px;border-radius:10px;background:{INK};color:#fff;font-weight:600;text-decoration:none}}"
        "small{font-size:14px;color:" + MUTED + "}"
        "</style></head><body><main>"
        "<svg width='44' height='44' viewBox='0 0 32 32' fill='none' aria-hidden='true'>"
        f"<circle cx='16' cy='16' r='12' stroke='{mark}' stroke-width='3.6'/><circle cx='18.6' cy='13.4' r='4.2' fill='{mark}'/></svg>"
        f"<h1>{escape(title)}</h1><p>{escape(body)}</p>"
        f"<div class='go'><a class='btn' href='{SITE_URL}'>Back to Bullseye</a><a href='{SITE_URL}/?alerts=1'>Your evening email</a></div>"
        "<small>Research, not investment advice. Bullseye is not SEBI-registered.</small>"
        "</main></body></html>"
    )
