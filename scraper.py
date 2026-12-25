"""Automated AI/ML Intern & Fresher Job Alert Scraper."""

from __future__ import annotations

import html
import json
import logging
import os
import re
import smtplib
import time
import xml.etree.ElementTree as ET
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlencode, urlparse, urlunparse

import pandas as pd
import requests
from bs4 import BeautifulSoup
from jobspy import scrape_jobs

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

SEEN_JOBS_PATH = Path(__file__).resolve().parent / "seen_jobs.json"

SITES = ["linkedin", "indeed", "glassdoor", "naukri", "google"]
COUNTRY_INDEED = "india"
HOURS_OLD = 24
RESULTS_WANTED = 20
SCRAPE_DELAY_SECONDS = 2

SEARCH_QUERIES = [
    "AI Intern",
    "Machine Learning Intern",
    "Deep Learning Intern",
    "Data Science Intern",
    "Computer Vision Intern",
    "LLM Intern",
    "RAG Intern",
    "AI Engineer Fresher",
]

LOCATIONS = [
    "Bengaluru, India",
    "Chennai, India",
    "Coimbatore, India",
    "Gurgaon, India",
    "Mumbai, India",
    "India",
]

LINKEDIN_POST_QUERY = (
    'site:linkedin.com/posts ("we are hiring" OR "hiring intern") '
    '("AI" OR "machine learning" OR "LLM" OR "RAG" OR "data science") '
    '("India" OR "Bengaluru" OR "Chennai" OR "Coimbatore" OR "Mumbai" OR "Gurgaon")'
)

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

AI_ML_PATTERN = re.compile(
    r"\b("
    r"ai|artificial intelligence|machine learning|deep learning|"
    r"rag|llm|llms|transformers|computer vision|data science"
    r")\b",
    re.IGNORECASE,
)

INTERN_FRESHER_PATTERN = re.compile(
    r"\b("
    r"intern|internship|internships|fresher|freshers|"
    r"0\s*years?|0\s*-\s*1|entry[\s-]level|trainee"
    r")\b",
    re.IGNORECASE,
)

UNPAID_PATTERN = re.compile(r"\b(unpaid|no\s+stipend)\b", re.IGNORECASE)


def load_seen_jobs(path: Path = SEEN_JOBS_PATH) -> list[str]:
    """Load previously seen job IDs and URLs from JSON."""
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(item) for item in data if item]
    except Exception as exc:
        logger.warning("Failed to read %s (%s); starting fresh.", path, exc)
    return []


def save_seen_jobs(seen_ids: list[str], path: Path = SEEN_JOBS_PATH) -> None:
    """Persist seen job IDs and URLs to JSON without duplicates."""
    unique_ordered = list(dict.fromkeys(seen_ids))
    path.write_text(json.dumps(unique_ordered, indent=2) + "\n", encoding="utf-8")


def normalize_url(raw_url: str) -> str:
    """Normalize a job or LinkedIn post URL for reliable deduplication."""
    url = raw_url.strip()
    if not url:
        return ""
    parsed = urlparse(url)
    host = parsed.netloc.lower()

    # Preserve essential identifying query params on Indeed/Google, strip tracking elsewhere.
    if "indeed." in host:
        qs = parse_qs(parsed.query)
        keep = {k: v[0] for k, v in qs.items() if k in {"jk", "vjk"}}
        query = urlencode(keep)
    elif "google." in host:
        query = parsed.query
    else:
        query = ""

    clean_path = parsed.path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), host, clean_path, "", query, ""))


