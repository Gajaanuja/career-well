import importlib
import os
import sys
import time
from datetime import datetime, timezone
import streamlit as st


# Streamlit re-runs app.py on every change, but keeps the modules it imports in memory. Reload our own
# modules when their file has changed, so code updates work without restarting the app.
# (The modification times are kept in sys.modules so they survive Streamlit's re-runs of this script.)
_MTIMES = sys.modules.setdefault("_job_finder_mtimes", type(sys)("_job_finder_mtimes")).__dict__.setdefault("m", {})


def _load_fresh_modules():
    changed = False
    for name in ("job_sources", "screening", "salary", "memory", "pdf_export", "job_agent"):  # job_agent last: it imports the others
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), f"{name}.py")
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        mod = sys.modules.get(name)
        # Not tracked yet = possibly loaded by an older version of this app: reload once to be safe.
        if mod is not None and (changed or _MTIMES.get(name) != mtime):
            importlib.reload(mod)
            changed = True
        _MTIMES[name] = mtime


_load_fresh_modules()
import job_agent  # noqa: E402
import job_sources  # noqa: E402
import screening  # noqa: E402
import memory  # noqa: E402

APP_NAME = "CareerWell"
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
import branding  # noqa: E402
branding.install_favicon()  # so Safari shows the CareerWell icon too
st.set_page_config(page_title=APP_NAME, page_icon=os.path.join(ASSETS, "icon.png"), layout="wide")


def _logo_path() -> str:
    """The logo with dark text on a light theme, light text on a dark theme."""
    try:
        dark = (st.context.theme.type or "light") == "dark"
    except AttributeError:
        dark = False
    return os.path.join(ASSETS, "logo-dark.svg" if dark else "logo.svg")


st.logo(_logo_path(), icon_image=os.path.join(ASSETS, "icon.svg"), size="large")

PREVIEW_DIR = "previews"
settings = job_agent.load_app_settings()
preview_confirmed = settings.get("cv_preview_confirmed", False)

# Country list shown by name ("Sweden", "United Kingdom"), alphabetically.
REGION_CHOICES = sorted(job_sources.ALL_REGIONS, key=job_sources.place_name)
GEMINI_KEY_URL = "https://aistudio.google.com/apikey"
JOOBLE_KEY_URL = "https://jooble.org/api/about"


def find_jobs_now():
    bar = st.progress(0.0, text="Getting ready to search job sites...")
    started = time.time()

    def progress(done: int, total: int, running: list[str]):
        if not total:
            return
        waiting = ", ".join(running[:3]) + (f" and {len(running) - 3} more" if len(running) > 3 else "")
        bar.progress(done / total, text=f"Searched {done} of {total} job sites ({int(time.time() - started)}s)"
                                        + (f" — still searching: {waiting}" if waiting else ""))

    before = len(job_agent.load_pending_jobs())
    before_li = len(job_agent.load_linkedin_jobs())
    job_agent.scrape_and_queue_new_roles(force=True, progress=progress)
    bar.progress(1.0, text="Done — adding new jobs to your list")
    new_li = len(job_agent.load_linkedin_jobs()) - before_li
    st.session_state["found_msg"] = (f"Found {len(job_agent.load_pending_jobs()) - before} new job(s)"
                                     + (f" and {new_li} on LinkedIn (💼 LinkedIn tab)" if new_li else "")
                                     + f" in {int(time.time() - started)}s.")
    st.session_state["search_log"] = list(job_agent.LAST_SEARCH_LOG)


# --- First run: a short setup page -------------------------------------------------
# People who already use the app (details + saved preferences) never see it.
if not settings.get("setup_done") and job_agent.profile_ready() and settings.get("pref_presets"):
    settings["setup_done"] = True
    job_agent.save_app_settings(settings)

if not settings.get("setup_done") and not st.session_state.get("skip_setup"):
    st.image(_logo_path(), width=320)
    st.title("👋 Welcome to CareerWell")
    st.markdown(
        "It searches job sites for jobs that fit you, tailors your CV and a cover letter to each one, and helps "
        "you fill in the application. **Set up takes about 2 minutes.** Everything you enter stays on this "
        "computer.")
    contact = job_agent.CANDIDATE_PROFILE
    sp = settings.get("screening_profile", {})
    with st.form("setup"):
        st.subheader("1 · About you")
        st.caption("Used to fill in application forms for you.")
        c1, c2 = st.columns(2)
        name = c1.text_input("Full name *", contact.get("full_name", ""))
        email = c2.text_input("Email *", contact.get("email", ""))
        phone = c1.text_input("Phone (with country code)", contact.get("phone", ""), placeholder="+44 7700 900000")
        linkedin = c2.text_input("LinkedIn profile URL", contact.get("linkedin", ""))
        city = c1.text_input("City you live in", sp.get("city", ""))
        country = c2.text_input("Country you live in *", sp.get("country", ""),
                                help="Remote jobs open to people in your country (or its region) are included.")

        st.subheader("2 · Your CV")
        cv_file = st.file_uploader("Your CV as a Word file (.docx)", type=["docx"],
                                   help="Pages / Google Docs: File → Export/Download → Word (.docx). "
                                        "A CV with **Summary** and **Skills** sections works best.")
        st.caption("Skip it for now and add it later in ⚙️ Settings → 👤 Profile & CV.")

        st.subheader("3 · Jobs you want")
        titles = st.text_area("Job titles, one per line *", placeholder="Data Analyst\nBusiness Analyst\nJunior Accountant",
                              help="Any job whose title contains one of these is shown. Short titles find more jobs.")
        level = st.radio("Experience level", list(job_sources.EXPERIENCE_LEVELS), horizontal=True)
        regions = st.multiselect("Countries to search", REGION_CHOICES, format_func=job_sources.place_name,
                                 placeholder="Pick countries (you can also add whole groups below)")
        groups = st.multiselect("…or add whole groups of countries", list(job_sources.COUNTRY_GROUPS),
                                help=" · ".join(f"**{g}**: {', '.join(job_sources.place_name(r) for r in rs)}"
                                                for g, rs in job_sources.COUNTRY_GROUPS.items()))
        c3, c4 = st.columns(2)
        include_remote = c3.checkbox("Include remote jobs I can do from my country", True)
        english_only = c4.checkbox("Only jobs I can do in English", False,
                                   help="Skips postings in other languages, or that need e.g. fluent German.")

        st.subheader("4 · Optional: free keys for better results")
        gem = st.text_input(f"Gemini AI key — [get a free one]({GEMINI_KEY_URL})", type="password",
                            help="Writes much better tailored CVs and cover letters. Without it a simpler "
                                 "built-in method is used.")
        jooble = st.text_input(f"Jooble key — [get a free one]({JOOBLE_KEY_URL})", type="password",
                               help="Adds jobs from 60+ countries.")
        go = st.form_submit_button("🚀 Save and find jobs", type="primary", width="stretch")

    if st.button("Skip setup for now"):
        st.session_state["skip_setup"] = True
        st.rerun()

    if go:
        all_regions = list(dict.fromkeys(regions + [r for g in groups for r in job_sources.COUNTRY_GROUPS[g]]))
        title_list = [t.strip() for t in titles.splitlines() if t.strip()]
        problems = [msg for bad, msg in (
            (not name.strip(), "your name"), (not email.strip() or "@" not in email, "a valid email"),
            (not country.strip(), "the country you live in"), (not title_list, "at least one job title"),
            (not all_regions and not include_remote, "a country to search (or tick remote jobs)")) if bad]
        if problems:
            st.error("Please add " + ", ".join(problems) + ".")
            st.stop()
        tips = []
        if cv_file is not None:
            try:
                tips = job_agent.save_uploaded_cv(cv_file.getvalue())
            except ValueError as e:
                st.error(str(e))
                st.stop()
        job_agent.save_profile(contact={
            "full_name": name.strip(), "email": email.strip(), "phone": phone.strip(),
            "linkedin": linkedin.strip(), "location": ", ".join(x for x in (city.strip(), country.strip()) if x)})
        settings["screening_profile"] = {**sp, "city": city.strip(), "country": country.strip()}
        pset = job_sources.simple_preference_set(title_list, level, all_regions, include_remote, english_only)
        settings.update(pref_presets={"My jobs": pset}, active_presets=["My jobs"],
                        job_prefs=job_sources.merge_preference_sets([pset]), setup_done=True)
        if jooble.strip():
            settings["jooble_api_key"] = jooble.strip()
        # Start without the example company career pages (add your own in ⚙️ Settings → 🔌 Job sites & keys).
        settings.setdefault("boards", {"greenhouse": [], "lever": [], "ashby": []})
        job_agent.save_app_settings(settings)
        if gem.strip():
            job_agent.set_env_key("GEMINI_API_KEY", gem.strip())
        st.session_state["setup_tips"] = tips
        find_jobs_now()
        st.rerun()
    st.stop()

# Ensure base_cv.docx exists (built from your profile if you haven't uploaded one)
job_agent.ensure_base_cv_exists()

# --- Saved preference sets: several named sets; the search uses all the ticked ones ---
presets = settings.get("pref_presets")
if not presets:  # first run: turn the current preferences into a set
    presets = {"My preferences": settings.get("job_prefs") or {
        k: v for k, v in job_sources.DEFAULT_PREFS.items() if k != "home_country"}}
    settings["pref_presets"] = presets
    settings["active_presets"] = list(presets)
    job_agent.save_app_settings(settings)
