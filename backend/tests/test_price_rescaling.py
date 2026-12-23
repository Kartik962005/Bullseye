"""A demerger, bonus or split Yahoo leaves unadjusted must not distort the screener or the stock page."""
import unittest
import unittest.mock

import numpy as np
import pandas as pd

from app.services import data_service as ds
from app.services import screener_service as ss
from app.services import stock_ai_service as sai
from app.services.price_rescaling import rescale_history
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
                self.assertEqual(want["high_52_week"], round(true["high"].tail(252).max(), 4))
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
        true, seen = (sai._prepare_df(frame) for frame in demerged({160: 0.3742}, sessions=760))
        instruction = {"target_stock": "S1.NS", "ai_context_summary": ""}
        want, got = dict(sai._market_context(true)), dict(sai._market_context(seen))
        self.assertEqual(got, want)
        self.assertTrue({"52-week high", "1 year %", "vs SMA 200", "Biggest one-day fall (1y)"} <= set(got))
        self.assertEqual(sai._handle_technical_analysis(instruction, seen), sai._handle_technical_analysis(instruction, true))


if __name__ == "__main__":
    unittest.main()
