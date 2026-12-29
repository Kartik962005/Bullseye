"""The Stocks table moved on to the day's close, without touching the network."""
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest import mock

from app.services import closing_prices as cp

IST = timezone(timedelta(hours=5, minutes=30))
DAY = date(2026, 12, 24)  # a Thursday


def sessions(count, last=DAY):
    """The last `count` weekdays, oldest first."""
    days = []
    while len(days) < count:
        if last.weekday() < 5:
            days.append(last)
        last -= timedelta(days=1)
    return days[::-1]


def answer(closes, *, last=DAY, traded=None, symbol="ABC.NS", **meta):
    """Yahoo's light call for one share whose newest session is the last of these closes."""
    days = sessions(len(closes), last)
    stamps = [int(datetime(d.year, d.month, d.day, 9, 15, tzinfo=IST).timestamp()) for d in days]
    traded = traded or datetime(last.year, last.month, last.day, 15, 30, tzinfo=IST)
    return {
        "symbol": symbol,
        "response": [{
            "meta": {"gmtoffset": 19800, "regularMarketPrice": closes[-1], "regularMarketTime": int(traded.timestamp()),
                     "regularMarketDayHigh": closes[-1] + 1, "regularMarketDayLow": closes[-1] - 1, "regularMarketVolume": 3000, **meta},
            "timestamp": stamps,
            "indicators": {"quote": [{"close": list(closes)}]},
        }],
    }


def stored(closes, *, last=date(2026, 12, 23), ticker="ABC.NS", **changes):
    """A row the full build made from these closes."""
    _, figures = cp._figures([day.toordinal() for day in sessions(len(closes), last)], list(closes), 2)
    row = {
        "ticker": ticker, "symbol": ticker[:-3], "price": closes[-1], "latest_date": last.isoformat(), "atr14": 2.0, "vwap10": closes[-1],
        "high_52w": max(closes), "low_52w": min(closes), "volume_sma20": 1000.0, "dividend_yield": 2.0, "enterprise_value": None,
        "total_debt": None, "total_cash": None, "trailing_pe": 20.0, "forward_pe": None, "price_to_book": 3.0, "market_cap": 1e9, "market_cap_cr": 100.0,
        "rsi14": figures.get("rsi14"), **{name: figures.get(name) for name in cp._LEVELS},
        **{name: (figures[name] - 1) * 100 if name in figures else None for name in cp._RETURNS},
    }
    return {**row, **changes}


WAVE = [100 + (i % 7) - (i % 3) + i / 10 for i in range(300)]


