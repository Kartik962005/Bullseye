"""A demerger, bonus or split Yahoo leaves unadjusted must not distort the screener or the stock page."""
import unittest
import unittest.mock

import numpy as np
import pandas as pd

from app.services import data_service as ds
from app.services import screener_service as ss
from app.services import share_lookup
from app.services import stock_ai_service as sai
from app.services.price_rescaling import one_bar_a_day, rescale_history
from scripts import build_snapshot

PRICES = ["open", "high", "low", "close"]


def prices(seed=1, sessions=380, end="2026-12-22", drift=0.0005):
    rng = np.random.default_rng(seed)
    close = 200 * np.cumprod(1 + rng.normal(drift, 0.015, sessions))
    open_ = close * (1 + rng.normal(0, 0.003, sessions))
    return pd.DataFrame({
        "date": pd.bdate_range(end=end, periods=sessions),
        "open": open_,
        "high": np.maximum(open_, close) * (1 + rng.uniform(0.001, 0.01, sessions)),
        "low": np.minimum(open_, close) * (1 - rng.uniform(0.001, 0.01, sessions)),
        "close": close,
        "volume": rng.integers(100_000, 1_000_000, sessions).astype(float),
    })


def demerged(breaks, **kwargs):
    """A stock's true history, and as Yahoo shows it: {sessions ago: what a share is worth after / before}."""
    true = prices(**kwargs)
    for ago in breaks:  # each opens where it last closed, so the true history is known exactly
        i = len(true) - ago
        true.loc[i, "open"] = true.loc[i - 1, "close"]
        true.loc[i, "high"], true.loc[i, "low"] = true.loc[i, PRICES].max(), true.loc[i, PRICES].min()
    seen = true.copy()
    for ago, worth in breaks.items():
        seen.loc[: len(seen) - ago - 1, PRICES] /= worth
    return true, seen


def opening_at(day, step, zone=None):
    """A stock that opens that day at this multiple of its last close and stays there."""
    bars = prices(end=day, sessions=120)
    bars.loc[bars.index[-1], PRICES] = bars["close"].iloc[-2] * step
    bars["date"] = bars["date"].dt.tz_localize(zone)
    return bars


class WhichSharesTests(unittest.TestCase):
    def test_a_jump_in_new_york_is_no_split(self):
        jumped = opening_at("2026-11-23", 1.33)
        with unittest.mock.patch.object(ds, "get_historical_data", return_value=jumped):
            self.assertIs(ds.get_rescaled_history("NVDA"), jumped)
            self.assertAlmostEqual(ds.get_rescaled_history("VEDL.NS")["close"].iloc[-2], jumped["open"].iloc[-1])
        with unittest.mock.patch.object(ds, "_fetch_yahoo_chart_data", return_value=jumped), unittest.mock.patch.object(ds, "_chart_cache", {}):
            drawn = ds.get_chart_data("NVDA", "max")["close"]
            self.assertAlmostEqual(drawn.iloc[-1] / drawn.iloc[-2], 1.33, places=2)


class RescaleHistoryTests(unittest.TestCase):
    def test_a_weekend_session_yahoo_leaves_out_is_not_a_demerger(self):
        # Moves over the Budget and Muhurat Sundays of 2026: Biofil Chemicals and Transworld.
        for day, step in (("2026-02-02", 1.3329), ("2026-02-02", 0.70), ("2026-11-09", 1.2404)):
            with self.subTest(day=day, step=step):
                bars = opening_at(day, step)
                self.assertIs(rescale_history(bars), bars)
        # The same Monday cannot explain a 1:2 split, nor an ordinary one Genesys's rights issue.
        for day, step in (("2026-02-02", 0.5), ("2026-07-27", 0.6988)):
            with self.subTest(day=day, step=step):
                bars = opening_at(day, step)
                self.assertAlmostEqual(rescale_history(bars)["close"].iloc[-2], bars["open"].iloc[-1])

    def test_dates_with_a_timezone_count_the_same_sessions(self):
        plain, zoned = opening_at("2026-07-27", 0.6988), opening_at("2026-07-27", 0.6988, "Asia/Kolkata")
        pd.testing.assert_frame_equal(rescale_history(zoned)[PRICES], rescale_history(plain)[PRICES], check_exact=True)
        self.assertIsNot(rescale_history(zoned), zoned)

    def test_volumes_change_only_when_asked(self):
        true, seen = demerged({100: 0.4})
        pd.testing.assert_series_equal(rescale_history(seen)["volume"], true["volume"], check_exact=True)
        divided = rescale_history(seen, volumes=True)["volume"] / true["volume"]
        self.assertTrue(np.allclose(divided, np.where(true.index < len(true) - 100, 1 / 0.4, 1.0)))


