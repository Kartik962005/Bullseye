"""Ask: which company a question means, what kind of question it is, and the answers worked out without a model."""
import unittest
from datetime import date
from unittest import mock

import pandas as pd

from app.services import ask_ai_service as ask
from app.services import ask_ai_history_service as kept
from app.services import stock_ai_service as one_share
from app.services.llm_client import plain_dashes
from app.services.rule_chat import test_asked as asked_to_test  # Under its own name it would look like a test.
from app.services.share_finder import find_share, find_shares, index_in, index_name, without_names


def listed(symbol, name, full_name=None, exchange="NSE"):
    share = {"symbol": symbol, "name": name, "exchange": exchange, "ticker": f"{symbol}.NS" if exchange == "NSE" else symbol}
    return {**share, "full_name": full_name} if full_name else share


SHARES = [
    listed("RELIANCE", "Reliance Industries", "Reliance Industries Limited"),
    listed("RPOWER", "Reliance Power", "Reliance Power Limited"),
    listed("TCS", "TCS", "Tata Consultancy Services Limited"),
    listed("INFY", "Infosys", "Infosys Limited"),
    listed("HDFCBANK", "HDFC Bank", "HDFC Bank Limited"),
    listed("HDFCAMC", "HDFC AMC", "HDFC Asset Management Company Limited"),
    listed("ICICIBANK", "ICICI Bank", "ICICI Bank Limited"),
    listed("SBIN", "State Bank of India", "State Bank of India"),
    listed("BANKINDIA", "Bank of India", "Bank of India Limited"),
    listed("INDIANB", "Indian Bank", "Indian Bank"),
    listed("CENTRALBK", "Central Bank", "Central Bank of India"),
    listed("HINDUNILVR", "Hindustan Unilever", "Hindustan Unilever Limited"),
    listed("NILE", "Nile", "Nile Limited"),
    listed("LT", "Larsen & Toubro", "Larsen & Toubro Limited"),
    listed("LTF", "L&T Finance", "L&T Finance Limited"),
    listed("M&M", "Mahindra & Mahindra", "Mahindra & Mahindra Limited"),
    listed("M&MFIN", "Mahindra & Mahindra Financial Services", "Mahindra & Mahindra Financial Services Limited"),
    listed("BAJAJ-AUTO", "Bajaj Auto", "Bajaj Auto Limited"),
    listed("TMPV", "Tata Motors Passenger Vehicles", "Tata Motors Passenger Vehicles Limited"),
    listed("TMCV", "Tata Motors Commercial Vehicles", "Tata Motors Limited"),
    listed("ETERNAL", "ETERNAL LIMITED", "Eternal Limited"),
    listed("BHARTIARTL", "Bharti Airtel", "Bharti Airtel Limited"),
    listed("ADANIENT", "Adani Enterprises", "Adani Enterprises Limited"),
    listed("ADANIGREEN", "Adani Green", "Adani Green Energy Limited"),
    listed("ATGL", "Adani Total Gas", "Adani Total Gas Limited"),
    listed("OIL", "Oil India", "Oil India Limited"),
    listed("IDEA", "Vodafone Idea", "Vodafone Idea Limited"),
    listed("SAIL", "SAIL", "Steel Authority of India Limited"),
    listed("BSE", "BSE Ltd", "BSE Limited"),
    listed("GICRE", "General Insurance", "General Insurance Corporation of India"),
    listed("JBCHEPHARM", "JB Chemicals", "J. B. Chemicals & Pharmaceuticals Limited"),
    listed("NESTLEIND", "Nestle India", "Nestlé India Limited"),
    listed("SUPREMEIND", "Supreme Industries", "Supreme Industries Limited"),
    listed("SUPREME", "Supreme Holdings & Hospitality", "Supreme Holdings & Hospitality (India) Limited"),
    listed("SYMPHONY", "Symphony", "Symphony Limited"),
    listed("HAL", "Hindustan Aeronautics", "Hindustan Aeronautics Limited"),
    listed("LOW", "Lowe's", exchange="NYSE"),
    listed("T", "AT&T", exchange="NYSE"),
    listed("HAL", "Halliburton", exchange="NYSE"),
    listed("AAPL", "Apple", exchange="NASDAQ"),
    listed("GOOGL", "Alphabet Class A", exchange="NASDAQ"),
]