class MovedRowTests(unittest.TestCase):
    def test_a_row_moves_on_to_the_close_as_the_full_build_would_make_it(self):
        row = cp.moved_row(stored(WAVE[:-1]), answer(WAVE), DAY)
        truth = stored(WAVE, last=DAY)
        for name in ("price", "rsi14", *cp._LEVELS, *cp._RETURNS):
            self.assertAlmostEqual(row[name], truth[name], places=3, msg=name)
        self.assertEqual(row["latest_date"], "2026-12-24")
        self.assertEqual(row["previous_close"], round(WAVE[-2], 4))
        self.assertAlmostEqual(row["change_pct"], (WAVE[-1] / WAVE[-2] - 1) * 100, places=3)
        self.assertEqual((row["high_52w"], row["low_52w"]), (max(*WAVE, WAVE[-1] + 1), min(WAVE)))
        self.assertEqual((row["latest_volume"], row["volume_sma20"], row["vol_ratio"]), (3000, 1100.0, 2.7273))
        self.assertIsNone(row["gap_pct"])  # yesterday's gap is not today's

    def test_figures_that_hang_on_the_price_move_with_it(self):
        row = cp.moved_row(stored([100.0] * 60 + [101.0, 100.0], enterprise_value=1.2e9), answer([100.0] * 60 + [101.0, 100.0, 110.0]), DAY)
        self.assertEqual((row["trailing_pe"], row["price_to_book"], row["market_cap_cr"]), (22.0, 3.3, 110.0))
        self.assertAlmostEqual(row["dividend_yield"], 2 / 1.1, places=4)
        self.assertAlmostEqual(row["enterprise_value"], 1.3e9, places=0)  # the debt did not change
        self.assertIsNone(row["forward_pe"])

    def test_the_basis_of_the_stored_figures_is_kept(self):
        # The full build carries a demerger back: its averages and returns are then not those of the plain closes.
        row = cp.moved_row(stored(WAVE[:-1], sma200=90.0, ret_1y=50.0), answer(WAVE), DAY)
        old, new = cp._figures([day.toordinal() for day in sessions(len(WAVE))], WAVE, len(WAVE) - 1)
        self.assertAlmostEqual(row["sma200"], 90 * new["sma200"] / old["sma200"], places=3)
        self.assertAlmostEqual(row["ret_1y"], (1.5 * new["ret_1y"] / old["ret_1y"] - 1) * 100, places=3)

    def test_after_a_bonus_issue_the_stored_prices_move_to_the_new_scale(self):
        halved = [close / 2 for close in WAVE]  # one for one: Yahoo has halved every earlier close
        row = cp.moved_row(stored(WAVE[:-1]), answer(halved), DAY)
        truth = stored(halved, last=DAY)
        for name in cp._LEVELS:
            self.assertAlmostEqual(row[name], truth[name], places=3, msg=name)
        self.assertAlmostEqual(row["trailing_pe"], 20 * WAVE[-1] / WAVE[-2], places=3)
        self.assertAlmostEqual(row["low_52w"], min(WAVE) / 2, places=3)
        self.assertEqual(row["atr14"], 1.0)

    def test_a_young_company_gets_no_figures_of_a_year(self):
        # Listed 40 days ago: an average of 40 days is not one of 50, and there is no year to look back on.
        young = WAVE[:41]
        row = cp.moved_row(stored(young[:-1]), answer(young), DAY)
        self.assertEqual({name for name in (*cp._LEVELS, *cp._RETURNS) if row[name] is not None}, {"sma20", "ema20", "ret_1w", "ret_1m"})
        self.assertIsNotNone(row["rsi14"])
        # Its fiftieth day brings the 50-day average.
        self.assertAlmostEqual(cp.moved_row(stored(WAVE[:49]), answer(WAVE[:50]), DAY)["sma50"], sum(WAVE[:50]) / 50, places=3)

    def test_a_demerger_waits_for_the_full_build(self):
        self.assertIsNone(cp.moved_row(stored(WAVE[:-1]), answer([*WAVE[:-1], WAVE[-1] * 0.4]), DAY))

    def test_a_share_that_did_not_trade_that_day_stays_as_it_was(self):
        self.assertIsNone(cp.moved_row(stored(WAVE[:-1]), answer(WAVE[:-1], last=date(2026, 12, 23)), DAY))
        self.assertIsNone(cp.moved_row(stored(WAVE[:-1]), {}, DAY))
        self.assertIsNone(cp.moved_row(stored(WAVE[:-1]), answer(WAVE, regularMarketPrice=None), DAY))

    def test_a_header_stuck_on_an_old_trade_is_not_believed(self):
        # 24 Dec 2026: HEG's said 248.50, from 21 September; its closes went on to 323.25.
        stuck = answer(WAVE, traded=datetime(2026, 9, 21, 15, 29, tzinfo=IST), regularMarketPrice=500.0, regularMarketDayHigh=501.0)
        row = cp.moved_row(stored(WAVE[:-1]), stuck, DAY)
        self.assertEqual((row["price"], row["latest_date"], row["high_52w"]), (round(WAVE[-1], 4), "2026-12-24", max(WAVE)))
        self.assertIsNone(row["latest_volume"])  # that day's volume is not known
        self.assertEqual(set(row), set(cp.moved_row(stored(WAVE[:-1]), answer(WAVE), DAY)))  # one upsert needs the same columns

    def test_a_row_several_days_behind_catches_up(self):
        row = cp.moved_row(stored(WAVE[:-4], last=date(2026, 12, 18)), answer(WAVE), DAY)
        self.assertAlmostEqual(row["sma50"], stored(WAVE)["sma50"], places=3)
        self.assertEqual(row["previous_close"], round(WAVE[-2], 4))

    def test_the_night_answer_without_the_last_close_is_enough(self):
        # From midnight to about 07:30 Yahoo leaves that session's close out of the list.
        night = answer(WAVE)
        night["response"][0]["indicators"]["quote"][0]["close"][-1] = None
        self.assertEqual(cp.moved_row(stored(WAVE[:-1]), night, DAY)["price"], round(WAVE[-1], 4))


