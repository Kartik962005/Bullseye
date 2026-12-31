"""Decide which forecasts are strong enough to publish, out of sample.

A forecast with a 51% chance is barely better than a coin toss, and a list of
those reads as wrong most days. This script finds, for each horizon and side,
the confidence a call needs before it is published:

  1. takes every out-of-sample prediction train_forecast.py kept, or walks
     forward exactly as it does (same models, same seeds);
  2. on the first half, picks the loosest cut-off whose calls both moved the
     way they were called and beat (or lagged) the market at least
     TARGET_RATE of the time;
  3. checks that cut-off on the second half, untouched. Only a cut-off that
     holds there is published; the second-half numbers are what the app quotes;
  4. keeps the last RECENT_SESSIONS sessions of the test day by day. The app
     rolls that window forward with live results and pauses a side whose recent
     record slips below the bar, even if it held up over the whole test;
  5. measures the intraday sell plan the app prints (skip a stock that opened
     well below its previous close, a stop-loss and a target sized to the range
     it usually trades in a day, half bought back at the target and the rest at
     the close) on the second half's published calls, against each traded day's
     high and low, after realistic retail costs.

    cd backend
    python scripts/calibrate_publishing.py                  # report only
    python scripts/calibrate_publishing.py --write          # also save the rule into the artifacts
    python scripts/calibrate_publishing.py --write --h 1    # one horizon only
"""
from __future__ import annotations

import json
import os
import sys
import time

import joblib
import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND = os.path.dirname(_HERE)
sys.path.insert(0, _BACKEND)
sys.path.insert(0, _HERE)

from train_forecast import (  # noqa: E402
    COST,
    FRAMES_CACHE,
    INITIAL_DAYS,
    STEP_DAYS,
    chosen_horizons,
    fit_classifiers,
    list_stats,
    oos_cache,
)

from app.services.daily_signal_engine.forecast import HORIZONS, day_range, forecast_frame  # noqa: E402

ARTIFACT_DIR = os.path.join(_BACKEND, "app", "services", "daily_signal_engine", "artifacts")
TARGET_RATE = 0.56        # first half: both rates at least this
CONFIRM_RATE = 0.55       # second half: both rates at least this, or the side is not published
CONFIRM_T = 2.0           # and the daily edge must be clear of noise
MIN_CALLS = 250           # too few calls on either half and the rate means little
RECENT_SESSIONS = 120     # the latest stretch of the test, kept day by day (matches the app)
# Calls a day per horizon. Intraday sells: the 3 strongest. On the walk-forward
# predictions (Dec 2026) the top 3 fell 61% of the time against 59.5% for the top
# 5, and made +0.33% a trade after costs against +0.25%, on both halves and in
# every year from 2020 to 2026. The 3- and 5-session buys stay at 5.
MAX_PER_DAY = {1: 3, 3: 5, 5: 5}
SECTOR_CAP = 2
BUY_CUTS = [0.50, 0.52, 0.53, 0.54, 0.55, 0.56, 0.57, 0.58, 0.60, 0.62, 0.65]
SELL_CUTS = [0.46, 0.45, 0.44, 0.43, 0.42, 0.41, 0.40, 0.38, 0.36, 0.34]
# The three strongest of a day are not always strong. Those with a raw score above
# this had no edge of their own (31 Dec 2026): chosen on the older half, where they
# fell 49% of the time against 54% for any share, and seen again on the newer one,
# where they fell 56% and lost money after costs. Without them the list falls more
# often and earns more on both halves; a day in 35 has no call. It counts from the
# first list that had not been mailed when it was found.
SELL_SCORE_CUT = 0.40
SELL_SCORE_CUT_FROM = "2027-01-04"
# The intraday sell plan. Sells that opened more than 1% down lost money (Nov 2026).
# The stop and the target are parts of the range the stock usually trades in a day
# (forecast.day_range). Until 31 Dec 2026 both stood 1.5 deviations of the last 20
# closing moves away, so one wild day pushed them out of reach for a month: the
# target was hit on 12% of trades and read like a forecast. Chosen on Nov 2020 to
# Nov 2023, then looked at once on the three years after (31 Dec 2026):
#   the old levels                          +0.26% a trade, target reached 12%
#   stop 0.7, no target, out at the close   +0.28%
#   stop 0.7, all of it out at 0.7          +0.17%
#   stop 0.7, half out at 0.5               +0.18%, target reached 45%
# Leaving at the close earned the most. Half at a near target costs about 0.1 points
# a trade by daily prices and 0.06 by hourly ones, and is what the app prints because
# readers want a price their broker can close at. A wider stop earned no more and made
# the worst days worse.
PLAN_STOP_RANGE = 0.7    # stop-loss above the entry: this part of the usual day range
PLAN_TARGET_RANGE = 0.5  # target below the entry: this part of it
PLAN_TARGET_SHARE = 0.5  # how much of the trade is bought back at the target
# Skip a sell that opens this part of the range below the previous close. It stands
# above the target for every share; a fixed 1%, which tested the same, did not.
PLAN_SKIP_RANGE = 0.3
PLAN_COST = 0.0015       # retail intraday round trip: brokerage, STT, charges, slippage
PLAN_RECENT_SESSIONS = 125  # about six months, quoted beside the full test