class WhichCompanyTests(unittest.TestCase):
    def check(self, wanted):
        for question, ticker in wanted.items():
            with self.subTest(question):
                self.assertEqual(find_share(question, SHARES), ticker)

    def test_codes_names_and_what_people_say(self):
        self.check({
            "What was the price of INFY on 15 Oct 2024?": "INFY.NS",
            "how is hdfc bank doing": "HDFCBANK.NS",
            "sbi": "SBIN.NS",
            "results of state bank of india": "SBIN.NS",
            "bank of india": "BANKINDIA.NS",
            "l&t": "LT.NS",
            "Larsen and Toubro": "LT.NS",
            "l & t finance": "LTF.NS",
            "mahindra and mahindra": "M&M.NS",
            "bajaj auto": "BAJAJ-AUTO.NS",
            "BAJAJ-AUTO": "BAJAJ-AUTO.NS",
            "zomato share price": "ETERNAL.NS",
            "airtel": "BHARTIARTL.NS",
            "hindustan unilever": "HINDUNILVR.NS",
            "reliance": "RELIANCE.NS",
            "reliance power": "RPOWER.NS",
            "hdfc amc": "HDFCAMC.NS",
            "adani green": "ADANIGREEN.NS",
            "adani total gas": "ATGL.NS",
            "J. B. Chemicals": "JBCHEPHARM.NS",
            "jb chemicals": "JBCHEPHARM.NS",
            "nestle india": "NESTLEIND.NS",
            "supreme holdings": "SUPREME.NS",
            "Tata Motors Passenger Vehicles": "TMPV.NS",
            "golden cross on tcs.ns": "TCS.NS",
            "What's Apple's P/E?": "AAPL",
            "google": "GOOGL",
            "HAL": "HAL.NS",
        })

    def test_ordinary_words_are_not_companies(self):
        self.check({
            "Cheap, profitable mid caps with low debt": None,
            "LOW DEBT STOCKS": None,
            "why can't I beat the market": None,
            "is this a good idea?": None,
            "oil stocks near their all time high": None,
            "BSE stocks with low debt": None,
            "which indian bank stocks are cheap": None,
            "adani group shares": None,
            "what does the central bank do": None,
            "general insurance companies": None,
        })

    def test_an_ordinary_word_counts_when_the_company_is_meant(self):
        self.check({
            "should I buy IDEA now": "IDEA.NS",
            "OIL share price": "OIL.NS",
            "sail": "SAIL.NS",
            "bse limited": "BSE.NS",
            "symphony share price": "SYMPHONY.NS",
            "Symphony": "SYMPHONY.NS",
            "indian bank results": "INDIANB.NS",
        })

    def test_all_that_are_named_in_their_order(self):
        self.assertEqual(find_shares("Is HDFC Bank dearer than ICICI Bank or SBI?", SHARES), ["HDFCBANK.NS", "ICICIBANK.NS", "SBIN.NS"])
        self.assertEqual(find_shares("TCS vs tcs.ns", SHARES), ["TCS.NS"])
        self.assertEqual(find_shares("anything", []), [])

    def test_the_other_company_of_a_comparison(self):
        prices = pd.DataFrame({"date": pd.bdate_range("2026-01-01", periods=30), **{k: 100.0 for k in ("open", "high", "low", "close", "volume")}})
        with (
            mock.patch.object(one_share, "get_rescaled_history", return_value=prices) as asked,
            mock.patch.object(one_share, "_fundamental_context", return_value=[]),
        ):
            other, _ = one_share._comparison_context("Is TCS dearer than Apple or Infosys?", "TCS.NS", SHARES)
        self.assertEqual(other, "INFY.NS")  # An Indian share is compared with an Indian one.
        self.assertEqual(asked.call_args.args[0], "INFY.NS")


    def test_an_index_is_not_its_shares(self):
        wanted = {
            "How is Nifty doing?": "^NSEI", "nifty 50 level": "^NSEI", "Is Bank Nifty up?": "^NSEBANK", "NIFTYBANK": "^NSEBANK", "nifty it today": "^CNXIT", "Sensex on 5 March 2024": "^BSESN",
            "Nifty 50 stocks with RSI below 30": None, "What is Nifty Next 50?": None, "nifty midcap 100": None, "best Nifty ETF": None, "Nifty pharma": None, "How is TCS doing?": None,
        }  # fmt: skip
        self.assertEqual({text: index_in(text) for text in wanted}, wanted)
        self.assertEqual((index_name("^NSEI"), index_name("TCS.NS")), ("the Nifty 50", None))
        self.assertEqual(without_names("Buy the Nifty when it falls 5%, or Bank Nifty", SHARES), "Buy it when it falls 5%, or it")


