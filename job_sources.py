"""Job sources that are meant to be read by programs (no scraping of LinkedIn/Indeed).

- Adzuna API (free key): the countries you pick that Adzuna covers (US, UK, DE, NL, AU, NZ, SG, CA, IN, ...).
  Sign up at https://developer.adzuna.com/ and set ADZUNA_APP_ID / ADZUNA_APP_KEY
  (or enter them in the dashboard sidebar).
- Greenhouse / Lever / Ashby public job boards of companies you choose.
"""
import html
import os
import re
import time
from datetime import datetime, timezone

import requests

USER_AGENT = "job-finder-agent/1.0"
TIMEOUT = 20

# Companies checked by default (all verified to have public boards with security roles).
DEFAULT_BOARDS = {
    "greenhouse": ["cloudflare", "okta", "datadog", "gitlab", "elastic", "wizinc", "coinbase", "huntress",
                   "sentinellabs", "recordedfuture", "tanium", "abnormalsecurity", "chainguard", "axonius",
                   "tailscale", "guardsquare", "bugcrowd", "synack", "mozilla"],
    "lever": ["palantir", "zimperium"],
    "ashby": ["snyk", "1password", "semgrep", "socket", "hackerone", "sophos", "airwallex"],
}

# --- Your job preferences (edited in the dashboard: "🎯 Job preferences") ------
DEFAULT_PREFS = {
    # Each track = a kind of job you want. A job is kept if its title matches any track keyword;
    # the first matching track becomes its category.
    "tracks": [
        {"name": "Mid-Level Mobile AppSec",
         "keywords": ["mobile security", "android", "ios", "appsec", "application security", "product security"]},
        {"name": "Entry-Level InfoSec",
         "keywords": ["security", "soc", "cyber", "threat", "incident response", "detection", "vulnerab",
                      "penetration", "pentest", "forensic", "dfir", "red team", "blue team"]},
    ],
    # The title must ALSO contain one of these (filters out e.g. "Security Account Executive"). Empty = skip check.
    "role_words": ["analyst", "engineer", "researcher", "specialist", "consultant", "tester", "associate",
                   "intern", "graduate", "responder", "hunter", "operator", "scientist", "developer",
                   "programmer", "administrator", "technician", "officer", "designer", "assistant"],
    # Titles containing any of these are skipped.
    "exclude": ["senior", "sr", "staff", "principal", "lead", "manager", "director", "head", "vp",
                "vice president", "chief", "architect", "account executive", "sales", "marketing", "recruit",
                "counsel", "legal", "partner", "solutions engineer", "customer success", "product manager",
                "physical security"],
    "regions": ["Sri Lanka", "US", "Singapore", "Australia", "New Zealand", "Europe (UK)", "Europe (Germany)",
                "Europe (Netherlands)", "Europe (Ireland)"],
    "include_remote": True,
    "max_age_days": int(os.environ.get("JOB_MAX_AGE_DAYS", "21")),
    "adzuna_queries": ["security analyst", "SOC analyst", "mobile application security"],  # search phrases
    "home_country": "Sri Lanka",   # remote jobs are kept only if open to people here (or in your chosen regions)
}

# Sources that cover ALL employers. Key-less ones are on by default.
DEFAULT_SOURCES = {"company_boards": True, "himalayas": True, "remotive": True, "jobicy": True,
                   "weworkremotely": True, "workingnomads": True, "arbeitnow": True, "adzuna": True, "jooble": True}
SOURCE_LABELS = {
    "company_boards": "Company career boards you list (Greenhouse/Lever/Ashby)",
    "himalayas": "Himalayas — remote jobs, all companies",
    "remotive": "Remotive — remote jobs, all companies",
    "jobicy": "Jobicy — remote jobs, all companies",
    "weworkremotely": "We Work Remotely — remote jobs, all companies",
    "workingnomads": "Working Nomads — remote jobs, all companies",
    "arbeitnow": "Arbeitnow — Europe (mostly Germany), all companies",
    "adzuna": "Adzuna — US/UK/EU/AU/NZ/SG/CA/IN, all companies (free key)",
    "jooble": "Jooble — 60+ countries incl. Sri Lanka, all companies (free key)",
}
MIN_HOURS_BETWEEN_FETCHES = 3  # be polite to the free APIs
CACHE_FILE = ".source_cache.json"
WORLDWIDE = re.compile(r"worldwide|anywhere|global|international|all countries|no restriction", re.I)
HOME_AREAS = {"sri lanka": ["sri lanka", "asia", "apac", "asia-pacific", "asia pacific", "south asia", "emea and apac"]}

