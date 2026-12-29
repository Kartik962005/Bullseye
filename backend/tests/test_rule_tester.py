"""Trading rules: read from a sentence, followed through past prices, and said in words."""
import json
import unittest
from unittest import mock

import numpy as np
import pandas as pd

from app.services import rule_scan, strategy_engine
from app.strategies import rule_reader
from app.strategies.expression_guard import ALLOWED_COLUMNS, ExpressionValidationError, validate_expression
from app.strategies.rule_columns import columns_used, with_columns
from app.strategies.rule_reader import NoRule, changed_rule, read_rule, rule_of
from app.strategies.rule_test import costs_of, days_when, follow, how_it_trades, known_at_the_open, run_rule
from app.strategies.rule_words import rule_in_words, words_of


def prices(opens, closes=None, highs=None, lows=None, start="2024-01-01"):
    """Daily bars from Monday 1 January 2024 on."""
    frame = pd.DataFrame({"date": pd.bdate_range(start, periods=len(opens)), "open": opens, "close": closes or opens}).astype({"open": float, "close": float})
    frame["high"] = highs or frame[["open", "close"]].max(axis=1)
    frame["low"] = lows or frame[["open", "close"]].min(axis=1)
    return frame.assign(volume=1000.0)


def trades(rule, *args, **kwargs):
    """What each trade paid and got."""
    bars = with_columns(prices(*args, **kwargs), columns_used(rule["buy_expr"], rule.get("sell_expr")))
    return [(trade.paid, trade.got) for trade in follow(bars, rule)]


ONCE = "(df['close'] == 100)"  # Bought at the next open.


class FollowTests(unittest.TestCase):
    def test_a_close_is_acted_on_at_the_next_open(self):
        rule = {"buy_expr": "df['close'] < 95", "sell_expr": "df['close'] > 115"}
        self.assertEqual(trades(rule, [100, 100, 100, 90, 95, 110, 120, 118]), [(95, 118)])

    def test_what_is_known_at_the_open_is_acted_on_at_once(self):
        gap = {"buy_expr": "(df['open'] <= df['prev_close'] * 0.97)", "hold_days": 0}
        self.assertEqual(trades(gap, [100, 96, 100], closes=[100, 99, 101]), [(96, 99)])
        weekend = {"buy_expr": "(df['date'].dt.weekday == 4)", "sell_expr": "(df['date'].dt.weekday == 0)"}
        self.assertEqual(trades(weekend, [1, 2, 3, 4, 5, 6, 7]), [(5, 6)])  # Friday's open to Monday's.
        for expression, known in {"df['open'] > df['prev_close']": True, "df['close'].shift(1) < 90": True, "df['close'] < 90": False, "(df['open'] > 1) & (df['high'] > 2)": False}.items():
            self.assertEqual(known_at_the_open(expression), known, expression)

    def test_a_stop_sells_at_its_price_or_at_a_lower_open(self):
        rule = {"buy_expr": ONCE, "stop_pct": 5}
        self.assertEqual(trades(rule, [100, 200, 199], lows=[100, 200, 180]), [(200, 190)])
        self.assertEqual(trades(rule, [100, 200, 170]), [(200, 170)])
        self.assertEqual(trades(rule, [100, 200, 199], lows=[100, 180, 199]), [(200, 190)])  # On the day it was bought.

    def test_a_trailing_stop_follows_the_highest_price(self):
        rule = {"buy_expr": ONCE, "stop_pct": 5, "trailing": True}
        self.assertEqual(trades(rule, [100, 100.5, 110, 120, 113, 108]), [(100.5, 113)])  # It opens under the stop at 114.
        self.assertEqual(trades(rule, [100, 100.5, 110, 120, 118], lows=[100, 100.5, 110, 120, 105]), [(100.5, 114)])

    def test_a_target_sells_at_its_price_or_at_a_higher_open(self):
        rule = {"buy_expr": ONCE, "take_profit_pct": 5}
        self.assertEqual(trades(rule, [100, 200, 204], highs=[100, 202, 215]), [(200, 210)])
        self.assertEqual(trades(rule, [100, 200, 220]), [(200, 220)])
        both = {**rule, "stop_pct": 5}  # Which came first is not known: the worse one counts.
        self.assertEqual(trades(both, [100, 200, 200], highs=[100, 200, 215], lows=[100, 200, 185]), [(200, 190)])

    def test_a_holding_time_ends_at_an_open(self):
        self.assertEqual(trades({"buy_expr": ONCE, "hold_days": 2}, [100, 101, 102, 103, 104]), [(101, 103)])

    def test_a_stop_and_a_rule_for_selling_both_count(self):
        rule = {"buy_expr": ONCE, "sell_expr": "df['close'] > 120", "stop_pct": 10}
        self.assertEqual(trades(rule, [100, 101, 125, 126]), [(101, 126)])
        self.assertEqual(trades(rule, [100, 101, 80, 125, 126]), [(101, 80)])

    def test_one_trade_at_a_time(self):
        self.assertEqual(trades({"buy_expr": "df['close'] > 0", "hold_days": 2}, [10, 11, 12, 13, 14, 15, 16]), [(11, 13), (14, 16)])

    def test_no_later_day_can_be_read(self):
        for expression in ("df['close'].shift(-1) > df['close']", "df['close'] == df['close'].max()", "df['close'].diff(-2) > 0"):
            with self.subTest(expression), self.assertRaises(ExpressionValidationError):
                run_rule(prices([1, 2, 3]), {"buy_expr": expression, "hold_days": 1})


