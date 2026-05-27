#!/usr/bin/env python3
"""
Beehiiv API Connection Test

Tests the Beehiiv API key and attempts to discover the publication ID.
Run this to verify your configuration before going live.
"""

import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config


def test_api_connection():
    """Test Beehiiv API key and find publications."""
    print("Beehiiv API Connection Test")
    print("=" * 50)

    # Load config
    try:
        config = get_config()
        api_key = config.get('beehiiv', {}).get('api_key', '')
        publication_id = config.get('beehiiv', {}).get('publication_id', '')
        base_url = config.get('beehiiv', {}).get('base_url', 'https://api.beehiiv.com/v2')
    except Exception as e:
        print(f"ERROR: Could not load config: {e}")
        return False

    if not api_key:
        print("ERROR: No API key found in config.yaml (beehiiv.api_key)")
        return False

    print(f"API key: {api_key[:8]}...{api_key[-4:]}")
    print(f"Configured publication ID: {publication_id}")
    print()

    headers = {
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    }

    # Step 1: List all publications to discover IDs
    print("[1] Listing publications...")
    try:
        resp = requests.get(
            f"{base_url}/publications",
            headers=headers,
            timeout=15,
        )

        if resp.status_code == 401:
            print("   FAILED: API key is invalid or expired (401 Unauthorized)")
            print(f"   Response: {resp.text[:200]}")
            return False

        if resp.status_code == 403:
            print("   FAILED: API key lacks permissions (403 Forbidden)")
            print(f"   Response: {resp.text[:200]}")
            return False

        if resp.status_code != 200:
            print(f"   FAILED: Unexpected status {resp.status_code}")
            print(f"   Response: {resp.text[:300]}")
            return False

        data = resp.json()
        publications = data.get('data', [])

        if not publications:
            print("   WARNING: No publications found for this API key")
            print("   Make sure the API key has access to your publication")
            return False

        print(f"   Found {len(publications)} publication(s):\n")

        for pub in publications:
            pub_id = pub.get('id', 'unknown')
            name = pub.get('name', 'Untitled')
            sub_count = pub.get('subscriber_count', 0)
            active_count = pub.get('active_subscriber_count', 0)
            created = pub.get('created_at', '')

            print(f"   Publication: {name}")
            print(f"   ID:          {pub_id}")
            print(f"   Subscribers: {sub_count} total, {active_count} active")
            print(f"   Created:     {created}")
            print()

            # Check if this matches our configured ID
            if publication_id and publication_id == pub_id:
                print("   ^ This matches your configured publication_id")
                print()
            elif publication_id == 'REPLACE_WITH_PUB_ID':
                print(f"   ** Copy this ID to config.yaml: {pub_id}")
                print("   ** Update beehiiv.publication_id in ~/local-newsletter/config.yaml")
                print()

    except requests.exceptions.ConnectionError:
        print("   FAILED: Could not connect to Beehiiv API")
        print("   Check your internet connection")
        return False
    except Exception as e:
        print(f"   FAILED: {e}")
        return False

    # Step 2: Test subscriber listing (if we have a valid publication ID)
    test_pub_id = publication_id
    if test_pub_id == 'REPLACE_WITH_PUB_ID' and publications:
        test_pub_id = publications[0].get('id')

    if test_pub_id and test_pub_id != 'REPLACE_WITH_PUB_ID':
        print(f"[2] Testing subscriber list for publication {test_pub_id[:12]}...")
        try:
            resp = requests.get(
                f"{base_url}/publications/{test_pub_id}/subscriptions",
                headers=headers,
                params={'limit': 5},
                timeout=15,
            )

            if resp.status_code == 200:
                data = resp.json()
                subs = data.get('data', [])
                total = data.get('total_results', len(subs))
                print(f"   OK: {total} total subscribers")

                if subs:
                    print(f"   Sample (first {len(subs)}):")
                    for s in subs:
                        email = s.get('email', 'unknown')
                        status = s.get('status', 'unknown')
                        # Mask email for privacy
                        parts = email.split('@')
                        masked = f"{parts[0][:2]}***@{parts[1]}" if len(parts) == 2 else email
                        print(f"     - {masked} ({status})")
                print()
            else:
                print(f"   FAILED: {resp.status_code} - {resp.text[:200]}")
                print()
        except Exception as e:
            print(f"   FAILED: {e}")
            print()

        # Step 3: Test post listing
        print(f"[3] Testing post list for publication {test_pub_id[:12]}...")
        try:
            resp = requests.get(
                f"{base_url}/publications/{test_pub_id}/posts",
                headers=headers,
                params={'limit': 3},
                timeout=15,
            )

            if resp.status_code == 200:
                data = resp.json()
                posts = data.get('data', [])
                print(f"   OK: Found {len(posts)} recent post(s)")

                for p in posts:
                    title = p.get('title', 'Untitled')
                    status = p.get('status', 'unknown')
                    print(f"     - [{status}] {title[:50]}")
                print()
            else:
                print(f"   FAILED: {resp.status_code} - {resp.text[:200]}")
                print()
        except Exception as e:
            print(f"   FAILED: {e}")
            print()

    print("=" * 50)
    print("CONNECTION TEST COMPLETE")

    if test_pub_id == 'REPLACE_WITH_PUB_ID' or not test_pub_id:
        print("\nACTION REQUIRED: Update beehiiv.publication_id in config.yaml")
        if publications:
            print(f"  Suggested ID: {publications[0].get('id')}")
    else:
        print("\nBeehiiv API is working. You're good to go.")

    return True


if __name__ == "__main__":
    test_api_connection()
