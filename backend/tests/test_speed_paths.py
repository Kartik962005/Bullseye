import time
import unittest
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from app.services import data_service as ds
from app.strategies.nlp_backtester import _run_crossover, _run_stop_loss, _run_target_exit, columns_used

IST = timezone(timedelta(hours=5, minutes=30))


class HolidayAwareCacheTests(unittest.TestCase):
    def tearDown(self):
        ds._observed_session.update(date=None, ts=0.0)

    def test_weekday_gap_counts_as_missing_without_knowledge(self):
        # Sunday 4 Oct 2026; cache ends Thursday 1 Oct, Friday 2 Oct looks missing.
        sunday = datetime(2026, 10, 4, 12, tzinfo=IST)
        self.assertEqual(ds._sessions_missing(pd.Timestamp("2026-10-01"), now=sunday), 1)

    def test_holiday_learned_from_a_refresh_is_not_missing(self):
        # A Yahoo refresh showed 1 Oct is the newest bar (2 Oct was Gandhi Jayanti).
        ds._note_latest_bar(pd.Timestamp("2026-10-01"))
        sunday = datetime(2026, 10, 4, 12, tzinfo=IST)
        self.assertEqual(ds._sessions_missing(pd.Timestamp("2026-10-01"), now=sunday), 0)
        # An older cache is still stale.
        self.assertGreater(ds._sessions_missing(pd.Timestamp("2026-09-29"), now=sunday), 0)

    def test_learned_session_expires(self):
        ds._observed_session.update(date=pd.Timestamp("2026-10-01"), ts=time.time() - 7 * 3600)
        sunday = datetime(2026, 10, 4, 12, tzinfo=IST)
        self.assertEqual(ds._sessions_missing(pd.Timestamp("2026-10-01"), now=sunday), 1)


class StatementLineTests(unittest.TestCase):
    def table(self, labels):
        values = range(len(labels))
        return pd.DataFrame({pd.Timestamp("2026-03-31"): values, pd.Timestamp("2025-03-31"): values}, index=pd.Index(labels))

    def test_the_lines_people_read_come_first_and_the_rest_stays_out(self):
        df = self.table(["Tax Effect Of Unusual Items", "Net Income", "Tax Rate For Calcs", "Operating Income", "Operating Revenue", "Pretax Income"])
        got = ds._statement_to_table(df, lines=ds._INCOME_LINES)
        self.assertEqual([row["label"] for row in got["rows"]], ["Operating Revenue", "Operating Income", "Pretax Income", "Net Income"])
        self.assertEqual(got["columns"], ["Mar 2026", "Mar 2025"])
        self.assertEqual(got["rows"][0]["values"], [4, 4])

    def test_a_statement_with_other_line_names_is_shown_as_it_came(self):
        df = self.table(["Premiums Earned", "Claims Paid", "Net Income"])
        got = ds._statement_to_table(df, max_rows=2, lines=ds._INCOME_LINES)
        self.assertEqual([row["label"] for row in got["rows"]], ["Premiums Earned", "Claims Paid"])


class PriceFrameCacheTests(unittest.TestCase):
    def test_expired_frames_go_first_then_the_oldest_past_the_limit(self):
        frame = pd.DataFrame({"close": [1.0]})
        cache = {"OLD.NS": {"df": frame, "ts": time.time() - 7200}, "A.NS": {"df": frame, "ts": time.time() - 30}}
        ds._cache_frame(cache, "B.NS", frame, ttl=3600, limit=2)
        self.assertEqual(set(cache), {"A.NS", "B.NS"})  # the expired frame is dropped
        ds._cache_frame(cache, "C.NS", frame, ttl=3600, limit=2)
        self.assertEqual(set(cache), {"B.NS", "C.NS"})  # then the oldest, to stay under the limit

    def test_the_cache_keeps_its_own_copy(self):
        frame = pd.DataFrame({"close": [1.0]})
        cache: dict = {}
        ds._cache_frame(cache, "A.NS", frame, ttl=3600, limit=5)
        frame.loc[0, "close"] = 9.0
        self.assertEqual(cache["A.NS"]["df"].loc[0, "close"], 1.0)