class ResultTests(unittest.TestCase):
    def test_costs_the_open_trade_and_just_holding(self):
        bars = prices([100, 100, 110, 100, 100, 105, 120], closes=[100, 101, 111, 100, 104, 106, 125])
        got = run_rule(bars, {"buy_expr": ONCE, "sell_expr": "df['close'] == 111"}, 0.25)
        self.assertEqual([(t["buy_price"], t["sell_price"], t["return_pct"]) for t in got["trades"]], [(100, 100, 0)])
        self.assertEqual((got["open_trade"]["buy_price"], got["open_trade"]["current_price"], got["open_trade"]["return_pct"]), (100, 125, 25))
        numbers = got["summary"]
        self.assertEqual((numbers["total_trades"], numbers["still_open"], numbers["wins"], numbers["losses"], numbers["win_rate"]), (2, 1, 1, 1, 50))
        self.assertEqual((numbers["return_before_costs_pct"], numbers["total_return_pct"]), (25, 24.44))  # 0.9975 x 1.2475
        self.assertEqual((numbers["best_trade_pct"], numbers["worst_trade_pct"], numbers["cost_pct"]), (24.75, -0.25, 0.25))
        self.assertEqual(got["buy_and_hold_return_pct"], 24.75)
        self.assertEqual((got["from"], got["to"], got["current_signal"]), ("2024-01-01", "2024-01-09", "HOLD"))

    def test_the_deepest_fall_starts_from_the_first_day(self):
        got = run_rule(prices([100, 100, 60, 90, 95]), {"buy_expr": ONCE, "hold_days": 3})
        self.assertEqual((got["summary"]["max_drawdown_pct"], got["summary"]["total_return_pct"]), (-40, -5))

    def test_a_rule_that_never_fires(self):
        got = run_rule(prices([1, 2, 3]), {"buy_expr": "df['close'] > 99", "hold_days": 5})
        self.assertEqual((got["summary"], got["trades"], got["open_trade"]), (None, [], None))

    def test_the_signal_of_the_latest_close(self):
        rule = {"buy_expr": "df['close'] < 90", "sell_expr": "df['close'] > 110"}
        self.assertEqual([run_rule(prices(days), rule)["current_signal"] for days in ([100, 80], [100, 80, 85], [80, 85, 120])], ["BUY", "HOLD", "SELL"])

    def test_how_far_back(self):
        bars = prices(list(range(1, 2001)), start="2019-01-01")
        rule = {"buy_expr": "df['close'] > 0", "hold_days": 5}
        starts = {None: "2021-08-31", "years": "2025-09-01", "months": "2026-06-01", "since": "2023-01-02", "year": "2024-01-01", "sessions": "2026-07-21"}
        for name, first in starts.items():
            over = {name: {"years": 1, "months": 3, "sessions": 30}.get(name, int(first[:4]))} if name else None
            got = run_rule(bars, {**rule, **({"over": over} if over else {})})
            self.assertEqual((got["from"], got["to"]), (first, "2024-12-31" if name == "year" else "2026-08-31"), over)

    def test_costs(self):
        self.assertEqual([costs_of("TCS.NS", {}), costs_of("TCS.NS", {"hold_days": 0}), costs_of("AAPL", {})], [0.25, 0.1, 0])

    def test_every_column_that_a_rule_may_name_can_be_made(self):
        rng = np.random.default_rng(1)
        closes = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 300)))
        bars = prices([*closes]).assign(volume=rng.integers(1000, 9000, 300).astype(float))
        empty = [name for name in ALLOWED_COLUMNS if with_columns(bars, {name})[name].tail(20).isna().any()]
        self.assertEqual(empty, [])
        bars = with_columns(bars, {"rsi", "RSI_2"})
        self.assertTrue(days_when("(df['rsi'] > 0) & (df['RSI_2'] >= 0) & (df['close'].ewm(span=100).mean() > 0)", bars).tail(20).all())


