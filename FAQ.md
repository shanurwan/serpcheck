# Google Search API: "my results look wrong" FAQ

Short answers to the questions behind most "SerpApi returned the wrong thing" reports, in the
question-and-answer shape proposed in
[public-roadmap#4644](https://github.com/serpapi/public-roadmap/issues/4644). Each answer
says what to check in the response and what to change. Numbers come from searches I ran on
2–3 December 2026; where a fact comes from SerpApi's docs or an open issue, it links there.

- [Why don't the results match what I see in my browser?](#why-dont-the-results-match-what-i-see-in-my-browser)
- [Why did my exact phrase get ignored?](#why-did-my-exact-phrase-get-ignored)
- [Why are the results for a different spelling?](#why-are-the-results-for-a-different-spelling)
- [Why do I get 8 or 9 results instead of 10?](#why-do-i-get-8-or-9-results-instead-of-10)
- [Why do pages repeat results, or come back empty?](#why-do-pages-repeat-results-or-come-back-empty)
- [Why does my date filter return old results?](#why-does-my-date-filter-return-old-results)
- [Why can't I parse the `date` field?](#why-cant-i-parse-the-date-field)
- [Why does `ai_overview` only have a `page_token`?](#why-does-ai_overview-only-have-a-page_token)
- [Which errors cost a search?](#which-errors-cost-a-search)
- [Which errors should I retry?](#which-errors-should-i-retry)

---

### Why don't the results match what I see in my browser?

Your browser search uses your location, language, Google account and history. A SerpApi
search uses the parameters you send. If `location` is not set, "the search may take on the
location of the proxy" ([docs](https://serpapi.com/search-api)).

- **Check:** `search_parameters` in the response, and open `search_metadata.google_url` in a
  private window.
- **Fix:** set `location` at city level, plus `gl` and `hl` to match the browser. Compare in the
  [Playground](https://serpapi.com/playground) with `no_cache=true`.
- Two fresh runs of the same request are not identical either. Page 2 of a plain query
  shared about 7 of 10 links between runs. Compare sets of results, not exact order.

Open reports: [#3946](https://github.com/serpapi/public-roadmap/issues/3946),
[#4087](https://github.com/serpapi/public-roadmap/issues/4087).

### Why did my exact phrase get ignored?

Sometimes Google answers a looser query than the quoted phrase (or `as_epq`) you sent, and
nothing in the response says so. `query_displayed`, the `q` in `serpapi_pagination.next`,
`organic_results_state` and `google_url` all still show the phrase. For one query this
happened in 14 of 24 fresh runs; for another phrase, 0 of 5.

- **Check:** how many results have the phrase in `snippet_highlighted_words`. Honoured runs:
  8–9 of 9–10. Dropped runs: 0–2, with `total_results` much lower (48–85 against 1,250+).
- **Fix:** if fewer than half the results highlight the phrase, retry once with
  `no_cache=true`. [serpcheck](https://github.com/shanurwan/serpcheck) does this check.

Tracked in [#3781](https://github.com/serpapi/public-roadmap/issues/3781#issuecomment-7370679443).

### Why are the results for a different spelling?

Google corrected the query. `search_information.organic_results_state` says so: `"Some results
for exact spelling but showing fixed spelling"` or `"Empty showing fixed spelling results"`,
and `spelling_fix` holds the corrected query. A quoted nonsense phrase returned 9 results
about something else, where the honest answer was zero.

- **Fix:** if you need the literal query, check `organic_results_state` and drop the results
  when it says "fixed spelling". `nfpr=1` also stops the correction, but in my runs it
  changed the whole first page (at most 1 link shared with the usual page) in 10 of 24 runs,
  against 1 of 14 without it.

### Why do I get 8 or 9 results instead of 10?

Google decides how many organic results a page has; features like AI Overviews and video
blocks take space. Page 1 of one query had 8 results, pages 2 and 3 had 10. `num` is not in
SerpApi's Google parameter list and changes nothing.

- **Fix:** count what you receive, and page with `start` (0, 10, 20 …) until you have enough.

### Why do pages repeat results, or come back empty?

Pages can overlap: across three pages of one query, 3 of 28 links were repeats. Past the last
page, Google returns `"Google hasn't returned any results for this query."` with
`search_metadata.status` `Success`, and that request is billed (it moved my usage counter
by 1).

- **Fix:** de-duplicate by `link`. Stop when `serpapi_pagination.next` is missing; don't loop
  `start` to a fixed number.
- Omit `start` on the first page: sending `start=0` is linked to irrelevant results in
  [#3781](https://github.com/serpapi/public-roadmap/issues/3781)
  ([workaround in #3810](https://github.com/serpapi/public-roadmap/issues/3810)).
- If the `q` in `serpapi_pagination.next` is much shorter than the one you sent, Google
  relaxed the query ([#3810](https://github.com/serpapi/public-roadmap/issues/3810)); page with
  `start` on your original `q` instead.

Open report: [#4058](https://github.com/serpapi/public-roadmap/issues/4058) (paginated searches
intermittently empty).

### Why does my date filter return old results?

In my runs `as_qdr` (`d1`, `w1`) and `tbs=qdr:m` returned only dates inside the window. Two
things look like a broken filter:

- an invalid value is ignored, not rejected: `as_qdr=x9` returned an unfiltered page with
  HTTP 200, and it was billed. Valid values look like `h`, `d7`, `w2`, `m6`, `y1`.
- `date` is the date Google shows, often the first publication of a page that was updated
  later.

### Why can't I parse the `date` field?

`date` is display text in the search language: `7 日前` (`hl=ja`), `vor 7 Tagen` (`hl=de`),
`1 bulan lalu` (`hl=ms`). With `lr=lang_id` and no `hl`, one result had `قبل 8 سنوات`.

- **Fix:** parse dates only from searches with `hl=en`, or keep a per-language mapping.
  Expect relative (`2 days ago`) and absolute (`Mar 19, 2025`) forms.

### Why does `ai_overview` only have a `page_token`?

Google loads some AI Overviews in a second request. The response then has only
`page_token` and `serpapi_link`. This happened in 23 of 142 responses I saved.

- **Fix:** request `serpapi_link` (`engine=google_ai_overview`) right away: the token expires
  "within 1 minute of the search" ([docs](https://serpapi.com/ai-overview)). An old token
  returns HTTP 400 `Invalid page_token parameter.`
- **Cost:** the follow-up is a second billed search. One search plus its AI Overview moved my
  usage counter by 2.

### Which errors cost a search?

| Response | HTTP | Billed |
|---|---|---|
| Bad or missing parameter, unknown engine or location | 400 | no |
| Invalid API key | 401 | no |
| Same request within 1 hour (cache) | 200 | no ([docs](https://serpapi.com/search-api)) |
| `"Google hasn't returned any results for this query."` | 200 | **yes** |
| Invalid value that is ignored (e.g. `as_qdr=x9`) | 200 | **yes** |
| AI Overview follow-up (`google_ai_overview`) | 200 | **yes** |

The first two rows were checked against the account's usage counter, which did not move. The
pricing page says failed and errored searches are not billed.

### Which errors should I retry?

| Response | Retry? |
|---|---|
| 400 | No. The message names the problem: ``Missing query `q` parameter.``, ``Unsupported `googel` search engine.``, ``Unsupported values for `lr` parameter: lang_ms``, ``Unsupported `Atlantis, Oceania` location``, ``` `uule` and `location` parameters can't be used together. ``` |
| 401 | No. Fix the key. |
| 429 | Not immediately: either the hourly limit or the plan's searches are used up. Check the free [Account API](https://serpapi.com/account-api). |
| 500, 503 | Yes, with backoff; the docs say "try again later". |
| Timeout | Set a generous client timeout (90 s). Across 49 timed searches the median was 1.4 s and the slowest 12.3 s, so a 10 s timeout would have failed 3 good searches. |
| 200 that looks wrong | Run the checks above first; retry once with `no_cache=true` if it is a dropped phrase. |
