"""Stored prices stay final, and each call is graded on its own day."""
import time as _time
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

import pandas as pd

from app.services import daily_trade_service as dts
from app.services import data_service as ds
from app.services import stock_snapshot_service as snap
from tests.test_daily_snapshot import FakeSupabase

IST = timezone(timedelta(hours=5, minutes=30))


def frame(days, opens, closes, highs=None):
    return pd.DataFrame({
        "date": pd.to_datetime(days), "open": opens, "close": closes,
        "high": highs or [max(o, c) for o, c in zip(opens, closes)], "low": [min(o, c) for o, c in zip(opens, closes)],
        "volume": [1000] * len(days),
    })


class PriceFreshnessTests(unittest.TestCase):
    def test_todays_moving_bar_is_never_stored(self):
        bars = frame(["2026-11-03", "2026-11-04"], [100, 101], [101, 102])
        during = datetime(2026, 11, 4, 10, 0, tzinfo=IST)
        after = datetime(2026, 11, 4, 16, 5, tzinfo=IST)
        self.assertEqual(list(ds._completed_bars(bars, during)["date"].dt.day), [3])
        self.assertEqual(list(ds._completed_bars(bars, after)["date"].dt.day), [3, 4])
        saturday = datetime(2026, 11, 7, 10, 0, tzinfo=IST)
        self.assertEqual(len(ds._completed_bars(bars, saturday)), 2)

    def test_a_frame_fetched_before_the_close_expires_at_the_close(self):
        fetched = datetime(2026, 11, 4, 15, 20, tzinfo=IST).timestamp()
        self.assertFalse(ds._fetched_before_last_close(fetched, datetime(2026, 11, 4, 15, 50, tzinfo=IST)))
        self.assertTrue(ds._fetched_before_last_close(fetched, datetime(2026, 11, 4, 16, 5, tzinfo=IST)))

    def test_only_an_observation_after_the_close_can_vouch_for_the_newest_bar(self):
        evening = datetime(2026, 11, 4, 16, 30, tzinfo=IST)
        morning_ts = datetime(2026, 11, 4, 9, 0, tzinfo=IST).timestamp()
        late_ts = datetime(2026, 11, 4, 16, 10, tzinfo=IST).timestamp()
        with mock.patch.object(_time, "time", return_value=evening.timestamp()), \
             mock.patch.dict(ds._observed_session, {"date": pd.Timestamp("2026-11-03"), "ts": morning_ts}):
            # Seen at 9 AM, "3 Nov is the newest bar" says nothing about 4 Nov.
            self.assertIsNone(ds._published_session(evening))
            self.assertEqual(ds._sessions_missing(pd.Timestamp("2026-11-03"), evening), 1)
        with mock.patch.object(_time, "time", return_value=evening.timestamp()), \
             mock.patch.dict(ds._observed_session, {"date": pd.Timestamp("2026-11-03"), "ts": late_ts}):
            # Seen after the close (a holiday, say): nothing newer exists.
            self.assertEqual(ds._published_session(evening), pd.Timestamp("2026-11-03"))
            self.assertEqual(ds._sessions_missing(pd.Timestamp("2026-11-03"), evening), 0)

    def test_a_snapshot_vouches_from_when_it_was_built_not_read(self):
        def missing_after(newest, *, built, now):
            """Sessions a history ending on `newest` lacks, with a snapshot built then and read just now."""
            rows = [{"latest_date": newest, "updated_at": built}, {"latest_date": None, "updated_at": None}]
            with mock.patch.object(_time, "time", return_value=now.timestamp()), \
                 mock.patch.dict(ds._observed_session, {"date": None, "ts": 0.0}), \
                 mock.patch.dict(snap._cache, {"rows": rows, "ts": now.timestamp() - 20}):
                return ds._sessions_missing(pd.Timestamp(newest), now), ds.had_no_session(now.date(), now)

        # 23 Dec 2026: last night's snapshot, read again at 16:00:20, knew nothing of that day.
        after_close = datetime(2026, 12, 23, 16, 0, 40, tzinfo=IST)
        self.assertEqual(missing_after("2026-12-22", built="2026-12-22T18:09:12.4431+00:00", now=after_close), (1, False))
        # Christmas: one built that evening shows that nothing newer exists, though for
        # the first two hours Yahoo might only be late with the bar.
        for hour, no_session in ((17, False), (18, True)):
            holiday = datetime(2026, 12, 25, hour, 30, tzinfo=IST)
            self.assertEqual(missing_after("2026-12-24", built="2026-12-25T11:45:00+00:00", now=holiday), (0, no_session))