class HowItTradesTests(unittest.TestCase):
    def test_says_when_its_trades_are_made(self):
        at_the_close, that_morning = "df['close'] < 10", "df['open'] < df['prev_close']"
        next_morning = "What a day's close shows is traded at the next morning's opening price."
        for rule, cost, said in (
            ({"buy_expr": at_the_close, "sell_expr": at_the_close}, 0.25, f"{next_morning} 0.25% is taken off each trade for costs."),
            ({"buy_expr": at_the_close, "hold_days": 0}, 0.1, "It buys at the next morning's opening price. 0.1% is taken off each trade for costs."),
            ({"buy_expr": that_morning, "hold_days": 5}, 0, "It buys at the opening price of that same day."),
            ({"buy_expr": that_morning, "sell_expr": at_the_close}, 0, "It buys at the opening price of that same day, and sells at the opening price after the close that says so."),
            ({"buy_expr": at_the_close, "stop_pct": 8}, 0, f"{next_morning} A stop-loss sells during the day, or at the opening price if the share opens beyond it."),
            ({"buy_expr": at_the_close, "stop_pct": 8, "take_profit_pct": 20}, 0, f"{next_morning} A stop-loss or a profit target sells during the day, or at the opening price if the share opens beyond it."),
        ):  # fmt: skip
            with self.subTest(rule):
                self.assertEqual(how_it_trades(rule, cost), said)


