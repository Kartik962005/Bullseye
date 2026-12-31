"""The nightly stock table: when it is built, what may be stored, who gets an email."""
import contextlib
import functools
import io
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

import pandas as pd
from postgrest.exceptions import APIError

from app.services import alert_service, ask_ai_service, data_service, listed_companies, scan_prices
from app.services import stock_snapshot_service as snap
from app.services.daily_signal_engine import market_calendar
from scripts import build_snapshot as build
from scripts import run_strategy_alerts as alerts

IST = timezone(timedelta(hours=5, minutes=30))
STOCKS = [{"ticker": f"S{i}.NS", "symbol": f"S{i}", "name": f"Share {i}"} for i in range(100)]


def at(day, clock):
    return datetime.fromisoformat(f"2026-12-{day:02d}T{clock}:00").replace(tzinfo=IST)


def rows(newest, older="2026-12-01", share=0.98, **more):
    """A hundred stored shares, this share of them with the newest day's close."""
    return [{**stock, "price": 100.0, "market_cap": 1e9, "sector": "Energy", "latest_date": newest if i < share * 100 else older, **more}
            for i, stock in enumerate(STOCKS)]


REFUSED = {"source": "unavailable", "company": {}, "summary": {}}


def on_the_exchange(*new, without=(), **names):
    """Yahoo's list of the NSE: our hundred shares, less some, and others by code or with a name of their own."""
    listed = {stock["symbol"]: f"{stock['name']} Limited" for stock in STOCKS} | {code: f"{code} Limited" for code in new} | names
    return {f"{code}.NS": {"symbol": f"{code}.NS", "longName": name} for code, name in listed.items() if code not in without}


def figures(**summary):
    """What Yahoo says of a company."""
    return {"source": "yfinance .info", "company": {"name": "The Company Ltd", "sector": "Utilities"}, "summary": {"market_cap": 2e9, **summary}}


class FakeSupabase:
    """Just enough of the client: filters, counts, paging, upserts and updates."""

    def __init__(self, **tables):
        self.tables = {name: [dict(row) for row in content] for name, content in tables.items()}
        self.writes = []
        self.failures = 0  # how many of the next writes fail
        self.error = TimeoutError("the read operation timed out")

    def table(self, name):
        return FakeQuery(self, name)


class FakeQuery:
    def __init__(self, db, name):
        self.db, self.name = db, name
        self.tests, self.head, self.span, self.write, self.latest = [], False, None, None, None

    def select(self, *_columns, count=None, head=None):
        self.head = bool(head)
        return self

    def eq(self, column, value):
        self.tests.append(lambda row: row.get(column) == value)
        return self

    def in_(self, column, values):
        self.tests.append(lambda row: row.get(column) in values)
        return self

    def lte(self, column, value):
        self.tests.append(lambda row: str(row.get(column) or "") <= value)
        return self

    def gte(self, column, value):
        self.tests.append(lambda row: str(row.get(column) or "") >= value)
        return self

    def lt(self, column, value):
        self.tests.append(lambda row: str(row.get(column) or "") < value)
        return self

    def order(self, column, desc=False):
        self.latest = column if desc else None  # the rows are kept in order
        return self

    def limit(self, count):
        self.span = slice(count)
        return self

    def range(self, first, last):
        self.span = slice(first, last + 1)
        return self

    def upsert(self, payload, on_conflict):
        self.write = (payload if isinstance(payload, list) else [payload], on_conflict.split(","))
        return self

    def update(self, values):
        self.write = (values, None)
        return self

    def insert(self, payload):
        self.write = ([payload], ["id"])
        return self

    def delete(self):
        self.write = (None, None)
        return self

    def execute(self):
        stored = self.db.tables.setdefault(self.name, [])
        found = [row for row in stored if all(test(row) for test in self.tests)]
        if self.write is None:
            if self.latest:
                found.sort(key=lambda row: str(row.get(self.latest) or ""), reverse=True)
            shown = found[self.span or slice(None)][:1000]  # one answer holds no more, whatever was asked
            return SimpleNamespace(data=[] if self.head else [dict(row) for row in shown], count=len(found))
        if self.db.failures:
            self.db.failures -= 1
            raise self.db.error
        payload, key = self.write
        self.db.writes.append(self.name)
        if payload is None:
            stored[:] = [row for row in stored if row not in found]
        elif key is None:
            for row in found:
                row.update(payload)
        for new in payload if key else []:
            old = next((row for row in stored if all(row.get(column) == new.get(column) for column in key)), None)
            if old is None:
                stored.append(dict(new))
            else:
                old.update(new)  # columns that are not sent stay as they are
        return SimpleNamespace(data=found, count=None)


