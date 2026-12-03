# 💼 Job Finder

A job-search helper that runs on your own computer. It:

- **Finds jobs from all companies** on public job sites (Himalayas, Remotive, Jobicy, We Work Remotely,
  Arbeitnow), **government job services** (Sweden, Germany, Singapore) and company career pages, all
  without any sign-up. Optional free keys add more sites (see [API keys](#api-keys-all-optional)).
  Search any of 200 countries and remote jobs, for any kind of job, and optionally **only jobs you can do
  in English**.
- **Tailors your CV** and writes a **cover letter** for each job (a simple built-in method works without
  any key; an optional free Gemini AI key makes them much better).
- **Helps you apply**: opens the application in Chrome, uploads your CV, fills in your details and answers
  screening questions from your saved answers. It stops at **Submit** so you can check first.
- **Tracks your applications**, so you never see the same job twice.

## Start it

You need **Python 3.11 or newer** ([download](https://www.python.org/downloads/); on Windows tick
*"Add python.exe to PATH"*) and **Google Chrome** (recommended).

1. Download this project: the green **Code** button on GitHub → **Download ZIP** (then unzip it), or
   `git clone <repo-url>`.
2. Start it:
   - **Mac:** double-click **`start.command`**. If macOS says it can't be opened, right-click it →
     **Open** → **Open** (only needed the first time).
   - **Windows:** double-click **`start.bat`**.
   - **Linux:** run `./start.command` in a terminal.

   The first start takes a few minutes while it installs what it needs. After that it opens straight away
   in your web browser. Keep the black terminal window open while you use it; close it to stop.
3. Fill in the **2-minute setup page**: your details, your CV (a Word **.docx** file), the job titles you
   want and the countries to search. It then finds your first jobs. The key boxes at the end are
   optional: leave them empty if you don't have keys.

## API keys (all optional)

**You don't need any API key.** Without keys the app already searches the public job sites and
government job services above, and uses a simpler built-in method for CVs and cover letters. Each free key
just adds more:

| Key | What it adds | Get it (free) |
|---|---|---|
| Gemini | Much better tailored CVs, cover letters and answers to open questions; the 🧰 CV tools | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| Jooble | Jobs from 60+ countries, including most countries outside the US and Europe | [jooble.org/api/about](https://jooble.org/api/about) |
| Adzuna (App ID + App Key) | More jobs in the US, UK, much of Europe, Australia, NZ, Canada, India, Singapore, South Africa, Brazil, Mexico | [developer.adzuna.com](https://developer.adzuna.com/) |
| USAJOBS (key + your email) | US federal government jobs (most need US citizenship) | [developer.usajobs.gov](https://developer.usajobs.gov/apirequest/) |

Paste them in the app: Gemini in **⚙️ Settings → 🤖 Applying & AI**, the others in
**⚙️ Settings → 🔌 Job sites & keys**. You can add, change or remove a key any time. A site whose key is
missing is simply skipped (the search results say so). Keys are saved only on your computer.

## Using it

| Where | What |
|---|---|
| Sidebar → **🔄 Find New Jobs Now** | Searches again. Use the filters below it to narrow the list. |
| **📥 New jobs** | **✅ Approve & Apply** tailors your CV and opens the application. **✔️ I've applied** if you finished it yourself. **❌ Dismiss** hides a job for good. A job you started but didn't submit stays in the list. |
| **📋 My applications** | Every job you applied to. Update the status (Interviewing, Offer, ...) as you hear back. |
| **🧰 CV tools** | Best-fit job titles for your CV, a stronger "master CV", and a demo of a tailored CV. |
| **⚙️ Settings** | Everything else: |
| → 👤 Profile & CV | Your details and your CV (upload a new one any time). |
| → 🎯 Job preferences | Job titles, experience level, countries (or whole groups like *English-friendly Europe*), remote, English-only. Save several sets, e.g. "Data jobs in Europe" and "Remote analyst jobs". |
| → 🤖 Applying & AI | Auto-fill or normal browser, auto-submit (off by default), cover letters, your Gemini key (optional). |
| → 📝 Screening answers | Visa, salary, notice period... The agent never guesses these: leave one blank and it leaves that question for you. |
| → 🔌 Job sites & keys | Turn job sites on/off and add optional free keys (Jooble adds 60+ countries). |

### Tips

- **Few jobs found?** Use shorter job titles ("Analyst" finds more than "Junior Data Analyst"), pick
  *Any level*, add countries, or add an optional free [Jooble key](https://jooble.org/api/about).
- **Better CVs and cover letters:** add an optional free [Gemini key](https://aistudio.google.com/apikey) in
  ⚙️ Settings → 🤖 Applying & AI. Your CV works best with a **Summary** and a **Skills** section.
- **Signing in:** if a job site asks you to sign in, do it in the Chrome window that opens; it's remembered.
- **LinkedIn / Indeed / government portals** don't allow automated applying, so those open in your normal
  browser for you to apply yourself.
- **Always check before you submit.** Auto-submit is off by default.

## Your privacy

Everything stays on your computer. Your details, CV, settings, keys, saved logins and application history
are in git-ignored files (`profile.json`, `app_settings.json`, `.env`, `base_cv.docx`, `.browser_profile/`,
`applications.json`, ...), so they are never uploaded if you commit or share the project. Information only
leaves your computer when the app searches job sites, sends your CV and the job text to Gemini (if you add a
key), or fills in an application you approved.

## Updating

If you used `git clone`: run `git pull`, then start it again (new packages install automatically).

## For developers

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt && playwright install chromium
streamlit run app.py
```

Background check for new jobs with a macOS notification: `python job_agent.py --notify-only`.