class ReaderTests(unittest.TestCase):
    """Usual wording is read without a language model, and nothing that was typed is dropped."""

    READ = {
        "Backtest: buy RELIANCE when RSI crosses below 30, sell when it crosses 70, with a stop-loss of 8%": "Buys when the RSI falls below 30, and sells when the RSI rises above 70, or once it falls 8% below the buying price.",
        "If I buy TCS after it falls 5% in a week and sell on a 3% bounce, does it work?": "Buys when it falls 5% or more in a week, and sells once it is 3% above the buying price.",
        "buy after a day that rises 3%, sell after a day that falls 3%": "Buys when it rises 3% or more in a day, and sells when it falls 3% or more in a day.",
        "buy when it falls 5% or more in a day and sell when it rises 3% or more in a day": "Buys when it falls 5% or more in a day, and sells when it rises 3% or more in a day.",
        "buy tcs when it drops 3% in a day and sell at 5% profit or 3% loss": "Buys when it falls 3% or more in a day, and sells once it falls 3% below the buying price or is 5% above it.",
        "buy when RSI(2) is below 10, sell when RSI(2) is above 90": "Buys when the 2-day RSI is below 10, and sells when the 2-day RSI is above 90.",
        "buy when rsi 14 is less than 35 sell when more than 65": "Buys when the RSI is below 35, and sells when the RSI is above 65.",
        "Sell when RSI is above 70 and buy when it falls below 30": "Buys when the RSI falls below 30, and sells when the RSI is above 70.",
        "When RSI goes below 30 buy TCS and sell when it goes above 70": "Buys when the RSI falls below 30, and sells when the RSI rises above 70.",
        "What if I bought INFY every time RSI went under 30 and sold after 10 days?": "Buys when the RSI falls below 30, and sells after 10 trading days.",
        "buy when RSI falls below 30, sell after 5 days or when RSI goes above 50": "Buys when the RSI falls below 30, and sells when the RSI rises above 50, or after 5 trading days at the latest.",
        "buy when it is down at least 10% in a month and RSI is under 35; exit at 12% profit or after 30 days": "Buys when it falls 10% or more in a month and the RSI is below 35, and sells once it is 12% above the buying price, or after 30 trading days at the latest.",
        "Buy SBIN when price crosses above its 50-day average, stop loss 5%, target 10%": "Buys when the price rises above the 50-day average, and sells once it falls 5% below the buying price or is 10% above it.",
        "buy when price crosses above the 20-day average, sell when it crosses back below": "Buys when the price rises above the 20-day average, and sells when the price falls below the 20-day average.",
        "buy when close crosses above 20 ema and sell when it crosses below 20 ema": "Buys when the price rises above the 20-day exponential average, and sells when the price falls below the 20-day exponential average.",
        "buy when price is 5% below its 50-day average and sell when it is back above the average": "Buys when the price is more than 5% below the 50-day average, and sells when the price is above the 50-day average.",
        "buy when sma(20) crosses sma(100)": "Buys when the 20-day average crosses above the 100-day average, and sells when the 20-day average crosses below the 100-day average.",
        "Buy TCS at golden cross with a stop-loss of 8%": "Buys when the 50-day average crosses above the 200-day average, and sells once it falls 8% below the buying price.",
        "Buy when MACD crosses above its signal line, trailing stop 10%": "Buys when the MACD line crosses above its signal line, and sells once it falls 10% from its highest price since.",
        "buy when the macd histogram turns positive and sell when it turns negative": "Buys when the MACD histogram rises above 0, and sells when the MACD histogram falls below 0.",
        "buy when price closes above the upper bollinger band, sell when it falls below the middle band": "Buys when the price is above the upper Bollinger band, and sells when the price falls below the middle Bollinger band.",
        "buy on a breakout with high volume, 7% stop, 20% target": "Buys when the price is above its highest price of the 20 days before and the volume is over 2 times its 20-day average, and sells once it falls 7% below the buying price or is 20% above it.",
        "Buy when it hits a new 52 week high and sell when it closes below the 50 day average": "Buys when the price is above its one-year high, and sells when the price is below the 50-day average.",
        "Buy INFY when it gaps up 2% and sell at the close": "Buys when it opens 2% or more above the last close, and sells at the close of the same day.",
        "Buy ITC when it falls 3 days in a row and sell after 5 days": "Buys when it falls 3 days in a row, and sells after 5 trading days.",
        "buy friday sell monday": "Buys when it is Friday, and sells when it is Monday.",
    }  # fmt: skip
    # Not understood in full, so a model reads them: an idea that is dropped changes the result.
    HANDED_OVER = (
        "buy when weekly RSI is below 30", "buy when RSI is below 30 in an uptrend", "buy when the nifty falls 2%", "buy when RSI is below 30, but only in october",
        "buy when RSI is below 30 and nifty is above its 200-day average", "buy when RSI drops below 30 for the first time in 6 months", "buy when RSI is between 30 and 40",
        "buy when the 50-day average is rising", "buy when price crosses 3000", "buy when it falls 20% from its 52 week high", "buy when the P/E is below 15", "buy when delivery volume is high",
        "RSI is 28 today. Buy when it crosses 30, sell at 70", "short TCS when RSI is above 70, cover when it is below 50", "if RSI < 25 then buy, if RSI > 75 then sell",
        "Buy when price falls 5 percent in a week, wait 2 days", "buy when RSI is below 30 and the moon is full", "Backtest a momentum strategy", "agar RSI 30 se neeche jaye to kharido aur 70 par becho",
    )  # fmt: skip

    @staticmethod
    def plain(text):
        """Company names are taken out before a rule is read."""
        for name in ("RELIANCE", "TCS", "tcs", "INFY", "SBIN", "ITC"):
            text = text.replace(name, "it")
        return text

    def test_usual_sentences(self):
        for text, words in self.READ.items():
            with self.subTest(text):
                rule = read_rule(self.plain(text))
                self.assertEqual(rule_in_words(rule), words)
                for expression in filter(None, (rule["buy_expr"], rule["sell_expr"])):
                    validate_expression(expression)

    def test_what_is_not_understood_in_full_is_handed_over(self):
        for text in self.HANDED_OVER:
            with self.subTest(text):
                self.assertIsNone(read_rule(self.plain(text)))

    def test_a_way_out_is_added_and_said(self):
        self.assertTrue(read_rule("buy when RSI crosses below 30")["assumed_exit"])
        self.assertEqual(read_rule("buy after 3 green candles")["hold_days"], rule_reader.USUAL_HOLD)
        self.assertNotIn("assumed_exit", read_rule("buy when RSI crosses below 30, 8% stop"))

    def test_how_far_back_a_question_asks(self):
        for end, over in {"over the last 3 years": {"years": 3}, "since 2023": {"since": 2023}, "in 2024": {"year": 2024}, "over the past 6 months": {"months": 6}, "in the last 100 days": {"sessions": 100}}.items():
            self.assertEqual(read_rule(f"buy when RSI is below 30, sell at 70 {end}")["over"], over)
        self.assertEqual(read_rule("buy when it falls 20% in the last year")["buy_expr"], "((df['close'].pct_change(252) * 100) <= -20)")

    def test_a_follow_up_changes_only_what_it_names(self):
        rule = read_rule("buy when RSI crosses below 30, sell when it crosses 70")
        wanted = {
            "Add an 8% stop-loss to this rule": {"stop_pct": 8.0},
            "sell when RSI crosses 60 instead": {"sell_expr": "(df['RSI_14'] > 60) & (df['RSI_14'].shift(1) <= 60)"},
            "And over the last 3 years?": {"over": {"years": 3}},
            "make it a 10% profit target instead": {"sell_expr": "", "take_profit_pct": 10.0},
        }
        with mock.patch.object(rule_reader.llm_client, "chat", side_effect=AssertionError("no model is needed")):
            for text, change in wanted.items():
                with self.subTest(text):
                    self.assertEqual(changed_rule(rule, text), {**rule, **change})
            self.assertEqual(changed_rule({**rule, "stop_pct": 8.0}, "remove the stop"), rule)

    def answers(self, *said):
        rule_reader._written.clear()
        self.addCleanup(rule_reader._written.clear)
        return mock.patch.object(rule_reader.llm_client, "chat", side_effect=[{"text": text} for text in said])

    def test_a_model_reads_the_rest_and_its_answer_is_checked(self):
        good = {"buy_expr": "df['close'] < df['high'].rolling(252).max() * 0.8", "sell_expr": "", "take_profit_pct": 15, "words": "Buys low."}
        looks_ahead = {**good, "buy_expr": "df['close'].shift(-1) > df['close']"}
        with self.answers(json.dumps(looks_ahead), f"```json\n{json.dumps(good)}\n```") as chat:
            rule = rule_of("buy when it falls 20% from its 52 week high, 15% target")
        self.assertEqual((rule["buy_expr"], rule["take_profit_pct"], chat.call_count), (good["buy_expr"], 15.0, 2))

    def test_what_cannot_be_tested_is_said(self):
        with self.answers(json.dumps({"buy_expr": "", "cannot": "I can only test rules on past prices."})), self.assertRaises(NoRule) as said:
            rule_of("buy before good results")
        self.assertEqual(str(said.exception), "I can only test rules on past prices.")
        with self.answers("no idea", "still none"), self.assertRaises(NoRule):
            rule_of("buy when the moon is full")

    def test_words_for_expressions(self):
        self.assertEqual(words_of("(df['close'] < df['EMA_20']) | (df['RSI_14'] > 70)"), "the price is below the 20-day exponential average or the RSI is above 70")
        self.assertIsNone(rule_in_words({"buy_expr": "__import__('os').getcwd()", "sell_expr": "df['close'] > 1"}))
        self.assertEqual(rule_in_words({"buy_expr": "df['OBV'].diff(5) > df['ATR_14']", "words": "Buys on volume."}), "Buys on volume.")


