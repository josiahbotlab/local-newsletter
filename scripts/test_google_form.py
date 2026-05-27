#!/usr/bin/env python3
"""
Google Form Connection Test

Tests the connection to a Google Sheet linked to a subscriber survey form.
Verifies credentials, permissions, and column structure.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


def test_connection(sheet_id: str, credentials_path: str | None = None):
    """
    Test connection to Google Sheet.

    Args:
        sheet_id: Google Spreadsheet ID
        credentials_path: Path to service account JSON key
    """
    print("Google Form Connection Test")
    print("=" * 50)

    # Step 1: Check dependencies
    print("\n[1] Checking dependencies...")
    try:
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build
        print("   OK: google-api-python-client and google-auth installed")
    except ImportError:
        print("   FAILED: Missing dependencies")
        print("   Run: pip install google-api-python-client google-auth")
        return False

    # Step 2: Find credentials file
    print("\n[2] Checking credentials...")
    if credentials_path:
        cred_path = Path(credentials_path).expanduser()
    else:
        # Try config first
        try:
            from utils.config import get_config
            config = get_config()
            cred_path = Path(
                config.get('google_forms', {}).get(
                    'credentials_path',
                    '~/local-newsletter/credentials/service_account.json'
                )
            ).expanduser()
        except Exception:
            cred_path = Path.home() / 'local-newsletter' / 'credentials' / 'service_account.json'

    if not cred_path.exists():
        print(f"   FAILED: Credentials file not found at {cred_path}")
        print()
        print("   To fix:")
        print("   1. Go to console.cloud.google.com")
        print("   2. APIs & Services > Credentials")
        print("   3. Click your service account")
        print("   4. Keys tab > Add Key > Create new key > JSON")
        print(f"   5. Save the file to: {cred_path}")
        return False

    print(f"   OK: Found credentials at {cred_path}")

    # Parse the service account email for display
    try:
        with open(cred_path) as f:
            cred_data = json.load(f)
        sa_email = cred_data.get('client_email', 'unknown')
        project = cred_data.get('project_id', 'unknown')
        print(f"   Service account: {sa_email}")
        print(f"   Project: {project}")
    except Exception as e:
        print(f"   WARNING: Could not parse credentials file: {e}")
        sa_email = 'unknown'

    # Step 3: Authenticate
    print("\n[3] Authenticating...")
    try:
        scopes = ['https://www.googleapis.com/auth/spreadsheets.readonly']
        creds = Credentials.from_service_account_file(str(cred_path), scopes=scopes)
        service = build('sheets', 'v4', credentials=creds)
        print("   OK: Authenticated with Google Sheets API")
    except Exception as e:
        print(f"   FAILED: Authentication error: {e}")
        return False

    # Step 4: Read spreadsheet
    print(f"\n[4] Reading spreadsheet {sheet_id[:20]}...")
    try:
        sheet = service.spreadsheets()
        result = sheet.values().get(
            spreadsheetId=sheet_id,
            range="'Form Responses 1'!A1:J2",
        ).execute()

        rows = result.get('values', [])

        if not rows:
            print("   WARNING: Spreadsheet is empty (no header row)")
            print("   Make sure the Google Form is linked to this sheet")
            print("   and submit at least one test response")
            return True  # Connection works, just no data

        # Show header row
        headers = rows[0]
        print(f"   OK: Connected successfully")
        print(f"   Found {len(headers)} columns:")
        for i, header in enumerate(headers):
            print(f"     [{i}] {header}")

        # Show expected mapping
        expected_order = [
            'Timestamp', 'Email', 'Area', 'Own/Rent',
            'Years in Home', 'Income', 'Planning Improvements',
            'Improvement Types', 'Business Owner', 'Service Discovery'
        ]

        print(f"\n   Expected column order:")
        for i, name in enumerate(expected_order):
            match = "  " if i >= len(headers) else ("OK" if any(
                keyword in headers[i].lower()
                for keyword in name.lower().split('/')[:1]
            ) else "??")
            actual = headers[i] if i < len(headers) else "(missing)"
            print(f"     [{i}] {match} Expected: {name:25s} Actual: {actual}")

        # Show sample data if available
        if len(rows) > 1:
            print(f"\n   Sample response (first row):")
            for i, val in enumerate(rows[1]):
                header = headers[i] if i < len(headers) else f"col_{i}"
                # Mask email for privacy
                if 'email' in header.lower() and '@' in val:
                    parts = val.split('@')
                    val = f"{parts[0][:2]}***@{parts[1]}"
                print(f"     {header}: {val}")

            total_result = sheet.values().get(
                spreadsheetId=sheet_id,
                range="'Form Responses 1'!A:A",
            ).execute()
            total_rows = len(total_result.get('values', [])) - 1
            print(f"\n   Total responses: {total_rows}")
        else:
            print("\n   No responses yet -- submit a test response via your Google Form")

    except Exception as e:
        error_str = str(e)
        if '403' in error_str:
            print(f"   FAILED: Permission denied (403)")
            print()
            print("   The service account doesn't have access to this spreadsheet.")
            print("   To fix:")
            print("   1. Open the Google Sheet in your browser")
            print("   2. Click Share (top right)")
            print(f"   3. Add: {sa_email}")
            print("   4. Set permission to Viewer")
            print("   5. Click Share")
        elif '404' in error_str:
            print(f"   FAILED: Spreadsheet not found (404)")
            print()
            print("   Double-check the spreadsheet ID.")
            print("   It's the long string in the Google Sheet URL:")
            print("   https://docs.google.com/spreadsheets/d/SPREADSHEET_ID/edit")
        else:
            print(f"   FAILED: {e}")
        return False

    # Step 5: Check config
    print(f"\n[5] Config check...")
    try:
        from utils.config import get_config
        config = get_config()
        configured_id = config.get('google_forms', {}).get('spreadsheet_id', '')

        if configured_id == sheet_id:
            print("   OK: Spreadsheet ID matches config.yaml")
        elif not configured_id:
            print("   ACTION: Add spreadsheet ID to config.yaml:")
            print(f"     google_forms:")
            print(f"       spreadsheet_id: \"{sheet_id}\"")
        else:
            print(f"   WARNING: config.yaml has a different spreadsheet ID")
            print(f"     Config:    {configured_id}")
            print(f"     Provided:  {sheet_id}")
    except Exception:
        print("   SKIPPED: Could not read config")

    print()
    print("=" * 50)
    print("CONNECTION TEST COMPLETE")
    print()
    print("Next steps:")
    print("1. Submit a test response through your Google Form")
    print("2. Run: python integrations/google_forms.py")
    print("3. Check: sqlite3 data/newsletter.db \"SELECT * FROM hot_leads;\"")

    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Test Google Form/Sheet connection")
    parser.add_argument(
        '--sheet-id',
        required=True,
        help='Google Spreadsheet ID (from the URL)'
    )
    parser.add_argument(
        '--credentials',
        default=None,
        help='Path to service account JSON key (default: ~/local-newsletter/credentials/service_account.json)'
    )

    args = parser.parse_args()
    success = test_connection(args.sheet_id, args.credentials)
    sys.exit(0 if success else 1)
