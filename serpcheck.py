"""serpcheck: flag SerpApi Google responses that look fine but answer something other than what was asked.

    python serpcheck.py response.json [more.json ...]      # check saved responses
    python serpcheck.py --search 'q="connection pool exhausted" redis' [--runs 5]
                                                            # run fresh searches (SERPAPI_KEY; each run is billed)

Every check reads only the response (search_parameters + results), so it can run on every call in production.
Standard library only.
"""
import argparse, json, os, re, sys, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

PHRASE_MIN_SHARE = 0.5   # in honoured runs 8-9 of 9-10 results highlight the phrase; in relaxed runs 0-2
ENGLISH_DATE = re.compile(r"^(\d+ (second|minute|hour|day|week|month|year)s? ago|[A-Z][a-z]{2} \d{1,2}, \d{4})$")
QDR_UNITS = {"h": "hours", "d": "days", "w": "weeks", "m": "days", "y": "days"}
QDR_SCALE = {"m": 31, "y": 366}


def phrases(params):
    """Exact phrases the caller asked for: as_epq and "quoted" parts of q."""
    out = re.findall(r'"([^"]{2,})"', params.get("q", ""))
    if params.get("as_epq"):
        out.append(params["as_epq"])
    return sorted({p.strip().lower() for p in out if " " in p.strip()})


def _hl_text(r):
    return " ".join(r.get("snippet_highlighted_words") or []).lower()


def check_phrase(d, sp, org):
    """Exact phrase not honoured: Google answered a looser query. query_displayed and pagination.next.q
    still show the phrase, so this is visible only in the results themselves."""
    out = []
    for ph in phrases(sp):
        if not org:
            continue
        hits = sum(ph in _hl_text(r) for r in org)
        if hits / len(org) < PHRASE_MIN_SHARE:
            out.append(("phrase_not_honoured",
                        f'"{ph}" highlighted in {hits} of {len(org)} results '
                        f'(total_results={d.get("search_information", {}).get("total_results")})',
                        "retry once with no_cache=true; treat as a failed search if it repeats"))
    return out


def check_spelling(d, sp, org):
    state = d.get("search_information", {}).get("organic_results_state", "")
    if "fixed spelling" in state:
        fix = d["search_information"].get("spelling_fix") or d["search_information"].get("showing_results_for")
        return [("spelling_swap", f'{state!r}: results are for "{fix}"',
                 "if you need the literal query, check this field; nfpr=1 forces it but made page 1 unstable in our runs")]
    return []


def _q_terms(q):
    return {t for t in re.findall(r"[\w.-]+", q.lower()) if t not in {"or", "and"} and len(t) > 1}


def check_relaxed(d, sp, org):
    """Signal from public-roadmap #3810: Google's next page uses a much shorter q than the one sent."""
    nxt = (d.get("serpapi_pagination") or {}).get("next")
    if not nxt or not sp.get("q"):
        return []
    nq = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(nxt).query)).get("q", "")
    lost = _q_terms(sp["q"]) - _q_terms(nq)
    if lost:
        return [("query_relaxed_in_next", f"next page q={nq!r} drops {sorted(lost)}",
                 "do not follow serpapi_pagination.next for this search; page with start= on the original q")]
    return []


def _host_in(link, domain):
    host = urllib.parse.urlsplit(link).hostname or ""
    domain = domain.lower().lstrip(".").split("/")[0]
    return host == domain or host.endswith("." + domain)


def check_site(d, sp, org):
    out = []
    inc = re.findall(r"(?<![-\w])site:([\w.-]+)", sp.get("q", ""))
    exc = re.findall(r"-site:([\w.-]+)", sp.get("q", ""))
    if sp.get("as_sitesearch"):
        (exc if sp.get("as_dt") == "e" else inc).append(sp["as_sitesearch"])
    if inc:
        bad = [r["link"] for r in org if not any(_host_in(r["link"], s) for s in inc)]
        if bad:
            out.append(("site_leak", f"{len(bad)} of {len(org)} results outside {inc}: {bad[0]}",
                        "filter results by host before using them"))
    if exc:
        bad = [r["link"] for r in org if any(_host_in(r["link"], s) for s in exc)]
        if bad:
            out.append(("excluded_site_present", f"{len(bad)} results from excluded {exc}: {bad[0]}",
                        "filter results by host before using them"))
    return out


def check_filetype(d, sp, org):
    m = re.search(r"filetype:(\w+)", sp.get("q", ""))
    if not m or not org:
        return []
    ext = "." + m.group(1).lower()
    bad = [r["link"] for r in org if not urllib.parse.urlsplit(r["link"]).path.lower().endswith(ext)]
    if len(bad) > len(org) / 2:
        return [("filetype_ignored", f"{len(bad)} of {len(org)} results are not {ext}: {bad[0]}",
                 "retry once with no_cache=true")]
    return []