class RefreshTests(unittest.TestCase):
    def setUp(self):
        cp._done_for, cp._next_try = None, 0.0

    def run_refresh(self, rows, ask):
        def read_stored(_columns, *, before):
            return [row for row in rows if row["latest_date"] < before.isoformat()]

        with mock.patch.object(cp.table, "read_stored", side_effect=read_stored), mock.patch.object(cp, "_ask", side_effect=ask), \
                mock.patch.object(cp.table, "upsert_snapshot_rows", side_effect=len) as save, mock.patch.object(cp, "tell_site") as tell:
            return cp.refresh(DAY), save, tell

    def test_only_rows_of_that_session_are_written(self):
        # A table saved after the close is proof of the newest session: an older row in it would say "no session today".
        rows = [stored(WAVE[:-1], ticker="NEW.NS"), stored(WAVE[:-1], ticker="ASLEEP.NS"), stored(WAVE, last=DAY, ticker="DONE.NS")]
        answers = {"NEW.NS": answer(WAVE, symbol="NEW.NS"), "ASLEEP.NS": answer(WAVE[:-1], last=date(2026, 12, 23), symbol="ASLEEP.NS")}
        result, save, tell = self.run_refresh(rows, lambda tickers: [answers[t] for t in tickers])
        self.assertEqual([(row["ticker"], row["latest_date"]) for row in save.call_args.args[0]], [("NEW.NS", "2026-12-24")])
        self.assertEqual((result["behind"], result["written"], result["failed_calls"]), (2, 1, 0))
        tell.assert_called_once()

    def test_nothing_is_written_while_yahoo_is_still_on_the_day_before(self):
        rows = [stored(WAVE[:-1], ticker=f"S{i}.NS") for i in range(240)]
        late = lambda tickers: [answer(WAVE[:-1], last=date(2026, 12, 23), symbol=t) for t in tickers]  # noqa: E731
        with self.assertRaisesRegex(RuntimeError, "only 0 of 240"):
            self.run_refresh(rows, late)

    def test_one_odd_answer_does_not_cost_the_other_rows(self):
        rows = [stored(WAVE[:-1], ticker="ODD.NS", latest_date="2026-12-23", price="x"), stored(WAVE[:-1], ticker="NEW.NS")]
        result, save, _ = self.run_refresh(rows, lambda tickers: [answer(WAVE, symbol=t) for t in tickers])
        self.assertEqual(result["written"], 1)

    def test_it_runs_from_ten_past_four_and_then_looks_for_latecomers(self):
        clock = mock.Mock(return_value=10**9)
        with mock.patch.object(cp.table, "snapshot_available", return_value=True), mock.patch.object(cp.time, "time", clock), \
                mock.patch.object(cp, "refresh", return_value={"failed_calls": 0}) as refresh:
            def tick(day, hour, minute, session=DAY):
                clock.return_value = datetime(2026, 12, day, hour, minute, tzinfo=IST).timestamp()
                before = refresh.call_count
                cp.refresh_if_due(datetime(2026, 12, day, hour, minute, tzinfo=IST), session)
                return refresh.call_count - before

            self.assertEqual(tick(24, 16, 5), 0)  # Yahoo is a quarter of an hour behind
            self.assertEqual(tick(24, 16, 11), 1)
            self.assertEqual(tick(24, 16, 30), 0)
            self.assertEqual(tick(24, 20, 12), 1)  # a few closes come only hours later
            self.assertEqual(tick(24, 20, 30), 0)
            # A new session does not wait for the four hours.
            self.assertEqual(tick(28, 15, 0), 1)
            self.assertEqual(tick(28, 16, 9, session=date(2026, 12, 28)), 0)
            self.assertEqual(tick(28, 16, 10, session=date(2026, 12, 28)), 1)

    def test_a_failed_call_is_tried_again_after_a_pause(self):
        now = datetime(2026, 12, 24, 16, 30, tzinfo=IST)
        with mock.patch.object(cp.table, "snapshot_available", return_value=True), mock.patch.object(cp, "refresh") as refresh:
            refresh.side_effect = [RuntimeError("offline"), {"failed_calls": 2}, {"failed_calls": 0}]
            for tries, pause in ((1, cp._RETRY_SECONDS), (2, cp._RETRY_SECONDS), (3, cp._NEXT_LOOK_SECONDS)):
                cp.refresh_if_due(now, DAY)
                cp.refresh_if_due(now, DAY)  # within the pause: not asked again
                self.assertEqual(refresh.call_count, tries)
                self.assertAlmostEqual(cp._next_try, cp.time.time() + pause, delta=5)
                cp._next_try = 0.0


if __name__ == "__main__":
    unittest.main()