class LastClosedSessionTests(unittest.TestCase):
    def last(self, now):
        return market_calendar.last_closed_session(now).isoformat()

    def test_a_trading_day_counts_once_its_closes_are_final(self):
        self.assertEqual(self.last(at(24, "15:59")), "2026-12-23")
        self.assertEqual(self.last(at(24, "16:00")), "2026-12-24")
        self.assertEqual(self.last(at(24, "00:30")), "2026-12-23")

    def test_holidays_and_weekends_leave_the_last_session_as_it_was(self):
        for now in (at(25, "20:00"), at(26, "12:00"), at(27, "23:00"), at(28, "10:39")):
            with self.subTest(now=now):
                self.assertEqual(self.last(now), "2026-12-24")  # 25 Dec is Christmas, a Friday
        self.assertEqual(self.last(at(28, "16:20")), "2026-12-28")

    def test_githubs_clock_is_utc(self):
        self.assertEqual(self.last(datetime(2026, 12, 28, 10, 29, tzinfo=timezone.utc)), "2026-12-24")
        self.assertEqual(self.last(datetime(2026, 12, 28, 10, 50, tzinfo=timezone.utc)), "2026-12-28")


class BuildRun(unittest.TestCase):
    def run_build(self, now, stored, *, yahoo=(0.98,), built=None, company=lambda stock: figures(), packed_to=date.max, exchange=None, **options):
        """One run of the script: `yahoo` is the share of closes it finds at each look,
        `company` what it answers when asked for a company's figures, `packed_to` the last
        day of the prices for scans, `exchange` its list of the NSE (None: no answer)."""
        self.db = FakeSupabase(stock_snapshot=stored)
        self.printed = io.StringIO()
        session = market_calendar.last_closed_session(now).isoformat()
        self.builder = mock.Mock(return_value=rows(session) if built is None else built)
        self.company = mock.Mock(side_effect=company)
        self.sleep = mock.Mock()
        self.tell_site = mock.Mock()
        self.pack = mock.Mock(return_value={"shares": 100})
        with mock.patch.object(snap, "supabase", self.db), \
             mock.patch.object(build.scan_prices, "packed_to", mock.Mock(side_effect=[packed_to] * 2)), \
             mock.patch.object(build.scan_prices, "pack", self.pack), \
             mock.patch.dict("os.environ", {"SUPABASE_SERVICE_ROLE_KEY": "test"}), \
             mock.patch.object(build, "load_frontend_stock_universe", return_value=STOCKS), \
             mock.patch.object(listed_companies, "on_yahoo", return_value=exchange or {}), \
             mock.patch.object(build, "_yahoo_share", side_effect=list(yahoo)), \
             mock.patch.object(build, "build_price_records", self.builder), \
             mock.patch.object(build, "_fundamentals_for", self.company), \
             mock.patch.object(build, "tell_site", self.tell_site), \
             mock.patch.object(time, "sleep", self.sleep), \
             contextlib.redirect_stdout(self.printed):
            return build.run_snapshot_build(now=now, **options)

    def table(self):
        return self.db.tables["stock_snapshot"]

    def newest_dates(self):
        return {row["latest_date"] for row in self.table()}


