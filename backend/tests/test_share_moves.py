"""How a share did: how far back a month or a year goes, which questions get the exact answer, and what it says."""
import unittest
from datetime import date, datetime
from unittest import mock

import pandas as pd

from app.services import market_answer as market
from app.services import share_lookup as lookup
from app.services import share_moves as moves
from app.services.daily_signal_engine.market_calendar import IST
from app.services.spans import move_over, start_of, year_from

TODAY = "2026-12-24"  # A Thursday.


def steps(closes, end=TODAY):
    """Every weekday from the first of these days on. A close holds until the next one."""
    known = pd.Series(closes, dtype=float)
    known.index = pd.to_datetime(known.index)
    close = known.reindex(pd.bdate_range(known.index[0], end), method="ffill")
    return pd.DataFrame({"date": close.index, "open": close.values, "high": close.values, "low": close.values, "close": close.values, "volume": 1000})


PRICES = {
    "TCS.NS": steps({"2023-01-02": 160, "2025-12-01": 200, "2026-03-02": 125, "2026-06-01": 100, "2026-11-16": 156, "2026-12-10": 152, "2026-12-18": 147, "2026-12-24": 150}),
    "INFY.NS": steps({"2023-01-02": 100, "2026-02-02": 110}),
    "JPL.NS": steps({"2026-11-02": 50, "2026-12-01": 60}),
    "NVDA": steps({"2023-01-02": 150, "2026-12-01": 135, "2026-12-23": 138}, end="2026-12-23"),
    "^NSEI": steps({"2023-01-02": 24_000, "2026-08-03": 25_200}),
}
TCS, INFOSYS, JIO, NVIDIA = ("TCS.NS", "TCS"), ("INFY.NS", "Infosys"), ("JPL.NS", "Jio Platforms"), ("NVDA", "Nvidia")


class SpanTests(unittest.TestCase):
    def test_a_month_goes_back_to_the_same_date(self):
        for span, day, start in (
            ("week", "2026-12-24", "2026-12-17"), ("month", "2026-12-31", "2026-11-30"), ("quarter", "2026-05-31", "2026-02-28"), ("half", "2026-12-24", "2026-06-24"), ("year", "2028-02-29", "2027-02-28"),
        ):  # fmt: skip
            with self.subTest(span):
                self.assertEqual(start_of(span, day), date.fromisoformat(start))

    def test_a_move_counts_from_the_last_close_before_that(self):
        # The 28th of November was a Saturday: the month to 28 December starts at Friday's close.
        days = [date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30), date(2026, 12, 28)]
        self.assertAlmostEqual(move_over(days, [90, 100, 120, 110], "month"), 10.0)
        self.assertAlmostEqual(move_over(days, [90, 100, 120, 110], "day"), -100 / 12)
        self.assertIsNone(move_over(days, [90, 100, 120, 110], "quarter"))
        self.assertIsNone(move_over(days[:1], [90], "day"))

    def test_the_same_date_of_last_year_belongs_to_the_52_weeks(self):
        # 29 Dec 2026: the exchange's high of ITC was that of 29 Dec 2025.
        self.assertEqual(year_from(["2025-12-26", "2025-12-29", "2025-12-30", "2026-12-29"]), 1)
        self.assertEqual(year_from(["2026-12-01", "2026-12-29"]), 0)
        self.assertEqual(year_from([]), 0)


class WhichQuestionsTests(unittest.TestCase):
    """`it` stands for the share, as in the questions that reach this module."""

    def test_how_it_did(self):
        for question in (
            "How has it performed over the past year?", "how is it doing", "it performance this year", "How much has it fallen this year?", "is it up or down this month?", "What is the 1 month return of it?",
            "How did it do last week?", "it returns in 2025", "How has it done since March?", "How much has it risen since 5 March 2026?", "How did it do yesterday?", "it this week", "performance of it over 6 months",
            "How did it perform in October?", "Has it gone up this year?", "how much return has it given in the last 2 years?", "it ytd", "it, it and it this year", "How has it's share price moved over the last 3 months?",
        ):  # fmt: skip
            with self.subTest(question):
                self.assertEqual(moves._asks_that(question), "move")

    def test_only_its_price(self):
        for question in ("it share price", "what's the price of it", "it share price today", "price of it on 15 Oct 2024", "what is the current price of it"):
            with self.subTest(question):
                self.assertEqual(moves._asks_that(question), "price")

    def test_how_it_did_beside_another(self):
        for question in (
            "How has it done compared to it?", "Which did better this year, it or it?", "it or it, which has done better?", "Which of it and it did best this year?", "Which fell more this year, it or it?", "Has it beaten it this year?",
            "Did it do better than it last month?", "it vs it this year", "Compare it and it over the last year", "compare the returns of it and it", "Which did better this year? (it, it)",
        ):  # fmt: skip
            with self.subTest(question):
                self.assertEqual(moves._asks_that(question), "beside")
                self.assertIsNone(moves.shares_did(question, [TCS]))  # Nothing to put it beside.

    def test_everything_else_is_left_alone(self):
        for question in (
            "Is it strong?", "What does it do?", "Why did it fall this week?", "Should I buy it?", "Is it better than it?", "Which is better, it or it?", "it vs it", "Compare it and it", "it news", "What is the P/E of it?", "How will it do next year?",
            "it results this quarter", "How has it grown its revenue?", "How did it profits change this year?", "it support and resistance", "it", "Tell me about it", "it dividend this year", "Has it fallen too much?", "What is the target price of it?",
            "How volatile is it?", "highest price of it this year",
        ):  # fmt: skip
            with self.subTest(question):
                self.assertFalse(moves.asks_how_it_did(question))
                self.assertIsNone(moves.shares_did(question, [TCS]))


