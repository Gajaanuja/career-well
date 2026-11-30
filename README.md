# Job Finder Agent

A Streamlit dashboard that finds jobs matching your preferences, tailors your CV for each one,
and helps you apply.

- **Finds jobs from all companies** via public job APIs (Himalayas, Remotive, Jobicy, Arbeitnow,
  plus Jooble and Adzuna with free keys) and any company career boards (Greenhouse, Lever, Ashby) you add.
  No LinkedIn/Indeed scraping.
- **Job preferences** (job types, excluded words, countries, remote, age) are set in the dashboard.
- **Tailors your CV** (`base_cv.docx`) per job with Gemini, or an offline keyword method when Gemini is unavailable.
- **Auto-fills applications** in Chrome: clicks Apply, uploads the CV, fills your details, answers screening
  questions from your saved answers, and stops at Submit (optional, guarded auto-submit).
  LinkedIn/Indeed jobs are opened in your normal browser for you to apply yourself.
- **Tracks your applications** and never shows jobs you've applied to or dismissed again.

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium

cp .env.example .env                     # add your GEMINI_API_KEY (optional) and job API keys
cp profile.example.json profile.json     # add your details, CV content and screening defaults
# put your CV at base_cv.docx (or one is generated from profile.json)

streamlit run app.py
```

Background check for new jobs (macOS notification): `python job_agent.py --notify-only`

## Private files (git-ignored)

`.env` (API keys), `profile.json` (your details), `.browser_profile/` (saved logins),
`app_settings.json` (screening answers, settings), CVs, job queue and application history.