class OneShareTests(unittest.TestCase):
    """The answers about one share that are put together without a model."""

    MOVES = {"day": -0.4, "week": -1.5, "month": 16.3}

    def test_a_question_that_takes_the_wrong_move_for_granted(self):
        self.assertEqual(one_share.not_so("Why did Swiggy rise this month?", "Swiggy", self.MOVES), "")
        self.assertEqual(one_share.not_so("Why did Swiggy fall this month?", "Swiggy", self.MOVES), "Swiggy has not fallen over the past month. ")
        self.assertEqual(one_share.not_so("Why is Swiggy up today?", "Swiggy", self.MOVES), "Swiggy has not risen lately. ")

    def test_no_reason_for_a_move_that_nothing_shows(self):
        said = "TCS fell 25% over the past year. The fall was driven by weak demand in America. Its P/E is 17."
        self.assertEqual(one_share._without_reasons(said), "TCS fell 25% over the past year. Its P/E is 17.")

    def test_numbers_with_their_units(self):
        self.assertEqual(ask._not_in("It made 12.3% over 26 trades, and 5 of them lost.", "made 12.34%, 26 trades"), ["5"])
        self.assertEqual(ask._not_in("Fewer than forty percent won.", "38 of 100"), ["forty"])
        for column, value, wanted in (("market_cap", 5_00_00_00_000, "crore"), ("trailing_pe", 12.345, "12.3"), ("roe", None, None)):
            said = ask._with_its_unit(column, value)
            self.assertTrue(said is None if wanted is None else wanted in said, said)


