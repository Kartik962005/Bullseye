"""Ask: which company a question means, what kind of question it is, and the answers worked out without a model."""
import unittest
from datetime import date
from unittest import mock

import pandas as pd

from app.services import ask_ai_service as ask
from app.services import ask_ai_history_service as kept
from app.services import llm_client
from app.services import stock_ai_service as one_share
from app.services.llm_client import chat_with_facts, numbers_not_in, plain_dashes, wrong_way_round
from app.services.market_answer import Said
from app.services.rule_chat import test_asked as asked_to_test  # Under its own name it would look like a test.
from app.services.share_finder import find_share, find_shares, index_in, index_name, other_name, without_names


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
            others = one_share._compared_with("Is TCS dearer than Apple or Infosys?", "TCS.NS", SHARES)
        self.assertEqual(list(others), ["Infosys"])  # An Indian share is compared with an Indian one.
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
        self.assertEqual(numbers_not_in("It made 12.3% over 26 trades, and 5 of them lost.", "made 12.34%, 26 trades"), ["5"])
        self.assertEqual(numbers_not_in("Fewer than forty percent won.", "38 of 100"), ["forty"])
        self.assertEqual(numbers_not_in("Over 6 months it stayed above its 200-day average.", ""), [])

    def test_what_to_buy_is_left_to_the_reader(self):
        said = "ITC appears to be the better buy compared to HUL. Its P/E is 20. If you prefer a higher yield, SBI is a good investment."
        self.assertEqual(one_share._without_advice(said), "Its P/E is 20.")
        for right in ("Whether it is a good buy depends on your own plans.", "It is not a safe bet at this price.", "Its return on equity is better than that of HUL."):
            with self.subTest(right):
                self.assertEqual(one_share._without_advice(right), right)

    def test_a_number_said_of_another_time(self):
        rows = [["Year to date %", -24.73], ["From 52-week high %", -42.33], ["1 year %", -20.04], ["6 months %", 8.0]]
        self.assertEqual(one_share._mixed_up("Nvidia is down 42.3% this year.", rows), ["42.3% (this year)"])
        self.assertEqual(one_share._mixed_up("It fell 24.7% this year, and 25% over the past year.", rows), ["25% (1 year)"])
        for right in (
            "Nvidia is down 24.7% this year and stands 42.3% below its highest price.", "Over the past year, it fell 20%.", "It rose 8% over the past six months but is down 25% year to date.", "Over the past year it rose more than 3% on 18 days.", "Its revenue grew 60% over the past year.",
        ):  # fmt: skip
            with self.subTest(right):
                self.assertEqual(one_share._mixed_up(right, rows), [])

    def test_which_company_has_more_of_what(self):
        tcs = [["P/E (trailing)", "17.32 (sector median 22.67)"], ["Return on equity %", "45.6 (sector median 13.6)"], ["Price / book", 7.51], ["Market cap", "₹8.94 lakh crore"]]
        infosys = [["P/E (trailing)", "14.45 (sector median 22.67)"], ["Return on equity %", None], ["Price / book", 7.51]]
        tcs, infosys = [["1 year %", -24.0], ["From 52-week high %", -26.2], *tcs], [["1 year %", -33.8], ["From 52-week high %", -37.0], *infosys]
        self.assertEqual(
            one_share._side_by_side({"TCS": tcs, "Infosys": infosys}).split("\n"),
            ["Side by side:", "P/E (trailing): TCS (17.32) has a higher one than Infosys (14.45)", "Its 52-week high: TCS (26.2% below) is closer to it than Infosys (37.0% below)", "Change of the price over the past year: TCS (fell 24.0%) did better than Infosys (fell 33.8%)"],
        )  # fmt: skip
        self.assertIn("P/E (trailing): TCS (17.32) has the highest one, and the lowest has Wipro (12.0)", one_share._side_by_side({"TCS": tcs, "Infosys": infosys, "Wipro": [["P/E (trailing)", 12.0]]}))
        self.assertEqual(one_share._side_by_side({"TCS": tcs}), "")

    def test_the_wrong_side_of_an_average(self):
        tcs = [["Last close", 100.0], ["20-day average price", 104.0], ["50-day average price", 101.0], ["200-day average price", 95.0]]
        infosys = [["Last close", 100.0], ["200-day average price", 105.0]]
        for right in ("TCS trades below its 20- and 50-day averages but above its 200-day average.", "The 50-day average is above the 200-day average.", "It closed under the 20-day average, and over its 200 day one."):
            with self.subTest(right):
                self.assertEqual(one_share._mixed_up(right, tcs), [])
        self.assertEqual(one_share._mixed_up("It trades above its 50- and 200-day averages.", tcs), ["above the 50-day average"])
        self.assertEqual(one_share._mixed_up("Both trade above their 200-day averages.", tcs + infosys), ["above the 200-day average"])
        self.assertEqual(one_share._mixed_up("TCS is above its 200-day average and Infosys below its 200-day average.", tcs + infosys), [])

    def test_lower_is_lower(self):
        for wrong, said in (
            ("Wipro has a lower price-to-book ratio of 2.28 compared with 2.15 for HDFC Bank.", ["2.28 is not lower than 2.15"]),
            ("Its P/E of 14.5 is higher than the 17.3 of TCS.", ["14.5 is not higher than 17.3"]),
        ):  # fmt: skip
            self.assertEqual(wrong_way_round(wrong), said)
        for right in (
            "HDFC Bank has a lower P/E (18.6 versus 20.2) and a higher dividend yield (1.52% versus 0.73%).", "The lower multiples come despite its higher yield (1.5% versus 0.7%).", "The larger bank trades at a lower P/E (18.6 vs 20.2).",
            "It has a lower P/E, and its return on equity is 16.5% versus 11.0%.", "It fell 22.9% versus 32.6% for Infosys.", "It has a dividend yield of 2.52% that is higher than the sector median. Its return on equity is 11.7%.", "Its P/E of 1,018.6 is higher than 20.2.",
        ):  # fmt: skip
            with self.subTest(right):
                self.assertEqual(wrong_way_round(right), [])

    def test_the_model_hears_once_which_numbers_are_wrong(self):
        ask_it = lambda *said: mock.patch.object(llm_client, "chat", side_effect=[{"text": text} for text in said])  # noqa: E731
        with ask_it("It fell 43%.", "It fell 25%.") as chat:
            self.assertEqual(chat_with_facts([{"role": "user", "content": "How is it?"}], "fell 25.0%")["text"], "It fell 25%.")
            self.assertIn("43", chat.call_args.args[0][-1]["content"])
        with ask_it("It fell 43%.", "It fell 44%.") as chat:
            self.assertIsNone(chat_with_facts([], "fell 25.0%"))
        with ask_it("It fell 25% today.", "It fell 25% this year.") as chat:
            self.assertEqual(chat_with_facts([], "25", lambda said: ["25% (today)"] if "today" in said else [])["text"], "It fell 25% this year.")

    def test_a_company_under_the_name_people_use(self):
        self.assertEqual(other_name("How is zomato doing?", "ETERNAL.NS", "Eternal Limited"), "Zomato")
        for question, ticker, name in (("How is HUL doing?", "HINDUNILVR.NS", "Hindustan Unilever Limited"), ("How is Eternal doing?", "ETERNAL.NS", "Eternal Limited"), ("l&t this year", "LT.NS", "Larsen & Toubro Limited")):
            with self.subTest(question):
                self.assertIsNone(other_name(question, ticker, name))

    def test_a_code_that_two_exchanges_know(self):
        self.assertEqual((ask._company_name("HAL.NS", SHARES), ask._company_name("HAL", SHARES)), ("Hindustan Aeronautics", "Halliburton"))

    def test_amounts_with_their_units(self):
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

    def test_two_companies_are_no_search_among_all_shares(self):
        for question, goes_to in (("Which is cheaper, HDFC Bank or ICICI Bank?", "_about_a_share"), ("Has it beaten Infosys in profit growth?", "_about_a_share"), ("Which banks are cheaper than HDFC Bank and ICICI Bank?", "_screening_answer")):
            with self.subTest(question), mock.patch.object(ask, "_about_a_share", return_value={"answer": "", "suggestions": []}) as about, mock.patch.object(ask, "_screening_answer", return_value={"answer": "", "suggestions": []}) as search:
                ask.run_ask_ai(question, self.ABOUT_TCS, SHARES)
                (about if goes_to == "_about_a_share" else search).assert_called_once()

    def test_a_comparison_that_names_both_sides_needs_no_share_before(self):
        for question, wanted in (
            ("Is it cheaper than Infosys?", True), ("Is Infosys cheaper?", True), ("better than Infosys?", True), ("Has it beaten Infosys this year?", True),
            ("Is Infosys doing better than the Nifty?", False), ("Has Infosys beaten the market?", False), ("Is Infosys better than last year?", False), ("Is Infosys cheaper than TCS?", False), ("How is Infosys doing?", False),
        ):  # fmt: skip
            with self.subTest(question):
                self.assertEqual(ask._lacks_a_side(question, SHARES), wanted)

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
        with mock.patch.object(ask, "shares_did", return_value=Said("It fell.", [])) as did:
            self.assertEqual(ask.run_ask_ai("And over the last 5 years?", self.ABOUT_TCS, SHARES)["answer"], "It fell.")
        self.assertEqual(did.call_args.args, ("How has it done over the last 5 years?", [("TCS.NS", "TCS")]))

    def test_another_share_after_how_the_first_one_did(self):
        with mock.patch.object(ask, "shares_did", return_value=Said("It rose.", [])) as did:
            self.assertEqual(ask.run_ask_ai("And Infosys?", self.ABOUT_TCS, SHARES)["answer"], "It rose.")
        self.assertEqual(did.call_args.args, ("How has it done over the last year?", [("INFY.NS", "Infosys")]))

    def test_which_of_those_named_before(self):
        both = [{"role": "user", "content": "Compare HDFC Bank and ICICI Bank"}, {"role": "assistant", "content": "HDFC Bank is cheaper than SBI too."}]
        one_by_one = [*self.ABOUT_TCS, {"role": "user", "content": "And Infosys?"}, {"role": "assistant", "content": "Infosys fell."}]
        for chat, question, wanted in (
            (both, "Which did better this year?", ["HDFCBANK.NS", "ICICIBANK.NS"]),
            ([*both, {"role": "user", "content": "Which did better this year?"}], "And which is cheaper?", ["HDFCBANK.NS", "ICICIBANK.NS"]),
            (one_by_one, "Which one fell more?", ["TCS.NS", "INFY.NS"]),
            ([*self.ABOUT_TCS, {"role": "user", "content": "Has it beaten Infosys this year?"}], "Which has the better margins?", ["TCS.NS", "INFY.NS"]),
            (self.ABOUT_TCS, "Which did better?", []), (both, "Which stocks did best this year?", []), (both, "Which did better, TCS or Infosys?", []), (self.MOVERS, "Which is cheaper?", []),
        ):  # fmt: skip
            with self.subTest(question):
                self.assertEqual(ask._to_choose_from(question, chat, SHARES), wanted)
        with mock.patch.object(ask, "shares_did", return_value=Said("ICICI Bank did better.", [])) as did:
            ask.run_ask_ai("Which did better this year?", both, SHARES)
        self.assertEqual(did.call_args.args[1], [("HDFCBANK.NS", "HDFC Bank"), ("ICICIBANK.NS", "ICICI Bank")])
        with mock.patch.object(ask, "shares_did", return_value=Said("TCS did better.", [])) as did:
            ask.run_ask_ai("How has it done compared with Infosys this year?", self.ABOUT_TCS, SHARES)
        self.assertEqual(did.call_args.args[1], [("TCS.NS", "TCS"), ("INFY.NS", "Infosys")])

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

    def test_formulas_become_words(self):
        for written, read in (
            ("It is\n  \\[\n  \\text{P/E} = \\frac{\\text{Share price}}{\\text{Earnings per share}}\n  \\]\n- **Next**", "It is\n  P/E = Share price ÷ Earnings per share\n- **Next**"),
            ("So \\(\\frac{120 - 100}{100} \\times 100 = 20\\%\\).", "So (120 - 100) ÷ 100 × 100 = 20%."),
            ("$$R \\approx 5\\%$$", "R about 5%"),
            ("A share at $140 rose to $150.", "A share at $140 rose to $150."),
        ):  # fmt: skip
            with self.subTest(written):
                self.assertEqual(plain_dashes(written), read)

    def test_thin_spaces_become_plain_ones(self):
        for written, read in (
            ("below their book value.\u202fSuryoday stands out at\u00a00.63", "below their book value. Suryoday stands out at 0.63"),
            ("rose 5\u202f% over the 20\u2011day average", "rose 5% over the 20-day average"),
            ("2021\u201105\u201131\u202f\u2192\u202f2026", "2021-05-31 → 2026"),
        ):  # fmt: skip
            with self.subTest(written):
                self.assertEqual(plain_dashes(written), read)

    def test_a_saved_chat_remembers_its_list(self):
        answer = {"mode": "screener", "screener": {"explanation": "Banks below book value", "rows": [{"stock": {"symbol": "CANBK"}}, {"stock": {"symbol": "DCBBANK"}}]}}
        self.assertEqual(kept._assistant_data(answer)["screener"], answer["screener"])
        self.assertEqual(kept.compact_structured_summary(answer), "Previous list (Banks below book value): CANBK, DCBBANK")


if __name__ == "__main__":
    unittest.main()
