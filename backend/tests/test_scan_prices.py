"""The five-year price files that a rule is tested on across many shares."""
import contextlib
import io
import unittest
from datetime import date
from unittest import mock

import numpy as np
import pandas as pd

from app.services import scan_prices
from app.services.price_rescaling import rescale_history

DAYS = pd.bdate_range("2025-01-01", periods=80)


def bars(first, days=DAYS, factor=1.01):
    """A price that moves by the same step each day."""
    close = first * factor ** np.arange(len(days))
    return pd.DataFrame({"Open": close * 0.999, "High": close * 1.02, "Low": close * 0.98, "Close": close, "Adj Close": close / 2, "Volume": 1000}, index=days)


def download(**shares):
    """What yfinance gives for several tickers: one block of columns each, empty where a share had no day."""
    frame = pd.concat({f"{name}.NS": table for name, table in shares.items()}, axis=1)
    return frame.rename_axis(index="Date")


class ScanPriceTests(unittest.TestCase):
    def setUp(self):
        self.stored = {}
        self.opened = []

        def read(path):
            self.opened.append(path)
            return self.stored.get(path)

        self.yahoo = download(A=bars(100), B=bars(50), C=bars(10, DAYS[10:]))
        for patch in (
            mock.patch.object(scan_prices, "_store", lambda name, payload: self.stored.__setitem__(f"scan/{name}", payload)),
            mock.patch.object(scan_prices.price_store, "_download", read),
            mock.patch.object(scan_prices.yf, "download", lambda tickers, **options: self.yahoo),
            mock.patch.multiple(scan_prices, PER_FILE=2, _index=None, _files={}),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            patch.__enter__()
            self.addCleanup(patch.__exit__, None, None, None)

    def forget(self):
        scan_prices._index = None
        self.opened.clear()

    def test_what_is_packed_comes_back(self):
        result = scan_prices.pack(["A.NS", "B.NS", "C.NS"])
        self.assertEqual((result["shares"], result["files"], result["to"]), (3, 2, str(DAYS[-1].date())))
        self.assertEqual(scan_prices.packed_to(), DAYS[-1].date())
        got = scan_prices.packed_prices(["A.NS", "C.NS"])
        self.assertEqual({ticker: len(frame) for ticker, frame in got.items()}, {"A.NS": 80, "C.NS": 70})
        frame = got["C.NS"]
        self.assertEqual(list(frame.columns), ["date", "open", "high", "low", "close", "volume"])
        self.assertEqual((frame.index[0], frame["date"].iloc[0], frame["date"].iloc[-1]), (0, DAYS[10], DAYS[-1]))
        # Dividends stay in the price: the close, not the adjusted one, as in the shares' own files.
        np.testing.assert_allclose(frame["close"], bars(10, DAYS[10:])["Close"], rtol=1e-6)
        self.assertTrue((frame.dtypes.drop("date") == "float64").all())

    def test_only_the_files_that_are_needed_are_opened_and_only_once(self):
        scan_prices.pack(["A.NS", "B.NS", "C.NS"])
        self.forget()
        for _ in range(2):
            self.assertEqual(set(scan_prices.packed_prices(["A.NS", "B.NS", "NOBODY.NS"])), {"A.NS", "B.NS"})
        self.assertEqual(self.opened, ["scan/index.json", "scan/1.parquet"])

    def test_without_files_there_is_nothing(self):
        self.assertEqual((scan_prices.packed_prices(["A.NS"]), scan_prices.packed_to()), ({}, None))
        self.forget()
        with mock.patch.object(scan_prices.price_store, "_download", side_effect=RuntimeError("HTTP 500")):
            self.assertEqual(scan_prices.packed_prices(["A.NS"]), {})

    def test_a_share_that_yahoo_does_not_have_is_left_out(self):
        self.assertEqual(scan_prices.pack(["A.NS", "GONE.NS", "C.NS"])["shares"], 2)
        self.yahoo = download(A=bars(100), NEW=bars(5, DAYS[-20:]))  # listed for a month
        self.assertEqual(scan_prices.pack(["A.NS", "NEW.NS"])["shares"], 1)

    def test_nothing_is_stored_when_yahoo_has_nothing_newer(self):
        scan_prices.pack(["A.NS", "B.NS", "C.NS"])
        before = dict(self.stored)
        self.yahoo = self.yahoo.iloc[:-1]  # after midnight the newest close is empty
        self.assertIsNone(scan_prices.pack(["A.NS", "B.NS", "C.NS"], newer_than=DAYS[-1].date()))
        self.assertEqual(self.stored, before)
        self.assertIsNotNone(scan_prices.pack(["A.NS", "B.NS", "C.NS"], newer_than=date(2025, 1, 2)))

    def test_no_prices_at_all_are_an_error_and_leave_the_index(self):
        scan_prices.pack(["A.NS"])
        before = self.stored["scan/index.json"]
        self.yahoo = self.yahoo.iloc[:0]
        with self.assertRaises(RuntimeError):
            scan_prices.pack(["A.NS"])
        self.assertEqual(self.stored["scan/index.json"], before)

    def test_prices_from_before_a_demerger_are_on_todays_scale(self):
        table = bars(100, factor=1.0)
        table.iloc[40:, :5] /= 2  # opens at half the price and stays there
        self.yahoo = download(A=table)
        scan_prices.pack(["A.NS"])
        close = scan_prices.packed_prices(["A.NS"])["A.NS"]["close"]
        self.assertLess(close.max() / close.min(), 1.01)
        own = table.rename(columns=str.lower).rename_axis("date").reset_index()
        np.testing.assert_allclose(close, rescale_history(own)["close"], rtol=1e-6)


if __name__ == "__main__":
    unittest.main()