active = [n for n in settings.get("active_presets", []) if n in presets] or list(presets)[:1]


def save_presets(active_names):
    settings["pref_presets"] = presets
    settings["active_presets"] = active_names
    settings["job_prefs"] = job_sources.merge_preference_sets([presets[n] for n in active_names])
    job_agent.save_app_settings(settings)


first_name = job_agent.CANDIDATE_PROFILE.get("first_name") or ""
st.title(APP_NAME)
st.caption((f"Hi {first_name}! " if first_name else "")
           + "Jobs from all companies via public job sites and government job services. "
             "Change what you search for in **⚙️ Settings**.")
if not job_agent.profile_ready():
    st.info("👤 Add your name and email in **⚙️ Settings → 👤 Profile & CV** so forms can be filled in for you.")
for tip in st.session_state.pop("setup_tips", []):
    st.warning(f"About your CV: {tip}")

# --- Sidebar: find jobs + filters ---
with st.sidebar:
    st.header("🔎 Find jobs")
    if st.button("🔄 Find New Jobs Now", type="primary", width="stretch"):
        find_jobs_now()
        st.rerun()
    if st.session_state.get("found_msg"):
        st.success(st.session_state.pop("found_msg"))
    if st.session_state.get("search_log"):
        with st.expander("Results by source (last search)"):
            st.caption("'matching' = jobs that fit your job titles and countries. Few results? Add more job "
                       "titles or countries in ⚙️ Settings → 🎯 Job preferences, choose 'Any level', "
                       "or add a free Jooble key.")
            st.code("\n".join(st.session_state["search_log"]), language=None)

    chosen_sets = st.multiselect("Search with", list(presets), active,
                                 help="Your saved job preference sets (edit them in ⚙️ Settings). "
                                      "Tick several to search for all of them at once.")
    if chosen_sets and chosen_sets != active:
        save_presets(chosen_sets)
        st.rerun()
    elif not chosen_sets:
        st.caption("Pick at least one set.")

    st.divider()
    job_agent.prune_pending_jobs()  # hide jobs already applied to / dismissed, and cross-site duplicates
    pending_jobs = job_agent.load_pending_jobs()
    seen_urls = job_agent.load_seen_jobs()
    linkedin_jobs = job_agent.load_linkedin_jobs()

    regions = ["All"] + sorted({j.get("search_region") or "N/A" for j in pending_jobs + linkedin_jobs})
    sources = ["All"] + sorted({j.get("source", "LinkedIn/Indeed (scraped)") for j in pending_jobs})
    categories = ["All"] + sorted({j.get("target_category", "N/A") for j in pending_jobs + linkedin_jobs})

    st.subheader("Filter the lists")
    st.caption("Country, job type, date posted and sort apply to 📥 New jobs and 💼 LinkedIn.")
    selected_region = st.selectbox("Country / region", regions,
                                   format_func=lambda r: r if r in ("All", "N/A") else job_sources.place_name(r))
    selected_category = st.selectbox("Job type", categories)
    selected_access = st.radio("Job sites", ["All", job_sources.OPEN_SITES, job_sources.KEY_SITES],
                               help="Open sites need no sign-up. Adzuna, Jooble and USAJOBS need a free API key "
                                    "(add keys in ⚙️ Settings → 🔌 Job sites & keys). No site charges you anything.")
    selected_source = st.selectbox("Job site", sources, help="📥 New jobs only.")
    POSTED_WITHIN = {"Any time": None, "Last 24 hours": 1, "Last 3 days": 3, "Last 7 days": 7,
                     "Last 14 days": 14, "Last 30 days": 30}
    selected_posted = st.selectbox(
        "Date posted", list(POSTED_WITHIN),
        help="Only show jobs posted within this time. Jobs whose site doesn't give a posting date are hidden "
             "when a time is picked.")
    sort_by = st.radio("Sort by", ["Newest found first", "Newest posted first", "Oldest posted first"],
                       help="Newest found first: jobs from your latest search are at the top, newest posting "
                            "first. Jobs without a posting date go to the end.")
    hide_local = st.checkbox(
        "Hide jobs only for people already living there", value=settings.get("hide_local_only", True),
        help="Hides jobs outside your country that say you must already live there, be a citizen or permanent "
             "resident, already have the right to work there, or that they don't sponsor visas (only if your "
             "Screening answers say you need sponsorship). Applying to those from abroad is a waste of time.")
    if hide_local != settings.get("hide_local_only", True):
        settings["hide_local_only"] = hide_local
        job_agent.save_app_settings(settings)

    st.divider()
    c1, c2 = st.columns(2)
    c1.metric("To review", len(pending_jobs))
    c2.metric("Done / dismissed", len(seen_urls))


# --- Tabs ---
tracker = job_agent.load_tracker()
tracker_keys = {job_agent.job_key(e["company"], e["title"]) for e in tracker if e["status"] != job_agent.UNFINISHED}
unfinished = job_agent.unfinished_keys()


def filter_and_sort(jobs: list) -> list:
    """The sidebar's country, job type, date posted and sort, for any list of jobs."""
    now = datetime.now(timezone.utc)
    max_days = POSTED_WITHIN[selected_posted]
    jobs = [j for j in jobs
            if (selected_region == "All" or (j.get("search_region") or "N/A") == selected_region)
            and (selected_category == "All" or j.get("target_category", "N/A") == selected_category)
            and (not max_days or ((d := job_sources.posted_date(j)) and (now - d).total_seconds() <= max_days * 86400))]
    dated = [j for j in jobs if job_sources.posted_date(j)]
    dated.sort(key=job_sources.posted_date, reverse=sort_by != "Oldest posted first")
    jobs = dated + [j for j in jobs if not job_sources.posted_date(j)]
    if sort_by == "Newest found first":  # stable sort: within one search, newest posting stays first
        jobs.sort(key=lambda j: j.get("found_at") or "", reverse=True)
    return jobs


tab_new, tab_linkedin, tab_apps, tab_cv, tab_settings = st.tabs(
    ["📥 New jobs", f"💼 LinkedIn ({len(linkedin_jobs)})", f"📋 My applications ({len(tracker)})", "🧰 CV tools",
     "⚙️ Settings"])

