import unittest
from datetime import date
from unittest import mock

from app.services import strategy_store
from scripts import run_strategy_alerts as alerts
from tests.test_daily_snapshot import FakeSupabase

DIP = {"entry": [{"field": "rsi", "op": "<", "value": 30}], "exit": {"stop_pct": 5, "target_pct": 10, "max_hold_days": 20}}
JUMP = {"entry": [{"field": "change_pct", "op": ">", "value": 4}]}


class SavedRulesTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeSupabase(user_strategies=[])
        patcher = mock.patch.object(strategy_store, "supabase", self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def save(self, rule, name="Tell me when it dips", user="user-1"):
        return strategy_store.create_strategy({"id": user}, name=name, nl_text=name, strategy_json=rule, quality={"alertable": True})

    def test_a_rule_is_kept_once_however_often_it_is_saved(self):
        first, again = self.save(DIP), self.save(DIP, name="The same, asked in another chat")
        self.assertEqual(first["id"], again["id"])
        self.save(JUMP)
        self.save(DIP, user="user-2")  # someone else's own copy
        self.assertEqual(len(self.db.tables["user_strategies"]), 3)

    def test_the_list_says_each_rule_in_words(self):
        self.save(DIP)
        self.save({**DIP, "universe": {"exclude_sectors": ["IT"]}}, name="No software")
        self.db.tables["user_strategies"].append({"id": "old", "user_id": "user-1", "name": "From long ago", "strategy_json": {"nothing": 1}})
        words = {row["name"]: row["rule"] for row in strategy_store.list_strategies("user-1")}
        self.assertIn("RSI", words["Tell me when it dips"])
        self.assertIn(" It looks at all shares without technology shares.", words["No software"])
        self.assertIsNone(words["From long ago"])  # its name is still shown

    def test_a_full_list_says_what_to_do(self):
        for days in range(strategy_store.MAX_STRATEGIES_PER_USER):
            self.save({**DIP, "exit": {**DIP["exit"], "max_hold_days": 10 + days}})
        with self.assertRaisesRegex(ValueError, "Remove one"):
            self.save(JUMP)
        self.save(DIP | {"exit": {**DIP["exit"], "max_hold_days": 10}})  # one that is already there is no new one

    def test_a_removed_rule_is_gone_and_only_its_owner_can_remove_it(self):
        saved = self.save(DIP)
        self.assertFalse(strategy_store.delete_strategy("user-2", saved["id"])["deleted"])
        self.assertTrue(strategy_store.delete_strategy("user-1", saved["id"])["deleted"])
        self.assertEqual(strategy_store.list_strategies("user-1"), [])


class RuleEmailTests(unittest.TestCase):
    def email(self, rule, found=2, name="Email me when\nRSI is under 30 <b>"):
        rows = [{"ticker": "M&M.NS", "symbol": "M&M", "name": "Mahindra & Mahindra", "price": 3012.4},
                {"ticker": "HINDCOPPER.NS", "symbol": "HINDCOPPER", "name": "Hindustan Copper", "price": 371.15}]
        signals = [{"ticker": row["ticker"], "symbol": row["symbol"], "entry_plan": alerts.entry_plan(row, rule)} for row in rows]
        names = {row["ticker"]: row["name"] for row in rows}
        return alerts._rule_email({"id": "1", "name": name, "strategy_json": rule}, signals, names, found, date(2026, 12, 30))

    def test_it_reads_like_the_daily_mail(self):
        subject, text, html = self.email(DIP)
        self.assertEqual(subject, "2 shares fit your rule: Email me when RSI is under 30 <b>")
        self.assertIn("Hindustan Copper (HINDCOPPER): close \u20b9371.15, stop \u20b9352.60, target \u20b9408.25", text)  # prices a broker takes
        for part in ("Mahindra &amp; Mahindra", "/stock/M%26M.NS", "Thu 31 Dec", "not SEBI-registered", "/?alerts=1"):
            self.assertIn(part, html)
        self.assertNotIn("<b>", html)

    def test_only_what_the_rule_has_is_named(self):
        _, text, html = self.email({**DIP, "exit": {"stop_pct": 5, "target_pct": None, "max_hold_days": 20}})
        self.assertNotIn("target \u20b9", text)
        self.assertNotIn(">Target ", html)
        self.assertIn(">Stop ", html)

    def test_a_long_list_says_what_is_shown(self):
        subject, text, _ = self.email(DIP, found=41)
        self.assertTrue(subject.startswith("41 shares fit"))
        self.assertIn("The 2 largest companies among them are listed.", text)


if __name__ == "__main__":
    unittest.main()