class ScanTests(unittest.TestCase):
    ROWS = [
        {"ticker": "BIG.NS", "name": "Big Bank", "sector": "Financial Services", "market_cap_cr": 900_000},
        {"ticker": "SOFT.NS", "name": "Soft", "sector": "Technology", "market_cap_cr": 400_000},
        {"ticker": "POWER.NS", "name": "Power", "sector": "Utilities", "market_cap_cr": 50_000},
        {"ticker": "TINY.NS", "name": "Tiny Finance", "sector": "Financial Services", "market_cap_cr": 900},
        {"ticker": "AAPL", "name": "Apple", "sector": "Technology", "market_cap_cr": 9_000_000},
    ]  # fmt: skip

    def test_the_shares_a_question_means(self):
        wanted = {
            "test it on all shares": ["BIG.NS", "SOFT.NS", "POWER.NS", "TINY.NS"],  # "It" is no sector here.
            "only on IT stocks": ["SOFT.NS"],
            "all shares, skip IT and power": ["BIG.NS", "TINY.NS"],
            "which banks": ["BIG.NS"],
            "financial stocks": ["BIG.NS", "TINY.NS"],
            "large companies": ["BIG.NS", "SOFT.NS"],
            "mid caps": ["POWER.NS"],
            "small-cap shares": ["TINY.NS"],
        }
        for text, tickers in wanted.items():
            with self.subTest(text):
                self.assertEqual([row["ticker"] for row in rule_scan.shares_that_fit(self.ROWS, rule_scan.shares_meant(text), 10)], tickers)

    def test_the_companies_of_the_nifty(self):
        rows = [{**self.ROWS[0], "symbol": "TCS", "ticker": "TCS.NS"}, {**self.ROWS[0], "symbol": "SUZLON", "ticker": "SUZLON.NS"}]
        for text in ("Test it on Nifty 50 stocks", "only companies of the Nifty"):
            with self.subTest(text):
                self.assertEqual([row["ticker"] for row in rule_scan.shares_that_fit(rows, rule_scan.shares_meant(text), 10)], ["TCS.NS"])
        self.assertEqual(rule_scan.shares_meant("Buy the Nifty when it falls 5%"), {})
        self.assertEqual(rule_scan.without_groups("Buy Nifty 50 stocks when RSI is below 30"), "Buy  stocks  when RSI is below 30")

    def test_groups_of_shares_in_words(self):
        wanted = {
            "only on bank stocks": "bank shares",
            "large caps": "large companies",
            "large bank stocks among large caps": "bank shares among the large companies",
            "skip IT and metals": "all shares without technology and materials shares",
            "Nifty 50 stocks": "companies of the Nifty 50",
            "every share": "",
        }
        self.assertEqual({text: rule_scan.shares_in_words(rule_scan.shares_meant(text)) for text in wanted}, wanted)

    def test_a_share_without_prices_does_not_end_the_scan(self):
        def history(ticker, **_):
            if ticker == "SOFT.NS":
                raise RuntimeError("no prices")
            return prices([100, 100, 120, 100, 100, 90] * 20)

        rule = {"buy_expr": "df['close'] == 120", "hold_days": 2}
        rule_scan._kept.clear()
        with mock.patch.object(rule_scan, "get_rescaled_history", side_effect=history):
            scan = rule_scan.scan_rule(rule, [{**row, "symbol": row["ticker"]} for row in self.ROWS[:3]], 20)
        self.assertEqual((scan["universe"], scan["scanned"], scan["partial"], scan["traded"], len(scan["rows"])), (3, 3, False, 2, 2))
        self.assertEqual((scan["total_trades"], scan["win_rate"], scan["avg_return_per_trade_pct"]), (40, 0.0, -10.25))
        self.assertEqual(rule_scan.worth_watching(scan)[0], False)


