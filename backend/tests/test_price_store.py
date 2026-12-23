import importlib.util
import json
import os
import unittest
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest import mock

import pandas as pd
import requests

from app.core import supabase_client
from app.services import price_store

NEW_KEY = "sb_secret_test"
LEGACY_KEY = "header.payload.signature"

# Storage's own answers, all sent with HTTP 400, as the live project gave them on 23 Dec 2026.
NOT_STORED = {"statusCode": "404", "error": "not_found", "message": "Object not found", "code": "NoSuchKey"}
INDEX_NAME = {"statusCode": "400", "error": "InvalidKey", "message": "Invalid key: prices/^NSEI.parquet", "code": "InvalidKey"}
KEY_REFUSED = {"statusCode": "404", "error": "Bucket not found", "message": "Bucket not found", "code": "NoSuchBucket"}


def _prices(first_day: str, days: int) -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.date_range(first_day, periods=days), "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 100,
    })


def _parquet(df: pd.DataFrame) -> bytes:
    buffer = BytesIO()
    df.to_parquet(buffer, index=False, engine="pyarrow")
    return buffer.getvalue()


class PriceStoreTests(unittest.TestCase):
    def setUp(self):
        self.client = mock.MagicMock()
        self.upload = self.client.storage.from_.return_value.upload
        self.session = mock.Mock()
        self.printed = StringIO()
        for name, value in {
            "supabase": self.client,
            "supabase_url": "https://example.supabase.co",
            "supabase_key": NEW_KEY,
            "STORAGE_WRITES_OK": True,
            "_thread_local": SimpleNamespace(session=self.session),
        }.items():
            patch = mock.patch.object(price_store, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def storage_answers(self, status: int, body: dict | bytes) -> None:
        response = requests.Response()
        response.status_code = status
        response._content = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.session.get.return_value = response

    def read(self) -> pd.DataFrame | None:
        with redirect_stdout(self.printed):
            return price_store.read_prices("X.NS")

    def write(self, df: pd.DataFrame) -> None:
        with redirect_stdout(self.printed):
            price_store.write_prices("X.NS", df)

    def test_a_new_key_goes_on_the_apikey_header_alone(self):
        self.storage_answers(200, _parquet(_prices("2026-01-01", 3)))
        self.assertEqual(len(self.read()), 3)
        self.assertEqual(self.session.get.call_args.kwargs["headers"], {"apikey": NEW_KEY})

    def test_a_legacy_key_goes_on_both_headers(self):
        self.storage_answers(200, _parquet(_prices("2026-01-01", 3)))
        with mock.patch.object(price_store, "supabase_key", LEGACY_KEY):
            self.assertEqual(len(self.read()), 3)
        self.assertEqual(
            self.session.get.call_args.kwargs["headers"], {"apikey": LEGACY_KEY, "Authorization": f"Bearer {LEGACY_KEY}"}
        )

    def test_a_file_that_was_never_stored_is_no_error(self):
        for answer in (NOT_STORED, INDEX_NAME):
            self.storage_answers(400, answer)
            self.assertIsNone(self.read())
        self.assertEqual(self.printed.getvalue(), "")

    def test_a_refused_key_is_reported_without_showing_it(self):
        self.storage_answers(400, KEY_REFUSED)
        self.assertIsNone(self.read())
        self.assertIn("Is the Supabase key still valid?", self.printed.getvalue())
        self.assertNotIn(NEW_KEY, self.printed.getvalue())

    def test_new_rows_are_added_to_the_stored_history(self):
        self.storage_answers(200, _parquet(_prices("2026-01-01", 200)))
        self.write(_prices("2026-07-19", 5))  # the last stored day and four new ones
        saved = pd.read_parquet(BytesIO(self.upload.call_args.args[1]))
        self.assertEqual(len(saved), 204)

    def test_a_new_stock_is_saved(self):
        self.storage_answers(400, NOT_STORED)
        self.write(_prices("2026-07-19", 5))
        saved = pd.read_parquet(BytesIO(self.upload.call_args.args[1]))
        self.assertEqual(len(saved), 5)

    def test_a_history_that_cannot_be_read_is_never_overwritten(self):
        for status, answer in ((400, KEY_REFUSED), (401, {"message": "Invalid API key"}), (500, b"oops"), (200, b"not parquet")):
            self.storage_answers(status, answer)
            self.write(_prices("2026-07-19", 5))
        self.session.get.side_effect = requests.ConnectionError("no network")
        self.write(_prices("2026-07-19", 5))
        self.upload.assert_not_called()
        self.assertEqual(self.printed.getvalue().count("Storage write skipped"), 5)


class SupabaseClientTests(unittest.TestCase):
    def test_a_new_key_works_even_pasted_with_a_line_break(self):
        spec = importlib.util.spec_from_file_location("fresh_supabase_client", supabase_client.__file__)
        fresh = importlib.util.module_from_spec(spec)
        env = {"SUPABASE_URL": "https://example.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": f"{NEW_KEY}\n"}
        with mock.patch.dict(os.environ, env):
            spec.loader.exec_module(fresh)
        self.assertEqual(fresh.supabase_key, NEW_KEY)
        self.assertEqual(fresh.supabase.supabase_key, NEW_KEY)


if __name__ == "__main__":
    unittest.main()
