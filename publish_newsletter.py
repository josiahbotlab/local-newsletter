#!/usr/bin/env python3
"""
Newsletter Publisher

Publishes generated newsletters to Beehiiv.
Supports drafts, scheduling, and immediate sends.

Usage:
    python publish_newsletter.py --latest              # Upload latest draft to Beehiiv
    python publish_newsletter.py --latest --preview    # Upload and open preview
    python publish_newsletter.py --latest --send       # Upload and send immediately
    python publish_newsletter.py --id 5 --send         # Send newsletter ID 5
    python publish_newsletter.py --beehiiv-id xxx      # Work with existing Beehiiv post
"""

import argparse
import json
import sys
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from api.beehiiv_client import BeehiivClient
from utils.database import DatabaseManager
from utils.logging_setup import setup_logging


class NewsletterPublisher:
    """Publishes newsletters to Beehiiv."""

    def __init__(self):
        log_file = Path.home() / 'local-newsletter' / 'logs' / 'publisher.log'
        log_file.parent.mkdir(parents=True, exist_ok=True)

        self.logger = setup_logging(
            name='newsletter_publisher',
            log_file=log_file
        )
        self.db = DatabaseManager()

        try:
            self.beehiiv = BeehiivClient()
            self.beehiiv_available = True
        except ValueError as e:
            self.logger.warning(f"Beehiiv not configured: {e}")
            self.beehiiv_available = False
            self.beehiiv = None

    def get_latest_newsletter(self) -> dict | None:
        """Get the most recently generated newsletter from the database."""
        with self.db.connection() as conn:
            conn.row_factory = self._dict_factory
            cursor = conn.execute("""
                SELECT id, subject, preview_text, html_content, beehiiv_post_id,
                       status, created_at, json_metadata
                FROM newsletters
                ORDER BY created_at DESC
                LIMIT 1
            """)
            row = cursor.fetchone()
            return row if row else None

    def get_newsletter_by_id(self, newsletter_id: int) -> dict | None:
        """Get a specific newsletter by ID."""
        with self.db.connection() as conn:
            conn.row_factory = self._dict_factory
            cursor = conn.execute("""
                SELECT id, subject, preview_text, html_content, beehiiv_post_id,
                       status, created_at, json_metadata
                FROM newsletters
                WHERE id = ?
            """, (newsletter_id,))
            row = cursor.fetchone()
            return row if row else None

    @staticmethod
    def _dict_factory(cursor, row):
        """Convert row to dictionary."""
        return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}

    def upload_to_beehiiv(
        self,
        newsletter: dict,
        send_immediately: bool = False
    ) -> dict:
        """
        Upload a newsletter to Beehiiv as a draft.

        Args:
            newsletter: Newsletter data from database
            send_immediately: If True, publish immediately after upload

        Returns:
            Result dictionary with post_id and status
        """
        if not self.beehiiv_available:
            return {
                'success': False,
                'error': 'Beehiiv not configured. Add API key and publication ID to config.'
            }

        newsletter_id = newsletter['id']
        subject = newsletter['subject']
        html_content = newsletter['html_content']
        preview_text = newsletter.get('preview_text')

        self.logger.info(f"Uploading newsletter {newsletter_id} to Beehiiv: {subject}")

        try:
            # Upload as draft
            result = self.beehiiv.upload_draft(
                title=subject,
                html_content=html_content,
                preview_text=preview_text,
                tags=['automated', 'the559']
            )

            post_id = result.get('post_id')
            web_url = result.get('web_url')
            preview_url = result.get('preview_url')

            # Update database with Beehiiv post ID
            with self.db.connection() as conn:
                conn.execute("""
                    UPDATE newsletters
                    SET beehiiv_post_id = ?, status = ?
                    WHERE id = ?
                """, (post_id, 'draft', newsletter_id))
                conn.commit()

            self.logger.info(f"Uploaded to Beehiiv: {post_id}")

            # Send immediately if requested
            if send_immediately:
                self.logger.info(f"Publishing post {post_id} immediately")
                self.beehiiv.publish_post(post_id)

                with self.db.connection() as conn:
                    conn.execute("""
                        UPDATE newsletters
                        SET status = 'sent', sent_at = ?
                        WHERE id = ?
                    """, (datetime.now().isoformat(), newsletter_id))
                    conn.commit()

                return {
                    'success': True,
                    'action': 'sent',
                    'newsletter_id': newsletter_id,
                    'beehiiv_post_id': post_id,
                    'message': f"Newsletter sent to subscribers!"
                }

            return {
                'success': True,
                'action': 'draft',
                'newsletter_id': newsletter_id,
                'beehiiv_post_id': post_id,
                'web_url': web_url,
                'preview_url': preview_url,
                'message': f"Draft uploaded to Beehiiv"
            }

        except Exception as e:
            self.logger.error(f"Failed to upload to Beehiiv: {e}")
            return {
                'success': False,
                'error': str(e)
            }

    def schedule_newsletter(
        self,
        newsletter_id: int,
        scheduled_time: datetime
    ) -> dict:
        """
        Schedule a newsletter for future delivery.

        Args:
            newsletter_id: Local newsletter ID
            scheduled_time: When to send

        Returns:
            Result dictionary
        """
        newsletter = self.get_newsletter_by_id(newsletter_id)
        if not newsletter:
            return {'success': False, 'error': f'Newsletter {newsletter_id} not found'}

        beehiiv_post_id = newsletter.get('beehiiv_post_id')

        if not beehiiv_post_id:
            # Upload first
            result = self.upload_to_beehiiv(newsletter)
            if not result['success']:
                return result
            beehiiv_post_id = result['beehiiv_post_id']

        try:
            self.beehiiv.schedule_post(beehiiv_post_id, scheduled_time)

            with self.db.connection() as conn:
                conn.execute("""
                    UPDATE newsletters
                    SET status = 'scheduled', scheduled_at = ?
                    WHERE id = ?
                """, (scheduled_time.isoformat(), newsletter_id))
                conn.commit()

            return {
                'success': True,
                'action': 'scheduled',
                'newsletter_id': newsletter_id,
                'beehiiv_post_id': beehiiv_post_id,
                'scheduled_for': scheduled_time.isoformat(),
                'message': f"Newsletter scheduled for {scheduled_time.strftime('%B %d, %Y at %I:%M %p')}"
            }

        except Exception as e:
            self.logger.error(f"Failed to schedule: {e}")
            return {'success': False, 'error': str(e)}

    def send_existing_post(self, beehiiv_post_id: str) -> dict:
        """
        Send an existing Beehiiv post that's already a draft.

        Args:
            beehiiv_post_id: Beehiiv post ID

        Returns:
            Result dictionary
        """
        if not self.beehiiv_available:
            return {'success': False, 'error': 'Beehiiv not configured'}

        try:
            self.beehiiv.publish_post(beehiiv_post_id)
            self.logger.info(f"Published Beehiiv post: {beehiiv_post_id}")

            return {
                'success': True,
                'action': 'sent',
                'beehiiv_post_id': beehiiv_post_id,
                'message': 'Newsletter sent to subscribers!'
            }

        except Exception as e:
            self.logger.error(f"Failed to publish: {e}")
            return {'success': False, 'error': str(e)}

    def list_newsletters(self, limit: int = 10) -> list[dict]:
        """List recent newsletters from database."""
        with self.db.connection() as conn:
            conn.row_factory = self._dict_factory
            cursor = conn.execute("""
                SELECT id, subject, status, beehiiv_post_id, created_at, sent_at
                FROM newsletters
                ORDER BY created_at DESC
                LIMIT ?
            """, (limit,))
            return cursor.fetchall()

    def list_beehiiv_drafts(self) -> list[dict]:
        """List drafts in Beehiiv."""
        if not self.beehiiv_available:
            return []

        try:
            return self.beehiiv.get_all_drafts()
        except Exception:
            return []

    def get_preview_url(self, newsletter_id: int) -> str | None:
        """Get the preview URL for a newsletter."""
        newsletter = self.get_newsletter_by_id(newsletter_id)
        if not newsletter:
            return None

        beehiiv_post_id = newsletter.get('beehiiv_post_id')
        if beehiiv_post_id and self.beehiiv_available:
            try:
                post = self.beehiiv.get_post(beehiiv_post_id)
                return post.get('data', {}).get('preview_url')
            except Exception:
                pass

        # Fall back to local draft file
        try:
            metadata = json.loads(newsletter.get('json_metadata', '{}'))
            generated_at = metadata.get('generated_at', '')
            if generated_at:
                # Try to find the draft file
                timestamp = datetime.fromisoformat(generated_at).strftime('%Y%m%d')
                drafts_dir = Path.home() / 'local-newsletter' / 'data' / 'drafts'
                for file in drafts_dir.glob(f'newsletter_{timestamp}*.html'):
                    return f"file://{file}"
        except Exception:
            pass

        return None


