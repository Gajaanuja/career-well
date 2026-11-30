"""Answers screening questions on application forms.

Safety rules:
- Facts about you (visa, work rights, salary, notice, relocation, ...) come ONLY from your saved profile.
  If a profile answer is blank, the question is left for you (and auto-submit won't happen).
- Diversity/EEO questions are answered "decline to self-identify".
- AI (Gemini, or an offline template) only writes answers to open questions and to experience
  questions it can back up from your CV. It is never asked about the sensitive topics above.
"""
import re

# Profile answers. Blank = "ask me" (the agent leaves that question for you).
DEFAULT_PROFILE = {
    "work_authorized": "",        # "Yes"/"No": already allowed to work in the job's country without a visa?
    "needs_sponsorship": "",      # "Yes"/"No": need visa sponsorship now or in the future?
    "willing_to_relocate": "",    # "Yes"/"No"
    "salary_expectation": "",     # free text, e.g. "USD 70,000 per year"
    "salary_min": "",             # numbers only, e.g. "65000"
    "salary_max": "",
    "salary_currency": "USD",     # currency of the three salary values; converted to the job's currency
    "notice_period": "",          # e.g. "1 month"
    # The next values come from "screening_defaults" in profile.json (git-ignored).
    "years_experience": "",
    "current_title": "",
    "current_company": "",
    "country": "",
    "city": "",
    "highest_education": "",
    "university": "",
    "other_universities": "",
    "field_of_study": "",
    "over_18": "",
    "gender": "",                 # e.g. "Female" - blank = decline to self-identify
    "veteran_status": "",         # e.g. "I am not a protected veteran" - blank = decline
    "hispanic_latino": "",        # "Yes"/"No" - blank = decline
    "race": "",                   # e.g. "Asian" - blank = decline
    "has_security_clearance": "",  # "Yes"/"No": hold an active (US) government security clearance?
    "clearance_eligible": "",      # "Yes"/"No": eligible to obtain one (usually needs US citizenship)?
    "languages": "",              # comma separated, e.g. "English, Tamil"
    "how_heard": "Company website",
    "eeo_decline": True,
}

DECLINE_WORDS = ["decline", "prefer not", "don't wish", "do not wish", "not to disclose", "not to answer",
                 "choose not", "rather not", "not wish to", "i don't want", "not specified"]
YES_WORDS = ["yes", "i acknowledge", "i agree", "i consent", "i confirm", "i understand", "i certify",
             "i have read", "agree", "acknowledge", "consent", "confirm", "accept"]
NO_WORDS = ["no", "i do not", "i don't", "i am not", "i will not", "not "]

