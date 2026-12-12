import os
import sys
import json
import re
import time
import subprocess
from datetime import datetime, timezone


def _load_env_file(path: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    """Loads KEY=value lines from .env (git-ignored) into the environment. Real environment variables win."""
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key, value = key.strip(), value.strip().strip('"').strip("'")
                if key and value and not os.environ.get(key):
                    os.environ[key] = value
    except OSError:
        pass


_load_env_file()

import job_sources
import screening
import salary
import memory
from pdf_export import docx_to_pdf, pdf_path_for  # noqa: F401  (pdf_path_for is used by app.py)
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt
from playwright.sync_api import sync_playwright

# --- Optional Gemini setup -------------------------------------------------
# Gemini is NOT required. If the SDK or an API key is missing, or the API is
# overloaded (503) / rate-limited (429), CV tailoring falls back to an offline
# keyword-matching method so the app keeps working.
#   USE_GEMINI=0           -> never call Gemini
#   GEMINI_MODELS=a,b,c    -> models to try in order (fallbacks on overload)
try:
    from google import genai
    from google.genai import errors as genai_errors
except ImportError:
    genai = None
    genai_errors = None

GEMINI_MODELS = [
    m.strip() for m in os.environ.get(
        "GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite,gemini-3.7-flash,gemini-3.1-flash-lite"
    ).split(",") if m.strip()
]
GEMINI_TIMEOUT_SECONDS = int(os.environ.get("GEMINI_TIMEOUT_SECONDS", "15"))          # per request
GEMINI_TOTAL_BUDGET_SECONDS = int(os.environ.get("GEMINI_TOTAL_BUDGET_SECONDS", "30"))  # whole CV, then offline

_client = None
LAST_TAILOR_SOURCE = None  # "gemini:<model>" or "offline", for the UI to display


def gemini_available() -> bool:
    if os.environ.get("USE_GEMINI", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    return genai is not None and bool(
        os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    )


def _get_client():
    global _client
    if _client is None:
        # Disable the SDK's own long retry loop; we handle retries + model fallback ourselves.
        try:
            _client = genai.Client(
                http_options=genai.types.HttpOptions(
                    timeout=GEMINI_TIMEOUT_SECONDS * 1000,  # milliseconds; stops a slow model from hanging the app
                    retry_options=genai.types.HttpRetryOptions(attempts=1),
                )
            )
        except Exception:
            _client = genai.Client()
    return _client

# --- Your personal details live in profile.json (git-ignored). See profile.example.json. ---
PROFILE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "profile.json")
_EMPTY_PROFILE = {
    "contact": {"full_name": "", "first_name": "", "last_name": "", "email": "", "phone": "", "location": "",
                "linkedin": "", "github": "", "portfolio": "", "current_company": "", "cv_contact_line": ""},
    "cv": {"experience": [], "projects": [], "education": [], "certifications": []},
    "story": {"summary_intro": "", "projects_line": "", "mobile_focus": "", "security_focus": "",
              "facts_to_keep": "", "why_us_answer": "", "about_me_answer": ""},
    "screening_defaults": {},
}


def load_profile() -> dict:
    try:
        with open(PROFILE_FILE) as f:
            data = json.load(f)
    except FileNotFoundError:
        print("[Profile] No profile yet: fill in your details on the setup page (or ⚙️ Settings → 👤 Profile & CV).")
        data = {}
    except ValueError as e:
        print(f"[Profile] profile.json is not valid JSON ({e}); using empty details.")
        data = {}
    return {section: ({**default, **data.get(section, {})} if isinstance(default, dict) else data.get(section, default))
            for section, default in _EMPTY_PROFILE.items()}


PROFILE = load_profile()


def profile_ready() -> bool:
    """True once your name and email are filled in (in the dashboard or profile.json)."""
    return bool(PROFILE["contact"].get("full_name") and PROFILE["contact"].get("email"))


def save_profile(contact: dict | None = None, story: dict | None = None):
    """Saves your details to profile.json (git-ignored) and updates the running app in place."""
    try:
        with open(PROFILE_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if contact is not None:
        c = {**PROFILE["contact"], **contact}
        parts = c.get("full_name", "").split()
        if parts and not contact.get("first_name"):
            c["first_name"], c["last_name"] = parts[0], " ".join(parts[1:])
        c["cv_contact_line"] = " | ".join(x for x in (c.get("location"), c.get("phone"), c.get("email")) if x)
        PROFILE["contact"].update(c)
    if story is not None:
        PROFILE["story"].update(story)
    data.update({"contact": PROFILE["contact"], "story": PROFILE["story"]})
    data.setdefault("cv", PROFILE["cv"])
    data.setdefault("screening_defaults", PROFILE["screening_defaults"])
    with open(PROFILE_FILE, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def set_env_key(name: str, value: str):
    """Saves an API key to .env (git-ignored, stays on this computer) and uses it straight away."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        lines = open(path).read().splitlines()
    except OSError:
        lines = []
    lines = [l for l in lines if not l.strip().startswith(f"{name}=")]
    if value:
        lines.append(f"{name}={value}")
        os.environ[name] = value
    else:
        os.environ.pop(name, None)
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    global _client
    _client = None  # a new key needs a new client


def open_file(path: str, reveal: bool = False):
    """Opens a file (or shows it in its folder) on macOS, Windows or Linux."""
    path = os.path.abspath(path)
    try:
        if sys.platform == "darwin":
            subprocess.run(["open", "-R", path] if reveal else ["open", path], check=False)
        elif os.name == "nt":
            if reveal:
                subprocess.run(["explorer", "/select,", path], check=False)
            else:
                os.startfile(path)  # noqa: (Windows only)
        else:
            subprocess.run(["xdg-open", os.path.dirname(path) if reveal else path], check=False)
    except OSError:
        pass
CANDIDATE_PROFILE = PROFILE["contact"]
STORY = PROFILE["story"]
screening.DEFAULT_PROFILE.update({k: v for k, v in PROFILE["screening_defaults"].items() if v != ""})
screening.STORY = STORY

BASE_CV_PATH = "base_cv.docx"
SEEN_JOBS_FILE = "seen_jobs.json"
PENDING_JOBS_FILE = "pending_jobs.json"

def ensure_base_cv_exists():
    """Creates base_cv.docx from your CV details if it does not already exist."""
    if os.path.exists(BASE_CV_PATH):
        return

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    c, cv = CANDIDATE_PROFILE, PROFILE["cv"]
    doc.add_heading(c["full_name"] or "Your Name", level=0)
    links = " | ".join(f"{label}: {c[k]}" for label, k in (("Portfolio", "portfolio"), ("LinkedIn", "linkedin"),
                                                            ("GitHub", "github")) if c.get(k))
    doc.add_paragraph("\n".join(x for x in (c.get("cv_contact_line", ""), links) if x))

    doc.add_heading("Professional Summary", level=1)
    doc.add_paragraph("{{SUMMARY}}")

    doc.add_heading("Technical Skills", level=1)
    doc.add_paragraph("{{SKILLS}}")

    doc.add_heading("Experience", level=1)
    for title, desc in cv["experience"]:
        p = doc.add_paragraph()
        p.add_run(title).bold = True
        p.add_run(f"\n{desc}")

    doc.add_heading("Projects", level=1)
    for title, desc in cv["projects"]:
        p = doc.add_paragraph()
        p.add_run(title).bold = True
        p.add_run(f" — {desc}")

    doc.add_heading("Education", level=1)
    doc.add_paragraph("\n".join(cv["education"]))

    doc.add_heading("Certifications", level=1)
    doc.add_paragraph("\n".join(f"• {x}" for x in cv["certifications"]))

    doc.save(BASE_CV_PATH)
    print(f"Created {BASE_CV_PATH} from your CV profile.")

APP_SETTINGS_FILE = "app_settings.json"

def demo_job(prefs: dict | None = None) -> dict:
    """A sample job for the CV preview, built from the first kind of job in your preferences."""
    tracks = (prefs or {}).get("tracks") or []
    if not tracks:
        return DEMO_JOB
    t = tracks[0]
    words = ", ".join(t.get("keywords", [])[:6])
    return {"title": t["name"], "company": "Demo Company",
            "description": f"We are hiring a {t['name']} to join our growing team. You will work with colleagues "
                           f"across the business. Experience with {words or t['name']} is a plus. "
                           "Good communication and a willingness to learn are essential."}


DEMO_JOB = {
    "title": "SOC Analyst",
    "company": "Demo Company",
    "description": ("We are hiring a Junior SOC Analyst to monitor SIEM alerts, triage security incidents, "
                    "support incident response, perform log analysis on Linux systems and write Python scripts "
                    "to automate detection. Knowledge of digital forensics and the OWASP Top 10 is a plus."),
}


# --- Application tracker ---------------------------------------------------------
TRACKER_FILE = "applications.json"
STATUSES = ["To confirm", "Applied", "Interviewing", "Offer", "Rejected", "Withdrawn", "Not applied"]


def job_key(company: str, title: str) -> str:
    """Same job seen on two sites -> same key (company + title, ignoring case/punctuation/'Inc.' etc.)."""
    c = re.sub(r"\b(inc|llc|ltd|limited|gmbh|corp|corporation|co|plc|pvt|private)\b|[^a-z0-9]", "", (company or "").lower())
    t = re.sub(r"\(.*?\)|[^a-z0-9]", "", (title or "").lower())
    return f"{c}|{t}"


def load_tracker() -> list[dict]:
    try:
        with open(TRACKER_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return _import_old_log()


def save_tracker(entries: list[dict]):
    with open(TRACKER_FILE, "w") as f:
        json.dump(entries, f, indent=2)


def _import_old_log() -> list[dict]:
    """First run: bring in applications recorded before the tracker existed."""
    entries = []
    try:
        old = json.load(open(APPLICATIONS_LOG_FILE))
    except (OSError, ValueError, NameError):
        return entries
    for e in old:
        url = e.get("job_url", "")
        title, company = "(unknown role)", re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
        m = re.search(r"greenhouse\.io/([^/]+)/jobs/(\d+)", url)
        if m:
            company = m.group(1).title()
            try:
                import requests
                title = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{m.group(1)}/jobs/{m.group(2)}",
                                     timeout=10).json().get("title", title)
            except Exception:
                pass
        entries.append({"date": e.get("time", "")[:10], "company": company, "title": title, "location": "",
                        "source": "", "job_url": url, "cv": e.get("cv", ""),
                        "status": "Applied" if e.get("outcome") == "submitted" else "To confirm",
                        "notes": f"Imported: {e.get('outcome', '')}"[:200]})
    if entries:
        save_tracker(entries)
    return entries


def _short_path(path: str) -> str:
    """Applications/Acme/Engineer/Your_Name_CV.docx (relative to the app folder when inside it)."""
    if not path:
        return ""
    rel = os.path.relpath(os.path.abspath(path))
    return os.path.basename(path) if rel.startswith("..") else rel


def record_application(job: dict, cv_path: str, status: str, notes: str = ""):
    """Adds (or updates) a job in the tracker."""
    entries = load_tracker()
    key = job_key(job.get("company", ""), job.get("title", ""))
    entry = next((e for e in entries if e["job_url"] == job.get("job_url")
                  or job_key(e["company"], e["title"]) == key), None)
    if entry is None:
        entry = {"date": time.strftime("%Y-%m-%d"), "company": job.get("company", ""), "title": job.get("title", ""),
                 "location": job.get("location", ""), "source": job.get("source", ""),
                 "job_url": job.get("job_url", ""), "cv": _short_path(cv_path), "status": status,
                 "notes": notes}
        entries.append(entry)
    else:
        if STATUSES.index(status) < len(STATUSES) and entry["status"] in ("To confirm", "Not applied"):
            entry["status"] = status
        if notes:
            entry["notes"] = (entry.get("notes", "") + " | " + notes).strip(" |")[:500]
    save_tracker(entries)


def already_handled(job: dict, seen_urls: set, tracker_keys: set) -> bool:
    """True if you've applied to / dismissed this job before, even if it shows up on another site."""
    return (job.get("job_url") in seen_urls or job.get("apply_url") in seen_urls
            or job_key(job.get("company", ""), job.get("title", "")) in tracker_keys)


UNFINISHED = "To confirm"  # started but not submitted: the job stays in New jobs until you finish or dismiss it


def handled_sets() -> tuple[set, set]:
    """(urls, company|title keys) of every job you've applied to or dismissed. Applications you started
    but didn't finish ('To confirm') don't count, so those jobs stay in New jobs."""
    tracker = [e for e in load_tracker() if e.get("status") != UNFINISHED]
    urls = set(load_seen_jobs()) | {e.get("job_url") for e in tracker if e.get("job_url")}
    keys = {job_key(e.get("company", ""), e.get("title", "")) for e in tracker}
    return urls, keys


def unfinished_keys() -> dict:
    """company|title key -> tracker entry, for applications you started but haven't finished."""
    return {job_key(e.get("company", ""), e.get("title", "")): e for e in load_tracker() if e.get("status") == UNFINISHED}


def mark_applied(job: dict):
    """You finished applying yourself: record it as Applied and take it out of New jobs."""
    record_application(job, "", "Applied", "Marked as applied by you")
    seen = load_seen_jobs()
    seen.add(job.get("job_url"))
    save_seen_jobs(seen)
    save_pending_jobs([j for j in load_pending_jobs() if j.get("job_url") != job.get("job_url")])


def restore_unfinished() -> int:
    """Puts applications you started but didn't finish back into New jobs (they used to be removed as soon as
    you clicked Approve). Uses the saved job details when there are any. Returns how many came back."""
    pending = load_pending_jobs()
    pending_urls = {j.get("job_url") for j in pending}
    pending_keys = {job_key(j.get("company", ""), j.get("title", "")) for j in pending}
    saved = {}
    for f in ("pending_jobs.backup.json",):
        try:
            saved.update({j["job_url"]: j for j in json.load(open(f)) if j.get("job_url")})
        except (OSError, ValueError, TypeError):
            pass
    seen = load_seen_jobs()
    back = 0
    for e in load_tracker():
        url, key = e.get("job_url", ""), job_key(e.get("company", ""), e.get("title", ""))
        if e.get("status") != UNFINISHED or not url or url.startswith("manual:") or url in pending_urls \
                or key in pending_keys:
            continue
        job = saved.get(url) or {"title": e.get("title", ""), "company": e.get("company", ""),
                                 "location": e.get("location", "") or "N/A", "search_region": "N/A",
                                 "target_category": "N/A", "job_url": url, "apply_url": url, "description": "",
                                 "source": e.get("source", "") or "Restored"}
        pending.append(job)
        pending_urls.add(url)
        pending_keys.add(key)
        seen.discard(url)
        back += 1
    if back:
        save_seen_jobs(seen)
        save_pending_jobs(pending)
    return back


def prune_pending_jobs() -> int:
    """Removes queued jobs you've already applied to / dismissed, and duplicates of the same job
    from other sites. Returns how many were removed."""
    pending = load_pending_jobs()
    urls, keys = handled_sets()
    kept, kept_keys = [], set()
    for job in pending:
        key = job_key(job.get("company", ""), job.get("title", ""))
        if already_handled(job, urls, keys) or key in kept_keys:
            continue
        kept.append(job)
        kept_keys.add(key)
    if len(kept) != len(pending):
        save_pending_jobs(kept)
    return len(pending) - len(kept)


def job_matches_preferences(job: dict, prefs: dict | None) -> bool:
    """Used to tidy the queue after you change your job preferences."""
    job_sources.set_preferences(prefs)
    return (bool(job_sources.classify(job.get("title", ""))) and job_sources.region_wanted(job.get("search_region"))
            and (not (prefs or {}).get("english_only")
                 or job_sources.works_in_english(job.get("title", ""), job.get("description", ""))))


def load_app_settings() -> dict:
    try:
        with open(APP_SETTINGS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_app_settings(settings: dict):
    with open(APP_SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=2)


def save_uploaded_cv(data: bytes) -> list[str]:
    """Makes an uploaded Word CV your base CV (the old one is kept as base_cv.backup.docx).
    Returns tips about anything that will make tailoring weaker. Raises ValueError if it isn't a .docx."""
    import io
    import shutil
    try:
        doc = Document(io.BytesIO(data))
    except Exception:
        raise ValueError("That file isn't a Word .docx CV. Save it as .docx (Word, Pages or Google Docs: "
                         "File → Download/Export → .docx) and try again.")
    if os.path.exists(BASE_CV_PATH):
        shutil.copyfile(BASE_CV_PATH, BASE_CV_BACKUP_PATH)
    with open(BASE_CV_PATH, "wb") as f:
        f.write(data)
    tips = []
    paras = doc.paragraphs
    if not _find_summary_paragraphs(paras):
        tips.append("No **Summary / Profile** section found: add one so it can be tailored to each job.")
    if not _find_skills_paragraphs(paras):
        tips.append("No **Skills** section found: add one (comma-separated skills) so the most relevant "
                    "skills can be moved to the front for each job.")
    return tips


def read_cv_paragraphs(path: str) -> list[tuple[str, bool]]:
    """(text, is_heading) for each non-empty paragraph, for previewing a CV in the UI."""
    return [(p.text, _is_heading(p)) for p in Document(path).paragraphs if p.text.strip()]


def send_macos_notification(title: str, subtitle: str, message: str):
    """Triggers a native macOS banner notification via osascript (other systems: printed only)."""
    if sys.platform != "darwin":
        print(f"{title}: {subtitle} — {message}")
        return
    safe_title = title.replace('"', '\\"')
    safe_subtitle = subtitle.replace('"', '\\"')
    safe_message = message.replace('"', '\\"')
    
    script = f'display notification "{safe_message}" with title "{safe_title}" subtitle "{safe_subtitle}" sound name "Glass"'
    subprocess.run(["osascript", "-e", script], check=False)

def load_seen_jobs() -> set:
    if os.path.exists(SEEN_JOBS_FILE):
        with open(SEEN_JOBS_FILE, "r") as f:
            return set(json.load(f))
    return set()

def save_seen_jobs(seen_urls: set):
    with open(SEEN_JOBS_FILE, "w") as f:
        json.dump(list(seen_urls), f, indent=2)

def load_pending_jobs() -> list:
    if os.path.exists(PENDING_JOBS_FILE):
        with open(PENDING_JOBS_FILE, "r") as f:
            return json.load(f)
    return []

def save_pending_jobs(pending_list: list):
    with open(PENDING_JOBS_FILE, "w") as f:
        json.dump(pending_list, f, indent=2)

LINKEDIN_JOBS_FILE = "linkedin_jobs.json"  # LinkedIn jobs you pasted in (the app never searches LinkedIn itself)


def load_linkedin_jobs() -> list:
    if os.path.exists(LINKEDIN_JOBS_FILE):
        with open(LINKEDIN_JOBS_FILE, "r") as f:
            return json.load(f)
    return []


def save_linkedin_jobs(jobs: list):
    with open(LINKEDIN_JOBS_FILE, "w") as f:
        json.dump(jobs, f, indent=2)


def add_linkedin_jobs(found: list, seen_urls: set, tracker_keys: set) -> int:
    """Puts newly found LinkedIn jobs at the top of the LinkedIn list (not ones you removed or applied to)."""
    jobs = load_linkedin_jobs()
    urls = {j["job_url"] for j in jobs}
    keys = {job_key(j.get("company", ""), j.get("title", "")) for j in jobs}
    scan_time = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new = []
    for job in found:
        key = job_key(job.get("company", ""), job.get("title", ""))
        if job["job_url"] in urls or key in keys or already_handled(job, seen_urls, tracker_keys):
            continue
        job["found_at"] = scan_time
        new.append(job)
        urls.add(job["job_url"])
        keys.add(key)
    if new:
        new.sort(key=lambda j: j.get("posted_at") or "", reverse=True)
        save_linkedin_jobs(new + jobs)
    return len(new)


LAST_SEARCH_LOG: list[str] = []  # per-source results of the last search, shown in the dashboard


def scrape_and_queue_new_roles(force: bool = False, progress=None) -> list:
    print("Checking job APIs (all companies) and your company boards...\n")
    settings = load_app_settings()
    removed = prune_pending_jobs()
    if removed:
        print(f"Removed {removed} job(s) from the queue that you already applied to or that were duplicates.")
    seen_urls, tracker_keys = handled_sets()
    pending_jobs = load_pending_jobs()
    pending_urls = {job["job_url"] for job in pending_jobs}

    LAST_SEARCH_LOG.clear()

    def log(msg: str):
        print(msg)
        LAST_SEARCH_LOG.append(msg.strip())

    found = job_sources.fetch_all(
        log=log,
        boards=settings.get("boards") or job_sources.DEFAULT_BOARDS,
        adzuna_id=settings.get("adzuna_app_id", ""),
        adzuna_key=settings.get("adzuna_app_key", ""),
        prefs={**settings.get("job_prefs", {}),
               "home_country": settings.get("screening_profile", {}).get("country")
               or PROFILE["screening_defaults"].get("country", "")},
        sources=settings.get("sources"),
        jooble_key=settings.get("jooble_api_key", ""),
        usajobs_key=settings.get("usajobs_api_key", ""),
        usajobs_email=settings.get("usajobs_email", ""),
        force=force,
        progress=progress,
    )
    linkedin_found = [j for j in found if j.get("source") == job_sources.LINKEDIN_SOURCE]
    found = [j for j in found if j.get("source") != job_sources.LINKEDIN_SOURCE]
    if linkedin_found:
        added = add_linkedin_jobs(linkedin_found, seen_urls, tracker_keys)
        print(f"{added} new LinkedIn job(s) added to the LinkedIn tab.")

    pending_keys = {job_key(j.get("company", ""), j.get("title", "")) for j in pending_jobs}
    newly_added, skipped = [], 0
    scan_time = datetime.now(timezone.utc).isoformat(timespec="seconds")  # one stamp for this whole search
    for job in found:
        url = job.get("job_url", "")
        key = job_key(job.get("company", ""), job.get("title", ""))
        if not url or url in pending_urls or key in pending_keys:
            continue  # already in your queue (possibly from another site)
        if already_handled(job, seen_urls, tracker_keys):
            skipped += 1
            continue
        job["found_at"] = scan_time
        pending_urls.add(url)
        pending_keys.add(key)
        newly_added.append(job)
    if skipped:
        print(f"Skipped {skipped} job(s) you already applied to or dismissed.")

    if newly_added:
        # Newest search first, newest posting first within it.
        newly_added.sort(key=lambda j: j.get("posted_at") or "", reverse=True)
        pending_jobs = newly_added + pending_jobs
        save_pending_jobs(pending_jobs)
        count = len(newly_added)
        top_job = newly_added[0]
        send_macos_notification(
            title=f"CareerWell: {count} New Role{'s' if count > 1 else ''}",
            subtitle=f"[{top_job['search_region']}] {top_job['title']} at {top_job['company']}",
            message=f"{len(pending_jobs)} total pending. Open the dashboard or run job_agent.py to review."
        )
    print(f"\n{len(newly_added)} new job(s) added, {len(pending_jobs)} pending in total.")
    return pending_jobs


# Skills that can be highlighted offline when they appear in a job description.
SKILL_BANK = {
    "SOC Operations": ["soc", "security operations"],
    "SIEM Monitoring": ["siem", "splunk", "qradar", "sentinel", "elastic", "log analysis"],
    "Incident Response": ["incident response", "incident management", "triage"],
    "Threat Detection & Analysis": ["threat", "detection", "alert"],
    "Vulnerability Assessment": ["vulnerability", "vapt", "nessus", "qualys"],
    "Penetration Testing": ["penetration", "pentest", "ethical hacking", "burp", "red team"],
    "Digital Forensics": ["forensic", "dfir"],
    "Network Security": ["network security", "firewall", "ids", "ips", "tcp/ip", "wireshark"],
    "Linux": ["linux", "unix", "bash"],
    "Cryptography & Hashing": ["cryptograph", "encryption", "hashing", "pki"],
    "Mobile Application Security": ["mobile security", "mobile application security", "owasp masvs", "mastg", "appsec"],
    "Android Security": ["android"],
    "iOS / SwiftUI": ["ios", "swift"],
    "Kotlin": ["kotlin"],
    "Java": ["java"],
    "Python": ["python", "scripting", "automation"],
    "Flutter / Firebase": ["flutter", "firebase", "dart"],
    "OWASP Top 10": ["owasp"],
    "Secure Code Review": ["code review", "secure coding", "sast", "dast", "static analysis"],
    "Reverse Engineering": ["reverse engineering", "frida", "jadx", "decompil"],
    "Risk & Compliance (ISO 27001, NIST)": ["iso 27001", "nist", "compliance", "grc", "risk"],
    "Software Testing & QA": ["testing", "qa", "test cases"],
    "Git & CI/CD": ["git", "ci/cd", "devops", "devsecops"],
}


def _skill_relevance(skill: str, text: str) -> int:
    """How strongly a CV skill matches the job text (0 = not mentioned)."""
    sk = skill.lower().strip()
    if not sk:
        return 0
    score = 3 if sk in text else 0
    words = [w for w in re.split(r"[^a-z0-9+#]+", sk) if len(w) > 2 and w not in ("basic", "and", "the")]
    score += sum(1 for w in words if re.search(r"\b" + re.escape(w), text))
    for label, kws in SKILL_BANK.items():
        if sk in label.lower() or label.lower() in sk or any(kw in sk for kw in kws):
            score += sum(1 for kw in kws if kw in text)
    return score


def _offline_tailor(job_title: str, company: str, job_description: str, cv_skills: list[str], cv_text: str) -> dict:
    """Keyword-based tailoring that needs no API. Only uses skills already on the CV."""
    text = f"{job_title} {job_description}".lower()
    cv_lower = cv_text.lower()

    ranked = sorted(cv_skills, key=lambda sk: -_skill_relevance(sk, text))  # stable: keeps original order on ties
    # Add job-relevant labels only when the CV itself already evidences them (e.g. projects/certs).
    existing = {sk.lower() for sk in cv_skills}
    extra = [label for label, kws in SKILL_BANK.items()
             if label.lower() not in existing
             and not any(kw in sk for sk in existing for kw in kws)  # already covered, e.g. "Basic Kotlin"
             and any(re.search(r"\b" + re.escape(kw), text) for kw in kws)
             and any(re.search(r"\b" + re.escape(kw), cv_lower) for kw in kws)]
    matched_cv = [sk for sk in ranked if _skill_relevance(sk, text) > 0]
    skills = matched_cv + extra + [sk for sk in ranked if sk not in matched_cv]

    # Optional extra focus lines from profile.json "story" (mobile/security), used only for matching jobs.
    is_mobile = any(k in text for k in ["mobile", "android", "ios", "appsec", "application security"])
    is_security = any(k in text for k in ["security", "soc ", "cyber", "threat", "incident response"])
    focus = (f", drawing on {STORY['mobile_focus']}" if is_mobile and STORY.get("mobile_focus") else
             f", backed by {STORY['security_focus']}" if is_security and STORY.get("security_focus") else "")
    top = ", ".join((matched_cv + extra)[:4])
    summary = " ".join(x for x in (
        STORY["summary_intro"],
        f"Seeking the {job_title} role at {company}{focus}.",
        f"Project work includes {STORY['projects_line']}." if STORY["projects_line"] else "",
        f"Brings relevant strengths in {top}." if top else "",
    ) if x)
    return {"tailored_summary": summary, "highlighted_skills": ", ".join(skills)}


_model_cooldown: dict[str, float] = {}  # model -> time until which we skip it (busy / missing)


def _call_with_deadline(fn, seconds: float):
    """Runs fn in a daemon thread; gives up after `seconds` so a stalled request can never freeze the app."""
    import threading
    box = {}

    def run():
        try:
            box["value"] = fn()
        except Exception as e:
            box["error"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(f"no reply within {seconds:.0f}s")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _gemini_tailor(prompt: str) -> tuple[dict, str] | None:
    """Tries each Gemini model once, within a total time budget. Busy models are skipped for a few
    minutes so the next CV doesn't wait on them again. Returns None if nothing answered in time."""
    client = _get_client()
    deadline = time.monotonic() + GEMINI_TOTAL_BUDGET_SECONDS
    config = {"response_mime_type": "application/json"}
    for model in GEMINI_MODELS:
        if _model_cooldown.get(model, 0) > time.time():
            continue
        remaining = deadline - time.monotonic()
        if remaining < 3:
            print("  [Gemini] Time budget used up.")
            break
        try:
            response = _call_with_deadline(
                lambda: client.models.generate_content(model=model, contents=prompt, config=config),
                min(remaining, GEMINI_TIMEOUT_SECONDS),
            )
            raw = (response.text or "").strip().removeprefix("```json").removesuffix("```").strip()
            updates = json.loads(raw)
            if updates.get("tailored_summary") and updates.get("highlighted_skills"):
                return updates, model
        except Exception as e:
            code = getattr(e, "code", None)
            if code == 429:
                print(f"  [Gemini] {model}: free quota used up, trying the next model (skipping it for 1 hour).")
                _model_cooldown[model] = time.time() + 3600
                continue
            print(f"  [Gemini] {model} failed: {code or type(e).__name__} {str(e)[:100]}")
            if code == 404:
                _model_cooldown[model] = time.time() + 24 * 3600   # model doesn't exist for this key
            elif code in (500, 503, 504) or isinstance(e, TimeoutError):
                _model_cooldown[model] = time.time() + 180         # busy: skip for 3 minutes
    return None


# --- Locating sections in an existing CV ---------------------------------
SUMMARY_HEADINGS = ("professional summary", "summary", "profile", "about me", "career objective", "objective")
SKILLS_HEADINGS = ("technical skills", "skills", "core skills", "key skills", "skills & tools")


def _is_heading(p) -> bool:
    text = p.text.strip()
    if not text or len(text) > 40 or "\t" in text:
        return False
    if p.style is not None and p.style.name.lower().startswith(("heading", "title")):
        return True
    runs = [r for r in p.runs if r.text.strip()]
    return bool(runs) and all(r.bold for r in runs)


def _heading_index(paragraphs, names) -> int | None:
    for i, p in enumerate(paragraphs):
        if _is_heading(p) and p.text.strip().lower().rstrip(":") in names:
            return i
    return None


def _section_body(paragraphs, heading_idx: int) -> list:
    """Non-empty paragraphs between a heading and the next heading."""
    body = []
    for p in paragraphs[heading_idx + 1:]:
        if _is_heading(p):
            break
        if p.text.strip():
            body.append(p)
    return body


def _find_summary_paragraphs(paragraphs) -> list:
    idx = _heading_index(paragraphs, SUMMARY_HEADINGS)
    if idx is not None:
        return _section_body(paragraphs, idx)
    # No heading: use the first long prose paragraph before the first section heading.
    for p in paragraphs:
        if _is_heading(p) and p is not paragraphs[0]:
            break
        if len(p.text.strip()) > 120 and "http" not in p.text and "@" not in p.text:
            return [p]
    return []


def _find_skills_paragraphs(paragraphs) -> list:
    idx = _heading_index(paragraphs, SKILLS_HEADINGS)
    return _section_body(paragraphs, idx) if idx is not None else []


SKILL_LINE = re.compile(r"^\s*([^:,;]{2,60}):\s*(.+)$", re.S)  # "Programming Languages: Java, Python"


def _split_skills(text: str) -> list[str]:
    return [s.strip(" •-\t.") for s in re.split(r"[,;\n•|]", text) if s.strip(" •-\t.")]


def _extract_cv_skills(paragraphs) -> list[str]:
    """The skills on the CV, without category labels ("Mobile Development: Android" -> "Android")."""
    skills = []
    for p in _find_skills_paragraphs(paragraphs):
        m = SKILL_LINE.match(p.text)
        skills += _split_skills(m.group(2) if m else p.text)
    return skills


def _write_skill_lines(paras: list, highlighted: str) -> bool:
    """A skills section written as "Category: skill, skill" lines keeps its lines and their formatting: the skills
    inside each line, and the lines themselves, are put in the order of the tailored list (most relevant first).
    Skills the tailored list adds go to the line they fit best."""
    lines = [SKILL_LINE.match(p.text) for p in paras]
    if not paras or not all(lines):
        return False
    wanted = _split_skills(highlighted)
    rank = {sk.lower(): i for i, sk in reversed(list(enumerate(wanted)))}
    groups = [{"label": m.group(1).strip(), "skills": _split_skills(m.group(2)), "p": p} for m, p in zip(lines, paras)]
    known = {sk.lower() for g in groups for sk in g["skills"]}
    words = lambda t: set(re.findall(r"[a-z0-9+#]+", t.lower())) - {"and", "the", "of", "development", "skills"}
    for extra in (sk for sk in wanted if sk.lower() not in known):
        best = max(groups, key=lambda g: len(words(extra) & words(g["label"] + " " + " ".join(g["skills"]))))
        if words(extra) & words(best["label"] + " " + " ".join(best["skills"])):
            best["skills"].append(extra)
            known.add(extra.lower())
    big = len(wanted) + 1000
    for g in groups:
        order = {sk: i for i, sk in enumerate(g["skills"])}
        g["skills"].sort(key=lambda sk: (rank.get(sk.lower(), big), order[sk]))
        g["best"] = min((rank.get(sk.lower(), big) for sk in g["skills"]), default=big)
    for p, g in zip(paras, sorted(groups, key=lambda g: g["best"])):  # stable: untouched lines keep their order
        _set_skill_line(p, g["label"], ", ".join(g["skills"]))
    return True


def _set_skill_line(p, label: str, skills: str):
    """Writes "label: skills" into a paragraph, keeping a differently formatted (e.g. bold) label run."""
    runs = [r for r in p.runs if r.text]
    if len(runs) >= 2 and runs[0].text.strip().endswith(":") and (runs[0].bold != runs[1].bold or
                                                                  runs[0].font.name != runs[1].font.name):
        runs[0].text, runs[1].text = f"{label}:", f" {skills}"
        for r in runs[2:]:
            r._element.getparent().remove(r._element)
    else:
        _set_paragraph_text(p, f"{label}: {skills}")


def _set_paragraph_text(p, text: str):
    """Replace a paragraph's text while keeping the first run's font/formatting."""
    runs = p.runs
    if not runs:
        p.add_run(text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r._element.getparent().remove(r._element)


def _remove_paragraph(p):
    p._element.getparent().remove(p._element)


def _replace_section(paras: list, text: str) -> bool:
    if not paras:
        return False
    _set_paragraph_text(paras[0], text)
    for extra in paras[1:]:
        _remove_paragraph(extra)
    return True


def _apply_updates(doc, updates: dict) -> list[str]:
    """Writes tailored text into the CV. Supports {{SUMMARY}}/{{SKILLS}} placeholders or
    finds the summary/skills sections by heading. Returns a list of sections not found."""
    paragraphs = doc.paragraphs
    done_summary = done_skills = False
    for p in paragraphs:
        if "{{SUMMARY}}" in p.text:
            _set_paragraph_text(p, p.text.replace("{{SUMMARY}}", updates["tailored_summary"]))
            done_summary = True
        elif "{{SKILLS}}" in p.text:
            _set_paragraph_text(p, p.text.replace("{{SKILLS}}", updates["highlighted_skills"]))
            done_skills = True

    if not done_summary:
        done_summary = _replace_section(_find_summary_paragraphs(paragraphs), updates["tailored_summary"])
    if not done_skills:
        skill_paras = _find_skills_paragraphs(doc.paragraphs)
        done_skills = (_write_skill_lines(skill_paras, updates["highlighted_skills"])
                       or _replace_section(skill_paras, updates["highlighted_skills"]))

    missing = [name for name, ok in (("summary", done_summary), ("skills", done_skills)) if not ok]
    for name in missing:
        print(f"  [CV] Could not find the {name} section in {BASE_CV_PATH}; left unchanged.")
    return missing


def tailor_cv(job_title: str, company: str, job_description: str, use_ai: bool = True,
              output_dir: str | None = None) -> str:
    """Creates a tailored CV. Uses Gemini when available, otherwise an offline fallback. Never raises on API errors."""
    global LAST_TAILOR_SOURCE
    ensure_base_cv_exists()
    doc = Document(BASE_CV_PATH)
    cv_text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
    cv_skills = _extract_cv_skills(doc.paragraphs)
    job_description = "" if str(job_description).strip().lower() == "nan" else str(job_description or "")
    summary_words = len(" ".join(p.text for p in _find_summary_paragraphs(doc.paragraphs)).split()) or 70

    updates = None
    if use_ai and gemini_available():
        prompt = f"""
    Tailor {CANDIDATE_PROFILE["full_name"] or "the candidate"}'s Professional Summary and Technical Skills to align with the job description below.
    Keep all factual {STORY["facts_to_keep"] or "experience, education, projects and certifications"} strictly accurate.
    Return ONLY a JSON object with keys: "tailored_summary" (CV style with no personal pronouns, about {summary_words} words: within ±10% of the current summary's length so the CV's page layout doesn't change) and "highlighted_skills" (comma-separated string, most job-relevant first).
    The tailored text goes back into the CV's existing paragraphs, so follow these editing rules (the summary may be
    reworded for this job, but keep its facts):
{DOCUMENT_EDITOR_RULES}
    "highlighted_skills" must only contain skills that are supported by the CV below. Do not invent tools or experience.
    {MASTER_CV_PROMPT} For this job, that means:
{XYZ_RULES}
    CANDIDATE'S CURRENT SKILLS: {", ".join(cv_skills)}

    JOB: {job_title} at {company}
    DESCRIPTION: {job_description[:3000]}
    CURRENT CV: {cv_text[:3500]}
    """
        result = _gemini_tailor(prompt)
        if result:
            updates, model = result
            LAST_TAILOR_SOURCE = f"gemini:{model}"
        else:
            print("  [Gemini] Unavailable right now - using offline tailoring instead.")

    if updates is None:
        updates = _offline_tailor(job_title, company, job_description, cv_skills, cv_text)
        LAST_TAILOR_SOURCE = "offline"

    folder = job_folder(company, job_title, output_dir)
    os.makedirs(folder, exist_ok=True)
    output_filename = os.path.join(folder, f"{_name_for_files()}_CV.docx")

    _apply_updates(doc, updates)

    doc.save(output_filename)
    docx_to_pdf(output_filename)
    return os.path.abspath(output_filename)


# --- Where tailored CVs and cover letters go ----------------------------------------
# Applications/<Company>/<Role>/<Your_Name>_CV.docx (+ .pdf) and <Your_Name>_Cover_Letter.docx (+ .pdf):
# the file name is what the employer sees, so it's just your name.
APPLICATIONS_DIR = "Applications"


def _folder_name(text: str, fallback: str) -> str:
    name = re.sub(r"[^\w &().,'-]+", " ", text or "", flags=re.UNICODE)
    return re.sub(r"\s+", " ", name).strip(" .")[:60] or fallback


def job_folder(company: str, job_title: str, base: str | None = None) -> str:
    return os.path.join(base or APPLICATIONS_DIR, _folder_name(company, "Company"), _folder_name(job_title, "Role"))


def _name_for_files() -> str:
    name = re.sub(r"[^\w]+", "_", CANDIDATE_PROFILE.get("full_name") or "", flags=re.UNICODE).strip("_")
    return name or "My"


# --- Cover letters -------------------------------------------------------
LAST_COVER_SOURCE = None
PLACEHOLDER = re.compile(r"\[[^\]]{2,40}\]|\{[a-z_ ]+\}|<[A-Za-z ]+>|lorem ipsum|insert ", re.I)


def cover_letter_path_for(cv_path: str) -> str:
    """Your_Name_CV.docx -> Your_Name_Cover_Letter.docx (same folder). Older files: CV_X.docx -> CoverLetter_X.docx."""
    folder, name = os.path.split(cv_path or "")
    if name.endswith("_CV.docx"):
        return os.path.join(folder, name[:-len("_CV.docx")] + "_Cover_Letter.docx")
    return os.path.join(folder, "CoverLetter_" + (name[3:] if name.startswith("CV_") else name))


def read_cover_letter(path: str) -> str:
    try:
        return "\n\n".join(p.text for p in Document(path).paragraphs if p.text.strip())
    except Exception:
        return ""


def _gemini_json(prompt: str, label: str = "cover letter", per_call: int | None = None,
                 total: int | None = None) -> tuple[dict, str] | None:
    """One JSON answer from the first Gemini model that responds within the time budget."""
    client = _get_client()
    per_call = per_call or GEMINI_TIMEOUT_SECONDS
    deadline = time.monotonic() + (total or GEMINI_TOTAL_BUDGET_SECONDS)
    for model in GEMINI_MODELS:
        if _model_cooldown.get(model, 0) > time.time():
            continue
        remaining = deadline - time.monotonic()
        if remaining < 3:
            break
        try:
            resp = _call_with_deadline(
                lambda: client.models.generate_content(model=model, contents=prompt,
                                                       config={"response_mime_type": "application/json",
                                                               "http_options": {"timeout": per_call * 1000}}),
                min(remaining, per_call))
            return json.loads((resp.text or "").strip().removeprefix("```json").removesuffix("```").strip()), model
        except Exception as e:
            code = getattr(e, "code", None)
            if code == 429:
                _model_cooldown[model] = time.time() + 3600
            elif code == 404:
                _model_cooldown[model] = time.time() + 24 * 3600
            elif code in (500, 503, 504) or isinstance(e, TimeoutError):
                _model_cooldown[model] = time.time() + 180
            print(f"  [Gemini] {model} ({label}) failed: {code or type(e).__name__}")
    return None


# --- Master CV: XYZ achievements, nothing that hurts your chances -------------
MASTER_CV_PROMPT = ("Turn my resume into a strong master version that I can quickly customize for different jobs. "
                    "Use the XYZ formula for achievements and remove anything that hurts my chances.")
# Shared with CV tailoring and cover letters so all generated documents follow the same rules.
XYZ_RULES = """- Write achievements with the XYZ formula (Accomplished [X] as measured by [Y], by doing [Z]), phrased
  naturally: start with a strong past-tense verb and never write the words "Accomplished" or "as measured by".
  Good: "Built a Flutter + Firebase app that recommends plants from soil pH readings". With a real number:
  "Cut release defects by 30% by adding automated regression tests" (only if the 30% is in the CV).
- Use ONLY numbers and results that are in the CV. Never invent metrics, percentages, team sizes or dates.
  If no number exists, state what was built or delivered and its real scope (platforms, systems, users) —
  never a vague measure like "as measured by task completion" or "project timelines".
- Leave out anything that hurts the candidate's chances: duty lists with no outcome ("responsible for..."),
  clichés, first-person filler, unrelated or outdated items that don't support the target roles, and
  personal details (age, photo, marital status, religion, ID numbers)."""
# How Gemini edits a document: wording only, never the layout. Used by "Polish my CV" (which follows it
# literally, paragraph by paragraph) and by CV tailoring.
DOCUMENT_EDITOR_RULES = """Role & Objective
You are a precision document editor. Your job is to enhance the clarity, grammar, tone, and readability of the
provided document while strictly preserving its exact structure, layout, and formatting.

Non-Negotiable Layout Preservation Rules
1. Do Not Alter Structural Hierarchy: Keep every heading level, section order, and section break identical to the
   original. Never promote body text to a heading or demote a heading to body text.
2. Preserve Lists & Tables Exactly: Keep bulleted lists as bullets and numbered lists as numbers. Do not merge list
   items into paragraphs or convert paragraphs into lists. Keep the exact number of rows, columns, and cell
   positions in all tables. Edit only the text inside the cells.
3. Maintain Line & Paragraph Boundaries: Keep the same paragraph count and line-break structure. Do not insert
   extra blank lines, horizontal rules, decorative symbols, or page breaks.
4. Preserve Inline Formatting & Placeholders: Keep existing bold, italics, code, footnotes, references, citations,
   field codes, and [PLACEHOLDERS] intact in their original positions.
5. No Unrequested Additions or Deletions: Do not add introductory summaries, concluding remarks, callout boxes, or
   extra sections. Keep all original data, numbers, dates, and proper nouns unchanged.

Allowed Text Enhancements
- Fix spelling, grammar, punctuation, and awkward phrasing.
- Improve sentence flow and word choice without significantly expanding text length (stay within ±10% of the
  original paragraph/cell length so page flow and table sizing do not break).
- Standardize terminology and tense consistency across sections."""
POLISHED_CV_PATH = "polished_cv.docx"
MASTER_CV_PATH = "master_cv.docx"
BASE_CV_BACKUP_PATH = "base_cv.backup.docx"
LAST_MASTER_NOTES: dict = {}


def _cv_header_lines(doc) -> list[str]:
    """Name + contact/link lines at the top of the CV (before the first section, excluding prose)."""
    lines = []
    for i, p in enumerate(doc.paragraphs):
        t = p.text.strip()
        if not t:
            continue
        if i and _is_heading(p):
            break
        if len(t) <= 120:
            lines.append(t)
    return lines


class _CvBuilder:
    """Writes a new CV into a copy of your CV, cloning its own paragraphs as templates: the result keeps your
    styles, fonts, sizes, colours, spacing, margins, page size and bullet numbering."""

    def __init__(self, base):
        from copy import deepcopy
        self._copy = deepcopy
        self.doc = Document(BASE_CV_PATH)
        paras = base.paragraphs
        first_heading = next((i for i, p in enumerate(paras) if i and _is_heading(p)), len(paras))
        is_list = lambda p: (p.style is not None and p.style.name.lower().startswith("list")) or (
            p._p.pPr is not None and p._p.pPr.numPr is not None)
        body = paras[first_heading:]
        self.head_paras = [p for p in paras[:first_heading] if p.text.strip()]
        self.t_heading = next((p for p in body if _is_heading(p)), None)
        self.t_bullet = next((p for p in body if is_list(p) and p.text.strip()), None)
        self.t_entry = next((p for p in body if not _is_heading(p) and not is_list(p)
                             and any(r.bold for r in p.runs if r.text.strip())), None)
        self.t_text = next((p for p in body if not _is_heading(p) and not is_list(p) and p.text.strip()
                            and not any(r.bold for r in p.runs if r.text.strip())), None)
        root = self.doc.element.body
        self.end = root.find(qn("w:sectPr"))
        for el in list(root):
            if el is not self.end:
                root.remove(el)

    def _append(self, el):
        if self.end is not None:
            self.end.addprevious(el)
        else:
            self.doc.element.body.append(el)

    def header(self):
        """Your name and contact lines, copied exactly as they are."""
        for p in self.head_paras:
            self._append(self._copy(p._p))
        if not self.head_paras:
            self.doc.add_paragraph(CANDIDATE_PROFILE.get("full_name") or "Your Name")

    def _clone(self, template, segments: list[tuple[str, bool]], style: str | None = None):
        from docx.text.paragraph import Paragraph
        if template is None:
            p = self.doc.add_paragraph(style=style if style in [s.name for s in self.doc.styles] else None)
            if self.end is not None:
                self.end.addprevious(p._p)
            for text, bold in segments:
                p.add_run(text).bold = bold or None
            return p
        el = self._copy(template._p)
        runs = [r for r in template.runs if r.text]
        bold_rpr = next((r._r.rPr for r in runs if r.bold and r._r.rPr is not None), None)
        plain_rpr = next((r._r.rPr for r in runs if not r.bold and r._r.rPr is not None), None)
        for child in list(el):
            if child.tag != qn("w:pPr"):
                el.remove(child)
        self._append(el)
        p = Paragraph(el, template._parent)
        for text, bold in segments:
            run = p.add_run()
            rpr = bold_rpr if bold else plain_rpr
            if rpr is not None:
                run._r.insert(0, self._copy(rpr))
            run.text = text
            if bold and not run.bold:
                run.bold = True
        return p

    def heading(self, text: str):
        self._clone(self.t_heading, [(text, False)], "Heading 1")

    def text(self, text: str):
        self._clone(self.t_text, [(text, False)])

    def entry(self, title: str, rest: str = ""):
        self._clone(self.t_entry, [(title, True)] + ([(rest, False)] if rest else []))

    def bullet(self, text: str):
        self._clone(self.t_bullet, [(text, False)], "List Bullet")


LAST_POLISH_CHANGES: list[tuple[str, str]] = []
LAST_POLISH_MODEL = ""


def _segments(p) -> list[list]:
    """A paragraph's runs, grouped where the formatting changes (e.g. a bold job title, then normal text)."""
    groups, key_of = [], lambda r: (bool(r.bold), bool(r.italic), bool(r.underline), r.font.name, r.font.size)
    for r in p.runs:
        if groups and key_of(groups[-1][-1]) == key_of(r):
            groups[-1].append(r)
        else:
            groups.append([r])
    return groups


def _write_segment(runs: list, text: str):
    """Puts new text into a group of same-formatted runs. When each extra run starts a new line (one run per line
    break), every run keeps its own lines, so the document's structure doesn't change; otherwise the first run
    takes all the text."""
    old = [r.text for r in runs]
    if len(runs) > 1 and all(t.startswith("\n") for t in old[1:]) and "".join(old).count("\n") == text.count("\n"):
        lines, pieces, i = text.split("\n"), [], old[0].count("\n") + 1
        pieces.append("\n".join(lines[:i]))
        for t in old[1:]:
            n = t.count("\n")
            pieces.append("\n" + "\n".join(lines[i:i + n]))
            i += n
        for r, piece in zip(runs, pieces):
            r.text = piece
        return
    runs[0].text = text
    for r in runs[1:]:
        r.text = ""


def polish_cv(src: str = BASE_CV_PATH, dest: str = POLISHED_CV_PATH) -> str | None:
    """Gemini improves the wording of your CV following DOCUMENT_EDITOR_RULES, and the new text is written back
    into the same paragraphs and runs: headings, bullets, bold parts, spacing and layout can't change.
    Returns the path of the polished copy, or None if Gemini isn't available. Never raises."""
    global LAST_POLISH_CHANGES, LAST_POLISH_MODEL
    if not gemini_available():
        return None
    ensure_base_cv_exists()
    doc = Document(src)
    paras = list(doc.paragraphs) + [p for t in doc.tables for row in t.rows for c in row.cells for p in c.paragraphs]
    items = []
    for p in paras:
        groups = _segments(p)
        texts = ["".join(r.text for r in g) for g in groups]
        joined = "".join(texts)
        # Contact lines and links stay exactly as they are.
        if not joined.strip() or re.search(r"https?://|www\.|@|\+?\d[\d ()-]{7,}", joined):
            continue
        items.append((p, groups, texts))
    payload = [{"id": i, "kind": ("heading" if _is_heading(p) else "bullet" if (
        p.style is not None and p.style.name.lower().startswith("list")) or (
        p._p.pPr is not None and p._p.pPr.numPr is not None) else "paragraph"), "segments": texts}
               for i, (p, _, texts) in enumerate(items)]
    prompt = f"""{DOCUMENT_EDITOR_RULES}

How this document is given to you: a CV as a JSON list of paragraphs in order. Each paragraph is split into
"segments" wherever its formatting changes (for example a bold job title segment, then a normal segment with the
company and dates). Edit the text only.
- Return every paragraph with the same "id", the same number of segments, in the same order. Each edited segment
  stays in its place (a bold title segment stays the title).
- Keep each segment's leading and trailing spaces and line breaks (\n).
- Headings: fix only spelling or capitalisation. Job titles, company names, dates, places, tools and numbers:
  unchanged.
- Stay within ±10% of each segment's length.
- Tense: bullets under a current role (its dates end in "Present" or "Current") stay in the present tense; bullets
  under past roles use the past tense.
Return ONLY JSON: {{"paragraphs": [{{"id": 0, "segments": ["..."]}}]}}

CV:
{json.dumps(payload, ensure_ascii=False)}
"""
    got = _gemini_json(prompt, label="CV polish", per_call=90, total=180)
    if not got or not isinstance(got[0], dict):
        return None
    data, model = got
    edited = {e.get("id"): e.get("segments") for e in data.get("paragraphs") or [] if isinstance(e, dict)}
    digits = lambda t: sorted(re.findall(r"\d+", t))
    changes = []
    for i, (p, groups, texts) in enumerate(items):
        new = edited.get(i)
        if not isinstance(new, list) or len(new) != len(texts):
            continue  # Gemini changed the paragraph's structure: keep the original
        new = [str(x) for x in new]
        old_text, new_text = "".join(texts), "".join(new)
        if new_text == old_text or digits(new_text) != digits(old_text) or not (
                0.75 * len(old_text) <= len(new_text) <= 1.3 * len(old_text) + 10):
            continue  # numbers or dates changed, or the length moved too far: keep the original
        for g, orig, text in zip(groups, texts, new):
            lead, trail = orig[:len(orig) - len(orig.lstrip())], orig[len(orig.rstrip()):]
            _write_segment(g, lead + text.strip() + trail if orig.strip() else orig)
        changes.append((old_text, new_text))
    doc.save(dest)
    docx_to_pdf(dest)
    LAST_POLISH_CHANGES, LAST_POLISH_MODEL = changes, model
    return os.path.abspath(dest)


def use_as_base_cv(path: str) -> bool:
    """Makes a CV (polished or master) the base CV that tailoring and cover letters start from (old one backed up)."""
    if not os.path.exists(path):
        return False
    import shutil
    if os.path.exists(BASE_CV_PATH):
        shutil.copyfile(BASE_CV_PATH, BASE_CV_BACKUP_PATH)
    shutil.copyfile(path, BASE_CV_PATH)
    return True


def create_master_cv() -> str | None:
    """Rewrites the base CV into master_cv.docx with Gemini (XYZ achievements, weak content removed).
    Returns the path, or None if Gemini isn't available. Never raises. Notes go to LAST_MASTER_NOTES."""
    global LAST_MASTER_NOTES
    if not gemini_available():
        return None
    ensure_base_cv_exists()
    base = Document(BASE_CV_PATH)
    cv_text = _base_cv_text()
    if not cv_text.strip():
        return None
    prompt = f"""Act as a senior recruiter and professional CV writer. {MASTER_CV_PROMPT}
Rules:
{XYZ_RULES}
- Keep every real employer, job title, date, degree, project and certification accurate. Don't add any.
- Professional Summary: 3-4 sentences, no personal pronouns, broad enough to customize for different roles.
- Technical Skills: grouped by category, only skills the CV supports.
- Experience: newest first, 2-5 XYZ bullets per role (fewer for short or unrelated roles).
- Tense: bullets for a current role (dates ending in "Present") use the present tense ("Build", "Lead");
  bullets for past roles use the past tense.
- Projects: the strongest ones, 1-2 XYZ bullets each.
- Contact details and links are kept automatically: don't output or mention them.
- In "removed", list what you dropped or cut down and why (short). In "metrics_to_add", list places where a
  real number from the candidate (e.g. users, % faster, bugs fixed) would make a bullet stronger.
Return ONLY JSON:
{{"summary": "...", "skills": [{{"category": "...", "items": ["..."]}}],
  "experience": [{{"title": "...", "company": "...", "location": "...", "dates": "...", "bullets": ["..."]}}],
  "projects": [{{"name": "...", "bullets": ["..."]}}],
  "education": [{{"degree": "...", "school": "...", "dates": "...", "details": "..."}}],
  "certifications": ["..."], "removed": ["..."], "metrics_to_add": ["..."]}}

CV:
{cv_text[:8000]}
"""
    got = _gemini_json(prompt, label="master CV", per_call=60, total=150)
    if not got or not isinstance(got[0], dict) or not got[0].get("experience"):
        return None
    data, model = got
    txt = lambda v: str(v or "").strip()

    # Built from your own CV's paragraphs (title, contact lines, headings, bold entry lines, bullets), so the master
    # CV has exactly your fonts, sizes, colours, spacing, margins and bullet style.
    b = _CvBuilder(base)
    b.header()
    b.heading("Professional Summary")
    b.text(txt(data.get("summary")))

    b.heading("Technical Skills")
    skills = data.get("skills") or []
    if isinstance(skills, str):
        b.text(skills)
    for group in skills if isinstance(skills, list) else []:
        if isinstance(group, dict):
            items = ", ".join(txt(x) for x in group.get("items") or [] if txt(x))
            line = f"{txt(group.get('category'))}: {items}" if txt(group.get("category")) else items
        else:
            line = txt(group)
        if line:
            b.text(line)

    b.heading("Experience")
    for job in data.get("experience") or []:
        if not isinstance(job, dict):
            continue
        where = ", ".join(x for x in (txt(job.get("company")), txt(job.get("location"))) if x)
        rest = " | ".join(x for x in (where, txt(job.get("dates"))) if x)
        b.entry(txt(job.get("title")), f" — {rest}" if rest else "")
        for bullet in job.get("bullets") or []:
            if txt(bullet):
                b.bullet(txt(bullet))

    if data.get("projects"):
        b.heading("Projects")
        for proj in data["projects"]:
            if not isinstance(proj, dict):
                continue
            b.entry(txt(proj.get("name")))
            for bullet in proj.get("bullets") or []:
                if txt(bullet):
                    b.bullet(txt(bullet))

    if data.get("education"):
        b.heading("Education")
        for ed in data["education"]:
            if isinstance(ed, dict):
                line2 = " | ".join(x for x in (txt(ed.get("school")), txt(ed.get("dates"))) if x)
                more = "".join(f"\n{x}" for x in (line2, txt(ed.get("details"))) if x)
                b.entry(txt(ed.get("degree")), more)
            elif txt(ed):
                b.text(txt(ed))

    certs = [txt(c) for c in data.get("certifications") or [] if txt(c)]
    if certs:
        b.heading("Certifications")
        for c in certs:
            b.bullet(c)

    b.doc.save(MASTER_CV_PATH)
    LAST_MASTER_NOTES = {"model": model,
                         # contact details are always kept (header copied from your CV), so don't report them
                         "removed": [txt(x) for x in data.get("removed") or [] if txt(x) and not re.search(
                             r"phone|e-?mail|contact|address|postal|linkedin|links?\b", txt(x), re.I)],
                         "metrics_to_add": [txt(x) for x in data.get("metrics_to_add") or [] if txt(x)]}
    return os.path.abspath(MASTER_CV_PATH)


def use_master_as_base_cv() -> bool:
    """Makes master_cv.docx the base CV that tailoring and cover letters start from (old one backed up)."""
    return use_as_base_cv(MASTER_CV_PATH)


def restore_previous_base_cv() -> bool:
    if not os.path.exists(BASE_CV_BACKUP_PATH):
        return False
    import shutil
    shutil.copyfile(BASE_CV_BACKUP_PATH, BASE_CV_PATH)
    os.remove(BASE_CV_BACKUP_PATH)
    return True


# --- CV analysis: best-fit job titles + ATS keywords ---------------------------
CV_ANALYSIS_PROMPT = ("Act as a senior recruiter. Analyse my resume and list the best job titles I'm best qualified for. "
                      "For each, give me the most important ATS keywords recruiters look for.")


def analyse_cv_job_titles() -> tuple[list[dict], str] | None:
    """Asks Gemini (as a senior recruiter) which job titles the base CV fits best, with ATS keywords for each.
    Returns ([{"title", "why", "keywords": [...]}, ...], model) or None if Gemini isn't available. Never raises."""
    if not gemini_available():
        return None
    ensure_base_cv_exists()
    cv_text = _base_cv_text()
    if not cv_text.strip():
        return None
    prompt = f"""{CV_ANALYSIS_PROMPT}
Rules:
- 5 to 8 job titles, best fit first, using the exact titles recruiters post on job boards.
- Base the fit only on the resume below; don't assume experience it doesn't show.
- For each title: one sentence on why it fits, and 10-15 ATS keywords (skills, tools, certifications,
  methodologies) recruiters filter on for that title, most important first.
Return ONLY JSON: {{"titles": [{{"title": "...", "why": "...", "keywords": ["...", "..."]}}]}}

RESUME:
{cv_text[:6000]}
"""
    got = _gemini_json(prompt, label="CV analysis")
    if not got:
        return None
    data, model = got
    items = data.get("titles") if isinstance(data, dict) else data
    titles = []
    for t in items or []:
        if isinstance(t, dict) and str(t.get("title", "")).strip():
            kws = t.get("keywords") or []
            if isinstance(kws, str):
                kws = kws.split(",")
            titles.append({"title": str(t["title"]).strip(), "why": str(t.get("why", "")).strip(),
                           "keywords": [str(k).strip() for k in kws if str(k).strip()]})
    return (titles, model) if titles else None


def _tidy(text: str) -> str:
    """"Acme Inc.." -> "Acme Inc." (keeps "..."), and no double spaces."""
    text = re.sub(r"(?<!\.)\.\s*\.(?!\.)", ".", text or "")
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _as_sentence_about_me(intro: str) -> str:
    """A CV-style line ("Software Engineer with 3 years ...") as a sentence ("I am a Software Engineer with ...")."""
    intro = (intro or "").strip()
    if not intro or re.match(r"(?i)(i|i'm|i am|my|as)\b", intro):
        return intro
    words = intro.split()
    # "Experienced analyst ..." -> "experienced analyst"; a title in capitals ("Software Engineer") stays as it is.
    if len(words) > 1 and words[1][:1].islower() and not re.match(r"[A-Z]{2}", intro):
        intro = intro[0].lower() + intro[1:]
    article = "an" if intro[0].lower() in "aeiou" else "a"
    return f"I am {article} {intro}"


def _offline_cover_letter(job_title: str, company: str) -> list[str]:
    """Cover letter from your own words in profile.json "story" (used when Gemini isn't available)."""
    fill = lambda s: (s or "").replace("{title}", job_title).replace("{company}", company).strip()
    # Your own "about me" answer reads naturally after the opening line; the CV summary is the fallback.
    about = fill(STORY.get("about_me_answer")) or _as_sentence_about_me(fill(STORY.get("summary_intro")))
    paras = [f"I am writing to apply for the {job_title} position at {company}. {about}",
             fill(STORY.get("why_us_answer")),
             f"I would welcome the opportunity to discuss how I can contribute to {company}. "
             "Thank you for your time and consideration."]
    return [_tidy(p) for p in paras if p.strip()]


def write_cover_letter(job_title: str, company: str, job_description: str, use_ai: bool = True,
                       output_dir: str | None = None, cv_path: str | None = None) -> str:
    """Writes a tailored cover letter (.docx) from your CV and the job. Gemini when available,
    otherwise a template from profile.json "story". Returns the file path. Never raises on API errors."""
    global LAST_COVER_SOURCE
    ensure_base_cv_exists()
    cv_text = _base_cv_text()
    description = "" if str(job_description).strip().lower() == "nan" else str(job_description or "")
    name = CANDIDATE_PROFILE.get("full_name") or "the candidate"
    paragraphs, LAST_COVER_SOURCE = None, "offline"
    if use_ai and gemini_available():
        prompt = f"""Write a cover letter for {name} applying for "{job_title}" at {company}.
Rules:
- 3 or 4 paragraphs, 220-320 words in total, first person, confident but not boastful.
- Use ONLY facts from the CV below: real roles, projects, tools and results. Never invent employers,
  certifications, numbers or years of experience.
- Paragraph 1: the role and the strongest reason they fit. Paragraph 2-3: 2-3 concrete CV examples tied to
  this job's requirements. Last paragraph: why {company} specifically, and a short close.
- No greeting line, no sign-off, no placeholders like [Company], no clichés ("I am writing to express").
{XYZ_RULES}
Return ONLY JSON: {{"paragraphs": ["...", "..."]}}

JOB DESCRIPTION: {description[:3500]}
CV: {cv_text[:5000]}
"""
        got = _gemini_json(prompt)
        if got:
            data, model = got
            paras = [str(p).strip() for p in (data.get("paragraphs") if isinstance(data, dict) else data) or []
                     if str(p).strip()]
            if 2 <= len(paras) <= 6 and not any(PLACEHOLDER.search(p) for p in paras):
                paragraphs, LAST_COVER_SOURCE = paras, model
    if paragraphs is None:
        paragraphs = _offline_cover_letter(job_title, company)

    # Same page size, margins and fonts as your CV.
    doc = _CvBuilder(Document(BASE_CV_PATH)).doc if os.path.exists(BASE_CV_PATH) else Document()
    head = doc.add_paragraph()
    run = head.add_run(CANDIDATE_PROFILE.get("full_name", ""))
    run.bold, run.font.size = True, Pt(14)
    contact = CANDIDATE_PROFILE.get("cv_contact_line") or " | ".join(
        v for v in (CANDIDATE_PROFILE.get(k) for k in ("email", "phone", "location", "linkedin")) if v)
    if contact:
        doc.add_paragraph(contact)
    doc.add_paragraph(time.strftime("%d %B %Y").lstrip("0"))
    doc.add_paragraph(f"Dear Hiring Team at {company},")
    for p in paragraphs:
        doc.add_paragraph(_tidy(p))
    doc.add_paragraph("Sincerely,")
    doc.add_paragraph(CANDIDATE_PROFILE.get("full_name", ""))

    if cv_path:
        path = cover_letter_path_for(cv_path)
    else:
        path = os.path.join(job_folder(company, job_title, output_dir), f"{_name_for_files()}_Cover_Letter.docx")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    doc.save(path)
    docx_to_pdf(path)
    print(f"  [Cover letter] {path} (via {LAST_COVER_SOURCE})")
    return path


COVER_TEXT_HINT = re.compile(r"cover letter|anything else you('d| would)? (like|want) to share|motivation letter", re.I)


def _attach_cover_letter(context, cover_path: str) -> bool:
    """Uploads the cover letter to a cover-letter file field, or pastes it into a cover-letter text box."""
    if not cover_path or not os.path.exists(cover_path):
        return False
    files = context.locator("input[type='file']")
    for i in range(files.count()):
        el = files.nth(i)
        hint = " ".join([el.get_attribute("name") or "", el.get_attribute("id") or "",
                         el.get_attribute("aria-label") or ""]).lower()
        if "cover" in hint:
            try:
                if el.evaluate("e => e.files && e.files.length > 0"):
                    return True
                el.set_input_files(_file_to_upload(cover_path, el.get_attribute("accept")))
                print("  [Cover letter] Uploaded.")
                return True
            except Exception:
                break
    text = read_cover_letter(cover_path)
    for el in context.locator("textarea:visible").all():
        try:
            info = el.evaluate("""e => {
                const lab = (e.labels && e.labels[0] ? e.labels[0].innerText : '') + ' ' +
                            (e.getAttribute('aria-label') || '') + ' ' + (e.placeholder || '') + ' ' +
                            (e.name || '') + ' ' + (e.id || '');
                const box = e.closest('li, .application-question, [class*=field], fieldset');
                const own = box && box.querySelectorAll('textarea').length === 1;  // the block is just this box
                return {hint: lab + ' ' + (own ? box.innerText.slice(0, 300) : ''), value: e.value};
            }""")
        except Exception:
            continue
        if COVER_TEXT_HINT.search(info["hint"]) and not info["value"].strip():
            el.fill(text)
            print("  [Cover letter] Pasted into the cover letter box.")
            return True
    return False


def _file_to_upload(docx_path: str, accept: str | None) -> str:
    """The PDF copy when there is one and the field takes PDFs (most do), else the .docx."""
    pdf, accept = pdf_path_for(docx_path), (accept or "").lower()
    if os.path.exists(pdf) and (not accept or "pdf" in accept or "*" in accept):
        return pdf
    return docx_path


def _upload_cv(context, cv_path: str) -> bool:
    """Uploads the CV to the most likely resume field (works for hidden inputs too). Skips if already attached."""
    file_inputs = context.locator("input[type='file']")
    n = file_inputs.count()
    if n == 0:
        return False
    best = None
    for i in range(n):
        el = file_inputs.nth(i)
        hint = " ".join([el.get_attribute("name") or "", el.get_attribute("id") or "",
                         el.get_attribute("aria-label") or "", el.get_attribute("accept") or ""]).lower()
        if "cover" in hint:
            continue
        if any(k in hint for k in ("resume", "cv", "curriculum")):
            best = el
            break
        best = best or el
    if best is None:
        return False
    try:
        if best.evaluate("e => e.files && e.files.length > 0"):
            return True
    except Exception:
        pass
    handle = best.element_handle()
    cv_path = _file_to_upload(cv_path, best.get_attribute("accept"))
    best.set_input_files(cv_path)
    page = best.page
    page.wait_for_timeout(1500)
    # Accepted if the input now holds the file, the site swapped it for a file "chip",
    # or the file name is shown on the page.
    try:
        if handle.evaluate("e => !e.isConnected || (e.files && e.files.length > 0)"):
            return True
    except Exception:
        return True  # input was detached by the site after upload
    try:
        return os.path.basename(cv_path)[:30] in context.locator("body").inner_text()
    except Exception:
        return False


LOCATION_SUGGESTIONS = ".dropdown-location, [role=option], .pac-item, [class*=suggestion] li, [class*=autocomplete] li"


def _fill_location(context, el, value: str):
    """Types the city and picks the matching suggestion if the site shows a place picker (e.g. Lever)."""
    city = value.split(",")[0].strip()
    el.click()
    el.fill("")
    el.type(city, delay=60)
    for _ in range(12):  # suggestions load asynchronously (can take a few seconds)
        context.wait_for_timeout(500)
        items = context.locator(LOCATION_SUGGESTIONS).filter(has_text=city)
        all_texts = [t.strip() for t in items.all_inner_texts()]
        texts = [t for t in all_texts if t]
        if texts:
            choice = screening.pick_location(texts, value)
            if choice:
                items.nth(all_texts.index(choice)).click()
                return
            break
    el.fill(value)  # plain text field, or no suggestion in your country


def _fill_matching_inputs(context, cv_path: str) -> tuple[bool, int]:
    cv_uploaded = False
    fields_filled = 0

    try:
        cv_uploaded = _upload_cv(context, cv_path)
    except Exception:
        pass

    field_rules = [
        (["first_name", "firstname", "first-name", "first name", "fname", "given-name", "given name"], CANDIDATE_PROFILE["first_name"]),
        (["last_name", "lastname", "last-name", "last name", "lname", "family-name", "family name", "surname"], CANDIDATE_PROFILE["last_name"]),
        (["full_name", "fullname", "full-name", "full name", "candidate_name", "applicant_name", "your name"], CANDIDATE_PROFILE["full_name"]),
        (["email", "e-mail"], CANDIDATE_PROFILE["email"]),
        (["phone", "mobile", "telephone", "tel"], CANDIDATE_PROFILE["phone"]),
        (["current company", "current_company", "current employer", "employer", "org"], CANDIDATE_PROFILE["current_company"]),
        (["location", "city", "address"], CANDIDATE_PROFILE["location"]),
        (["linkedin"], CANDIDATE_PROFILE["linkedin"]),
        (["github"], CANDIDATE_PROFILE["github"]),
        (["portfolio", "website", "personal site", "url"], CANDIDATE_PROFILE["portfolio"]),
    ]

    inputs = context.locator("input:not([type='hidden']):not([type='file']):not([type='submit']):not([type='button']):not([type='checkbox']):not([type='radio'])")
    count = inputs.count()

    for i in range(count):
        el = inputs.nth(i)
        try:
            if not el.is_visible() or not el.is_editable() or el.input_value().strip():
                continue
            # Never type into dropdowns/autocomplete pickers (e.g. "Are you Hispanic/Latino?") - leave those to you.
            if (el.get_attribute("role") == "combobox"
                    or (el.get_attribute("aria-autocomplete") or "") in ("list", "both")
                    or el.get_attribute("list")):
                continue

            label_text = el.evaluate(
                "e => [...(e.labels || [])].map(l => l.innerText).join(' ') + ' ' + "
                "(e.getAttribute('aria-labelledby') || '').split(' ').map(id => "
                "(document.getElementById(id) || {}).innerText || '').join(' ')"
            )
            attrs = " ".join([
                el.get_attribute("name") or "",
                el.get_attribute("id") or "",
                el.get_attribute("placeholder") or "",
                el.get_attribute("aria-label") or "",
                el.get_attribute("autocomplete") or "",
                el.get_attribute("type") or "",
                label_text or "",
            ]).lower()

            if any(k in attrs for k in ("search", "keyword", "password", "captcha")):
                continue

            if re.search(r"\bname\b|^name|_name", attrs) and not any(
                    k in attrs for k in ["first", "last", "given", "family", "surname", "company", "user", "file"]):
                el.fill(CANDIDATE_PROFILE["full_name"])
                fields_filled += 1
                continue

            for keywords, value in field_rules:
                # keyword must start a word: "city" matches "current city" but not "ethnicity"
                if value and any(re.search(r"(?<![a-z])" + re.escape(kw), attrs) for kw in keywords):
                    if value == CANDIDATE_PROFILE["location"]:
                        _fill_location(context, el, value)
                    else:
                        el.fill(value)
                    fields_filled += 1
                    break
        except Exception:
            continue

    return cv_uploaded, fields_filled

# --- Browser used for auto-fill --------------------------------------------
# A dedicated, persistent Chrome profile: sign in to Google/LinkedIn once and it is remembered.
# Uses your installed Google Chrome (Google blocks sign-in on Playwright's bundled test browser).
BROWSER_PROFILE_DIR = os.path.abspath(os.environ.get("JOB_AGENT_BROWSER_PROFILE", ".browser_profile"))


def _launch_persistent_browser(p):
    kwargs = dict(
        user_data_dir=BROWSER_PROFILE_DIR,
        headless=False,
        no_viewport=True,
        args=["--disable-blink-features=AutomationControlled", "--start-maximized"],
        ignore_default_args=["--enable-automation"],
    )
    try:
        return p.chromium.launch_persistent_context(channel="chrome", **kwargs)
    except Exception as e:
        print(f"  [Browser] Google Chrome unavailable ({str(e).splitlines()[0][:100]}); using bundled Chromium.")
        return p.chromium.launch_persistent_context(**kwargs)


def open_in_default_browser(job_url: str, cv_path: str | None = None):
    """No automation: open the job in your normal browser (already signed in) and show the CV in Finder."""
    import webbrowser
    webbrowser.open(job_url)
    if cv_path and os.path.exists(cv_path):
        open_file(cv_path, reveal=True)


def _safe_fill(context, cv_path: str) -> tuple[bool, int]:
    """Fill one page/frame; ignore frames that detach or close mid-way (ads, cookie banners, redirects)."""
    try:
        cv, count = _fill_matching_inputs(context, cv_path)
        if _attach_cover_letter(context, cover_letter_path_for(cv_path)):
            count += 1
        return cv, count
    except Exception as e:
        print(f"  [Autofill] Skipped a frame: {str(e).splitlines()[0][:120]}")
        return False, 0


APPLY_PATTERNS = [
    r"easy apply",
    r"apply on company (website|site)",
    r"apply now",
    r"apply for (this|the) (job|position|role)",
    r"^\s*apply\s*$",
    r"^\s*apply\b",
]
NEXT_PATTERN = re.compile(r"^\s*(next|continue|continue to next step|review|review your application|save and continue|proceed)\s*$", re.I)
SUBMIT_PATTERN = re.compile(r"(submit( your)? application|^\s*submit\s*$|send application|^\s*finish\s*$)", re.I)
LOGIN_HINTS = ("login", "signin", "sign-in", "authwall", "checkpoint", "/auth", "secure.indeed.com")
SIGN_IN_WAIT_SECONDS = int(os.environ.get("SIGN_IN_WAIT_SECONDS", "240"))


def _first_visible(page, role: str, pattern) -> object | None:
    try:
        loc = page.get_by_role(role, name=pattern)
        for i in range(min(loc.count(), 10)):
            el = loc.nth(i)
            if el.is_visible():
                return el
    except Exception:
        pass
    return None


def _find_apply_button(page):
    for pat in APPLY_PATTERNS:
        rx = re.compile(pat, re.I)
        for role in ("button", "link"):
            el = _first_visible(page, role, rx)
            if el is not None:
                return el
    return None


def _looks_like_login(page) -> bool:
    url = (page.url or "").lower()
    return any(h in url for h in LOGIN_HINTS)


def _fill_everywhere(page, cv_path: str) -> tuple[bool, int]:
    cv_uploaded, total = _safe_fill(page, cv_path)
    if not page.is_closed():
        for frame in list(page.frames):
            if frame == page.main_frame or frame.is_detached():
                continue
            f_cv, f_count = _safe_fill(frame, cv_path)
            cv_uploaded = cv_uploaded or f_cv
            total += f_count
    return cv_uploaded, total


def _click_and_follow(context, page, el):
    """Clicks an element; if it opens a new tab, returns that tab instead."""
    before = set(context.pages)
    el.click()
    page.wait_for_timeout(3000)
    new_pages = [pg for pg in context.pages if pg not in before and not pg.is_closed()]
    if new_pages:
        page = new_pages[-1]
        try:
            page.wait_for_load_state("domcontentloaded", timeout=30000)
        except Exception:
            pass
        page.bring_to_front()
        page.wait_for_timeout(2000)
    return page


def _highlight(el):
    try:
        el.evaluate("e => { e.scrollIntoView({block: 'center'}); e.style.outline = '4px solid #e11d48'; "
                    "e.style.outlineOffset = '3px'; e.style.boxShadow = '0 0 0 8px rgba(225,29,72,.25)'; }")
    except Exception:
        pass


def _page_signature(page) -> str:
    try:
        return page.evaluate("() => (document.querySelector('[role=dialog]') || document.body).innerText.slice(0, 4000)")
    except Exception:
        return ""


CONFIRMATION_PATTERN = re.compile(
    r"(application (was |has been )?(sent|submitted|received)|your application (was |has been )?(sent|submitted)|"
    r"thank(s| you) for (applying|your application)|successfully (applied|submitted))", re.I)
APPLICATIONS_LOG_FILE = "applications_log.json"


def _empty_required_fields(page) -> list[str]:
    """Labels of visible required fields that are still empty (inputs, textareas, selects, radio groups)."""
    js = """() => {
      const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
      const dialogs = [...document.querySelectorAll('[role=dialog], dialog')]
        .filter(d => vis(d) && d.querySelector('input, textarea, select'));
      const root = dialogs.length ? dialogs[dialogs.length - 1] : document;
      const label = e => ((e.labels && e.labels[0] && e.labels[0].innerText)
                          || (e.getAttribute('aria-labelledby') && (document.getElementById(
                                e.getAttribute('aria-labelledby').split(' ')[0]) || {}).innerText)
                          || e.getAttribute('aria-label') || e.name || e.id || e.type || '').trim().slice(0, 80);
      const out = [];
      const doneGroups = new Set();
      for (const e of root.querySelectorAll('input, textarea, select')) {
        const req = e.required || e.getAttribute('aria-required') === 'true';
        if (!req || e.disabled) continue;
        if (e.type === 'file') { if (!e.files || !e.files.length) out.push(label(e)); continue; }
        if (e.type === 'hidden') continue;
        if (e.type === 'radio' || e.type === 'checkbox') {
          if (doneGroups.has(e.name)) continue;
          doneGroups.add(e.name);
          const group = e.name ? root.querySelectorAll(`input[name="${CSS.escape(e.name)}"]`) : [e];
          if (![...group].some(r => r.checked)) {
            const q = e.closest('.application-question, fieldset, [class*=question]') || e.closest('li');
            out.push(((q && q.innerText) || label(e)).trim().split('\\n')[0].slice(0, 80));
          }
          continue;
        }
        if (e.getAttribute('role') === 'combobox') {
          // Custom dropdowns keep the chosen answer a few levels above the <input>.
          let c = e, chosen = '';
          for (let i = 0; i < 4 && c && !chosen; i++) {
            c = c.parentElement;
            const ch = c && c.querySelector('[class*=single-value], [class*=singleValue], [class*=multi-value]');
            chosen = ch ? ch.innerText.trim() : '';
          }
          if (!chosen) out.push(label(e));
          continue;
        }
        if (!vis(e)) continue;
        if (!String(e.value || '').trim()) out.push(label(e));
      }
      return [...new Set(out)];
    }"""
    try:
        return page.evaluate(js)
    except Exception:
        return ["(could not check the form)"]


def _log_application(job_url: str, cv_path: str, outcome: str, answers: list | None = None):
    try:
        entries = json.load(open(APPLICATIONS_LOG_FILE)) if os.path.exists(APPLICATIONS_LOG_FILE) else []
    except (OSError, ValueError):
        entries = []
    entries.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "job_url": job_url,
                    "cv": _short_path(cv_path), "outcome": outcome, "answers": answers or []})
    with open(APPLICATIONS_LOG_FILE, "w") as f:
        json.dump(entries, f, indent=2)


# --- Screening questions -----------------------------------------------------
def _ai_answer_questions(questions: list[dict], job: dict, cv_text: str) -> dict:
    """One Gemini call for all open questions on a step. Returns {id: answer}. Never raises."""
    if not gemini_available() or not questions:
        return {}
    cv_words = {w for w in re.findall(r"[a-z]{5,}", cv_text.lower())}

    def shown_options(opts: list[str]) -> list[str]:
        if len(opts) <= 30:
            return opts
        # Long lists (e.g. every university): show the ones related to the CV, plus "Other"-type options.
        keep = [o for o in opts if cv_words & set(re.findall(r"[a-z]{5,}", o.lower()))
                or re.search(r"other|not listed|prefer not|none", o, re.I)]
        return keep[:40] or opts[:30]

    listing = "\n".join(
        f'- id {q["id"]} ({q["kind"]}{", options: " + " | ".join(shown_options(q["options"])) if q["options"] else ""}): {q["label"][:300]}'
        for q in questions)
    prompt = f"""You are filling in a job application for the candidate whose CV is below.
Answer each application question. Rules:
- Only state facts supported by the CV. Never invent experience, tools, certifications or numbers.
- For questions with options, reply with the exact text of ONE option. For checkbox lists
  ("check all that apply"), reply with every option that applies, separated by commas. If the CV doesn't support "Yes" for an
  experience/skill question, pick the honest option (e.g. "No", "0", "Less than 1 year").
- For "years of experience with X" free-text questions, answer a number backed by the CV (0 if none).
- For open questions (motivation, "why us", "tell us about", "proudest project"), write 3-5 specific, sincere
  first-person sentences. Use real projects, tools and results from the CV and link them to this job and company.
  For "proudest project/accomplishment" questions, pick the CV project most relevant to this job and say why.
  No clichés, no placeholders, no invented numbers.
- Use the candidate's PREVIOUS ANSWERS below for the same or related questions: they are the candidate's own
  words and override anything you'd infer from the CV.
- If you are not sure, or a question can't be answered honestly from the CV or previous answers, use null:
  the candidate will answer it and you'll learn from that.
Return ONLY JSON: {{"answers": {{"<id>": "<answer or null>", ...}}}}

JOB: {job.get("title", "")} at {job.get("company", "")}
JOB DESCRIPTION: {str(job.get("description", ""))[:2500]}
CV: {cv_text[:5000]}

PREVIOUS ANSWERS BY THE CANDIDATE:
{memory.examples_for_ai() or "(none yet)"}

QUESTIONS:
{listing}
"""
    client = _get_client()
    deadline = time.monotonic() + GEMINI_TOTAL_BUDGET_SECONDS
    for model in GEMINI_MODELS:
        if _model_cooldown.get(model, 0) > time.time():
            continue
        remaining = deadline - time.monotonic()
        if remaining < 3:
            break
        try:
            resp = _call_with_deadline(
                lambda: client.models.generate_content(model=model, contents=prompt,
                                                       config={"response_mime_type": "application/json"}),
                min(remaining, GEMINI_TIMEOUT_SECONDS))
            data = json.loads((resp.text or "").strip().removeprefix("```json").removesuffix("```").strip())
            answers = data.get("answers", data) if isinstance(data, dict) else {}
            if isinstance(answers, list):  # some models return [{"id": .., "answer": ..}]
                answers = {str(a.get("id")): a.get("answer") for a in answers if isinstance(a, dict)}
            answers = {str(k): v for k, v in answers.items() if v not in (None, "", "null")}
            if not answers:
                print(f"  [Gemini] {model} gave no usable answers: {(resp.text or '')[:150]}")
            return answers
        except Exception as e:
            code = getattr(e, "code", None)
            print(f"  [Gemini] {model} (questions) failed: {code or type(e).__name__}")
            if code == 429:
                _model_cooldown[model] = time.time() + 3600
                continue
            if code == 404:
                _model_cooldown[model] = time.time() + 24 * 3600
            elif code in (429, 500, 503, 504) or isinstance(e, TimeoutError):
                _model_cooldown[model] = time.time() + 180
    return {}


def _base_cv_text() -> str:
    try:
        return "\n".join(p.text for p in Document(BASE_CV_PATH).paragraphs if p.text.strip())
    except Exception:
        return ""


def _name_answer(label: str) -> str | None:
    """Name questions the basic filler can miss, e.g. "Legal Name (if different than above)"."""
    q = label.lower()
    c = CANDIDATE_PROFILE
    if re.search(r"legal name|full name|your name\b|^name\b", q):
        return c.get("full_name") or None
    if re.search(r"preferred (first )?name|first name|given name", q):
        return c.get("first_name") or None
    if re.search(r"last name|surname|family name", q):
        return c.get("last_name") or None
    return None


def answer_screening_questions(frame, job: dict, profile: dict, use_ai: bool = True, log=print) -> list[dict]:
    """Answers the unanswered questions in one page/frame. Returns what was done for each question:
    {"question", "answer", "source"} where source is "your profile", "AI", "template" or "left for you".
    Runs a second pass for questions that only appear after an answer (e.g. race after "Hispanic/Latino: No")."""
    records = _answer_pass(frame, job, profile, use_ai, set())
    if any(r["answer"] for r in records):
        try:
            frame.wait_for_timeout(800)
        except Exception:
            pass
        records += _answer_pass(frame, job, profile, use_ai, {r["question"] for r in records})
    for r in records:
        log(f"  [Q] {r['source']:28} {r['question'][:60]} -> {str(r['answer'])[:50]}")
    return records


def _answer_pass(frame, job: dict, profile: dict, use_ai: bool, done_labels: set) -> list[dict]:
    records = []
    cv_text = _base_cv_text()
    company = (job or {}).get("company", "")
    learned_all = memory.load()
    open_qs = []
    for q in screening.collect_questions(frame):
        if q["filled"] or not q["label"].strip() or q["label"][:150] in done_labels:
            continue
        answer, topic = screening.rule_answer(q["label"], profile, cv_text, company)
        name_answer = _name_answer(q["label"]) if q["kind"] in ("text", "textarea") else None
        if name_answer:
            answer, topic = name_answer, "name"
        if topic == "source" and q["options"]:
            answer = next((c for c in screening.source_candidates(answer, company)
                           if screening.pick_option(q["options"], c)), None)
        if topic == "university" and q["options"]:
            p = {**screening.DEFAULT_PROFILE, **(profile or {})}
            tries = [p["university"]] + [u.strip() for u in p["other_universities"].split(",") if u.strip()]
            answer = next((u for u in tries if screening.pick_option(q["options"], u)), None) \
                or next((o for o in q["options"] if re.search(r"other|not listed", o, re.I)), None)
        salary_note = ""
        if topic == "salary" and answer:
            home = (profile or {}).get("salary_currency") or "USD"
            if q["options"]:  # salary-range dropdown: pick the band your expectation falls in
                answer = salary.pick_band(q["options"], answer, q["label"], job or {}, home) or answer
            else:
                answer, salary_note = salary.localise(answer, q["label"], job or {}, home,
                                                      numeric=q.get("type") == "number")
        if topic == "race" and q["options"]:
            answer = screening.pick_race(q["options"], answer, (profile or {}).get("country", ""))
        learned = None if topic in ("name", "salary", "location") else memory.lookup(q["label"], company, learned_all)
        if learned and (not q["options"] or screening.pick_option(q["options"], learned["answer"].split(",")[0])):
            answer, topic = learned["answer"], "learned"
        if topic:
            if answer and screening.apply_answer(frame, q, answer):
                source = ("learned from your earlier answer" if topic == "learned"
                          else f"your profile ({topic}{', ' + salary_note if salary_note else ''})")
                records.append({"question": q["label"][:150], "answer": answer, "source": source})
            elif q["required"]:
                records.append({"question": q["label"][:150], "answer": "", "source": "left for you"
                                + ("" if answer else f" — add '{topic}' to your screening answers")})
            continue
        if not q["required"] and not screening.worth_answering(q):
            continue  # optional and unknown: leave it (but essay questions like "Why us?" are answered)
        if screening.SENSITIVE.search(q["label"]):
            records.append({"question": q["label"][:150], "answer": "", "source": "left for you (personal)"})
            continue
        open_qs.append(q)

    if open_qs:
        ai = _ai_answer_questions(open_qs, job or {}, cv_text) if use_ai else {}
        for q in open_qs:
            answer, source = ai.get(str(q["id"])), "AI"
            if not answer and q["kind"] in ("text", "textarea"):
                answer, source = screening.offline_answer(q["label"], job or {}), "template"
            if answer and screening.apply_answer(frame, q, str(answer)):
                records.append({"question": q["label"][:150], "answer": str(answer), "source": source})
            else:
                records.append({"question": q["label"][:150], "answer": "", "source": "left for you"})
    return records


def _wait_for_content(page, form: bool = False):
    """Waits for JavaScript-heavy pages (e.g. Ashby) to render buttons or form fields."""
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    selector = "input:not([type=hidden]), textarea" if form else "button, a, input:not([type=hidden])"
    try:
        page.wait_for_selector(selector, state="attached", timeout=10000)
    except Exception:
        pass
    page.wait_for_timeout(1000)


def _run_application_flow(context, page, job_url: str, cv_path: str, log=print, auto_submit: bool = False,
                          job: dict | None = None, profile: dict | None = None,
                          answer_questions: bool = False, use_ai: bool = True) -> dict:
    """Opens the job, clicks Apply, fills each step and stops at the final Submit button.
    With auto_submit=True it clicks Submit itself, but only when the CV is attached and no required field is empty."""
    result = {"cv_uploaded": False, "fields_filled": 0, "steps": 0, "reached_submit": False,
              "clicked_apply": False, "submitted": False, "manual_only": False, "status": "", "final_url": job_url,
              "answers": []}
    answered_labels = set()

    def stop_if_restricted() -> bool:
        if job_sources.is_manual_only(page.url):
            result.update(manual_only=True, final_url=page.url,
                          status="This job is on a site that doesn't allow bots (LinkedIn/Indeed etc.), "
                                 "so it was opened in your normal browser to apply yourself.")
            log(f"  [Apply] {result['status']}")
            return True
        return False

    page.goto(job_url, timeout=60000, wait_until="domcontentloaded")
    _wait_for_content(page)
    if stop_if_restricted():  # e.g. an Adzuna link that redirects to Indeed
        return result

    # 1) Find the Apply button, waiting for you to sign in if the site asks.
    apply_btn = _find_apply_button(page)
    if apply_btn is None and _looks_like_login(page) or apply_btn is None and _first_visible(page, "button", re.compile(r"sign in|log in", re.I)):
        log(f"  [Apply] Waiting up to {SIGN_IN_WAIT_SECONDS}s for you to sign in...")
        deadline = time.monotonic() + SIGN_IN_WAIT_SECONDS
        while apply_btn is None and time.monotonic() < deadline and not page.is_closed():
            page.wait_for_timeout(2000)
            if not _looks_like_login(page) and job_url.split("?")[0] not in page.url:
                try:
                    page.goto(job_url, timeout=60000, wait_until="domcontentloaded")
                    page.wait_for_timeout(2000)
                except Exception:
                    pass
            apply_btn = _find_apply_button(page)

    # 2) Click Apply (up to 2 hops: job board -> company careers page -> its own Apply button).
    for _ in range(2):
        if apply_btn is None:
            break
        log(f"  [Apply] Clicking '{(apply_btn.inner_text() or '').strip()[:40]}'")
        page = _click_and_follow(context, page, apply_btn)
        result["clicked_apply"] = True
        if stop_if_restricted():
            return result
        if page.locator("input:visible, textarea:visible").count() > 0 or page.locator("[role=dialog]").count() > 0:
            break
        apply_btn = _find_apply_button(page)

    # 3) Fill the form, step by step, until the Submit button shows up.
    _wait_for_content(page, form=True)
    for step in range(12):
        cv, filled = _fill_everywhere(page, cv_path)
        result["cv_uploaded"] = result["cv_uploaded"] or cv
        result["fields_filled"] += filled
        if answer_questions:
            for frame in [page.main_frame] + [f for f in page.frames if f != page.main_frame and not f.is_detached()]:
                for rec in answer_screening_questions(frame, job or {}, profile or {}, use_ai=use_ai, log=log):
                    if rec["question"] not in answered_labels or rec["answer"]:
                        answered_labels.add(rec["question"])
                        result["answers"] = [a for a in result["answers"] if a["question"] != rec["question"]] + [rec]

        submit_btn = _first_visible(page, "button", SUBMIT_PATTERN)
        if submit_btn is not None:
            result["reached_submit"] = True
            if auto_submit:
                missing = _empty_required_fields(page)
                if not result["cv_uploaded"]:
                    result["status"] = "Not auto-submitted: no CV was attached. Check and submit it yourself."
                elif missing:
                    result["status"] = ("Not auto-submitted: these required fields are empty: "
                                        + ", ".join(missing[:5]) + ". Fill them and submit yourself.")
                elif not submit_btn.is_enabled():
                    result["status"] = "Not auto-submitted: the Submit button is disabled. Check the form."
                else:
                    log("  [Apply] Auto-submitting...")
                    submit_btn.click()
                    page.wait_for_timeout(4000)
                    try:
                        body = page.inner_text("body")[:20000]
                    except Exception:
                        body = ""
                    still_there = _first_visible(page, "button", SUBMIT_PATTERN) is not None
                    if CONFIRMATION_PATTERN.search(body) or not still_there:
                        result["submitted"] = True
                        result["status"] = ("Submitted ✅ (the site confirmed it)." if CONFIRMATION_PATTERN.search(body)
                                            else "Submitted (no confirmation message seen — check your email).")
                    else:
                        result["status"] = "Clicked Submit, but the form is still showing. Check the window for errors."
            if not result["submitted"]:
                _highlight(_first_visible(page, "button", SUBMIT_PATTERN) or submit_btn)
            break

        next_btn = _first_visible(page, "button", NEXT_PATTERN)
        if next_btn is None or not next_btn.is_enabled():
            break
        before = _page_signature(page)
        next_btn.click()
        page.wait_for_timeout(1800)
        result["steps"] += 1
        if _page_signature(page) == before:
            result["steps"] -= 1  # the click didn't move to a new step
            _highlight(next_btn)
            result["status"] = "A step needs your answer (a required question the agent can't fill)."
            break

    result["final_url"] = page.url
    if result["answers"]:
        still_missing = [m.lower() for m in _empty_required_fields(page)]
        def still_empty(question: str) -> bool:
            ql = question.lower()[:40]
            return any(ql in m or m[:40] in question.lower() for m in still_missing)
        result["answers"] = [a for a in result["answers"] if a["answer"] or still_empty(a["question"])]
    if result["status"]:
        pass
    elif result["reached_submit"]:
        result["status"] = "Reached the final step. Check everything, then click the highlighted Submit button."
    elif not result["clicked_apply"]:
        result["status"] = ("Couldn't find an Apply button (the job may be closed, or the site needs you to sign in). "
                            "Click Apply yourself in the open window.")
    elif not result["status"]:
        result["status"] = "Filled what it could. Finish the remaining fields and submit in the open window."
    log(f"  [Apply] {result['status']}")
    return result


def _snapshot_answers(browser) -> dict:
    """{question label: (kind, current value)} for every question in every open tab/frame."""
    snap = {}
    for pg in list(browser.pages):
        try:
            frames = [pg.main_frame] + [f for f in pg.frames if f != pg.main_frame and not f.is_detached()]
        except Exception:
            continue
        for fr in frames:
            for q in screening.collect_questions(fr):
                if q["label"].strip() and q.get("value"):
                    snap[q["label"].strip()] = (q["kind"], q["value"])
    return snap


def _same_answer(given: str, agent_answer: str) -> bool:
    """True if what's on the form is what the agent put there (e.g. 'Yes, I consent' for 'Yes')."""
    g, a = screening._norm(given), screening._norm(agent_answer)
    return bool(g == a or screening.pick_option([given], agent_answer) or a and (a in g or g in a))


def _watch_and_learn(browser, agent_records: list[dict], job: dict) -> list[dict]:
    """While you finish the form, notes what you fill in. When you close the window, saves:
    - answers to questions the agent left for you (or never saw, e.g. later steps)
    - answers you changed from what the agent filled in (corrections)."""
    closed = {"yes": False}
    browser.on("close", lambda *_: closed.update(yes=True))
    agent = {r["question"][:150]: r.get("answer", "") for r in agent_records}
    latest = {}
    while not closed["yes"]:
        try:
            latest.update(_snapshot_answers(browser))
            pages = [p for p in browser.pages if not p.is_closed()]
            if not pages:
                break
            pages[-1].wait_for_timeout(2000)
        except Exception:
            break  # browser closed or crashed
    learned = []
    for label, (kind, value) in latest.items():
        agent_answer = agent.get(label[:150], "")
        if agent_answer and _same_answer(value, agent_answer):
            continue  # agent's own answer, unchanged
        if memory.remember(label, value, kind, job.get("company", "")):
            learned.append({"question": label[:150], "answer": value,
                            "why": "you corrected it" if agent_answer else "you answered it"})
    return learned


def auto_fill_application(job_url: str, cv_path: str, wait_for_user: bool = True, auto_submit: bool = False,
                          job: dict | None = None, profile: dict | None = None,
                          answer_questions: bool = False, use_ai: bool = True) -> dict:
    """Opens the job in Chrome, clicks Apply, uploads the CV, fills contact fields and steps through the
    form, stopping at the final Submit button so you can check and submit it yourself.
    Never raises if the browser/page is closed. Waits until you quit the browser window."""
    result = {"cv_uploaded": False, "fields_filled": 0, "steps": 0, "reached_submit": False,
              "clicked_apply": False, "submitted": False, "manual_only": False, "status": "", "error": None,
              "answers": [], "learned": []}
    if job_sources.is_manual_only(job_url):
        open_in_default_browser(job_url, cv_path)
        result.update(manual_only=True, status="LinkedIn/Indeed job: opened in your normal browser and showed the "
                                               "tailored CV in Finder. Apply there yourself.")
        _log_application(job_url, cv_path, "manual - opened in normal browser")
        return result
    print(f"\nLaunching browser for: {job_url}")
    try:
        with sync_playwright() as p:
            browser = _launch_persistent_browser(p)
            try:
                page = browser.pages[0] if browser.pages else browser.new_page()
                try:
                    result.update(_run_application_flow(browser, page, job_url, cv_path, auto_submit=auto_submit,
                                                        job=job, profile=profile,
                                                        answer_questions=answer_questions, use_ai=use_ai))
                except Exception as e:
                    result["error"] = str(e).splitlines()[0][:200]
                    print(f"  [Autofill] Stopped early: {result['error']}")
                print(f"CV uploaded: {result['cv_uploaded']} | fields filled: {result['fields_filled']} | "
                      f"steps: {result['steps']}. Tailored CV: {cv_path}")

                if result["manual_only"]:
                    browser.close()
                    open_in_default_browser(result["final_url"], cv_path)
                    _log_application(job_url, cv_path, "manual - redirected to " + result["final_url"][:80])
                    return result
                _log_application(job_url, cv_path, "submitted" if result["submitted"] else
                                 ("error: " + result["error"]) if result["error"] else "prepared - submit manually",
                                 result.get("answers"))
                if result["submitted"]:
                    print("Application submitted. Closing the browser in 5 seconds...")
                    try:
                        browser.pages[-1].wait_for_timeout(5000)
                    except Exception:
                        pass
                elif wait_for_user:
                    print("\nCheck the application in the browser and submit it yourself. "
                          "Quit the browser window (Cmd+Q) when you're done.")
                    result["learned"] = _watch_and_learn(browser, result.get("answers", []), job or {})
                    if result["learned"]:
                        print(f"Learned {len(result['learned'])} answer(s) from you for next time.")
            finally:
                try:
                    browser.close()
                except Exception:
                    pass
    except Exception as e:
        msg = str(e).splitlines()[0][:200]
        print(f"  [Autofill] Stopped early: {msg}")
        result["error"] = msg
    return result

def run_agent():
    ensure_base_cv_exists()
    notify_only = "--notify-only" in sys.argv
    pending_jobs = scrape_and_queue_new_roles()
    
    if not pending_jobs:
        print("\nNo pending or new matching jobs found.")
        return

    if notify_only:
        print(f"\nQueue updated: {len(pending_jobs)} job(s) waiting in {PENDING_JOBS_FILE}.")
        return

    seen_urls = load_seen_jobs()
    remaining_pending = list(pending_jobs)

    for idx, job in enumerate(pending_jobs):
        print("=" * 60)
        print(f"[{idx + 1}/{len(pending_jobs)}] {job['title']} | {job['company']}")
        print(f"Region:   {job['search_region']} ({job['location']})")
        print(f"Category: {job['target_category']}")
        print(f"Link:     {job['job_url']}")
        print("=" * 60)

        approval = input("Approve to tailor CV and open application? (y/n/skip/quit): ").strip().lower()
        
        if approval == "quit":
            break
        elif approval == "skip":
            continue
        elif approval in ("y", "n"):
            if approval == "y":
                print("Tailoring CV...")
                tailored_path = tailor_cv(
                    job["title"],
                    job["company"],
                    job.get("description", "")
                )
                print(f"CV tailored via: {LAST_TAILOR_SOURCE}")
                res = auto_fill_application(job.get("apply_url") or job["job_url"], tailored_path)
                record_application(job, tailored_path, "Applied" if res.get("submitted") else UNFINISHED,
                                   res.get("status", ""))
                if not res.get("submitted"):
                    print("Not submitted: the job stays in your list. Mark it Applied in the dashboard when done.")
                    continue

            seen_urls.add(job["job_url"])
            save_seen_jobs(seen_urls)
            remaining_pending = [j for j in remaining_pending if j["job_url"] != job["job_url"]]
            save_pending_jobs(remaining_pending)

if __name__ == "__main__":
    run_agent()
