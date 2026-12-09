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

USER_AGENT = "careerwell/1.0"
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
    "english_only": False,  # skip jobs written in another language or that require a language other than English
    "max_age_days": int(os.environ.get("JOB_MAX_AGE_DAYS", "21")),
    "adzuna_queries": ["security analyst", "SOC analyst", "mobile application security"],  # search phrases
    "home_country": "",   # your country (from your profile): remote jobs open to people there are kept
}

# Sources that cover ALL employers. Key-less ones are on by default.
DEFAULT_SOURCES = {"company_boards": True, "himalayas": True, "remotive": True, "jobicy": True,
                   "weworkremotely": True, "workingnomads": True, "arbeitnow": True, "adzuna": True, "jooble": True,
                   "gov_sweden": True, "gov_germany": True, "gov_singapore": True, "usajobs": True,
                   "gov_eures": True, "gov_canada": True,
                   "linkedin": False}  # LinkedIn: switched on in the 💼 LinkedIn tab (against LinkedIn's terms)
SOURCE_LABELS = {
    "company_boards": "Company career boards you list (Greenhouse/Lever/Ashby)",
    "himalayas": "Himalayas — remote jobs, all companies",
    "remotive": "Remotive — remote jobs, all companies",
    "jobicy": "Jobicy — remote jobs, all companies",
    "weworkremotely": "We Work Remotely — remote jobs, all companies",
    "workingnomads": "Working Nomads — remote jobs, all companies",
    "arbeitnow": "Arbeitnow — Europe (mostly Germany), all companies",
    "adzuna": "Adzuna — US/UK/DE/NL/FR/ES/IT/PL/AT/BE/CH/AU/NZ/SG/CA/IN/ZA, all companies (free key)",
    "jooble": "Jooble — 60+ countries incl. all of Europe and Sri Lanka, all companies (free key)",
    "gov_sweden": "🏛️ Arbetsförmedlingen (Swedish government job service) — when Sweden is picked",
    "gov_germany": "🏛️ Bundesagentur für Arbeit (German government job service) — when Germany is picked",
    "gov_singapore": "🏛️ MyCareersFuture (Singapore government job portal) — when Singapore is picked",
    "gov_eures": "🏛️ EURES (the EU's official job portal: national job services of 31 European countries) — "
                 "when an EU country, Norway, Iceland, Switzerland or Liechtenstein is picked",
    "gov_canada": "🏛️ Job Bank (Government of Canada) — when Canada is picked",
    "usajobs": "🏛️ USAJOBS (US federal government jobs; most need US citizenship) — when US is picked (free key)",
}
# Which sites need a (free) API key and which are open to everyone with no sign-up.
# None of the sites charge job seekers anything.
KEY_SOURCES = ("adzuna", "jooble", "usajobs")
KEY_SOURCE_NAMES = ("Adzuna", "Jooble", "USAJOBS (gov)")  # the "source" a job from them carries
OPEN_SITES, KEY_SITES = "Open sites (no sign-up)", "Sites with a free API key"


def site_access(source_name: str) -> str:
    """OPEN_SITES or KEY_SITES for a job's "source"."""
    return KEY_SITES if source_name in KEY_SOURCE_NAMES else OPEN_SITES


MIN_HOURS_BETWEEN_FETCHES = 3  # be polite to the free APIs
CACHE_FILE = ".source_cache.json"
WORLDWIDE = re.compile(r"worldwide|anywhere|global|international|all countries|no restriction", re.I)
HOME_AREAS = {"sri lanka": ["sri lanka", "asia", "apac", "asia-pacific", "asia pacific", "south asia", "emea and apac"]}
_AREA_WORDS = {  # remote jobs open to these areas are open to people living in a country there
    "europe": ["europe", "emea", "eu", "eea"], "asia": ["asia", "apac", "asia-pacific", "asia pacific"],
    "americas": ["americas"], "africa": ["africa", "emea"],
    "middle east": ["middle east", "mena", "emea"], "oceania": ["apac", "asia-pacific", "oceania", "anz"],
}
_COUNTRY_AREA = {
    "asia": ["india", "pakistan", "bangladesh", "nepal", "sri lanka", "maldives", "singapore", "malaysia",
             "indonesia", "thailand", "vietnam", "philippines", "china", "japan", "korea", "hong kong", "taiwan"],
    "americas": ["united states", "usa", "canada", "mexico", "brazil", "argentina", "chile", "colombia", "peru"],
    "africa": ["nigeria", "kenya", "ghana", "south africa", "egypt", "morocco", "ethiopia", "uganda", "tanzania"],
    "middle east": ["uae", "united arab emirates", "saudi arabia", "qatar", "israel", "jordan", "oman", "bahrain",
                    "kuwait"],
    "oceania": ["australia", "new zealand"],
}


def home_areas(home: str) -> list[str]:
    """Words that mean 'open to people in your country': the country itself plus its continent/area."""
    home = (home or "").strip().lower()
    if not home:
        return []
    if home in HOME_AREAS:
        return HOME_AREAS[home]
    words = [home]
    if any(home in r.lower() for r in EUROPE):
        words += _AREA_WORDS["europe"]
    for area, countries in _COUNTRY_AREA.items():
        if any(re.search(_word_rx(c), home) for c in countries):
            words += _AREA_WORDS[area]
    return words

# Region -> Adzuna country code (regions without Adzuna coverage are still matched on company boards).
ADZUNA_CODES = {"US": "us", "Europe (UK)": "gb", "Europe (Germany)": "de", "Europe (Netherlands)": "nl",
                "Australia": "au", "New Zealand": "nz", "Singapore": "sg", "Canada": "ca", "India": "in",
                "Europe (France)": "fr", "Europe (Spain)": "es", "Europe (Poland)": "pl",
                "Europe (Switzerland)": "ch", "Europe (Austria)": "at", "Europe (Belgium)": "be",
                "Europe (Italy)": "it", "South Africa": "za", "Brazil": "br", "Mexico": "mx"}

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
        "english_only": any(s.get("english_only") for s in sets),
        "max_age_days": max(int(s["max_age_days"]) for s in sets),
        "adzuna_queries": uniq(q for s in sets for q in s["adzuna_queries"]),
    }


BEST_FIT_SET = "Best-fit titles"

# Experience level -> title words to skip (the setup page and job preferences offer these).
EXPERIENCE_LEVELS = {
    "Entry level / graduate": ["senior", "sr", "staff", "principal", "lead", "manager", "director", "head", "vp",
                               "vice president", "chief", "architect"],
    "Mid level": ["intern", "internship", "graduate", "trainee", "principal", "director", "head", "vp",
                  "vice president", "chief"],
    "Senior": ["intern", "internship", "graduate", "junior", "jr", "trainee", "entry level"],
    "Any level": [],
}


def simple_preference_set(titles: list[str], level: str, regions: list[str], include_remote: bool = True,
                          english_only: bool = False, max_age_days: int = 21) -> dict:
    """A preference set from plain job titles (e.g. 'Nurse', 'Data Analyst'): any title containing them
    matches, so it works for every field, not only tech jobs."""
    titles = [t.strip() for t in titles if t and t.strip()]
    return {"tracks": titles_to_tracks(titles), "role_words": [], "exclude": list(EXPERIENCE_LEVELS.get(level, [])),
            "regions": list(regions), "include_remote": include_remote, "english_only": english_only,
            "max_age_days": int(max_age_days), "adzuna_queries": titles}


def titles_to_tracks(titles: list[str]) -> list[dict]:
    """Turns job titles (e.g. from the CV analysis) into job-type tracks whose keywords match real job-board
    titles: "Associate Software Engineer" -> software engineer/developer, "Mobile Application Developer" ->
    mobile developer/engineer, mobile application developer/engineer. Titles that add nothing new are merged."""
    swap = {"developer": "engineer", "engineer": "developer"}
    tracks, seen = [], set()
    for title in titles:
        base = re.sub(r"\s+", " ", str(title).lower()).strip()
        base = re.sub(r"^(associate|junior|jr\.?|graduate|entry[- ]level|trainee|mid[- ]level)\s+", "", base)
        forms = {base, re.sub(r"\s(application|applications|app)\s", " ", base)}
        words = set()
        for f in forms:
            words.add(f)
            last = f.rsplit(" ", 1)
            if len(last) == 2 and last[1] in swap and "support" not in f:
                words.add(f"{last[0]} {swap[last[1]]}")
        new = sorted(w for w in words if w and w not in seen)
        seen.update(words)
        if new:
            tracks.append({"name": str(title).strip(), "keywords": sorted(new, key=len)})
    return tracks


def best_fit_preference_set(titles: list[str], like: dict | None = None) -> dict:
    """A preference set for the given titles, copying countries, skip words, age and remote from `like`."""
    like = {**DEFAULT_PREFS, **(like or {})}
    roles = list(dict.fromkeys(list(like["role_words"]) + ["developer", "programmer"])) if like["role_words"] else []
    return {"tracks": titles_to_tracks(titles), "role_words": roles, "exclude": list(like["exclude"]),
            "regions": list(like["regions"]), "include_remote": like["include_remote"],
            "english_only": like.get("english_only", False), "max_age_days": like["max_age_days"],
            "adzuna_queries": [str(t).strip() for t in titles if str(t).strip()]}