# ===================================== ⚙️ Settings =====================================
# (Written first: the other tabs use these settings.)
with tab_settings:
    s_profile, s_jobs, s_apply, s_screen, s_learned, s_sources = st.tabs(
        ["👤 Profile & CV", "🎯 Job preferences", "🤖 Applying & AI", "📝 Screening answers",
         "🧠 Learned answers", "🔌 Job sites & keys"])

    # ---------- 👤 Profile & CV ----------
    with s_profile:
        c = job_agent.CANDIDATE_PROFILE
        story = job_agent.STORY
        with st.form("profile_form"):
            st.caption("Used to fill in application forms and on generated CVs / cover letters. "
                       "Saved in profile.json on this computer only.")
            c1, c2 = st.columns(2)
            p_name = c1.text_input("Full name", c.get("full_name", ""))
            p_email = c2.text_input("Email", c.get("email", ""))
            p_phone = c1.text_input("Phone (with country code)", c.get("phone", ""))
            p_loc = c2.text_input("Location (City, Country)", c.get("location", ""))
            p_linkedin = c1.text_input("LinkedIn URL", c.get("linkedin", ""))
            p_github = c2.text_input("GitHub URL", c.get("github", ""))
            p_portfolio = c1.text_input("Portfolio / website", c.get("portfolio", ""))
            p_company = c2.text_input("Current employer", c.get("current_company", ""))
            with st.expander("Cover letter text when AI is off (optional)"):
                st.caption("Used for cover letters and 'Why us?' questions when Gemini isn't set up. "
                           "{title} and {company} are filled in automatically.")
                s_intro = st.text_area("One-line intro about you", story.get("summary_intro", ""), height=68,
                                       placeholder="Data analyst with 2 years of experience in retail, skilled in SQL and Power BI.")
                s_about = st.text_area("A few sentences about you", story.get("about_me_answer", ""), height=90)
                s_why = st.text_area("Why you want the job", story.get("why_us_answer", ""), height=90,
                                     placeholder="I'm excited about the {title} role at {company} because ...")
            if st.form_submit_button("Save profile", type="primary"):
                job_agent.save_profile(
                    contact={"full_name": p_name.strip(), "email": p_email.strip(), "phone": p_phone.strip(),
                             "location": p_loc.strip(), "linkedin": p_linkedin.strip(), "github": p_github.strip(),
                             "portfolio": p_portfolio.strip(), "current_company": p_company.strip(),
                             "first_name": "", "last_name": ""},
                    story={"summary_intro": s_intro.strip(), "about_me_answer": s_about.strip(),
                           "why_us_answer": s_why.strip()})
                st.success("Saved.")
                st.rerun()

        st.markdown("#### Your CV")
        if os.path.exists(job_agent.BASE_CV_PATH):
            st.caption(f"Current base CV: `{os.path.abspath(job_agent.BASE_CV_PATH)}` — every tailored CV "
                       "starts from it.")
            cv1, cv2 = st.columns(2)
            with open(job_agent.BASE_CV_PATH, "rb") as f:
                cv1.download_button("⬇️ Download my base CV", f.read(), file_name="base_cv.docx", width="stretch")
            if cv2.button("📂 Open it", key="open_base_cv", width="stretch"):
                job_agent.open_file(job_agent.BASE_CV_PATH)
        new_cv = st.file_uploader("Upload a new CV (.docx)", type=["docx"], key="cv_upload")
        if new_cv is not None and st.button("Use this CV", type="primary"):
            try:
                for tip in job_agent.save_uploaded_cv(new_cv.getvalue()):
                    st.warning(tip)
                st.success("Done — new tailored CVs start from this one. The previous one is saved as "
                           "base_cv.backup.docx.")
            except ValueError as e:
                st.error(str(e))

        st.divider()
        if st.button("🔁 Run the setup page again"):
            settings["setup_done"] = False
            job_agent.save_app_settings(settings)
            st.session_state.pop("skip_setup", None)
            st.rerun()

    # ---------- 🎯 Job preferences ----------
    with s_jobs:
        st.caption("A **set** is one kind of job search (e.g. 'Data jobs in Europe'). Save several and pick "
                   "which to search with in the sidebar.")
        NEW = "➕ New set"
        edit_name = st.selectbox("Set to edit", list(presets) + [NEW], key="edit_preset")
        prefs = {**job_sources.DEFAULT_PREFS, **(presets.get(edit_name) or {})}
        if edit_name == NEW:
            prefs.update(tracks=[], role_words=[], exclude=[], adzuna_queries=[])
        with st.form("prefs_form"):
            set_name = st.text_input("Set name", "" if edit_name == NEW else edit_name,
                                     placeholder="e.g. Data jobs in Europe")
            tracks_text = st.text_area(
                "Job titles I want — one per line",
                "\n".join(t["name"] if [k.lower() for k in t["keywords"]] == [t["name"].lower()] else
                          f"{t['name']}: {', '.join(t['keywords'])}" for t in prefs["tracks"]),
                height=150, placeholder="Data Analyst\nBusiness Analyst\niOS Developer: ios, swift, swiftui",
                help="A job is shown if its title contains the title (or any word after the colon). "
                     "Example: `iOS Developer: ios, swift, swiftui`")
            c1, c2 = st.columns(2)
            levels = ["(keep my skip words)"] + list(job_sources.EXPERIENCE_LEVELS)
            level = c1.selectbox("Experience level", levels,
                                 help="Sets which titles are skipped, e.g. Entry level skips 'Senior', 'Lead'...")
            max_age = c2.slider("Only jobs posted in the last … days", 1, 60, int(prefs["max_age_days"]))
            regions = st.multiselect("Countries", REGION_CHOICES, format_func=job_sources.place_name,
                                     default=[r for r in prefs["regions"] if r in job_sources.ALL_REGIONS])
            groups = st.multiselect(
                "➕ Add whole groups of countries", list(job_sources.COUNTRY_GROUPS),
                help="Added to the countries above when you save. " + " · ".join(
                    f"**{g}**: {', '.join(job_sources.place_name(r) for r in rs)}"
                    for g, rs in job_sources.COUNTRY_GROUPS.items()))
            extra_regions = st.text_input(
                "Other countries or cities (comma separated)",
                ", ".join(r for r in prefs["regions"] if r not in job_sources.ALL_REGIONS),
                placeholder="e.g. Kosovo, Bosnia, Vietnam",
                help="Anything not in the list. Jobs whose location names it are kept; Jooble also searches there.")
            c3, c4 = st.columns(2)
            include_remote = c3.checkbox("Include remote jobs I can do from my country", prefs["include_remote"])
            english_only = c4.checkbox(
                "Only jobs I can do in English", prefs.get("english_only", False),
                help="Skips postings written in another language, or that require another language "
                     "('fluent German required', 'Dutch C1'). A language that is only 'a plus' is fine.")
            with st.expander("Advanced: skip words, role words, search phrases"):
                exclude = st.text_area("Skip titles containing (comma separated)", ", ".join(prefs["exclude"]),
                                       height=90, help="Remove 'senior', 'lead' etc. here if you want senior roles.")
                use_role_words = st.checkbox("Title must also contain a role word", bool(prefs["role_words"]),
                                             help="Useful for broad words like 'security' (skips 'Security Guard "
                                                  "Sales Manager'). Leave off for most job searches.")
                role_words = st.text_input("Role words (comma separated)",
                                           ", ".join(prefs["role_words"] or job_sources.DEFAULT_PREFS["role_words"]))
                queries = st.text_area("Search phrases sent to job sites (one per line; empty = your job titles)",
                                       "\n".join(prefs["adzuna_queries"]), height=80)
            b1, b2 = st.columns(2)
            save_prefs = b1.form_submit_button("Save set", type="primary", width="stretch")
            delete_prefs = b2.form_submit_button("Delete set", width="stretch",
                                                 disabled=edit_name == NEW or len(presets) == 1)
        if save_prefs:
            regions = list(dict.fromkeys(
                regions + [r for g in groups for r in job_sources.COUNTRY_GROUPS[g]]
                + [r.strip() for r in extra_regions.split(",") if r.strip()]))
            tracks = []
            for line in tracks_text.splitlines():
                if not line.strip():
                    continue
                name, _, kws = line.partition(":")
                words = [w.strip() for w in (kws or name).split(",") if w.strip()]
                tracks.append({"name": name.strip(), "keywords": words})
            set_name = set_name.strip()
            if not set_name:
                st.error("Give the set a name.")
            elif set_name != edit_name and set_name in presets:
                st.error(f"A set called '{set_name}' already exists.")
            elif not tracks or not regions and not include_remote:
                st.error("Add at least one job title and one country (or remote jobs).")
            else:
                if edit_name in presets and set_name != edit_name:  # renamed
                    presets.pop(edit_name)
                    active = [set_name if n == edit_name else n for n in active]
                skip = (job_sources.EXPERIENCE_LEVELS[level] if level in job_sources.EXPERIENCE_LEVELS
                        else [w.strip() for w in exclude.split(",") if w.strip()])
                presets[set_name] = {
                    "tracks": tracks,
                    "role_words": [w.strip() for w in role_words.split(",") if w.strip()] if use_role_words else [],
                    "exclude": skip,
                    "regions": regions, "include_remote": include_remote, "english_only": english_only,
                    "max_age_days": max_age,
                    "adzuna_queries": [q.strip() for q in queries.splitlines() if q.strip()]
                    or [t["name"] for t in tracks],
                }
                if edit_name == NEW:
                    active = active + [set_name]  # a new set is searched straight away
                save_presets(active)
                st.session_state["prefs_saved"] = set_name
                st.session_state.pop("edit_preset", None)
                st.rerun()
        if delete_prefs and edit_name in presets:
            presets.pop(edit_name)
            save_presets([n for n in active if n != edit_name] or list(presets)[:1])
            st.session_state.pop("edit_preset", None)
            st.rerun()
        saved_name = st.session_state.pop("prefs_saved", None)
        if saved_name:
            st.success(f"Saved '{saved_name}'. Click **Find New Jobs Now** in the sidebar to search with: "
                       f"{', '.join(active)}.")
        queued = job_agent.load_pending_jobs()
        stale = [j for j in queued if not job_agent.job_matches_preferences(j, settings.get("job_prefs"))]
        if stale and st.button(f"🧹 Remove {len(stale)} job(s) from New jobs that don't match any more"):
            stale_urls = {j["job_url"] for j in stale}
            job_agent.save_pending_jobs([j for j in queued if j["job_url"] not in stale_urls])
            st.rerun()

    # ---------- 🤖 Applying & AI ----------
    with s_apply:
        BROWSER_MODES = ["Auto-fill in Chrome", "Open in my normal browser"]
        saved_mode = settings.get("browser_mode", BROWSER_MODES[0])
        browser_mode = st.radio(
            "When I approve a job",
            BROWSER_MODES,
            index=BROWSER_MODES.index(saved_mode) if saved_mode in BROWSER_MODES else 0,
            help="Auto-fill uses Google Chrome with its own saved profile: sign in to Google once and it is "
                 "remembered. 'Normal browser' opens the job in your everyday browser (already signed in) and "
                 "shows the CV in its folder, without auto-fill.",
        )
        if browser_mode != settings.get("browser_mode", BROWSER_MODES[0]):
            settings["browser_mode"] = browser_mode
            job_agent.save_app_settings(settings)
        if browser_mode != BROWSER_MODES[0]:
            st.warning("Auto-fill is **off**: approved jobs only open in your normal browser.")

        auto_submit = st.toggle(
            "Auto-submit applications",
            value=settings.get("auto_submit", False),
            disabled=browser_mode != "Auto-fill in Chrome",
            help="Clicks the final Submit button for you, but only when your CV is attached and every required "
                 "field is filled. Otherwise it stops and leaves the window open for you.",
        )
        if auto_submit != settings.get("auto_submit", False):
            settings["auto_submit"] = auto_submit
            job_agent.save_app_settings(settings)
        if auto_submit:
            st.caption("⚠️ Submissions can't be undone. Leave this off until you've checked a few applications.")

        answer_questions = st.toggle(
            "Auto-answer screening questions",
            value=settings.get("answer_questions", True),
            help="Answers from your 📝 Screening answers; AI writes only open questions (e.g. 'Why this "
                 "company?'). Visa, salary, location and similar questions are never guessed.",
        )
        if answer_questions != settings.get("answer_questions", True):
            settings["answer_questions"] = answer_questions
            job_agent.save_app_settings(settings)

        write_cover = st.toggle(
            "Write a cover letter for each job",
            value=settings.get("cover_letter", True),
            help="AI writes a cover letter from your CV and the job description (or uses your text from "
                 "👤 Profile & CV when AI is off). It's uploaded or pasted into cover-letter fields.",
        )
        if write_cover != settings.get("cover_letter", True):
            settings["cover_letter"] = write_cover
            job_agent.save_app_settings(settings)

        always_preview = st.checkbox(
            "Show me the CV before applying",
            value=not preview_confirmed,
            help="On the first application the CV is always shown for review. Tick this to review every time.",
        )

        st.divider()
        st.markdown("#### 🤖 Gemini AI (optional, free)")
        ai_ready = job_agent.gemini_available()
        use_ai = st.toggle(
            "Use Gemini AI for CVs and cover letters",
            value=ai_ready,
            disabled=not ai_ready,
            help="Without Gemini (or when it's busy) a simpler built-in method is used.",
        )
        st.caption(("✅ Gemini is set up." if ai_ready else "Not set up — using the built-in method.")
                   + f" [Get a free key]({GEMINI_KEY_URL}), paste it below and save.")
        gk1, gk2 = st.columns([3, 1])
        gem_key = gk1.text_input("Gemini API key", type="password", label_visibility="collapsed",
                                 placeholder="Paste your Gemini API key")
        if gk2.button("Save key", width="stretch") and gem_key.strip():
            job_agent.set_env_key("GEMINI_API_KEY", gem_key.strip())
            st.rerun()

    # ---------- 📝 Screening answers ----------
    profile = {**screening.DEFAULT_PROFILE, **settings.get("screening_profile", {})}
    profile["salary_currency"] = profile.get("salary_currency") or "USD"
    for _k in ("gender", "veteran_status", "race", "hispanic_latino", "has_security_clearance", "clearance_eligible",
               "languages", "university", "other_universities", "field_of_study", "over_18"):
        profile.setdefault(_k, "")  # older settings (or an older screening.py still loaded) may lack these
    with s_screen:
        blanks = [k for k in ("work_authorized", "needs_sponsorship", "willing_to_relocate", "salary_expectation",
                              "notice_period") if not profile.get(k)]
        st.caption("Answers to questions only you can answer. Leave one blank and the agent leaves that "
                   "question for you to fill in." + (f" **{len(blanks)} important ones are still blank.**"
                                                     if blanks else ""))
        yn = ["", "Yes", "No"]

        def _yn_index(v) -> int:
            v = str(v or "").strip().capitalize()
            return yn.index(v) if v in yn else 0
        with st.form("screening_form"):
            new = dict(profile)
            st.markdown("**Work permission & salary**")
            c1, c2, c3 = st.columns(3)
            new["work_authorized"] = c1.selectbox(
                "Allowed to work in the job's country without a visa?", yn, _yn_index(profile.get("work_authorized", "")))
            new["needs_sponsorship"] = c2.selectbox(
                "Need visa sponsorship (now or in future)?", yn, _yn_index(profile.get("needs_sponsorship", "")))
            new["willing_to_relocate"] = c3.selectbox(
                "Willing to relocate?", yn, _yn_index(profile.get("willing_to_relocate", "")))
            new["salary_expectation"] = st.text_input("Salary expectation (text)", profile["salary_expectation"],
                                                      placeholder="e.g. USD 70,000 per year")
            c1, c2, c0 = st.columns([2, 2, 1.4])
            new["salary_min"] = c1.text_input("Salary min per year (number)", profile["salary_min"], placeholder="65000")
            new["salary_max"] = c2.text_input("Salary max per year (number)", profile["salary_max"], placeholder="80000")
            new["salary_currency"] = c0.text_input(
                "Currency", profile.get("salary_currency") or "USD", max_chars=3,
                help="Yearly amounts above are in this currency. On forms for other countries (or questions "
                     "asking for GBP/EUR/...), they're converted at today's rate and rounded.").upper().strip() or "USD"
            new["notice_period"] = st.text_input("Notice period / earliest start", profile["notice_period"],
                                                 placeholder="e.g. 1 month")
            st.markdown("**Experience & education**")
            c1, c2, c3 = st.columns(3)
            new["years_experience"] = c1.text_input("Years of professional experience", profile["years_experience"])
            new["current_title"] = c2.text_input("Current job title", profile["current_title"])
            new["current_company"] = c3.text_input("Current company", profile["current_company"])
            c3, c4 = st.columns(2)
            new["city"] = c3.text_input("City you live in", profile["city"])
            new["country"] = c4.text_input("Country you live in", profile["country"])
            new["university"] = c3.text_input("Current / last university", profile["university"])
            new["field_of_study"] = c4.text_input("Field of study", profile["field_of_study"])
            new["highest_education"] = c3.text_input("Highest education", profile["highest_education"])
            new["languages"] = c4.text_input("Languages (comma separated)", profile["languages"],
                                             placeholder="e.g. English, Tamil")
            new["how_heard"] = c3.text_input("How you found the job", profile["how_heard"])
            new["over_18"] = c4.selectbox("Over 18?", yn, _yn_index(profile.get("over_18", "")))
            with st.expander("Optional: security clearance and diversity questions (blank = decline to answer)"):
                c5, c6 = st.columns(2)
                new["has_security_clearance"] = c5.selectbox(
                    "Hold an active security clearance?", yn, _yn_index(profile.get("has_security_clearance", "")))
                new["clearance_eligible"] = c6.selectbox(
                    "Eligible to get one?", yn, _yn_index(profile.get("clearance_eligible", "")),
                    help="US government clearances usually require US citizenship.")
                genders = ["", "Female", "Male", "Non-binary"]
                c7, c8 = st.columns(2)
                new["gender"] = c7.selectbox("Gender", genders,
                                             genders.index(profile["gender"]) if profile["gender"] in genders else 0,
                                             help="Blank = decline to self-identify.")
                vets = ["", "I am not a protected veteran", "I am a protected veteran"]
                new["veteran_status"] = c8.selectbox(
                    "Veteran status", vets,
                    vets.index(profile["veteran_status"]) if profile["veteran_status"] in vets else 0,
                    help="Blank = decline to self-identify.")
                c9, c10 = st.columns(2)
                new["race"] = c9.text_input("Race / ethnicity", profile.get("race", ""), placeholder="e.g. Asian",
                                            help="Blank = decline to self-identify.")
                new["hispanic_latino"] = c10.selectbox("Hispanic or Latino?", yn,
                                                       _yn_index(profile.get("hispanic_latino", "")))
                new["eeo_decline"] = st.checkbox("Decline other diversity questions (disability, ...)",
                                                 profile["eeo_decline"])
            if st.form_submit_button("Save answers", type="primary"):
                settings["screening_profile"] = new
                job_agent.save_app_settings(settings)
                st.success("Saved.")
                st.rerun()

    # ---------- 🧠 Learned answers ----------
    with s_learned:
        learned = memory.load()
        st.caption("Questions you answered or corrected yourself in the browser. They're reused for the same "
                   "or very similar question next time, and shown to the AI as examples. Long answers "
                   "(e.g. 'Why us?') are only reused for the same company. Edit or delete rows here.")
        if learned:
            edited = st.data_editor(
                [{"Question": e["question"], "Answer": e["answer"], "Company": e.get("company", "")} for e in learned],
                num_rows="dynamic", width="stretch", hide_index=True, key="learned_editor",
                column_config={"Question": st.column_config.TextColumn(width="medium", disabled=True)})
            if st.button("Save learned answers"):
                rows = edited.to_dict("records") if hasattr(edited, "to_dict") else edited
                by_q = {e["question"]: e for e in learned}
                memory.save([{**by_q.get(r["Question"], {"key": memory.norm(r["Question"] or ""), "kind": ""}),
                              "question": r["Question"], "answer": str(r["Answer"]).strip(),
                              "company": r.get("Company") or ""}
                             for r in rows if r.get("Question") and str(r.get("Answer") or "").strip()])
                st.success("Saved.")
                st.rerun()
        else:
            st.info("Nothing yet. When the agent leaves a question for you, answer it in the browser window "
                    "and it's remembered when you close the window.")

    # ---------- 🔌 Job sites & keys ----------
    with s_sources:
        current = {**job_sources.DEFAULT_SOURCES, **settings.get("sources", {})}
        st.caption("No job site charges you anything. Open sites work straight away; the others need a free "
                   "API key (boxes below) and are skipped until you add one.")
        show = st.radio("Show", ["All sites", job_sources.OPEN_SITES, job_sources.KEY_SITES], horizontal=True,
                        key="src_show")
        chosen = dict(current)
        for heading, keyed in ((job_sources.OPEN_SITES, False), (job_sources.KEY_SITES, True)):
            if show not in ("All sites", heading):
                continue
            st.markdown(f"**{heading}**")
            for k, label in job_sources.SOURCE_LABELS.items():
                if (k in job_sources.KEY_SOURCES) == keyed:
                    chosen[k] = st.checkbox(label, current[k], key=f"src_{k}")
        st.markdown("**Free API keys** (optional — more countries and more jobs)")
        c1, c2 = st.columns(2)
        jb_key = c1.text_input(f"Jooble API key — [get one]({JOOBLE_KEY_URL})",
                               value=settings.get("jooble_api_key", ""), type="password")
        us_key = c2.text_input("USAJOBS API key — [get one](https://developer.usajobs.gov/apirequest/)",
                               value=settings.get("usajobs_api_key", ""), type="password")
        az_id = c1.text_input("Adzuna App ID — [get one](https://developer.adzuna.com/)",
                              value=settings.get("adzuna_app_id", ""))
        us_email = c2.text_input("Email you registered with USAJOBS", value=settings.get("usajobs_email", ""),
                                 help="USAJOBS requires it with every search. It is only sent to USAJOBS.")
        az_key = c1.text_input("Adzuna App Key", value=settings.get("adzuna_app_key", ""), type="password")
        boards = settings.get("boards") or job_sources.DEFAULT_BOARDS
        with st.expander("Extra companies to watch (Greenhouse / Lever / Ashby career pages)"):
            st.caption("One per line: the company name in its careers URL, e.g. boards.greenhouse.io/**cloudflare**.")
            g1, g2, g3 = st.columns(3)
            gh = g1.text_area("Greenhouse", "\n".join(boards.get("greenhouse", [])), height=160)
            lv = g2.text_area("Lever", "\n".join(boards.get("lever", [])), height=160)
            ab = g3.text_area("Ashby", "\n".join(boards.get("ashby", [])), height=160)
        if st.button("Save job sites", type="primary"):
            settings["sources"] = chosen
            settings["jooble_api_key"] = jb_key.strip()
            settings["adzuna_app_id"], settings["adzuna_app_key"] = az_id.strip(), az_key.strip()
            settings["usajobs_api_key"], settings["usajobs_email"] = us_key.strip(), us_email.strip()
            settings["boards"] = {k: [n.strip() for n in v.splitlines() if n.strip()]
                                  for k, v in (("greenhouse", gh), ("lever", lv), ("ashby", ab))}
            job_agent.save_app_settings(settings)
            st.success("Saved.")
        if not jb_key:
            st.caption("Tip: without a Jooble key, countries outside Adzuna's list only get remote jobs, "
                       "government job services and company career pages.")


