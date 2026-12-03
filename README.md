# serpcheck

Flags SerpApi Google Search responses that return HTTP 200 and look normal, but answer a
different query than the one that was sent. It reads only the response, so it can run on
every call in production. Python, standard library only.

[`FAQ.md`](FAQ.md) answers the questions behind most "my results look wrong" reports: what to
check in the response, what to change, and which errors cost a search.

```sh
python serpcheck.py response.json more.json ...          # saved responses
export SERPAPI_KEY=...
python serpcheck.py --search 'q=postgres&as_epq=connection pool exhausted' --runs 3
```

```
run 1  id=6b1112eabad3e1d9f530e85c  results=8  WRONG
  [phrase_not_honoured] "connection pool exhausted" highlighted in 0 of 8 results (total_results=64)
      -> retry once with no_cache=true; treat as a failed search if it repeats
```

Exit code is 1 when any response has a `WRONG` flag. `--search` sends `no_cache=true`, so
each run is a billed search. `--save DIR` keeps the responses with `api_key` and the
per-account `*_endpoint` links removed.

## Why: exact phrases are sometimes dropped, and nothing in the response says so

On 2–3 December 2026 I sent the same exact-phrase search again and again, without cache.

| Query | Fresh runs | Phrase dropped |
|---|---|---|
| `q=postgres` + `as_epq=connection pool exhausted` or `q=postgres "connection pool exhausted"`, page 1 and 2 | 24 | **14** |
| `q="connection pool exhausted" redis` | 5 | 1 |
| `q="pod has unbound immediate PersistentVolumeClaims"` | 5 | 0 |

The two kinds of response are easy to tell apart:

| | Phrase honoured | Phrase dropped |
|---|---|---|
| Results whose `snippet_highlighted_words` contain the phrase | 8–9 of 9–10 | 0–2 of 7–10 |
| `total_results` | 1,250–9,450 | 48–85 |
| `search_information.query_displayed` | full phrase | full phrase |
| `serpapi_pagination.next` `q` | full phrase | full phrase |
| `organic_results_state` | `Results for exact spelling` | `Results for exact spelling` |
| `search_metadata.google_url` | same | same |

Honoured and dropped runs alternate seconds apart with identical requests: page 2 of
`q=postgres "connection pool exhausted"` was honoured at 06:57:41 UTC, dropped at 06:57:42
and honoured at 06:57:43. None of the requests sent `start=0`, and page 1 without
`start` was affected too. The dropped results are on-topic (Postgres connection pooling),
so a person skimming them would not notice. They do not contain the phrase.

The check `next.q != q` from
[public-roadmap#3810](https://github.com/serpapi/public-roadmap/issues/3810) does not
catch this case: the phrase stays in every field that echoes the query. Checking how many
results highlight the phrase separated every run. All 35 exact-phrase runs (the 34 above
plus one narrow query with 3 results), with search IDs, are in
[`data/exact-phrase-runs.csv`](data/exact-phrase-runs.csv). This looks like the same
intermittent behaviour tracked in
[#3781](https://github.com/serpapi/public-roadmap/issues/3781) and
[#4128](https://github.com/serpapi/public-roadmap/issues/4128).

## Checks

Flags that mean the results answer a different question:

| Flag | Fires when | Suggested action |
|---|---|---|
| `phrase_not_honoured` | fewer than half the results highlight a phrase from `as_epq` or `"quotes"` in `q` | retry once with `no_cache=true` |
| `query_relaxed_in_next` | `serpapi_pagination.next` drops words of `q` (#3810), not counting spelling fixes | don't follow `next`; page with `start` on the original `q` |
| `site_leak` / `excluded_site_present` | results outside `site:` / `as_sitesearch`, or from an excluded site; subdomains count as inside | filter by host |
| `filetype_ignored` | most results don't end in the `filetype:` extension (1 of 22 runs in my tests) | retry once with `no_cache=true` |
| `date_window_leak` | `as_qdr` / `tbs=qdr:` set and an English `date` falls outside the window | filter by date in code |

Notes that need handling in code, not a retry:

| Flag | Fires when |
|---|---|
| `spelling_swap` | `organic_results_state` says Google showed a spelling-fixed query |
| `localized_date` | `date` is not English text, e.g. `7 日前` (`hl=ja`), `vor 7 Tagen` (`hl=de`), `1 bulan lalu` (`hl=ms`); `lr=lang_id` returned `قبل 8 سنوات` with default `hl` |
| `ai_overview_token_only` | `ai_overview` has only a `page_token`; it needs a second request before the token expires |
| `num_ignored` | `num` was sent; Google sets its own page size |
| `start_zero` | `start=0` on page 1; the workaround given in #3810 is to omit it |

Over the 142 responses I saved while testing, the counts were: `phrase_not_honoured` 16
(15 above, plus one nonsense phrase that Google spell-fixed), `filetype_ignored` 1,
`spelling_swap` 2, `localized_date` 4, `ai_overview_token_only` 23. Date filters and
`site:` filters never leaked.

## Tests

```sh
python -m unittest        # 13 tests
```

[`fixtures/`](fixtures) are real responses from those runs, trimmed to the fields the checks
read. Checks that never fired in my runs (site leak, date leak, the #3810 shape) are tested
on small synthetic responses.

## License

MIT
