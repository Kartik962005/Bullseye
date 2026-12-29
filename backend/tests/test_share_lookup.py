"""One share's price on a day, its indicators, and what an earlier purchase is worth now."""
import unittest
from datetime import date
from unittest import mock

import numpy as np
import pandas as pd

from app.services import share_lookup as lookup
from app.services.share_lookup import When, kind_of, long_day, money, price_of, purchase_meant, when_meant, worth_now

NOW = date(2026, 12, 25)  # A Friday, and a holiday.


def bars(days, closes, volume=1000):
    closes = np.asarray(closes, dtype=float)
    frame = pd.DataFrame({"date": pd.to_datetime(days), "open": closes - 5, "high": closes + 10, "low": closes - 10, "close": closes, "volume": volume})
    return lookup.prepared(frame)


class OnThatDay(unittest.TestCase):
    def setUp(self):
        patched = mock.patch.object(lookup, "today", return_value=NOW)
        patched.start()
        self.addCleanup(patched.stop)


class WhenTests(OnThatDay):
    def test_days(self):
        wanted = {
            "price on 5 March 2025": "2025-03-05", "on March 5th, 2025": "2025-03-05", "on 2024-03-05": "2024-03-05", "on 15/10/2024": "2024-10-15", "on 2 October": "2026-10-02", "on 31 December": "2025-12-31",
            "yesterday": "2026-12-24", "close on Monday": "2026-12-21", "a year ago": "2025-12-25", "six months ago": "2026-06-25", "half a year ago": "2026-06-25", "5 years back": "2021-12-25", "over the last 3 years": "2023-12-25", "a decade ago": "2016-12-25",
        }  # fmt: skip
        for text, day in wanted.items():
            with self.subTest(text):
                self.assertEqual(when_meant(text), When(date.fromisoformat(day), date.fromisoformat(day)))
        self.assertEqual(when_meant("price of TCS on 31 February 2025").whole, "February 2025")
        self.assertIsNone(when_meant("Is TCS cheap?"))

    def test_whole_months_and_years(self):
        self.assertEqual(when_meant("in January 2022"), When(date(2022, 1, 1), date(2022, 1, 31)))
        self.assertEqual(when_meant("since 2020").whole, "2020")
        self.assertEqual(when_meant("in Feb 2024").whole, "February 2024")
        self.assertEqual(when_meant("end of 2023"), When(date(2023, 12, 31), date(2023, 12, 31)))

    def test_a_month_without_its_year_is_the_latest_one(self):
        for text, month in (("since March", "March 2026"), ("in October", "October 2026"), ("since the start of December", "December 2026"), ("in Jan", "January 2026")):
            with self.subTest(text):
                self.assertEqual(when_meant(text).whole, month)
        with mock.patch.object(lookup, "today", return_value=date(2026, 6, 10)):
            self.assertEqual(when_meant("since October").whole, "October 2025")
        self.assertIsNone(when_meant("What may it do next?"))


class KindTests(OnThatDay):
    def test_what_a_question_supposes(self):
        wanted = {
            "If I bought TCS a year ago, what would I have now?": (date(2025, 12, 25), None, None, None),
            "If I had invested 10000 in TCS 5 years ago what would it be worth": (date(2021, 12, 25), None, 10_000, None),
            "What if I had put ₹50,000 into Infosys in January 2022?": (date(2022, 1, 1), None, 50_000, None),
            "I bought 10 shares of TCS on 5 March 2024, how much have I made?": (date(2024, 3, 5), 10, None, None),
            "How much would 1 lakh invested in Reliance in 2020 be worth now?": (date(2020, 1, 1), None, 100_000, None),
            "I put 2.5 lakh in SBI at 600 in March 2023": (date(2023, 3, 1), None, 250_000, 600),
            "bought at 3500, 20 shares TCS, what is my profit": (None, 20, None, 3500),
        }
        for question, (first, *rest) in wanted.items():
            with self.subTest(question):
                found = purchase_meant(question)
                self.assertEqual((found.when and found.when.first, *found[1:]), (first, *rest))
                self.assertEqual(kind_of(question), "ROI")

    def test_questions_that_suppose_nothing(self):
        for question in ("I bought TCS at 3,500, it is down 10%, should I sell?", "If I invest ₹5,000 every month in TCS for 3 years", "Which promoters bought TCS shares in January 2022?", "What will the price of TCS be in 2027?"):
            with self.subTest(question):
                self.assertIsNone(purchase_meant(question))

    def test_the_others(self):
        wanted = {
            "What was the price of TCS on 5 March 2025?": "PRICE", "TCS price in January 2022": "PRICE", "lowest price of TCS in 2023": "PRICE", "TCS close yesterday": "PRICE", "How much did TCS return since 2022?": "ROI", "How did TCS do in 2021?": "PRICE",
            "Current RSI and 50-day average for TCS": "TECHNICAL", "Support and resistance levels of INFY": "TECHNICAL",
            "52 week high of TCS": None, "How has TCS performed over the past year?": None, "Why did the price of TCS fall in January 2022?": None, "How to use an RSI strategy on TCS?": None, "TCS profit last year": None, "Is TCS at a good price?": None,
        }  # fmt: skip
        for question, kind in wanted.items():
            with self.subTest(question):
                self.assertEqual(kind_of(question), kind)


