"""Headlines beside the calls, and the evening archive, without touching the network."""
import gzip
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from email.utils import format_datetime
from unittest import mock

from app.services import news_service as ns


def rss(*items):
    body = "".join(
        f"<item><title>{title}</title><link>https://example.com/{i}</link><pubDate>{format_datetime(when)}</pubDate></item>"
        for i, (title, when) in enumerate(items)
    )
    return f"<rss><channel>{body}</channel></rss>".encode()


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class NewsTests(unittest.TestCase):
    def setUp(self):
        ns._CACHE.clear()

    def test_company_names_are_searched_without_their_legal_suffix(self):
        self.assertEqual(ns.company_query("Solar Industries India Ltd."), '"Solar Industries India"')
        self.assertEqual(ns.company_query("Patanjali Foods Limited"), '"Patanjali Foods"')
        self.assertEqual(ns.company_query("Tata Power Co. Ltd."), '"Tata Power"')
        self.assertEqual(ns.company_query("Hindustan Petroleum Corporation Ltd."), '"Hindustan Petroleum"')
        self.assertEqual(ns.company_query("Container Corporation of India Ltd."), '"Container Corporation of India"')

    def test_headlines_are_newest_first_with_source_split_off_and_no_repeats(self):
        now = datetime.now(timezone.utc)
        feed = rss(("Old story - Mint", now - timedelta(hours=30)), ("Q2 results: profit up 79% - CNBC TV18", now - timedelta(hours=2)),
                   ("Q2 results: profit up 79% - CNBC TV18", now - timedelta(hours=3)))
        with mock.patch.object(ns.urllib.request, "urlopen", return_value=FakeResponse(feed)):
            stories = ns.headlines('"Solar Industries India"', days=3, limit=5)
        self.assertEqual([s["title"] for s in stories], ["Q2 results: profit up 79%", "Old story"])
        self.assertEqual(stories[0]["source"], "CNBC TV18")

    def test_the_event_has_to_be_about_the_company(self):
        self.assertEqual(ns.name_key("IDFC First Bank Ltd."), "IDFC First")
        self.assertEqual(ns.name_key("Patanjali Foods Ltd."), "Patanjali")
        self.assertEqual(ns.name_key("Tata Power Company Ltd."), "Tata Power")
        self.assertEqual(ns.name_key("Bank of Baroda"), "Bank of Baroda")
        now = datetime.now(timezone.utc)
        for titles, big in ((["US election results lift banking stocks"], False),
                            (["US election results lift banking stocks", "IDFC First Bank Q2 results: profit up 12%"], True)):
            ns._CACHE.clear()
            with mock.patch.object(ns.urllib.request, "urlopen", return_value=FakeResponse(rss(*[(t, now) for t in titles]))):
                self.assertEqual(ns.call_headlines("IDFC First Bank Ltd.", "IDFCFIRSTB")["big_news"], big)

    def test_a_headline_that_tells_an_event_comes_first(self):
        stories = [{"title": "Adani Total Gas Share Price Analysis 2027: Near Its Low on a P/E of 76", "source": "Univest"},
                   {"title": "Adani Total Gas To Review Q3 Results On January 19", "source": "Sahi"},
                   {"title": "Adani Total Gas shares fall 8% as spot gas squeezes its margin", "source": "Mint"}]
        news = ns.beside_a_call(stories, "Adani Total Gas Ltd.", "ATGL")
        self.assertEqual(news, {"stories": [stories[2], stories[1]], "big_news": True})
        # A date for the next results is news, but nothing has happened yet.
        self.assertEqual(ns.beside_a_call(stories[:2], "Adani Total Gas Ltd.", "ATGL"), {"stories": [stories[1]], "big_news": False})
        self.assertEqual(ns.beside_a_call(stories[:1], "Adani Total Gas Ltd.", "ATGL"), {"stories": [], "big_news": False})

    def test_what_counts_as_an_event(self):
        events = ["Yes Bank Shares Fall as SMBC Approves Rs 69,928-Crore Deal; Analysts Flag Dilution Risks",
                  "Dixon Technologies shares plunge 14% as China's HKC joint venture collapses",
                  "CG Power Q1FY27 profit surges 27%; auditor resigns", "Defence Ministry signs over 810 crore contract with BDL",
                  "Jio Payments Bank Reports Cyber Incident", "United Spirits shares rise as govt slashes import duties on UK alcohol"]
        others = ["Swiggy delivers half plates of food instead of 3 full plates order: Customer wins Rs 20,000 compensation",
                  "CONCOR inaugurates 6,800 sqm warehouse at Varnama", "BSE Limited falls to 3,966 amid profit booking",
                  "Avenue Supermarts Opens Three New Stores", "In conversation with the CEO of Tata Power"]
        for title in events:
            self.assertTrue(ns.tells_an_event({"title": title}), title)
        for title in others:
            self.assertFalse(ns.tells_an_event({"title": title}), title)

    def test_price_pages_lists_and_posts_are_no_news(self):
        for title, source in (("Cipla Stock: Price, Balance Sheet and Valuation", "Kalkine India"),
                              ("Cipla Share Price Target 2027", "Mint"), ("Cipla Share Price", "Upstox"), ("CIPLA Options Chain", "TradingView"),
                              ("Best pharma stocks to buy in India: Cipla, Lupin", "Livemint"),
                              ("Pharma stocks today, December 31: Lupin and Cipla decline over 3%", "Business Upturn"),
                              ("Buy, Sell Or Hold: Cipla, Bosch And Suzlon Energy", "NDTV Profit"),
                              ("Cipla Trading Window Closed Q3 FY27", "Kalkine India"), ("Cipla wins a big order", "LinkedIn"),
                              ("Cipla \u0915\u0947 \u0936\u0947\u092f\u0930", "Zee Business")):
            self.assertEqual(ns.beside_a_call([{"title": title, "source": source}], "Cipla Ltd.", "CIPLA")["stories"], [], title)
        self.assertEqual(len(ns.beside_a_call([{"title": "Cipla share price falls 6% after a US FDA warning", "source": "Mint"}], "Cipla Ltd.", "CIPLA")["stories"]), 1)

    def test_a_headline_has_to_name_the_company(self):
        yes = [("PI Industries shares slip 1% ahead of results", "PI Industries Ltd.", "PIIND"),
               ("RBI imposes penalty on Union Bank over lapses", "Union Bank of India", "UNIONBANK"),
               ("Bank of Maharashtra donates Rs 11 crore", "Bank of Maharashtra", "MAHABANK"),
               ("Nykaa to acquire a 55% stake", "FSN E-Commerce Ventures Ltd.", "NYKAA"),
               ("Dr. Reddy\u2019s gets a tax order", "Dr. Reddy's Laboratories Ltd.", "DRREDDY"),
               ("Sun Pharmaceutical keeps its guidance", "Sun Pharmaceutical Industries Ltd.", "SUNPHARMA"),
               ("Titan Company shares decline 1.4%", "Titan Company Ltd.", "TITAN"),
               ("GAIL hosts oil and gas meet in Noida", "GAIL (India) Ltd.", "GAIL"),
               ("Indian Bank Poised For Margin Expansion", "Indian Bank", "INDIANB")]
        no = [("KEI Industries shares slid even though profit rose", "PI Industries Ltd.", "PIIND"),
              ("Bank of India halts digital banking", "Bank of Maharashtra", "MAHABANK"),
              ("Gail Kim says TNA fumbled", "GAIL (India) Ltd.", "GAIL"),
              ("How hackers stole US$550,000 from an Indian bank", "Indian Bank", "INDIANB"),
              ("Trent McDuffie to face his toughest challenge", "Trent Ltd.", "TRENT"),
              ("Severn Trent shares slide 1.1%", "Trent Ltd.", "TRENT"),
              ("RRB NTPC exam analysis 2026", "NTPC Ltd.", "NTPC"),
              ("Titans win on Christmas Day", "Titan Company Ltd.", "TITAN"),
              ("Titan submersible film out now", "Titan Company Ltd.", "TITAN"),
              ("Tax demand over alleged excess ITC availment", "ITC Ltd.", "ITC"),
              ("Astral Foods Limited shares rise (JSE:ARL)", "Astral Ltd.", "ASTRAL"),
              ("Trent Limited Market Cap \u2013 NSE:TRENT", "Trent Ltd.", "TRENT"),
              ("Hindustan Copper Share Price - Live NSE: HINDCOPPER Stock Price & Chart", "Hindustan Copper Ltd.", "HINDCOPPER")]
        for title, company, symbol in yes:
            self.assertTrue(ns.names_company(title, company, symbol), title)
        for title, company, symbol in no:
            self.assertFalse(ns.names_company(title, company, symbol), title)

    def test_a_call_carries_only_the_newest_headlines_about_its_own_company(self):
        now = datetime.now(timezone.utc)
        feed = rss(("Best Agrolife appoints a new CFO - Mint", now - timedelta(hours=1)),
                   *[(f"PI Industries story {i} - Mint", now - timedelta(hours=i)) for i in range(2, 7)])
        with mock.patch.object(ns.urllib.request, "urlopen", return_value=FakeResponse(feed)):
            news = ns.call_headlines("PI Industries Ltd.", "PIIND")
        self.assertEqual([s["title"] for s in news["stories"]], [f"PI Industries story {i}" for i in (2, 3, 4)])
        self.assertFalse(news["big_news"])

    def test_a_stored_list_drops_headlines_about_other_companies(self):
        from app.services import daily_trade_service as dts
        stories = [{"title": "KEI Industries shares slid"}, {"title": "PI Industries to expand"}]
        signal = {"symbol": "PIIND", "company_name": "PI Industries Ltd.", "explanation_json": {"forecast": {"news": {"stories": stories}}}}
        self.assertEqual(dts._with_own_news(signal)["explanation_json"]["forecast"]["news"]["stories"], [{"title": "PI Industries to expand"}])
        self.assertEqual(dts._with_own_news({"symbol": "TCS", "explanation_json": None}), {"symbol": "TCS", "explanation_json": None})

    def test_a_call_still_publishes_when_the_news_feed_fails(self):
        with mock.patch.object(ns.urllib.request, "urlopen", side_effect=OSError("offline")):
            self.assertIsNone(ns.call_headlines("Tata Power Company Ltd."))

    def test_the_archive_saves_one_compressed_file_a_day(self):
        now = datetime.now(timezone.utc)
        uploads = {}
        storage = mock.MagicMock()
        storage.from_.return_value.upload.side_effect = lambda path, payload, file_options: uploads.update(path=path, payload=payload)
        with mock.patch.object(ns.urllib.request, "urlopen", return_value=FakeResponse(rss(("Order win - ET", now)))):
            result = ns.archive_day(date(2026, 11, 5), [("TCS.NS", "Tata Consultancy Services Ltd.")], storage=storage, pause=0)
        self.assertEqual(uploads["path"], "news/2026-11-05.json.gz")
        saved = json.loads(gzip.decompress(uploads["payload"]))
        self.assertEqual(saved["stocks"]["TCS.NS"][0]["title"], "Order win")
        self.assertEqual((result["stocks"], result["failed"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