def as_download(frames):
    """Frames in the shape yf.download gives for several stocks."""
    return pd.concat({t: f.set_index("date").rename(columns=str.title).rename_axis("Date") for t, f in frames.items()}, axis=1)


class ScreenerTests(unittest.TestCase):
    def snapshot(self, frames):
        with unittest.mock.patch.object(build_snapshot, "_download_ohlcv", return_value=as_download(frames)):
            return build_snapshot._technical_rows_for_batch([{"ticker": t} for t in frames], "18mo")

    def test_a_demerged_stock_gets_the_figures_of_its_true_history(self):
        for breaks in ({160: 0.3742}, {160: 1.5}, {160: 0.3742, 230: 1.5}, {5: 0.2}):
            with self.subTest(breaks=breaks):
                true, seen = demerged(breaks)
                rows = self.snapshot({"TRUE.NS": true, "SEEN.NS": seen})
                want, got = rows["TRUE.NS"], rows["SEEN.NS"]
                self.assertEqual(set(got), set(want))
                for name, value in want.items():
                    if isinstance(value, float):
                        self.assertAlmostEqual(got[name], value, places=3, msg=name)
                    else:
                        self.assertEqual(got[name], value, msg=name)
                self.assertEqual(want["high_52_week"], round(true.loc[true["date"] >= "2025-12-22", "high"].max(), 4))
                self.assertGreater(abs(seen["close"].tail(200).mean() / want["sma200"] - 1), 0.05)
                self.assertEqual(got["latest_close"], seen["close"].iloc[-1])  # today's price is Yahoo's own

    def test_a_demerged_stock_near_its_high_passes_the_near_high_screen(self):
        _, seen = demerged({160: 0.3742}, drift=0.003)  # it has risen steadily since
        frame = ss._ticker_frame(as_download({"SEEN.NS": seen}), "SEEN.NS")
        rules = ss._parse_rules("stocks near 52 week high")
        self.assertTrue(ss._passes_extra_rules(frame, rules))
        self.assertFalse(ss._passes_extra_rules(seen, rules))

    def test_a_stock_without_breaks_gets_exactly_the_same_figures(self):
        frames = {f"S{i}.NS": prices(seed=i) for i in range(6)}
        frames["NEW.NS"] = prices(seed=7, sessions=70)
        frames["GONE.NS"] = prices(seed=8).assign(**{name: np.nan for name in PRICES})
        got = self.snapshot(frames)
        with unittest.mock.patch.object(ss, "rescale_history", side_effect=lambda bars: bars):
            self.assertEqual(got, self.snapshot(frames))
        self.assertEqual(set(got), set(frames) - {"GONE.NS"})


