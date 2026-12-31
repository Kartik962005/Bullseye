import unittest
import unittest.mock
from datetime import timedelta

import numpy as np
import pandas as pd

from app.services import daily_trade_service as dts
from app.services.daily_signal_engine import forecast as fc


def synthetic_prices(n_days=360, seed=1, drift=0.0005):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2025-01-01", periods=n_days)
    close = 100 * np.cumprod(1 + rng.normal(drift, 0.015, n_days))
    open_ = close * (1 + rng.normal(0, 0.003, n_days))
    high = np.maximum(open_, close) * (1 + rng.uniform(0.001, 0.01, n_days))
    low = np.minimum(open_, close) * (1 - rng.uniform(0.001, 0.01, n_days))
    volume = rng.integers(100_000, 1_000_000, n_days).astype(float)
    return pd.DataFrame({"date": dates, "open": open_, "high": high, "low": low, "close": close, "volume": volume})


class ForecastFrameTests(unittest.TestCase):
    def setUp(self):
        self.frames = {f"S{i}.NS": synthetic_prices(seed=i) for i in range(6)}
        self.index = synthetic_prices(seed=99)

    def test_builds_every_feature_and_forward_returns_from_the_next_open(self):
        df = fc.forecast_frame(self.frames, self.index, horizons=(1, 3))
        self.assertFalse(df.empty)
        self.assertTrue(set(fc.FORECAST_FEATURES).issubset(df.columns))
        self.assertFalse(df[fc.FORECAST_FEATURES].isna().any().any())
        one = df[df["ticker"] == "S0.NS"].reset_index(drop=True)
        i = 10
        expected = one.loc[i + 3, "close"] / one.loc[i + 1, "open"] - 1
        self.assertAlmostEqual(one.loc[i, "fwd_3"], expected, places=10)
        # Excess return is relative to the same-day average across the universe.
        day = one.loc[i, "date"]
        self.assertAlmostEqual(df.loc[df["date"] == day, "excess_3"].mean(), 0.0, places=12)
        self.assertTrue(df["rank_ret5"].between(0, 1).all())

    def test_the_usual_day_forgets_a_wild_day_and_never_looks_ahead(self):
        def usual(*ranges):
            low = pd.Series([100.0] * len(ranges))
            return fc.day_range(low * (1 + pd.Series(ranges)), low)

        calm = usual(*[0.02] * 300)
        self.assertTrue(0.015 < calm.iloc[-1] < 0.022, calm.iloc[-1])
        wild = usual(*[0.02] * 290, 0.12, *[0.02] * 9)
        self.assertGreater(wild.iloc[290], 1.5 * calm.iloc[290])  # the day after a wild day is wilder than usual
        self.assertLess(wild.iloc[-1], 1.1 * calm.iloc[-1])  # nine sessions on, that is over
        # What was known on a day does not change with the days after it.
        self.assertAlmostEqual(wild.iloc[289], calm.iloc[289], places=12)
        # A day on which the share did not trade is no calm day.
        self.assertAlmostEqual(usual(*[0.02] * 299, 0.0).iloc[-1], calm.iloc[-1], places=4)
        # It sizes the plan. The model does not read it.
        df = fc.forecast_frame(self.frames, self.index)
        self.assertTrue(df["day_range"].gt(0).all())
        self.assertNotIn("day_range", fc.FORECAST_FEATURES + fc.HABIT_FEATURES)

    def test_habits_rank_how_each_stock_usually_moves(self):
        # S0 opens higher every morning and gives it back by the close; S1 does the opposite.
        for name, step in (("S0.NS", 0.01), ("S1.NS", -0.01)):
            f = self.frames[name]
            f["open"] = f["close"].shift(1).fillna(f["close"].iloc[0]) * (1 + step)
            f["high"], f["low"] = f[["open", "close"]].max(axis=1) * 1.002, f[["open", "close"]].min(axis=1) * 0.998
        df = fc.forecast_frame(self.frames, self.index)
        last = df[df["date"] == df["date"].max()].set_index("ticker")
        self.assertFalse(last[fc.HABIT_FEATURES].isna().any().any())
        self.assertEqual(last["habit_on_60"].idxmax(), "S0.NS")
        self.assertEqual(last["habit_id_60"].idxmin(), "S0.NS")
        self.assertEqual(last["habit_id_60"].idxmax(), "S1.NS")
        self.assertTrue(last[fc.HABIT_FEATURES].stack().between(0, 1).all())

    def test_a_model_may_use_habits_but_nothing_this_code_does_not_build(self):
        import joblib
        import tempfile
        from pathlib import Path

        def load(features):
            with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(fc, "ARTIFACT_DIR", Path(folder)):
                joblib.dump({"features": features}, Path(folder) / "forecast_h1.joblib")
                fc._ARTIFACTS.clear()
                try:
                    return fc.load_artifact(1)
                finally:
                    fc._ARTIFACTS.clear()

        self.assertIsNotNone(load(fc.FORECAST_FEATURES))
        self.assertIsNotNone(load(fc.FORECAST_FEATURES + fc.HABIT_FEATURES))
        self.assertIsNone(load(fc.FORECAST_FEATURES + ["moon_phase"]))
        self.assertIsNone(load([]))

    def test_weekend_bars_are_ignored(self):
        frames = {t: f.copy() for t, f in self.frames.items()}
        extra = frames["S0.NS"].iloc[[-1]].copy()
        extra["date"] = pd.Timestamp("2026-06-13")  # a Saturday
        frames["S0.NS"] = pd.concat([frames["S0.NS"], extra], ignore_index=True)
        df = fc.forecast_frame(frames, self.index)
        self.assertNotIn("2026-06-13", set(df["date"]))

    def test_price_jumps_mark_the_stock_as_an_anomaly(self):
        frames = {t: f.copy() for t, f in self.frames.items()}
        jump = frames["S1.NS"]
        jump.loc[jump.index[-10]:, ["open", "high", "low", "close"]] *= 0.5  # a 1:2 split nobody adjusted
        df = fc.forecast_frame(frames, self.index)
        last = df[df["date"] == df["date"].max()].set_index("ticker")
        self.assertEqual(last.loc["S1.NS", "anomaly"], 1.0)
        self.assertEqual(last.loc["S0.NS", "anomaly"], 0.0)

    def test_live_rows_match_training_rows_for_the_same_day(self):
        train = fc.forecast_frame(self.frames, self.index, horizons=(1,))
        cut = pd.Timestamp(train["date"].unique()[-5])
        live_frames = {t: f[f["date"] <= cut] for t, f in self.frames.items()}
        live = fc.forecast_frame(live_frames, self.index[self.index["date"] <= cut])
        day = cut.strftime("%Y-%m-%d")
        every = fc.FORECAST_FEATURES + fc.HABIT_FEATURES
        a = train[train["date"] == day].set_index("ticker")[every].sort_index()
        b = live[live["date"] == day].set_index("ticker")[every].sort_index()
        self.assertEqual(len(a), 6)
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9)

    def test_trimmed_live_build_gives_the_same_last_session(self):
        full = fc.forecast_frame(self.frames, self.index)
        trimmed = fc.forecast_frame(self.frames, self.index, keep_last=dts._FORECAST_LIVE_ROWS)
        day = full["date"].max()
        every = fc.FORECAST_FEATURES + fc.HABIT_FEATURES
        a = full[full["date"] == day].set_index("ticker")[every].sort_index()
        b = trimmed[trimmed["date"] == day].set_index("ticker")[every].sort_index()
        self.assertEqual(len(a), 6)
        pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9)
        self.assertLessEqual(len(trimmed), 6 * dts._FORECAST_LIVE_ROWS)


