import threading
import unittest

from app.core.bounded_cache import BoundedCache
from app.services import daily_trade_service, data_service, intelligent_screener_service, news_service, screener_service
from app.strategies import engine


class FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


class BoundedCacheTests(unittest.TestCase):
    def test_never_holds_more_than_maxsize(self):
        cache = BoundedCache(maxsize=3)
        for i in range(50):
            cache[i] = i
            self.assertLessEqual(len(cache), 3)
        self.assertEqual(sorted(cache), [47, 48, 49])

    def test_the_least_recently_used_goes_first(self):
        cache = BoundedCache(maxsize=2)
        cache["a"] = 1
        cache["b"] = 2
        cache["a"]  # read: "b" is now the least recently used
        cache["c"] = 3
        self.assertEqual(set(cache), {"a", "c"})

    def test_rewriting_a_key_does_not_evict_another(self):
        cache = BoundedCache(maxsize=2)
        cache["a"] = 1
        cache["b"] = 2
        cache["b"] = 3
        self.assertEqual(dict(cache), {"a": 1, "b": 3})

    def test_expired_entries_are_dropped_on_write(self):
        clock = FakeClock()
        cache = BoundedCache(maxsize=10, max_age=60, clock=clock)
        cache["old"] = 1
        clock.now += 30
        cache["newer"] = 2
        clock.now += 40  # "old" is 70 s old, "newer" 40 s
        cache["newest"] = 3
        self.assertEqual(len(cache), 2)  # the expired one is gone, not just hidden
        self.assertEqual(set(cache), {"newer", "newest"})

    def test_an_expired_entry_reads_as_missing(self):
        clock = FakeClock()
        cache = BoundedCache(maxsize=10, max_age=60, clock=clock)
        cache["a"] = {"ts": 1}
        clock.now += 61
        self.assertNotIn("a", cache)
        self.assertIsNone(cache.get("a"))
        with self.assertRaises(KeyError):
            cache["a"]
        self.assertEqual(len(cache), 0)

    def test_behaves_like_a_dict(self):
        cache = BoundedCache(maxsize=5)
        cache["a"] = 1
        self.assertEqual(cache.get("a"), 1)
        self.assertEqual(cache.get("missing", "x"), "x")
        self.assertEqual(cache.setdefault("b", 2), 2)
        self.assertEqual(cache.pop("a"), 1)
        del cache["b"]
        cache["c"] = 3
        cache.clear()
        self.assertEqual(len(cache), 0)
        with self.assertRaises(ValueError):
            BoundedCache(maxsize=0)

    def test_concurrent_writes_stay_under_the_cap(self):
        cache = BoundedCache(maxsize=50, max_age=3600)
        errors: list[Exception] = []

        def worker(offset: int) -> None:
            try:
                for i in range(2000):
                    cache[(offset, i)] = i
                    cache.get((offset, i - 1))
                    list(cache)
            except Exception as exc:  # noqa: BLE001 - the test reports it
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertLessEqual(len(cache), 50)


# Every process-wide cache that is keyed by something unbounded (a stock, a
# prompt, a set of stocks, a date) and the cap it must keep to.
BOUNDED_CACHES = {
    "data_service._quote_cache": (data_service, "_quote_cache", 5000),
    "data_service._fundamentals_cache": (data_service, "_fundamentals_cache", 100),
    "data_service._nse_quote_cache": (data_service, "_nse_quote_cache", 300),
    "data_service._settled_refresh": (data_service, "_settled_refresh", 5000),
    "engine._analysis_cache": (engine, "_analysis_cache", 300),
    "engine._sentiment_cache": (engine, "_sentiment_cache", 300),
    "screener_service._download_cache": (screener_service, "_download_cache", 6),
    "news_service._CACHE": (news_service, "_CACHE", 600),
    "intelligent_screener_service._PLAN_CACHE": (intelligent_screener_service, "_PLAN_CACHE", 1000),
    "daily_trade_service._BENCHMARK_CACHE": (daily_trade_service, "_BENCHMARK_CACHE", 1000),
    "daily_trade_service._INTRADAY_BARS": (daily_trade_service, "_INTRADAY_BARS", 500),
    "daily_trade_service._INTRADAY_FRAMES": (daily_trade_service, "_INTRADAY_FRAMES", 60),
    "daily_trade_service._LEVELS_CACHE": (daily_trade_service, "_LEVELS_CACHE", 300),
}


class ServiceCachesAreBoundedTests(unittest.TestCase):
    def test_each_cache_cannot_exceed_its_cap(self):
        for name, (module, attr, cap) in BOUNDED_CACHES.items():
            with self.subTest(cache=name):
                cache = getattr(module, attr)
                self.assertIsInstance(cache, BoundedCache)
                self.assertEqual(cache.maxsize, cap)
                saved = dict(cache)
                try:
                    for i in range(cap + 25):
                        cache[f"test-key-{i}"] = {"ts": 0.0, "data": i}
                    self.assertEqual(len(cache), cap)
                    self.assertNotIn("test-key-0", cache)  # the oldest went first
                finally:
                    cache.clear()
                    cache.update(saved)

    def test_price_frame_caches_have_limits(self):
        # These two keep their own limit (see _cache_frame and its tests).
        self.assertLessEqual(data_service.HIST_CACHE_LIMIT, 400)
        self.assertLessEqual(data_service.CHART_CACHE_LIMIT, 100)


if __name__ == "__main__":
    unittest.main()
