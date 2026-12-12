import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "data"), str(ROOT / "evaluation"), str(ROOT.parent)]

import execution_analysis
import prepare_quant_corpus

CONFIG = dict(ALPACA_API_KEY="test", ALPACA_SECRET_KEY="test", DATABASE_URL="unused")
with patch("settings.load_settings", return_value=CONFIG):
    import daily_ingest
    import daily_ingest_sip
    import ingest
    import news_ingest


def response(token, **payload):
    result = Mock(status_code=200)
    result.json.return_value = dict(next_page_token=token, **payload)
    return result


@patch("time.sleep")
class PaginationTests(unittest.TestCase):
    def test_cycle_in_data_feeds(self, sleep):
        today = date.today()
        for fetch, args in [
            (ingest.fetch_bars, ("PFE", today, today)),
            (news_ingest.fetch_news, (["PFE"],)),
            (prepare_quant_corpus.fetch_bars, (CONFIG,)),
        ]:
            pages = [response(token) for token in ("a", "b", "a")]
            with self.subTest(fetch=fetch), patch("requests.get", side_effect=pages) as get:
                with self.assertRaisesRegex(RuntimeError, "repeated"):
                    fetch(*args)
                self.assertEqual(get.call_count, 3)

    def test_daily_jobs_fail_before_storage(self, sleep):
        for job in (daily_ingest, daily_ingest_sip):
            pages = [response("a", bars={"PFE": [{"c": 10}]}) for _ in range(2)]
            with (self.subTest(job=job), patch.object(job, "get_symbols", return_value=["PFE"]),
                  patch.object(job, "store_bars") as store, patch("requests.get", side_effect=pages) as get):
                with self.assertRaisesRegex(RuntimeError, "repeated"):
                    job.main()
                store.assert_not_called()
                self.assertEqual(get.call_count, 2)

    def test_fill_cursor_repeats(self, sleep):
        client = Mock()
        page = [{"id": str(i)} for i in range(100)]
        client.account_activities.side_effect = [page, page]
        with self.assertRaisesRegex(RuntimeError, "repeated"):
            execution_analysis.fetch_all_fills(client, None, None)
        self.assertEqual(client.account_activities.call_count, 2)

    def test_rate_limit_retry_does_not_consume_cursor(self, sleep):
        pages = [response("a", bars=[1]), Mock(status_code=429), response(None, bars=[2])]
        with patch("requests.get", side_effect=pages):
            self.assertEqual(ingest.fetch_bars("PFE", date.today(), date.today()), [1, 2])

    @patch("pagination.MAX_PAGES", 2)
    def test_page_bound_allows_terminal_page_only(self, sleep):
        with patch("requests.get", side_effect=[response("a"), response(None)]):
            news_ingest.fetch_news(["PFE"])
        with patch("requests.get", side_effect=[response("a"), response("b")]):
            with self.assertRaisesRegex(RuntimeError, "exceeded"):
                news_ingest.fetch_news(["PFE"])


class ExitStatusTests(unittest.TestCase):
    def test_repeated_token_exits_nonzero(self):
        script = """
from test_pagination import daily_ingest, patch, response
with patch.object(daily_ingest, 'get_symbols', return_value=['PFE']), \
     patch.object(daily_ingest, 'store_bars', side_effect=AssertionError), \
     patch('time.sleep'), patch('requests.get', side_effect=[response('a'), response('a')]):
    daily_ingest.main()
"""
        result = subprocess.run([sys.executable, "-c", script], cwd=ROOT / "tests",
                                capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("PaginationError: Alpaca repeated", result.stderr)