# --- Helpers (used by the job cards and CV tools) ---
def make_cv(title: str, company: str, description: str, output_dir: str | None = None) -> str:
    with st.spinner("Tailoring your CV..."):
        path = job_agent.tailor_cv(title, company, description, use_ai=use_ai, output_dir=output_dir)
    source = job_agent.LAST_TAILOR_SOURCE or "offline"
    if use_ai and source == "offline":
        st.warning("Gemini is busy or unavailable right now — used the built-in tailoring instead.")
    st.session_state["cv_source"] = source
    return path


def show_cv(path: str, key: str):
    """Renders the CV text on the page with a download button."""
    source = st.session_state.get("cv_source", "")
    st.caption(f"Tailored via **{source}** · `{os.path.abspath(path)}`")
    with st.container(border=True, height=520):
        for text, is_heading in job_agent.read_cv_paragraphs(path):
            if is_heading:
                st.markdown(f"#### {text}")
            else:
                st.markdown(text.replace("\t", " ").replace("\n", "  \n"))
    pdf = job_agent.pdf_path_for(path)
    c1, c2, c3, c4 = st.columns(4)
    if os.path.exists(pdf):
        with open(pdf, "rb") as f:
            c1.download_button("⬇️ Download PDF", f.read(), file_name=os.path.basename(pdf), mime="application/pdf",
                               key=f"dl_pdf_{key}", width="stretch", type="primary")
    else:
        c1.caption("No PDF copy (see the terminal for why).")
    with open(path, "rb") as f:
        c2.download_button("⬇️ Download .docx", f.read(), file_name=os.path.basename(path),
                           key=f"dl_{key}", width="stretch")
    if c3.button("📝 Open in Word / Pages", key=f"open_{key}", width="stretch"):
        job_agent.open_file(path)
    if c4.button("📂 Show in folder", key=f"reveal_{key}", width="stretch"):
        job_agent.open_file(path, reveal=True)


