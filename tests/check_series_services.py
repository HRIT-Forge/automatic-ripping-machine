"""No network, keys or production database required."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "arm"), str(ROOT)]
from series_guide import advisor, catalog, planning  # noqa: E402


class Advisor(unittest.TestCase):
    def setUp(self):
        self.data = dict(series="Taxi", year=1978, total=17, drive="/dev/sr3", raw="/private/test",
                         seasons=[dict(season=i, episodes=n, discs=d, local="ignore")
                                  for i, (n, d) in enumerate([(22, 3), (24, 4), (20, 0), (24, 0), (24, 0)], 1)])

    def test_disabled_without_opt_in(self):
        with patch.dict(os.environ, {"ARM_SERIES_AI_ENABLED": "0"}), patch.object(advisor, "build_opener") as op:
            with self.assertRaisesRegex(ValueError, "disabled"):
                advisor.suggest(self.data)
            op.assert_not_called()

    def test_secret_is_required(self):
        with patch.dict(os.environ, {"ARM_SERIES_AI_ENABLED": "1"}), patch.object(advisor, "KEY_FILE") as key:
            key.is_file.return_value = False
            self.assertFalse(advisor.enabled())

    def request(self, values, fail=False):
        with patch.object(advisor, "enabled", return_value=True), patch.object(advisor, "KEY_FILE") as key, \
                patch.object(advisor, "build_opener") as op:
            key.open.return_value.__enter__.return_value.read.return_value = "dummy-unit-test-value"
            result = dict(status="completed", output=[dict(type="message", content=[
                dict(type="output_text", text=json.dumps(dict(counts=values)))])])
            call = op.return_value.open
            if fail:
                call.side_effect = OSError("dummy-unit-test-value")
            call.return_value.__enter__.return_value.read.return_value = json.dumps(result).encode()
            response = advisor.suggest(self.data)
            request = call.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
            body = json.loads(request.data)
            self.assertFalse(body["store"])
            self.assertNotIn("dummy-unit-test-value", str(body))
            self.assertEqual(set(json.loads(body["input"])), {"series", "year", "total", "seasons"})
            self.assertNotIn("ignore", body["input"])
            self.assertNotIn("private", body["input"])
            return response

    def test_suggestion_never_overwrites(self):
        self.assertEqual(self.request([3, 4, 4, 3, 3]), [3, 4, 4, 3, 3])
        self.assertEqual(self.data["seasons"][2]["discs"], 0)
        for bad in ([3, 4, 4, 3, 2], [4, 3, 4, 3, 3], [3, 4, 10], [3, 4, 0, 5, 5], [3, 4, True, 5, 4], None):
            with self.subTest(values=bad), self.assertRaisesRegex(ValueError, "unchanged"):
                self.request(bad)

    def test_provider_errors_are_private(self):
        with self.assertRaises(ValueError) as err:
            self.request(None, fail=True)
        self.assertNotIn("dummy-unit-test-value", str(err.exception))
        with self.assertRaises(ValueError):
            advisor.NoRedirect().redirect_request(None)


class Catalog(unittest.TestCase):
    def test_wikipedia_extract(self):
        def api(url):
            params = parse_qs(urlparse(url).query)
            self.assertEqual(urlparse(url).hostname, "en.wikipedia.org")
            if "list" in params:
                return {"query": {"search": [{"title": "Taxi (TV series)"}, {"title": "List of Taxi episodes"},
                                             {"title": "Another Taxi Company"}]}}
            self.assertEqual(params["explaintext"], ["1"])
            return {"query": {"pages": [{"extract": "The 114 episodes can be found in a 17-disc collection."}]}}
        with patch.object(catalog, "_read", side_effect=api):
            refs = catalog._wikipedia("Taxi")
        self.assertEqual(len(refs), 2)
        self.assertEqual(refs[0]["sets"], [dict(episodes=114, discs=17)])
        self.assertEqual(refs[1]["sets"], [])

    def test_catalog_failure_does_not_block_manual(self):
        with patch.object(catalog, "_read", side_effect=OSError("offline")):
            rows, warnings = catalog.search("Taxi")
            self.assertFalse(rows)
            self.assertEqual(len(warnings), 3)

    def test_inventory_checks(self):
        data = dict(title="Taxi", year=1978, total=17, seasonCount=5, media="dvd",
                    drives=[f"/dev/sr{i}" for i in range(8)],
                    seasons=[dict(s=i, count=c, per=None) for i, c in enumerate([3, 4, 4, 3, 3], 1)])

        def session(**changes):
            return planning.make_session(dict(data, **changes), dict(provider="manual"), data["drives"])
        state = session()
        self.assertEqual(sum(d["state"] == "queued" for d in state["discs"]), 9)
        self.assertEqual((state["discs"][8]["s"], state["discs"][8]["d"]), (3, 2))
        self.assertTrue(state["discs"][8]["first_unknown"])
        for invalid in [dict(total=16), dict(seasonCount=4), dict(media="bad")]:
            with self.assertRaises(ValueError):
                session(**invalid)


if __name__ == "__main__":
    unittest.main()