# --- Location -> region -----------------------------------------------------
US_STATES = ("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY "
             "NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC").split()
REGION_KEYWORDS = [
    ("Sri Lanka", ["sri lanka", "colombo"]),
    ("Singapore", ["singapore"]),
    ("Australia", ["australia", "sydney", "melbourne", "brisbane", "perth", "canberra", "adelaide",
                   "new south wales", "nsw", "queensland", "western australia"]),
    ("New Zealand", ["new zealand", "auckland", "wellington", "christchurch"]),
    ("Europe (UK)", ["united kingdom", "london", "england", "manchester", "edinburgh", "cambridge, uk",
                     "belfast", "scotland", "northern ireland", "wales", "cardiff", "glasgow", "bristol", "leeds",
                     "birmingham, uk", "(uk)", ", uk", "uk-", "uk "]),
    ("Europe (Germany)", ["germany", "berlin", "munich", "münchen", "hamburg", "frankfurt", "deutschland", "cologne"]),
    ("Europe (Netherlands)", ["netherlands", "amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague"]),
    ("Europe (Ireland)", ["ireland", "dublin", "cork"]),
    ("Canada", ["canada", "toronto", "vancouver", "montreal", "ottawa", "calgary", "waterloo"]),
    ("India", ["india", "bangalore", "bengaluru", "hyderabad", "pune", "mumbai", "delhi", "chennai", "gurgaon",
               "gurugram", "noida"]),
    ("Europe (France)", ["france", "paris", "lyon", "toulouse", "lille", "sophia antipolis"]),
    ("Europe (Spain)", ["spain", "madrid", "barcelona", "valencia", "malaga", "málaga", "seville"]),
    ("Europe (Poland)", ["poland", "warsaw", "krakow", "kraków", "wroclaw", "wrocław", "gdansk", "gdańsk", "poznan"]),
    ("Europe (Switzerland)", ["switzerland", "zurich", "zürich", "geneva", "lausanne", "basel", "bern"]),
    ("Europe (Austria)", ["austria", "vienna", "wien", "graz", "linz"]),
    ("Europe (Belgium)", ["belgium", "brussels", "ghent", "leuven", "antwerp"]),
    ("Europe (Italy)", ["italy", "milan", "milano", "rome", "turin", "torino", "bologna"]),
    ("Europe (Portugal)", ["portugal", "lisbon", "lisboa", "porto", "braga", "coimbra"]),
    ("Europe (Sweden)", ["sweden", "stockholm", "gothenburg", "göteborg", "malmö", "malmo", "uppsala"]),
    ("Europe (Denmark)", ["denmark", "copenhagen", "københavn", "aarhus", "odense"]),
    ("Europe (Norway)", ["norway", "oslo", "trondheim", "stavanger"]),
    ("Europe (Finland)", ["finland", "helsinki", "espoo", "tampere", "oulu"]),
    ("Europe (Iceland)", ["iceland", "reykjavik", "reykjavík"]),
    ("Europe (Estonia)", ["estonia", "tallinn", "tartu"]),
    ("Europe (Latvia)", ["latvia", "riga"]),
    ("Europe (Lithuania)", ["lithuania", "vilnius", "kaunas"]),
    ("Europe (Luxembourg)", ["luxembourg"]),
    ("Europe (Malta)", ["malta", "valletta", "sliema"]),
    ("Europe (Cyprus)", ["cyprus", "limassol", "nicosia", "larnaca"]),
    ("Europe (Czechia)", ["czechia", "czech republic", "prague", "praha", "brno"]),
    ("Europe (Slovakia)", ["slovakia", "bratislava", "kosice", "košice"]),
    ("Europe (Hungary)", ["hungary", "budapest"]),
    ("Europe (Romania)", ["romania", "bucharest", "cluj", "iasi", "iași", "timisoara"]),
    ("Europe (Bulgaria)", ["bulgaria", "sofia", "plovdiv"]),
    ("Europe (Greece)", ["greece", "thessaloniki", "athens, greece"]),
    ("Europe (Croatia)", ["croatia", "zagreb", "split, croatia"]),
    ("Europe (Slovenia)", ["slovenia", "ljubljana"]),
    ("Europe (Serbia)", ["serbia", "belgrade", "novi sad"]),
    ("Europe (Ukraine)", ["ukraine", "kyiv", "kiev", "lviv", "kharkiv"]),
    ("Turkey", ["turkey", "türkiye", "turkiye", "istanbul", "ankara"]),
    ("Israel", ["israel", "tel aviv", "herzliya"]),
    ("UAE", ["united arab emirates", "uae", "dubai", "abu dhabi"]),
    ("Qatar", ["qatar", "doha"]),
    ("Saudi Arabia", ["saudi arabia", "riyadh", "jeddah"]),
    ("Japan", ["japan", "tokyo"]),
    ("Hong Kong", ["hong kong"]),
    ("Malaysia", ["malaysia", "kuala lumpur", "penang"]),
    ("Philippines", ["philippines", "manila", "makati", "cebu"]),
    ("South Africa", ["south africa", "cape town", "johannesburg"]),
    # --- Rest of Europe ---
    ("Europe (Albania)", ["albania", "tirana"]),
    ("Europe (Andorra)", ["andorra"]),
    ("Europe (Belarus)", ["belarus", "minsk"]),
    ("Europe (Bosnia and Herzegovina)", ["bosnia", "herzegovina", "sarajevo", "banja luka"]),
    ("Europe (Kosovo)", ["kosovo", "pristina", "prishtina"]),
    ("Europe (Liechtenstein)", ["liechtenstein", "vaduz"]),
    ("Europe (Moldova)", ["moldova", "chisinau", "chișinău"]),
    ("Europe (Monaco)", ["monaco"]),
    ("Europe (Montenegro)", ["montenegro", "podgorica"]),
    ("Europe (North Macedonia)", ["north macedonia", "macedonia", "skopje"]),
    ("Europe (San Marino)", ["san marino"]),
    ("Europe (Vatican City)", ["vatican"]),
    ("Russia", ["russia", "russian federation", "moscow"]),
    # --- Caucasus & Central Asia ---
    ("Armenia", ["armenia", "yerevan"]),
    ("Azerbaijan", ["azerbaijan", "baku"]),
    ("Georgia (country)", ["tbilisi", "batumi", "republic of georgia", "georgia (country)", "sakartvelo"]),
    ("Kazakhstan", ["kazakhstan", "almaty", "astana"]),
    ("Kyrgyzstan", ["kyrgyzstan", "bishkek"]),
    ("Tajikistan", ["tajikistan", "dushanbe"]),
    ("Turkmenistan", ["turkmenistan", "ashgabat"]),
    ("Uzbekistan", ["uzbekistan", "tashkent", "samarkand"]),
    ("Mongolia", ["mongolia", "ulaanbaatar"]),
    # --- Middle East ---
    ("Bahrain", ["bahrain", "manama"]),
    ("Iran", ["iran", "tehran"]),
    ("Iraq", ["iraq", "baghdad", "erbil"]),
    ("Jordan", ["jordan", "amman"]),
    ("Kuwait", ["kuwait"]),
    ("Lebanon", ["lebanon", "beirut"]),
    ("Oman", ["oman", "muscat"]),
    ("Palestine", ["palestine", "palestinian territories", "ramallah", "gaza", "west bank"]),
    ("Syria", ["syria", "damascus", "aleppo"]),
    ("Yemen", ["yemen", "sanaa", "aden"]),
    # --- South Asia ---
    ("Afghanistan", ["afghanistan", "kabul"]),
    ("Bangladesh", ["bangladesh", "dhaka", "chittagong", "chattogram"]),
    ("Bhutan", ["bhutan", "thimphu"]),
    ("Maldives", ["maldives"]),
    ("Nepal", ["nepal", "kathmandu", "lalitpur", "pokhara"]),
    ("Pakistan", ["pakistan", "karachi", "lahore", "islamabad", "rawalpindi", "faisalabad"]),
    # --- East & Southeast Asia ---
    ("China", ["china", "beijing", "shanghai", "shenzhen", "guangzhou", "hangzhou", "chengdu", "prc"]),
    ("Taiwan", ["taiwan", "taipei", "hsinchu"]),
    ("Macau", ["macau", "macao"]),
    ("North Korea", ["north korea", "pyongyang"]),
    ("South Korea", ["south korea", "republic of korea", "korea", "seoul", "busan"]),
    ("Brunei", ["brunei", "bandar seri begawan"]),
    ("Cambodia", ["cambodia", "phnom penh"]),
    ("Indonesia", ["indonesia", "jakarta", "bali", "surabaya", "bandung"]),
    ("Laos", ["laos", "lao pdr", "vientiane"]),
    ("Myanmar", ["myanmar", "burma", "yangon"]),
    ("Thailand", ["thailand", "bangkok", "chiang mai"]),
    ("Timor-Leste", ["timor-leste", "east timor", "dili"]),
    ("Vietnam", ["vietnam", "viet nam", "hanoi", "ho chi minh", "saigon", "da nang"]),
    # --- Pacific ---
    ("Fiji", ["fiji", "suva"]),
    ("Kiribati", ["kiribati"]),
    ("Marshall Islands", ["marshall islands"]),
    ("Micronesia", ["micronesia"]),
    ("Nauru", ["nauru"]),
    ("Palau", ["palau"]),
    ("Papua New Guinea", ["papua new guinea", "port moresby"]),
    ("Samoa", ["samoa", "apia"]),
    ("Solomon Islands", ["solomon islands", "honiara"]),
    ("Tonga", ["tonga"]),
    ("Tuvalu", ["tuvalu"]),
    ("Vanuatu", ["vanuatu", "port vila"]),
    # --- Africa ---
    ("Algeria", ["algeria", "algiers"]),
    ("Angola", ["angola", "luanda"]),
    ("Benin", ["benin", "cotonou", "porto-novo"]),
    ("Botswana", ["botswana", "gaborone"]),
    ("Burkina Faso", ["burkina faso", "ouagadougou"]),
    ("Burundi", ["burundi", "bujumbura", "gitega"]),
    ("Cabo Verde", ["cabo verde", "cape verde"]),
    ("Cameroon", ["cameroon", "douala", "yaounde", "yaoundé"]),
    ("Central African Republic", ["central african republic", "bangui"]),
    ("Chad", ["chad", "n'djamena"]),
    ("Comoros", ["comoros"]),
    ("DR Congo", ["democratic republic of the congo", "dr congo", "drc", "kinshasa", "lubumbashi"]),
    ("Republic of the Congo", ["republic of the congo", "congo-brazzaville", "congo", "brazzaville"]),
    ("Côte d'Ivoire", ["côte d'ivoire", "cote d'ivoire", "ivory coast", "abidjan"]),
    ("Djibouti", ["djibouti"]),
    ("Egypt", ["egypt", "cairo", "alexandria, egypt", "giza"]),
    ("Equatorial Guinea", ["equatorial guinea", "malabo"]),
    ("Eritrea", ["eritrea", "asmara"]),
    ("Eswatini", ["eswatini", "swaziland", "mbabane"]),
    ("Ethiopia", ["ethiopia", "addis ababa"]),
    ("Gabon", ["gabon", "libreville"]),
    ("Gambia", ["gambia", "banjul"]),
    ("Ghana", ["ghana", "accra", "kumasi"]),
    ("Guinea-Bissau", ["guinea-bissau", "bissau"]),
    ("Guinea", ["guinea", "conakry"]),
    ("Kenya", ["kenya", "nairobi", "mombasa"]),
    ("Lesotho", ["lesotho", "maseru"]),
    ("Liberia", ["liberia", "monrovia"]),
    ("Libya", ["libya", "tripoli", "benghazi"]),
    ("Madagascar", ["madagascar", "antananarivo"]),
    ("Malawi", ["malawi", "lilongwe", "blantyre"]),
    ("Mali", ["mali", "bamako"]),
    ("Mauritania", ["mauritania", "nouakchott"]),
    ("Mauritius", ["mauritius", "port louis", "ebene"]),
    ("Morocco", ["morocco", "casablanca", "rabat", "marrakech", "tangier"]),
    ("Mozambique", ["mozambique", "maputo"]),
    ("Namibia", ["namibia", "windhoek"]),
    ("Niger", ["niger", "niamey"]),
    ("Nigeria", ["nigeria", "lagos", "abuja", "port harcourt", "ibadan"]),
    ("Rwanda", ["rwanda", "kigali"]),
    ("São Tomé and Príncipe", ["são tomé", "sao tome"]),
    ("Senegal", ["senegal", "dakar"]),
    ("Seychelles", ["seychelles"]),
    ("Sierra Leone", ["sierra leone", "freetown"]),
    ("Somalia", ["somalia", "mogadishu", "hargeisa", "somaliland"]),
    ("South Sudan", ["south sudan", "juba"]),
    ("Sudan", ["sudan", "khartoum"]),
    ("Tanzania", ["tanzania", "dar es salaam", "dodoma", "zanzibar", "arusha"]),
    ("Togo", ["togo", "lomé", "lome"]),
    ("Tunisia", ["tunisia", "tunis"]),
    ("Uganda", ["uganda", "kampala"]),
    ("Zambia", ["zambia", "lusaka"]),
    ("Zimbabwe", ["zimbabwe", "harare", "bulawayo"]),
    # --- Latin America & Caribbean ---
    ("Mexico", ["mexico", "méxico", "mexico city", "cdmx", "guadalajara", "monterrey", "querétaro", "queretaro"]),
    ("Brazil", ["brazil", "brasil", "são paulo", "sao paulo", "rio de janeiro", "belo horizonte", "brasília",
                "brasilia", "curitiba", "porto alegre", "recife", "florianópolis", "florianopolis"]),
    ("Argentina", ["argentina", "buenos aires", "córdoba, argentina", "rosario", "mendoza"]),
    ("Chile", ["chile", "santiago de chile", "valparaíso", "valparaiso"]),
    ("Colombia", ["colombia", "bogotá", "bogota", "medellín", "medellin", "cali, colombia", "barranquilla"]),
    ("Peru", ["peru", "perú", "lima, peru", "arequipa"]),
    ("Ecuador", ["ecuador", "quito", "guayaquil"]),
    ("Bolivia", ["bolivia", "la paz, bolivia", "santa cruz de la sierra", "cochabamba"]),
    ("Paraguay", ["paraguay", "asunción", "asuncion"]),
    ("Uruguay", ["uruguay", "montevideo"]),
    ("Venezuela", ["venezuela", "caracas"]),
    ("Guyana", ["guyana"]),
    ("Suriname", ["suriname", "paramaribo"]),
    ("Belize", ["belize", "belmopan"]),
    ("Costa Rica", ["costa rica"]),
    ("El Salvador", ["el salvador", "san salvador"]),
    ("Guatemala", ["guatemala"]),
    ("Honduras", ["honduras", "tegucigalpa", "san pedro sula"]),
    ("Nicaragua", ["nicaragua", "managua"]),
    ("Panama", ["panama", "panamá"]),
    ("Cuba", ["cuba", "havana"]),
    ("Dominican Republic", ["dominican republic", "república dominicana", "santo domingo"]),
    ("Haiti", ["haiti", "port-au-prince"]),
    ("Jamaica", ["jamaica"]),
    ("Puerto Rico", ["puerto rico", "san juan, pr"]),
    ("Trinidad and Tobago", ["trinidad", "tobago", "port of spain"]),
    ("Bahamas", ["bahamas", "nassau"]),
    ("Barbados", ["barbados", "bridgetown"]),
    ("Antigua and Barbuda", ["antigua", "barbuda"]),
    ("Dominica", ["dominica", "roseau"]),
    ("Grenada", ["grenada"]),
    ("Saint Kitts and Nevis", ["saint kitts", "st kitts", "nevis"]),
    ("Saint Lucia", ["saint lucia", "st lucia"]),
    ("Saint Vincent and the Grenadines", ["saint vincent", "st vincent", "grenadines"]),
    ("US", ["united states", "usa", "u.s.", "us-remote", "remote - us", "remote, us", "remote (us", "(us)", ", us",
            "new mexico", "new jersey"]),
]
ALL_REGIONS = list(dict.fromkeys(r for r, _ in REGION_KEYWORDS))
EUROPE = [r for r in ALL_REGIONS if r.startswith("Europe (")]