class BuildTests(BuildRun):
    def assert_nothing_done(self, result):
        self.assertTrue(result["up_to_date"])
        self.assertIn("nothing to do", self.printed.getvalue())
        for call in (self.builder, self.company, self.tell_site, self.pack):
            call.assert_not_called()
        self.assertEqual(self.db.writes, [])

    def test_a_second_run_on_the_same_day_does_nothing(self):
        for now in (at(24, "18:20"), at(24, "23:22"), at(25, "01:53")):
            with self.subTest(now=now):
                self.assert_nothing_done(self.run_build(now, rows("2026-12-24")))

    def test_a_holiday_or_a_weekend_brings_nothing_new(self):
        for now in (at(25, "16:20"), at(26, "02:00"), at(27, "12:00"), at(28, "10:39")):
            with self.subTest(now=now):
                self.assert_nothing_done(self.run_build(now, rows("2026-12-24")))

    def test_after_the_next_close_the_table_is_built(self):
        result = self.run_build(at(28, "16:20"), rows("2026-12-24"))
        self.assertEqual((result["written"], result["company_figures"]), (100, 100))
        self.assertIn("2026-12-28", self.newest_dates())
        self.assertEqual({(row["market_cap"], row["sector"]) for row in self.table()}, {(2e9, "Utilities")})
        self.sleep.assert_not_called()
        self.tell_site.assert_called_once()

    def test_the_evenings_quick_refresh_is_not_the_build(self):
        # The web server had the closes in by 16:15; the averages and the opening prices wait for this run.
        result = self.run_build(at(28, "21:40"), rows("2026-12-28", source=snap.CLOSING_SOURCE))
        self.assertEqual((result["written"], result["company_figures"]), (100, 100))

    def test_a_half_written_table_is_built_again(self):
        # 3 Dec 2026: one write timed out, and the rest of the shares kept the old day.
        half = rows("2026-12-28", older="2026-12-24", share=0.6)
        self.assertEqual(self.run_build(at(28, "18:20"), half)["written"], 100)

    def test_force_builds_whatever_the_table_holds(self):
        self.assertEqual(self.run_build(at(24, "18:20"), rows("2026-12-24"), force=True)["written"], 100)

    def test_a_dry_run_says_whether_there_is_work_and_writes_nothing(self):
        self.assert_nothing_done(self.run_build(at(25, "12:00"), rows("2026-12-24"), dry_run=True))
        result = self.run_build(at(28, "16:20"), rows("2026-12-24"), dry_run=True)
        self.assertIn("company figures of 100 shares would be asked for", self.printed.getvalue())
        self.assertEqual((result["written"], self.db.writes), (0, []))
        self.company.assert_not_called()

    def test_it_waits_while_yahoo_is_late(self):
        result = self.run_build(at(28, "16:20"), rows("2026-12-24"), yahoo=(0.1, 0.55, 0.97))
        self.assertEqual(result["written"], 100)
        self.assertEqual(self.sleep.call_args_list, [mock.call(build.CLOSE_WAIT_SECONDS)] * 2)

    def test_closes_that_never_come_leave_the_prices_alone(self):
        with self.assertRaises(build.ClosesMissing):
            self.run_build(at(28, "16:20"), rows("2026-12-24"), yahoo=[0.0] * build.CLOSE_TRIES)
        self.builder.assert_not_called()
        self.assertEqual(self.newest_dates(), {"2026-12-24", "2026-12-01"})

    def test_after_midnight_the_evenings_closes_stay(self):
        # Yahoo's newest close is empty from midnight to about 07:30, --force or not. That is no
        # reason for a failed run: the web server put the closes in, and the companies can be asked.
        for options in ({}, {"force": True}):
            with self.subTest(options=options):
                evening = rows("2026-12-28", source=snap.CLOSING_SOURCE, price=123.0)
                result = self.run_build(at(29, "00:42"), evening, yahoo=[0.0], **options)
                self.assertEqual((result["written"], result["company_figures"]), (0, 100))
                self.assertEqual({row["price"] for row in self.table()}, {123.0})
                self.sleep.assert_not_called()

    def test_after_midnight_a_table_without_the_closes_is_an_error(self):
        with self.assertRaises(build.ClosesMissing):
            self.run_build(at(29, "00:42"), rows("2026-12-24"), yahoo=[0.0])
        self.assertEqual(self.newest_dates(), {"2026-12-24", "2026-12-01"})

    def test_a_build_that_ran_into_midnight_is_not_stored(self):
        late = rows("2026-12-28", older="2026-12-24", share=0.4)
        for built in (late, rows("2026-12-28")[:40]):  # older closes, or shares missing altogether
            with self.assertRaises(build.ClosesMissing):
                self.run_build(at(28, "23:50"), rows("2026-12-24"), built=built)
            self.assertEqual(self.newest_dates(), {"2026-12-24", "2026-12-01"})

    def test_the_prices_for_scans_follow_the_last_session(self):
        stored = [{**row, "market_cap": number} for number, row in enumerate(rows("2026-12-24"))]
        for packed_to in (None, date(2026, 12, 23)):  # never made, or a day old
            with self.subTest(packed_to=packed_to):
                self.run_build(at(25, "22:20"), stored, packed_to=packed_to)
                self.pack.assert_called_once()
                largest = self.pack.call_args.args[0]
                self.assertEqual((largest[:2], len(largest)), (["S99.NS", "S98.NS"], 99))  # one has no market value
                self.assertEqual(self.pack.call_args.kwargs, {"newer_than": packed_to})
                self.company.assert_not_called()  # there was nothing else to do
        self.assert_nothing_done(self.run_build(at(25, "22:20"), stored, packed_to=date(2026, 12, 24)))
        self.run_build(at(25, "22:20"), stored, force=True)
        self.assertEqual(self.pack.call_args.kwargs, {"newer_than": None})

    def test_the_table_does_not_wait_for_the_prices_for_scans(self):
        with mock.patch.object(scan_prices, "pack", side_effect=RuntimeError("no answer")):
            self.assertEqual(self.run_build(at(28, "16:20"), rows("2026-12-24"), packed_to=None)["company_figures"], 100)
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(scan_prices, "packed_to", side_effect=RuntimeError("no answer")):
            self.assertFalse(build._packs_due(date(2026, 12, 24)))
        self.run_build(at(28, "16:20"), rows("2026-12-24"), packed_to=None, dry_run=True)
        self.pack.assert_not_called()

    def test_a_few_shares_by_hand_skip_the_checks(self):
        result = self.run_build(at(24, "18:20"), rows("2026-12-24"), yahoo=(), tickers=["S1"], built=rows("2026-12-24")[1:2])
        self.assertEqual((result["requested"], result["written"], result["company_figures"]), (1, 1, 1))

    def test_older_prices_never_replace_newer_ones(self):
        stored = {row["ticker"]: row for row in rows("2026-12-28")}
        metrics = {f"S{i}.NS": {"latest_date": day, "latest_close": 50.0} for i, day in enumerate(("2026-12-28", "2026-12-24", "2026-12-28"))}
        with mock.patch.object(build, "_technical_rows_for_batch", return_value=metrics), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual([record["ticker"] for record in build.build_price_records(STOCKS, stored)], ["S0.NS", "S2.NS"])

    def test_the_prices_leave_the_companys_figures_alone(self):
        record = build._price_record(STOCKS[0], {"latest_date": "2026-12-28", "latest_close": 50.0}, {"name": "The Company Ltd"})
        company = build._company_record(STOCKS[0], figures(), {})
        self.assertEqual(set(record) & set(company), {"ticker", "symbol", "name"})
        self.assertEqual(record["name"], "The Company Ltd")

    def test_a_lost_connection_does_not_cost_the_run(self):
        db = FakeSupabase(stock_snapshot=[])
        with mock.patch.object(snap, "supabase", db), mock.patch.object(time, "sleep"), \
             mock.patch.dict("os.environ", {"SUPABASE_SERVICE_ROLE_KEY": "test"}), contextlib.redirect_stdout(io.StringIO()):
            db.failures = 2
            self.assertEqual(snap.upsert_snapshot_rows(rows("2026-12-28"), chunk_size=40), 100)
            self.assertEqual(len(db.tables["stock_snapshot"]), 100)
            db.failures = 99
            with self.assertRaises(TimeoutError):
                snap.upsert_snapshot_rows(rows("2026-12-28"))

    def test_the_command_ends_with_an_error_when_the_closes_are_missing(self):
        # So the workflow doesn't go on to the alerts.
        with mock.patch("sys.argv", ["build_snapshot.py", "--force"]), \
             mock.patch.object(build, "run_snapshot_build", side_effect=build.ClosesMissing("no closes")) as run:
            with self.assertRaises(SystemExit) as stopped:
                build.main()
        self.assertTrue(run.call_args.kwargs["force"])
        self.assertIn("no closes", str(stopped.exception.code))