class FollowUpTests(unittest.TestCase):
    ABOUT_TCS = [{"role": "user", "content": "How has TCS done over the last year?"}, {"role": "assistant", "content": "TCS fell 22.1%. Infosys fell less."}]
    MOVERS = [{"role": "user", "content": "Biggest gainers?"}, {"role": "assistant", "content": "Supreme Holdings rose the most, by 19.98%."}]

    def test_a_question_without_a_name_is_about_the_share_before(self):
        for question in ("What is its P/E?", "And that company's debt?", "Did it fall today?", "Is it overvalued?", "Should I sell it?", "how has the stock done since"):
            with self.subTest(question):
                self.assertEqual(ask._resolve_recent_stock_reference(question, self.ABOUT_TCS, SHARES), "TCS.NS")
        self.assertEqual(ask._resolve_recent_stock_reference("Tell me about the top gainer", self.MOVERS, SHARES), "SUPREME.NS")

    def test_what_was_asked_about_comes_before_what_the_answer_mentions(self):
        chat = [{"role": "user", "content": "Is TCS cheap?"}, {"role": "assistant", "content": "Infosys is cheaper than TCS."}]
        self.assertEqual(ask._last_share(chat, SHARES), "TCS.NS")
        self.assertEqual(ask._last_share([*chat, *self.MOVERS], SHARES), "SUPREME.NS")
        self.assertIsNone(ask._last_share([{"role": "user", "content": "What is a P/E?"}], SHARES))

    def test_a_comparison_keeps_the_share_before(self):
        with mock.patch.object(ask, "_about_a_share", return_value={"answer": "Yes.", "suggestions": []}) as about:
            ask.run_ask_ai("How does that compare with Infosys?", self.ABOUT_TCS, SHARES)
        self.assertEqual(about.call_args.args[:2], ("How does that compare with Infosys? (TCS.NS)", "TCS.NS"))
        self.assertEqual(find_shares(about.call_args.args[0], SHARES), ["INFY.NS", "TCS.NS"])

    def test_other_questions_are_not(self):
        for question in ("What is a P/E ratio?", "Is it a good time to buy banks?", "Show me the top 10 banks", "Which of these are cheap?", "Is it true that markets fall in October?"):
            with self.subTest(question):
                self.assertIsNone(ask._resolve_recent_stock_reference(question, self.ABOUT_TCS, SHARES))
        self.assertIsNone(ask._resolve_recent_stock_reference("What is its P/E?", [], SHARES))

    def test_a_list_question_takes_the_list_with_it(self):
        chat = [{"role": "user", "content": "Banks below book value"}, {"role": "assistant", "content": "11 banks fit."}]
        self.assertEqual(ask._list_before(chat), "Banks below book value")
        self.assertEqual(ask._list_before([*chat, {"role": "user", "content": "Which of these pay a dividend?"}]), "Banks below book value. Then, from that list only: Which of these pay a dividend")
        self.assertIsNone(ask._list_before([{"role": "user", "content": "What is a P/E?"}]))
        asked = {}
        for question in ("Which of these pay a dividend?", "Pharma with ROE over 20"):
            with mock.patch.object(ask, "intelligent_smart_search", return_value={"mode": "answer"}) as search:
                ask._screening_answer(question, SHARES, chat)
            asked[question] = search.call_args.args[0]
        self.assertEqual(asked, {
            "Which of these pay a dividend?": "Banks below book value. Then, from that list only: Which of these pay a dividend",
            "Pharma with ROE over 20": "Pharma with ROE over 20",
        })

    def test_the_target_of_a_call_and_the_nifty_are_about_the_share_before(self):
        for question, function in (("What is the target?", "call_on"), ("Has it beaten the Nifty?", "against")):
            with self.subTest(question), mock.patch.object(ask, "call_on", return_value=None) as call_on, mock.patch.object(ask, "against", return_value="So it did worse.") as against, mock.patch.object(ask, "_about_a_share", return_value={"answer": "", "suggestions": []}):
                ask.run_ask_ai(question, self.ABOUT_TCS, SHARES)
                self.assertEqual((call_on if function == "call_on" else against).call_args.args[1], "TCS" if function == "call_on" else "TCS.NS")

    def test_only_a_time_goes_on_about_the_share_before(self):
        with mock.patch.object(ask, "_looked_up", return_value={"answer": "It fell.", "suggestions": []}) as looked_up:
            ask.run_ask_ai("And over the last 5 years?", self.ABOUT_TCS, SHARES)
        self.assertEqual(looked_up.call_args.args[:2], ("How has it done over the last 5 years? (TCS.NS)", "TCS.NS"))

    def test_nothing_to_tap_that_was_just_asked(self):
        answer = {"answer": "Done.", "suggestions": ["What is its RSI?", "Backtest TCS", "How has TCS done over the last year?"]}
        with mock.patch.object(ask, "_answered", return_value=answer):
            result = ask.run_ask_ai("what is its rsi", self.ABOUT_TCS, SHARES)
        self.assertEqual(result["suggestions"], ["Backtest TCS"])


class KindOfQuestionTests(unittest.TestCase):
    def test_each_goes_to_the_right_place(self):
        wanted = {
            "What was the price of INFY on 15 Oct 2024?": "PRICE",
            "Current RSI and 50-day average for HDFCBANK": "TECHNICAL",
            "Support and resistance levels of INFY": "TECHNICAL",
            "Show me the biggest gainers on the last trading day": "MOVERS",
            "Biggest falls over the past week": "MOVERS",
            "Which stocks rose the most today?": "MOVERS",
            "Banks below book value with ROE above 10": "SCREENER",
            "Cheap, profitable mid caps with low debt": "SCREENER",
            "Average P/E by sector": "SCREENER",
            "What would ₹10,000 put into TCS in January 2022 be worth now?": "ROI",
            "What is a P/E ratio, and what counts as a good one?": "GENERAL",
            "What does a P/E ratio tell me?": "GENERAL",
            "Why can a strategy that wins 70% of trades still lose money?": "GENERAL",
        }
        for question, kind in wanted.items():
            with self.subTest(question):
                self.assertEqual(ask._classify(question, find_share(question, SHARES)), kind)


