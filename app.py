import importlib
import os
import subprocess
import sys
import time
import streamlit as st


# Streamlit re-runs app.py on every change, but keeps the modules it imports in memory. Reload our own
# modules when their file has changed, so code updates work without restarting the app.
# (The modification times are kept in sys.modules so they survive Streamlit's re-runs of this script.)
_MTIMES = sys.modules.setdefault("_job_finder_mtimes", type(sys)("_job_finder_mtimes")).__dict__.setdefault("m", {})


def _load_fresh_modules():
    changed = False
    for name in ("job_sources", "screening", "salary", "memory", "job_agent"):  # job_agent last: it imports the others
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

st.set_page_config(page_title="Job Finder Agent", page_icon="🛡️", layout="wide")

# Ensure base_cv.docx exists on startup
if hasattr(job_agent, "ensure_base_cv_exists"):
    job_agent.ensure_base_cv_exists()

PREVIEW_DIR = "previews"
settings = job_agent.load_app_settings()
preview_confirmed = settings.get("cv_preview_confirmed", False)

st.title("🛡️ InfoSec & Mobile AppSec Job Agent")
st.caption(f"Candidate: {job_agent.CANDIDATE_PROFILE['full_name'] or '(fill in profile.json)'} | Jobs from all companies via public job APIs "
           "(Himalayas, Remotive, Jobicy, Arbeitnow, Jooble, Adzuna) plus any company boards you add — "
           "no LinkedIn/Indeed scraping")