class StockPageTests(unittest.TestCase):
    def summary(self, bars, nse=None):
        """What the stock page shows, where Yahoo's own 52-week figures are 999 and 1."""
        history = bars.set_index("date").rename(columns=str.title).rename_axis("Date")
        stock = unittest.mock.Mock(info={"fiftyTwoWeekHigh": 999.0, "fiftyTwoWeekLow": 1.0}, fast_info={})
        stock.history.return_value = history.tz_localize("Asia/Kolkata") if len(history) else pd.DataFrame()
        for table in ("quarterly_income_stmt", "income_stmt", "balance_sheet", "cashflow", "quarterly_financials", "financials"):
            setattr(stock, table, pd.DataFrame())
        with unittest.mock.patch.object(ds.yf, "Ticker", return_value=stock), \
             unittest.mock.patch.object(ds, "get_nse_quote_data", return_value=nse or {}), \
             unittest.mock.patch.object(ds, "_fundamentals_cache", {}):
            return ds.get_fundamentals_data("S1.NS")["summary"]

    def test_a_demerged_stock_gets_the_years_high_and_low_on_todays_scale(self):
        true, seen = (frame.tail(250).reset_index(drop=True) for frame in demerged({160: 0.3742}))
        for nse in ({}, {"high_52_week": 999.0, "low_52_week": 1.0}):
            with self.subTest(nse=nse):
                got = self.summary(seen, nse)
                self.assertAlmostEqual(got["high_52_week"], true["high"].max(), places=3)
                self.assertAlmostEqual(got["low_52_week"], true["low"].min(), places=3)
                self.assertEqual(got["current_price"], round(seen["close"].iloc[-1], 4))

    def test_without_a_break_the_ready_made_figures_stay(self):
        for bars in (prices(sessions=250), prices().iloc[:0]):
            got = self.summary(bars)
            self.assertEqual((got["high_52_week"], got["low_52_week"]), (999.0, 1.0))
            got = self.summary(bars, {"high_52_week": 321.0, "low_52_week": 123.0})
            self.assertEqual((got["high_52_week"], got["low_52_week"]), (321.0, 123.0))

    def test_the_question_box_answers_from_the_same_history(self):
        true, seen = demerged({160: 0.3742}, sessions=760)
        with unittest.mock.patch.object(ds, "get_historical_data", return_value=seen):
            seen = ds.get_rescaled_history("S1.NS", days=1095)
        true, seen = share_lookup.prepared(true), share_lookup.prepared(seen)
        want, got = dict(sai._market_context(true)), dict(sai._market_context(seen))
        self.assertEqual(got, want)
        self.assertTrue({"52-week high", "1 year %", "200-day average price", "Biggest one-day fall (1y)"} <= set(got))
        self.assertEqual(share_lookup.technical("S1.NS", seen), share_lookup.technical("S1.NS", true))


def yahoo_answer(bars, *, price=None, traded=None, opens_at="03:45"):
    """Yahoo's chart answer for these bars, stamped at the opening bell as it does."""
    stamps = [int(pd.Timestamp(f"{day.date()} {opens_at}", tz="UTC").timestamp()) for day in bars["date"]]
    last = stamps[-1] if traded is None else int(pd.Timestamp(traded, tz="UTC").timestamp())
    quote = {name: [None if pd.isna(value) else float(value) for value in bars[name]] for name in (*PRICES, "volume")}
    result = {"meta": {"gmtoffset": 19800, "regularMarketPrice": price, "regularMarketTime": last}, "timestamp": stamps, "indicators": {"quote": [quote]}}
    return unittest.mock.Mock(json=lambda: {"chart": {"result": [result], "error": None}}, raise_for_status=lambda: None)


class PriceHistoryTests(unittest.TestCase):
    def fetch(self, bars, range_key="1y", interval="1d", **meta):
        with unittest.mock.patch.object(ds.requests, "get", return_value=yahoo_answer(bars, **meta)) as get:
            frame = ds._fetch_yahoo_chart_data("S1.NS", range_key, interval)
        self.asked = get.call_args.kwargs["params"]
        return frame

    def test_the_close_yahoo_leaves_out_at_night_is_filled_in(self):
        # From midnight to about 07:30 IST the newest bar has no close; the header has the last price.
        bars = prices(sessions=60)
        bars.loc[bars.index[-1], "close"] = np.nan
        self.assertEqual(self.fetch(bars, price=123.45, traded="2026-12-22 10:00")["close"].iloc[-1], 123.45)
        # The price of another day is not that day's close.
        frame = self.fetch(bars, price=123.45, traded="2026-12-21 10:00")
        self.assertEqual(frame["date"].iloc[-1].date().isoformat(), "2026-12-21")

    def test_a_day_that_is_stored_twice_counts_once(self):
        bars = prices(sessions=6)
        again = bars.iloc[1:4].assign(date=lambda frame: frame["date"] + pd.Timedelta("3h45min"), close=1.0)
        both = pd.concat([bars, again]).sort_values("date").reset_index(drop=True)
        single = one_bar_a_day(both)
        self.assertEqual(len(single), 6)
        self.assertEqual(list(single["close"].iloc[1:4]), [1.0] * 3)  # the later stamp: the day's final bar
        self.assertIs(one_bar_a_day(bars), bars)

    def test_the_longest_range_is_asked_for_by_date(self):
        # Asked for "max" Yahoo sends a bar a month; from the first day on, a bar a day.
        self.fetch(prices(sessions=60), range_key="max", price=1.0)
        self.assertEqual((self.asked["period1"], "range" in self.asked), (0, False))
        self.fetch(prices(sessions=60), price=1.0)
        self.assertEqual((self.asked["range"], "period1" in self.asked), ("1y", False))