class RuleChatTests(unittest.TestCase):
    """Which rule to test on which share, from the question and the chat before it."""

    RULE = "Backtest: buy TCS when RSI crosses below 30, sell when it crosses 70"
    ON_ALL = "Which NSE stocks do best with a golden cross strategy?"
    EMAIL = "Email me when a large company falls 5% in a day"

    def share(self, text):
        return find_share(text, SHARES)

    def said(self, question, *before):
        history = [turn for text in before for turn in ({"role": "user", "content": text}, {"role": "assistant", "content": "On Infosys this rule made 12% after costs."})]
        asked = asked_to_test(question, self.share(question), history, self.share)
        if not asked:
            return None
        kind = "email" if asked.watch else "best" if asked.best else "result" if asked.about else asked.ticker or "all"
        return f"{kind}, {len(asked.texts) - 1} changes" if len(asked.texts) > 1 else kind

    def check(self, wanted, *before):
        for question, kind in wanted.items():
            with self.subTest(question):
                self.assertEqual(self.said(question, *before), kind)

    def test_a_question_with_a_rule(self):
        self.check({
            self.RULE: "TCS.NS",
            "If I buy TCS after it falls 5% in a week and sell on a 3% bounce, does it work?": "TCS.NS",
            "Does buying the dip work on TCS?": "TCS.NS",
            "RSI strategy on INFY": "INFY.NS",
            "Would buying HDFC Bank on every 3% fall have made money?": "HDFCBANK.NS",
            self.ON_ALL: "all",
            "Buy large caps when RSI is below 30 and hold 10 days": "all",
            self.EMAIL: "email",
            "Alert me when a stock crosses its 200-day average": "email",
        })

    def test_questions_without_one(self):
        self.check(dict.fromkeys((
            "Why did TCS fall 5% today?", "Which stocks fell more than 5% this week?", "If I bought TCS a year ago, what would I have now?", "I bought TCS at 3500, it is down 10%, should I sell?",
            "Is TCS a buy after its 10% fall?", "What is a golden cross?", "Explain the RSI strategy", "Why can a strategy that wins 70% of trades still lose money?", "Banks below book value",
            "Current RSI and 50-day average for TCS", "How do I use RSI to buy stocks?", "Show stocks with RSI below 30", "What are the best stocks to buy today?", "What was the price of TCS on 5 March 2025?",
        )))  # fmt: skip

    def test_what_follows_a_test(self):
        self.check({
            "Add an 8% stop-loss to this rule": "TCS.NS, 1 changes",
            "sell when RSI crosses 60 instead": "TCS.NS, 1 changes",
            "And over the last 3 years?": "TCS.NS, 1 changes",
            "Try it on SBI with a 5% stop": "SBIN.NS, 1 changes",
            "What about Infosys?": "INFY.NS",
            "Test this rule on all NSE shares": "all",
            "Email me when this rule fires": "email",
            "Why did it lose?": "result",
            "How would costs change this?": "result",
            "What is its P/E?": None,
            "What is a stop-loss?": None,
            "How has TCS done over the last year?": None,
            "Now buy when it crosses its 200-day average": "TCS.NS",
        }, self.RULE)

    def test_what_follows_a_test_on_many_shares(self):
        self.check({"Which was the best one?": "best", "And only on banks?": "all, 1 changes", "Test it on bank stocks": "all, 1 changes", "Why did the test lose 5%?": "result", "How about TCS?": "TCS.NS", "Email me when this rule fires": "email"}, self.ON_ALL)
        self.check({"Add an 8% stop-loss to this rule": "INFY.NS, 1 changes"}, self.ON_ALL, "Show me the best share for this rule in detail")
        self.check({"Add a 10% profit target": "email, 1 changes"}, self.EMAIL)

    def test_another_question_in_between_ends_it(self):
        self.check({"and Infosys?": None, "Add a 5% stop to this rule": "TCS.NS, 1 changes"}, self.RULE, "What is its P/E?")

    def test_a_rule_for_an_index(self):
        def share_or_index(text):
            return self.share(text) or index_in(text)

        rule = "Backtest: buy Nifty when RSI crosses below 30, sell when it crosses 70"
        asked = asked_to_test(rule, share_or_index(rule), [], share_or_index)
        self.assertEqual((asked.ticker, asked.rule(SHARES)["buy_expr"]), ("^NSEI", asked_to_test(self.RULE, "TCS.NS", [], self.share).rule(SHARES)["buy_expr"]))
        chat = [{"role": "user", "content": rule}, {"role": "assistant", "content": "It made 8.5%."}]
        self.assertEqual(asked_to_test("And on Bank Nifty?", "^NSEBANK", chat, share_or_index).ticker, "^NSEBANK")
        its_shares = asked_to_test("Test it on Nifty 50 stocks", None, chat, share_or_index)
        self.assertEqual((its_shares.ticker, its_shares.shares(), its_shares.rule(SHARES)["buy_expr"]), (None, {"nifty_50": True}, asked.rule(SHARES)["buy_expr"]))

    def test_no_emails_about_an_index(self):
        answer = ask.run_ask_ai("Email me when Nifty falls 2% in a day", [], SHARES)
        self.assertTrue(answer["answer"].startswith("I cannot watch an index yet."), answer["answer"])

    def test_the_rule_is_read_without_the_shares(self):
        asked = asked_to_test("Buy State Bank of India or L&T when it falls 5% in a week, sell after a month", "SBIN.NS", [], self.share)
        self.assertEqual({name: asked.rule(SHARES)[name] for name in ("buy_expr", "hold_days")}, {"buy_expr": "(df['week_return'] <= -5)", "hold_days": 21})
        self.assertEqual(without_names("Buy M & M and SBIN.NS, not reliance power", SHARES), "Buy it and it, not it")
        banks = asked_to_test("Buy bank stocks when RSI is below 30, sell at 70", None, [], self.share)
        self.assertEqual((banks.shares(), banks.rule(SHARES)["buy_expr"]), ({"include_sectors": ["Banks"]}, "(df['RSI_14'] < 30)"))