# --- Sidebar Controls ---
with st.sidebar:
    st.header("Actions & Filters")
    if st.button("🔄 Find New Jobs Now", width="stretch"):
        with st.spinner("Searching job APIs (all companies)..."):
            before = len(job_agent.load_pending_jobs())
            job_agent.scrape_and_queue_new_roles(force=True)
            st.session_state["found_msg"] = f"Found {len(job_agent.load_pending_jobs()) - before} new job(s)."
            st.session_state["search_log"] = list(job_agent.LAST_SEARCH_LOG)
        st.rerun()
    if st.session_state.get("found_msg"):
        st.success(st.session_state.pop("found_msg"))
    if st.session_state.get("search_log"):
        with st.expander("Results by source (last search)"):
            st.caption("'matching' = jobs that fit your job types and countries. Few results? Add more keywords "
                       "or search phrases in 🎯 Job preferences, allow 'senior', or add a Jooble/Adzuna key.")
            st.code("\n".join(st.session_state["search_log"]), language=None)

    if st.button("👀 Preview a Demo CV", width="stretch"):
        st.session_state["show_demo"] = True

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

    with st.expander(f"🎯 Job preferences — {', '.join(active)}", expanded=not settings.get("job_prefs")):
        chosen_sets = st.multiselect("Search with these saved sets", list(presets), active,
                                     help="Tick several to search for all of them at once. "
                                          "Each set keeps its own skip words and role words.")
        if chosen_sets and chosen_sets != active:
            save_presets(chosen_sets)
            st.rerun()
        elif not chosen_sets:
            st.caption("Pick at least one set.")

        NEW = "➕ New set"
        edit_name = st.selectbox("Edit set", list(presets) + [NEW], key="edit_preset")
        prefs = {**job_sources.DEFAULT_PREFS, **(presets.get(edit_name) or {})}
        with st.form("prefs_form"):
            set_name = st.text_input("Set name", "" if edit_name == NEW else edit_name,
                                     placeholder="e.g. Data Science")
            tracks_text = st.text_area(
                "Kinds of jobs I want — one per line as `Name: keyword, keyword`",
                "\n".join(f"{t['name']}: {', '.join(t['keywords'])}" for t in prefs["tracks"]),
                height=150,
                help="A job is shown if its title contains any keyword. The name becomes its Category. "
                     "Example: `iOS Developer: ios, swift, swiftui`",
            )
            use_role_words = st.checkbox("Title must also contain a role word", bool(prefs["role_words"]))
            role_words = st.text_input("Role words (comma separated)",
                                       ", ".join(prefs["role_words"] or job_sources.DEFAULT_PREFS["role_words"]))
            exclude = st.text_area("Skip titles containing (comma separated)", ", ".join(prefs["exclude"]),
                                   height=90, help="Remove 'senior', 'lead' etc. here if you want senior roles.")
            regions = st.multiselect("Countries / regions", job_sources.ALL_REGIONS,
                                     [r for r in prefs["regions"] if r in job_sources.ALL_REGIONS])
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
            english_only = st.checkbox(
                "Only jobs I can do in English", prefs.get("english_only", False),
                help="Skips postings written in another language, or that require another language "
                     "('fluent German required', 'Dutch C1'). A language that is only 'a plus' is fine.")
            include_remote = st.checkbox("Also include fully remote jobs (no country given)", prefs["include_remote"])
            max_age = st.slider("Only jobs posted in the last … days", 1, 60, int(prefs["max_age_days"]))
            queries = st.text_area("Search phrases (one per line)", "\n".join(prefs["adzuna_queries"]),
                                   height=80)
            c1, c2 = st.columns(2)
            save_prefs = c1.form_submit_button("Save set", type="primary", width="stretch")
            delete_prefs = c2.form_submit_button("Delete set", width="stretch",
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
                st.error("Add at least one kind of job and one country (or remote).")
            else:
                if edit_name in presets and set_name != edit_name:  # renamed
                    presets.pop(edit_name)
                    active = [set_name if n == edit_name else n for n in active]
                presets[set_name] = {
                    "tracks": tracks,
                    "role_words": [w.strip() for w in role_words.split(",") if w.strip()] if use_role_words else [],
                    "exclude": [w.strip() for w in exclude.split(",") if w.strip()],
                    "regions": regions, "include_remote": include_remote, "english_only": english_only,
                    "max_age_days": max_age,
                    "adzuna_queries": [q.strip() for q in queries.splitlines() if q.strip()],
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
            st.success(f"Saved '{saved_name}'. Click **Find New Jobs Now** to search with: {', '.join(active)}.")
        queued = job_agent.load_pending_jobs()
        stale = [j for j in queued if not job_agent.job_matches_preferences(j, settings.get("job_prefs"))]
        if stale and st.button(f"🧹 Remove {len(stale)} queued job(s) that don't match", width="stretch"):
            stale_urls = {j["job_url"] for j in stale}
            job_agent.save_pending_jobs([j for j in queued if j["job_url"] not in stale_urls])
            st.rerun()

    portals = job_sources.gov_portals((settings.get("job_prefs") or {}).get("regions", []),
                                      ((settings.get("job_prefs") or {}).get("adzuna_queries") or [""])[0])
    if portals:
        with st.expander(f"🏛️ Government job sites for your countries ({len(portals)})"):
            st.caption("Sweden, Germany, Singapore and USAJOBS (US) are searched automatically (see ⚙️ Job sources). "
                       "These official sites have no API, so open them to search by hand:")
            for country, name, url in portals:
                st.markdown(f"- **{country}** — [{name}]({url})")

    with st.expander("⚙️ Job sources"):
        st.markdown("**Search all companies** — tick the sources to use:")
        current = {**job_sources.DEFAULT_SOURCES, **settings.get("sources", {})}
        chosen = {k: st.checkbox(label, current[k], key=f"src_{k}") for k, label in job_sources.SOURCE_LABELS.items()}
        st.markdown("**Free API keys** (optional — add more countries, incl. all of Europe and Sri Lanka via Jooble)")
        jb_key = st.text_input("Jooble API key — [get one](https://jooble.org/api/about)",
                               value=settings.get("jooble_api_key", ""), type="password")
        az_id = st.text_input("Adzuna App ID — [get one](https://developer.adzuna.com/)",
                              value=settings.get("adzuna_app_id", ""))
        az_key = st.text_input("Adzuna App Key", value=settings.get("adzuna_app_key", ""), type="password")
        us_key = st.text_input("USAJOBS API key — [get one](https://developer.usajobs.gov/apirequest/)",
                               value=settings.get("usajobs_api_key", ""), type="password")
        us_email = st.text_input("Email you registered with USAJOBS", value=settings.get("usajobs_email", ""),
                                 help="USAJOBS requires it with every search. It is only sent to USAJOBS.")
        boards = settings.get("boards") or job_sources.DEFAULT_BOARDS
        st.markdown("**Extra companies to watch** (optional, one per line — the name in the company's "
                    "Greenhouse/Lever/Ashby careers URL)")
        gh = st.text_area("Greenhouse", "\n".join(boards.get("greenhouse", [])), height=100)
        lv = st.text_area("Lever", "\n".join(boards.get("lever", [])), height=60)
        ab = st.text_area("Ashby", "\n".join(boards.get("ashby", [])), height=80)
        if st.button("Save sources", width="stretch"):
            settings["sources"] = chosen
            settings["jooble_api_key"] = jb_key.strip()
            settings["adzuna_app_id"], settings["adzuna_app_key"] = az_id.strip(), az_key.strip()
            settings["usajobs_api_key"], settings["usajobs_email"] = us_key.strip(), us_email.strip()
            settings["boards"] = {k: [n.strip() for n in v.splitlines() if n.strip()]
                                  for k, v in (("greenhouse", gh), ("lever", lv), ("ashby", ab))}
            job_agent.save_app_settings(settings)
            st.success("Saved.")
        if not jb_key:
            st.caption("Without a Jooble key, Sri Lanka jobs only come from remote jobs open to Sri Lanka.")

    st.divider()
    BROWSER_MODES = ["Auto-fill in Chrome", "Open in my normal browser"]
    saved_mode = settings.get("browser_mode", BROWSER_MODES[0])
    browser_mode = st.radio(
        "When approving a job",
        BROWSER_MODES,
        index=BROWSER_MODES.index(saved_mode) if saved_mode in BROWSER_MODES else 0,
        help="Auto-fill uses Google Chrome with its own saved profile: sign in to Google once and it is remembered. "
             "'Normal browser' opens the job in your everyday browser (already signed in) and shows the CV in Finder, without auto-fill.",
    )

    if browser_mode != settings.get("browser_mode", BROWSER_MODES[0]):
        settings["browser_mode"] = browser_mode
        job_agent.save_app_settings(settings)
    if browser_mode != BROWSER_MODES[0]:
        st.warning("Auto-fill is **off**: approved jobs only open in your normal browser. "
                   "Choose **Auto-fill in Chrome** to let the agent apply.")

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
        st.caption("⚠️ Submissions can't be undone. LinkedIn/Indeed don't allow automated applying, "
                   "so use this sparingly to avoid account limits.")

    answer_questions = st.toggle(
        "Auto-answer screening questions",
        value=settings.get("answer_questions", True),
        help="Answers from your saved screening answers below; AI writes only open questions "
             "(e.g. 'Why this company?'). Visa, salary, location and similar questions are never guessed.",
    )
    if answer_questions != settings.get("answer_questions", True):
        settings["answer_questions"] = answer_questions
        job_agent.save_app_settings(settings)

    write_cover = st.toggle(
        "Write a cover letter for each job",
        value=settings.get("cover_letter", True),
        help="AI writes a cover letter from your CV and the job description (or a template from profile.json "
             "when AI is off). It's uploaded to cover-letter fields, or pasted into cover-letter boxes.",
    )
    if write_cover != settings.get("cover_letter", True):
        settings["cover_letter"] = write_cover
        job_agent.save_app_settings(settings)

    profile = {**screening.DEFAULT_PROFILE, **settings.get("screening_profile", {})}
    profile["salary_currency"] = profile.get("salary_currency") or "USD"
    for _k in ("gender", "veteran_status", "race", "hispanic_latino", "has_security_clearance", "clearance_eligible", "languages",
               "university", "other_universities", "field_of_study", "over_18"):
        profile.setdefault(_k, "")  # older settings (or an older screening.py still loaded) may lack these
    blanks = [k for k in ("work_authorized", "needs_sponsorship", "willing_to_relocate", "salary_expectation",
                          "notice_period") if not profile.get(k)]
    with st.expander("📝 Screening answers" + (f" — {len(blanks)} to fill in" if blanks else " ✓")):
        st.caption("Used for questions only you can answer. Leave blank = the agent leaves that question for you.")
        yn = ["", "Yes", "No"]

        def _yn_index(v) -> int:
            v = str(v or "").strip().capitalize()
            return yn.index(v) if v in yn else 0
        with st.form("screening_form"):
            new = dict(profile)
            new["work_authorized"] = st.selectbox(
                "Already allowed to work in the job's country without a visa?", yn, _yn_index(profile.get("work_authorized", "")))
            new["needs_sponsorship"] = st.selectbox(
                "Need visa sponsorship (now or in future)?", yn, _yn_index(profile.get("needs_sponsorship", "")))
            new["willing_to_relocate"] = st.selectbox(
                "Willing to relocate?", yn, _yn_index(profile.get("willing_to_relocate", "")))
            new["salary_expectation"] = st.text_input("Salary expectation (text)", profile["salary_expectation"],
                                                      placeholder="e.g. USD 70,000 per year")
            c1, c2, c0 = st.columns([2, 2, 1.4])
            new["salary_min"] = c1.text_input("Salary min (number)", profile["salary_min"], placeholder="65000")
            new["salary_max"] = c2.text_input("Salary max (number)", profile["salary_max"], placeholder="80000")
            new["salary_currency"] = c0.text_input(
                "Currency", profile.get("salary_currency") or "USD", max_chars=3,
                help="Yearly amounts above are in this currency. On forms for other countries (or questions "
                     "asking for GBP/EUR/...), they're converted at today's rate and rounded.").upper().strip() or "USD"
            new["notice_period"] = st.text_input("Notice period / earliest start", profile["notice_period"],
                                                 placeholder="e.g. 1 month")
            new["years_experience"] = st.text_input("Years of professional experience", profile["years_experience"])
            new["current_title"] = st.text_input("Current job title", profile["current_title"])
            new["current_company"] = st.text_input("Current company", profile["current_company"])
            c3, c4 = st.columns(2)
            new["city"] = c3.text_input("City", profile["city"])
            new["country"] = c4.text_input("Country", profile["country"])
            new["university"] = st.text_input("Current / last university", profile["university"])
            new["field_of_study"] = st.text_input("Field of study", profile["field_of_study"])
            new["highest_education"] = st.text_input("Highest education", profile["highest_education"])
            new["languages"] = st.text_input("Languages (comma separated)", profile["languages"],
                                             placeholder="e.g. English, Tamil")
            new["how_heard"] = st.text_input("How you found the job", profile["how_heard"])
            new["over_18"] = st.selectbox("Over 18?", yn, _yn_index(profile.get("over_18", "")))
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
            new["veteran_status"] = c8.selectbox("Veteran status", vets,
                                                 vets.index(profile["veteran_status"]) if profile["veteran_status"] in vets else 0,
                                                 help="Blank = decline to self-identify.")
            c9, c10 = st.columns(2)
            new["race"] = c9.text_input("Race / ethnicity", profile.get("race", ""), placeholder="e.g. Asian",
                                        help="Blank = decline to self-identify.")
            new["hispanic_latino"] = c10.selectbox("Hispanic or Latino?", yn, _yn_index(profile.get("hispanic_latino", "")))
            new["eeo_decline"] = st.checkbox("Decline other diversity questions (disability, ...)",
                                             profile["eeo_decline"])
            if st.form_submit_button("Save answers", width="stretch"):
                settings["screening_profile"] = new
                job_agent.save_app_settings(settings)
                st.success("Saved.")
                st.rerun()

    learned = memory.load()
    with st.expander(f"🧠 Learned answers ({len(learned)})"):
        st.caption("Questions you answered or corrected yourself in the browser. They're reused for the same "
                   "or very similar question next time, and shown to the AI as examples. Long answers "
                   "(e.g. 'Why us?') are only reused for the same company. Edit or delete rows here.")
        if learned:
            edited = st.data_editor(
                [{"Question": e["question"], "Answer": e["answer"], "Company": e.get("company", "")} for e in learned],
                num_rows="dynamic", width="stretch", hide_index=True, key="learned_editor",
                column_config={"Question": st.column_config.TextColumn(width="medium", disabled=True)})
            if st.button("Save learned answers", width="stretch"):
                rows = edited.to_dict("records") if hasattr(edited, "to_dict") else edited
                by_q = {e["question"]: e for e in learned}
                memory.save([{**by_q.get(r["Question"], {"key": memory.norm(r["Question"] or ""), "kind": ""}),
                              "question": r["Question"], "answer": str(r["Answer"]).strip(),
                              "company": r.get("Company") or ""}
                             for r in rows if r.get("Question") and str(r.get("Answer") or "").strip()])
                st.success("Saved.")
                st.rerun()
        else:
            st.caption("Nothing yet. When the agent leaves a question for you, answer it in the browser window "
                       "and it's remembered when you close the window.")

    st.divider()
    ai_ready = job_agent.gemini_available()
    use_ai = st.toggle(
        "Use Gemini AI for CV tailoring",
        value=ai_ready,
        disabled=not ai_ready,
        help="Optional. Without Gemini (or when it's overloaded) an offline keyword-based tailoring is used.",
    )
    if not ai_ready:
        st.caption("Gemini not configured — using offline CV tailoring.")

    always_preview = st.checkbox(
        "Always preview the CV before applying",
        value=not preview_confirmed,
        help="On the first application the CV is always shown for review. Tick this to keep reviewing every time.",
    )

    st.divider()
    job_agent.prune_pending_jobs()  # hide jobs already applied to / dismissed, and cross-site duplicates
    pending_jobs = job_agent.load_pending_jobs()
    seen_urls = job_agent.load_seen_jobs()

    regions = ["All"] + sorted({j.get("search_region", "N/A") for j in pending_jobs})
    sources = ["All"] + sorted({j.get("source", "LinkedIn/Indeed (scraped)") for j in pending_jobs})
    categories = ["All"] + sorted({j.get("target_category", "N/A") for j in pending_jobs})

    selected_region = st.selectbox("Filter by Region", regions)
    selected_category = st.selectbox("Filter by Category", categories)
    selected_source = st.selectbox("Filter by Source", sources)

    st.divider()
    st.metric("Pending Review", len(pending_jobs))
    st.metric("Reviewed / Archived", len(seen_urls))


# --- Helpers ---
def make_cv(title: str, company: str, description: str, output_dir: str = ".") -> str:
    with st.spinner("Tailoring your CV..."):
        path = job_agent.tailor_cv(title, company, description, use_ai=use_ai, output_dir=output_dir)
    source = job_agent.LAST_TAILOR_SOURCE or "offline"
    if use_ai and source == "offline":
        st.warning("Gemini is busy or unavailable right now — used offline tailoring instead.")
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
    c1, c2 = st.columns(2)
    with open(path, "rb") as f:
        c1.download_button("⬇️ Download .docx", f.read(), file_name=os.path.basename(path),
                           key=f"dl_{key}", width="stretch")
    if c2.button("📂 Open in Word / Pages", key=f"open_{key}", width="stretch"):
        subprocess.run(["open", os.path.abspath(path)], check=False)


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
        st.warning("Gemini is busy or unavailable — the cover letter uses your template from profile.json.")
    return path


def show_cover_letter(path: str, key: str, expanded: bool = False):
    with st.expander(f"✉️ Cover letter — via {job_agent.LAST_COVER_SOURCE or 'saved file'}", expanded=expanded):
        st.caption(f"`{os.path.abspath(path)}`")
        st.markdown(job_agent.read_cover_letter(path).replace("\n\n", "\n\n"))
        with open(path, "rb") as f:
            st.download_button("⬇️ Download cover letter (.docx)", f.read(), file_name=os.path.basename(path),
                               key=f"dl_cover_{key}")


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
               else "'Open in my normal browser' is selected in the sidebar")
        st.info(f"Auto-fill skipped because {why}. "
                "Opened the job in your normal browser and showed the tailored CV in Finder. "
                "Click Apply there and attach the CV. The job stays in New jobs until you click "
                "**✔️ I've applied** on it.")
    else:
        st.info("Opening Chrome: it clicks **Apply**, uploads your CV, fills your details and steps through the form. "
                "If the site asks you to **sign in**, do it in that window and the agent continues by itself. "
                + ("With **auto-submit on**, it submits when every required field is filled and closes the window; "
                   "otherwise it stops so you can finish. "
                   if auto_submit else
                   "It stops at the final **Submit** button (highlighted in red) so you can check and submit. ")
                + "If the window stays open, **quit it (⌘Q)** when you're done to return here.")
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
                       "when you're done, or **Approve & Apply** again to continue.")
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
                        "(edit them under 🧠 Learned answers in the sidebar)")
            st.dataframe([{"Question": a["question"], "Your answer": a["answer"], "": a["why"]}
                          for a in fill["learned"]], width="stretch", hide_index=True)
    if st.button("Continue", key=f"continue_{idx}"):
        st.rerun()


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
        st.caption("Needs Gemini (set GEMINI_API_KEY in .env).")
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
        st.caption("Needs Gemini (set GEMINI_API_KEY in .env).")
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
if st.session_state.get("show_demo") or not preview_confirmed:
    with st.expander("👀 Demo CV preview — check how your tailored CV will look",
                     expanded=bool(st.session_state.get("show_demo"))):
        demo = job_agent.DEMO_JOB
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
                st.session_state["show_demo"] = False
                st.session_state.pop("demo_path", None)
                st.rerun()