class NeededSessionTests(unittest.TestCase):
    """A caller that knows a session has closed gets its bar, whatever the copies look like."""

    def setUp(self):
        self.current = frame(pd.bdate_range(end="2026-12-23", periods=80), [100.0] * 80, [101.0] * 80)
        self.behind = self.current.iloc[:-1]
        for patcher in (
            mock.patch.object(ds, "PRICE_STORE_OK", False),
            mock.patch.object(ds, "SUPABASE_OK", False),
            mock.patch.object(ds, "_schedule_writeback"),
            mock.patch.dict(ds._observed_session),
            mock.patch.dict(ds._hist_cache, {"X.NS": {"df": self.behind, "ts": _time.time()}}, clear=True),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def newest(self, **kwargs):
        return ds.get_historical_data("X.NS", days=60, **kwargs)["date"].max().date()

    def test_a_copy_that_stops_short_is_refreshed_once(self):
        with mock.patch.object(ds, "_fetch_yahoo_chart_data", return_value=self.current) as yahoo:
            self.assertEqual(self.newest(), date(2026, 12, 22))
            yahoo.assert_not_called()
            self.assertEqual(self.newest(needs=date(2026, 12, 23)), date(2026, 12, 23))
            self.assertEqual(self.newest(needs=date(2026, 12, 23)), date(2026, 12, 23))
            yahoo.assert_called_once()

    def test_a_stored_copy_that_passes_for_current_is_refreshed_too(self):
        ds._hist_cache.clear()
        with mock.patch.object(ds, "PRICE_STORE_OK", True), mock.patch.object(ds, "price_store") as store, \
             mock.patch.object(ds, "_cache_status", return_value=(True, 0)), \
             mock.patch.object(ds, "_fetch_yahoo_chart_data", return_value=self.current) as yahoo:
            store.read_prices.return_value = self.behind
            self.assertEqual(self.newest(needs=date(2026, 12, 23)), date(2026, 12, 23))
            # With Yahoo down, the stored copy is still better than nothing.
            ds._hist_cache.clear()
            yahoo.side_effect = OSError("no network")
            with mock.patch.object(ds.yf, "download", side_effect=OSError("no network")):
                self.assertEqual(self.newest(needs=date(2026, 12, 23)), date(2026, 12, 22))


class WindowGradingTests(unittest.TestCase):
    def test_a_session_missing_from_the_daily_chart_is_rebuilt_not_replaced(self):
        # Yahoo left 4 Nov blank; 5 Nov must not stand in for it.
        daily = {"GODREJPROP.NS": frame(["2026-11-03", "2026-11-05"], [1651.0, 1785.0], [1669.5, 1774.5])}
        rebuilt = {"date": pd.Timestamp("2026-11-04"), "open": 1653.4, "high": 1760.0, "low": 1650.0, "close": 1739.0, "source": "15m"}
        with mock.patch.object(dts, "_intraday_bar", return_value=rebuilt) as intraday:
            bars = dts._window_bars("GODREJPROP.NS", date(2026, 11, 4), 1, daily)
        intraday.assert_called_once_with("GODREJPROP.NS", date(2026, 11, 4))
        self.assertEqual(bars[0]["open"], 1653.4)
        with mock.patch.object(dts, "_intraday_bar", return_value=None):
            self.assertIsNone(dts._window_bars("GODREJPROP.NS", date(2026, 11, 4), 1, daily))
        # The market average leaves such a stock out rather than misdating it.
        self.assertIsNone(dts._window_bars("GODREJPROP.NS", date(2026, 11, 4), 1, daily, fill_gaps=False))

    def test_a_window_is_not_graded_before_its_last_session_closes(self):
        today = datetime.now(dts.IST).date()
        daily = {"X.NS": frame([today.isoformat()], [100.0], [101.0])}
        with mock.patch.object(dts, "_session_complete", return_value=False):
            self.assertIsNone(dts._window_bars("X.NS", today, 1, daily))

    def test_multi_session_windows_follow_the_exchange_calendar(self):
        # 10 Nov 2026 is a holiday: a 3-session window from 9 Nov ends on 12 Nov.
        self.assertEqual(dts._window_sessions(date(2026, 11, 9), 3), [date(2026, 11, 9), date(2026, 11, 11), date(2026, 11, 12)])


class PlanGradingTests(unittest.TestCase):
    forecast = {"reference_close": 100.0, "plan": {"skip_gap": 0.01, "stop_pct": 0.03}}

    def test_held_to_the_close(self):
        result = dts._plan_result(self.forecast, {"open": 100.0, "high": 102.0, "close": 98.0})
        self.assertEqual(result["plan"], "held")
        self.assertAlmostEqual(result["plan_pct"], 1.85)  # 2% short gain less 0.15% costs
        self.assertEqual(result["plan_stop"], 103.0)

    def test_stopped_out_at_the_stop_from_the_open(self):
        result = dts._plan_result(self.forecast, {"open": 100.0, "high": 103.5, "close": 99.0})
        self.assertEqual(result["plan"], "stopped")
        self.assertAlmostEqual(result["plan_pct"], -3.15)

    def test_skipped_after_a_big_gap_down(self):
        result = dts._plan_result(self.forecast, {"open": 98.5, "high": 99.0, "close": 97.0})
        self.assertEqual(result, {"plan": "skipped", "plan_gap_pct": -1.5})

    def test_a_graded_sell_carries_its_plan_result(self):
        signal = {"direction": "SELL", "explanation_json": {"forecast": self.forecast}}
        graded = dts._grade_forecast(signal, [{"open": 100.0, "high": 101.0, "low": 97.0, "close": 98.0}], 1, benchmark_move=0.001)
        self.assertEqual(graded["outcome"], "WIN")
        self.assertEqual(graded["plan"], "held")
        self.assertTrue(graded["moved"])


class PlanTargetGradingTests(unittest.TestCase):
    """A plan with a profit target: the day's low reaching it books that profit."""

    forecast = {"reference_close": 100.0, "plan": {"skip_gap": 0.01, "stop_pct": 0.03, "target_pct": 0.03}}

    def test_target_reached_books_the_target(self):
        result = dts._plan_result(self.forecast, {"open": 100.0, "high": 101.0, "low": 96.5, "close": 99.5})
        self.assertEqual(result["plan"], "target")
        self.assertAlmostEqual(result["plan_pct"], 2.85)  # 3% less 0.15% costs, not the close's 0.5%
        self.assertEqual(result["plan_target"], 97.0)  # priced from the open

    def test_a_day_that_touched_both_counts_as_stopped(self):
        result = dts._plan_result(self.forecast, {"open": 100.0, "high": 103.2, "low": 96.0, "close": 98.0})
        self.assertEqual(result["plan"], "stopped")
        self.assertAlmostEqual(result["plan_pct"], -3.15)

    def test_neither_level_held_to_the_close(self):
        result = dts._plan_result(self.forecast, {"open": 100.0, "high": 102.0, "low": 97.5, "close": 98.0})
        self.assertEqual(result["plan"], "held")
        self.assertAlmostEqual(result["plan_pct"], 1.85)

    def test_the_target_moves_with_the_open(self):
        day = {"high": 101.0, "low": 97.4, "close": 99.0}
        result = dts._plan_result(self.forecast, {"open": 100.5, **day})
        self.assertEqual(result["plan"], "target")  # 3% below a 100.50 open is 97.485
        self.assertAlmostEqual(result["plan_target"], 97.485, places=1)
        self.assertEqual(dts._plan_result(self.forecast, {"open": 100.0, **day})["plan"], "held")  # 97.00 not reached

    def test_half_goes_at_the_target_and_the_rest_at_the_close(self):
        half = {"reference_close": 100.0, "plan": {"skip_gap": 0.012, "stop_pct": 0.028, "target_pct": 0.02, "target_share": 0.5}}
        result = dts._plan_result(half, {"open": 100.0, "high": 101.0, "low": 97.5, "close": 99.0})
        self.assertEqual(result["plan"], "target")
        self.assertAlmostEqual(result["plan_pct"], 1.35)  # half of 2% and half of 1%, less costs
        self.assertNotIn("plan_rest", result)
        # The half that is left can give the gain back again.
        self.assertAlmostEqual(dts._plan_result(half, {"open": 100.0, "high": 101.6, "low": 97.5, "close": 101.5})["plan_pct"], 0.1)
        # A target that was not reached changes nothing: all of it goes at the close.
        self.assertAlmostEqual(dts._plan_result(half, {"open": 100.0, "high": 101.0, "low": 98.5, "close": 99.0})["plan_pct"], 0.85)

    def test_a_day_that_touched_both_goes_by_what_came_first(self):
        half = {"reference_close": 100.0, "plan": {"skip_gap": 0.012, "stop_pct": 0.028, "target_pct": 0.02, "target_share": 0.5}}
        both = {"open": 100.0, "high": 103.0, "low": 97.5, "close": 99.0}
        asked = []

        def first(answer):
            return lambda stop, target: asked.append((round(stop, 2), round(target, 2))) or answer

        result = dts._plan_result(half, both, first("target"))
        self.assertEqual((result["plan"], result["plan_rest"]), ("target", "stopped"))
        self.assertAlmostEqual(result["plan_pct"], -0.55)  # half of +2%, half of -2.8%, less costs
        for answer in ("stop", None):  # where the 15-minute bars can't tell, the worse of the two counts
            result = dts._plan_result(half, both, first(answer))
            self.assertEqual(result["plan"], "stopped")
            self.assertAlmostEqual(result["plan_pct"], -2.95)
            self.assertNotIn("plan_rest", result)
        self.assertEqual(asked, [(102.8, 98.0)] * 3)
        # A day that touched one of them needs no answer.
        dts._plan_result(half, {**both, "high": 101.0}, first("stop"))
        dts._plan_result(half, {**both, "low": 99.0}, first("stop"))
        self.assertEqual(len(asked), 3)
        # A plan of the old kind closed all of it at the target.
        result = dts._plan_result(self.forecast, {"open": 100.0, "high": 103.2, "low": 96.0, "close": 98.0}, first("target"))
        self.assertEqual(result["plan"], "target")
        self.assertAlmostEqual(result["plan_pct"], 2.85)
        self.assertNotIn("plan_rest", result)

    def test_the_first_price_touched_is_read_from_15_minute_bars(self):
        def bars(*highs_and_lows):
            return pd.DataFrame(highs_and_lows, columns=["high", "low"])

        for rows, expected in (
            (bars((101, 99.5), (101, 97.9), (103, 99)), "target"),
            (bars((101, 99.5), (102.9, 99), (101, 97)), "stop"),
            (bars((101, 99.5), (103, 97), (101, 97)), None),  # both inside one bar
            (bars((101, 99.5), (101, 99)), None),
            (None, None),
        ):
            with mock.patch.object(dts, "_intraday_rows", return_value=rows) as asked:
                self.assertEqual(dts._first_touched("X.NS", date(2027, 1, 1), 102.8, 98.0), expected)
            asked.assert_called_once_with("X.NS", date(2027, 1, 1))

    def test_a_graded_sell_looks_up_its_own_share_and_day(self):
        half = {"reference_close": 100.0, "plan": {"skip_gap": 0.012, "stop_pct": 0.028, "target_pct": 0.02, "target_share": 0.5}}
        signal = {"symbol": "YESBANK", "direction": "SELL", "explanation_json": {"forecast": half}}
        bar = {"date": pd.Timestamp("2027-01-01"), "open": 100.0, "high": 103.0, "low": 97.5, "close": 99.0}
        with mock.patch.object(dts, "_first_touched", return_value="target") as asked:
            graded = dts._grade_forecast(signal, [bar], 1, benchmark_move=0.001)
        self.assertEqual(asked.call_args.args[:2], ("YESBANK.NS", date(2027, 1, 1)))
        self.assertEqual((graded["plan"], graded["plan_rest"]), ("target", "stopped"))
        self.assertIn("plan_rest", dts._OUTCOME_NOTE_KEYS)  # or the record would lose it
        # Without a date there is nothing to look up, and the stop counts.
        graded = dts._grade_forecast(signal, [{k: v for k, v in bar.items() if k != "date"}], 1, benchmark_move=0.001)
        self.assertEqual(graded["plan"], "stopped")

    def test_plans_without_a_target_ignore_the_low(self):
        plain = {"reference_close": 100.0, "plan": {"skip_gap": 0.01, "stop_pct": 0.03}}
        result = dts._plan_result(plain, {"open": 100.0, "high": 101.0, "low": 90.0, "close": 99.0})
        self.assertEqual(result["plan"], "held")
        self.assertNotIn("plan_target", result)

    def test_the_scorecard_counts_targets(self):
        signals = [{"id": f"s{i}", "symbol": f"S{i}", "direction": "SELL", "target_date": "2026-12-23",
                    "model_version": dts._engine_tag(1)} for i in range(3)]
        outcomes = [
            {"stock_signal_id": "s0", "outcome": "WIN", "realized_r": 1.0, "notes": {"moved": True, "plan": "target", "plan_pct": 2.85}},
            {"stock_signal_id": "s1", "outcome": "LOSS", "realized_r": -1.0, "notes": {"moved": False, "plan": "stopped", "plan_pct": -3.15}},
            {"stock_signal_id": "s2", "outcome": "WIN", "realized_r": 0.5, "notes": {"moved": True, "plan": "held", "plan_pct": 0.85}},
        ]

        class Query:
            def __init__(self, rows):
                self.rows = rows

            def __getattr__(self, name):
                return lambda *args, **kwargs: self

            def execute(self):
                return type("Response", (), {"data": self.rows})()

        class Client:
            def table(self, name):
                return Query(signals if name == dts.SIGNALS_TABLE else outcomes)

        with mock.patch.object(dts, "supabase", Client()):
            record = dts._live_forecast_record(1)
        self.assertEqual((record["plan"]["taken"], record["plan"]["targets"], record["plan"]["stopped"]), (3, 1, 1))
        self.assertAlmostEqual(record["sessions"][0]["plan_avg_pct"], round((2.85 - 3.15 + 0.85) / 3, 3))

        # Calls made by the engine before count too, but a list that was made
        # again before its session opened counts as it stood at the open.
        signals[:] = [
            {"id": "s0", "symbol": "S0", "direction": "SELL", "target_date": "2026-12-28", "model_version": "forecast-v4-h1"},
            {"id": "s1", "symbol": "S1", "direction": "SELL", "target_date": "2026-12-28", "model_version": "forecast-v3.1-h1"},
            {"id": "s2", "symbol": "S2", "direction": "SELL", "target_date": "2026-12-24", "model_version": "forecast-v3.1-h1"},
        ]
        outcomes[:] = [outcome for outcome in outcomes if outcome["stock_signal_id"] != "s1"]
        with mock.patch.object(dts, "supabase", Client()):
            record = dts._live_forecast_record(1)
        self.assertEqual(record["since"], "2026-12-24")
        self.assertEqual([[call["symbol"] for call in session["calls"]] for session in record["sessions"]], [["S0"], ["S2"]])


class PendingCallsTests(unittest.TestCase):
    """Which calls still need a grade. By late 2026 more than a thousand had one, and one answer holds a thousand."""

    def setUp(self):
        calls = [{"id": f"call-{i}", "target_date": f"{date(2026, 12, 31) - timedelta(days=i // 9)}"} for i in range(1300)]
        # The oldest first, as they were saved: the newest are the ones a cut answer leaves out.
        graded = [{"stock_signal_id": call["id"], "outcome": "WIN"} for call in reversed(calls[9:])]
        self.db = FakeSupabase(**{dts.SIGNALS_TABLE: calls, dts.OUTCOMES_TABLE: graded})

    def pending(self, **more):
        with mock.patch.object(dts, "supabase", self.db):
            return dts._load_pending_signals("2026-12-31", **more)

    def test_only_calls_without_a_grade_are_graded(self):
        self.assertEqual([call["id"] for call in self.pending()], [f"call-{i}" for i in range(9)])

    def test_nothing_is_left_after_that(self):
        self.db.tables[dts.OUTCOMES_TABLE] += [{"stock_signal_id": f"call-{i}", "outcome": "LOSS"} for i in range(9)]
        self.assertEqual(self.pending(), [])
        self.assertEqual(len(self.pending(include_evaluated=True)), 500)


class ScorecardRefreshTests(unittest.TestCase):
    def test_runs_on_screen_get_the_latest_scorecard(self):
        session = dts._current_session_date().isoformat()
        runs = [
            {"id": "a", "model_version": dts._engine_tag(1), "target_date": session, "summary": {"live_record": {"calls": 1}}},
            {"id": "b", "model_version": dts._engine_tag(1), "target_date": "2020-01-01", "summary": {"live_record": {"calls": 1}}},
        ]
        fresh = {"calls": 12, "sessions": [{"date": "2026-11-04"}]}
        with mock.patch.object(dts, "supabase", None), mock.patch.object(dts, "_MEMORY_RUNS", runs), \
             mock.patch.object(dts, "_live_forecast_record", side_effect=lambda h: fresh if h == 1 else None):
            self.assertEqual(dts._refresh_live_records(), 1)
        self.assertEqual(runs[0]["summary"]["live_record"], fresh)
        self.assertEqual(runs[1]["summary"]["live_record"], {"calls": 1})  # an old run is left as it was


if __name__ == "__main__":
    unittest.main()