# Topics the AI must never answer (only your profile can).
SENSITIVE = re.compile(
    r"sponsor|visa|authori[sz]|eligib|right to work|entitled to work|work permit|citizen|clearance|"
    r"salary|compensation|pay expectation|expected pay|\brate\b|notice period|start date|when can you start|"
    r"relocat|criminal|convict|background check|drug|gender|race|ethnic|hispanic|latino|veteran|disabilit|"
    r"(live|reside|based|located) (in|within|near)|commut|in[- ]office|on[- ]?site|hybrid|travel|time ?zone|"
    r"sexual orientation|transgender|pronoun|\bage\b|date of birth|18 years|marital|religio|union", re.I)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def pick_option(options: list[str], desired: str) -> str | None:
    """Chooses the option that best matches the desired answer ("Yes", "No", "decline", or text)."""
    if not options or not desired:
        return None
    opts = [(o, _norm(o)) for o in options if _norm(o) and _norm(o) not in ("select...", "select", "please select")]
    d = _norm(desired)
    for o, n in opts:
        if n == d:
            return o
    if d == "decline":
        for o, n in opts:
            if any(w in n for w in DECLINE_WORDS):
                return o
        return None
    negated = re.compile(r"\b(not|no|don't|do not|unable|cannot|can't)\b")
    if d == "yes":
        for o, n in opts:
            if n.startswith("yes") or any(n.startswith(w) for w in YES_WORDS[1:]):
                return o
        # Sentence options, e.g. "I am willing to relocate to this job's location." (never "I currently live ...")
        for o, n in opts:
            if re.search(r"\bwilling\b|\brelocat", n) and not negated.search(n):
                return o
        return None
    if d == "no":
        for o, n in opts:
            if n == "no" or n.startswith("no,") or n.startswith("no ") or any(n.startswith(w) for w in NO_WORDS[1:4]):
                return o
        for o, n in opts:
            if re.search(r"\bwilling\b|\brelocat", n) and negated.search(n):
                return o
        return None
    aliases = {"female": ["female", "woman", "women"], "male": ["male", "man", "men"]}.get(d)
    if aliases:  # whole words only, so "male" never matches "female"
        for o, n in opts:
            if any(re.search(rf"\b{a}\b", n) for a in aliases):
                return o
        return None
    for o, n in opts:
        if n.startswith(d) or d.startswith(n):
            return o
    for o, n in opts:
        if d in n or n in d:
            return o
    # Sentence answers: best word overlap, and "not ..." only matches options that also say no/not.
    neg = re.compile(r"\b(not|no|don't|do not|never|non)\b")
    words = lambda s: set(re.findall(r"[a-z]{3,}", s)) - {"not", "the", "and", "you", "your", "are", "one", "more"}
    dw, dneg = words(d), bool(neg.search(d))
    best, score = None, 0
    for o, n in opts:
        if bool(neg.search(n)) != dneg or any(w in n for w in DECLINE_WORDS):
            continue
        s = len(dw & words(n))
        if s > score:
            best, score = o, s
    return best if score >= 1 and len(dw) >= 2 else None


SOUTH_ASIA = ("sri lanka", "india", "pakistan", "bangladesh", "nepal", "bhutan", "maldives")


def pick_race(options: list[str], race: str, country: str = "") -> str | None:
    """'Asian' -> the plain 'Asian' option if there is one; if the form only lists subgroups
    (East/South/Southeast Asian), use your country to choose (Sri Lanka -> South Asian)."""
    r = _norm(race)
    for o in options:
        if _norm(o) == r or _norm(o).startswith(r + " ") or _norm(o).startswith(r + "("):
            return o
    if r == "asian" and _norm(country) in SOUTH_ASIA:
        sub = next((o for o in options if "south asian" in _norm(o) and "southeast" not in _norm(o)), None)
        if sub:
            return sub
    return pick_option(options, race)


COUNTRY_CODES = {"sri lanka": ["sri lanka", "lka", ", lk"]}


def pick_location(options: list[str], answer: str) -> str | None:
    """Picks a place suggestion, preferring ones in your country (e.g. 'Colombo, LKA' over 'Colombo, BRA')."""
    city, _, country = (answer or "").partition(",")
    city, country = _norm(city), _norm(country)
    in_city = [o for o in options if city and city in _norm(o)]
    marks = COUNTRY_CODES.get(country, [country]) if country else []
    for o in in_city:
        if any(m and m in _norm(o) for m in marks):
            return o
    return in_city[0] if in_city and not country else None


def source_candidates(how_heard: str, company: str) -> list[str]:
    """Ways to say 'I found it on your website', most specific first, ending with 'Other'."""
    c = (company or "").split(",")[0].strip()
    return [how_heard, f"{c} website", f"{c} careers", "company website", "careers page", "career site",
            "careers website", "website", "other"]