# Quick picks in the dashboard: each adds a whole group of countries at once.
COUNTRY_GROUPS = {
    "English-friendly Europe": [  # tech jobs there are very often advertised and done in English
        "Europe (UK)", "Europe (Ireland)", "Europe (Netherlands)", "Europe (Germany)", "Europe (Sweden)",
        "Europe (Denmark)", "Europe (Norway)", "Europe (Finland)", "Europe (Estonia)", "Europe (Latvia)",
        "Europe (Lithuania)", "Europe (Luxembourg)", "Europe (Malta)", "Europe (Cyprus)", "Europe (Switzerland)",
        "Europe (Portugal)", "Europe (Spain)", "Europe (Poland)", "Europe (Czechia)", "Europe (Belgium)",
        "Europe (Austria)", "Europe (Iceland)"],
    "All of Europe": EUROPE,
    "English-speaking countries": ["US", "Europe (UK)", "Europe (Ireland)", "Canada", "Australia", "New Zealand",
                                   "Singapore", "Europe (Malta)", "South Africa", "Philippines", "India"],
    "Asia-Pacific": ["Sri Lanka", "Singapore", "Australia", "New Zealand", "India", "Japan", "Hong Kong",
                     "Malaysia", "Philippines", "Indonesia", "Thailand", "Vietnam", "South Korea", "Taiwan"],
    "Middle East": ["UAE", "Qatar", "Saudi Arabia", "Israel", "Turkey", "Bahrain", "Kuwait", "Oman", "Jordan",
                    "Lebanon", "Iraq", "Iran", "Palestine", "Syria", "Yemen", "Egypt"],
    "Africa": ["South Africa", "Nigeria", "Kenya", "Egypt", "Ghana", "Morocco", "Rwanda", "Ethiopia", "Uganda",
               "Tanzania", "Tunisia", "Senegal", "Côte d'Ivoire", "Mauritius", "Zambia", "Zimbabwe", "Botswana",
               "Namibia", "Cameroon", "Algeria"],
    "Latin America & Caribbean": ["Mexico", "Brazil", "Argentina", "Chile", "Colombia", "Peru", "Ecuador",
                                  "Uruguay", "Costa Rica", "Panama", "Dominican Republic", "Guatemala", "Jamaica",
                                  "Puerto Rico", "Trinidad and Tobago", "Bolivia", "Paraguay"],
    "South & Southeast Asia": ["India", "Sri Lanka", "Pakistan", "Bangladesh", "Nepal", "Singapore", "Malaysia",
                               "Indonesia", "Thailand", "Vietnam", "Philippines", "Cambodia"],
    "East Asia": ["Japan", "South Korea", "China", "Taiwan", "Hong Kong", "Macau", "Mongolia"],
}


