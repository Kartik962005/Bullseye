# Bullseye

An AI stock-research app for the Indian market (NSE). It ranks a universe of
stocks each evening, emails the highest-conviction setups to opted-in users, and
answers plain-English questions about the market with real data rather than a
language model's recollection.

Three things it does:

| Feature | What it is |
| --- | --- |
| **Daily signals** | After the close, a model ranks 200 large shares and publishes up to three that are likely to trail the market in the next session, each with a price to sell at, a stop and a target. Every call is graded after costs and shown on the record page. Emailed to subscribers at a time they choose. |
| **Screener** | Plain English ("cheap profitable smallcaps with low debt") is translated to SQL by an LLM, validated, and executed against a precomputed snapshot of ~2,700 stocks. Raw SQL is also accepted. |
| **Ask AI** | A research chat that routes each question to a real handler — the test of a trading rule on one share or many, movers, a list of shares, one share's figures, a comparison of a few — and falls back to conversation when none apply. Numbers always come from the data and never from the language model. |

> **Not investment advice.** Bullseye is not a SEBI-registered advisor. The
> models are educational and backtests can be overfit. The measured edge is thin,
> and there are losing weeks: the record page shows how every call ended, the
> losing ones too.

---

## Architecture

```
Browser
  │
  ▼
Next.js 16 (Vercel) ── app/api/backend/[...path]  ← server-side proxy
  │                     (browser never calls the API host directly)
  ▼
FastAPI (Render) ──────┬── Supabase Postgres   (signals, users, prefs, outcomes)
                       ├── Supabase Storage    (per-ticker Parquet price history)
                       ├── Yahoo Finance / NSE (market data)
                       └── Groq / Gemini / OpenRouter / Cerebras (LLM chain)
```

**Price data is cached in four layers**, checked in order: process RAM (1h) →
Supabase Storage Parquet → Postgres `stock_prices` → Yahoo chart API → yfinance.
The cache must contain the most recent *completed trading session* or it
refetches; anything staler produced signals priced days out of date.

**Scheduling does not rely on a long-lived process.** Render's free tier sleeps,
which kills in-process loops, so Supabase Cron keeps the server awake and starts
the evening run from outside (see `database/supabase_cron.sql`).
`POST /api/v1/daily-updates/run-scheduled` is a single idempotent tick: it sends
due emails *and* records the previous day's outcomes, deduplicated per user per
day.

### Repository layout

```
backend/
  main.py                    FastAPI app — 61 routes, rate limits, CORS
  app/core/                  Supabase client
  app/services/
    daily_signal_engine/     the signal pipeline (see below)
    data_service.py          market data + the 4-layer price cache
    ask_ai_service.py        Ask AI intent router and handlers
    share_finder.py          which company a question means: codes, names, everyday names
    share_moves.py           "how did TCS do this year?", for one share or a few (spans.py: from which day)
    share_lookup.py          a price on a day, an indicator, what a purchase is worth now
    market_answer.py         opening hours, the market's day, the calls and their record
    rule_chat.py             which trading rule a chat is about, and what the last message changes
    rule_scan.py             one rule on many shares; scan_prices.py keeps the packed prices it reads
    rule_report.py           what the test of a rule showed, in exact sentences
    intelligent_screener_service.py   natural language → validated SQL
    strategy_engine.py       safe strategy DSL (Pydantic-validated)
    strategy_store.py        rules that people saved for an email
    listed_companies.py      the companies on the exchange today: new ones, and new codes of old ones
    alert_service.py         per-user price/indicator alerts
    daily_trade_service.py   orchestrates runs, emails, outcome tracking
  app/strategies/
    rule_reader.py           reads a trading rule out of a sentence
    rule_columns.py          the columns a rule can read, from a share's daily prices
    rule_test.py             follows a rule through past prices, as somebody could have traded it
    rule_words.py            a rule in plain words
    expression_guard.py      allowlist validator for LLM-authored expressions
  scripts/                   one-off jobs: snapshot build, ML training, backtests
  tests/                     unit tests (python -m unittest discover -s tests)

frontend/
  app/                       Next.js routes (/, /stock, /screens, /record, /ask-ai)
  components/                the parts of each page, and what they share
  lib/                       pure helpers — wording, prices, indicators, line drawing

database/                    Supabase schema; run these in the SQL editor
docs/                        design notes, deploy checklists, change history
```

