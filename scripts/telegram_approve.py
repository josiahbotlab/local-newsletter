#!/usr/bin/env python3
"""Long-polling Telegram listener for The 559 campaign approval."""

import os
import sys
import time
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

BOT_TOKEN = os.environ.get("THE559_TELEGRAM_BOT_TOKEN")
CHAT_ID = os.environ.get("THE559_TELEGRAM_CHAT_ID")
DRAFTS_DIR = Path.home() / "local-newsletter" / "data" / "drafts"
ID_FILE = DRAFTS_DIR / ".last_listmonk_campaign_id"

LISTMONK_URL = os.environ.get("LISTMONK_URL", "http://localhost:9000")
PREVIEW_URL = os.environ.get("LISTMONK_PREVIEW_URL", LISTMONK_URL)
LISTMONK_USER = os.environ.get("LISTMONK_USER", "admin")
LISTMONK_PASS = os.environ.get("LISTMONK_PASS")
LISTMONK_AUTH = (
    HTTPBasicAuth(LISTMONK_USER, LISTMONK_PASS) if LISTMONK_PASS else None
)

API = f"https://api.telegram.org/bot{BOT_TOKEN}" if BOT_TOKEN else None


def send_reply(chat_id: int, text: str) -> None:
    try:
        requests.post(
            f"{API}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10,
        )
    except requests.RequestException as e:
        print(f"Reply failed: {e}", file=sys.stderr)


def read_campaign_id() -> str | None:
    if not ID_FILE.exists():
        return None
    cid = ID_FILE.read_text().strip()
    return cid or None


def handle_send(chat_id: int) -> None:
    cid = read_campaign_id()
    if not cid:
        send_reply(chat_id, "\u274C No campaign ID found. Publish a draft first.")
        return
    try:
        r = requests.put(
            f"{LISTMONK_URL}/api/campaigns/{cid}/status",
            auth=LISTMONK_AUTH,
            json={"status": "running"},
            timeout=15,
        )
        if r.status_code == 200:
            send_reply(chat_id, f"\u2705 Campaign {cid} is sending to subscribers!")
        else:
            send_reply(
                chat_id,
                f"\u274C Failed to start campaign: {r.status_code} {r.text}",
            )
    except requests.RequestException as e:
        send_reply(chat_id, f"\u274C Failed to start campaign: {e}")


def handle_preview(chat_id: int) -> None:
    cid = read_campaign_id()
    if not cid:
        send_reply(chat_id, "\u274C No campaign ID found. Publish a draft first.")
        return
    send_reply(chat_id, f"{PREVIEW_URL}/admin/campaigns/{cid}")


def process_update(update: dict) -> None:
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    if str(chat_id) != str(CHAT_ID):
        print(f"Ignoring message from unauthorized chat {chat_id}", file=sys.stderr)
        return
    text = (msg.get("text") or "").strip().lower()
    if text in ("send", "/send"):
        handle_send(chat_id)
    elif text in ("preview", "/preview"):
        handle_preview(chat_id)


def main() -> int:
    if not BOT_TOKEN or not CHAT_ID:
        print("ERROR: Set THE559_TELEGRAM_BOT_TOKEN and THE559_TELEGRAM_CHAT_ID")
        return 1
    if not LISTMONK_PASS:
        print("ERROR: Set LISTMONK_PASS environment variable")
        return 1

    print(f"Listening for messages from chat {CHAT_ID}...")
    last_update_id = 0
    while True:
        try:
            r = requests.get(
                f"{API}/getUpdates",
                params={"offset": last_update_id + 1, "timeout": 60},
                timeout=70,
            )
            if r.status_code != 200:
                print(f"getUpdates failed: {r.status_code} {r.text}", file=sys.stderr)
                time.sleep(5)
                continue
            for update in r.json().get("result", []):
                last_update_id = max(last_update_id, update["update_id"])
                process_update(update)
        except requests.RequestException as e:
            print(f"Polling error: {e}", file=sys.stderr)
            time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