def oos_predictions(data: pd.DataFrame, h: int, chosen: str) -> pd.DataFrame:
    """The classifier's walk-forward predictions, as in train_forecast.walk_forward."""
    dates = sorted(data["date"].unique())
    pieces = []
    start = INITIAL_DAYS
    while start < len(dates):
        t0 = time.time()
        test_dates = set(dates[start:start + STEP_DAYS])
        train = data[data["date"] <= dates[max(0, start - h - 1)]]
        test = data[data["date"].isin(test_dates)]
        model = fit_classifiers(train, h, [chosen])[chosen]
        pieces.append(pd.DataFrame({
            "date": test["date"].to_numpy(), "ticker": test["ticker"].to_numpy(), "sector": test["sector"].to_numpy(),
            "p": model.predict_proba(test)[:, 1], "s": model.score(test),
            f"fwd_{h}": test[f"fwd_{h}"].to_numpy(), f"excess_{h}": test[f"excess_{h}"].to_numpy(),
        }))
        print(f"  {h}d fold {min(test_dates)}..{max(test_dates)} ({time.time() - t0:.0f}s)", flush=True)
        start += STEP_DAYS
    return pd.concat(pieces, ignore_index=True)


def picks(frame: pd.DataFrame, side: str, cut: float, per_day: int) -> pd.DataFrame:
    """What would have been published: past the cut-off, strongest first, capped per sector and per day."""
    buy = side == "buy"
    passing = frame[frame["p"] >= cut] if buy else frame[(frame["p"] <= cut) & (frame["s"] <= SELL_SCORE_CUT)]
    ordered = passing.sort_values(["date", "p", "s"], ascending=[True, not buy, not buy])
    ordered = ordered[ordered.groupby(["date", "sector"]).cumcount() < SECTOR_CAP]
    return ordered.groupby("date").head(per_day)


def stats(chosen: pd.DataFrame, frame: pd.DataFrame, h: int, side: str) -> dict:
    sign = 1 if side == "buy" else -1
    days = int(frame["date"].nunique())
    out = {"calls": int(len(chosen)), "days": days}
    if chosen.empty:
        return out
    daily = sign * chosen.groupby("date")[f"excess_{h}"].mean()
    # Overlapping multi-session windows: divide by sqrt(h) so the t-stat is not flattered.
    t = float(daily.mean() / (daily.std(ddof=1) / np.sqrt(len(daily))) / np.sqrt(h)) if len(daily) > 2 else 0.0
    return {
        **out,
        "days_with_calls": round(chosen["date"].nunique() / days, 4),
        "calls_per_day": round(len(chosen) / days, 2),
        # Moved the way it was called: rose after a buy, fell after a sell.
        "right_rate": round(float((sign * chosen[f"fwd_{h}"] > 0).mean()), 4),
        # Beat the average Nifty 200 stock (buy) or lagged it (sell).
        "market_rate": round(float((sign * chosen[f"excess_{h}"] > 0).mean()), 4),
        "avg_move": round(float((sign * chosen[f"fwd_{h}"]).mean()), 5),
        "avg_after_cost": round(float((sign * chosen[f"fwd_{h}"]).mean() - COST[h]), 5),
        "t_stat": round(t, 2),
    }