def clean_text(value: Any) -> str:
    """Convert scalar/NaN values safely into a stripped string."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def format_amount(value: Any) -> str:
    """Format numeric stipend/CTC amounts cleanly."""
    text = clean_text(value)
    if not text:
        return ""
    try:
        num = float(text)
        if num <= 0:
            return ""
        if num.is_integer():
            return f"{int(num):,}"
        return f"{num:,.2f}"
    except ValueError:
        return text


def format_compensation(row: pd.Series) -> str:
    """Format Stipend / CTC using min_amount and max_amount when available."""
    min_amt = format_amount(row.get("min_amount"))
    max_amt = format_amount(row.get("max_amount"))
    currency = clean_text(row.get("currency"))
    interval = clean_text(row.get("interval"))

    if min_amt and max_amt:
        amount_str = min_amt if min_amt == max_amt else f"{min_amt}–{max_amt}"
    elif min_amt:
        amount_str = f"{min_amt}+"
    elif max_amt:
        amount_str = f"Up to {max_amt}"
    else:
        return "Not listed"

    parts = [p for p in (currency, amount_str) if p]
    result = " ".join(parts)
    if interval:
        result = f"{result} / {interval}"
    return result


def is_relevant_job(title: str, description: str) -> bool:
    """Return True if posting matches AI/ML + Intern/Fresher keywords and is not unpaid."""
    combined = f"{title}\n{description}"
    if UNPAID_PATTERN.search(combined):
        return False
    return bool(AI_ML_PATTERN.search(combined) and INTERN_FRESHER_PATTERN.search(combined))


def scrape_job_boards() -> list[dict[str, str]]:
    """Scrape job boards using python-jobspy across all configured queries and locations."""
    collected: list[dict[str, str]] = []

    for query in SEARCH_QUERIES:
        for location in LOCATIONS:
            logger.info("Scraping '%s' in '%s'...", query, location)
            try:
                df = scrape_jobs(
                    site_name=SITES,
                    search_term=query,
                    google_search_term=f"{query} jobs in {location}",
                    location=location,
                    results_wanted=RESULTS_WANTED,
                    hours_old=HOURS_OLD,
                    country_indeed=COUNTRY_INDEED,
                )
                if df is not None and not df.empty:
                    logger.info("Found %d raw results for '%s' in '%s'.", len(df), query, location)
                    for _, row in df.iterrows():
                        title = clean_text(row.get("title"))
                        description = clean_text(row.get("description"))
                        if not is_relevant_job(title, description):
                            continue

                        raw_url = clean_text(row.get("job_url")) or clean_text(row.get("job_url_direct"))
                        norm_url = normalize_url(raw_url)
                        job_id = clean_text(row.get("id"))
                        if not norm_url and not job_id:
                            continue

                        company = clean_text(row.get("company")) or "Unknown Company"
                        site = clean_text(row.get("site"))
                        source_label = f"{company} ({site.capitalize()})" if site else company
                        job_location = clean_text(row.get("location")) or location

                        collected.append(
                            {
                                "id": job_id,
                                "url": norm_url,
                                "raw_url": raw_url or norm_url,
                                "company_source": source_label,
                                "title": title or "Untitled Role",
                                "location": job_location,
                                "stipend": format_compensation(row),
                            }
                        )
                else:
                    logger.info("No results for '%s' in '%s'.", query, location)
            except Exception as exc:
                logger.warning("Scrape failed for '%s' in '%s': %s", query, location, exc)

            time.sleep(SCRAPE_DELAY_SECONDS)

    return collected


def _extract_ddg_target(href: str) -> str:
    """Resolve DuckDuckGo redirect links (/l/?uddg=...) to the actual destination URL."""
    if not href:
        return ""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            return unquote(uddg[0])
    return href


def _fetch_linkedin_posts_ddg() -> list[dict[str, str]]:
    """Query DuckDuckGo HTML search for public LinkedIn hiring posts."""
    posts: list[dict[str, str]] = []
    resp = requests.post(
        "https://html.duckduckgo.com/html/",
        data={"q": LINKEDIN_POST_QUERY},
        headers=REQUEST_HEADERS,
        timeout=15,
    )
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    for result in soup.select(".result"):
        link_tag = result.select_one("a.result__a")
        if not link_tag:
            continue
        target_url = _extract_ddg_target(link_tag.get("href", ""))
        if "linkedin.com/posts" not in target_url.lower():
            continue

        title = link_tag.get_text(" ", strip=True)
        snippet_tag = result.select_one(".result__snippet")
        snippet = snippet_tag.get_text(" ", strip=True) if snippet_tag else ""
        norm_url = normalize_url(target_url)
        if not norm_url:
            continue

        display_title = f"{title} — {snippet}" if snippet else title
        posts.append(
            {
                "id": "",
                "url": norm_url,
                "raw_url": norm_url,
                "company_source": "LinkedIn Post",
                "title": display_title[:240],
                "location": "India (LinkedIn Post)",
                "stipend": "Not listed",
                "_description": snippet,
            }
        )
    return posts


def _fetch_linkedin_posts_bing_rss() -> list[dict[str, str]]:
    """Fallback public Bing RSS query for LinkedIn hiring posts."""
    posts: list[dict[str, str]] = []
    resp = requests.get(
        "https://www.bing.com/search",
        params={"q": LINKEDIN_POST_QUERY, "format": "rss"},
        headers=REQUEST_HEADERS,
        timeout=15,
    )
    resp.raise_for_status()

    root = ET.fromstring(resp.text)
    for item in root.findall(".//item"):
        link = clean_text(item.findtext("link"))
        if "linkedin.com/posts" not in link.lower():
            continue
        title = clean_text(item.findtext("title"))
        desc = clean_text(item.findtext("description"))
        norm_url = normalize_url(link)
        if not norm_url:
            continue

        display_title = f"{title} — {desc}" if desc else title
        posts.append(
            {
                "id": "",
                "url": norm_url,
                "raw_url": norm_url,
                "company_source": "LinkedIn Post",
                "title": display_title[:240],
                "location": "India (LinkedIn Post)",
                "stipend": "Not listed",
                "_description": desc,
            }
        )
    return posts


def scrape_linkedin_posts() -> list[dict[str, str]]:
    """Fetch public LinkedIn 'We Are Hiring' posts without login, never failing main run."""
    raw_posts: list[dict[str, str]] = []
    try:
        raw_posts = _fetch_linkedin_posts_ddg()
        logger.info("DuckDuckGo returned %d LinkedIn post candidates.", len(raw_posts))
    except Exception as exc:
        logger.warning("DuckDuckGo LinkedIn post search failed: %s", exc)

    if not raw_posts:
        try:
            raw_posts = _fetch_linkedin_posts_bing_rss()
            logger.info("Bing RSS returned %d LinkedIn post candidates.", len(raw_posts))
        except Exception as exc:
            logger.warning("Bing RSS LinkedIn post search failed: %s", exc)

    filtered: list[dict[str, str]] = []
    for post in raw_posts:
        desc = post.pop("_description", "")
        if is_relevant_job(post["title"], desc):
            filtered.append(post)

    logger.info("Filtered down to %d relevant LinkedIn posts.", len(filtered))
    return filtered


def deduplicate_jobs(
    jobs: list[dict[str, str]],
    seen_list: list[str],
) -> tuple[list[dict[str, str]], list[str]]:
    """Filter out already-seen jobs and duplicate entries within the same run."""
    seen_set = set(seen_list)
    new_jobs: list[dict[str, str]] = []
    updated_seen = list(seen_list)

    for job in jobs:
        keys = [k for k in (job.get("url", ""), job.get("id", "")) if k]
        if not keys:
            continue
        if any(k in seen_set for k in keys):
            continue

        new_jobs.append(job)
        for k in keys:
            seen_set.add(k)
            updated_seen.append(k)

    return new_jobs, updated_seen


def build_email_html(jobs: list[dict[str, str]]) -> str:
    """Build a clean HTML email table for new AI/ML internships and fresher roles."""
    rows_html = []
    for job in jobs:
        company_source = html.escape(job["company_source"])
        title = html.escape(job["title"])
        location = html.escape(job["location"])
        stipend = html.escape(job["stipend"])
        link = html.escape(job["raw_url"], quote=True)

        rows_html.append(
            f"""
            <tr>
              <td style="padding:10px;border:1px solid #e5e7eb;">{company_source}</td>
              <td style="padding:10px;border:1px solid #e5e7eb;font-weight:600;">{title}</td>
              <td style="padding:10px;border:1px solid #e5e7eb;">{location}</td>
              <td style="padding:10px;border:1px solid #e5e7eb;">{stipend}</td>
              <td style="padding:10px;border:1px solid #e5e7eb;text-align:center;">
                <a href="{link}" target="_blank" rel="noopener noreferrer"
                   style="display:inline-block;padding:6px 12px;background:#2563eb;color:#ffffff;text-decoration:none;border-radius:4px;font-size:13px;">
                  Apply / View
                </a>
              </td>
            </tr>
            """
        )

    return f"""<!DOCTYPE html>