def _word_rx(w: str) -> str:
    """Whole-word match for plain names ('india' must not match 'Indiana'); punctuated patterns stay as they are."""
    e = re.escape(w)
    return (r"(?<![a-z])" if w[:1].isalpha() else "") + e + (r"(?![a-z])" if w[-1:].isalpha() else "")


REGION_RX = [(r, re.compile("|".join(_word_rx(w) for w in words))) for r, words in REGION_KEYWORDS]


def place_name(region: str) -> str:
    """'Europe (Sweden)' -> 'Sweden', 'US' -> 'USA' (what search sites understand as a location)."""
    m = re.fullmatch(r"Europe \((.+)\)", region)
    name = m.group(1) if m else region
    return {"UK": "United Kingdom", "US": "USA", "UAE": "United Arab Emirates", "Czechia": "Czech Republic"}.get(
        name, name)


def region_for(location: str) -> str | None:
    loc = f" {location.lower()} "
    if re.search(r"new mexico|new jersey|georgia,? (?:usa|us|united states)|\b(?:atlanta|savannah), ga\b", loc):
        return "US"
    for region, rx in REGION_RX:
        if rx.search(loc):
            return region
    for region in _prefs.get("regions", []):  # your own extra countries/cities, matched by name
        if region not in ALL_REGIONS and region.strip() and re.search(_word_rx(region.strip().lower()), loc):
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
    areas = home_areas(_prefs.get("home_country", ""))
    if areas and any(any(re.search(_word_rx(a), i.lower()) for a in areas) for i in items):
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


def _iso(dt: datetime | None) -> str | None:
    """A posting date as text for the saved job list (UTC, ISO 8601)."""
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds") if dt else None


def posted_date(job: dict) -> datetime | None:
    """When the job was posted (None when the site doesn't say)."""
    return _parse_iso(job.get("posted_at"))


def posted_label(job: dict) -> str:
    """e.g. "Posted today", "Posted 3 days ago (5 Dec 2026)"; says so when the site gave no date."""
    dt = posted_date(job)
    if dt is None:
        found = _parse_iso(job.get("found_at"))
        return f"Posting date not given (found {found:%-d %b %Y})" if found else "Posting date not given"
    days = (datetime.now(timezone.utc).date() - dt.date()).days
    when = ("today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago" if days < 60
            else f"{days // 30} months ago")
    return f"Posted {when} ({dt:%-d %b %Y})"


def _get(url: str, **params):
    r = requests.get(url, params=params or None, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r.json()


def _make_job(title, company, location, job_url, description, source, apply_url=None, locations=(), posted=None):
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
    if _prefs.get("english_only") and not works_in_english(title, description):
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
        "posted_at": _iso(posted),
    }


# --- Jobs only for people who already live / may work in the country ----------
# Applying to these from abroad is a waste: they need you to live there already, to be a citizen or permanent
# resident, to already have the right to work there, or they won't sponsor a visa.
_LIVE = r"(?:reside|residing|live|living|located|based|resident)"
_RESIDENCE_RX = re.compile(
    rf"(?:must|should|need to|required to|have to|are required to)\s+(?:already\s+|currently\s+)?(?:be\s+)?"
    rf"(?:already\s+|currently\s+|physically\s+|permanently\s+|legally\s+)?{_LIVE}\s+(?:with)?in\s+(?:the\s+)?[A-Z][\w.]+"
    rf"|(?:only|exclusively)\s+(?:open|available|considering|consider|accept\w*)\s+(?:to\s+)?"
    rf"(?:candidates|applicants|applications from|people|residents|citizens)\s+(?:who\s+(?:are|live)\s+)?"
    rf"(?:currently\s+)?(?:{_LIVE}\s+)?(?:in|of|from|within)\s+(?:the\s+)?[A-Z]"
    rf"|(?:candidates|applicants)\s+(?:must\s+be|who\s+are)\s+(?:currently\s+)?{_LIVE}\s+in\s+(?:the\s+)?[A-Z]"
    rf"|(?:limited|restricted|open\s+only)\s+to\s+(?:candidates|applicants|people|those|individuals)\s+"
    rf"(?:who\s+(?:are|live)\s+)?(?:currently\s+)?{_LIVE}\s+(?:with)?in\s"
    rf"|current(?:ly)?\s+(?:residence|residing|resident|living)\s+in\s"
    rf"|(?:already|currently)\s+(?:living|residing|based|located)\s+in\s+(?:the\s+)?\w+(?!\s+or\s+(?:be\s+)?(?:willing|happy|open))"
    rf"|local\s+(?:candidates|applicants|residents|talent)\s+only|locals\s+only"
    rf"|(?:no|not\s+(?:open|available)\s+(?:to|for))\s+(?:international|overseas|offshore)\s+(?:candidates|applicants|applications)"
    rf"|(?:we\s+)?(?:cannot|can't|can\s+not|are\s+unable\s+to|do\s+not|don't|will\s+not|won't)\s+(?:consider|accept)\s+"
    rf"(?:candidates|applicants|applications)\s+(?:from\s+)?(?:outside|abroad|overseas|based\s+outside|living\s+outside)",
    re.I)
_CITIZEN_RX = re.compile(
    r"(?:\b(?:us|u\.s\.|uk|australian|canadian|singapore(?:an)?|new\s+zealand|irish|eu|german|dutch|swedish)\s+)?"
    r"(?:citizens?(?:hip)?|nationals?)\s+(?:only|is\s+required|required|is\s+mandatory)"
    r"|(?:must|should|need\s+to|required\s+to)\s+(?:be\s+|hold\s+|have\s+)(?:a\s+|an\s+)?(?:\w+\s+){0,2}"
    r"(?:citizen|citizenship|permanent\s+resident|green\s+card|pr\s+holder)"
    r"|(?:citizens?|citizenship)\s+(?:or|and|/)\s+(?:permanent\s+residents?|green\s+card|pr\b)"
    r"|(?:singapore(?:an)?s?|citizens?)\s*(?:/|or)\s*(?:spr|pr)s?\s*(?:only|are\s+welcome|preferred)?"
    r"|(?:active|current|existing|valid)\s+(?:secret|top\s+secret|ts/sci|ts|sc|dv|nv1|nv2|baseline|public\s+trust|"
    r"security|government)\s+(?:security\s+)?clearance"
    r"|eligible\s+(?:to\s+(?:obtain|hold)|for)\s+(?:and\s+maintain\s+)?(?:an?\s+|the\s+)?(?:\w+\s+){0,2}(?:security\s+)?clearance"
    r"|(?:eu|eea)\s+citizenship\s+(?:or|and)"
    r"|(?:must|able\s+to|ability\s+to)\s+(?:be\s+able\s+to\s+)?(?:obtain|hold|maintain|be\s+eligible\s+for)\s+(?:an?\s+)?"
    r"(?:\w+\s+){0,2}(?:security\s+)?clearance",
    re.I)