class PastPriceTests(OnThatDay):
    # 2 October 2026 was a holiday: Yahoo repeats the last close, with no trades.
    DAYS = lookup.prepared(pd.DataFrame({
        "date": pd.to_datetime(["2026-09-30", "2026-10-01", "2026-10-02", "2026-10-05"]),
        "open": [2050.0, 2060.0, 2075.0, 2080.0], "high": [2070.0, 2080.0, 2075.0, 2100.0], "low": [2040.0, 2055.0, 2075.0, 2070.0],
        "close": [2062.0, 2075.0, 2075.0, 2090.0], "volume": [1000, 1000, 0, 1000],
    }))  # fmt: skip

    def said(self, day, ticker="TCS.NS", prices=None):
        asked = date.fromisoformat(day)
        return price_of(ticker, When(asked, asked), self.DAYS if prices is None else prices)

    def test_a_session(self):
        self.assertTrue(self.said("2026-10-01").startswith("On 1 October 2026, TCS opened at ₹2,060.00, traded between ₹2,055.00 and ₹2,080.00, and closed at ₹2,075.00."))

    def test_a_holiday_is_no_session_even_with_a_repeated_price(self):
        self.assertTrue(self.said("2026-10-02").startswith("The market was closed on 2 October 2026. On the session before it, 1 October 2026, TCS opened at"))

    def test_before_the_first_and_after_the_last_price(self):
        self.assertTrue(self.said("2020-03-03").startswith("The prices we hold for TCS start on 30 September 2026. That day it opened at"))
        self.assertTrue(self.said("2026-10-06").startswith("There is no close for 6 October 2026 yet. On the latest session, 5 October 2026,"))

    def test_a_day_that_is_missing_is_not_called_a_holiday(self):
        without = self.DAYS[self.DAYS["day"] != "2026-10-01"]
        self.assertTrue(self.said("2026-10-01", prices=without).startswith("We have no price of TCS for 1 October 2026. On the session before it, 30 September 2026,"))

    def test_a_whole_month(self):
        said = price_of("TCS.NS", when_meant("in October 2026"), self.DAYS)
        self.assertTrue(said.startswith("In October 2026 TCS rose 1.4%. It traded between ₹2,055.00 and ₹2,100.00, and ended at ₹2,090.00 on 5 October 2026."), said)

    def test_dollars_for_american_shares(self):
        self.assertIn("closed at $2,075.00", self.said("2026-10-01", "AAPL"))

    def test_money_and_days_as_they_are_written_in_india(self):
        self.assertEqual([money(100), money(1234.5), money(124500), money(12345678.9, digits=0), money(-1234567), money(124500, "AAPL"), money(None)],
                         ["₹100.00", "₹1,234.50", "₹1,24,500.00", "₹1,23,45,679", "-₹12,34,567.00", "$124,500.00", "–"])  # fmt: skip
        self.assertEqual(long_day("2026-03-05"), "5 March 2026")


class PurchaseTests(OnThatDay):
    DAYS = bars(["2021-12-24", "2022-01-03", "2022-01-04", "2026-12-24"], [90, 100, 104, 250])

    def said(self, question):
        return worth_now("TCS.NS", purchase_meant(question), self.DAYS)

    def test_an_amount(self):
        self.assertEqual(
            self.said("What if I had put ₹50,000 into TCS in January 2022?"),
            "₹50,000 put into TCS at ₹100.00 a share on 3 January 2022 would be worth ₹1,25,000 at the close of ₹250.00 on 24 December 2026. "
            "That is a profit of ₹75,000 (+150.0%), before brokerage, taxes and any dividends received. Prices from before a split or a bonus are on today's scale.",
        )

    def test_shares(self):
        self.assertIn("10 shares of TCS bought at ₹104.00 each on 4 January 2022 cost ₹1,040 and are worth ₹2,500", self.said("I bought 10 shares of TCS on 4 January 2022, how much have I made?"))
        self.assertIn("20 shares of TCS bought at ₹300.00 each cost ₹6,000 and are worth ₹5,000", self.said("bought at 300, 20 shares TCS, what is my profit"))
        self.assertIn("That is a loss of ₹1,000 (-16.7%)", self.said("bought at 300, 20 shares TCS, what is my profit"))

    def test_neither(self):
        self.assertTrue(self.said("If I bought TCS on 4 January 2022?").startswith("TCS closed at ₹104.00 on 4 January 2022 and at ₹250.00 on 24 December 2026. That is a rise of 140.4%"))

    def test_a_weekend(self):
        said = self.said("If I bought TCS on 2 January 2022?")
        self.assertTrue(said.startswith("The market was closed on 2 January 2022. TCS closed at ₹90.00 on 24 December 2021"), said)