class WithPrices(unittest.TestCase):
    now, quotes = f"{TODAY} 18:00", {}

    def setUp(self):
        for where, name, value in (
            (market, "this_moment", lambda: datetime.fromisoformat(self.now).replace(tzinfo=IST)),
            (lookup, "today", lambda: date.fromisoformat(self.now[:10])),
            (moves, "get_rescaled_history", lambda ticker, days: PRICES[ticker].tail(days)),
            (moves, "get_latest_quote", lambda ticker: self.quotes.get(ticker)),
        ):
            patched = mock.patch.object(where, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def said(self, question, *shares):
        return moves.shares_did(question, list(shares) or [TCS]).text


class AnswerTests(WithPrices):
    def test_a_year(self):
        self.assertEqual(
            self.said("How has it performed over the past year?"),
            "TCS fell 25.0% over the past year and closed at ₹150.00 on 24 December 2026. The Nifty 50 rose 5.0% in that time. The share rose 50.0% over the past six months and fell 3.8% over the past month. "
            "It is 25.0% below its highest price of the past 52 weeks (₹200.00) and 50.0% above its lowest (₹100.00). Dividends are not counted.",
        )

    def test_the_last_day(self):
        self.assertEqual(
            self.said("How is it doing?"),
            "TCS rose 2.0% on 24 December 2026 and closed at ₹150.00. It fell 1.3% over the past week, 3.8% over the past month and 25.0% over the past year. The Nifty 50 rose 5.0% over that year. "
            "It is 25.0% below its highest price of the past 52 weeks (₹200.00) and 50.0% above its lowest (₹100.00).",
        )
        self.assertEqual(self.said("it share price"), "TCS rose 2.0% on 24 December 2026 and closed at ₹150.00. It fell 1.3% over the past week, 3.8% over the past month and 25.0% over the past year.")

    def test_a_question_that_takes_the_wrong_move_for_granted(self):
        self.assertTrue(self.said("Is it up this year?").startswith("No. TCS fell 25.0% so far in 2026 and closed"))
        self.assertTrue(self.said("Has it fallen this year?").startswith("Yes. TCS fell 25.0% so far in 2026"))
        self.assertTrue(self.said("How much has it risen this year?").startswith("TCS has not risen. It fell 25.0% so far in 2026"))

    def test_since_a_day_or_in_a_month(self):
        self.assertTrue(self.said("How has it done since June?").startswith("TCS rose 20.0% since the start of June 2026 and closed"))
        self.assertTrue(self.said("How has it done since 5 June 2026?").startswith("TCS rose 50.0% since 5 June 2026"))
        self.assertTrue(self.said("it returns in 2025").startswith("In 2025 TCS rose 25.0%."))
        self.assertIn("The Nifty 50 rose 5.0% in that time.", self.said("How did it do in August?"))

    def test_while_the_exchange_is_open(self):
        self.now, self.quotes = "2026-12-28 11:00", {"TCS.NS": {"price": 153.0, "day": "2026-12-28"}}
        self.assertTrue(self.said("How is it doing?").startswith("TCS is at ₹153.00 now. So far today it rose 2.0%."))
        # 21:00 in India is 10:30 in New York.
        self.now, self.quotes = "2026-12-24 21:00", {"NVDA": {"price": 141.45, "day": "2026-12-24"}, "TCS.NS": {"price": 150.0, "day": "2026-12-24"}}
        self.assertTrue(self.said("How is it doing?", NVIDIA).startswith("Nvidia is at $141.45 now. So far today it rose 2.5%."))
        self.assertNotIn("Nifty", self.said("How is it doing?", NVIDIA))
        self.assertIn("closed at ₹150.00", self.said("How is it doing?"))

    def test_a_young_company(self):
        self.assertEqual(
            self.said("How has it done this year?", JIO),
            "The prices we hold for Jio Platforms start on 2 November 2026. Jio Platforms rose 20.0% since 2 November 2026 and closed at ₹60.00 on 24 December 2026. The Nifty 50 did not move in that time. "
            "The share rose 20.0% over the past month and did not move over the past week. That is its highest price since 2 November 2026.",
        )

    def test_several(self):
        self.assertEqual(self.said("How have they done this year?", TCS, INFOSYS), "So far in 2026 TCS fell 25.0% and Infosys rose 10.0%. The Nifty 50 rose 5.0% in that time. Dividends are not counted.")
        self.assertIn("Jio Platforms has no prices from that far back.", self.said("it, it and it this year", TCS, INFOSYS, JIO))

    def test_which_did_better(self):
        self.assertEqual(
            self.said("Which did better this year, it or it?", TCS, INFOSYS), "So far in 2026 TCS fell 25.0% and Infosys rose 10.0%. Infosys did better. The Nifty 50 rose 5.0% in that time. Dividends are not counted."
        )
        self.assertTrue(self.said("Has it beaten it this year?", TCS, INFOSYS).startswith("No. So far in 2026 TCS fell 25.0%"))
        self.assertTrue(self.said("Has it done worse than it this year?", TCS, INFOSYS).startswith("Yes. So far in 2026 TCS fell 25.0%"))
        self.assertIn("Jio Platforms did best and TCS worst.", self.said("Which did best over the past month, it, it or it?", TCS, INFOSYS, JIO))
        self.assertIn("They did about the same.", self.said("Which did better this year, it or it?", INFOSYS, INFOSYS[:1] + ("Infosys again",)))
        both = self.said("How has it done compared to it?", TCS, INFOSYS)  # Without a time: the month and the year.
        self.assertIn("Over the past month TCS fell 3.8% and Infosys did not move. Infosys did better.", both)
        self.assertIn("Over the past year TCS fell 25.0% and Infosys rose 10.0%. Infosys did better.", both)


if __name__ == "__main__":
    unittest.main()
