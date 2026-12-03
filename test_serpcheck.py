"""python -m unittest   (fixtures: real SerpApi responses from 2-3 Dec 2026, trimmed, api_key removed)"""
import json, os, unittest
from serpcheck import check, phrases, scrub, WRONG

HERE = os.path.dirname(os.path.abspath(__file__))


def fx(name):
    with open(os.path.join(HERE, "fixtures", name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def flags(d):
    return {f for f, *_ in check(d)}


def resp(q, links, **sp):
    """Minimal synthetic response for checks the recorded runs did not trigger."""
    return {"search_metadata": {"created_at": "2026-12-03 07:00:00 UTC"},
            "search_parameters": dict(engine="google", q=q, **sp),
            "search_information": {"organic_results_state": "Results for exact spelling"},
            "organic_results": [dict(link=l, title="t", snippet="s", **extra) for l, extra in links]}


class Phrase(unittest.TestCase):
    def test_phrases_from_q_and_as_epq(self):
        self.assertEqual(phrases({"q": 'a "b c" d', "as_epq": "E F"}), ["b c", "e f"])
        self.assertEqual(phrases({"q": '"single" word'}), [])

    def test_relaxed_runs_are_flagged(self):
        # same request, same google_url: 0 of 8 results highlight the phrase, total_results 64 / 48
        self.assertIn("phrase_not_honoured", flags(fx("phrase_bad")))
        self.assertIn("phrase_not_honoured", flags(fx("quoted_bad")))

    def test_honoured_runs_pass(self):
        for name in ("phrase_good", "quoted_good", "other_phrase_good", "plain"):
            self.assertFalse(flags(fx(name)) & WRONG, name)

    def test_relaxed_run_keeps_phrase_in_metadata(self):
        # why the next.q check (#3810) cannot see this case
        d = fx("phrase_bad")
        self.assertIn('"connection pool exhausted"', d["search_information"]["query_displayed"])
        self.assertIn("connection+pool+exhausted", d["serpapi_pagination"]["next"])
        self.assertNotIn("query_relaxed_in_next", flags(d))


class Other(unittest.TestCase):
    def test_spelling_swap_is_a_note_not_a_relaxed_query(self):
        f = flags(fx("typo"))
        self.assertIn("spelling_swap", f)
        self.assertNotIn("query_relaxed_in_next", f)

    def test_relaxed_next_like_3810(self):
        d = resp('"Eastern Industrial Investment Company" (fraud OR sanction)', [("https://a.example/", {})])
        d["serpapi_pagination"] = {"next": "https://serpapi.com/search.json?engine=google&q=eastern&start=10"}
        self.assertIn("query_relaxed_in_next", flags(d))

    def test_localized_date(self):
        self.assertIn("localized_date", flags(fx("hl_ja")))
        self.assertNotIn("localized_date", flags(fx("qdr_w1")))

    def test_filetype_ignored(self):
        self.assertIn("filetype_ignored", flags(fx("filetype_bad")))

    def test_site_filters(self):
        self.assertFalse(flags(fx("site_include")) & WRONG)
        self.assertFalse(flags(fx("site_exclude")) & WRONG)
        leak = resp("retry site:docs.python.org", [("https://docs.python.org/3/x", {}), ("https://medium.com/y", {})])
        self.assertIn("site_leak", flags(leak))
        sub = resp("x site:aws.amazon.com", [("https://docs.aws.amazon.com/z", {})])
        self.assertNotIn("site_leak", flags(sub))
        exc = resp("retry", [("https://medium.com/y", {})], as_sitesearch="medium.com", as_dt="e")
        self.assertIn("excluded_site_present", flags(exc))

    def test_date_window(self):
        self.assertFalse(flags(fx("qdr_w1")) & WRONG)
        old = resp("x", [("https://a.example/", {"date": "Mar 19, 2025"}), ("https://b.example/", {"date": "2 days ago"})],
                   as_qdr="w1")
        self.assertIn("date_window_leak", flags(old))

    def test_params_notes(self):
        f = flags(resp("x", [("https://a.example/", {})], num="5", start="0"))
        self.assertTrue({"num_ignored", "start_zero"} <= f)
        self.assertFalse(f & WRONG)

    def test_error(self):
        self.assertEqual(flags({"error": "Invalid API key."}), {"error"})

    def test_scrub(self):
        d = scrub({"search_parameters": {"q": "x", "api_key": "k"},
                   "search_metadata": {"id": "1", "json_endpoint": "https://serpapi.com/searches/TOKEN/1.json"}})
        self.assertNotIn("TOKEN", json.dumps(d))
        self.assertNotIn("api_key", json.dumps(d))


if __name__ == "__main__":
    unittest.main()