PRICES = ["open", "high", "low", "close"]


class PriceBreakTests(unittest.TestCase):
    """A demerger, bonus or split Yahoo leaves unadjusted must not pass for a crash."""

    def setUp(self):
        self.frames = {f"S{i}.NS": synthetic_prices(seed=i) for i in range(6)}
        self.index = synthetic_prices(seed=99)

    def demerged(self, breaks):
        """S1 with its true history, and as Yahoo shows it: {sessions ago: what a share is worth after / before}."""
        true = self.frames["S1.NS"].copy()
        for ago in breaks:  # each opens where it last closed, so the true history is known exactly
            i = len(true) - ago
            true.loc[i, "open"] = true.loc[i - 1, "close"]
            true.loc[i, "high"] = true.loc[i, PRICES].max()
            true.loc[i, "low"] = true.loc[i, PRICES].min()
        seen = true.copy()
        for ago, worth in breaks.items():
            seen.loc[seen.index[-ago:], PRICES] *= worth
        return true, seen

    def latest(self, stock):
        df = fc.forecast_frame({**self.frames, "S1.NS": stock}, self.index)
        return df[df["date"] == df["date"].max()].set_index("ticker")

    def test_an_unadjusted_demerger_gives_the_features_of_the_true_history(self):
        for breaks in ({100: 0.37}, {100: 0.37, 200: 1.5}):
            with self.subTest(breaks=breaks):
                true, seen = self.demerged(breaks)
                want, got = self.latest(true), self.latest(seen)
                # Every stock, as the ranks and sector averages compare them.
                pd.testing.assert_frame_equal(got[fc.FORECAST_FEATURES], want[fc.FORECAST_FEATURES], check_exact=False, rtol=1e-9)
                self.assertEqual(fc.context_notes(got.loc["S1.NS"]), fc.context_notes(want.loc["S1.NS"]))
                self.assertEqual(got.loc["S1.NS", "anomaly"], 0.0)
                # What the app prints comes from the latest price, which stays as it is.
                self.assertEqual(got.loc["S1.NS", "close"], seen["close"].iloc[-1])

    def test_a_real_crash_is_left_alone_and_still_skipped_for_60_sessions(self):
        crash = self.frames["S1.NS"].copy()
        i = len(crash) - 80
        before = crash.loc[i - 1, "close"]
        crash.loc[i:, PRICES] *= 0.7 * before / crash.loc[i, "close"]
        # Opens 8% down and loses the rest during the day.
        crash.loc[i, ["open", "high"]] = before * 0.92
        crash.loc[i, "low"] = crash.loc[i, "close"]
        df = fc.forecast_frame({**self.frames, "S1.NS": crash}, self.index)
        stock = df[df["ticker"] == "S1.NS"].reset_index(drop=True)
        day = stock.index[stock["date"] == crash.loc[i, "date"].strftime("%Y-%m-%d")][0]
        self.assertEqual(stock.loc[day - 1:day + 60, "anomaly"].tolist(), [0.0] + [1.0] * 60 + [0.0])
        self.assertAlmostEqual(stock["dist_52w_high"].iloc[-1], crash["close"].iloc[-1] / crash["high"].iloc[-250:].max() - 1, places=12)

    def test_gaps_that_trading_can_explain_are_left_alone(self):
        i = 260

        def shifted(open_, close):
            """The stock from bar i on, opening and closing that day at these multiples of its last close."""
            f = self.frames["S1.NS"].copy()
            before = f.loc[i - 1, "close"]
            f.loc[i:, PRICES] *= close * before / f.loc[i, "close"]
            f.loc[i, "open"] = open_ * before
            f.loc[i, "high"], f.loc[i, "low"] = f.loc[i, PRICES].max(), f.loc[i, PRICES].min()
            return f

        repeated = shifted(1.222, 1.25)  # IRFC, 16 Jan 2024: Yahoo has no trades for the 15th
        repeated.loc[i - 1, PRICES] = repeated.loc[i - 2, "close"]
        repeated.loc[i - 1, "volume"] = 0
        repeated.loc[i:, PRICES] *= repeated.loc[i - 1, "close"] * 1.222 / repeated.loc[i, "open"]
        cases = {
            "opens on its 20% limit and stays there": shifted(0.79999997, 0.8),
            "a stray opening print": shifted(0.6, 0.97),
            "a session missing from the data": shifted(0.7, 0.71).drop(index=i - 1),  # CGPOWER, 14 Feb 2019
            "a repeated price with no volume": repeated,
        }
        for name, stock in cases.items():
            with self.subTest(name):
                raw = fc._clean_raw(stock)
                gap = (raw["open"] / raw["close"].shift(1) - 1).abs().max()
                self.assertGreater(gap, 0.2)
                self.assertIs(fc.rescale_history(raw), raw)

    def test_a_stock_without_jumps_keeps_exactly_the_same_features(self):
        with unittest.mock.patch.object(fc, "rescale_history", side_effect=lambda raw, volumes: raw):
            before = fc.forecast_frame(self.frames, self.index)
        pd.testing.assert_frame_equal(fc.forecast_frame(self.frames, self.index), before, check_exact=True)
        # Nor does a peer's demerger touch what is measured on the stock alone.
        after = fc.forecast_frame({**self.frames, "S1.NS": self.demerged({100: 0.37})[1]}, self.index)
        own = ["date", "close", "anomaly", *fc.STOCK_BASE]
        pd.testing.assert_frame_equal(after.loc[after["ticker"] == "S0.NS", own].reset_index(drop=True),
                                      before.loc[before["ticker"] == "S0.NS", own].reset_index(drop=True), check_exact=True)

    def test_a_demerger_later_today_does_not_move_the_close_calls_are_priced_from(self):
        def with_today(frame, worth):
            today = frame.iloc[[-1]].assign(date=frame["date"].iloc[-1] + pd.offsets.BDay(1))
            today[PRICES] = frame["close"].iloc[-1] * worth
            return pd.concat([frame, today], ignore_index=True)

        live = {t: with_today(f, 0.37 if t == "S1.NS" else 1.0) for t, f in self.frames.items()}
        run_day = self.index["date"].iloc[-1]
        with unittest.mock.patch.object(dts.forecast_engine, "universe_tickers", return_value=list(live)), \
             unittest.mock.patch.object(dts, "fetch_price_history", side_effect=lambda t, days, needs: live.get(t, self.index)), \
             unittest.mock.patch.object(dts, "_FORECAST_INPUT_CACHE", {}), \
             unittest.mock.patch.object(dts, "supabase", None):
            rows = dts._latest_forecast_rows(run_day.date()).set_index("ticker")
        self.assertEqual(set(rows["date"]), {run_day.strftime("%Y-%m-%d")})
        self.assertEqual(rows["close"].to_dict(), {t: f["close"].iloc[-1] for t, f in self.frames.items()})