# Region -> Adzuna country code (regions without Adzuna coverage are still matched on company boards).
ADZUNA_CODES = {"US": "us", "Europe (UK)": "gb", "Europe (Germany)": "de", "Europe (Netherlands)": "nl",
                "Australia": "au", "New Zealand": "nz", "Singapore": "sg", "Canada": "ca", "India": "in",
                "Europe (France)": "fr", "Europe (Spain)": "es", "Europe (Poland)": "pl",
                "Europe (Switzerland)": "ch", "Europe (Austria)": "at", "Europe (Belgium)": "be",
                "Europe (Italy)": "it"}

_prefs: dict = {}  # active preferences, set by set_preferences()


def _kw_regex(words) -> re.Pattern | None:
    """Matches any keyword at the start of a word ("security" matches "Security Engineer", "soc" won't match "associate")."""
    parts = []
    for w in words or []:
        w = w.strip().lower()
        if not w:
            continue
        end = r"(?![a-z0-9])" if len(w) <= 3 else ""  # short words (soc, ios, sr) must be whole words
        parts.append(r"(?<![a-z0-9])" + re.escape(w) + end)
    return re.compile("|".join(parts), re.I) if parts else None


def set_preferences(prefs: dict | None):
    global _prefs
    _prefs = {**DEFAULT_PREFS, **{k: v for k, v in (prefs or {}).items() if not k.startswith("_")}}
    # per track: (name, [(keyword, regex)]) - multi-word keywords like "data scientist" are specific enough
    # on their own, so they skip the extra role-word check.
    # A track may carry its own role_words/exclude (from a saved preference set); otherwise the global ones apply.
    _prefs["_role"] = _kw_regex(_prefs["role_words"])
    _prefs["_exclude"] = _kw_regex(_prefs["exclude"])
    _prefs["_tracks"] = [
        (t["name"], [(k, _kw_regex([k])) for k in t.get("keywords", []) if k.strip()],
         _kw_regex(t["role_words"]) if "role_words" in t else _prefs["_role"],
         _kw_regex(t["exclude"]) if "exclude" in t else _prefs["_exclude"])
        for t in _prefs["tracks"] if t.get("name")]


def merge_preference_sets(sets: list[dict]) -> dict:
    """Combines several saved preference sets into one search. Each set's job types keep that set's own
    role words and skip words; countries, search phrases and remote are combined; the longest age limit wins."""
    sets = [{**DEFAULT_PREFS, **s} for s in sets if s]
    if not sets:
        return dict(DEFAULT_PREFS)
    if len(sets) == 1:
        return sets[0]
    uniq = lambda items: list(dict.fromkeys(items))
    tracks = []
    for s in sets:
        for t in s["tracks"]:
            tracks.append({**t, "role_words": t.get("role_words", s["role_words"]),
                           "exclude": t.get("exclude", s["exclude"])})
    return {
        "tracks": tracks, "role_words": [], "exclude": [],
        "regions": uniq(r for s in sets for r in s["regions"]),
        "include_remote": any(s["include_remote"] for s in sets),
        "max_age_days": max(int(s["max_age_days"]) for s in sets),
        "adzuna_queries": uniq(q for s in sets for q in s["adzuna_queries"]),
    }


# --- Location -> region -----------------------------------------------------
US_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
             "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
