"""Questions about the market as a whole, the indices, and Bullseye's own calls and record."""
import unittest
from datetime import date, datetime
from unittest import mock

import pandas as pd

from app.services import intelligent_screener_service as screener
from app.services import market_answer as market
from app.services import share_lookup as lookup
from app.services.daily_signal_engine.market_calendar import IST
from app.services.market_answer import call_on, in_full, market_answer, only_when

HOLIDAY = "2026-12-25 12:00"  # A Friday. The next session is on Monday.


def bars(closes, end="2026-12-24"):
    closes = [float(close) for close in closes]
    return pd.DataFrame({"date": pd.bdate_range(end=end, periods=len(closes)), "open": closes, "high": [close + 50 for close in closes], "low": [close - 50 for close in closes], "close": closes, "volume": 0})


# 20,000 for most of a year, 25,000 for a month, and 24,750 on the last day.
NIFTY = bars([20_000] * 239 + [25_000] * 20 + [24_750])


def share(symbol, sector, day, week, month, year, crore=50_000, name=None):
    return {"symbol": symbol, "ticker": f"{symbol}.NS", "name": name or f"{symbol} Limited", "sector": sector, "market_cap_cr": crore, "change_pct": day, "ret_1w": week, "ret_1m": month, "ret_3m": month, "ret_6m": month, "ret_1y": year, "latest_date": "2026-12-24"}


BANKS = [share(f"BANK{i}", "Financial Services", -1.0 * i, 2.0 * i, 3.0, 4.0, 10_000 * i, f"Bank {i} Limited") for i in range(1, 6)]
ROWS = [*BANKS, *(share(f"IT{i}", "Technology", 1.0, -2.0, -3.0, -4.0) for i in range(5)), share("OLD", "Technology", 50, 50, 50, 50) | {"latest_date": "2026-12-01"}]


def called(symbol, name, side="SELL", chance=0.61):
    plan = {"target_price": 191.51, "stop_price": 220.35, "skip_below": 203.87}
    return {"symbol": symbol, "company_name": name, "direction": side, "confidence": chance, "explanation_json": {"forecast": {"p_call": chance, "plan": plan, "context": ["Up 12.6% over 20 sessions", "RSI 17: heavily sold"]}}}


RECORD = {
    "live_record": {"since": "2026-10-29", "plan": {"taken": 276, "wins": 148, "avg_pct": 0.09}},
    "publish": {"sell": {}},
}


def evening(*signals, target="2026-12-28", **summary):
    return {"model_run": {"run_date": "2026-12-24", "target_date": target, "summary": {**RECORD, **summary}}, "signals": list(signals)}


SWIGGY = called("SWIGGY", "Swiggy Ltd.")
THREE = evening(called("ATGL", "Adani Total Gas Ltd."), SWIGGY, called("HINDCOPPER", "Hindustan Copper Ltd."))