class EveningBuildTests(unittest.TestCase):
    """The next day's list is made from the whole market or not at all."""

    def setUp(self):
        self.frames = {f"S{i}.NS": synthetic_prices(seed=i) for i in range(10)}
        self.index = synthetic_prices(seed=99)
        self.run_day = self.index["date"].iloc[-1].date()
        self.asked = []
        for patcher in (
            unittest.mock.patch.object(dts.forecast_engine, "universe_tickers", return_value=list(self.frames)),
            unittest.mock.patch.object(dts, "fetch_price_history", side_effect=self.fetch),
            unittest.mock.patch.object(dts, "_FORECAST_INPUT_CACHE", {}),
            unittest.mock.patch.object(dts, "_FIRST_LOOK", 3),
            unittest.mock.patch.object(dts, "supabase", None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def fetch(self, ticker, days, needs):
        self.asked.append((ticker, needs))
        return self.frames.get(ticker, self.index)

    def without_today(self, tickers):
        return {t: f.iloc[:-1] if t in tickers else f for t, f in self.frames.items()}

    def test_a_few_closing_prices_do_not_make_a_list(self):
        complete, self.frames = self.frames, self.without_today(list(self.frames)[3:])
        for _ in range(2):  # the next risk level fails at once, without asking again
            with self.assertRaisesRegex(RuntimeError, "Only 3 of 10 stocks"):
                dts._latest_forecast_rows(self.run_day)
        self.assertEqual(len(self.asked), 11)  # every stock and the index, once
        # After the pause the missing prices are asked for again.
        self.frames = complete
        dts._FORECAST_INPUT_CACHE[self.run_day.isoformat()]["at"] -= timedelta(seconds=dts._PREPARE_RETRY_SECONDS)
        self.assertEqual(len(dts._latest_forecast_rows(self.run_day)), 10)

    def test_stocks_skipped_after_a_crash_still_count_as_priced(self):
        for ticker in list(self.frames)[:4]:
            crashed = self.frames[ticker].copy()
            crashed.loc[crashed.index[-1], PRICES] *= 0.6
            self.frames[ticker] = crashed
        self.assertEqual(len(dts._latest_forecast_rows(self.run_day)), 6)

    def repeating_the_last_price(self):
        """As Yahoo fills a day without trades: the last price again, with no volume."""
        return {t: pd.concat([f, f.iloc[[-1]].assign(date=pd.Timestamp(self.run_day), volume=0.0,
                                                     **{p: f["close"].iloc[-1] for p in PRICES})], ignore_index=True)
                for t, f in self.without_today(self.frames).items()}

    def test_an_outage_stops_after_the_first_stocks(self):
        # Yahoo does not answer, or (18 Mar 2025) has the index but lost the stocks' day.
        for name, frames, index in (("no answer", self.without_today(self.frames), self.index.iloc[:-1]),
                                    ("only the index", self.repeating_the_last_price(), self.index)):
            with self.subTest(name), unittest.mock.patch.object(dts, "had_no_session", return_value=False):
                self.frames, self.index = frames, index
                self.asked.clear()
                dts._FORECAST_INPUT_CACHE.clear()
                with self.assertRaisesRegex(RuntimeError, "Only 0 of 10 stocks"):
                    dts._latest_forecast_rows(self.run_day)
                self.assertEqual([ticker for ticker, _ in self.asked], ["^NSEI", "S0.NS", "S1.NS", "S2.NS"])

    def test_a_holiday_the_calendar_does_not_know_uses_the_last_session(self):
        # Yahoo has no bar for the day, or (15 Jan 2026) the last price again with no volume.
        nothing, repeated = self.without_today(self.frames), self.repeating_the_last_price()
        self.index = self.index.iloc[:-1]
        last = self.index["date"].iloc[-1].date()
        for name, frames, no_bar in (("no bar", nothing, True), ("a repeated price", repeated, False)):
            with self.subTest(name), unittest.mock.patch.object(dts, "had_no_session", return_value=no_bar):
                self.frames = frames
                self.asked.clear()
                dts._FORECAST_INPUT_CACHE.clear()
                rows = dts._latest_forecast_rows(self.run_day)
                self.assertEqual((len(rows), set(rows["date"])), (10, {str(last)}))
                self.assertEqual([needs for _, needs in self.asked], [self.run_day] * 4 + [last] * 7)


class SelectionTests(unittest.TestCase):
    def predictions(self):
        return pd.DataFrame({
            "ticker": [f"T{i}.NS" for i in range(8)],
            "sector": ["A", "A", "A", "A", "B", "B", "C", "C"],
            "p_beat": [0.70, 0.68, 0.66, 0.64, 0.30, 0.52, 0.55, 0.40],
            "q10": [-0.02, -0.02, -0.02, -0.02, -0.05, -0.01, -0.08, -0.01],
            "q90": [0.03, 0.03, 0.03, 0.03, 0.04, 0.01, 0.09, 0.01],
        })

    def test_buys_ranked_first_at_most_three_per_sector(self):
        picked = dts._select_forecasts(self.predictions(), "Aggressive", horizon=3)
        self.assertEqual(set(picked["direction"]), {"BUY"})  # no sells beyond intraday
        self.assertLessEqual((picked["sector"] == "A").sum(), 3)
        self.assertEqual(list(picked["ticker"])[:3], ["T0.NS", "T1.NS", "T2.NS"])
        self.assertLessEqual(len(picked), dts.MAX_SELECTED_SIGNALS)
        self.assertTrue(picked["p_beat"].is_monotonic_decreasing)

    def test_intraday_adds_sell_calls_for_the_weakest(self):
        with unittest.mock.patch.object(dts, "MAX_SELECTED_SIGNALS", 3):
            picked = dts._select_forecasts(self.predictions(), "Aggressive", horizon=1)
        sells = picked[picked["direction"] == "SELL"]
        self.assertEqual(list(sells["ticker"])[:2], ["T4.NS", "T7.NS"])  # lowest chance to beat first
        self.assertTrue(set(sells["ticker"]).isdisjoint(set(picked[picked["direction"] == "BUY"]["ticker"])))
        self.assertAlmostEqual(float(sells.iloc[0]["confidence"]), 0.70)

    def test_ties_are_broken_by_the_underlying_score(self):
        preds = self.predictions().assign(p_beat=0.55, rank_score=[0.1, 0.9, 0.5, 0.2, 0.3, 0.4, 0.6, 0.7])
        picked = dts._select_forecasts(preds, "Aggressive", horizon=3)
        self.assertEqual(picked.iloc[0]["ticker"], "T1.NS")

    def test_conservative_drops_the_widest_ranges(self):
        picked = dts._select_forecasts(self.predictions(), "Conservative", horizon=1)
        self.assertNotIn("T6.NS", set(picked["ticker"]))

    def rule(self, cut, confirmed=True):
        return {"cut": cut, "confirmed": confirmed, "confirmation": {"right_rate": 0.58, "market_rate": 0.6}}

    def test_only_calls_past_a_confirmed_cut_off_are_published(self):
        publish = {"max_per_day": 5, "sector_cap": 2, "buy": self.rule(0.65), "sell": self.rule(0.35)}
        picked = dts._select_forecasts(self.predictions(), "Aggressive", horizon=1, publish=publish)
        buys = picked[picked["direction"] == "BUY"]
        sells = picked[picked["direction"] == "SELL"]
        self.assertEqual(list(buys["ticker"]), ["T0.NS", "T1.NS"])  # 0.66 and 0.64 pass, but two per sector
        self.assertEqual(list(sells["ticker"]), ["T4.NS"])  # only 0.30 is weak enough

    def test_a_side_that_did_not_hold_up_publishes_nothing(self):
        publish = {"max_per_day": 5, "sector_cap": 2, "buy": self.rule(0.5, confirmed=False),
                   "sell": {"cut": None, "confirmed": False, "best": {"right_rate": 0.52, "market_rate": 0.51}}}
        picked = dts._select_forecasts(self.predictions(), "Aggressive", horizon=1, publish=publish)
        self.assertTrue(picked.empty)
        notes = dts._side_notes(publish, 1, [])
        self.assertIn("paused", notes["buy"])
        self.assertEqual(notes["sell"], "Sell calls are paused. In testing, even the strongest fell only 52% of the time and lagged the market 51%. "
                                        "Both have to reach 55% before any are sent.")

    def test_a_rate_from_a_handful_of_calls_is_not_quoted(self):
        publish = {"buy": {"cut": None, "confirmed": False,
                           "best": {"calls": 17, "days": 754, "right_rate": 0.2941, "market_rate": 0.4118}}}
        self.assertEqual(dts._side_notes(publish, 1, [])["buy"],
                         "Buy calls are paused. The model almost never finds a strong one: 17 in 754 test sessions, and 5 of them rose.")
        # The mail writes it from the stored figures, not from the sentence stored with an older list.
        run = {"summary": {"publish": publish, "side_notes": {"buy": "even the strongest rose only 29% of the time"}}, "status": "ready"}
        with unittest.mock.patch.object(dts, "HORIZONS", (1,)):
            self.assertNotIn("%", dts._digest_items({1: (run, [])})[0]["notes"]["buy"])

    def test_a_published_side_with_no_call_today_says_so(self):
        publish = {"buy": self.rule(0.99)}
        notes = dts._side_notes(publish, 3, [])
        self.assertIn("No buy call is strong enough today", notes["buy"])
        self.assertIn("rose 58%", notes["buy"])
        self.assertEqual(dts._side_notes(publish, 3, [{"direction": "BUY"}]), {})

    def test_every_risk_level_gets_the_whole_tested_list(self):
        preds = pd.DataFrame({
            "ticker": [f"T{i}.NS" for i in range(6)], "sector": [f"S{i}" for i in range(6)],
            # T0 and T1 are the day's strongest sells but have the widest ranges.
            "p_beat": [0.30, 0.32, 0.40, 0.42, 0.44, 0.60],
            "q10": [-0.08, -0.07, -0.01, -0.01, -0.01, -0.01], "q90": [0.08, 0.07, 0.01, 0.01, 0.01, 0.01],
        })
        publish = {"max_per_day": 3, "sector_cap": 2, "sell": self.rule(0.46)}
        for level in ("Conservative", "Balanced", "Aggressive"):
            listed = dts._select_forecasts(preds, level, horizon=1, publish=publish)
            self.assertEqual(list(listed["ticker"]), ["T0.NS", "T1.NS", "T2.NS"], level)

    def test_the_weak_end_of_the_list_is_left_out_from_its_first_session_on(self):
        preds = pd.DataFrame({
            "ticker": ["T0.NS", "T1.NS", "T2.NS"], "sector": ["A", "B", "C"],
            "p_beat": [0.40, 0.41, 0.41], "rank_score": [0.34, 0.40, 0.4021], "q10": [-0.02] * 3, "q90": [0.02] * 3,
        })
        publish = {"max_per_day": 3, "sector_cap": 2, "sell": {**self.rule(0.46), "score_cut": 0.40, "score_cut_from": "2027-01-04"}}

        def listed(session):
            with unittest.mock.patch.object(dts, "_tracked_sessions", return_value=[]), \
                 unittest.mock.patch.object(dts, "_recent_record", return_value={"passes": True}):
                return list(dts._select_forecasts(preds, "Balanced", 1, dts._effective_publish(publish, 1, session))["ticker"])

        self.assertEqual(listed("2027-01-04"), ["T0.NS", "T1.NS"])
        self.assertEqual(listed(None), ["T0.NS", "T1.NS"])
        # The list of 1 January had been mailed by then: it keeps its third call.
        self.assertEqual(listed("2027-01-01"), ["T0.NS", "T1.NS", "T2.NS"])
        # A day whose calls are all too weak has none, and says so.
        self.assertTrue(dts._select_forecasts(preds.assign(rank_score=0.41), "Balanced", 1, publish).empty)
        self.assertIn("No sell call is strong enough today", dts._side_notes(publish, 1, [])["sell"])
        # A rule without the cut works as before, whatever its first session says.
        publish["sell"].pop("score_cut")
        self.assertEqual(listed("2027-01-01"), ["T0.NS", "T1.NS", "T2.NS"])

    def test_the_model_file_holds_a_whole_plan(self):
        # The live rule: every number the plan, the mail and the record page need.
        sell = fc.load_artifact(1)["publish"]["sell"]
        self.assertEqual((sell["score_cut"], sell["score_cut_from"]), (0.40, "2027-01-04"))
        plan = sell["plan"]
        self.assertLess(plan["skip_range"], plan["target_range"])  # or a target could stand above the lowest selling price
        self.assertEqual((plan["skip_range"], plan["stop_range"], plan["target_range"], plan["target_share"]), (0.3, 0.7, 0.5, 0.5))
        for key in ("calls", "first_day", "last_day", "moved_rate", "target_rate", "stop_rate", "avg_after_cost", "usual_close", "cost"):
            self.assertIsNotNone(plan.get(key), key)
        self.assertIsNotNone(dts._plan_note({"publish": {**fc.load_artifact(1)["publish"], "sell": {**sell, "recent": None}}}))

    def test_the_daily_cap_applies_to_each_side(self):
        preds = pd.DataFrame({
            "ticker": [f"T{i}.NS" for i in range(12)], "sector": [f"S{i}" for i in range(12)],
            "p_beat": [0.8] * 12, "q10": [-0.02] * 12, "q90": [0.03] * 12,
        })
        picked = dts._select_forecasts(preds, "Aggressive", horizon=5, publish={"max_per_day": 5, "buy": self.rule(0.6)})
        self.assertEqual(len(picked), 5)


class ForecastGradingTests(unittest.TestCase):
    def bars(self, rows):
        return [{"open": o, "high": h, "low": l, "close": c} for o, h, l, c in rows]

    def signal(self, direction="BUY"):
        return {"direction": direction, "explanation_json": {"forecast": {"low_price": 95, "high_price": 110}}}

    def test_open_until_the_horizon_has_passed(self):
        self.assertIsNone(dts._grade_forecast(self.signal(), self.bars([(100, 101, 99, 100)]), 3, 0.0))

    def test_open_until_the_benchmark_is_known(self):
        self.assertIsNone(dts._grade_forecast(self.signal(), self.bars([(100, 101, 99, 100)]), 1, None))

    def test_beat_the_market_inside_the_range(self):
        bars = self.bars([(100, 102, 99, 101), (101, 104, 100, 103), (103, 105, 102, 104)])
        out = dts._grade_forecast(self.signal(), bars, 3, 0.01)  # stock +4%, market +1%
        self.assertEqual(out["outcome"], "WIN")
        self.assertAlmostEqual(out["realized_r"], 3.0)
        self.assertIn("in_range", out["hit_sequence"])

    def test_rising_stock_that_lagged_a_stronger_market_is_a_miss(self):
        out = dts._grade_forecast(self.signal(), self.bars([(100, 103, 99, 102)]), 1, 0.05)
        self.assertEqual(out["outcome"], "LOSS")
        self.assertAlmostEqual(out["realized_r"], -3.0)
        # ...though it did rise, which the scorecard shows separately.
        self.assertTrue(out["moved"])
        self.assertAlmostEqual(out["move_pct"], 2.0)
        self.assertAlmostEqual(out["market_pct"], 5.0)

    def test_a_sell_that_fell_moved_as_called(self):
        out = dts._grade_forecast(self.signal("SELL"), self.bars([(100, 101, 96, 97)]), 1, -0.01)
        self.assertEqual(out["outcome"], "WIN")
        self.assertTrue(out["moved"])

    def test_lag_call_that_beat_the_market_outside_the_range(self):
        out = dts._grade_forecast(self.signal("SELL"), self.bars([(100, 120, 99, 112)]), 1, 0.0)
        self.assertEqual(out["outcome"], "LOSS")
        self.assertAlmostEqual(out["realized_r"], -12.0)
        self.assertIn("out_of_range", out["hit_sequence"])


class RecentRecordTests(unittest.TestCase):
    """A side that held up in testing must also hold up over its latest sessions."""

    def setUp(self):
        dts._RECENT_CACHE.clear()

    def tearDown(self):
        dts._RECENT_CACHE.clear()

    def daily_rows(self, rate=0.6, sessions=120):
        # Day by day, as calibrate_publishing.py stores it: [date, calls, moved, market].
        days = pd.bdate_range("2026-04-01", periods=sessions).strftime("%Y-%m-%d")
        return [[day, 5, round(5 * rate), round(5 * rate)] for day in days]

    def rule(self, daily, cut=0.46):
        return {"cut": cut, "confirmed": True, "confirmation": {"right_rate": 0.6, "market_rate": 0.6},
                "recent": {"right_rate": 0.6, "market_rate": 0.6, "daily": daily}}

    def test_live_sessions_roll_in_and_the_oldest_tested_sessions_roll_out(self):
        daily = self.daily_rows(0.6)
        live = [(f"2026-11-{d:02d}", {"sell": {"calls": 5, "moved": 1, "market": 1}}) for d in range(20, 0, -1)]
        record = dts._recent_record(self.rule(daily), "sell", live, 0.55)
        self.assertEqual((record["sessions"], record["live_sessions"], record["calls"]), (120, 20, 600))
        self.assertEqual(record["first_day"], daily[20][0])  # the 20 oldest tested sessions dropped out
        self.assertAlmostEqual(record["right_rate"], (20 * 1 + 100 * 3) / 600, places=4)
        self.assertFalse(record["passes"])  # 53% is below the 55% bar
        self.assertTrue(dts._recent_record(self.rule(daily), "sell", [], 0.55)["passes"])

    def test_too_few_recent_calls_do_not_pass(self):
        record = dts._recent_record(self.rule(self.daily_rows(0.8, sessions=5)), "sell", [], 0.55)
        self.assertEqual(record["calls"], 25)
        self.assertFalse(record["passes"])

    def test_a_side_slipping_lately_pauses_but_its_calls_are_still_tracked(self):
        predictions = SelectionTests().predictions()
        publish = {"max_per_day": 5, "sector_cap": 2, "bar": 0.55, "sell": self.rule(self.daily_rows(0.4))}
        with unittest.mock.patch.object(dts, "_tracked_sessions", return_value=[]):
            effective = dts._effective_publish(publish, 1)
        self.assertNotIn("daily", effective["sell"]["recent"])  # the day-by-day test data stays in the artifact
        self.assertFalse(effective["sell"]["recent"]["passes"])
        picked = dts._select_forecasts(predictions, "Aggressive", horizon=1, publish=effective)
        self.assertTrue(picked.empty)
        note = dts._side_notes(effective, 1, [])["sell"]
        self.assertIn("paused for now", note)
        self.assertIn("fell 40%", note)
        self.assertIn("120 sessions of testing", note)
        self.assertEqual(dts._would_be_calls(predictions, 1, effective), {"sell": ["T4.NS", "T7.NS"]})

    def test_a_side_holding_up_lately_publishes_with_its_recent_record(self):
        publish = {"max_per_day": 5, "sector_cap": 2, "sell": self.rule(self.daily_rows(0.6)),
                   "buy": {"cut": 0.6, "confirmed": False, "recent": {"daily": self.daily_rows(0.9)}}}
        with unittest.mock.patch.object(dts, "_tracked_sessions", return_value=[]):
            effective = dts._effective_publish(publish, 1)
        self.assertTrue(effective["sell"]["recent"]["passes"])
        self.assertNotIn("recent", effective["buy"])  # a side that failed the full test is not tracked
        picked = dts._select_forecasts(SelectionTests().predictions(), "Aggressive", horizon=1, publish=effective)
        self.assertEqual(list(picked["ticker"]), ["T4.NS", "T7.NS"])

    def test_would_be_calls_are_graded_once_their_window_closes(self):
        run = {"id": "r1", "run_date": "2026-10-29", "target_date": "2026-10-30", "market": "NSE",
               "risk_level": dts.DEFAULT_RISK_LEVEL, "model_version": dts._engine_tag(1),
               "summary": {"horizon_days": 1, "tracking": {"sell": ["AAA.NS", "BBB.NS"]}}}
        day = pd.Timestamp("2026-10-30")
        history = {
            "AAA.NS": pd.DataFrame({"date": [day], "open": [100.0], "high": [101.0], "low": [98.0], "close": [99.0]}),
            "BBB.NS": pd.DataFrame({"date": [day], "open": [100.0], "high": [101.0], "low": [99.5], "close": [100.5]}),
        }
        with unittest.mock.patch.object(dts, "supabase", None), \
             unittest.mock.patch.object(dts, "_MEMORY_RUNS", [run]), \
             unittest.mock.patch.object(dts, "_benchmark_move", return_value=0.001):
            self.assertEqual(dts._grade_tracked_calls(pd.Timestamp("2026-10-30").date(), history), 1)
            # AAA fell 1% and lagged the market; BBB rose and beat it.
            self.assertEqual(run["summary"]["tracked"], {"sell": {"calls": 2, "moved": 1, "market": 1}})
            self.assertEqual(dts._grade_tracked_calls(pd.Timestamp("2026-10-30").date(), history), 0)  # graded once
            self.assertEqual(dts._tracked_sessions(1), [("2026-10-30", {"sell": {"calls": 2, "moved": 1, "market": 1}})])

    def test_an_open_window_costs_no_prices(self):
        # After a restart in the evening the grading runs again. It used to load 200 histories for these.
        run = {"id": "r3", "run_date": "2026-10-29", "target_date": "2026-10-30", "market": "NSE", "risk_level": dts.DEFAULT_RISK_LEVEL,
               "model_version": dts._engine_tag(3), "summary": {"horizon_days": 3, "tracking": {"sell": ["AAA.NS"]}}}
        with unittest.mock.patch.object(dts, "supabase", None), unittest.mock.patch.object(dts, "_MEMORY_RUNS", [run]), \
             unittest.mock.patch.object(dts, "_benchmark_move", return_value=None) as benchmark:
            dts._grade_tracked_calls(pd.Timestamp("2026-11-02").date(), {})  # Friday, Monday, and Tuesday is to come.
            benchmark.assert_not_called()
            dts._grade_tracked_calls(pd.Timestamp("2026-11-03").date(), {})
            benchmark.assert_called_once()

    def test_an_unclosed_window_is_not_remembered_as_final(self):
        tickers = [f"S{i}.NS" for i in range(45)]
        start = pd.Timestamp("2026-10-26")
        one_bar = {t: pd.DataFrame({"date": [start], "open": [100.0], "close": [101.0]}) for t in tickers}
        three_bars = {t: pd.DataFrame({"date": pd.bdate_range(start, periods=3), "open": [100.0] * 3, "close": [100.0, 101.0, 102.0]})
                      for t in tickers}
        with unittest.mock.patch.object(dts.forecast_engine, "universe_tickers", return_value=tickers), \
             unittest.mock.patch.object(dts, "_BENCHMARK_CACHE", {}):
            self.assertIsNone(dts._benchmark_move(start.date(), 3, "NSE", one_bar))
            self.assertAlmostEqual(dts._benchmark_move(start.date(), 3, "NSE", three_bars), 0.02)

    def test_email_quotes_the_recent_record_beside_the_tested_one(self):
        summary = {"publish": {"base": {"rose_rate": 0.46}, "sell": {**self.rule([]), "recent": {
            "sessions": 120, "right_rate": 0.573, "market_rate": 0.568, "passes": True}}}}
        self.assertEqual(dts._record_note(summary), "Sell calls fell 60% of the time in testing and 57% over the last 120 sessions "
                                                    "(a typical stock fell 54%).")
        summary["publish"]["sell"]["recent"]["passes"] = False
        self.assertIsNone(dts._record_note(summary))

        from app.services.daily_signal_engine.email_generation import build_signal_email

        forecast = {"p_beat": 0.41, "p_call": 0.59, "q10": -0.018, "q50": -0.001, "q90": 0.021, "reference_close": 500.0,
                    "low_price": 491.0, "mid_price": 499.5, "high_price": 510.5, "stop_price": 510.5}
        signal = {"symbol": "TCS", "company_name": "TCS", "direction": "SELL", "entry_low": 500.0, "entry_high": 500.0,
                  "target_price": 499.5, "stop_loss": 510.5, "risk_reward": 1.0, "confidence": 0.59, "signal_rank": 1,
                  "explanation_json": {"forecast": forecast, "reasons": []}}
        note = "Sell calls fell 60% of the time in testing and 57% over the last 120 sessions."
        _, text, html = build_signal_email(signal_date="2026-10-30", market="NSE", signals=[signal], unsubscribe_url="u",
                                           risk_level="Balanced", signal_type="1-day", record_note=note)
        self.assertIn(note, text)
        self.assertIn(note, html)


if __name__ == "__main__":
    unittest.main()


class CalendarTests(unittest.TestCase):
    def test_backend_and_frontend_holiday_lists_match(self):
        import pathlib
        import re

        from app.services.daily_signal_engine import market_calendar as mc

        ts = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "lib" / "market-calendar.ts"
        frontend = set(re.findall(r"'(\d{4}-\d{2}-\d{2})'", ts.read_text(encoding="utf-8")))
        self.assertEqual(frontend, set(mc.NSE_HOLIDAYS))

    def test_sessions_skip_weekends_and_holidays(self):
        from datetime import date

        from app.services.daily_signal_engine import market_calendar as mc

        self.assertEqual(mc.session_after(date(2026, 11, 9), 3), date(2026, 11, 12))  # skips Tue 10 Nov
        self.assertEqual(mc.session_after(date(2026, 10, 23), 3), date(2026, 10, 27))  # skips the weekend
        self.assertEqual(mc.next_trading_day(date(2026, 12, 24)), date(2026, 12, 28))  # Christmas, then the weekend
        self.assertFalse(mc.is_trading_day(date(2026, 10, 20)))