### How a trading rule is tested

What a rule reads in a day's close is known only after the close, so the trade
happens at the next session's open. A condition known at the open (a gap, a
weekday) trades at that open. A stop that the share opens below is filled at the
open and not at the stop. Every trade pays 0.25% in costs (0.1% within a day),
the test covers five years, and the result stands next to simply holding the
share over the same days. A part of a rule that cannot be tested is refused by
name and never dropped in silence.

### The signal pipeline

After every trading day, `daily_trade_service.run_daily_prediction()` makes the
lists for the next session. The model lives in
`daily_signal_engine/forecast.py`; training and the live run build their inputs
with the same function, so the model sees exactly what it was tested on.

1. **Prices.** Daily bars of 200 large NSE shares up to the last completed
   session. Prices from before a demerger or a missed bonus issue are put on
   today's scale first. If too few shares have a closing price, nothing is made
   and it is tried again later.
2. **Inputs.** Trend, momentum, volatility, volume, distance from the 52-week high
   and low, and strength against the sector and the market, plus same-day ranks.
   The intraday model also reads 31 habits of each share: how it usually moves
   overnight and between the open and the close.
3. **Model.** Gradient-boosted trees, one set for each of 1, 3 and 5 sessions.
   They give the chance of beating the average share, because whether the whole
   market rises could not be forecast, and a likely range. The intraday model is
   averaged over five seeds.
4. **What is published.** Only a kind of call that held up on data it was not
   chosen on. Today that is intraday sells: up to three a day, two per sector, and
   none whose score is so close to the middle that such calls had no edge in
   testing. The other kinds are paused, and the reason is shown. A kind whose
   latest 120 sessions fall below the bar is paused as well.
5. **The plan.** Three prices, all sized to the share's usual day: how far apart its
   lowest and highest price are likely to be, from its own ranges over the last 1,
   5, 20, 60 and 250 sessions. The lowest price to sell at stands 0.3 of that range
   below the close, and a share that opens under it is skipped. The stop stands 0.7
   above the opening price and the target 0.5 below it. Half of the trade is bought
   back at the target, the rest before the close.
6. **Grading.** The next evening every call is marked against the real session,
   after costs. On a day that touched both the stop and the target, 15-minute prices
   tell which came first; where they can't, the stop counts. The results go to the
   record page and into the 120-session check.

All figures come from walk-forward tests: each period is predicted by a model
trained only on the time before it. They are stored with the models in
`daily_signal_engine/artifacts/`. The other modules in that folder belong to the
older rule-based engine; the read of a single share still uses some of them.

---

## Running it locally

**Prerequisites:** Node 20.9+ (22 or 24 recommended), Python 3.12, a Supabase
project, and at least one LLM API key.

### 1. Database

Open the Supabase SQL editor and run the files in `database/`. Order does not
matter — they only depend on `auth.users`:

| File | Creates |
| --- | --- |
| `daily_signal_notifications.sql` | prefs, model runs, signals, outcomes, email + audit logs |
| `supabase_stock_snapshot.sql` | `stock_snapshot` — the screener's data source |
| `supabase_alerts.sql` | user alerts and alert events |
| `supabase_ask_ai.sql` | Ask AI conversation history |
| `supabase_strategy_alerts.sql` | saved strategies and their signals |
| `daily_trade_updates.sql` | daily update subscriptions and reports |

Also create a **private Storage bucket named `stock-prices`** — cached price
history is written there as one Parquet file per ticker.

### 2. Environment

Copy `.env.example` into two real files and fill them in:

```bash
cp .env.example backend/.env        # keep everything except the NEXT_PUBLIC_ block
cp .env.example frontend/.env.local # keep only the NEXT_PUBLIC_ block
```

Both are gitignored. The minimum to boot is `SUPABASE_URL`,
`SUPABASE_SERVICE_ROLE_KEY`, and one LLM key.

### 3. Backend

Create the virtualenv **outside `backend/`** — `nltk` ≥ 3.10 refuses to import
any package that resolves under the current working directory, and uvicorn runs
from `backend/`, so a venv at `backend/.venv` breaks `textblob` at import time.