REGION_KEYWORDS = [
    ("Sri Lanka", ["sri lanka", "colombo"]),
    ("Singapore", ["singapore"]),
    ("Australia", ["australia", "sydney", "melbourne", "brisbane", "perth", "canberra", "adelaide"]),
    ("New Zealand", ["new zealand", "auckland", "wellington", "christchurch"]),
    ("Europe (UK)", ["united kingdom", "london", "england", "manchester", "edinburgh", "cambridge, uk",
                     "belfast", "scotland", "(uk)", ", uk", "uk-", "uk "]),
    ("Europe (Germany)", ["germany", "berlin", "munich", "münchen", "hamburg", "frankfurt", "deutschland", "cologne"]),
    ("Europe (Netherlands)", ["netherlands", "amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague"]),
    ("Europe (Ireland)", ["ireland", "dublin", "cork"]),
    ("Canada", ["canada", "toronto", "vancouver", "montreal", "ottawa", "calgary", "waterloo"]),
    ("India", ["india", "bangalore", "bengaluru", "hyderabad", "pune", "mumbai", "delhi", "chennai", "gurgaon",
               "gurugram", "noida"]),
    ("Europe (France)", ["france", "paris", "lyon"]),
    ("Europe (Spain)", ["spain", "madrid", "barcelona"]),
    ("Europe (Poland)", ["poland", "warsaw", "krakow", "kraków", "wroclaw", "wrocław"]),
    ("Europe (Switzerland)", ["switzerland", "zurich", "zürich", "geneva"]),
    ("Europe (Austria)", ["austria", "vienna"]),
    ("Europe (Belgium)", ["belgium", "brussels", "ghent", "leuven"]),
    ("Europe (Italy)", ["italy", "milan", "rome"]),
    ("Israel", ["israel", "tel aviv", "herzliya"]),
    ("UAE", ["united arab emirates", "uae", "dubai", "abu dhabi"]),
    ("Japan", ["japan", "tokyo"]),
    ("US", ["united states", "usa", "u.s.", "us-remote", "remote - us", "remote, us", "remote (us", "(us)", ", us"]),
]
ALL_REGIONS = [r for r, _ in REGION_KEYWORDS]


def region_for(location: str) -> str | None:
    loc = f" {location.lower()} "
    for region, words in REGION_KEYWORDS:
        if any(w in loc for w in words):
            return region
    if re.search(r",\s*(" + "|".join(US_STATES) + r")\b", location):
        return "US"
    # Only a location-free "Remote"/"Anywhere"/"Worldwide" counts as Remote (not "Remote, Poland").
    rest = re.sub(r"remote|anywhere|worldwide|global|globally|hybrid|in-office|on-site|onsite|[^a-z]+", "", loc)
    if rest == "" and re.search(r"remote|anywhere|worldwide", loc):
        return "Remote"
    return None


def _is_generic(location: str) -> bool:
    """A location that doesn't name a place, e.g. 'Hybrid', 'In-Office', 'Multiple Locations'."""
    rest = re.sub(r"remote|hybrid|in-office|on-site|onsite|office|multiple|locations?|various|[^a-z]+", "",
                  (location or "").lower())
    return rest == ""


def classify(title: str) -> str | None:
    """Returns the track (category) this title belongs to, or None if it isn't a job you want."""
    for name, kws, role_rx, exclude_rx in _prefs["_tracks"]:
        if exclude_rx and exclude_rx.search(title):
            continue
        for kw, rx in kws:
            if rx and rx.search(title):
                if len(kw.split()) >= 2 or not role_rx or role_rx.search(title):
                    return name
    return None


def remote_region(restrictions: list[str] | str | None) -> str | None:
    """Where a remote job may be done from -> a region you want, or None.
    Empty or 'Worldwide' -> 'Remote'. Includes your home country/area -> 'Remote'.
    Otherwise the first of your chosen regions it allows (e.g. a US-only remote job -> 'US')."""
    items = restrictions if isinstance(restrictions, list) else re.split(r"[,;/|]", restrictions or "")
    items = [i.strip() for i in items if i and i.strip()]
    if not items or any(WORLDWIDE.search(i) for i in items):
        return "Remote"
    home = _prefs.get("home_country", "").lower()
    if home and any(any(a in i.lower() for a in HOME_AREAS.get(home, [home])) for i in items):
        return "Remote"
    for i in items:
        r = region_for(i) or ("US" if i.strip().lower() in ("usa", "us", "united states", "americas") else None)
        if r and r != "Remote" and r in _prefs["regions"]:
            return r
    return None