_WORK_RIGHT_RX = re.compile(
    r"(?:must|should|need\s+to|required\s+to|candidates\s+(?:must|should))\s+(?:already\s+)?(?:have|hold|possess|be)\s+"
    r"(?:a\s+|an\s+|the\s+)?(?:full\s+|existing\s+|valid\s+|current\s+|unrestricted\s+|permanent\s+|legal\s+)*"
    r"(?:right\s+to\s+work|work(?:ing)?\s+rights?|work\s+authori[sz]ation|work\s+permit|authori[sz]ed\s+to\s+work|"
    r"eligible\s+to\s+work|legally\s+(?:authori[sz]ed|eligible|able)\s+to\s+work)"
    r"|(?:proof\s+of\s+|existing\s+|valid\s+|full\s+|unrestricted\s+)(?:right\s+to\s+work|work(?:ing)?\s+rights)\s+"
    r"(?:in|for)\s+(?:the\s+)?[A-Z]"
    r"|(?:currently\s+|legally\s+)*authori[sz]ed\s+to\s+work\s+(?:in|for)\s+(?:the\s+)?(?:u\.?s\.?|united|uk|eu|[a-z]+)"
    r"(?:[^.]{0,40}?(?:now\s+and\s+in\s+the\s+future|without\s+(?:visa\s+)?sponsorship|on\s+a\s+full[- ]time\s+basis))?"
    r"|(?:valid|current|existing)\s+(?:work|residence)\s+permit\s+(?:for|in)\s"
    r"|citizenship\s+or\s+(?:a\s+)?(?:valid\s+)?(?:work|residence)\s+permit"
    r"|(?:without|not\s+requir\w*|no\s+need\s+for)\s+(?:current\s+or\s+future\s+)?(?:visa\s+|employer\s+|immigration\s+)?"
    r"sponsorship(?!\s+for\s+an?\s+export)"
    r"|(?:no|not|cannot|can't|unable\s+to|do\s+not|does\s+not|don't|doesn't|will\s+not|won't|are\s+not\s+able\s+to)\s+"
    r"(?:\w+\s+){0,3}(?:offer|provide|sponsor|support|able\s+to\s+sponsor)\s+(?:\w+\s+){0,2}(?:visas?|sponsorships?|work\s+permits?)"
    r"|(?:visa\s+)?sponsorship\s+(?:is\s+)?(?:not\s+(?:available|offered|provided|possible)|unavailable)"
    r"|(?:arbeitserlaubnis|aufenthaltstitel)\s+(?:f[üu]r\s+deutschland\s+)?(?:ist\s+)?(?:erforderlich|vorausgesetzt|notwendig)"
    r"|g[üu]ltige\s+arbeitserlaubnis",
    re.I)
# Phrases that mean people from abroad ARE welcome: then visa/residence phrases nearby don't count.
_WELCOME_RX = re.compile(
    r"(?:we|will|can|happy\s+to|able\s+to|do)\s+(?:\w+\s+){0,2}(?:offer|provide|sponsor|support)\s+(?:\w+\s+){0,2}"
    r"(?:visa|sponsorship|relocation|work\s+permit)"
    r"|(?:visa\s+)?sponsorship\s+(?:is\s+)?(?:available|offered|provided|possible)"
    r"|relocation\s+(?:support|package|assistance|bonus)\s+(?:is\s+)?(?:available|offered|provided)"
    r"|or\s+(?:be\s+)?willing\s+to\s+relocate|open\s+to\s+(?:international|candidates\s+from\s+anywhere)",
    re.I)


def local_only_reason(title: str, description: str, needs_sponsorship: bool = True) -> str:
    """A short quote of the sentence that says the job is only for people who already live or may work in
    its country ('' if there is none). Sponsorship phrases only count if you need sponsorship."""
    import html as _html
    text = re.sub(r"\s+", " ", _html.unescape(f"{title}. {description or ''}"))
    welcome = bool(_WELCOME_RX.search(text))
    checks = [_RESIDENCE_RX, _CITIZEN_RX] + ([_WORK_RIGHT_RX] if needs_sponsorship else [])
    for rx in checks:
        for m in rx.finditer(text):
            around = text[max(0, m.start() - 40):m.end() + 80]
            if _WELCOME_RX.search(around) or (welcome and rx is _WORK_RIGHT_RX):
                continue
            if _OPTIONAL.search(text[m.end():m.end() + 40]):  # "...clearance preferred but not required"
                continue
            start = max(text.rfind(". ", 0, m.start()) + 2, m.start() - 90)
            if start > 0 and text[start - 1] not in " .":
                start = text.find(" ", start) + 1  # begin at a whole word
            end = text.find(". ", m.end())
            end = len(text) if end == -1 else min(end + 1, m.end() + 110)
            return text[start:end].strip()
    return ""


def is_local_only(job: dict, home_country: str = "", needs_sponsorship: bool = True) -> str:
    """local_only_reason() for a job outside your own country ('' for jobs in your country)."""
    region = job.get("search_region") or ""
    if home_country and region and place_name(region).lower() == home_country.strip().lower():
        return ""
    return local_only_reason(job.get("title", ""), job.get("description", ""), needs_sponsorship)


# --- English-only filter -----------------------------------------------------
_EN_WORDS = set("the and to of for with you your we our are is in on will be as this that or an".split())
_OTHER_WORDS = set(("und der die das mit für wir sie ist ein eine bei auf zu den von "      # German
                    "et le la les des pour avec vous nous est une dans sur du "            # French
                    "en het een van voor met wij jij zijn bij naar "                       # Dutch
                    "y el los las para con por una que del su "                            # Spanish
                    "och att för med som är vi det till av på "                            # Swedish
                    "og til med som er vi af på "                                       # Danish/Norwegian
                    "il di con che una sono della nel "                                # Italian
                    "os para uma não da em "                                 # Portuguese
                    "na dla jest się oraz "                                          # Polish
                    "ja ning sekä tai että "                                    # Estonian/Finnish
                    "az és hogy egy "                                                    # Hungarian
                    "și pentru cu este în").split())                                       # Romanian
OTHER_LANGUAGES = (r"german|deutsch|french|fran[cç]ais|dutch|nederlands|flemish|spanish|espa[nñ]ol|italian|"
                   r"portuguese|polish|swedish|danish|norwegian|finnish|estonian|latvian|lithuanian|czech|slovak|"
                   r"hungarian|romanian|bulgarian|greek|croatian|serbian|slovenian|ukrainian|russian|turkish|"
                   r"arabic|hebrew|japanese|mandarin|chinese|cantonese|korean|malay|bahasa|icelandic")
_NEEDS_LANG = re.compile(
    rf"(?:fluen\w*|native|mother tongue|business[- ]level|professional|proficien\w*|excellent|strong|"
    rf"good|full|working|(?:c1|c2|b2)(?:[- ]level)?)\s+(?:written and (?:spoken|oral)\s+|spoken and written\s+|"
    rf"command of\s+|knowledge of\s+|skills in\s+|in\s+)?(?:the\s+)?(?:english and\s+)?({OTHER_LANGUAGES})"
    rf"|(?<![a-z])({OTHER_LANGUAGES})\s+(?:\(?(?:c1|c2|b2)\)?|is (?:a )?(?:must|required|mandatory|essential)|"
    rf"(?:language )?(?:skills )?(?:required|mandatory|essential)|speaker)"
    rf"|(?:deutschkenntnisse|sprachkenntnisse|flie[sß]end(?:e|es)? deutsch|maîtrise du français)", re.I)
_OPTIONAL = re.compile(r"plus|advantage|nice to have|bonus|beneficial|desirable|preferred|asset|not required|"
                       r"helpful|welcome|is a benefit|not a must|optional", re.I)


def works_in_english(title: str, description: str) -> bool:
    """False when the posting is written in another language, or asks for another language as a requirement
    ('fluent German required', 'Dutch (C1)'); a language that is only 'a plus' is fine."""
    text = f"{title}\n{description or ''}"
    words = re.findall(r"[a-zà-ÿąćęłńóśźżčďěňřšťůžőűăâîșțäöüß]+", text.lower())
    if len(words) >= 30:
        en = sum(w in _EN_WORDS for w in words)
        other = sum(w in _OTHER_WORDS and w not in _EN_WORDS for w in words)
        if other > en:
            return False
    for m in _NEEDS_LANG.finditer(text):
        sentence_end = re.search(r"[.!?\n;]", text[m.end():])
        rest = text[m.end(): m.end() + (sentence_end.start() if sentence_end else 120)]
        if not _OPTIONAL.search(rest) and not _OPTIONAL.search(text[max(0, m.start() - 40): m.start()]):
            return False
    return True


# --- Sources -----------------------------------------------------------------
def fetch_greenhouse(board: str) -> list[dict]:
    data = _get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs", content="true")
    company = board
    jobs = []
    for j in data.get("jobs", []):
        if _too_old(_parse_iso(j.get("updated_at"))):
            continue
        posted = _parse_iso(j.get("first_published")) or _parse_iso(j.get("updated_at"))
        company = j.get("company_name") or board.title()
        offices = [o.get("name", "") for o in j.get("offices", [])]
        job = _make_job(j.get("title", ""), company, (j.get("location") or {}).get("name", ""),
                        j.get("absolute_url"), _clean_html(j.get("content", "")), "Greenhouse", locations=offices, posted=posted)
        if job:
            jobs.append(job)
    return jobs


def fetch_lever(board: str) -> list[dict]:
    data = _get(f"https://api.lever.co/v0/postings/{board}", mode="json")
    jobs = []
    for j in data:
        created = j.get("createdAt")
        posted = datetime.fromtimestamp(created / 1000, tz=timezone.utc) if created else None
        if _too_old(posted):
            continue
        cats = j.get("categories") or {}
        job = _make_job(j.get("text", ""), board.title(), cats.get("location", ""), j.get("hostedUrl"),
                        j.get("descriptionPlain", "") + "\n" + _clean_html(j.get("additionalPlain", "")),
                        "Lever", apply_url=j.get("applyUrl"), locations=cats.get("allLocations") or [], posted=posted)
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
                        j.get("descriptionPlain", ""), "Ashby", apply_url=j.get("applyUrl"), locations=others,
                        posted=_parse_iso(j.get("publishedAt")))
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
                                _clean_html(j.get("description", "")), "Adzuna", posted=_parse_iso(j.get("created")))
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
            "description": description, "source": source, "posted_at": _iso(posted)}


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
                                _clean_html(j.get("description", "")), "Arbeitnow", posted=posted)
            if job:
                jobs.append(job)
        if not (data.get("links") or {}).get("next"):
            break
        time.sleep(0.5)
    return jobs