def rule_answer(label: str, profile: dict, cv_text: str = "", company: str = "") -> tuple[str | None, str]:
    """Answer from your profile/CV for well-known questions. Returns (answer, topic) - answer None = ask you.
    topic is "" when the question isn't one the rules know about."""
    q = _norm(label)
    p = {**DEFAULT_PROFILE, **(profile or {})}

    decline = "decline" if p.get("eeo_decline", True) else None
    if re.search(r"\bveteran", q) and p.get("veteran_status"):
        return p["veteran_status"], "veteran status"
    if re.search(r"\b(gender|sex)\b", q) and not re.search(r"transgender|orientation|pronoun|identity differ|same as", q) \
            and p.get("gender"):
        return p["gender"], "gender"
    if re.search(r"hispanic|latin[oa]|latinx", q) and not re.search(r"\brace\b", q) and p.get("hispanic_latino"):
        return p["hispanic_latino"], "hispanic/latino"
    if re.search(r"\brace\b|ethnic", q) and p.get("race"):
        return p["race"], "race"
    if re.search(r"gender|race|ethnic|hispanic|latino|veteran|disabilit|sexual orientation|transgender|pronoun", q):
        return decline, "diversity"
    if "clearance" in q:
        if re.search(r"eligib|able to obtain|obtain|willing", q) and not re.search(r"currently hold|active", q):
            return (p["has_security_clearance"] == "Yes" and "Yes" or p["clearance_eligible"] or None), "security clearance"
        return (p["has_security_clearance"] or None), "security clearance"
    if "sponsor" in q:
        return (p["needs_sponsorship"] or None), "sponsorship"
    if re.search(r"authori[sz]ed to work|eligible to work|right to work|entitled to work|legally (able|permitted) to work|work authori[sz]ation|work permit", q):
        return (p["work_authorized"] or None), "work authorisation"
    if "relocat" in q:
        return (p["willing_to_relocate"] or None), "relocation"
    if re.search(r"(live|reside|based|located) (in|within|near)|commut|in[- ]office|on[- ]?site|hybrid|"
                 r"willing to travel|travel requirement|work from (the|our) office|time ?zone|hours overlap", q):
        return None, "where you live / work"  # depends on your situation - always left for you
    if re.search(r"salary|compensation|pay expectation|expected pay", q):
        if re.search(r"beginning|minimum|lower|start of|from", q):
            return (p["salary_min"] or None), "salary"
        if re.search(r"\bend\b|maximum|upper|top of", q):
            return (p["salary_max"] or None), "salary"
        return (p["salary_expectation"] or None), "salary"
    if re.search(r"notice period|start date|when can you start|available to start|earliest", q):
        return (p["notice_period"] or None), "notice period"
    if re.search(r"were you referred|employee referral|referred by", q):
        return "No", "referral"
    if re.search(r"hear(d)? about|how did you (find|learn|discover)|where did you (see|find)|source of", q):
        return p["how_heard"], "source"
    if re.search(r"(previously|ever|before|currently)\b.*\b(work|employ)", q) and company:
        return ("Yes" if company.lower() in cv_text.lower() else "No"), "previous employment"
    if re.search(r"acknowledge|consent|privacy|i agree|do you agree|terms|certify|attest|confirm that|read and understand", q):
        return "Yes", "consent"
    if re.search(r"18 years|over the age|legal age|at least 18", q):
        return (p["over_18"] or None), "age"
    if re.search(r"current (job )?title|current position|current role", q):
        return p["current_title"], "current title"
    if re.search(r"current (company|employer)|most recent (company|employer)", q):
        return p["current_company"], "current company"
    if re.search(r"^country|country of residence|which country|country\b.*(live|reside)", q):
        return p["country"], "country"
    if re.search(r"(^|\b)(city|location)\b|where are you (located|based)|current location", q) and "relocat" not in q:
        return f"{p['city']}, {p['country']}", "location"
    if re.search(r"which (university|school|college|institution)|(university|school|college|institution) (are you|did you|you)|name of (your )?(university|school|college)", q):
        return p["university"], "university"
    if re.search(r"field of study|major|discipline|area of study", q):
        return p["field_of_study"], "field of study"
    if re.search(r"highest (level of )?education|degree", q) and not re.search(r"year|field|major|school|university", q):
        return p["highest_education"], "education"
    if "year" in q and "experience" in q:
        tail = q.split("experience", 1)[1]
        if not re.search(r"\b(with|in|using|on)\b", tail) and not re.search(r"\b(security|soc|siem|cloud|python|java|android|ios|kotlin|network)\b", q):
            return (p["years_experience"] or None), "experience"
        return None, ""  # tool-specific experience: answered from your CV by AI
    if re.search(r"language", q) and not re.search(r"programming|coding", q) and p["languages"]:
        return p["languages"], "languages"
    return None, ""