def region_wanted(region: str | None) -> bool:
    if region == "Remote":
        return bool(_prefs["include_remote"])
    return region in _prefs["regions"]


set_preferences(None)


def _clean_html(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _too_old(dt: datetime | None) -> bool:
    return dt is not None and (datetime.now(timezone.utc) - dt).days > int(_prefs["max_age_days"])


def _parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)  # dates without a time zone are UTC


def _get(url: str, **params):
    r = requests.get(url, params=params or None, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r.json()


def _make_job(title, company, location, job_url, description, source, apply_url=None, locations=()):
    category = classify(title)
    if not category:
        return None
    # The job's own location wins; office lists are only used when the location is generic ("Hybrid").
    region = region_for(location or "")
    if region is None and _is_generic(location):
        for loc in locations:
            region = region_for(loc or "")
            if region:
                break
    if not region_wanted(region):
        return None
    return {
        "title": title.strip(),
        "company": company,
        "location": location or "N/A",
        "search_region": region,
        "target_category": category,
        "job_url": job_url,
        "apply_url": apply_url or job_url,
        "description": description,
        "source": source,
    }


# --- Sources -----------------------------------------------------------------
def fetch_greenhouse(board: str) -> list[dict]:
    data = _get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", content="true")
    company = board
    jobs = []
    for j in data.get("jobs", []):
        if _too_old(_parse_iso(j.get("updated_at"))):
            continue
        company = j.get("company_name") or board.title()
        offices = [o.get("name", "") for o in j.get("offices", [])]
        job = _make_job(j.get("title", ""), company, (j.get("location") or {}).get("name", ""),
                        j.get("absolute_url"), _clean_html(j.get("content", "")), "Greenhouse", locations=offices)
        if job:
            jobs.append(job)
    return jobs


def fetch_lever(board: str) -> list[dict]:
    data = _get(f"https://api.lever.co/v0/postings/{board}", mode="json")
    jobs = []
    for j in data:
        created = j.get("createdAt")
        if created and _too_old(datetime.fromtimestamp(created / 1000, tz=timezone.utc)):
            continue
        cats = j.get("categories") or {}
        job = _make_job(j.get("text", ""), board.title(), cats.get("location", ""), j.get("hostedUrl"),
                        j.get("descriptionPlain", "") + "\n" + _clean_html(j.get("additionalPlain", "")),
                        "Lever", apply_url=j.get("applyUrl"), locations=cats.get("allLocations") or [])
        if job:
            jobs.append(job)
    return jobs


def fetch_ashby(board: str) -> list[dict]:
    data = _get(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False or _too_old(_parse_iso(j.get("publishedAt"))):
            continue
        others = [s.get("location", "") for s in j.get("secondaryLocations") or []]
        loc = j.get("location", "") + (" (Remote)" if j.get("isRemote") else "")
        job = _make_job(j.get("title", ""), board.title(), loc, j.get("jobUrl"),
                        j.get("descriptionPlain", ""), "Ashby", apply_url=j.get("applyUrl"), locations=others)
        if job:
            jobs.append(job)
    return jobs


def fetch_adzuna(app_id: str, app_key: str) -> list[dict]:
    jobs = []
    countries = {ADZUNA_CODES[r]: r for r in _prefs["regions"] if r in ADZUNA_CODES}
    for country, region in countries.items():
        for query in _prefs["adzuna_queries"]:
            data = _get(f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
                        app_id=app_id, app_key=app_key, what=query, results_per_page=20,
                        max_days_old=min(int(_prefs["max_age_days"]), 7), sort_by="date")
            for j in data.get("results", []):
                job = _make_job(j.get("title", ""), (j.get("company") or {}).get("display_name", "Unknown Company"),
                                (j.get("location") or {}).get("display_name", ""), j.get("redirect_url"),
                                _clean_html(j.get("description", "")), "Adzuna")
                if job:
                    job["search_region"] = region  # Adzuna searches are already per country
                    jobs.append(job)
            time.sleep(0.3)  # stay well inside Adzuna's rate limit
    return jobs


def _job_from_remote(title, company, restrictions, url, description, source, posted=None):
    if _too_old(posted):
        return None
    if not classify(title or ""):
        return None
    region = remote_region(restrictions)
    if not region_wanted(region):
        return None
    loc = ", ".join(restrictions) if isinstance(restrictions, list) else (restrictions or "")
    if not url:
        return None
    return {"title": title.strip(), "company": company or "Unknown Company",
            "location": f"Remote — {loc[:120] or 'Worldwide'}", "search_region": region,
            "target_category": classify(title), "job_url": url, "apply_url": url,
            "description": description, "source": source}


def fetch_himalayas() -> list[dict]:
    jobs = []
    for q in _prefs["adzuna_queries"]:
        data = _get("https://himalayas.app/jobs/api/search", q=q)
        for j in data.get("jobs", []):
            pd_raw = str(j.get("pubDate") or "")
            posted = datetime.fromtimestamp(int(pd_raw), tz=timezone.utc) if pd_raw.isdigit() else _parse_iso(pd_raw)
            job = _job_from_remote(j.get("title"), j.get("companyName", ""), j.get("locationRestrictions") or [],
                                   j.get("applicationLink") or j.get("guid"), _clean_html(j.get("description") or j.get("excerpt", "")),
                                   "Himalayas", posted)
            if job:
                jobs.append(job)
        time.sleep(0.5)
    return jobs


def fetch_remotive() -> list[dict]:
    jobs, raw = [], []
    for cat in _industries(REMOTIVE_CATEGORIES):
        raw += _get("https://remotive.com/api/remote-jobs", category=cat, limit=100).get("jobs", [])
        time.sleep(0.5)
    for q in _prefs["adzuna_queries"]:
        raw += _get("https://remotive.com/api/remote-jobs", search=q, limit=100).get("jobs", [])
        time.sleep(0.5)
    for j in raw:
        job = _job_from_remote(j.get("title"), j.get("company_name", ""), j.get("candidate_required_location", ""),
                               j.get("url"), _clean_html(j.get("description", "")), "Remotive",
                               _parse_iso(j.get("publication_date")))
        if job:
            jobs.append(job)
    return jobs


# Topic words in your job types / search phrases -> each site's category names.
JOBICY_INDUSTRIES = {"security": ["secur", "soc", "cyber", "threat", "pentest"],
                     "data-science": ["data", "machine learning", "ml ", "analytics", "ai "],
                     "dev": ["developer", "software", "engineer", "programmer", "frontend", "backend", "android", "ios"],
                     "design-multimedia": ["design", "ux", "ui "], "marketing": ["marketing", "seo"],
                     "copywriting": ["writer", "content"], "admin": ["admin"], "hr": ["recruit", "hr "],
                     "accounting-finance": ["account", "finance"], "supporting": ["support"]}
REMOTIVE_CATEGORIES = {"data": ["data", "analytics"], "artificial-intelligence": ["machine learning", "ai ", "ml "],
                       "software-development": ["developer", "software", "programmer", "frontend", "backend"],
                       "devops": ["devops", "sre", "cloud"], "design": ["design", "ux"], "qa": ["qa", "test"],
                       "product": ["product manager"], "marketing": ["marketing"]}


def _industries(mapping: dict) -> list[str]:
    """Site categories relevant to your job types and search phrases."""
    words = " ".join([t["name"] + " " + " ".join(t.get("keywords", [])) for t in _prefs["tracks"]]
                     + list(_prefs["adzuna_queries"])).lower() + " "
    return [cat for cat, hints in mapping.items() if any(h in words for h in hints)]


def fetch_weworkremotely() -> list[dict]:
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    jobs = []
    for feed in ("remote-jobs.rss", "categories/remote-programming-jobs.rss"):
        r = requests.get(f"https://weworkremotely.com/{feed}", timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        for it in ET.fromstring(r.content).findall(".//item"):
            company, _, title = (it.findtext("title") or "").partition(": ")
            if not title:
                company, title = "", company
            try:
                posted = parsedate_to_datetime(it.findtext("pubDate") or "")
            except (TypeError, ValueError):
                posted = None
            region = (it.findtext("region") or "").replace("Only", "").strip()
            if region.lower().startswith("anywhere"):
                region = "Worldwide"
            job = _job_from_remote(title, company, region or (it.findtext("country") or ""), it.findtext("link"),
                                   _clean_html(it.findtext("description") or ""), "We Work Remotely", posted)
            if job:
                jobs.append(job)
        time.sleep(0.5)
    return jobs


def fetch_workingnomads() -> list[dict]:
    data = _get("https://www.workingnomads.com/api/exposed_jobs/")
    jobs = []
    for j in data:
        job = _job_from_remote(j.get("title"), j.get("company_name", ""), j.get("location", ""), j.get("url"),
                               _clean_html(j.get("description", "")), "Working Nomads", _parse_iso(j.get("pub_date")))
        if job:
            jobs.append(job)
    return jobs


def fetch_jobicy() -> list[dict]:
    raw = []
    for industry in _industries(JOBICY_INDUSTRIES):
        raw += _get("https://jobicy.com/api/v2/remote-jobs", count=100, industry=industry).get("jobs", [])
        time.sleep(0.5)
    for q in _prefs["adzuna_queries"]:
        raw += _get("https://jobicy.com/api/v2/remote-jobs", count=50, tag=q).get("jobs", [])
        time.sleep(0.5)
    jobs = []
    for j in raw:
        job = _job_from_remote(j.get("jobTitle"), j.get("companyName", ""), j.get("jobGeo", ""), j.get("url"),
                               _clean_html(j.get("jobDescription") or j.get("jobExcerpt", "")), "Jobicy",
                               _parse_iso(j.get("pubDate")))
        if job:
            jobs.append(job)
    return jobs


def fetch_arbeitnow() -> list[dict]:
    jobs = []
    for page in (1, 2, 3):
        data = _get("https://www.arbeitnow.com/api/job-board-api", page=page)
        for j in data.get("data", []):
            posted = datetime.fromtimestamp(j["created_at"], tz=timezone.utc) if j.get("created_at") else None
            if _too_old(posted):
                continue
            loc = j.get("location", "")
            if loc and region_for(loc) is None and "germany" not in loc.lower():
                loc = f"{loc}, Germany"  # Arbeitnow lists German cities without the country
            if j.get("remote"):
                job = _job_from_remote(j.get("title"), j.get("company_name", ""), "Germany", j.get("url"),
                                       _clean_html(j.get("description", "")), "Arbeitnow", posted)
            else:
                job = _make_job(j.get("title", ""), j.get("company_name", ""), loc, j.get("url"),
                                _clean_html(j.get("description", "")), "Arbeitnow")
            if job:
                jobs.append(job)
        if not (data.get("links") or {}).get("next"):
            break
        time.sleep(0.5)
    return jobs


JOOBLE_LOCATIONS = {"US": "USA", "Europe (UK)": "United Kingdom", "Europe (Germany)": "Germany",
                    "Europe (Netherlands)": "Netherlands", "Europe (Ireland)": "Ireland", "Europe (France)": "France",
                    "Europe (Spain)": "Spain", "Europe (Poland)": "Poland", "Europe (Switzerland)": "Switzerland",
                    "Europe (Austria)": "Austria", "Europe (Belgium)": "Belgium", "Europe (Italy)": "Italy"}


def fetch_jooble(api_key: str) -> list[dict]:
    jobs = []
    for region in _prefs["regions"]:
        place = JOOBLE_LOCATIONS.get(region, region)
        for q in _prefs["adzuna_queries"]:
            r = requests.post(f"https://jooble.org/api/{api_key}", json={"keywords": q, "location": place, "page": 1},
                              timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
            for j in r.json().get("jobs", []):
                job = _make_job(j.get("title", ""), j.get("company") or "Unknown Company",
                                j.get("location") or place, j.get("link"), _clean_html(j.get("snippet", "")), "Jooble")
                if job is None and classify(j.get("title", "")):
                    # Jooble locations are often just a city: trust the country we searched in.
                    job = _make_job(j.get("title", ""), j.get("company") or "Unknown Company", place,
                                    j.get("link"), _clean_html(j.get("snippet", "")), "Jooble")
                if job:
                    job["search_region"] = region
                    jobs.append(job)
            time.sleep(0.3)
    return jobs


def _recently_fetched(name: str) -> bool:
    import json
    try:
        cache = json.load(open(CACHE_FILE))
    except (OSError, ValueError):
        cache = {}
    if time.time() - cache.get(name, 0) < MIN_HOURS_BETWEEN_FETCHES * 3600:
        return True
    cache[name] = time.time()
    json.dump(cache, open(CACHE_FILE, "w"))
    return False


def fetch_all(boards: dict | None = None, adzuna_id: str = "", adzuna_key: str = "", log=print,
              prefs: dict | None = None, sources: dict | None = None, jooble_key: str = "",
              force: bool = False) -> list[dict]:
    """Collects jobs from every enabled source. A failing source is skipped, never fatal.
    Key-less public APIs are checked at most every few hours (force=True ignores that)."""
    set_preferences(prefs)
    sources = {**DEFAULT_SOURCES, **(sources or {})}
    boards = boards or DEFAULT_BOARDS
    fetchers = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby}
    all_jobs = []

    for name, fn in (("himalayas", fetch_himalayas), ("remotive", fetch_remotive), ("jobicy", fetch_jobicy),
                     ("weworkremotely", fetch_weworkremotely), ("workingnomads", fetch_workingnomads),
                     ("arbeitnow", fetch_arbeitnow)):
        if not sources.get(name):
            continue
        if not force and _recently_fetched(name):
            log(f"  {name:10} checked less than {MIN_HOURS_BETWEEN_FETCHES}h ago — skipped")
            continue
        try:
            found = fn()
            all_jobs.extend(found)
            log(f"  {name:10} {len(found)} matching")
        except Exception as e:
            log(f"  [Warning] {name} skipped: {str(e)[:100]}")

    jooble_key = jooble_key or os.environ.get("JOOBLE_API_KEY", "")
    if sources.get("jooble") and jooble_key:
        try:
            found = fetch_jooble(jooble_key)
            all_jobs.extend(found)
            log(f"  jooble     {len(found)} matching")
        except Exception as e:
            log(f"  [Warning] Jooble skipped: {str(e)[:100]}")
    elif sources.get("jooble"):
        log("  jooble     skipped (no API key set)")

    if not sources.get("company_boards"):
        boards = {}
    for kind, names in boards.items():
        for name in names:
            try:
                found = fetchers[kind](name.strip())
                all_jobs.extend(found)
                log(f"  {kind:10} {name:18} {len(found)} matching")
            except Exception as e:
                log(f"  [Warning] {kind} board '{name}' skipped: {str(e)[:100]}")

    adzuna_id = adzuna_id or os.environ.get("ADZUNA_APP_ID", "")
    adzuna_key = adzuna_key or os.environ.get("ADZUNA_APP_KEY", "")
    if not sources.get("adzuna"):
        pass
    elif adzuna_id and adzuna_key:
        try:
            found = fetch_adzuna(adzuna_id, adzuna_key)
            all_jobs.extend(found)
            log(f"  adzuna     {len(found)} matching")
        except Exception as e:
            log(f"  [Warning] Adzuna skipped: {str(e)[:100]}")
    else:
        log("  adzuna     skipped (no API key set)")

    seen, unique = set(), []
    for j in all_jobs:
        if j["job_url"] and j["job_url"] not in seen:
            seen.add(j["job_url"])
            unique.append(j)
    return unique


# --- Where automation is allowed --------------------------------------------
MANUAL_ONLY_DOMAINS = ("linkedin.com", "indeed.", "glassdoor.", "ziprecruiter.", "monster.", "seek.com",
                       "jobstreet.", "naukri.")


def is_manual_only(url: str) -> bool:
    """True for job boards whose terms forbid bots: apply there yourself."""
    host = re.sub(r"^https?://", "", (url or "").lower()).split("/")[0]
    return any(d in host for d in MANUAL_ONLY_DOMAINS)