def recent(frame: pd.DataFrame, h: int, side: str, cut: float) -> dict:
    """The cut-off's calls over the last RECENT_SESSIONS sessions of the test, with a
    row per session: [date, calls, moved as called, beat (buy) or lagged (sell) the market]."""
    days = sorted(frame["date"].unique())[-RECENT_SESSIONS:]
    window = frame[frame["date"].isin(days)]
    chosen = picks(window, side, cut, MAX_PER_DAY[h])
    sign = 1 if side == "buy" else -1
    daily = (
        chosen.assign(moved=sign * chosen[f"fwd_{h}"] > 0, market=sign * chosen[f"excess_{h}"] > 0)
        .groupby("date").agg(calls=("moved", "size"), moved=("moved", "sum"), market=("market", "sum"))
        .reindex(days, fill_value=0)
    )
    return {
        **stats(chosen, window, h, side),
        "first_day": str(days[0]),
        "last_day": str(days[-1]),
        "daily": [[str(day), int(row.calls), int(row.moved), int(row.market)] for day, row in daily.iterrows()],
    }


def trade_plan(chosen: pd.DataFrame, price_frames: dict[str, pd.DataFrame]) -> dict | None:
    """The intraday sell plan the app prints, measured on these (published) calls.

    Every distance is a part of the range the share usually trades in a day: sell
    at the open unless it opened more than PLAN_SKIP_RANGE of it below the previous
    close; stop PLAN_STOP_RANGE of it above the open; buy back PLAN_TARGET_SHARE of
    the trade PLAN_TARGET_RANGE of it below the open, and the rest at the close.
    Daily bars do not show whether the high came before the low, so a day that
    touched the stop counts as stopped, even if it also reached the target.
    """
    rows = []
    for ticker, group in chosen.groupby("ticker"):
        frame = price_frames.get(ticker)
        if frame is None:
            continue
        f = frame.assign(day=pd.to_datetime(frame["date"]).dt.strftime("%Y-%m-%d")).drop_duplicates("day").reset_index(drop=True)
        position = {day: i for i, day in enumerate(f["day"])}
        usual = day_range(f["high"], f["low"])
        for day in group["date"]:
            i = position.get(str(day)[:10])
            if i is None or i + 1 >= len(f) or not usual.iat[i] > 0:
                continue
            o, high, low, close = (float(f.at[i + 1, k]) for k in ("open", "high", "low", "close"))
            if min(o, high, low, close) <= 0:
                continue
            rows.append((o / float(f.at[i, "close"]) - 1, 1 - close / o, high / o - 1, 1 - low / o,
                         float(usual.iat[i]), str(day)[:10]))
    if len(rows) < MIN_CALLS:
        return None
    gap, short, adverse, favourable, usual, days = (np.array(column) for column in zip(*rows))
    keep = gap > -PLAN_SKIP_RANGE * usual
    stop = PLAN_STOP_RANGE * usual[keep]
    target = PLAN_TARGET_RANGE * usual[keep]
    stopped = adverse[keep] >= stop
    reached = ~stopped & (favourable[keep] >= target)
    in_part = PLAN_TARGET_SHARE * target + (1 - PLAN_TARGET_SHARE) * short[keep]
    net = np.where(stopped, -stop, np.where(reached, in_part, short[keep])) - PLAN_COST
    without_target = np.where(stopped, -stop, short[keep]) - PLAN_COST
    # Taking every call of a day with the same money in each: all are shorts on
    # the same day, so they win and lose together.
    by_day = pd.Series(net).groupby(days[keep]).mean().sort_index()
    losing = (by_day < 0).astype(int)
    streak = int(losing.groupby((losing != losing.shift()).cumsum()).sum().max()) if len(losing) else 0
    curve = by_day.cumsum()
    recent_days = set(sorted(by_day.index)[-PLAN_RECENT_SESSIONS:])
    recent = np.isin(days[keep], list(recent_days))
    return {
        "stop_range": PLAN_STOP_RANGE,
        "target_range": PLAN_TARGET_RANGE,
        "target_share": PLAN_TARGET_SHARE,
        # Where the middle one of these calls closed below its open, in day ranges.
        "usual_close": round(float(np.median(short[keep] / usual[keep])), 2),
        "skip_range": PLAN_SKIP_RANGE,
        "cost": PLAN_COST,
        "first_day": str(min(days)),
        "last_day": str(max(days)),
        "calls": int(keep.sum()),
        "skipped": int((~keep).sum()),
        "skipped_avg_after_cost": round(float(short[~keep].mean() - PLAN_COST), 5),
        "moved_rate": round(float((short[keep] > 0).mean()), 4),
        "stop_rate": round(float(stopped.mean()), 4),
        "target_rate": round(float(reached.mean()), 4),
        "median_target": round(float(np.median(target)), 5),
        "no_target_avg_after_cost": round(float(without_target.mean()), 5),
        "avg_after_cost": round(float(net.mean()), 5),
        "win_rate": round(float((net > 0).mean()), 4),
        "avg_win": round(float(net[net > 0].mean()), 5),
        "avg_loss": round(float(net[net <= 0].mean()), 5),
        "worst_5pct": round(float(np.quantile(net, 0.05)), 5),
        "median_stop": round(float(np.median(stop)), 5),
        "hold_avg_after_cost": round(float(short.mean() - PLAN_COST), 5),
        "days": int(len(by_day)),
        "day_win_rate": round(float((by_day > 0).mean()), 4),
        "worst_day": round(float(by_day.min()), 5),
        "losing_streak": streak,
        "max_drawdown": round(float((curve - curve.cummax()).min()), 5),
        "recent": {
            "sessions": len(recent_days),
            "first_day": str(min(recent_days)),
            "last_day": str(max(recent_days)),
            "calls": int(recent.sum()),
            "moved_rate": round(float((short[keep][recent] > 0).mean()), 4),
            "avg_after_cost": round(float(net[recent].mean()), 5),
        },
    }