```bash
python -m venv .venv
.venv/Scripts/activate          # Windows;  source .venv/bin/activate on macOS/Linux
pip install -r backend/requirements.txt
cd backend && python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### 4. Frontend

```bash
cd frontend && npm install && npm run dev
```

Open <http://localhost:3000>.

### 5. Check it works

```bash
curl http://127.0.0.1:8000/health
```

`/api/v1/signals/today` returns the newest stored list and computes nothing. While
the backend is awake it makes the next session's lists itself after the close,
which takes a minute or two.

---

## Populating data

An empty database gives an empty screener. In order:

```bash
cd backend
python scripts/build_snapshot.py    # builds stock_snapshot (~2,700 stocks)
python scripts/ingest_history.py    # backfills price history into Storage
```

The trained models are committed in
`backend/app/services/daily_signal_engine/artifacts/`, so retraining is optional.
To retrain, in this order:

```bash
python scripts/build_forecast_universe.py        # prices of the 200 shares
python scripts/train_forecast.py                 # walk-forward test, then the final fit
python scripts/calibrate_ranges.py               # corrects the likely range
python scripts/calibrate_publishing.py --write   # decides what may be published
```

## Tests

```bash
cd backend && python -m unittest discover -s tests -v
```

## Scheduled jobs

Supabase Cron is the main scheduler. `database/supabase_cron.sql` sets it up; the
steps are at the top of that file.

| Supabase job | Schedule (IST) | Purpose |
| --- | --- | --- |
| `bullseye-keep-awake` | every 10 min, 06:30–01:20 | stop the free-tier host sleeping |
| `bullseye-daily-tick` | every 10 min, 15:35–23:25, weekdays | grade the day, build the next calls, send due emails |

The tick also puts the day's closing prices of every NSE share in
`stock_snapshot`, from 16:10 (`backend/app/services/closing_prices.py`).

GitHub Actions (`.github/workflows/`) builds the full snapshot and backs up the rest.
Its scheduled runs start hours late or not at all, so nothing should depend on
their timing.

| Workflow | Schedule | Purpose |
| --- | --- | --- |
| `daily-snapshot.yml` | three starts on weekdays, the first late enough does the work | rebuild `stock_snapshot` from full histories, refresh every company's figures, then run saved strategy alerts |
| `daily-alert-emails.yml` | every 15 min after close, weekdays | backup for `bullseye-daily-tick` |
| `keep-alive.yml` | every 10 min | backup for `bullseye-keep-awake` |

The evening calls send `ALERT_ADMIN_KEY`, which must match the backend's env var
exactly. A mismatch is the usual reason emails silently stop.

`python scripts/build_snapshot.py --dry-run` says whether the snapshot is up to
date; `--force` rebuilds it anyway. It never replaces newer closes with older
ones, nor a company's figures with nothing when Yahoo refuses to answer.

The list of companies in `frontend/app/stocks.ts` ages, because companies list,
rename themselves and leave every week. Each run therefore reads Yahoo's complete
list of NSE shares and gives every company in it a row, also one that got a new
code. A code that has stopped trading keeps its last row for a while and then
drops off the site. In `stocks.ts`, `was` names a company's old code: links to it
are forwarded.

## Deploying

Frontend on Vercel, backend on Render, both from `main`. Set the backend env
vars on the host (never commit them), and remember `ALERT_ADMIN_KEY` lives in
four places: backend env, host env, GitHub secrets, and the Supabase Vault (as
`bullseye_admin_key`).

`docs/FIXES_AND_DEPLOY.md` has the full checklist.

## Security notes

- The **service-role key bypasses row-level security** — backend only, never in
  any `NEXT_PUBLIC_*` variable.
- Screener SQL, whether written by the LLM or a user, is parsed by `sqlglot`,
  restricted to a single read-only `SELECT` over `stock_snapshot`, then run in an
  in-memory executor. It cannot reach the real database.
- Strategy expressions written by the LLM are validated against an AST allowlist
  (`app/strategies/expression_guard.py`) before evaluation. Without it, a prompt
  injection could reach `pandas.read_pickle` and execute arbitrary code.
- Admin and cron endpoints require the `x-alert-admin-key` header; user endpoints
  require a Supabase bearer token.

## Licence

No licence file yet — all rights reserved by default. Add one before inviting
contributions.