def fetch_jooble(api_key: str) -> list[dict]:
    jobs = []
    for region in _prefs["regions"]:
        place = place_name(region)
        for q in _prefs["adzuna_queries"]:
            r = requests.post(f"https://jooble.org/api/{api_key}", json={"keywords": q, "location": place, "page": 1},
                              timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
            r.raise_for_status()
            for j in r.json().get("jobs", []):
                job = _make_job(j.get("title", ""), j.get("company") or "Unknown Company",
                                j.get("location") or place, j.get("link"), _clean_html(j.get("snippet", "")), "Jooble",
                                posted=_parse_iso(j.get("updated")))
                if job is None and classify(j.get("title", "")):
                    # Jooble locations are often just a city: trust the country we searched in.
                    job = _make_job(j.get("title", ""), j.get("company") or "Unknown Company", place,
                                    j.get("link"), _clean_html(j.get("snippet", "")), "Jooble",
                                posted=_parse_iso(j.get("updated")))
                if job:
                    job["search_region"] = region
                    jobs.append(job)
            time.sleep(0.3)
    return jobs


# --- Government job services (official public APIs) -----------------------------
def _wants(region: str) -> bool:
    return region in _prefs["regions"]


def fetch_gov_sweden() -> list[dict]:
    """Arbetsförmedlingen's open JobSearch API (no key). Many tech ads there are written in English."""
    if not _wants("Europe (Sweden)"):
        return []
    jobs = []
    since = datetime.now(timezone.utc).timestamp() - int(_prefs["max_age_days"]) * 86400
    for q in _prefs["adzuna_queries"]:
        data = _get("https://jobsearch.api.jobtechdev.se/search", q=q, limit=50,
                    **{"published-after": datetime.fromtimestamp(since).strftime("%Y-%m-%dT%H:%M:%S")})
        for j in data.get("hits", []):
            addr = j.get("workplace_address") or {}
            loc = ", ".join(x for x in (addr.get("city") or addr.get("municipality"), "Sweden") if x)
            apply = (j.get("application_details") or {}).get("url")
            job = _make_job(j.get("headline", ""), (j.get("employer") or {}).get("name") or "Unknown Company", loc,
                            j.get("webpage_url"), (j.get("description") or {}).get("text", ""),
                            "Arbetsförmedlingen (gov)", apply_url=apply,
                            posted=_parse_iso(j.get("publication_date")))
            if job:
                jobs.append(job)
        time.sleep(0.3)
    return jobs


def _ba_details(ref: str) -> dict:
    import base64
    try:
        r = requests.get("https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobdetails/"
                         + base64.b64encode(ref.encode()).decode(), timeout=TIMEOUT,
                         headers={"User-Agent": USER_AGENT, "X-API-Key": "jobboerse-jobsuche"})
        time.sleep(0.1)
        return r.json() if r.ok else {}
    except (requests.RequestException, ValueError):
        return {}


def fetch_gov_germany() -> list[dict]:
    """Bundesagentur für Arbeit job search (public API key used by its own website). Most ads are German;
    tick 'Only jobs I can do in English' to drop the ones that need German."""
    if not _wants("Europe (Germany)"):
        return []
    candidates = {}  # ref -> (search result, title, location); the same job often turns up in several searches
    for q in _prefs["adzuna_queries"]:
        r = requests.get("https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs",
                         params={"was": q, "size": 50, "angebotsart": 1,
                                 "veroeffentlichtseit": min(int(_prefs["max_age_days"]), 100)},
                         headers={"User-Agent": USER_AGENT, "X-API-Key": "jobboerse-jobsuche"}, timeout=TIMEOUT)
        r.raise_for_status()
        for j in r.json().get("ergebnisliste") or r.json().get("stellenangebote") or []:
            ref = j.get("referenznummer") or j.get("refnr")
            if not ref or ref in candidates:
                continue
            places = j.get("stellenlokationen") or [{"adresse": j.get("arbeitsort") or {}}]
            city = ((places[0] or {}).get("adresse") or {}).get("ort", "")
            title = j.get("stellenangebotsTitel") or j.get("titel") or ""
            loc = f"{city}, Germany" if city else "Germany"
            if classify(title) and region_wanted(region_for(loc)):
                candidates[ref] = (j, title, loc)
        time.sleep(0.3)

    # The search list has no description: fetch it for the jobs that match, a few at a time.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        all_details = dict(zip(candidates, pool.map(_ba_details, candidates)))
    jobs = []
    for ref, (j, title, loc) in candidates.items():
        details = all_details[ref]
        url = f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}"
        partner = details.get("allianzpartnerUrl") or j.get("externeUrl")
        if partner and not partner.startswith("http"):
            partner = f"https://{partner}"
        job = _make_job(title, j.get("firma") or "Unknown Company", loc, url,
                        _clean_html(details.get("stellenangebotsBeschreibung", "")),
                        "Bundesagentur für Arbeit (gov)", apply_url=partner or url,
                        posted=_parse_iso(j.get("aktuelleVeroeffentlichungsdatum")))
        if job:
            jobs.append(job)
    return jobs


# EURES collects the job ads of the national job services of the EU, Norway, Iceland, Switzerland and
# Liechtenstein (not the UK since Brexit).
EURES_CODES = {
    "Europe (Austria)": "at", "Europe (Belgium)": "be", "Europe (Bulgaria)": "bg", "Europe (Croatia)": "hr",
    "Europe (Cyprus)": "cy", "Europe (Czechia)": "cz", "Europe (Denmark)": "dk", "Europe (Estonia)": "ee",
    "Europe (Finland)": "fi", "Europe (France)": "fr", "Europe (Germany)": "de", "Europe (Greece)": "gr",
    "Europe (Hungary)": "hu", "Europe (Ireland)": "ie", "Europe (Italy)": "it", "Europe (Latvia)": "lv",
    "Europe (Lithuania)": "lt", "Europe (Luxembourg)": "lu", "Europe (Malta)": "mt", "Europe (Netherlands)": "nl",
    "Europe (Poland)": "pl", "Europe (Portugal)": "pt", "Europe (Romania)": "ro", "Europe (Slovakia)": "sk",
    "Europe (Slovenia)": "si", "Europe (Spain)": "es", "Europe (Sweden)": "se", "Europe (Iceland)": "is",
    "Europe (Liechtenstein)": "li", "Europe (Norway)": "no", "Europe (Switzerland)": "ch"}
_EURES_NAMES = {code.upper(): region[len("Europe ("):-1] for region, code in EURES_CODES.items()}