def remove_from_queue(job: dict):
    seen_urls.add(job["job_url"])
    job_agent.save_seen_jobs(seen_urls)
    updated_pending = [j for j in pending_jobs if j["job_url"] != job["job_url"]]
    job_agent.save_pending_jobs(updated_pending)


def make_cover_letter(job: dict, cv_path: str) -> str | None:
    if not write_cover:
        return None
    with st.spinner("Writing your cover letter..."):
        path = job_agent.write_cover_letter(job["title"], job["company"], job.get("description", ""),
                                            use_ai=use_ai, cv_path=cv_path)
    if use_ai and job_agent.LAST_COVER_SOURCE == "offline":
        st.warning("Gemini is busy or unavailable — the cover letter uses your text from 👤 Profile & CV.")
    return path


def show_cover_letter(path: str, key: str, expanded: bool = False):
    with st.expander(f"✉️ Cover letter — via {job_agent.LAST_COVER_SOURCE or 'saved file'}", expanded=expanded):
        st.caption(f"`{os.path.abspath(path)}`")
        st.markdown(job_agent.read_cover_letter(path).replace("\n\n", "\n\n"))
        c1, c2 = st.columns(2)
        pdf = job_agent.pdf_path_for(path)
        if os.path.exists(pdf):
            with open(pdf, "rb") as f:
                c1.download_button("⬇️ Download cover letter (PDF)", f.read(), file_name=os.path.basename(pdf),
                                   mime="application/pdf", key=f"dl_cover_pdf_{key}", width="stretch")
        with open(path, "rb") as f:
            c2.download_button("⬇️ Download cover letter (.docx)", f.read(), file_name=os.path.basename(path),
                               key=f"dl_cover_{key}", width="stretch")


def apply_to_job(job: dict, idx: int, tailored_path: str | None = None):
    if tailored_path is None:
        tailored_path = make_cv(job["title"], job["company"], job.get("description", ""))
    st.success(f"Tailored CV ready: `{tailored_path}`")
    cover_path = job_agent.cover_letter_path_for(tailored_path)
    if write_cover and not os.path.exists(cover_path):
        cover_path = make_cover_letter(job, tailored_path)
    if cover_path and os.path.exists(cover_path):
        show_cover_letter(cover_path, f"apply_{idx}")
    url = job.get("apply_url") or job["job_url"]  # the job leaves New jobs only once it's submitted

    if browser_mode == "Open in my normal browser" or job_sources.is_manual_only(url):
        job_agent.open_in_default_browser(url, tailored_path)
        job_agent.record_application(job, tailored_path, "To confirm", "Opened in normal browser")
        why = ("this site doesn't allow automated applying" if job_sources.is_manual_only(url)
               else "'Open in my normal browser' is selected in ⚙️ Settings")
        st.info(f"Auto-fill skipped because {why}. "
                "Opened the job in your normal browser and showed the tailored CV in its folder. "
                "Click Apply there and attach the CV. The job stays in New jobs until you click "
                "**✔️ I've applied** on it.")
    else:
        st.info("Opening Chrome: it clicks **Apply**, uploads your CV, fills your details and steps through the form. "
                "If the site asks you to **sign in**, do it in that window and the agent continues by itself. "
                + ("With **auto-submit on**, it submits when every required field is filled and closes the window; "
                   "otherwise it stops so you can finish. "
                   if auto_submit else
                   "It stops at the final **Submit** button (highlighted in red) so you can check and submit. ")
                + "If the window stays open, **quit it** (⌘Q on Mac, close all its windows on Windows) "
                  "when you're done to return here.")
        with st.spinner("Waiting for you to finish in the browser window..."):
            fill = job_agent.auto_fill_application(url, tailored_path, auto_submit=auto_submit, job=job,
                                                  profile=profile, answer_questions=answer_questions,
                                                  use_ai=use_ai)
        job_agent.record_application(job, tailored_path, "Applied" if fill.get("submitted") else "To confirm",
                                     fill.get("status") or fill.get("error") or "")
        if fill.get("submitted"):
            remove_from_queue(job)
        else:
            st.caption("📌 Not submitted yet, so the job **stays in New jobs**. Click **✔️ I've applied** on it "
                       "when you're done, or **Continue applying** to try again.")
        if fill["manual_only"]:
            st.info(fill["status"])
        elif fill["error"]:
            st.warning(f"The browser closed before auto-fill finished ({fill['error']}). "
                       f"Your tailored CV is still saved at `{tailored_path}`.")
        else:
            summary = (f"Clicked Apply: {'yes' if fill['clicked_apply'] else 'no'} · CV uploaded: "
                       f"{'yes' if fill['cv_uploaded'] else 'no'} · fields filled: {fill['fields_filled']} · "
                       f"steps completed: {fill['steps']}")
            ok = fill["submitted"] or (fill["reached_submit"] and not auto_submit)
            (st.success if ok else st.warning)(f"{fill['status']}  \n{summary}")
        if fill.get("answers"):
            st.markdown("**Screening questions**")
            st.dataframe(
                [{"Question": a["question"], "Answer": a["answer"] or "—", "From": a["source"]} for a in fill["answers"]],
                width="stretch", hide_index=True)
        if fill.get("learned"):
            st.markdown(f"**🧠 Learned {len(fill['learned'])} answer(s) from you** — used automatically next time "
                        "(edit them in ⚙️ Settings → 🧠 Learned answers)")
            st.dataframe([{"Question": a["question"], "Your answer": a["answer"], "": a["why"]}
                          for a in fill["learned"]], width="stretch", hide_index=True)
    if st.button("Continue", key=f"continue_{idx}"):
        st.rerun()