class EmailRuleTests(unittest.TestCase):
    ROW = {"ticker": "X.NS", "name": "X Bank", "sector": "Financial Services", "market_cap_cr": 200_000, "price": 95, "previous_close": 101, "change_pct": -5.9,
           "vol_ratio": 2.4, "sma50": 100, "sma200": 90, "rsi14": 28, "high_52w": 120, "low_52w": 80}  # fmt: skip

    def fires(self, *entry, row=None, **universe):
        return strategy_engine.evaluate_snapshot_row({**self.ROW, **(row or {})}, {"entry": list(entry), "universe": universe})

    def test_the_averages_are_found_in_the_nightly_table(self):
        self.assertTrue(self.fires({"field": "price_vs_sma", "op": ">", "value": 0, "window": 200}))
        self.assertFalse(self.fires({"field": "price_vs_sma", "op": ">", "value": 0, "window": 50}))
        self.assertTrue(self.fires({"field": "price_vs_sma", "op": "crosses_below", "window": 50}))
        self.assertFalse(self.fires({"field": "price_vs_sma", "op": "crosses_below", "window": 50}, row={"previous_close": 99}))
        self.assertFalse(self.fires({"field": "price_vs_sma", "op": ">", "value": 0, "window": 200}, row={"sma200": None}))

    def test_all_conditions_and_the_right_shares(self):
        fall, busy = {"field": "change_pct", "op": "<=", "value": -5}, {"field": "volume_ratio", "op": ">=", "value": 2}
        self.assertTrue(self.fires(fall, busy, exclude_sectors=["IT"]))
        self.assertFalse(self.fires(fall, busy, row={"sector": "Technology"}, exclude_sectors=["IT"]))
        self.assertTrue(self.fires(fall, busy, row={"sector": "Utilities"}, exclude_sectors=["IT"]))  # "Util-it-ies" is not IT.
        self.assertFalse(self.fires(fall, busy, row={"vol_ratio": 1.1}))
        self.assertFalse(self.fires(fall, busy, min_market_cap_cr=300_000))

    def test_the_test_on_past_prices_is_the_same_rule(self):
        strategy = strategy_engine.strategy_to_dict({
            "entry": [{"field": "price_vs_sma", "op": "crosses_above", "window": 200}, {"field": "pct_below_52w_high", "op": "<=", "value": 5}],
            "exit": {"stop_pct": 8, "target_pct": 10},
        })
        rule = strategy_engine.as_rule(strategy)
        validate_expression(rule["buy_expr"])
        self.assertEqual((rule["stop_pct"], rule["take_profit_pct"], rule["hold_days"]), (8, 10, 20))
        self.assertIn("the price rises above the 200-day average", strategy_engine.strategy_in_words(strategy))

    def test_unknown_conditions_and_sectors_are_refused(self):
        for bad in ({"entry": [{"field": "pe", "op": "<", "value": 15}]}, {"entry": []}, {"entry": [{"field": "price_vs_sma", "op": ">", "value": 0, "window": 100}]},
                    {"entry": [{"field": "rsi", "op": "crosses_below", "value": 30}]}, {"entry": [{"field": "rsi", "op": "<", "value": 30}], "universe": {"include_sectors": ["Shipping"]}}):  # fmt: skip
            with self.subTest(bad), self.assertRaises(ValueError):
                strategy_engine.strategy_to_dict(bad)

    def test_what_an_email_cannot_check_is_said(self):
        strategy_engine._written.clear()
        self.addCleanup(strategy_engine._written.clear)
        with mock.patch.object(strategy_engine.llm_client, "chat", return_value={"text": '{"entry": [], "cannot": "The daily emails cannot check results."}'}), self.assertRaises(ValueError) as said:
            strategy_engine.translate_strategy("Email me before good results")
        self.assertEqual(str(said.exception), "The daily emails cannot check results.")


if __name__ == "__main__":
    unittest.main()