OPEN_QUESTION = re.compile(
    r"\?|^(why|what|how|describe|tell|share|explain|give an example)\b|proudest|favou?rite project|accomplishment|"
    r"motivat|cover letter", re.I)


def worth_answering(q: dict) -> bool:
    """Optional questions the AI should still answer: open essay-style questions (why us, proudest project...)."""
    label = _norm(q["label"])
    if q["kind"] != "textarea" or not label or label in ("additional information", "type your response"):
        return False
    return bool(OPEN_QUESTION.search(label))


STORY: dict = {}  # filled from profile.json "story" by job_agent


def offline_answer(label: str, job: dict) -> str | None:
    """Short template answers for common open questions when Gemini isn't available."""
    q = _norm(label)
    company, title = job.get("company", "the company"), job.get("title", "this role")
    if re.search(r"why (do you want|are you interested|.*" + re.escape(company.lower()) + r")|why this (role|company)|interest(ed)? in (this|the) (role|position)|motivat", q):
        template = STORY.get("why_us_answer", "")
        return template.replace("{title}", title).replace("{company}", company) if template else None
    if re.search(r"tell us about yourself|introduce yourself|summary|about you", q):
        return STORY.get("about_me_answer") or None
    return None


# JavaScript that lists every question on the page (tags each control with data-ja-q so we can find it again).
COLLECT_JS = r"""() => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const dialogs = [...document.querySelectorAll('[role=dialog], dialog')]
    .filter(d => vis(d) && d.querySelector('input, textarea, select'));
  const root = dialogs.length ? dialogs[dialogs.length - 1] : document;
  const txt = el => (el ? (el.innerText || el.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const container = e => e.closest('.application-question, fieldset, [role=radiogroup], [role=group], [class*=question]')
                         || e.closest('li, [class*=field]');
  const questionText = e => {
    const c = container(e);
    const head = c && c.querySelector('legend, .application-label, [class*=question-text], [class*=label]:not(:has(input)), [class*=title]');
    return txt(head) || '';
  };
  const looksLikeName = s => !s || /^[\w-]*\[|^question_\d+|^cards\[/.test(s);
  const labelOf = e => {
    let l = '';
    if (e.labels && e.labels.length) l = txt(e.labels[0]);
    const lb = e.getAttribute('aria-labelledby');
    if (!l && lb) l = lb.split(' ').map(id => txt(document.getElementById(id))).join(' ');
    if (!l) l = e.getAttribute('aria-label') || e.placeholder || '';
    if (looksLikeName(l)) l = questionText(e) || l || e.name || '';
    return l;
  };
  const chosenValue = e => {  // custom dropdowns keep the chosen answer a few levels above the <input>
    let c = e;
    for (let i = 0; i < 4 && c; i++) {
      c = c.parentElement;
      const ch = c && c.querySelector('[class*=single-value], [class*=singleValue], [class*=multi-value]');
      if (ch && txt(ch)) return txt(ch);
    }
    return '';
  };
  const qs = []; const groups = {}; let n = 0;
  for (const e of root.querySelectorAll('input, textarea, select')) {
    const type = (e.type || '').toLowerCase();
    if (['hidden', 'submit', 'button', 'file', 'search', 'password', 'reset', 'image'].includes(type) || e.disabled) continue;
    // Hidden helper inputs under custom dropdowns (aria-hidden, not focusable) aren't questions.
    if (e.getAttribute('aria-hidden') === 'true' && e.tabIndex === -1 && !['radio', 'checkbox'].includes(type)) continue;
    const req = e.required || e.getAttribute('aria-required') === 'true';
    if (type === 'radio' || type === 'checkbox') {
      const key = e.name || ('_solo' + n);
      let g = groups[key];
      if (!g) {
        const c = container(e);
        g = groups[key] = {id: n++, kind: type, label: (questionText(e) || txt(c) || labelOf(e)).slice(0, 300),
                           options: [], required: req, filled: false, value: ''};
        qs.push(g);
      }
      const opt = txt(e.labels && e.labels[0]) || e.getAttribute('aria-label') || e.value;
      e.setAttribute('data-ja-q', g.id); e.setAttribute('data-ja-opt', opt);
      g.options.push(opt);
      if (e.checked) { g.filled = true; g.value = g.value ? g.value + ', ' + opt : opt; }
      if (req) g.required = true;
      continue;
    }
    const isCombo = e.getAttribute('role') === 'combobox';
    if (!vis(e) && !isCombo) continue;
    const id = n++; e.setAttribute('data-ja-q', id);
    const kind = e.tagName === 'SELECT' ? 'select' : e.tagName === 'TEXTAREA' ? 'textarea' : isCombo ? 'combobox' : 'text';
    let filled = false, options = [], value = '';
    if (kind === 'select') {
      options = [...e.options].filter(o => o.value).map(o => txt(o)); filled = !!e.value;
      value = filled && e.selectedOptions[0] ? txt(e.selectedOptions[0]) : '';
    } else if (kind === 'combobox') { value = chosenValue(e); filled = !!value; }
    else { value = String(e.value || '').trim(); filled = !!value; }
    qs.push({id, kind, label: labelOf(e).slice(0, 300), options, required: req, filled, type, value});
  }
  return qs;
}"""