def _age(date, now):
    m = re.match(r"(\d+) (second|minute|hour|day|week|month|year)s? ago$", date)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        days = {"second": 1 / 86400, "minute": 1 / 1440, "hour": 1 / 24, "day": 1, "week": 7, "month": 30, "year": 365}[unit]
        return timedelta(days=n * days)
    try:
        return now - datetime.strptime(date, "%b %d, %Y").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def check_dates(d, sp, org):
    out = []
    hl = sp.get("hl", "en")
    dates = [r["date"] for r in org if r.get("date")]
    foreign = [x for x in dates if not ENGLISH_DATE.match(x)]
    if foreign:
        out.append(("localized_date", f"hl={hl}: date is display text, e.g. {foreign[0]!r}",
                    "do not parse date as English; request hl=en for parsing or map per language"))
    qdr = sp.get("as_qdr") or (re.match(r"qdr:(\w+)", sp.get("tbs", "")) or [None, None])[1]
    if qdr and re.fullmatch(r"[hdwmy]\d*", qdr):
        unit, n = qdr[0], int(qdr[1:] or 1)
        limit = timedelta(**{QDR_UNITS[unit]: n * QDR_SCALE.get(unit, 1)}) + timedelta(days=1)  # day granularity
        created = d.get("search_metadata", {}).get("created_at", "")
        try:
            now = datetime.strptime(created, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=timezone.utc)
        except ValueError:
            now = datetime.now(timezone.utc)
        old = [x for x in dates if (_age(x, now) or timedelta(0)) > limit]
        if old:
            out.append(("date_window_leak", f"{qdr}: {len(old)} results dated outside the window, e.g. {old[0]!r}",
                        "filter by date client-side; Google shows the original date of updated pages"))
    return out


def check_params(d, sp, org):
    out = []
    if "num" in sp:
        out.append(("num_ignored", f"num={sp['num']} sent; Google returns its own page size ({len(org)} here)",
                    "trim pages in code; do not rely on num"))
    if str(sp.get("start", "")) == "0":
        out.append(("start_zero", "start=0 sent on the first page",
                    "omit start on page 1 (workaround given in public-roadmap #3810 / #3781)"))
    ai = d.get("ai_overview") or {}
    if ai.get("page_token") and not ai.get("text_blocks"):
        out.append(("ai_overview_token_only", "ai_overview holds only page_token",
                    "fetch it with engine=google_ai_overview promptly; the token expires"))
    return out


CHECKS = [check_phrase, check_relaxed, check_spelling, check_site, check_filetype, check_dates, check_params]
# Flags that mean the results answer a different question than the one asked. The rest are notes.
WRONG = {"phrase_not_honoured", "query_relaxed_in_next", "site_leak", "excluded_site_present",
         "filetype_ignored", "date_window_leak", "error"}


def check(d):
    """Return a list of (flag, evidence, action) for one SerpApi Google response."""
    if d.get("error"):
        return [("error", d["error"], "")]
    sp = d.get("search_parameters", {})
    org = d.get("organic_results") or []
    out = []
    for c in CHECKS:
        out += c(d, sp, org)
    if any(f == "spelling_swap" for f, *_ in out):  # a spelling fix also changes next.q; report it once
        out = [x for x in out if x[0] != "query_relaxed_in_next"]
    return out


def search(params, key):
    p = dict(params, api_key=key, no_cache="true")
    url = "https://serpapi.com/search.json?" + urllib.parse.urlencode(p)
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"{}")


def playground(sp):
    keep = {k: v for k, v in sp.items() if k not in ("api_key", "device", "google_domain")}
    return "https://serpapi.com/playground?" + urllib.parse.urlencode(dict(keep, no_cache="true"))


def report(name, d):
    md = d.get("search_metadata", {})
    flags = check(d)
    sid = md.get("id", "?")
    head = f"{name}  id={sid}  results={len(d.get('organic_results') or [])}"
    print(head + ("  WRONG" if any(f in WRONG for f, *_ in flags) else "  OK"))
    for f, ev, act in flags:
        tag = f if f in WRONG else f"note: {f}"
        print(f"  [{tag}] {ev}\n      -> {act}" if act else f"  [{tag}] {ev}")
    return flags


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="*")
    ap.add_argument("--search", help="query string of SerpApi params, e.g. 'q=\"a b\" c&gl=us'")
    ap.add_argument("--runs", type=int, default=1, help="fresh runs of --search (each is billed)")
    ap.add_argument("--save", help="directory to save responses (search_metadata endpoints removed)")
    a = ap.parse_args(argv)
    counts, total = {}, 0
    docs = []
    if a.search:
        key = os.environ.get("SERPAPI_KEY") or sys.exit("set SERPAPI_KEY")
        params = dict(urllib.parse.parse_qsl(a.search))
        params.setdefault("engine", "google")
        for i in range(a.runs):
            d = search(params, key)
            docs.append((f"run {i + 1}", d))
            if a.save:
                os.makedirs(a.save, exist_ok=True)
                path = os.path.join(a.save, f"{d.get('search_metadata', {}).get('id', i)}.json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(scrub(d), fh, indent=1, ensure_ascii=False)
        print("Playground:", playground(docs[0][1].get("search_parameters", params)))
    for f in a.files:
        with open(f, encoding="utf-8") as fh:
            docs.append((f, json.load(fh)))
    for name, d in docs:
        total += 1
        for flag, *_ in report(name, d):
            counts[flag] = counts.get(flag, 0) + 1
    if total > 1:
        print(f"\nsummary over {total} responses:")
        for k, v in sorted(counts.items(), key=lambda kv: (kv[0] not in WRONG, kv[0])):
            print(f"  {k:24} {v:4}  {'wrong results' if k in WRONG else 'note'}")
    return 1 if any(k in WRONG for k in counts) else 0


def scrub(d):
    """Drop api_key and the per-account search endpoints before saving or sharing a response."""
    d = json.loads(json.dumps(d))
    d.get("search_parameters", {}).pop("api_key", None)
    md = d.get("search_metadata", {})
    for k in [k for k in md if k.endswith("_endpoint")]:
        md.pop(k)
    return d


if __name__ == "__main__":
    sys.exit(main())