# ===================================== 🧰 CV tools =====================================
with tab_cv:
    st.caption("Optional tools to improve your CV. The first two need Gemini (⚙️ Settings → 🤖 Applying & AI).")
    # --- CV analysis: best-fit job titles + ATS keywords ---
    with st.expander("🧭 Best-fit job titles & ATS keywords (Gemini as a senior recruiter)",
                     expanded=bool(st.session_state.get("cv_analysis_open"))):
        st.caption(f"Prompt: “{job_agent.CV_ANALYSIS_PROMPT}”")
        saved = settings.get("cv_analysis") or {}
        if st.button("Analyse my CV", type="primary", key="analyse_cv", disabled=not job_agent.gemini_available()):
            with st.spinner("Gemini is reviewing your CV..."):
                got = job_agent.analyse_cv_job_titles()
            st.session_state["cv_analysis_open"] = True
            if got:
                saved = {"titles": got[0], "model": got[1], "at": time.strftime("%Y-%m-%d %H:%M")}
                job_agent.save_app_settings({**job_agent.load_app_settings(), "cv_analysis": saved})
            else:
                st.warning("Gemini is busy or unavailable right now — try again in a minute.")
        if not job_agent.gemini_available():
            st.caption("Needs Gemini: add a free key in ⚙️ Settings → 🤖 Applying & AI.")
        for i, t in enumerate(saved.get("titles", []), 1):
            st.markdown(f"**{i}. {t['title']}**" + (f" — {t['why']}" if t.get("why") else ""))
            if t.get("keywords"):
                st.markdown(" ".join(f"`{k}`" for k in t["keywords"]))
        if saved.get("titles"):
            st.caption(f"via {saved.get('model', 'Gemini')} · {saved.get('at', '')} — add keywords you genuinely "
                       "have to your base CV.")
            if st.button(f"🎯 Search for these titles (saves the '{job_sources.BEST_FIT_SET}' job preference set)",
                         key="best_fit_prefs"):
                cur = job_agent.load_app_settings()
                sets = cur.get("pref_presets") or {}
                like = next((v for k, v in sets.items() if k != job_sources.BEST_FIT_SET), cur.get("job_prefs"))
                sets[job_sources.BEST_FIT_SET] = job_sources.best_fit_preference_set(
                    [t["title"] for t in saved["titles"]], like)
                on = [n for n in cur.get("active_presets", []) if n in sets and n != job_sources.BEST_FIT_SET]
                on.append(job_sources.BEST_FIT_SET)
                cur.update(pref_presets=sets, active_presets=on,
                           job_prefs=job_sources.merge_preference_sets([sets[n] for n in on]))
                job_agent.save_app_settings(cur)
                st.session_state["prefs_saved"] = job_sources.BEST_FIT_SET
                st.rerun()

    # --- Polish: better wording, exactly the same layout ---
    with st.expander("✨ Polish my CV — better wording, exactly the same layout",
                     expanded=bool(st.session_state.get("polish_open"))):
        st.caption("Gemini fixes grammar, spelling, flow and tense across your CV. The new wording is written back "
                   "into the same paragraphs, so headings, bullets, bold parts, spacing and page layout stay exactly "
                   "as they are. Names, dates, numbers and your contact lines are never changed.")
        with st.popover("Rules Gemini follows"):
            st.code(job_agent.DOCUMENT_EDITOR_RULES, language=None, wrap_lines=True)
        if st.button("Polish my CV", type="primary", key="make_polish", disabled=not job_agent.gemini_available()):
            st.session_state["polish_open"] = True
            with st.spinner("Gemini is polishing your CV..."):
                path = job_agent.polish_cv()
            if path:
                st.session_state["polish_changes"] = list(job_agent.LAST_POLISH_CHANGES)
                st.session_state["polish_model"] = job_agent.LAST_POLISH_MODEL
            else:
                st.warning("Gemini is busy or unavailable right now — try again in a minute.")
        if not job_agent.gemini_available():
            st.caption("Needs Gemini: add a free key in ⚙️ Settings → 🤖 Applying & AI.")
        if os.path.exists(job_agent.POLISHED_CV_PATH):
            st.session_state["cv_source"] = f"polished CV · {st.session_state.get('polish_model', 'Gemini')}"
            changes = st.session_state.get("polish_changes")
            if changes is not None:
                with st.expander(f"What changed ({len(changes)} paragraph(s))", expanded=bool(changes)):
                    if not changes:
                        st.write("Nothing needed changing.")
                    for before, after in changes:
                        st.markdown(f"~~{before}~~  \n**→** {after}")
            show_cv(job_agent.POLISHED_CV_PATH, "polished")
            st.caption("Check the changes, then switch. Your current CV is kept as base_cv.backup.docx.")
            c1, c2 = st.columns(2)
            if c1.button("✅ Use as my base CV", key="use_polished", width="stretch"):
                job_agent.use_as_base_cv(job_agent.POLISHED_CV_PATH)
                st.success("Done — new tailored CVs and cover letters now start from the polished CV.")
            if os.path.exists(job_agent.BASE_CV_BACKUP_PATH) and c2.button(
                    "↩️ Restore my previous CV", key="restore_base_polish", width="stretch"):
                job_agent.restore_previous_base_cv()
                st.success("Restored your previous base CV.")

    # --- Master CV: XYZ achievements, weak content removed ---
    with st.expander("⭐ Master CV — XYZ achievements, nothing that hurts your chances",
                     expanded=bool(st.session_state.get("master_open"))):
        st.caption(f"Prompt: “{job_agent.MASTER_CV_PROMPT}” Tailored CVs and cover letters follow the same rules, "
                   "and start from this master once you switch to it.")
        if st.button("Create master CV", type="primary", key="make_master", disabled=not job_agent.gemini_available()):
            st.session_state["master_open"] = True
            with st.spinner("Gemini is rewriting your CV..."):
                path = job_agent.create_master_cv()
            if path:
                notes = dict(job_agent.LAST_MASTER_NOTES, at=time.strftime("%Y-%m-%d %H:%M"))
                job_agent.save_app_settings({**job_agent.load_app_settings(), "master_cv_notes": notes})
                settings["master_cv_notes"] = notes
            else:
                st.warning("Gemini is busy or unavailable right now — try again in a minute.")
        if not job_agent.gemini_available():
            st.caption("Needs Gemini: add a free key in ⚙️ Settings → 🤖 Applying & AI.")
        if os.path.exists(job_agent.MASTER_CV_PATH):
            notes = settings.get("master_cv_notes") or {}
            st.session_state["cv_source"] = f"master CV · {notes.get('model', 'Gemini')} · {notes.get('at', '')}"
            show_cv(job_agent.MASTER_CV_PATH, "master")
            if notes.get("removed"):
                st.markdown("**Removed or cut down:**\n" + "\n".join(f"- {x}" for x in notes["removed"]))
            if notes.get("metrics_to_add"):
                st.markdown("**Add a real number here to make it stronger:**\n"
                            + "\n".join(f"- {x}" for x in notes["metrics_to_add"]))
            st.caption("Check every line is true before using it. Edit it in Word/Pages if needed, then switch.")
            c1, c2 = st.columns(2)
            if c1.button("✅ Use as my base CV", key="use_master", width="stretch"):
                job_agent.use_master_as_base_cv()
                st.success("Done — new tailored CVs and cover letters now start from the master CV. "
                           "Your previous CV is saved as base_cv.backup.docx.")
            if os.path.exists(job_agent.BASE_CV_BACKUP_PATH) and c2.button(
                    "↩️ Restore my previous CV", key="restore_base", width="stretch"):
                job_agent.restore_previous_base_cv()
                st.success("Restored your previous base CV.")

    # --- Demo CV preview ---
    with st.expander("👀 Demo — see how a tailored CV and cover letter will look",
                     expanded=bool(st.session_state.get("demo_path"))):
        demo = job_agent.demo_job(settings.get("job_prefs"))
        st.markdown(f"Sample job: **{demo['title']} at {demo['company']}**")
        st.caption(demo["description"])
        if st.button("Generate demo CV", type="primary", key="gen_demo"):
            st.session_state["demo_path"] = make_cv(demo["title"], demo["company"], demo["description"], PREVIEW_DIR)
            make_cover_letter(demo, st.session_state["demo_path"])
        if st.session_state.get("demo_path") and os.path.exists(st.session_state["demo_path"]):
            show_cv(st.session_state["demo_path"], "demo")
            demo_cover = job_agent.cover_letter_path_for(st.session_state["demo_path"])
            if os.path.exists(demo_cover):
                show_cover_letter(demo_cover, "demo", expanded=True)
            if st.button("Close preview", key="close_demo"):
                st.session_state.pop("demo_path", None)
                st.rerun()

