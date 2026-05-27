#!/usr/bin/env python3
"""
Prepare Newsletter for Beehiiv

Finds the latest newsletter draft, copies the Beehiiv-formatted text to clipboard,
opens Beehiiv, and displays the subject line for easy pasting.
"""

import json
import os
import subprocess
import sys
import webbrowser
from pathlib import Path


def get_latest_draft():
    """Find the most recent Beehiiv text draft file."""
    drafts_dir = Path.home() / 'local-newsletter' / 'data' / 'drafts'

    if not drafts_dir.exists():
        print("Error: Drafts directory not found")
        sys.exit(1)

    # Get all Beehiiv text files sorted by modification time (newest first)
    beehiiv_files = sorted(
        drafts_dir.glob('newsletter_*_beehiiv.txt'),
        key=lambda f: f.stat().st_mtime,
        reverse=True
    )

    if not beehiiv_files:
        # Fall back to HTML if no beehiiv.txt exists
        print("Warning: No Beehiiv text file found, looking for HTML...")
        html_files = sorted(
            drafts_dir.glob('newsletter_*.html'),
            key=lambda f: f.stat().st_mtime,
            reverse=True
        )
        if html_files:
            return html_files[0]
        print("Error: No newsletter drafts found")
        sys.exit(1)

    return beehiiv_files[0]


def get_json_path(draft_path: Path) -> Path:
    """Get the matching JSON metadata file path."""
    # Remove _beehiiv suffix if present to find the base timestamp
    name = draft_path.stem
    if name.endswith('_beehiiv'):
        name = name[:-8]  # Remove '_beehiiv'
    return draft_path.parent / f"{name}.json"


def get_subject_from_json(draft_path: Path) -> str:
    """Get subject line from matching JSON metadata file."""
    json_path = get_json_path(draft_path)

    if not json_path.exists():
        return "Subject not found - check JSON file"

    try:
        with open(json_path, 'r') as f:
            data = json.load(f)
            return data.get('subject', 'Subject not found')
    except Exception as e:
        return f"Error reading subject: {e}"


def copy_to_clipboard(text: str):
    """Copy text to clipboard using pbcopy."""
    process = subprocess.Popen(
        ['pbcopy'],
        stdin=subprocess.PIPE,
        env={**os.environ, 'LANG': 'en_US.UTF-8'}
    )
    process.communicate(text.encode('utf-8'))


def main():
    print("=" * 60)
    print("The 559 Newsletter - Beehiiv Prep")
    print("=" * 60)
    print()

    # Find latest draft
    draft_path = get_latest_draft()
    print(f"Latest draft: {draft_path.name}")
    print()

    # Get subject line
    subject = get_subject_from_json(draft_path)
    print(f"Subject line: {subject}")
    print()

    # Read content
    with open(draft_path, 'r') as f:
        content = f.read()

    # Show preview
    preview_lines = content.split('\n')[:15]
    print("Preview:")
    print("-" * 40)
    for line in preview_lines:
        print(line)
    print("...")
    print("-" * 40)
    print()

    # Copy to clipboard
    copy_to_clipboard(content)
    print("Text copied to clipboard!")
    print()

    # Open Beehiiv
    print("Opening Beehiiv...")
    webbrowser.open('https://app.beehiiv.com')
    print()

    # Print instructions
    print("=" * 60)
    print("NEXT STEPS:")
    print("=" * 60)
    print()
    print("1. In Beehiiv, click 'Create' > 'New Post'")
    print()
    print("2. Enter the subject line:")
    print(f"   {subject}")
    print()
    print("3. Click in the editor body")
    print()
    print("4. Press Cmd+V to paste the formatted text")
    print()
    print("5. Bold the event names and section headers")
    print()
    print("6. Convert URLs to hyperlinks (select text, Cmd+K)")
    print()
    print("7. Preview and send!")
    print()
    print("=" * 60)
    print()
    print(f"Full file: {draft_path}")


if __name__ == '__main__':
    main()