<html>
  <body style="font-family:Arial,Helvetica,sans-serif;color:#111827;margin:0;padding:16px;">
    <h2 style="margin:0 0 8px 0;color:#1f2937;">New AI/ML Internships &amp; Fresher Roles ({len(jobs)})</h2>
    <p style="margin:0 0 16px 0;color:#4b5563;font-size:14px;">
      Automated 3-hour alert digest. Review each role and apply directly via the links below.
    </p>
    <table style="border-collapse:collapse;width:100%;font-size:14px;">
      <thead>
        <tr style="background:#f3f4f6;text-align:left;">
          <th style="padding:10px;border:1px solid #e5e7eb;">Company / Source</th>
          <th style="padding:10px;border:1px solid #e5e7eb;">Role / Post</th>
          <th style="padding:10px;border:1px solid #e5e7eb;">Location</th>
          <th style="padding:10px;border:1px solid #e5e7eb;">Stipend / CTC</th>
          <th style="padding:10px;border:1px solid #e5e7eb;text-align:center;">Apply / View Link</th>
        </tr>
      </thead>
      <tbody>
        {''.join(rows_html)}
      </tbody>
    </table>
  </body>
</html>
"""


def send_email_digest(jobs: list[dict[str, str]]) -> None:
    """Send HTML digest via Gmail SMTP using strictly environment-provided credentials."""
    email_user = os.environ.get("EMAIL_USER", "").strip()
    email_pass = os.environ.get("EMAIL_PASS", "").strip()
    email_to = os.environ.get("EMAIL_TO", "").strip()

    missing = [
        name
        for name, val in (
            ("EMAIL_USER", email_user),
            ("EMAIL_PASS", email_pass),
            ("EMAIL_TO", email_to),
        )
        if not val
    ]
    if missing:
        raise RuntimeError(
            f"Missing required environment variable(s): {', '.join(missing)}. "
            "Set them in GitHub Actions Secrets or your local shell."
        )

    if "@" not in email_user:
        raise RuntimeError(
            "EMAIL_USER must be a full Gmail address (e.g., sender@gmail.com)."
        )

    # Google displays 16-char App Passwords with spaces; strip spaces if it is a 16-char code.
    compact_pass = "".join(email_pass.split())
    if len(compact_pass) == 16:
        email_pass = compact_pass

    recipients = [addr.strip() for addr in email_to.split(",") if addr.strip()]
    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"[AI/ML Job Alert] {len(jobs)} New Intern / Fresher Opening(s)"
    msg["From"] = email_user
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(build_email_html(jobs), "html", "utf-8"))
    raw_message = msg.as_string()

    last_exc: Exception | None = None
    for mode in ("starttls_587", "ssl_465"):
        try:
            if mode == "starttls_587":
                with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
                    server.ehlo()
                    server.starttls()
                    server.ehlo()
                    server.login(email_user, email_pass)
                    server.sendmail(email_user, recipients, raw_message)
            else:
                with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
                    server.ehlo()
                    server.login(email_user, email_pass)
                    server.sendmail(email_user, recipients, raw_message)
            logger.info(
                "Sent email digest with %d new job(s) via %s.",
                len(jobs),
                mode,
            )
            return
        except smtplib.SMTPAuthenticationError as exc:
            raise RuntimeError(
                "Gmail SMTP authentication failed. Check GitHub Secrets: "
                "EMAIL_USER must be your full Gmail address, and EMAIL_PASS must be a "
                "16-character Gmail App Password (requires 2-Step Verification enabled; "
                "your regular Gmail password will not work)."
            ) from exc
        except (smtplib.SMTPException, OSError) as exc:
            logger.warning("Gmail SMTP attempt (%s) failed: %s", mode, exc)
            last_exc = exc

    raise RuntimeError(
        "Could not connect/authenticate to Gmail SMTP on port 587 or 465. "
        "Verify EMAIL_USER is a valid Gmail address, EMAIL_PASS is a 16-char Gmail App Password, "
        "and check the sender Gmail account for any blocked sign-in security alert."
    ) from last_exc


def main() -> None:
    seen_list = load_seen_jobs()
    logger.info("Loaded %d seen job IDs/URLs.", len(seen_list))

    board_jobs = scrape_job_boards()
    linkedin_posts = scrape_linkedin_posts()
    all_candidates = board_jobs + linkedin_posts
    logger.info(
        "Total relevant candidates collected: %d (%d job boards, %d LinkedIn posts).",
        len(all_candidates),
        len(board_jobs),
        len(linkedin_posts),
    )

    new_jobs, updated_seen = deduplicate_jobs(all_candidates, seen_list)
    if not new_jobs:
        logger.info("No new openings found. Skipping email and leaving seen_jobs.json unchanged.")
        return

    logger.info("Found %d new opening(s). Sending email digest...", len(new_jobs))
    send_email_digest(new_jobs)
    save_seen_jobs(updated_seen)
    logger.info("Updated seen_jobs.json with %d total entries.", len(updated_seen))


if __name__ == "__main__":
    main()
