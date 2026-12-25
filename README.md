# ai-ml-intern-job-alert

100% free, zero-API-key automated job alert bot running on GitHub Actions every 3 hours. Scrapes Indian AI/ML internships and fresher roles from major job boards (`linkedin`, `indeed`, `glassdoor`, `naukri`, `google`) plus public LinkedIn hiring posts, deduplicates against `seen_jobs.json`, and emails an HTML digest via Gmail SMTP when new openings appear.

> **Alert-only**: Never auto-applies. Never stores credentials in code.

## Project Structure

- `scraper.py` — Main runner (job board scraping, public LinkedIn post search, keyword filtering, deduplication, Gmail SMTP HTML digest).
- `seen_jobs.json` — Persists already-emailed job IDs/URLs (automatically committed back to `main` by GitHub Actions).
- `requirements.txt` — Python dependencies (`python-jobspy`, `pandas`, `requests`, `beautifulsoup4`).
- `.github/workflows/job_alert.yml` — Scheduled workflow (`cron: "0 */3 * * *"`) + manual `workflow_dispatch`.

## Setup Guide

### 1. Create a Dedicated Sender Gmail & 16-Character App Password

Use a dedicated Gmail address solely for sending job alerts (recommended for security):

1. Sign in to the Google Account you want to use as the **sender**.
2. Go to **Google Account → Security**.
3. Turn on **2-Step Verification** (required before App Passwords become available).
4. Search for **App passwords** in Google Account Security (or visit `myaccount.google.com/apppasswords`).
5. Enter an app name (e.g., `ai-ml-job-alert`) and click **Create**.
6. Copy the generated **16-character App Password** (you can remove spaces or keep them as provided, though removing spaces is cleanest).

### 2. Add Secrets in GitHub Repository Settings

Push this repository to GitHub (make sure the default branch is `main`), then configure your environment secrets:

1. Open your GitHub repository.
2. Go to **Settings → Secrets and variables → Actions**.
3. Click **New repository secret** and add these three secrets:
   - `EMAIL_USER` — Your dedicated sender Gmail address (e.g., `your-bot-sender@gmail.com`)
   - `EMAIL_PASS` — The 16-character Gmail App Password from Step 1
   - `EMAIL_TO` — Your personal email address where you want to receive the alerts (supports comma-separated addresses if needed)

### 3. Enable & Test the Workflow

1. In your GitHub repo, open the **Actions** tab.
2. Select **AI/ML Intern Job Alert** and click **Enable workflow** (if prompted).
3. Click **Run workflow** (`workflow_dispatch`) to trigger an immediate test run.
4. Once enabled, it runs automatically every 3 hours (`0 */3 * * *`) and commits updates to `seen_jobs.json` only when new alerts are emailed.

## Local Testing (Optional)

Set environment variables in your terminal (never hardcode them in files):

```powershell
$env:EMAIL_USER="your-bot-sender@gmail.com"
$env:EMAIL_PASS="your16charapppass"
$env:EMAIL_TO="your-personal-email@gmail.com"
pip install -r requirements.txt
python scraper.py
```