class RsiTests(unittest.TestCase):
    def test_the_nightly_table_shows_the_rsi_of_charting_sites(self):
        import ta

        from app.services.screener_service import _technical_metrics

        rng = np.random.default_rng(4)
        close = pd.Series(200 * np.exp(np.cumsum(rng.normal(0, 0.02, 260))))
        # Two weeks of small falls: a plain 14-day average would drop to 0.
        close = pd.concat([close, close.iloc[-1] * pd.Series(0.997 ** np.arange(1, 16))], ignore_index=True)
        frame = pd.DataFrame({
            "date": pd.bdate_range(end="2026-12-24", periods=len(close)),
            "open": close, "high": close * 1.01, "low": close * 0.99, "close": close, "volume": 1000.0,
        })
        shown = _technical_metrics(frame, 30)["rsi14"]
        self.assertAlmostEqual(shown, float(ta.momentum.rsi(close, window=14).iloc[-1]), delta=0.05)
        self.assertGreater(shown, 5)


class ColumnsUsedTests(unittest.TestCase):
    def test_columns_and_aliases(self):
        self.assertEqual(
            columns_used("(df['SMA_50'] > df['SMA_200']) & (df['rsi'] < 30)", 'df["MACD_hist"] > 0'),
            {"SMA_50", "SMA_200", "RSI_14", "MACD_hist"},
        )
        self.assertEqual(columns_used(None, ""), set())


def _frame(closes, highs=None, lows=None):
    n = len(closes)
    closes = np.asarray(closes, dtype=float)
    return pd.DataFrame({
        "date": pd.bdate_range("2024-01-01", periods=n),
        "open": closes,
        "close": closes,
        "high": np.asarray(highs if highs is not None else closes, dtype=float),
        "low": np.asarray(lows if lows is not None else closes, dtype=float),
        "day_return": pd.Series(closes).pct_change().fillna(0).to_numpy() * 100,
    })


class RunnerTests(unittest.TestCase):
    """Known answers for the array-based simulators."""

    def test_crossover_enters_and_exits_on_signals(self):
        df = _frame([100, 100, 100, 90, 95, 110, 120, 118])
        trades, open_trade = _run_crossover(df, "df['close'] < 95", "df['close'] > 115")
        self.assertEqual(len(trades), 1)
        self.assertEqual((trades[0]["buy_price"], trades[0]["sell_price"]), (90.0, 120.0))
        self.assertIsNone(open_trade)

    def test_target_exit_hits_target(self):
        df = _frame([100, 100, 100, 101, 104, 103], highs=[100, 100, 100, 102, 106, 104])
        trades, _ = _run_target_exit(df, "df['day_return'] < 0.5", 5, "up")
        self.assertEqual(trades[0]["sell_price"], 105.0)

    def test_trailing_stop_follows_the_peak(self):
        closes = [100, 100, 100, 110, 120, 113, 108]
        df = _frame(closes, highs=closes, lows=closes)
        trades, _ = _run_stop_loss(df, "df['close'] == 100", 5, trailing=True)
        # Bought at 100 on the 3rd bar, peak 120, 5% trailing stop at 114 hit on 113.
        first = trades[0]
        self.assertEqual(first["buy_price"], 100.0)
        self.assertEqual(first["sell_price"], 114.0)

    def test_open_position_reported(self):
        df = _frame([100, 100, 100, 101, 102, 103])
        trades, open_trade = _run_crossover(df, "df['close'] == 100", "df['close'] > 200")
        self.assertEqual(trades, [])
        self.assertEqual(open_trade["current_price"], 103.0)


if __name__ == "__main__":
    unittest.main()
