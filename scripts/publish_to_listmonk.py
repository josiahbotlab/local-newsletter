#!/usr/bin/env python3
"""Publish the latest newsletter draft to Listmonk as a campaign draft."""

import os
import re
import sys
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

LISTMONK_URL = os.environ.get("LISTMONK_URL", "http://localhost:9000")
LISTMONK_USER = os.environ.get("LISTMONK_USER", "admin")
LISTMONK_PASS = os.environ.get("LISTMONK_PASS")
AUTH = HTTPBasicAuth(LISTMONK_USER, LISTMONK_PASS) if LISTMONK_PASS else None
DRAFTS_DIR = Path.home() / "local-newsletter" / "data" / "drafts"
LIST_ID = int(os.environ.get("LISTMONK_LIST_ID", "3"))  # The 559 list
TEMPLATE_ID = int(os.environ.get("LISTMONK_TEMPLATE_ID", "4"))  # The 559 template
FROM_EMAIL = os.environ.get(
    "LISTMONK_FROM_EMAIL", "newsletter@botlabcollective.com"
)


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


def main():
    if not LISTMONK_PASS:
        print("ERROR: Set LISTMONK_PASS environment variable")
        return 1

    draft = find_latest_draft()
    if not draft:
        print("No drafts found in", DRAFTS_DIR)
        return 1

    print(f"Publishing draft: {draft.name}")
    html_content = draft.read_text()
    subject = extract_subject(html_content)
    print(f"Subject: {subject}")

    payload = {
        "name": subject,
        "subject": subject,
        "lists": [LIST_ID],
        "type": "regular",
        "content_type": "html",
        "body": html_content,
        "template_id": TEMPLATE_ID,
        "tags": ["weekly"],
        "from_email": FROM_EMAIL,
    }

    r = requests.post(f"{LISTMONK_URL}/api/campaigns", auth=AUTH, json=payload)
    if r.status_code != 200:
        print(f"Failed to create campaign: {r.status_code} {r.text}")
        return 1

    data = r.json()["data"]
    campaign_id = data["id"]

    # Save campaign ID for Telegram notifier
    id_file = DRAFTS_DIR / ".last_listmonk_campaign_id"
    id_file.write_text(str(campaign_id))
    print(f"Campaign created: ID {campaign_id}")
    print(f"Campaign URL: {LISTMONK_URL}/campaigns/{campaign_id}")
    print(f"Saved campaign ID to {id_file}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
