"""Converts your salary (saved in one currency) into the currency a job / question uses."""
import json
import math
import os
import re
import time

RATES_FILE = ".rates_cache.json"
RATES_URL = "https://open.er-api.com/v6/latest/USD"  # free, no key, updated daily

# Country / place words -> currency (checked against the question first, then the job's location).
COUNTRY_CURRENCY = [
    (r"united kingdom|\buk\b|england|scotland|wales|london|manchester|edinburgh|belfast", "GBP"),
    (r"ireland|dublin|germany|berlin|munich|hamburg|france|paris|netherlands|amsterdam|spain|madrid|barcelona|"
     r"italy|milan|rome|portugal|lisbon|belgium|brussels|austria|vienna|finland|helsinki|greece|athens|estonia|"
     r"latvia|lithuania|slovakia|slovenia|luxembourg|malta|cyprus|croatia|\beu\b|europe", "EUR"),
    (r"switzerland|zurich|geneva", "CHF"),
    (r"sweden|stockholm", "SEK"), (r"norway|oslo", "NOK"), (r"denmark|copenhagen", "DKK"),
    (r"poland|warsaw|krakow", "PLN"), (r"czech|prague", "CZK"), (r"romania|bucharest", "RON"),
    (r"hungary|budapest", "HUF"), (r"bulgaria|sofia", "BGN"), (r"iceland|reykjav", "ISK"),
    (r"serbia|belgrade", "RSD"), (r"ukraine|kyiv|kiev|lviv", "UAH"), (r"turkey|türkiye|istanbul|ankara", "TRY"),
    (r"qatar|doha", "QAR"), (r"nigeria|lagos|abuja", "NGN"), (r"kenya|nairobi", "KES"), (r"ghana|accra", "GHS"),
    (r"egypt|cairo", "EGP"), (r"morocco|casablanca|rabat", "MAD"), (r"thailand|bangkok", "THB"),
    (r"south korea|seoul", "KRW"), (r"china|beijing|shanghai|shenzhen", "CNY"), (r"taiwan|taipei", "TWD"),
    (r"argentina|buenos aires", "ARS"), (r"chile\b|santiago de chile", "CLP"), (r"colombia|bogot|medell", "COP"),
    (r"\bperu\b|lima, peru", "PEN"), (r"nepal|kathmandu", "NPR"), (r"kazakhstan|almaty|astana", "KZT"),
    (r"canada|toronto|vancouver|montreal|ottawa|calgary", "CAD"),
    (r"australia|sydney|melbourne|brisbane|perth", "AUD"), (r"new zealand|auckland|wellington", "NZD"),
    (r"singapore", "SGD"), (r"india|bangalore|bengaluru|mumbai|delhi|hyderabad|pune|chennai", "INR"),
    (r"sri lanka|colombo", "LKR"), (r"japan|tokyo", "JPY"), (r"united arab emirates|\buae\b|dubai|abu dhabi", "AED"),
    (r"saudi|riyadh", "SAR"), (r"israel|tel aviv", "ILS"), (r"malaysia|kuala lumpur", "MYR"),
    (r"hong kong", "HKD"), (r"south africa|cape town|johannesburg", "ZAR"), (r"brazil|sao paulo", "BRL"),
    (r"mexico", "MXN"), (r"philippines|manila", "PHP"), (r"indonesia|jakarta", "IDR"), (r"vietnam", "VND"),
    (r"pakistan|karachi|lahore", "PKR"), (r"bangladesh|dhaka", "BDT"),
    (r"united states|\busa?\b|new york|san francisco|seattle|austin|boston|chicago|remote - us|, [a-z]{2}$", "USD"),
]
SYMBOLS = [("£", "GBP"), ("€", "EUR"), ("₹", "INR"), ("¥", "JPY"), ("₱", "PHP"), ("zł", "PLN"), ("chf", "CHF"),
           ("a$", "AUD"), ("au$", "AUD"), ("c$", "CAD"), ("ca$", "CAD"), ("s$", "SGD"), ("nz$", "NZD"),
           ("rs.", "LKR")]
CODES = {"USD", "GBP", "EUR", "CHF", "SEK", "NOK", "DKK", "PLN", "CZK", "RON", "HUF", "CAD", "AUD", "NZD", "SGD",
         "INR", "LKR", "JPY", "AED", "SAR", "ILS", "MYR", "HKD", "ZAR", "BRL", "MXN", "PHP", "IDR", "VND", "PKR", "BDT", "BGN", "ISK", "RSD", "UAH", "TRY", "QAR",
         "NGN", "KES", "GHS", "EGP", "MAD", "THB", "KRW", "CNY", "TWD", "ARS", "CLP", "COP", "PEN", "NPR", "KZT"}