class MoversTests(unittest.TestCase):
    ROWS = [{"name": "Supreme Holdings Limited", "ticker": "SUPREME.NS", "change_pct": 19.98, "close": 32.91}] * 10

    def said(self, prompt, rows=None, **more):
        with mock.patch.object(ask, "_target_date", return_value=more.pop("asked", None)):
            return ask._movers_said(prompt, rows or self.ROWS, **{"losers": False, "session": "2026-12-24", **more})

    def test_one_sentence_and_the_list_below(self):
        self.assertEqual(
            self.said("biggest gainers"),
            f"Supreme Holdings rose the most on {ask._long_day(date(2026, 12, 24))}, by 19.98% to ₹32.91. The 10 biggest rises are below.",
        )
        self.assertIn("over the past week", self.said("biggest gainers this week", window="week"))

    def test_it_says_which_day_it_is_not(self):
        self.assertIn(f"The market was closed on {ask._long_day(date(2026, 12, 25))}", self.said("gainers today", asked=date(2026, 12, 25)))
        self.assertIn("are not in yet", self.said("gainers today", asked=date(2026, 12, 28)))
        self.assertIn("Only the latest session is kept", self.said("gainers on Monday", asked=date(2026, 12, 21)))
        self.assertIn("circuit limit", self.said("stocks in upper circuit"))


class WordsTests(unittest.TestCase):
    def test_signs_become_words(self):
        self.assertEqual(plain_dashes("Support ≈ ₹1,030 (≈ 5% lower)"), "Support about ₹1,030 (about 5% lower)")
        self.assertEqual(plain_dashes("ROE ≥15% and debt ≤ 0.5"), "ROE at least 15% and debt at most 0.5")
        self.assertEqual(plain_dashes("**Norms** — some sectors"), "**Norms**: some sectors")

    def test_a_saved_chat_remembers_its_list(self):
        answer = {"mode": "screener", "screener": {"explanation": "Banks below book value", "rows": [{"stock": {"symbol": "CANBK"}}, {"stock": {"symbol": "DCBBANK"}}]}}
        self.assertEqual(kept._assistant_data(answer)["screener"], answer["screener"])
        self.assertEqual(kept.compact_structured_summary(answer), "Previous list (Banks below book value): CANBK, DCBBANK")


if __name__ == "__main__":
    unittest.main()