class NextToTheIndexTests(OnThatDay):
    """A share and the Nifty over the same days."""

    DAYS = ["2021-12-24", "2023-12-29", "2025-12-24", "2025-12-31", "2026-12-24"]
    PRICES = {"TCS.NS": bars(DAYS, [100, 90, 120, 110, 60]), "^NSEI": bars(DAYS, [100, 120, 160, 150, 150]), "NEW.NS": bars(DAYS[3:], [100, 130])}

    def said(self, question, ticker="TCS.NS", name="TCS"):
        with mock.patch.object(lookup, "get_rescaled_history", side_effect=lambda code, days: self.PRICES[code]):
            return lookup.against(question, ticker, name, "^NSEI", "the Nifty 50")

    def test_without_a_time_one_year_and_five(self):
        self.assertEqual(
            self.said("Has TCS beaten the Nifty?"),
            "Over the past year TCS fell 50.0% and the Nifty 50 fell 6.2%. Over the past five years TCS fell 40.0% and the Nifty 50 rose 50.0%. So TCS did worse than the Nifty 50 both times. Dividends are not counted.",
        )

    def test_a_time_that_is_named(self):
        self.assertTrue(self.said("Did TCS beat the Nifty this year?").startswith("From 31 December 2025 to 24 December 2026 TCS fell 45.5% and the Nifty 50 did not move."))
        self.assertTrue(self.said("TCS vs Nifty since 2024").startswith("From 31 December 2023 to 24 December 2026 TCS fell 33.3% and the Nifty 50 rose 25.0%."))

    def test_a_share_with_a_short_past(self):
        self.assertTrue(self.said("NEW vs Nifty", "NEW.NS", "New").startswith("The prices we hold for New start on 31 December 2025. Since then New rose 30.0% and the Nifty 50 did not move. So New did better"))

    def test_other_comparisons_are_left_alone(self):
        for question in ("Is TCS cheaper than the Nifty?", "Is TCS riskier than the market?", "Should I buy TCS or the Nifty?", "How has TCS done?"):
            with self.subTest(question):
                self.assertIsNone(self.said(question))


class WordsTests(OnThatDay):
    def test_moves_in_a_row(self):
        self.assertEqual(lookup.moves_said([(-0.42, "on Thursday"), (-1.5, "over the past week"), (16.3, "over the past month")]), "fell 0.4% on Thursday, 1.5% over the past week and rose 16.3% over the past month")
        self.assertEqual(lookup.moves_said([(0.01, "on Thursday"), (None, "over the past week")]), "did not move on Thursday")
        self.assertEqual(lookup.moves_said([(None, "on Thursday")]), "has no earlier prices")

    def test_how_far_back_a_question_looks(self):
        wanted = {"How is TCS doing?": ("day", "week", "month"), "over the last six months": ("month", "quarter", "half"), "this year": ("month", "half", "year")}
        self.assertEqual({text: lookup.spans_meant(text) for text in wanted}, wanted)
        self.assertEqual((lookup.this_year("How has it done this year?"), lookup.this_year("over the last year")), (date(2025, 12, 31), None))

    def test_an_index_has_no_rupees_and_no_splits(self):
        said = price_of("^NSEI", When(date(2026, 12, 24), date(2026, 12, 24)), bars(["2026-12-23", "2026-12-24"], [25_000, 24_750]), "the Nifty 50")
        self.assertIn("the Nifty 50 opened at 24,745.00", said)
        self.assertNotIn("split", said)


class IndicatorTests(OnThatDay):
    def test_a_yes_or_a_no_comes_first(self):
        prices = bars(pd.bdate_range(end="2026-12-24", periods=30), np.linspace(100, 130, 30))
        self.assertTrue(lookup.technical("NEW.NS", prices, question="Is NEW above its 20-day average?").answer.startswith("Yes. NEW is 8.2% above its 20-day average of ₹120.17. It closed at"))
        self.assertTrue(lookup.technical("NEW.NS", prices, question="Is NEW below its 20-day average?").answer.startswith("No. NEW is 8.2% above"))

    def test_the_answer_names_only_what_it_knows(self):
        found = lookup.technical("NEW.NS", bars(pd.bdate_range(end="2026-12-24", periods=30), np.linspace(100, 130, 30)))
        self.assertTrue(found.answer.startswith("NEW closed at ₹130.00 on 24 December 2026. Its RSI is 100, high: over 70 means it rose fast. The 20-day average is "))
        self.assertNotIn("200-day", found.answer)
        self.assertIn("(support)", found.answer)


if __name__ == "__main__":
    unittest.main()