# ===================================== 📋 My applications =====================================
with tab_apps:
    if tracker:
        counts = {s_: sum(1 for e in tracker if e["status"] == s_) for s_ in job_agent.STATUSES}
        cols = st.columns(5)
        for col, name in zip(cols, ["To confirm", "Applied", "Interviewing", "Offer", "Rejected"]):
            col.metric(name, counts[name])
        if counts["To confirm"]:
            st.info(f"{counts['To confirm']} application(s) are **To confirm**: you started but they weren't "
                    "submitted through the agent. They stay in 📥 New jobs until you set them to **Applied** "
                    "(or click ✔️ I've applied there), or **Not applied**.")
            pending_urls_now = {j["job_url"] for j in job_agent.load_pending_jobs()}
            missing = [e for e in tracker if e["status"] == job_agent.UNFINISHED
                       and e["job_url"] not in pending_urls_now and not e["job_url"].startswith("manual:")]
            if missing and st.button(f"↩️ Put {len(missing)} unfinished application(s) back in New jobs",
                                     key="restore_unfinished"):
                n = job_agent.restore_unfinished()
                st.success(f"{n} job(s) are back in 📥 New jobs.")
                st.rerun()
        import pandas as pd
        df = pd.DataFrame([{"Date": e["date"], "Company": e["company"], "Role": e["title"],
                            "Status": e["status"], "Notes": e.get("notes", ""), "Link": e["job_url"],
                            "Location": e.get("location", ""), "CV": e.get("cv", "")}
                           for e in reversed(tracker)])
        edited = st.data_editor(
            df, hide_index=True, width="stretch", num_rows="fixed", key="tracker_editor",
            disabled=["Date", "Company", "Role", "Link", "Location", "CV"],
            column_config={
                "Status": st.column_config.SelectboxColumn(options=job_agent.STATUSES, required=True),
                "Link": st.column_config.LinkColumn(display_text="open"),
                "Notes": st.column_config.TextColumn(width="medium"),
            })
        if st.button("💾 Save changes", key="save_tracker"):
            by_url = {r["Link"]: r for r in edited.to_dict("records")}
            for e in tracker:
                r = by_url.get(e["job_url"])
                if r:
                    e["status"], e["notes"] = r["Status"], r["Notes"] or ""
            job_agent.save_tracker(tracker)
            st.success("Saved.")
            st.rerun()
    else:
        st.info("No applications yet. Approve a job in **📥 New jobs** and it will appear here.")

    with st.expander("➕ Add a job I applied to elsewhere (e.g. LinkedIn)"):
        with st.form("add_application", clear_on_submit=True):
            c1, c2 = st.columns(2)
            m_company = c1.text_input("Company")
            m_title = c2.text_input("Role")
            m_link = st.text_input("Link (optional)")
            m_status = st.selectbox("Status", job_agent.STATUSES, index=1)
            if st.form_submit_button("Add"):
                if m_company.strip() and m_title.strip():
                    job_agent.record_application(
                        {"company": m_company.strip(), "title": m_title.strip(),
                         "job_url": m_link.strip() or f"manual:{m_company.strip()}|{m_title.strip()}",
                         "source": "Added by you"}, "", m_status, "Added manually")
                    st.rerun()
                else:
                    st.error("Company and role are needed.")
    st.caption("Jobs in this list, and jobs you dismiss, never show up again in 📥 New jobs — "
               "even when another site lists the same job.")