def main():
    parser = argparse.ArgumentParser(
        description="Publish The 559 newsletter to Beehiiv",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --latest                    Upload latest newsletter as draft
  %(prog)s --latest --preview          Upload and open preview in browser
  %(prog)s --latest --send             Upload and send immediately
  %(prog)s --id 5 --send               Send newsletter ID 5
  %(prog)s --list                      List recent newsletters
  %(prog)s --beehiiv-id abc123 --send  Send existing Beehiiv draft
        """
    )

    # Source selection
    source_group = parser.add_mutually_exclusive_group()
    source_group.add_argument(
        '--latest',
        action='store_true',
        help='Use the most recently generated newsletter'
    )
    source_group.add_argument(
        '--id',
        type=int,
        metavar='ID',
        help='Use a specific newsletter by ID'
    )
    source_group.add_argument(
        '--beehiiv-id',
        metavar='POST_ID',
        help='Work with an existing Beehiiv post'
    )
    source_group.add_argument(
        '--list',
        action='store_true',
        help='List recent newsletters'
    )

    # Actions
    parser.add_argument(
        '--send',
        action='store_true',
        help='Send the newsletter immediately'
    )
    parser.add_argument(
        '--preview',
        action='store_true',
        help='Open the newsletter preview in browser'
    )
    parser.add_argument(
        '--schedule',
        metavar='TIME',
        help='Schedule for specific time (e.g., "tomorrow 9am", "2024-01-15 09:00")'
    )

    args = parser.parse_args()

    publisher = NewsletterPublisher()

    # Handle --list
    if args.list:
        print("\nRecent Newsletters:")
        print("-" * 80)
        newsletters = publisher.list_newsletters()

        if not newsletters:
            print("No newsletters found.")
            return

        for nl in newsletters:
            status_icon = {
                'draft': '📝',
                'scheduled': '⏰',
                'sent': '✅',
                'archived': '📦'
            }.get(nl['status'], '❓')

            beehiiv_info = f" [Beehiiv: {nl['beehiiv_post_id'][:8]}...]" if nl['beehiiv_post_id'] else ""
            print(f"{status_icon} #{nl['id']}: {nl['subject'][:50]}")
            print(f"   Status: {nl['status']}{beehiiv_info}")
            print(f"   Created: {nl['created_at']}")
            if nl['sent_at']:
                print(f"   Sent: {nl['sent_at']}")
            print()
        return

    # Get the newsletter
    newsletter = None

    if args.latest:
        newsletter = publisher.get_latest_newsletter()
        if not newsletter:
            print("ERROR: No newsletters found. Generate one first:")
            print("  python generators/newsletter.py")
            return 1

    elif args.id:
        newsletter = publisher.get_newsletter_by_id(args.id)
        if not newsletter:
            print(f"ERROR: Newsletter ID {args.id} not found")
            return 1

    elif args.beehiiv_id:
        # Working with existing Beehiiv post
        if args.send:
            result = publisher.send_existing_post(args.beehiiv_id)
            if result['success']:
                print(f"✅ {result['message']}")
            else:
                print(f"❌ Error: {result['error']}")
                return 1
        else:
            print("Specify --send to publish the Beehiiv draft")
        return

    else:
        parser.print_help()
        return

    # Display newsletter info
    print(f"\n📰 Newsletter #{newsletter['id']}")
    print(f"   Subject: {newsletter['subject']}")
    print(f"   Status: {newsletter['status']}")
    print(f"   Created: {newsletter['created_at']}")
    if newsletter.get('beehiiv_post_id'):
        print(f"   Beehiiv: {newsletter['beehiiv_post_id']}")
    print()

    # Handle actions
    if args.schedule:
        # Parse schedule time
        from dateutil import parser as date_parser
        try:
            scheduled_time = date_parser.parse(args.schedule)
            if scheduled_time <= datetime.now():
                print("ERROR: Scheduled time must be in the future")
                return 1

            result = publisher.schedule_newsletter(newsletter['id'], scheduled_time)

        except Exception as e:
            print(f"ERROR: Could not parse time '{args.schedule}': {e}")
            return 1

    elif args.send:
        # Send immediately
        if newsletter.get('beehiiv_post_id'):
            # Already uploaded, just send
            result = publisher.send_existing_post(newsletter['beehiiv_post_id'])
        else:
            # Upload and send
            result = publisher.upload_to_beehiiv(newsletter, send_immediately=True)

    else:
        # Upload as draft
        if newsletter.get('beehiiv_post_id'):
            print("ℹ️  Newsletter already uploaded to Beehiiv")
            result = {
                'success': True,
                'action': 'existing',
                'beehiiv_post_id': newsletter['beehiiv_post_id']
            }
        else:
            result = publisher.upload_to_beehiiv(newsletter, send_immediately=False)

    # Display result
    if result['success']:
        action_emoji = {
            'draft': '📝',
            'sent': '✅',
            'scheduled': '⏰',
            'existing': 'ℹ️'
        }.get(result.get('action'), '✓')

        print(f"{action_emoji} {result.get('message', 'Success!')}")

        if result.get('web_url'):
            print(f"   Web URL: {result['web_url']}")
        if result.get('preview_url'):
            print(f"   Preview: {result['preview_url']}")
        if result.get('scheduled_for'):
            print(f"   Scheduled: {result['scheduled_for']}")

        # Open preview if requested
        if args.preview:
            preview_url = publisher.get_preview_url(newsletter['id'])
            if preview_url:
                print(f"\n🌐 Opening preview in browser...")
                webbrowser.open(preview_url)
            else:
                print("\n⚠️  Could not get preview URL")

    else:
        print(f"❌ Error: {result.get('error', 'Unknown error')}")
        return 1


if __name__ == "__main__":
    exit(main() or 0)