class ReadStoredTests(unittest.TestCase):
    def test_only_the_rows_behind_a_session(self):
        with mock.patch.object(snap, "supabase", FakeSupabase(stock_snapshot=rows("2026-12-24", older="2026-12-23"))):
            self.assertEqual(len(snap.read_stored()), 100)
            self.assertEqual([row["ticker"] for row in snap.read_stored(before=date(2026, 12, 24))], ["S98.NS", "S99.NS"])


class KeepFreshTests(unittest.TestCase):
    """The copy in memory. The whole table is 0.7 MB on its way to the server, so it is read again for a reason only."""

    def setUp(self):
        self.db = FakeSupabase(stock_snapshot=rows("2026-12-31", share=1, updated_at="2026-12-31T10:45:00+00:00"))
        self.clock, self.reads, self.meanwhile = 1_000_000.0, 0, lambda: None
        read_stored = snap.read_stored

        def counted():
            self.reads += 1
            found = read_stored()
            self.meanwhile()
            return found

        for patched in (mock.patch.object(snap, "supabase", self.db),
                        mock.patch.object(snap, "_cache", {"ts": 0.0, "rows": [], "read": 0.0, "written": None}),
                        mock.patch.object(snap, "read_stored", counted),
                        mock.patch.object(snap.time, "time", lambda: self.clock)):
            patched.start()
            self.addCleanup(patched.stop)

    def look(self, minutes=4):
        """The server's look every four minutes, and what a visitor's question then finds."""
        self.clock += minutes * 60
        snap.keep_fresh()
        return {row["symbol"]: row for row in snap.get_snapshot_rows(max_age_hours=None)}

    def save(self, **values):
        self.db.tables["stock_snapshot"][0].update(values)

    def test_a_table_nobody_wrote_to_is_read_once(self):
        for _ in range(10):
            self.assertEqual(len(self.look()), 100)
        self.assertEqual(self.reads, 1)

    def test_new_prices_are_there_at_the_next_look(self):
        self.look()
        self.save(price=123.0, updated_at="2026-12-31T10:52:00+00:00")
        self.assertEqual(self.look()["S0"]["price"], 123.0)
        self.assertEqual(self.reads, 2)

    def test_figures_saved_without_a_new_time_come_within_the_hour(self):
        self.look()
        self.save(sector="Banks")
        self.assertEqual(self.look(56)["S0"]["sector"], "Energy")
        self.assertEqual(self.look()["S0"]["sector"], "Banks")

    def test_a_price_saved_while_the_table_is_read_is_not_missed(self):
        self.meanwhile = lambda: self.save(price=123.0, updated_at="2026-12-31T10:46:00+00:00") if self.reads == 1 else None
        self.look()
        self.assertEqual(self.look()["S0"]["price"], 123.0)
        self.assertEqual(self.reads, 2)

    def test_after_its_own_writes_the_server_reads_again(self):
        self.look()
        with mock.patch.dict("os.environ", {"SUPABASE_SERVICE_ROLE_KEY": "x"}):
            snap.upsert_snapshot_rows([{**STOCKS[0], "price": 123.0, "updated_at": "2026-12-31T10:50:00+00:00"}])
        self.assertEqual({row["symbol"]: row for row in snap.get_snapshot_rows(max_age_hours=None)}["S0"]["price"], 123.0)

    def test_without_a_connection_the_copy_stays(self):
        self.look()
        with mock.patch.object(snap, "_last_write", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            snap.keep_fresh()
        self.assertEqual(len(snap.get_snapshot_rows(max_age_hours=None)), 100)
        with mock.patch.object(snap, "supabase", None):
            snap.keep_fresh()


class ListedCompaniesTests(BuildRun):
    NOW = at(28, "16:20")

    def built_for(self, stored=None, **options):
        self.run_build(self.NOW, rows("2026-12-24") if stored is None else stored, **options)
        return {stock["ticker"] for stock in self.builder.call_args.args[0]}

    def test_a_company_that_is_new_on_the_exchange_gets_a_row(self):
        ours = {stock["ticker"] for stock in STOCKS}
        self.assertEqual(self.built_for(exchange=on_the_exchange("JPL")) - ours, {"JPL.NS"})
        self.assertIn("1 new: JPL", self.printed.getvalue())

    def test_funds_rights_and_test_codes_are_no_companies(self):
        exchange = on_the_exchange(GOLDBEES="Nippon India ETF Gold BeES", **{"OLAPP-E1": "Ola Partly Paid Limited", "011NSETEST": None})
        self.assertEqual(self.built_for(exchange=exchange), {stock["ticker"] for stock in STOCKS})

    def test_the_short_names_of_the_exchange_count_too(self):
        name = lambda **quote: (listed_companies._company({"symbol": "X.NS", **quote}) or {}).get("name")  # noqa: E731
        self.assertEqual(name(longName=None, shortName="KARAMTARA ENGINEERING L"), "KARAMTARA ENGINEERING Limited")
        self.assertEqual(name(longName="Zodiac Energy", shortName="ZODIAC ENERGY LTD"), "Zodiac Energy")
        self.assertIsNone(name(longName="Motilal Oswal Nifty 50 ETF", shortName="MOTILALAMC - MOM50"))

    def test_a_code_that_is_gone_is_not_asked_for_again(self):
        self.assertEqual({stock["ticker"] for stock in STOCKS} - self.built_for(exchange=on_the_exchange(without=("S7",))), {"S7.NS"})

    def test_a_broken_list_changes_nothing(self):
        half = on_the_exchange("JPL", without=[f"S{i}" for i in range(50)])
        self.assertEqual({stock["ticker"] for stock in STOCKS} - self.built_for(exchange=half), set())
        self.assertEqual(len(self.built_for(exchange=None)), 100)
        with mock.patch.object(listed_companies.yf, "screen", side_effect=[{"quotes": [{"symbol": "A.NS"}], "total": 2}, TimeoutError("no answer")]), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(listed_companies.on_yahoo(), {})

    def test_the_whole_list_is_read_page_by_page(self):
        pages = [{"quotes": [{"symbol": f"{page}{i}.NS"} for i in range(250)], "total": 2100} for page in "ABCDEFGHI"]
        pages[-1]["quotes"] = pages[-1]["quotes"][:100]
        with mock.patch.object(listed_companies.yf, "screen", side_effect=pages) as screen:
            self.assertEqual(len(listed_companies.on_yahoo()), 2100)
        self.assertEqual([call.kwargs["offset"] for call in screen.call_args_list], list(range(0, 2100, 250)))

    def test_companies_of_earlier_nights_stay(self):
        # JPL came with an earlier run; OLD has a new code in stocks.ts; LEFT has had no price for weeks.
        row = rows("2026-12-24")[0]
        table = [{**row, "ticker": f"{code}.NS", "symbol": code, "name": f"{code} Limited", "latest_date": day}
                 for code, day in (("JPL", "2026-12-24"), ("OLD", "2026-12-24"), ("LEFT", "2026-12-01"))]
        companies = listed_companies.known([*STOCKS[:2], {**STOCKS[2], "was": "OLD"}], {r["ticker"]: r for r in table}, date(2026, 12, 28))
        self.assertEqual([stock["symbol"] for stock in companies], ["S0", "S1", "S2", "JPL"])

    def test_newcomers_without_prices_are_no_reason_to_fail(self):
        result = self.run_build(self.NOW, rows("2026-12-24"), exchange=on_the_exchange(*(f"N{i}" for i in range(50))))
        self.assertEqual(result["written"], 100)

    def test_a_young_company_has_no_figures_of_a_year(self):
        days = pd.bdate_range(end="2026-12-28", periods=30, name="Date")
        closes = [100.0 + i % 5 + i for i in range(30)]
        bars = pd.DataFrame({"Open": closes, "High": closes, "Low": closes, "Close": closes, "Volume": 1000}, index=days)
        with mock.patch.object(build, "_download_ohlcv", return_value=pd.concat({"S0.NS": bars, "S1.NS": bars.tail(1)}, axis=1)), \
             mock.patch.object(build, "_completed_bars", side_effect=lambda frame: frame), contextlib.redirect_stdout(io.StringIO()):
            metrics = build._technical_rows_for_batch(STOCKS[:2], "18mo")
        self.assertEqual(set(metrics), {"S0.NS"})  # one day of prices has no change yet
        row = build._price_record(STOCKS[0], metrics["S0.NS"], {})
        self.assertEqual({name for name in ("ret_1w", "ret_1m", "ret_3m", "ret_6m", "ret_1y", "sma20", "sma50", "sma200", "rsi14") if row[name] is not None},
                         {"ret_1w", "ret_1m", "sma20", "rsi14"})


class TradingNowTests(unittest.TestCase):
    ROWS = [{"ticker": f"{code}.NS", "symbol": code, "price": 10.0, "change_pct": 5.0, "vol_ratio": 2.0, "ret_1y": 20.0, "latest_date": day}
            for code, day in (("A", "2026-12-28"), ("B", "2026-12-28"), ("LATE", "2026-12-24"), ("GONE", "2026-12-01"), ("OLD", "2026-12-24"))]

    def now(self, rows, renamed):
        with mock.patch.object(snap, "_new_codes", return_value=renamed):
            return {row["symbol"]: row for row in snap._trading_now(rows)}

    def test_only_shares_that_still_trade(self):
        found = self.now(self.ROWS, {"OLD": "A.NS"})
        self.assertEqual(list(found), ["A", "B", "LATE"])
        # LATE did not trade on the 28th: its rise is not one of that day, its year still is.
        self.assertEqual([found["LATE"][name] for name in ("price", "change_pct", "vol_ratio", "ret_1y")], [10.0, None, None, 20.0])
        self.assertEqual(found["A"]["change_pct"], 5.0)

    def test_an_old_code_stays_until_the_new_one_has_prices(self):
        self.assertIn("OLD", self.now(self.ROWS, {"OLD": "NEW.NS"}))

    def test_an_empty_table(self):
        self.assertEqual(snap._trading_now([]), [])

    def test_the_list_knows_the_codes_companies_had(self):
        self.assertEqual(snap._new_codes()["ICICIPRULI"], "ICICILIFE.NS")


class CatalogTests(unittest.TestCase):
    def catalog(self, table):
        with mock.patch.object(snap, "get_snapshot_rows", return_value=table), mock.patch.object(snap, "_catalog_cache", []), mock.patch.object(snap, "_catalog_until", 0.0):
            return {stock["ticker"]: stock for stock in snap.catalog_stocks()}

    def test_the_companies_of_the_nightly_run_are_known(self):
        found = self.catalog([
            {"ticker": "SUNPHARMA.NS", "symbol": "SUNPHARMA", "name": "Sun Pharmaceutical Industries Limited"},
            {"ticker": "JPL.NS", "symbol": "JPL", "name": "Jio Platforms Limited"},
            {"ticker": "ICICIPRULI.NS", "symbol": "ICICIPRULI", "name": "ICICI Life Insurance Limited"},
        ])
        self.assertEqual((found["JPL.NS"]["name"], found["JPL.NS"]["recent"]), ("Jio Platforms", True))
        self.assertEqual((found["SUNPHARMA.NS"]["name"], found["SUNPHARMA.NS"]["full_name"]), ("Sun Pharma", "Sun Pharmaceutical Industries Limited"))
        self.assertIn("ICICILIFE.NS", found)
        self.assertNotIn("ICICIPRULI.NS", found)

    def test_names_in_capitals_are_calmed_down(self):
        for registered, name in (("SYMBIOTEC PHARMALAB LTD", "Symbiotec Pharmalab"), ("SS RETAIL LIMITED", "SS Retail"), ("Jio Platforms Limited", "Jio Platforms"), ("ETERNAL LIMITED", "Eternal"), ("ITC Ltd", "ITC"), ("CRISIL", "CRISIL")):
            self.assertEqual(snap.everyday_name(registered), name)


class CompanyFiguresTests(BuildRun):
    """24 Dec 2026: Yahoo refused 550 of 2,144 shares, and their P/E, sector and market value were emptied."""

    NOW = at(28, "16:20")

    def company_rows(self):
        return {row["ticker"]: (row["market_cap"], row["sector"]) for row in self.table()}

    def test_a_refused_share_keeps_its_figures(self):
        result = self.run_build(self.NOW, rows("2026-12-24"), company=lambda stock: REFUSED if stock["symbol"] == "S7" else figures())
        self.assertEqual((result["written"], result["company_figures"]), (100, 99))
        kept = self.company_rows()
        self.assertEqual((kept["S7.NS"], kept["S8.NS"]), ((1e9, "Energy"), (2e9, "Utilities")))
        self.assertEqual(self.company.call_count, 99 + build.COMPANY_TRIES)
        self.sleep.assert_not_called()  # one refusal is no reason to wait

    def test_when_yahoo_refuses_it_waits_and_asks_again(self):
        asked = []

        def company(stock):
            asked.append(stock["ticker"])
            return REFUSED if len(asked) <= 40 else figures()

        result = self.run_build(self.NOW, rows("2026-12-24"), company=company, fundamental_workers=1)
        self.assertEqual(result["company_figures"], 100)
        self.assertEqual(self.sleep.call_args_list, [mock.call(build.COMPANY_PAUSE_SECONDS)])
        self.assertEqual((len(asked), set(asked[:40])), (140, set(asked[100:])))  # the refused ones last

    def test_an_answer_without_figures_changes_nothing(self):
        self.run_build(self.NOW, rows("2026-12-24"), company=lambda stock: {"source": "yfinance .info", "company": {}, "summary": {}})
        self.assertEqual(set(self.company_rows().values()), {(1e9, "Energy")})

    def test_many_empty_shares_are_a_reason_to_run(self):
        # The table is built, but a quarter of it has no figures: only those are asked for.
        table = [{**row, "market_cap": None, "updated_at": "2026-12-24T18:07:16+00:00"} if i < 60 else row for i, row in enumerate(rows("2026-12-24"))]
        with mock.patch.object(build, "MANY_WITHOUT_FIGURES", 50):
            result = self.run_build(at(25, "22:30"), table)
        self.assertEqual((result["written"], result["company_figures"], self.company.call_count), (0, 60, 60))
        self.builder.assert_not_called()
        # The stamp of the prices must not move: it is read as proof of the newest session.
        self.assertEqual({row.get("updated_at") for row in self.table()[:60]}, {"2026-12-24T18:07:16+00:00"})

    def test_shares_without_figures_come_first(self):
        # ... and among them the companies that are new on the exchange.
        table = [{**row, "market_cap": None} if i % 10 == 0 else row for i, row in enumerate(rows("2026-12-24"))]
        prices = [{key: row[key] for key in ("ticker", "symbol", "name", "price", "latest_date")} for row in rows("2026-12-28")]
        self.run_build(self.NOW, table, fundamental_workers=1, exchange=on_the_exchange("NEW"), built=[*prices, {**prices[0], "ticker": "NEW.NS", "symbol": "NEW"}])
        first = [call.args[0]["ticker"] for call in self.company.call_args_list[:11]]
        self.assertEqual(set(first), {"NEW.NS", *(f"S{i}.NS" for i in range(0, 100, 10))})

    def test_it_stops_when_the_time_is_up(self):
        clock = iter(range(0, 10**6, 1200))  # every look at the clock is twenty minutes later
        with mock.patch.object(time, "time", side_effect=lambda: next(clock)):
            result = self.run_build(self.NOW, rows("2026-12-24"))
        self.assertEqual((result["written"], result["company_figures"]), (100, build.COMPANY_GROUP))


class PriceTests(unittest.TestCase):
    def download(self, closes, last_day="2026-12-16"):
        """What yfinance returns for two shares, ending on `last_day`."""
        days = pd.bdate_range(end=last_day, periods=len(closes), name="Date")
        bars = pd.DataFrame({"Open": 100.0, "High": 101.0, "Low": 99.0, "Close": closes, "Volume": 1000}, index=days)
        return pd.concat({stock["ticker"]: bars for stock in STOCKS[:2]}, axis=1)

    def test_a_moving_price_is_never_stored_as_a_close(self):
        # 16 Dec 2026: a run delayed to 10:39 stored that minute's prices as the day's close.
        closes = [100.0] * 79 + [104.0]
        for clock, day, price in (("10:39", "2026-12-15", 100.0), ("16:20", "2026-12-16", 104.0)):
            fixed = functools.partial(data_service._completed_bars, now=at(16, clock))
            with self.subTest(clock=clock), mock.patch.object(build, "_completed_bars", fixed), \
                 mock.patch.object(build, "_download_ohlcv", return_value=self.download(closes)):
                metrics = build._technical_rows_for_batch(STOCKS[:2], "18mo")["S0.NS"]
                self.assertEqual((metrics["latest_date"], metrics["latest_close"]), (day, price))

    def test_an_empty_close_does_not_count(self):
        tickers = [stock["ticker"] for stock in STOCKS[:2]]
        for last_close, share in ((104.0, 1.0), (float("nan"), 0.0)):
            with mock.patch.object(build, "_download_ohlcv", return_value=self.download([100.0] * 4 + [last_close])):
                self.assertEqual(build._yahoo_share(tickers, date(2026, 12, 16)), share)


class StrategyAlertTests(unittest.TestCase):
    STRATEGY = {
        "id": "strategy-1", "user_id": "user-1", "name": "Steady", "enabled": True, "last_run_date": None,
        "strategy_json": {"entry": [{"field": "change_pct", "op": ">", "value": 1}]},
    }

    def setUp(self):
        self.db = FakeSupabase(
            user_strategies=[self.STRATEGY],
            notification_preferences=[{"user_id": "user-1", "email": "someone@example.com", "daily_stock_email_enabled": True}],
        )
        self.store("2026-12-24")
        self.send = mock.Mock(return_value={"status": "sent"})

    def store(self, newest, **options):
        self.db.tables["stock_snapshot"] = [{**row, "change_pct": 2.0} for row in rows(newest, **options)]

    def run_alerts(self, now, **options):
        printed = io.StringIO()
        with mock.patch.object(alerts, "_connect", return_value=self.db), mock.patch.object(alerts, "_send_email", self.send), \
             mock.patch.dict("os.environ", {"RESEND_API_KEY": "test"}), contextlib.redirect_stdout(printed):
            result = alerts.run(now=now, max_triggers=3, **options)
        self.printed = printed.getvalue()
        return result

    def done_for(self):
        return self.db.tables["user_strategies"][0]["last_run_date"]

    def test_the_second_run_of_a_day_sends_nothing(self):
        first = self.run_alerts(at(24, "16:40"))
        self.assertEqual((first["signals"], first["emails"], self.done_for()), (3, 1, "2026-12-24"))
        writes = len(self.db.writes)
        for now in (at(24, "18:20"), at(24, "23:22"), at(25, "16:20"), at(27, "12:00")):
            self.assertEqual(self.run_alerts(now)["emails"], 0)
        self.assertEqual((self.send.call_count, len(self.db.writes)), (1, writes))

        self.store("2026-12-28")
        self.assertEqual(self.run_alerts(at(28, "16:40"))["emails"], 1)  # a new session, a new email

    def test_yesterdays_prices_send_nothing(self):
        # Started before the table was built: Monday's run, Thursday's prices.
        for newest, share in (("2026-12-24", 0.98), ("2026-12-28", 0.5)):
            self.store(newest, older="2026-12-24", share=share)
            result = self.run_alerts(at(28, "16:20"))
            self.assertEqual((result["signals"], result["emails"], self.done_for()), (0, 0, None))
        self.assertEqual((self.send.call_count, self.db.writes), (0, []))

        self.store("2026-12-28", older="2026-12-24")
        self.assertEqual(self.run_alerts(at(28, "16:45"))["emails"], 1)
        self.assertEqual({row["signal_date"] for row in self.db.tables["strategy_signals"]}, {"2026-12-28"})

    def test_a_run_that_starts_after_the_next_open_is_too_late(self):
        self.assertEqual(self.run_alerts(at(28, "10:39"))["emails"], 0)
        self.assertEqual(self.run_alerts(at(28, "08:00"))["emails"], 1)  # still before that open

    def test_a_failed_email_is_tried_again_with_the_same_key(self):
        self.send.return_value = {"status": "failed", "error": "status=500"}
        self.assertEqual((self.run_alerts(at(24, "16:40"))["emails"], self.done_for()), (0, None))
        self.send.return_value = {"status": "sent"}
        self.assertEqual((self.run_alerts(at(24, "18:20"))["emails"], self.done_for()), (1, "2026-12-24"))
        keys = [call.kwargs["idempotency_key"] for call in self.send.call_args_list]
        self.assertEqual(keys, ["strategy-strategy-1-2026-12-24"] * 2)

    def test_a_dry_run_leaves_everything_as_it_was(self):
        self.assertEqual(self.run_alerts(at(24, "16:40"), dry_run=True)["signals"], 3)
        self.assertEqual((self.send.call_count, self.db.writes, self.done_for()), (0, [], None))

    def test_the_public_log_names_nobody(self):
        self.db.error = APIError({"code": "23503", "message": "refused", "details": "Failing row contains (user-1, ...)"})
        for options, failures in (({"dry_run": True}, 0), ({}, 1)):
            self.db.failures = failures
            self.run_alerts(at(24, "16:40"), **options)
            self.assertNotIn("someone@example.com", self.printed)
            self.assertNotIn("user-1", self.printed)
        self.assertIn("signal write failed for S0.NS: 23503", self.printed)

    def test_resend_gets_the_key(self):
        answer = SimpleNamespace(ok=True, json=lambda: {"id": "1"})
        env = {"RESEND_API_KEY": "test", "ALERT_FROM_EMAIL": "alerts@example.com"}
        with mock.patch.dict("os.environ", env), mock.patch.object(alert_service.requests, "post", return_value=answer) as post:
            alert_service._send_email("someone@example.com", "Hi", "Text", idempotency_key="strategy-1-2026-12-24")
            alert_service._send_email("someone@example.com", "Hi", "Text")
        headers = [call.kwargs["headers"] for call in post.call_args_list]
        self.assertEqual([header.get("Idempotency-Key") for header in headers], ["strategy-1-2026-12-24", None])


class AskAiTests(unittest.TestCase):
    def test_the_table_is_used_until_the_next_one(self):
        # Built at 16:40, it was dropped as "too old" from 10:40 the next morning.
        built = (datetime.now(timezone.utc) - timedelta(hours=23)).isoformat()
        stored = {"ts": time.time(), "rows": [{**row, "updated_at": built} for row in rows("2026-12-24")]}
        with mock.patch.object(snap, "supabase", FakeSupabase()), mock.patch.object(snap, "_cache", stored):
            self.assertEqual(len(ask_ai_service._snapshot_rows_for_group("NSE")), 100)


if __name__ == "__main__":
    unittest.main()