def base_rates(frame: pd.DataFrame, h: int) -> dict:
    return {
        "rose_rate": round(float((frame[f"fwd_{h}"] > 0).mean()), 4),
        "beat_rate": round(float((frame[f"excess_{h}"] > 0).mean()), 4),
    }


def decide(select: pd.DataFrame, confirm: pd.DataFrame, h: int, side: str) -> tuple[dict | None, list[dict]]:
    cuts = BUY_CUTS if side == "buy" else SELL_CUTS
    table = []
    for cut in cuts:
        table.append({"cut": cut, "selection": stats(picks(select, side, cut, MAX_PER_DAY[h]), select, h, side),
                      "confirmation": stats(picks(confirm, side, cut, MAX_PER_DAY[h]), confirm, h, side)})
    rule = None
    for row in table:  # loosest first
        s = row["selection"]
        if s["calls"] >= MIN_CALLS and s.get("right_rate", 0) >= TARGET_RATE and s.get("market_rate", 0) >= TARGET_RATE:
            rule = row
            break
    if rule is None:
        # Nothing reached the bar: keep the strongest cut-off's numbers (chosen on
        # the first half, quoted from the second) so the app can say how close it came.
        usable = [row for row in table if row["selection"]["calls"] >= MIN_CALLS]
        best = max(usable, key=lambda row: min(row["selection"].get("right_rate", 0), row["selection"].get("market_rate", 0)), default=None)
        return {"cut": None, "confirmed": False, "best": best["confirmation"] if best else None}, table
    c = rule["confirmation"]
    confirmed = (c["calls"] >= MIN_CALLS and c.get("right_rate", 0) >= CONFIRM_RATE
                 and c.get("market_rate", 0) >= CONFIRM_RATE and c.get("t_stat", 0) >= CONFIRM_T)
    weak_end = {"score_cut": SELL_SCORE_CUT, "score_cut_from": SELL_SCORE_CUT_FROM} if side == "sell" else {}
    return {"cut": rule["cut"], **weak_end, "confirmed": confirmed, "selection": rule["selection"], "confirmation": c}, table


def fmt_recent(r: dict) -> str:
    if not r.get("calls"):
        return "no calls"
    return (f"{r['calls']} calls, right {r['right_rate']:.3f}, mkt {r['market_rate']:.3f}, "
            f"after cost {r['avg_after_cost']:+.4f}, t {r['t_stat']}")