# ===================================== 💼 LinkedIn =====================================
with tab_linkedin:
    st.markdown("Get a CV and cover letter tailored to each LinkedIn job, then apply on LinkedIn yourself.")
    _sources = {**job_sources.DEFAULT_SOURCES, **(settings.get("sources") or {})}
    li_auto = st.toggle(
        "Find LinkedIn jobs automatically when I click 🔄 Find New Jobs Now", value=_sources["linkedin"],
        help="Searches LinkedIn's public job listings (no login) once per country with all your job titles. "
             "LinkedIn's terms don't allow this. If searches come too often, LinkedIn blocks them from your "
             "internet connection for a few hours. Your LinkedIn account isn't used.")
    if li_auto != _sources["linkedin"]:
        settings["sources"] = {**(settings.get("sources") or {}), "linkedin": li_auto}
        job_agent.save_app_settings(settings)
        st.rerun()
    if li_auto:
        st.caption("⚠️ This goes against LinkedIn's terms. LinkedIn may block searches from your connection for a "
                   "few hours if you search often; the other job sites keep working. A job's description is "
                   "fetched from LinkedIn when you make its CV.")
    else:
        st.caption("Off: find jobs on LinkedIn yourself and paste them below.")

    _prefs = settings.get("job_prefs") or {}
    _titles = _prefs.get("adzuna_queries") or [""]
    _places = [job_sources.place_name(r) for r in _prefs.get("regions", []) if r != "Remote"]
    with st.expander("🔎 Search LinkedIn for your jobs (opens in your browser, newest first)",
                     expanded=not linkedin_jobs):
        c1, c2, c3 = st.columns([2, 2, 1.4])
        li_title = c1.selectbox("Job title", _titles, key="li_title")
        li_place = c2.selectbox("Country", _places + ["Worldwide"], key="li_place")
        li_posted = c3.selectbox("Posted", list(job_sources.LINKEDIN_POSTED), index=2, key="li_posted")
        li_remote = st.checkbox("Remote only", key="li_remote")
        st.link_button(f"Open LinkedIn: {li_title or 'jobs'} in {li_place}",
                       job_sources.linkedin_search_url(li_title, li_place, li_posted, li_remote),
                       type="primary")

    with st.expander("➕ Add a LinkedIn job", expanded=not linkedin_jobs):
        st.caption("On LinkedIn, open the job, copy its link from the address bar, then select the text of the "
                   "**About the job** section and copy it. The better the description, the better your CV fits.")
        with st.form("add_linkedin", clear_on_submit=True):
            li_url = st.text_input("Job link *", placeholder="https://www.linkedin.com/jobs/view/1234567890/")
            c1, c2, c3 = st.columns(3)
            li_job_title = c1.text_input("Job title *")
            li_company = c2.text_input("Company *")
            li_location = c3.text_input("Location")
            li_desc = st.text_area("Job description *", height=200,
                                   placeholder="Paste the 'About the job' text here")
            if st.form_submit_button("Add job", type="primary"):
                url = job_sources.linkedin_job_url(li_url)
                missing = [n for v, n in ((url, "the job link"), (li_job_title.strip(), "the job title"),
                                          (li_company.strip(), "the company"),
                                          (li_desc.strip(), "the job description")) if not v]
                if missing:
                    st.error("Please add " + ", ".join(missing) + ".")
                elif any(j["job_url"] == url for j in linkedin_jobs):
                    st.warning("That job is already in your LinkedIn list.")
                else:
                    linkedin_jobs.insert(0, {
                        "title": li_job_title.strip(), "company": li_company.strip(),
                        "location": li_location.strip() or "N/A", "job_url": url, "apply_url": url,
                        "description": li_desc.strip(), "source": "LinkedIn (added by you)",
                        "found_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
                    job_agent.save_linkedin_jobs(linkedin_jobs)
                    st.rerun()

    if not linkedin_jobs:
        st.info("No LinkedIn jobs yet. " + ("Click **🔄 Find New Jobs Now** in the sidebar, or add one above."
                                            if li_auto else "Add one above."))
    shown_li = filter_and_sort(linkedin_jobs)
    if linkedin_jobs:
        f1, f2 = st.columns([3, 2])
        li_filter = f1.text_input("🔍 Search title, company or place", key="li_filter",
                                  placeholder="e.g. iOS, Google, London")
        li_docs = f2.radio("Show", ["All", "CV made", "No CV yet"], horizontal=True, key="li_docs")
        if li_filter:
            shown_li = [j for j in shown_li if li_filter.lower() in " ".join(
                (j["title"], j["company"], j.get("location", ""))).lower()]
        if li_docs != "All":
            shown_li = [j for j in shown_li if bool(j.get("cv_path")) == (li_docs == "CV made")]
        st.caption(f"Showing {len(shown_li)} of {len(linkedin_jobs)} LinkedIn job(s). Country, job type, date "
                   "posted and sort are in the sidebar.")
        if not shown_li:
            st.info("No LinkedIn jobs match the filters. Set the sidebar filters back to **All** / **Any time**.")
    _latest_li = max((j.get("found_at") or "" for j in linkedin_jobs), default="")
    for li_job in shown_li:
        li_idx = next(i for i, j in enumerate(linkedin_jobs) if j is li_job)
        li_key = f"li_{li_job['job_url']}"
        with st.container(border=True):
            col1, col2 = st.columns([3, 1])
            with col1:
                is_new = li_job.get("source") == job_sources.LINKEDIN_SOURCE and li_job.get("found_at") == _latest_li
                st.subheader(("🆕 " if is_new else "") + f"{li_job['title']} — {li_job['company']}")
                st.markdown(f"📍 {li_job.get('location', 'N/A')} &nbsp;|&nbsp; 🗓️ {job_sources.posted_label(li_job)}"
                            f" &nbsp;|&nbsp; [🔗 Open on LinkedIn]({li_job['job_url']})")
                if li_job.get("description"):
                    with st.expander("View job description"):
                        st.write(li_job["description"])
                else:
                    st.caption("The description is fetched from LinkedIn when you make the CV.")
            has_docs = li_job.get("cv_path") and os.path.exists(li_job["cv_path"])
            with col2:
                make_docs = st.button("🔄 Make them again" if has_docs else "📝 Make CV & cover letter",
                                      key=f"make_{li_key}", type="secondary" if has_docs else "primary",
                                      width="stretch")
                if st.button("✔️ I've applied", key=f"applied_{li_key}", width="stretch",
                             help="Records it in 📋 My applications and takes it off this list."):
                    job_agent.record_application(li_job, li_job.get("cv_path", ""), "Applied", "Applied on LinkedIn")
                    linkedin_jobs.pop(li_idx)
                    job_agent.save_linkedin_jobs(linkedin_jobs)
                    st.rerun()
                if st.button("🗑️ Remove", key=f"remove_{li_key}", width="stretch",
                             help="Removes it for good: it won't be found again."):
                    seen_urls.add(li_job["job_url"])
                    job_agent.save_seen_jobs(seen_urls)
                    linkedin_jobs.pop(li_idx)
                    job_agent.save_linkedin_jobs(linkedin_jobs)
                    st.rerun()
            if make_docs and not li_job.get("description"):
                with st.spinner("Getting the job description from LinkedIn..."):
                    li_job["description"] = job_sources.linkedin_description(li_job["job_url"])
                job_agent.save_linkedin_jobs(linkedin_jobs)
                if not li_job["description"]:
                    make_docs = False
                    st.session_state[f"need_desc_{li_key}"] = True
            if st.session_state.get(f"need_desc_{li_key}") and not li_job.get("description"):
                st.warning("LinkedIn didn't give the description (it may be blocking for now). Open the job, copy "
                           "the **About the job** text and paste it here:")
                pasted = st.text_area("Job description", key=f"desc_{li_key}", height=150)
                if st.button("Save description and make CV & cover letter", key=f"save_desc_{li_key}",
                             type="primary") and pasted.strip():
                    li_job["description"] = pasted.strip()
                    job_agent.save_linkedin_jobs(linkedin_jobs)
                    st.session_state.pop(f"need_desc_{li_key}", None)
                    make_docs = True
            if make_docs:
                cv = make_cv(li_job["title"], li_job["company"], li_job.get("description", ""))
                with st.spinner("Writing your cover letter..."):
                    cover = job_agent.write_cover_letter(li_job["title"], li_job["company"],
                                                         li_job.get("description", ""), use_ai=use_ai, cv_path=cv)
                li_job.update(cv_path=cv, cover_path=cover, cv_source=st.session_state.get("cv_source", ""))
                job_agent.save_linkedin_jobs(linkedin_jobs)
                has_docs = True
            if has_docs:
                st.session_state["cv_source"] = li_job.get("cv_source", "")
                with st.expander("📄 Your tailored CV", expanded=make_docs):
                    show_cv(li_job["cv_path"], li_key)
                if li_job.get("cover_path") and os.path.exists(li_job["cover_path"]):
                    show_cover_letter(li_job["cover_path"], li_key, expanded=make_docs)

# ===================================== 📥 New jobs =====================================
with tab_new:
    portals = job_sources.gov_portals((settings.get("job_prefs") or {}).get("regions", []),
                                      ((settings.get("job_prefs") or {}).get("adzuna_queries") or [""])[0])
    if portals:
        with st.expander(f"🏛️ Government job sites for your countries ({len(portals)}) — search these by hand"):
            st.caption("Already searched automatically: EURES (31 European countries incl. Ireland and the "
                       "Netherlands), Sweden, Germany, Singapore, Canada's Job Bank and USAJOBS (US, free key). "
                       "These other official sites block automated searches, so open them to search yourself:")
            for country, name, url in portals:
                st.markdown(f"- **{country}** — [{name}]({url})")

    # --- Filter Jobs ---
    filtered_jobs = [
        j for j in pending_jobs
        if job_agent.job_key(j.get("company", ""), j.get("title", "")) not in tracker_keys
        and (selected_source == "All" or j.get("source", "LinkedIn/Indeed (scraped)") == selected_source)
        and (selected_access == "All" or job_sources.site_access(j.get("source", "")) == selected_access)
    ]
    filtered_jobs = filter_and_sort(filtered_jobs)
    latest_scan = max((j.get("found_at") or "" for j in pending_jobs), default="")
    _screen = settings.get("screening_profile") or {}
    _home = _screen.get("country") or job_agent.CANDIDATE_PROFILE.get("location", "")
    _needs_visa = (_screen.get("needs_sponsorship") or "Yes") != "No"
    local_only = {j["job_url"]: job_sources.is_local_only(j, _home, _needs_visa) for j in filtered_jobs}
    if hide_local:
        hidden_local = sum(1 for j in filtered_jobs if local_only[j["job_url"]])
        filtered_jobs = [j for j in filtered_jobs if not local_only[j["job_url"]]]
        if hidden_local:
            st.caption(f"🏠 Hid {hidden_local} job(s) that are only for people already living or allowed to work in "
                       "that country. Untick **Hide jobs only for people already living there** in the sidebar "
                       "to see them.")

    if not filtered_jobs:
        if pending_jobs:
            st.info("No jobs match the filters in the sidebar. Set them back to **All**.")
        else:
            st.info("No jobs waiting. Click **🔄 Find New Jobs Now** in the sidebar. Nothing found? Add more job "
                    "titles or countries in **⚙️ Settings → 🎯 Job preferences**.")
        st.stop()

    st.caption(f"{len(filtered_jobs)} job(s) to review. **Approve & Apply** tailors your CV and opens the "
               "application; **Dismiss** hides a job for good.")

    # --- Job Cards ---
    for idx, job in enumerate(filtered_jobs):
        with st.container(border=True):
            col1, col2 = st.columns([3, 1])

            with col1:
                st.subheader(("🆕 " if latest_scan and job.get("found_at") == latest_scan else "")
                             + f"{job['title']} — {job['company']}")
                region = job.get("search_region") or "N/A"
                st.markdown(
                    f"📍 **{job_sources.place_name(region) if region not in ('N/A', 'Remote') else region}** "
                    f"({job.get('location', 'N/A')}) &nbsp;|&nbsp; 🏷️ {job.get('target_category', 'N/A')}"
                )
                manual = job_sources.is_manual_only(job.get("apply_url") or job["job_url"])
                badge = ("👤 Apply yourself — this site doesn't allow automated applying" if manual else
                         "🤖 Agent can auto-fill" + (" & submit" if auto_submit else ""))
                st.markdown(f"🌐 {job.get('source', 'LinkedIn/Indeed (scraped)')} &nbsp;|&nbsp; {badge}")
                st.markdown(f"🗓️ {job_sources.posted_label(job)}")
                st.markdown(f"[🔗 Open the job posting]({job['job_url']})")
                if local_only.get(job["job_url"]):
                    st.error(f"🏠 Probably only for people already living or allowed to work there: "
                             f"“{local_only[job['job_url']][:220]}”")
                started = unfinished.get(job_agent.job_key(job.get("company", ""), job.get("title", "")))
                if started:
                    st.warning(f"⏳ Started on {started['date']} but not submitted"
                               + (f" — {started['notes'][-160:]}" if started.get("notes") else ""))

                with st.expander("View job description"):
                    desc = job.get("description", "").strip()
                    st.write(desc if desc and desc != "nan" else "No description available for this listing.")

            with col2:
                st.write("")
                approve_clicked = st.button(
                    "🔁 Continue applying" if started else "✅ Approve & Apply",
                    key=f"approve_{idx}_{job['job_url']}",
                    type="primary",
                    width="stretch"
                )
                if st.button("✔️ I've applied", key=f"applied_{idx}_{job['job_url']}", width="stretch",
                             help="You finished the application yourself: records it as Applied and removes it here."):
                    job_agent.mark_applied(job)
                    st.rerun()
                dismiss_clicked = st.button(
                    "❌ Dismiss",
                    key=f"dismiss_{idx}_{job['job_url']}",
                    width="stretch"
                )

            previewing = st.session_state.get("preview_job") == job["job_url"]

            if approve_clicked:
                if always_preview:
                    # Review step: build the CV and show it before anything is opened or submitted.
                    st.session_state["preview_job"] = job["job_url"]
                    st.session_state["preview_path"] = make_cv(
                        job["title"], job["company"], job.get("description", ""))
                    make_cover_letter(job, st.session_state["preview_path"])
                    previewing = True
                else:
                    apply_to_job(job, idx)

            if previewing and st.session_state.get("preview_path") and os.path.exists(st.session_state["preview_path"]):
                st.markdown("### Review your tailored CV")
                show_cv(st.session_state["preview_path"], f"job_{idx}")
                preview_cover = job_agent.cover_letter_path_for(st.session_state["preview_path"])
                if os.path.exists(preview_cover):
                    show_cover_letter(preview_cover, f"preview_{idx}", expanded=True)
                ok_col, cancel_col = st.columns(2)
                looks_good = ok_col.button("👍 Looks good — apply", key=f"confirm_{idx}",
                                           type="primary", width="stretch")
                if cancel_col.button("✖ Cancel", key=f"cancel_{idx}", width="stretch"):
                    st.session_state.pop("preview_job", None)
                    st.session_state.pop("preview_path", None)
                    st.rerun()
                if looks_good:
                    path = st.session_state.pop("preview_path")
                    st.session_state.pop("preview_job", None)
                    if not preview_confirmed:
                        settings["cv_preview_confirmed"] = True
                        job_agent.save_app_settings(settings)
                    apply_to_job(job, idx, tailored_path=path)

            if dismiss_clicked:
                if started:  # you gave up on it: no longer an unfinished application
                    job_agent.record_application(job, "", "Not applied", "Dismissed")
                remove_from_queue(job)
                st.rerun()
