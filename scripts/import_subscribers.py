#!/usr/bin/env python3
"""Import subscribers from a Beehiiv CSV export into Listmonk."""

import csv
import os
import sys
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth

LISTMONK_URL = os.environ.get("LISTMONK_URL", "http://localhost:9000")
LISTMONK_USER = os.environ.get("LISTMONK_USER", "admin")
LISTMONK_PASS = os.environ.get("LISTMONK_PASS")
AUTH = HTTPBasicAuth(LISTMONK_USER, LISTMONK_PASS) if LISTMONK_PASS else None
LIST_ID = int(os.environ.get("LISTMONK_LIST_ID", "3"))  # The 559 list


def get_list_id():
    """Verify the list exists and return its ID."""
    r = requests.get(f"{LISTMONK_URL}/api/lists", auth=AUTH)
    r.raise_for_status()
    for lst in r.json()["data"]["results"]:
        if lst["name"] == "The 559":
            return lst["id"]
    return LIST_ID


def import_subscriber(email, name, list_id):
    """Import a single subscriber. Returns 'imported', 'skipped', or 'failed'."""
    payload = {
        "email": email,
        "name": name or "",
        "status": "enabled",
        "lists": [list_id],
    }
    r = requests.post(f"{LISTMONK_URL}/api/subscribers", auth=AUTH, json=payload)
    if r.status_code == 200:
        return "imported"
    body = r.json()
    msg = body.get("message", "")
    if "already exists" in msg.lower() or "duplicate" in msg.lower():
        return "skipped"
    return "failed"


def main():
    if not LISTMONK_PASS:
        print("ERROR: Set LISTMONK_PASS environment variable")
        return 1

    if len(sys.argv) < 2:
        print("Usage: python3 import_subscribers.py /path/to/beehiiv_export.csv")
        return 1

    csv_path = Path(sys.argv[1])
    if not csv_path.exists():
        print(f"File not found: {csv_path}")
        return 1

    list_id = get_list_id()
    print(f"Importing to list ID {list_id} (The 559)")

    imported = skipped = failed = 0

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)

        email_col = None
        name_col = None
        for fn in reader.fieldnames:
            fl = fn.lower().strip()
            if fl in ("email", "email_address", "email address"):
                email_col = fn
            elif fl in ("name", "full_name", "full name", "first_name", "first name"):
                name_col = fn

        if not email_col:
            print(f"Could not find email column. Columns: {reader.fieldnames}")
            return 1

        print(f"Email column: '{email_col}', Name column: '{name_col or 'N/A'}'")

        for row in reader:
            email = row.get(email_col, "").strip()
            name = row.get(name_col, "").strip() if name_col else ""

            if not email:
                continue

            result = import_subscriber(email, name, list_id)
            if result == "imported":
                imported += 1
            elif result == "skipped":
                skipped += 1
                print(f"  Skipped (duplicate): {email}")
            else:
                failed += 1
                print(f"  Failed: {email}")

            total = imported + skipped + failed
            if total % 50 == 0:
                print(f"  Progress: {total} processed...")

    print(f"\nDone! Imported: {imported}, Skipped: {skipped}, Failed: {failed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