def main() -> None:
    write = "--write" in sys.argv
    frames = pd.read_pickle(FRAMES_CACHE)
    df = None
    for h in chosen_horizons():
        cache = oos_cache(h)
        report_path = os.path.join(ARTIFACT_DIR, f"forecast_report_h{h}.json")
        report = json.load(open(report_path, encoding="utf-8"))
        if os.path.exists(cache):
            oos = pd.read_pickle(cache)
        else:
            if df is None:
                print(f"Building features for {len(frames['price_frames'])} stocks ...", flush=True)
                df = forecast_frame(frames["price_frames"], frames["index_frame"], horizons=HORIZONS)
                bad = df["anomaly"] > 0
                for k in HORIZONS:
                    bad |= df[f"fwd_{k}"].abs() > 0.45
                df = df[~bad].reset_index(drop=True)
            data = df.dropna(subset=[f"fwd_{h}", f"excess_{h}"]).reset_index(drop=True)
            print(f"\n=== {h}-session horizon ({report['model']} model)", flush=True)
            oos = oos_predictions(data, h, report["model"])
            oos.to_pickle(cache)
        days = sorted(oos["date"].unique())
        split = days[len(days) // 2]
        select, confirm = oos[oos["date"] < split], oos[oos["date"] >= split]

        # Same walk-forward as training: the confirmation numbers should match the saved report.
        check = list_stats(confirm.assign(**{f"p_x": confirm["p"], "s_x": confirm["s"]}), h, "p_x", "s_x")
        print(f"\n=== {h}-session: reproduces report? buy beat {check['buy']['beat_rate']} vs "
              f"{report['confirmation']['buy']['beat_rate']}, sell lag {check['sell']['lag_rate']} vs "
              f"{report['confirmation']['sell']['lag_rate']}")
        print(f"  base rates  selection {base_rates(select, h)}  confirmation {base_rates(confirm, h)}")

        publish = {"max_per_day": MAX_PER_DAY[h], "sector_cap": SECTOR_CAP, "bar": CONFIRM_RATE,
                   "first_day": str(confirm["date"].min()), "last_day": str(confirm["date"].max()),
                   "days": int(confirm["date"].nunique()), "base": base_rates(confirm, h)}
        for side in ("buy", "sell") if h == 1 else ("buy",):
            rule, table = decide(select, confirm, h, side)
            print(f"  {side.upper()} cut-offs (selection half | confirmation half):")
            for row in table:
                s, c = row["selection"], row["confirmation"]
                print(f"    p {'>=' if side == 'buy' else '<='} {row['cut']:.2f}: "
                      f"{s.get('calls_per_day', 0):>4} /day, right {s.get('right_rate', 0):.3f}, mkt {s.get('market_rate', 0):.3f}, "
                      f"t {s.get('t_stat', 0):>5} | {c.get('calls_per_day', 0):>4} /day "
                      f"(days with calls {c.get('days_with_calls', 0):.2f}), right {c.get('right_rate', 0):.3f}, "
                      f"mkt {c.get('market_rate', 0):.3f}, after cost {c.get('avg_after_cost', 0):+.4f}, t {c.get('t_stat', 0)}")
            if rule.get("cut") is not None:
                rule["recent"] = recent(confirm, h, side, rule["cut"])
                r = rule["recent"]
                holds = min(r.get("right_rate", 0), r.get("market_rate", 0)) >= CONFIRM_RATE
                print(f"  {side.upper()} last {RECENT_SESSIONS} sessions ({r['first_day']}..{r['last_day']}): "
                      f"{fmt_recent(r)} -> {'holds' if holds else 'below the bar: the app pauses this side'}")
                if side == "sell" and h == 1:
                    rule["plan"] = trade_plan(picks(confirm, side, rule["cut"], MAX_PER_DAY[h]), frames["price_frames"])
                    print(f"  SELL plan on the confirmation half: {json.dumps(rule['plan'])}")
            print(f"  {side.upper()} rule: {json.dumps({k: v for k, v in rule.items() if k != 'recent'})}")
            # Published only when confirmed; otherwise kept so the app can explain the pause.
            publish[side] = rule
        report["publish"] = publish
        if write:
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(report, fh, indent=2)
            artifact_path = os.path.join(ARTIFACT_DIR, f"forecast_h{h}.joblib")
            artifact = joblib.load(artifact_path)
            artifact["publish"] = publish
            joblib.dump(artifact, artifact_path, compress=3)
            print(f"  saved the publishing rule into forecast_h{h}.joblib and its report")


if __name__ == "__main__":
    main()
