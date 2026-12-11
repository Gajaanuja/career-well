<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo.svg" alt="CareerWell logo: free AI job search assistant" width="420">
  </picture>
</p>

# CareerWell: Free AI Job Search Assistant and Job Application Helper

**CareerWell** is a free, open-source **AI job search assistant** that runs on your own computer. It **finds jobs
in 200 countries**, **tailors your CV and writes a cover letter for every job**, **fills in job applications for
you**, and **tracks every application** in one simple dashboard. No sign-up, no subscription and no API key
needed.

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-dashboard-FF4B4B?logo=streamlit&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-auto--fill-2EAD33?logo=playwright&logoColor=white)
![Gemini AI](https://img.shields.io/badge/Gemini%20AI-optional-8E75B2?logo=googlegemini&logoColor=white)
![No API key required](https://img.shields.io/badge/API%20key-not%20required-brightgreen)
![Windows | macOS | Linux](https://img.shields.io/badge/runs%20on-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)

Built for job seekers who are tired of copying the same details into hundreds of forms: graduates, career
changers, people moving abroad, and anyone looking for **remote jobs**, **jobs in Europe** or
**English-speaking jobs abroad**.

---

## Contents

- [Features](#features)
- [Job sites it searches](#job-sites-it-searches)
- [How it works](#how-it-works)
- [Quick start (Windows, macOS, Linux)](#quick-start-windows-macos-linux)
- [API keys (all optional)](#api-keys-all-optional)
- [Using the dashboard](#using-the-dashboard)
- [Tips for finding more jobs](#tips-for-finding-more-jobs)
- [Privacy](#privacy)
- [FAQ](#faq)
- [For developers](#for-developers)

---

## Features

### 🔎 Job search across 200 countries
- **Finds jobs from all companies**, not just a few: public job boards, **government job services** and company
  career pages, in one search.
- **Search any of 200 countries**, or whole groups like *English-friendly Europe*, *English-speaking countries*,
  *Africa*, *Latin America & Caribbean*, *South & Southeast Asia* and *East Asia*.
- **Remote jobs** that are open to people in your country.
- **English-only filter**: keep only jobs you can do in English (it checks the ad's language and phrases like
  *"fluent German required"*).
- **Any kind of job**: type the job titles you want (*Data Analyst*, *Nurse*, *Accountant*, *iOS Developer*...)
  and pick your experience level.
- **Hides jobs you can't get from abroad**: ads that say you must already live in the country, be a citizen or
  permanent resident, already have the right to work there, hold a security clearance, or that won't sponsor a
  visa. The reason is quoted on the job, and you can show these jobs again with one click.
- **Filters** by country, job type, job site, and **open sites vs sites that need a free key**.
- **Never shows the same job twice**, even when it's posted on several sites.

### 📝 AI CV tailoring and cover letters
- **Tailors your CV to each job description** (ATS-friendly Word `.docx`), keeping your real experience.
- **Writes a cover letter for each job** and uploads or pastes it into the application.
- **CV tools**: best-fit job titles for your CV and a stronger "master CV".
- Works **without any AI key** (built-in method); a **free Google Gemini key** makes the results much better.

### 🤖 Job application autofill
- **Opens the application in Chrome, uploads your CV, fills in your details** and answers screening questions
  (visa, salary, notice period, work authorisation...) from your saved answers.
- **Learns from you**: questions you answer in the browser are remembered for next time.
- **Never guesses** personal answers, and **stops at Submit** so you can check first. Auto-submit is off by
  default.

### 📋 Job application tracker
- Every application in one list with its status: Applied, Interviewing, Offer, Rejected...
- **Unfinished applications stay in your list**, so closing a tab by accident never loses a job.

---

## Job sites it searches

| Type | Job sites | Needs |
|---|---|---|
| Remote job boards | Himalayas, Remotive, Jobicy, We Work Remotely, Working Nomads | Nothing |
| Europe job board | Arbeitnow (mostly Germany) | Nothing |
| 🏛️ Government job services | **EURES**, the EU's job portal (27 EU countries plus Norway, Iceland, Switzerland, Liechtenstein); **Arbetsförmedlingen** (Sweden); **Bundesagentur für Arbeit** (Germany); **MyCareersFuture** (Singapore); **Job Bank** (Canada) | Nothing |
| Company career pages | Any company on Greenhouse, Lever or Ashby that you add | Nothing |
| Job search APIs | **Jooble** (60+ countries); **Adzuna** (US, UK, Europe, Australia, Canada, India, Singapore, South Africa, Brazil, Mexico...) | Free key |
| 🏛️ US government | **USAJOBS** (US federal jobs) | Free key |

For countries whose official job sites block automated searches (such as the UK, Australia, New Zealand, India
and Japan), the app shows **direct links to their government job portals** so you can search them by hand.

---

## How it works

1. **Search:** pick your job titles and countries; CareerWell searches every site above at once.
2. **Review:** new jobs appear in a list with the full description, location and source.
3. **Approve & Apply:** one click tailors your CV, writes a cover letter and opens the application with your
   details filled in.
4. **Submit:** you check the form and press Submit yourself.
5. **Track:** the job moves to *My applications*, where you update its status as you hear back.

---

## Quick start (Windows, macOS, Linux)

You need **Python 3.11 or newer** ([download Python](https://www.python.org/downloads/); on Windows tick
*"Add python.exe to PATH"*) and **Google Chrome** (recommended).

1. **Download CareerWell:** click the green **Code** button on GitHub → **Download ZIP** and unzip it, or run
   `git clone https://github.com/Gajaanuja/career-well.git`.
2. **Start it:**
   - **Windows:** double-click **`start.bat`**.
   - **macOS:** double-click **`start.command`**. If macOS says it can't be opened, right-click it → **Open** →
     **Open** (only the first time).
   - **Linux:** run `./start.command` in a terminal.

   The first start takes a few minutes while it installs what it needs. After that it opens straight away in
   your web browser. Keep the terminal window open while you use it; close it to stop.
3. **Fill in the 2-minute setup page:** your details, your CV (a Word **.docx** file), the job titles you want
   and the countries to search. It then finds your first jobs. The key boxes are optional: leave them empty.

---

## API keys (all optional)

**You don't need any API key.** Without keys CareerWell already searches the remote job boards, government job
services and company career pages above, and uses a built-in method for CVs and cover letters. Each free key
adds more:

| Key | What it adds | Get it (free) |
|---|---|---|
| Gemini | Much better tailored CVs, cover letters and answers to open questions; the 🧰 CV tools | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| Jooble | Jobs from 60+ countries, including most countries outside the US and Europe | [jooble.org/api/about](https://jooble.org/api/about) |
| Adzuna (App ID + App Key) | More jobs in the US, UK, much of Europe, Australia, NZ, Canada, India, Singapore, South Africa, Brazil, Mexico | [developer.adzuna.com](https://developer.adzuna.com/) |
| USAJOBS (key + your email) | US federal government jobs (most need US citizenship) | [developer.usajobs.gov](https://developer.usajobs.gov/apirequest/) |

Paste them in the app: Gemini in **⚙️ Settings → 🤖 Applying & AI**, the others in
**⚙️ Settings → 🔌 Job sites & keys**. A site whose key is missing is simply skipped. Keys are saved only on your
computer.

---

## Using the dashboard

| Where | What |
|---|---|
| Sidebar → **🔄 Find New Jobs Now** | Searches again. Filter the list by country, job type, job site, or **open sites / sites with a free key**. |
| **📥 New jobs** | **✅ Approve & Apply** tailors your CV and opens the application. **✔️ I've applied** if you finished it yourself. **❌ Dismiss** hides a job for good. |
| **📋 My applications** | Your job application tracker: update the status as you hear back. |
| **🧰 CV tools** | Best-fit job titles for your CV, a stronger master CV, and a demo of a tailored CV. |
| **⚙️ Settings → 👤 Profile & CV** | Your details and your CV (upload a new one any time). |
| **⚙️ Settings → 🎯 Job preferences** | Job titles, experience level, countries or country groups, remote, English-only. Save several sets, e.g. "Data jobs in Europe" and "Remote analyst jobs". |
| **⚙️ Settings → 🤖 Applying & AI** | Auto-fill or normal browser, auto-submit (off by default), cover letters, Gemini key. |
| **⚙️ Settings → 📝 Screening answers** | Visa, salary, notice period... Leave one blank and the agent leaves that question for you. |
| **⚙️ Settings → 🔌 Job sites & keys** | Turn job sites on or off (open sites and sites with a free key) and add free keys. |

---

## Tips for finding more jobs

- **Use shorter job titles:** "Analyst" finds more than "Junior Data Analyst".
- **Pick *Any level*** and add more countries or a country group.
- **Add a free [Jooble key](https://jooble.org/api/about)** for 60+ more countries.
- **Better CVs and cover letters:** add a free [Gemini key](https://aistudio.google.com/apikey). Your CV works best
  with a **Summary** and a **Skills** section.
- **Signing in:** if a job site asks you to sign in, do it in the Chrome window that opens; it's remembered.
- **LinkedIn, Indeed and government portals** don't allow automated applying, so those open in your normal
  browser for you to apply yourself.

---

## Privacy

**Everything stays on your computer.** Your details, CV, settings, keys, saved logins and application history are
in git-ignored files (`profile.json`, `app_settings.json`, `.env`, `base_cv.docx`, `.browser_profile/`,
`applications.json`...), so they are never uploaded if you share the project. Information only leaves your
computer when the app searches job sites, sends your CV and the job text to Gemini (if you add a key), or fills
in an application you approved.

---

## FAQ

**Is CareerWell free?**
Yes. It's free to use, and none of the job sites it searches charge job seekers. The optional API keys are free.

**Do I need an API key or an account?**
No. It works out of the box. Free keys (Gemini, Jooble, Adzuna, USAJOBS) only add more jobs and better AI writing.

**Does it apply to jobs automatically?**
It fills in the application for you, but it stops at Submit so you can check everything. You can turn on
auto-submit in Settings if you want to.

**Can I search for jobs abroad or visa-sponsored jobs?**
Yes. Pick any of 200 countries or a group like *English-friendly Europe*, and save your visa and work
authorisation answers so screening questions are answered correctly.

**Can I find jobs that only need English?**
Yes. Tick **Only jobs I can do in English** in Job preferences to hide ads written in another language or that
require another language.

**Does it search government job websites?**
Yes. It searches EURES (31 European countries), Sweden, Germany, Singapore and Canada automatically, USAJOBS with
a free key, and links to other countries' official job portals.

**Does it work on Windows and Mac?**
Yes: Windows (`start.bat`), macOS (`start.command`) and Linux.

**Is it an ATS-friendly CV generator?**
Yes. Tailored CVs are plain Word documents with standard headings, which applicant tracking systems read well.

**Where is my data stored?**
Only on your computer, in files that are never committed or shared.

---

## For developers

```bash
git clone https://github.com/Gajaanuja/career-well.git
cd career-well
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt && playwright install chromium
streamlit run app.py
```

Built with **Python**, **Streamlit** (dashboard), **Playwright** (browser autofill), **python-docx** (CVs and
cover letters) and **Google Gemini** (optional AI). Job sources live in `job_sources.py`, the agent in
`job_agent.py`.

Background check for new jobs with a desktop notification (macOS): `python job_agent.py --notify-only`.

### Updating to the latest version (git pull)

If you installed with `git clone`, stop CareerWell (close its window, or press `Ctrl+C` in the terminal), then:

```bash
cd career-well
git pull
```

Then start it again:

- **macOS / Linux:** `./start.command` (it installs any new packages by itself).
- **Windows:** delete the `venv` folder, then double-click `start.bat` (it sets everything up again).
- **Running it by hand:** install any new packages first:

  ```bash
  source venv/bin/activate            # Windows: venv\Scripts\activate
  pip install -r requirements.txt
  streamlit run app.py
  ```

`git pull` never touches your own data: your profile, settings, CVs, the `Applications` folder, your job lists
and your application history are not part of the repository.

If `git pull` says *your local changes would be overwritten*, you changed one of the app's files. To keep
your change and still update, run `git stash`, then `git pull`, then `git stash pop`. To throw your change
away, run `git checkout -- .` and then `git pull`.

To update to a branch that hasn't been merged into `master` yet:

```bash
git fetch
git checkout branch-name
git pull
```

---

*Keywords: AI job search, job application bot, automated job applications, auto apply to jobs, CV tailoring,
resume tailoring, AI cover letter generator, job tracker, remote jobs, government jobs, EURES, jobs in Europe,
English-speaking jobs abroad, open-source job search tool.*