def _rates() -> dict:
    """USD-based rates, cached for a day. Returns {} if offline and nothing cached."""
    cached = {}
    try:
        with open(RATES_FILE) as f:
            cached = json.load(f)
        if time.time() - cached.get("fetched", 0) < 24 * 3600:
            return cached["rates"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        import requests
        data = requests.get(RATES_URL, timeout=10).json()
        if data.get("result") == "success":
            with open(RATES_FILE, "w") as f:
                json.dump({"fetched": time.time(), "rates": data["rates"]}, f)
            return data["rates"]
    except Exception:
        pass
    return cached.get("rates", {})


def convert(amount: float, from_cur: str, to_cur: str) -> float | None:
    if from_cur == to_cur:
        return amount
    r = _rates()
    if from_cur not in r or to_cur not in r:
        return None
    return amount / r[from_cur] * r[to_cur]


def _currency_in(text: str) -> str | None:
    t = (text or "").lower()
    for code in re.findall(r"\b([a-z]{3})\b", t):
        if code.upper() in CODES:
            return code.upper()
    for sym, cur in SYMBOLS:
        if sym in t:
            return cur
    return None


def target_currency(question: str, job: dict, fallback: str) -> str:
    """Currency the answer should be in: named in the question > the job's country > your own currency."""
    cur = _currency_in(question)
    if cur:
        return cur
    place = " ".join(str((job or {}).get(k, "")) for k in ("location", "search_region")).lower()
    has_dollar = "$" in (question or "")
    for pattern, c in COUNTRY_CURRENCY:
        if re.search(pattern, (question or "").lower()) or re.search(pattern, place):
            return c
    return "USD" if has_dollar else fallback


def round_nicely(x: float) -> int:
    """3 significant figures: 88,431 -> 88,400; 26,612,345 -> 26,600,000."""
    if x <= 0:
        return 0
    step = 10 ** max(0, int(math.log10(x)) - 2)
    return int(round(x / step) * step)


def parse_amount(text: str) -> float | None:
    m = re.search(r"(\d[\d,\.]*)\s*(k|m)?\b", str(text or "").lower())
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return n * {"k": 1e3, "m": 1e6}.get(m.group(2) or "", 1)


def period_factor(question: str) -> float:
    q = (question or "").lower()
    if re.search(r"per hour|hourly|/ ?h(ou)?r\b", q):
        return 1 / 2080
    if re.search(r"per month|monthly|/ ?month", q):
        return 1 / 12
    return 1.0


def localise(answer: str, question: str, job: dict, home_currency: str = "USD",
             numeric: bool = False) -> tuple[str, str]:
    """Returns (answer in the job's currency, note). numeric=True gives digits only (for number boxes)."""
    amount = parse_amount(answer)
    if amount is None:
        return answer, ""
    target = target_currency(question, job, home_currency)
    converted = convert(amount, home_currency, target)
    if converted is None:
        return answer, f"no exchange rate for {target}, kept {home_currency}"
    value = round_nicely(converted * period_factor(question))
    note = "" if target == home_currency else f"{home_currency} {amount:,.0f} → {target} {value:,}"
    if numeric or re.fullmatch(r"[\d,\.\s]+[km]?", str(answer).strip().lower()):
        return str(value), note
    period = "per hour" if period_factor(question) < 1 / 100 else "per month" if period_factor(question) < 1 else "per year"
    return f"{target} {value:,} {period}", note


def pick_band(options: list[str], answer: str, question: str, job: dict, home_currency: str = "USD") -> str | None:
    """For salary-range dropdowns: the option whose range contains your (converted) expectation."""
    amount = parse_amount(answer)
    if amount is None:
        return None
    target = _currency_in(" ".join(options)) or target_currency(question, job, home_currency)
    value = convert(amount, home_currency, target)
    if value is None:
        return None
    value *= period_factor(question)
    best = None
    for o in options:
        nums = [parse_amount(x) for x in re.findall(r"\d[\d,\.]*\s*[km]?", o.lower())]
        nums = [n for n in nums if n]
        if len(nums) >= 2 and nums[0] <= value <= nums[1]:
            return o
        if len(nums) == 1 and re.search(r"\+|above|over|more than", o.lower()) and value >= nums[0]:
            best = o
        if len(nums) == 1 and re.search(r"under|below|less than|up to", o.lower()) and value <= nums[0]:
            best = best or o
    return best