def collect_questions(frame) -> list[dict]:
    try:
        return frame.evaluate(COLLECT_JS)
    except Exception:
        return []


def _combobox_options(frame, el, typed: str | None) -> list:
    el.click()
    if typed:
        el.fill("")
        el.type(typed[:40], delay=50)
    # Searches (e.g. city lookups) can take a few seconds: wait for options, up to ~6s.
    opts = frame.locator("[role=option]:visible")
    for _ in range(12 if typed else 4):
        frame.wait_for_timeout(500)
        if opts.count() and not re.search(r"loading|searching", opts.first.inner_text() or "", re.I):
            frame.wait_for_timeout(300)  # let the rest of the list arrive
            break
    return opts.all()


def apply_answer(frame, q: dict, answer: str) -> bool:
    """Puts an answer into the form control(s) for question q. Returns True if it stuck."""
    sel = f"[data-ja-q='{q['id']}']"
    try:
        if q["kind"] in ("text", "textarea"):
            el = frame.locator(sel).first
            el.fill(str(answer))
            return True
        if q["kind"] == "select":
            opt = pick_option(q["options"], answer)
            if not opt:
                return False
            frame.locator(sel).first.select_option(label=opt)
            return True
        if q["kind"] == "radio" or (q["kind"] == "checkbox" and len(q["options"]) <= 2):
            opt = pick_option(q["options"], answer)
            if not opt:
                return False
            el = frame.locator(f"{sel}[data-ja-opt={_css_str(opt)}]").first
            try:
                el.check(force=True, timeout=3000)
            except Exception:
                el.evaluate("e => e.click()")
            return True
        if q["kind"] == "checkbox":  # multi-select list, e.g. languages
            wanted = []
            for part in re.split(r"[,;/]|\band\b", str(answer)):
                part = part.strip()
                # "english tamil" (no commas): try each word on its own if the whole phrase isn't an option
                if part and not pick_option(q["options"], part) and " " in part:
                    wanted += part.split()
                elif part:
                    wanted.append(part)
            done = False
            for w in wanted:
                opt = pick_option(q["options"], w)
                if opt:
                    frame.locator(f"{sel}[data-ja-opt={_css_str(opt)}]").first.check(force=True, timeout=3000)
                    done = True
            return done
        if q["kind"] == "combobox":
            el = frame.locator(sel).first
            yn = _norm(answer) in ("yes", "no", "decline")
            options = _combobox_options(frame, el, None if yn else str(answer).split(",")[0])
            texts = [o.inner_text().strip() for o in options]
            opt = pick_option(texts, answer)
            if opt is None and texts and not yn and "," in str(answer):
                opt = pick_location(texts, str(answer))  # place search, e.g. "Colombo, Sri Lanka"
            if opt is None:
                el.press("Escape")
                return False
            options[texts.index(opt)].click()
            return True
    except Exception:
        return False
    return False


def _css_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