# --- Tabs ---
tracker = job_agent.load_tracker()
tracker_keys = {job_agent.job_key(e["company"], e["title"]) for e in tracker if e["status"] != job_agent.UNFINISHED}
unfinished = job_agent.unfinished_keys()
tab_new, tab_apps = st.tabs(["📥 New jobs", f"📋 My applications ({len(tracker)})"])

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

with tab_new:
    # --- Filter Jobs ---
    filtered_jobs = [
        j for j in pending_jobs
        if job_agent.job_key(j.get("company", ""), j.get("title", "")) not in tracker_keys
        and (selected_region == "All" or j.get("search_region") == selected_region)
        and (selected_category == "All" or j.get("target_category") == selected_category)
        and (selected_source == "All" or j.get("source", "LinkedIn/Indeed (scraped)") == selected_source)
    ]

    if not filtered_jobs:
        st.info("No pending jobs match your current filters. Click **Find New Jobs Now** in the sidebar or wait for the next background check.")
        st.stop()

    # --- Job Cards ---
    for idx, job in enumerate(filtered_jobs):
        with st.container(border=True):
            col1, col2 = st.columns([3, 1])

            with col1:
                st.subheader(f"{job['title']} — {job['company']}")
                st.markdown(
                    f"**Region:** `{job.get('search_region', 'N/A')}` ({job.get('location', 'N/A')}) &nbsp;|&nbsp; "
                    f"**Track:** `{job.get('target_category', 'N/A')}`"
                )
                manual = job_sources.is_manual_only(job.get("apply_url") or job["job_url"])
                badge = ("👤 Apply yourself — LinkedIn/Indeed don't allow bots" if manual else
                         "🤖 Agent can auto-fill" + (" & submit" if auto_submit else ""))
                st.markdown(f"**Source:** `{job.get('source', 'LinkedIn/Indeed (scraped)')}` &nbsp;|&nbsp; {badge}")
                st.markdown(f"[🔗 Open Original Job Posting]({job['job_url']})")
                started = unfinished.get(job_agent.job_key(job.get("company", ""), job.get("title", "")))
                if started:
                    st.warning(f"⏳ Started on {started['date']} but not submitted"
                               + (f" — {started['notes'][-160:]}" if started.get("notes") else ""))

                with st.expander("View Job Description"):
                    desc = job.get("description", "").strip()
                    st.write(desc if desc and desc != "nan" else "No description text scraped for this listing.")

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