class QuoteTests(unittest.TestCase):
    def quote(self, closes, *, price, traded):
        """The price shown for five sessions to Thursday 24 Dec 2026 and this header."""
        bars = pd.DataFrame({"date": pd.to_datetime(["2026-12-18", "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]), "close": closes, "volume": 1.0})
        bars = bars.assign(open=bars["close"], high=bars["close"], low=bars["close"])
        with unittest.mock.patch.object(ds.requests, "get", return_value=yahoo_answer(bars, price=price, traded=traded)), \
             unittest.mock.patch.object(ds, "_quote_cache", {}):
            return ds._fetch_quote_from_chart_api("S1.NS")

    def test_the_price_its_day_and_its_move(self):
        got = self.quote([90, 95, 98, 100, 110], price=110.0, traded="2026-12-24 10:00")
        self.assertEqual(got, {"price": 110.0, "change_percent": 10.0, "day": "2026-12-24"})

    def test_at_night_the_last_bar_has_no_close_yet(self):
        got = self.quote([90, 95, 98, 100, None], price=110.0, traded="2026-12-24 10:00")
        self.assertEqual(got, {"price": 110.0, "change_percent": 10.0, "day": "2026-12-24"})

    def test_a_header_stuck_on_an_old_trade_is_not_believed(self):
        # HEG was shown at 248.50, its price of 21 September, when it had closed at 323.25.
        got = self.quote([362.1, 340, 335.2, 330.1, 323.25], price=248.5, traded="2026-09-21 09:59")
        self.assertEqual(got, {"price": 323.25, "change_percent": -2.08, "day": "2026-12-24"})


class ChartTests(unittest.TestCase):
    def chart(self, bars, range_key):
        with unittest.mock.patch.object(ds, "_chart_cache", {}), unittest.mock.patch.object(ds, "_fetch_yahoo_chart_data", return_value=bars), \
             unittest.mock.patch.object(ds, "get_historical_data", return_value=bars):
            return ds.get_chart_data("S1.NS", range_key)

    def test_a_demerger_is_no_crash(self):
        # On 30 Apr 2026 Vedanta's line fell from 774 to 290; nobody lost that money.
        true, seen = demerged({160: 0.3742})
        for range_key in ("1y", "max"):
            with self.subTest(range_key=range_key):
                line = self.chart(seen, range_key)
                np.testing.assert_allclose(line["close"], true["close"], atol=1e-3)
                self.assertEqual(line["close"].iloc[-1], round(seen["close"].iloc[-1], 4))

    def test_many_years_come_as_a_bar_a_week(self):
        bars = prices(sessions=2000)
        line = self.chart(bars, "max")
        self.assertLess(len(line), 420)
        self.assertEqual(line["date"].iloc[-1], bars["date"].iloc[-1])
        self.assertEqual(line["high"].max(), round(bars["high"].max(), 4))
        self.assertAlmostEqual(line["volume"].sum(), bars["volume"].sum())
        week = bars[bars["date"].dt.to_period("W") == line["date"].iloc[5].to_period("W")]
        self.assertEqual(
            (line["open"].iloc[5], line["close"].iloc[5], line["low"].iloc[5]),
            (round(week["open"].iloc[0], 4), round(week["close"].iloc[-1], 4), round(week["low"].min(), 4)),
        )

    def test_a_holiday_yahoo_fills_with_an_old_price_is_left_out(self):
        # 28 July 2005, a holiday, has Reliance at 218 between two days at 50, with no volume.
        bars = prices(sessions=400)
        bars.loc[200, PRICES], bars.loc[200, "volume"] = 999.0, 0
        bars.loc[300, "volume"] = 0  # an ordinary day without a trade stays
        line = self.chart(bars, "max")
        self.assertEqual((len(line), line["high"].max() < 999), (399, True))


if __name__ == "__main__":
    unittest.main()