def fetch_gov_eures() -> list[dict]:
    """EURES job search (the public API its own website uses, no key)."""
    codes = sorted({EURES_CODES[r] for r in _prefs["regions"] if r in EURES_CODES})
    if not codes:
        return []
    # One search per country, so big job markets (Germany) don't crowd out small ones; with many countries
    # they're searched in groups to keep the number of requests reasonable.
    size = 1 if len(codes) <= 6 else 6
    groups = [codes[i:i + size] for i in range(0, len(codes), size)]
    jobs = []
    for q, group in ((q, g) for q in _prefs["adzuna_queries"] for g in groups):
        body = {"resultsPerPage": 50, "page": 1, "sortSearch": "BEST_MATCH",
                "keywords": [{"keyword": q, "specificSearchCode": "TITLE"}], "publicationPeriod": "LAST_MONTH",
                "occupationUris": [], "skillUris": [], "requiredExperienceCodes": [], "positionScheduleCodes": [],
                "sectorCodes": [], "educationAndQualificationLevelCodes": [], "positionOfferingCodes": [],
                "locationCodes": group, "euresFlagCodes": [], "otherBenefitsCodes": [], "requiredLanguages": [],
                "minNumberPost": None, "sessionId": "careerwell"}
        r = requests.post("https://europa.eu/eures/api/jv-searchengine/public/jv-search/search", json=body,
                          headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        r.raise_for_status()
        for j in r.json().get("jvs") or []:
            created = j.get("creationDate")
            posted = datetime.fromtimestamp(created / 1000, timezone.utc) if created else None
            if _too_old(posted):
                continue
            country = next(iter(j.get("locationMap") or {}), "")
            loc = _EURES_NAMES.get(country, country)
            url = f"https://europa.eu/eures/portal/jv-se/jv-details/{j.get('id')}?lang=en"
            # Many ads don't fill in the employer field: give each its own reference so different jobs with
            # the same title aren't taken for duplicates of each other.
            employer = ((j.get("employer") or {}).get("name") or "").strip()
            employer = employer or f"Employer named in the ad (ref {str(j.get('id', ''))[-6:]})"
            job = _make_job(j.get("title", ""), employer, loc, url, _clean_html(j.get("description", "")),
                            "EURES (gov)", posted=posted)
            if job:
                jobs.append(job)
        time.sleep(0.2)
    return jobs


def _jobbank_description(path: str) -> str:
    import html as _html
    try:
        r = requests.get(f"https://www.jobbank.gc.ca{path}", headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        m = re.search(r'property="description">(.*?)</', r.text, re.S)
        return _clean_html(_html.unescape(m.group(1))) if m else ""
    except requests.RequestException:
        return ""


def fetch_gov_canada() -> list[dict]:
    """Job Bank, the Government of Canada's job site (its public search pages, no key)."""
    if not _wants("Canada"):
        return []
    import html as _html
    jobs = []
    field = lambda cls, art: _html.unescape(re.sub(r"<[^>]+>|\s+", " ", (re.search(
        rf'<li class="{cls}">(.*?)</li>', art, re.S) or re.search("()", "")).group(1))).strip()
    for q in _prefs["adzuna_queries"]:
        r = requests.get("https://www.jobbank.gc.ca/jobsearch/jobsearch", params={"searchstring": q, "sort": "D"},
                         headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        r.raise_for_status()
        for art in re.findall(r"<article.*?</article>", r.text, re.S):
            m = re.search(r'href="(/jobsearch/jobposting/\d+)', art)
            title = re.search(r'<span class="noctitle">(.*?)</span>', art, re.S)
            if not m or not title:
                continue
            title = _html.unescape(re.sub(r"\s+", " ", title.group(1))).strip()
            try:
                posted = datetime.strptime(field("date", art), "%B %d, %Y").replace(tzinfo=timezone.utc)
            except ValueError:
                posted = None
            if _too_old(posted):
                continue
            city = field("location", art).replace("Location", "").strip()
            loc = f"{city}, Canada" if city else "Canada"
            if not classify(title) or not region_wanted(region_for(loc)):
                continue
            desc = _jobbank_description(m.group(1)) or f"{title} — {field('salary', art)}"
            job = _make_job(title, field("business", art) or "Unknown Company", loc,
                            f"https://www.jobbank.gc.ca{m.group(1)}", desc, "Job Bank Canada (gov)", posted=posted)
            if job:
                jobs.append(job)
        time.sleep(0.3)
    return jobs


def fetch_gov_singapore() -> list[dict]:
    """MyCareersFuture, the Singapore government's job portal (no key)."""
    if not _wants("Singapore"):
        return []
    jobs = []
    for q in _prefs["adzuna_queries"]:
        data = _get("https://api.mycareersfuture.gov.sg/v2/jobs", search=q, limit=50, page=0, sortBy="new_posting_date")
        for j in data.get("results", []):
            meta = j.get("metadata") or {}
            if _too_old(_parse_iso(meta.get("newPostingDate"))):
                continue
            company = (j.get("hiringCompany") or j.get("postedCompany") or {}).get("name") or "Unknown Company"
            url = meta.get("jobDetailsUrl") or f"https://www.mycareersfuture.gov.sg/job/{j.get('uuid')}"
            job = _make_job(j.get("title", ""), company.title(), "Singapore", url,
                            _clean_html(j.get("description", "")), "MyCareersFuture (gov)",
                            posted=_parse_iso(meta.get("newPostingDate")))
            if job:
                jobs.append(job)
        time.sleep(0.3)
    return jobs


def fetch_usajobs(api_key: str, email: str) -> list[dict]:
    """USAJOBS, the US federal government's job site (free key: https://developer.usajobs.gov/apirequest/).
    Its rules ask for the email you registered with in the User-Agent header."""
    if not _wants("US"):
        return []
    jobs = []
    headers = {"Host": "data.usajobs.gov", "User-Agent": email, "Authorization-Key": api_key}
    for q in _prefs["adzuna_queries"]:
        r = requests.get("https://data.usajobs.gov/api/search", headers=headers, timeout=TIMEOUT,
                         params={"Keyword": q, "ResultsPerPage": 50, "DatePosted": min(int(_prefs["max_age_days"]), 60)})
        r.raise_for_status()
        for item in (r.json().get("SearchResult") or {}).get("SearchResultItems", []):
            d = item.get("MatchedObjectDescriptor") or {}
            details = (d.get("UserArea") or {}).get("Details") or {}
            loc = d.get("PositionLocationDisplay") or ""
            if not region_for(loc):
                loc = f"{loc}, United States" if loc else "United States"
            job = _make_job(d.get("PositionTitle", ""), d.get("OrganizationName") or "US Government", loc,
                            d.get("PositionURI"), details.get("JobSummary", ""), "USAJOBS (gov)",
                            apply_url=(d.get("ApplyURI") or [None])[0],
                            posted=_parse_iso(d.get("PublicationStartDate")))
            if job:
                jobs.append(job)
        time.sleep(0.3)
    return jobs


# Official government job portals without an API: shown as search links in the dashboard.
GOV_PORTALS = {
    "US": [("USAJOBS", "https://www.usajobs.gov/Search/Results?k={q}")],
    "Europe (UK)": [("Civil Service Jobs", "https://www.civilservicejobs.service.gov.uk/"),
                    ("Find a job (DWP)", "https://findajob.dwp.gov.uk/search?q={q}")],
    "Europe (Ireland)": [("publicjobs.ie", "https://www.publicjobs.ie/")],
    "Europe (Germany)": [("Bundesagentur für Arbeit", "https://www.arbeitsagentur.de/jobsuche/suche?was={q}"),
                         ("service.bund.de", "https://www.service.bund.de/")],
    "Europe (Netherlands)": [("Werken voor Nederland", "https://www.werkenvoornederland.nl/")],
    "Europe (France)": [("France Travail", "https://candidat.francetravail.fr/offres/recherche?motsCles={q}"),
                        ("Choisir le service public", "https://choisirleservicepublic.gouv.fr/")],
    "Europe (Sweden)": [("Platsbanken", "https://arbetsformedlingen.se/platsbanken/annonser?q={q}")],
    "Europe (Norway)": [("arbeidsplassen.no (NAV)", "https://arbeidsplassen.nav.no/stillinger?q={q}")],
    "Europe (Denmark)": [("Jobnet", "https://job.jobnet.dk/")],
    "Europe (Finland)": [("Työmarkkinatori", "https://tyomarkkinatori.fi/")],
    "Europe (Switzerland)": [("Job-Room", "https://www.job-room.ch/")],
    "Europe (Austria)": [("AMS eJob-Room", "https://jobs.ams.at/")],
    "Europe (Poland)": [("Praca.gov.pl", "https://oferty.praca.gov.pl/")],
    "Europe (Portugal)": [("IEFP", "https://www.iefp.pt/")],
    "Europe (Luxembourg)": [("ADEM", "https://adem.public.lu/")],
    "Europe (Malta)": [("Jobsplus", "https://jobsplus.gov.mt/")],
    "Europe (Estonia)": [("Töötukassa", "https://www.tootukassa.ee/")],
    "Canada": [("Job Bank", "https://www.jobbank.gc.ca/jobsearch/jobsearch?searchstring={q}"),
               ("GC Jobs (federal)", "https://www.canada.ca/en/services/jobs/opportunities/government.html")],
    "Australia": [("APSjobs (federal)", "https://www.apsjobs.gov.au/"),
                  ("Workforce Australia", "https://www.workforceaustralia.gov.au/")],
    "New Zealand": [("jobs.govt.nz", "https://jobs.govt.nz/")],
    "Singapore": [("MyCareersFuture", "https://www.mycareersfuture.gov.sg/search?search={q}"),
                  ("Careers@Gov", "https://www.careers.gov.sg/")],
    "India": [("National Career Service", "https://www.ncs.gov.in/")],
    "Japan": [("Hello Work", "https://www.hellowork.mhlw.go.jp/")],
}
EU_PORTALS = [("EURES (EU job mobility portal)", "https://eures.europa.eu/"),
              ("EU Careers (EU institutions)", "https://eu-careers.europa.eu/")]


def gov_portals(regions: list[str], query: str = "") -> list[tuple[str, str, str]]:
    """(country, site name, URL) for the government job portals of your countries."""
    from urllib.parse import quote_plus
    out = []
    for r in regions:
        for name, url in GOV_PORTALS.get(r, []):
            out.append((place_name(r), name, url.replace("{q}", quote_plus(query))))
    if any(r in EUROPE for r in regions):
        out += [("Europe", n, u) for n, u in EU_PORTALS]
    return out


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


SHORT_SOURCE_NAMES = {"himalayas": "Himalayas", "remotive": "Remotive", "jobicy": "Jobicy",
                 "weworkremotely": "We Work Remotely", "workingnomads": "Working Nomads", "arbeitnow": "Arbeitnow",
                 "gov_sweden": "Arbetsförmedlingen (Sweden)", "gov_germany": "Bundesagentur (Germany)",
                 "gov_singapore": "MyCareersFuture (Singapore)", "gov_eures": "EURES (Europe)",
                 "gov_canada": "Job Bank (Canada)", "jooble": "Jooble", "usajobs": "USAJOBS", "adzuna": "Adzuna"}
PARALLEL_SEARCHES = 6  # sites searched at the same time (each is a different website)


def fetch_all(boards: dict | None = None, adzuna_id: str = "", adzuna_key: str = "", log=print,
              prefs: dict | None = None, sources: dict | None = None, jooble_key: str = "",
              force: bool = False, usajobs_key: str = "", usajobs_email: str = "", progress=None) -> list[dict]:
    """Collects jobs from every enabled source, several sites at a time. A failing source is skipped, never
    fatal. Key-less public APIs are checked at most every few hours (force=True ignores that).
    progress(done, total, still_running) is called, from this thread, as each site finishes."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    set_preferences(prefs)
    sources = {**DEFAULT_SOURCES, **(sources or {})}
    boards = boards or DEFAULT_BOARDS
    fetchers = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby}
    tasks = []  # (log name, name shown in the progress bar, function)

    for name, fn in (("himalayas", fetch_himalayas), ("remotive", fetch_remotive), ("jobicy", fetch_jobicy),
                     ("weworkremotely", fetch_weworkremotely), ("workingnomads", fetch_workingnomads),
                     ("arbeitnow", fetch_arbeitnow), ("gov_sweden", fetch_gov_sweden),
                     ("gov_germany", fetch_gov_germany), ("gov_singapore", fetch_gov_singapore),
                     ("gov_eures", fetch_gov_eures), ("gov_canada", fetch_gov_canada)):
        if not sources.get(name):
            continue
        if not force and _recently_fetched(name):
            log(f"  {name:10} checked less than {MIN_HOURS_BETWEEN_FETCHES}h ago — skipped")
            continue
        tasks.append((name, SHORT_SOURCE_NAMES[name], fn))

    jooble_key = jooble_key or os.environ.get("JOOBLE_API_KEY", "")
    if sources.get("jooble") and jooble_key:
        tasks.append(("jooble", "Jooble", lambda: fetch_jooble(jooble_key)))
    elif sources.get("jooble"):
        log("  jooble     skipped (no API key set)")

    usajobs_key = usajobs_key or os.environ.get("USAJOBS_API_KEY", "")
    usajobs_email = usajobs_email or os.environ.get("USAJOBS_EMAIL", "")
    if sources.get("usajobs") and "US" in _prefs["regions"]:
        if usajobs_key and usajobs_email:
            tasks.append(("usajobs", "USAJOBS", lambda: fetch_usajobs(usajobs_key, usajobs_email)))
        else:
            log("  usajobs    skipped (no API key / email set)")

    if not sources.get("company_boards"):
        boards = {}
    for kind, names in boards.items():
        for name in names:
            tasks.append((f"{kind:10} {name.strip():18}", f"{name.strip()} ({kind.title()})",
                          lambda f=fetchers[kind], n=name.strip(): f(n)))

    if sources.get("linkedin") and _prefs["regions"]:
        if not force and _recently_fetched("linkedin"):
            log(f"  linkedin   checked less than {MIN_HOURS_BETWEEN_FETCHES}h ago — skipped")
        else:
            tasks.append(("linkedin", "LinkedIn", fetch_linkedin))

    adzuna_id = adzuna_id or os.environ.get("ADZUNA_APP_ID", "")
    adzuna_key = adzuna_key or os.environ.get("ADZUNA_APP_KEY", "")
    if not sources.get("adzuna"):
        pass
    elif adzuna_id and adzuna_key:
        tasks.append(("adzuna", "Adzuna", lambda: fetch_adzuna(adzuna_id, adzuna_key)))
    else:
        log("  adzuna     skipped (no API key set)")

    results = {}  # task index -> jobs, so the combined list keeps the same order whatever finishes first
    running = {t[1] for t in tasks}
    if progress:
        progress(0, len(tasks), sorted(running))
    with ThreadPoolExecutor(max_workers=PARALLEL_SEARCHES) as pool:
        futures = {pool.submit(fn): (i, name, label) for i, (name, label, fn) in enumerate(tasks)}
        for done, fut in enumerate(as_completed(futures), 1):
            i, name, label = futures[fut]
            try:
                results[i] = fut.result()
                log(f"  {name:10} {len(results[i])} matching")
            except Exception as e:
                log(f"  [Warning] {name.strip()} skipped: {str(e)[:100]}")
            running.discard(label)
            if progress:
                progress(done, len(tasks), sorted(running))

    seen, unique = set(), []
    for i in sorted(results):
        for j in results[i]:
            if j["job_url"] and j["job_url"] not in seen:
                seen.add(j["job_url"])
                unique.append(j)
    return unique


# --- Where automation is allowed --------------------------------------------
MANUAL_ONLY_DOMAINS = ("linkedin.com", "indeed.", "glassdoor.", "ziprecruiter.", "monster.", "seek.com",
                       "jobstreet.", "naukri.",
                       # government portals: applying needs your own government login (Login.gov, Singpass, ...)
                       "usajobs.gov", "mycareersfuture.gov.sg", "arbeitsagentur.de", "arbetsformedlingen.se",
                       "europa.eu", "jobbank.gc.ca")


# --- LinkedIn ----------------------------------------------------------------------
# LinkedIn's terms forbid automated searching, so this is off unless you turn it on. It uses LinkedIn's public
# job search (no login, so your account isn't involved) and keeps the number of requests low: one search per
# country with all your job titles, and a job's description only when you make a CV for it. LinkedIn still
# blocks searches from your connection for a while if they come too often.
LINKEDIN_SOURCE = "LinkedIn (found automatically)"
LINKEDIN_PER_COUNTRY = 30


def _text(v) -> str:
    return "" if v is None or v != v else str(v).strip()  # v != v: pandas' empty value (NaN)


def fetch_linkedin() -> list[dict]:
    import logging
    from datetime import date
    from jobspy import scrape_jobs
    logging.getLogger("JobSpy:Linkedin").setLevel(logging.CRITICAL)
    query = " OR ".join(f'"{q}"' for q in _prefs["adzuna_queries"])
    regions = [r for r in _prefs["regions"] if r != "Remote"]
    jobs, empty = [], 0
    for n, region in enumerate(regions):
        if n:
            time.sleep(2)  # spread the searches out a little
        df = scrape_jobs(site_name=["linkedin"], search_term=query, location=place_name(region),
                         results_wanted=LINKEDIN_PER_COUNTRY, hours_old=int(_prefs["max_age_days"]) * 24, verbose=0)
        if df.empty:
            empty += 1
            continue
        for _, r in df.iterrows():
            title, url = _text(r.get("title")), linkedin_job_url(_text(r.get("job_url")))
            category = classify(title)
            if not category or not url or (_prefs.get("english_only") and not works_in_english(title, "")):
                continue
            d = r.get("date_posted")
            posted = datetime(d.year, d.month, d.day, tzinfo=timezone.utc) if isinstance(d, date) else None
            jobs.append({"title": title, "company": _text(r.get("company")) or "Unknown Company",
                         "location": _text(r.get("location")) or place_name(region), "search_region": region,
                         "target_category": category, "job_url": url, "apply_url": url, "description": "",
                         "source": LINKEDIN_SOURCE, "posted_at": _iso(posted)})
    if regions and empty == len(regions):
        raise RuntimeError("LinkedIn returned no jobs: it is probably blocking searches from your internet "
                           "connection for now. Try again in a few hours.")
    return jobs


def linkedin_description(job_url: str) -> str:
    """One LinkedIn job's description from its public page ("" if LinkedIn doesn't give it)."""
    m = re.search(r"/jobs/view/(\d+)", linkedin_job_url(job_url))
    if not m:
        return ""
    try:
        r = requests.get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{m.group(1)}",
                         headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                                                "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"}, timeout=TIMEOUT)
    except requests.RequestException:
        return ""
    body = re.search(r'show-more-less-html__markup[^>]*>(.*?)</div>', r.text, re.S) if r.ok else None
    return _clean_html(body.group(1)) if body else ""


LINKEDIN_POSTED = {"Last 24 hours": "r86400", "Last 3 days": "r259200", "Last week": "r604800",
                   "Last month": "r2592000"}


def linkedin_search_url(query: str, place: str = "", posted: str = "Last week", remote: bool = False) -> str:
    """A LinkedIn job search (newest first) to open in your browser. Nothing is fetched from LinkedIn."""
    from urllib.parse import urlencode
    params = {"keywords": query, "location": place or "Worldwide", "sortBy": "DD"}
    if LINKEDIN_POSTED.get(posted):
        params["f_TPR"] = LINKEDIN_POSTED[posted]
    if remote:
        params["f_WT"] = "2"
    return "https://www.linkedin.com/jobs/search/?" + urlencode(params)


def linkedin_job_url(url: str) -> str:
    """The clean link of a LinkedIn job, from a link to the job or to a search with that job open
    (…/jobs/view/123…, …?currentJobId=123…)."""
    m = re.search(r"(?:/jobs/view/(?:[^/?#]*-)?|currentJobId=)(\d{6,})", url or "")
    return f"https://www.linkedin.com/jobs/view/{m.group(1)}/" if m else (url or "").strip()


def is_manual_only(url: str) -> bool:
    """True for job boards whose terms forbid bots: apply there yourself."""
    host = re.sub(r"^https?://", "", (url or "").lower()).split("/")[0]
    return any(d in host for d in MANUAL_ONLY_DOMAINS)
