#!/usr/bin/env python3
"""Send latest newsletter draft to Telegram for review."""

import os
import re
import sys
from pathlib import Path

import requests

BOT_TOKEN = os.environ.get("THE559_TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("THE559_TELEGRAM_CHAT_ID")
DRAFTS_DIR = Path.home() / "local-newsletter" / "data" / "drafts"


def extract_subject(html: str) -> str:
    match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip()
    return "The 559 Newsletter"


def main():
    if not BOT_TOKEN or not CHAT_ID:
        print("ERROR: Set THE559_TELEGRAM_BOT_TOKEN and THE559_TELEGRAM_CHAT_ID")
        return 1

    # Find most recent draft
    html_files = sorted(DRAFTS_DIR.glob("newsletter_*.html"))
    if not html_files:
        print("No drafts found")
        return 1

    latest = html_files[-1]
    print(f"Sending draft: {latest.name}")

    html_content = latest.read_text()
    subject = extract_subject(html_content)

    id_file = DRAFTS_DIR / ".last_listmonk_campaign_id"
    if not id_file.exists():
        print("ERROR: No campaign ID found. Run publish_to_listmonk.py first.")
        return 1
    campaign_id = id_file.read_text().strip()

    msg = (
        f"🗞️ New 559 Draft Ready\n\n"
        f"Subject: {subject}\n"
        f"Campaign ID: {campaign_id}\n\n"
        f"Reply 'send' to publish to all subscribers\n"
        f"Reply 'preview' for the preview link"
    )

    # Send message
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    resp = requests.post(url, json={
        "chat_id": CHAT_ID,
        "text": msg,
    })

    if resp.status_code != 200:
        print(f"Message failed: {resp.text}")

    # Send HTML file
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendDocument"
    with open(latest, "rb") as f:
        resp = requests.post(url, data={"chat_id": CHAT_ID}, files={"document": f})

    if resp.status_code == 200:
        print("Draft sent to Telegram!")
    else:
        print(f"File send failed: {resp.text}")

    return 0

if __name__ == "__main__":
    sys.exit(main())