class WithNumbers(unittest.TestCase):
    """The site's numbers of 24 December 2026, asked about on the holiday after it."""

    now, quote, listed = HOLIDAY, {"price": 24_750.0, "day": "2026-12-24"}, THREE

    def setUp(self):
        for where, name, value in (
            (market, "this_moment", lambda: datetime.fromisoformat(self.now).replace(tzinfo=IST)),
            (lookup, "today", lambda: date.fromisoformat(self.now[:10])),
            (market, "get_latest_quote", lambda ticker: self.quote),
            (market, "get_rescaled_history", lambda ticker, days: NIFTY),
            (lookup, "get_rescaled_history", lambda ticker, days: NIFTY),
            (market, "get_snapshot_rows", lambda max_age_hours=None: ROWS),
            (screener, "get_snapshot_rows", lambda max_age_hours=None: ROWS),
            (market, "_list_of_the_evening", lambda: self.listed),
            (market.news_service, "headlines", lambda query, days, limit: []),
        ):
            patched = mock.patch.object(where, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def said(self, question, *before):
        history = [turn for text in before for turn in ({"role": "user", "content": text}, {"role": "assistant", "content": "…"})]
        answer = market_answer(in_full(question, history))
        return answer and answer.text


class HoursTests(WithNumbers):
    def test_today(self):
        for now, wanted in (
            (HOLIDAY, "NSE is closed today, Friday 25 December 2026 for Christmas. It opens again on Monday 28 December 2026 at 9:15 AM."),
            ("2026-12-26 12:00", "NSE is closed today, Saturday 26 December 2026, as on every weekend. It opens again on Monday 28 December 2026 at 9:15 AM."),
            ("2026-12-28 08:00", "NSE opens today at 9:15 AM and closes at 3:30 PM."),
            ("2026-12-28 13:00", "NSE is open right now, until 3:30 PM."),
            ("2026-12-28 15:30", "NSE has closed for today. It was open from 9:15 AM to 3:30 PM. It opens again on Tuesday 29 December 2026 at 9:15 AM."),
        ):
            self.now = now
            with self.subTest(now):
                self.assertEqual(self.said("Is the market open today?"), wanted)

    def test_other_days(self):
        self.assertEqual(self.said("Is the market open on Monday?"), "Yes. NSE is open on Monday 28 December 2026 from 9:15 AM to 3:30 PM.")
        self.assertTrue(self.said("Will NSE be open tomorrow?").startswith("No. NSE is closed on Saturday 26 December 2026, as on every weekend."))
        self.assertIn("without a break", self.said("What time does the market close?"))
        self.assertIsNone(self.said("Is Nasdaq open today?"))


class HowItDidTests(WithNumbers):
    def test_the_nifty(self):
        self.assertEqual(
            self.said("How is Nifty doing?"),
            "The Nifty 50 fell 1.0% on Thursday 24 December 2026 and closed at 24,750.00. It fell 1.0% over the past week and rose 23.8% over the past month.",
        )
        self.assertTrue(self.said("why did the market rise today?").startswith("The Nifty 50 has not risen lately. It fell 1.0% on Thursday"))
        self.assertIn("Prices show the move and not the reason.", self.said("why did the market fall?"))
        self.assertIn("so far in 2026", self.said("How has Nifty done this year?"))

    def test_while_the_market_is_open(self):
        self.now, self.quote = "2026-12-28 13:00", {"price": 25_245.0, "day": "2026-12-28"}
        self.assertTrue(self.said("How is Nifty doing?").startswith("The Nifty 50 is at 25,245.00 now. So far today it rose 2.0%."))

    def test_a_night_without_the_bar_of_the_day(self):
        self.now, self.quote = "2026-12-29 02:00", {"price": 25_245.0, "day": "2026-12-28"}
        self.assertTrue(self.said("How is Nifty doing?").startswith("The Nifty 50 rose 2.0% on Monday 28 December 2026 and closed at 25,245.00."))

    def test_the_bar_counts_after_the_close(self):
        self.quote = {"price": 24_700.0, "day": "2026-12-24"}  # A little off the official close.
        self.assertIn("closed at 24,750.00", self.said("How is Nifty doing?"))

    def test_a_part_of_the_market(self):
        self.assertEqual(
            self.said("How are banks doing?"),
            "The typical bank share fell 3.0% on Thursday 24 December 2026, rose 6.0% over the past week and 3.0% over the past month. "
            "Among these 5, Bank 5 did best over the past week (rose 10.0%) and Bank 1 worst (rose 2.0%).",
        )

    def test_older_levels_and_what_money_became(self):
        self.assertIn("closed at 20,000.00", self.said("What was Nifty on 5 March 2026?"))
        self.assertIn("would be worth ₹1,23,750", self.said("If I had put 1 lakh in Nifty in March 2026, what would it be worth now?"))
        self.assertIn("was 25,050.00 on", self.said("Nifty all time high"))
        self.assertTrue(self.said("Is Nifty above its 200-day average?").startswith("Yes. The Nifty 50 is "))

    def test_questions_of_another_kind(self):
        for question in (
            "Nifty 50 stocks with RSI below 30", "What is the Nifty 50?", "Which Nifty stocks fell the most this week?", "should I buy Nifty now", "will Nifty rise next week", "how do banks make money",
            "Explain support and resistance", "Why do markets fall in October?", "How did Wall Street do yesterday?", "Banks below book value", "What is a P/E ratio?", "how is the Nifty calculated",
        ):  # fmt: skip
            with self.subTest(question):
                self.assertIsNone(self.said(question))

    def test_what_it_costs(self):
        rows = [{"ticker": f"{symbol}.NS", "symbol": symbol, "market_cap_cr": 100, "trailing_pe": 10 if i % 2 else 40, "price_to_book": 2} for i, symbol in enumerate(screener.NIFTY_50)]
        with mock.patch.object(screener, "get_snapshot_rows", return_value=rows):
            said = self.said("Is the Nifty overvalued?")
        self.assertTrue(said.startswith("The companies of the Nifty 50 together cost about 16 times their profits of the last 12 months (P/E), and 2.0 times their book value (P/B). The typical one costs 25 times"), said)
        self.assertIsNone(self.said("Is the Nifty overvalued?"))  # Too few of its companies are in the table.


class FollowUpTests(WithNumbers):
    def test_what_goes_on_from_the_question_before(self):
        self.assertIn("The typical bank share", self.said("And banks?", "How is the market today?"))
        self.assertIn("The typical bank share", self.said("Why are they falling?", "How are banks doing?"))
        self.assertIn("Its RSI is", self.said("What is its RSI?", "How is Nifty doing?"))
        self.assertIn("over the past six months", self.said("And over the last 6 months?", "How is Nifty doing?"))
        self.assertIsNone(self.said("And banks?", "What is a P/E ratio?"))
        self.assertIsNone(self.said("Is it a good time to buy?", "How are banks doing?"))

    def test_only_a_time(self):
        self.assertEqual([only_when(text) for text in ("And over the last 5 years?", "since 2020", "How has TCS done over the last year?")], ["over the last 5 years", "since 2020", None])


class CallTests(WithNumbers):
    def test_the_list(self):
        said = self.said("What are your calls for Monday?")
        self.assertTrue(said.startswith("For Monday 28 December 2026 Bullseye has three sell calls: Adani Total Gas, Swiggy and Hindustan Copper. The model gives each a 61% chance of trailing the market that day."), said)
        self.assertTrue(said.endswith("they are research, not advice."))
        self.assertTrue(self.said("Which stock should I buy today?").startswith("There are no buy calls at the moment"))

    def test_an_evening_without_calls(self):
        self.listed = evening(withheld_reason="No share passed the bar.")
        self.assertTrue(self.said("Any picks for Monday?").startswith("Bullseye has no call for Monday 28 December 2026. No share passed the bar."))

    def test_a_list_that_is_over(self):
        self.now = "2026-12-28 16:00"
        self.assertTrue(self.said("today's calls").startswith("The last list was today's and that session is over. The next one comes out this evening"))

    def test_the_record(self):
        said = self.said("How accurate are your calls?")
        self.assertTrue(said.startswith("Since 29 October 2026, 276 calls could be traded as planned and 148 of them made money (54%). After costs a call made 0.09% on average."), said)

    def test_how_the_last_calls_ended(self):
        def ended(symbol, move, plan, made=None, **more):
            return {"symbol": symbol, "direction": "SELL", "move_pct": move, "plan": plan, "plan_pct": made, "moved": move < 0, **more}

        record = RECORD["live_record"] | {
            "sessions": [
                {"date": "2026-12-24", "calls": [ended("SWIGGY", -0.99, "held", 0.84), ended("BANK1", 1.3, "stopped", -1.5)]},
                {"date": "2026-12-23", "calls": [ended("SWIGGY", -2.0, "skipped"), ended("BANK2", -3.1, "target", 0.4, plan_rest="stopped")]},
            ]
        }
        self.listed = evening(live_record=record)
        lines = self.said("How did the sells do this week?").splitlines()
        # The record starts on Wednesday, so it does not say "this week".
        self.assertEqual(lines[0], "In the last two sessions 3 of 4 sell calls fell from the open to the close. Traded as planned, 2 of 3 made money, and a trade lost 0.09% on average after costs.")
        self.assertEqual(lines[2], "- Thursday 24 December: SWIGGY fell 1.0% and the trade made 0.8%. Bank 1 rose 1.3% and the trade lost 1.5% (stopped out).")
        self.assertEqual(lines[3], "- Wednesday 23 December: SWIGGY fell 2.0%, not traded because it opened too low to sell. Bank 2 fell 3.1% and the trade made 0.4% (target reached, the rest stopped out).")
        self.assertTrue(lines[-1].startswith("Since 29 October 2026, 148 of 276 trades made money (54%), and a trade made 0.09% on average."), lines[-1])
        for question, start in (
            ("Were yesterday's calls right?", "On Thursday 24 December 2026 1 of 2 sell calls fell"),
            ("Results of Wednesday's calls", "On Wednesday 23 December 2026 2 of 2 sell calls fell"),
            ("today's calls result", "NSE is closed today. On Thursday 24 December 2026 1 of 2"),
        ):
            with self.subTest(question):
                self.assertTrue(self.said(question).startswith(start), self.said(question))
        self.now = "2026-12-24 12:00"
        self.listed = evening(live_record=record | {"sessions": record["sessions"][1:]})
        self.assertTrue(self.said("How did today's calls go?").startswith("Today's calls have no result yet. On Wednesday 23 December 2026 2 of 2"))
        self.assertTrue(call_on("how did the call on it do?", "SWIGGY", "Swiggy").text.startswith("On Wednesday 23 December 2026 1 of 1 calls on Swiggy fell from the open to the close.\n\n- Wednesday"))
        self.assertEqual(call_on("Was your call on it right?", "TCS", "TCS").text, "On Wednesday 23 December 2026 Bullseye had no call on TCS.")
        for question in ("How do your calls work?", "Has the sell-off ended?", "Did RSI signals work this year?", "Did the analysts' predictions turn out right?", "Did the company that buys Tata Steel do well?"):
            with self.subTest(question):
                self.assertIsNone(market._how_they_went(question))

    def test_one_share_on_the_list(self):
        for question in ("Why it?", "Why is it a sell?", "What is your call on it?", "Will it fall tomorrow?"):
            with self.subTest(question):
                said = call_on(question, "SWIGGY", "Swiggy").text
                self.assertTrue(said.startswith("Bullseye has a sell call on Swiggy for Monday 28 December 2026. The model gives it a 61% chance of trailing the market that day."), said)
                self.assertIn("on 24 December 2026: up 12.6% over 20 sessions; RSI 17: heavily sold.", said)
        said = call_on("What is the target?", "SWIGGY", "Swiggy").text
        # In a broker's steps of 5 paise, as in the mail: the plan says 191.51 and 203.83.
        self.assertIn("The target is ₹191.50 and the stop-loss ₹220.35.", said)
        self.assertIn("unless it opens below ₹203.85. Buy back at ₹191.50 or at the close, and get out at ₹220.35 if it rises instead.", said)

    def test_a_target_for_half_of_the_shares_is_not_passed_off_as_a_forecast(self):
        plan = {"target_price": 20.55, "stop_price": 21.67, "skip_below": 20.74, "target_share": 0.5, "target_pct": 0.0222, "stop_pct": 0.031}
        call = called("YESBANK", "Yes Bank Ltd.", chance=0.59)
        call["explanation_json"]["forecast"]["plan"] = plan
        with mock.patch.object(market, "_list_of_the_evening", lambda: evening(call)):
            said = call_on("What is the target?", "YESBANK", "Yes Bank").text
        self.assertIn("The target for half of the shares is ₹20.55 and the stop-loss ₹21.65.", said)
        self.assertIn("Buy back half at ₹20.55 if it gets there and the rest at the close, and get out at ₹21.65 if it rises instead.", said)
        self.assertIn("From another price, set the stop 3.1% above it and the target 2.2% below it. The target is a price to take some profit at, not a forecast.", said)

    def test_a_share_that_is_not(self):
        said = call_on("Will it go up tomorrow?", "TCS", "TCS").text
        self.assertTrue(said.startswith("Nobody can know that. Bullseye has no call on TCS for Monday 28 December 2026. Its calls for that day are on Adani Total Gas, Swiggy and Hindustan Copper."), said)
        for question in ("Why it?", "Why did it fall?", "Which stop-loss should I use for it?", "What is its revenue forecast?", "Backtest: buy it with a 5% target"):
            with self.subTest(question):
                self.assertIsNone(call_on(question, "TCS", "TCS"))


class SiteTests(WithNumbers):
    def test_who_and_what(self):
        self.assertIn("SEBI", self.said("Are you SEBI registered?"))
        self.assertTrue(self.said("What can you do?"))
        self.assertTrue(self.said("Is Bullseye free?"))


if __name__ == "__main__":
    unittest.main()
