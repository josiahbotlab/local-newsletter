#!/usr/bin/env python3
"""Publish the latest newsletter draft to Beehiiv as a draft post."""

import os
import re
import sys
from pathlib import Path

import requests

BEEHIIV_API_KEY = os.environ.get("BEEHIIV_API_KEY")
BEEHIIV_PUB_ID = os.environ.get("BEEHIIV_PUB_ID")
DRAFTS_DIR = Path.home() / "local-newsletter" / "data" / "drafts"
API_BASE = "https://api.beehiiv.com/v2"


def extract_subject(html: str) -> str:
    """Extract the subject line from the <title> tag in the HTML."""
    match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip()
    return "The 559 Newsletter"


def find_latest_draft() -> Path | None:
    """Find the most recent HTML draft file."""
    html_files = sorted(DRAFTS_DIR.glob("newsletter_*.html"))
    if not html_files:
        return None
    return html_files[-1]


def publish_draft(html_path: Path) -> str | None:
    """Publish HTML draft to Beehiiv as a draft post. Returns post ID on success."""
    html_content = html_path.read_text()
    subject = extract_subject(html_content)

    url = f"{API_BASE}/publications/{BEEHIIV_PUB_ID}/posts"
    headers = {
        "Authorization": f"Bearer {BEEHIIV_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "title": subject,
        "subtitle": subject,
        "status": "draft",
        "content_tags": ["The 559"],
        "web_content": html_content,
    }

    resp = requests.post(url, json=payload, headers=headers, timeout=30)

    if resp.status_code in (200, 201):
        data = resp.json().get("data", {})
        post_id = data.get("id", "unknown")
        web_url = data.get("web_url", "")
        print(f"Draft created in Beehiiv!")
        print(f"  Post ID: {post_id}")
        if web_url:
            print(f"  Web URL: {web_url}")
        print(f"  Edit:    https://app.beehiiv.com/posts/{post_id}/edit")
        return post_id
    else:
        print(f"ERROR: Beehiiv API returned {resp.status_code}")
        print(f"  Response: {resp.text}")
        return None


def main() -> int:
    if not BEEHIIV_API_KEY or not BEEHIIV_PUB_ID:
        print("ERROR: Set BEEHIIV_API_KEY and BEEHIIV_PUB_ID environment variables")
        return 1

    latest = find_latest_draft()
    if not latest:
        print("No drafts found in data/drafts/")
        return 1

    print(f"Publishing draft: {latest.name}")
    post_id = publish_draft(latest)

    if post_id:
        # Write post ID to a temp file so downstream scripts can read it
        id_file = DRAFTS_DIR / ".last_beehiiv_post_id"
        id_file.write_text(post_id)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
