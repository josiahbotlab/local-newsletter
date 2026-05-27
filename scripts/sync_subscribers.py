#!/usr/bin/env python3
"""
Subscriber Sync Script

Polls the Beehiiv API directly for new and updated subscribers.
Designed to run every hour via launchd (no webhooks required).

Sync strategy:
1. Fetch all subscribers from Beehiiv (paginated)
2. Upsert into local SQLite database
3. Track new vs updated counts
4. Record daily metrics
"""

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.logging_setup import setup_logging
from utils.database import DatabaseManager


def sync_subscribers(api_key: str | None = None, publication_id: str | None = None):
    """
    Poll Beehiiv API directly for subscriber data.

    Args:
        api_key: Override API key (uses config if None)
        publication_id: Override publication ID (uses config if None)
    """
    logger = setup_logging(
        name='subscriber_sync',
        log_file=Path.home() / 'local-newsletter' / 'logs' / 'sync.log'
    )

    logger.info("=" * 50)
    logger.info(f"Starting subscriber sync at {datetime.now().isoformat()}")
    logger.info("=" * 50)

    db = DatabaseManager()

    try:
        # Import here so the script doesn't fail entirely if Beehiiv isn't configured
        from api.beehiiv_client import BeehiivClient

        client = BeehiivClient(api_key=api_key, publication_id=publication_id)

        # Step 1: Get publication stats
        try:
            stats = client.get_publication_stats()
            logger.info(f"Publication: {stats.get('name')}")
            logger.info(f"Total subscribers in Beehiiv: {stats.get('subscriber_count')}")
        except Exception as e:
            logger.warning(f"Could not fetch publication stats: {e}")

        # Step 2: Fetch all subscribers (handles pagination automatically)
        logger.info("Fetching subscribers from Beehiiv API...")
        subscribers = client.sync_all_subscribers()
        logger.info(f"Fetched {len(subscribers)} subscribers from API")

        # Step 3: Upsert into local database
        synced = 0
        updated = 0
        errors = 0

        for sub in subscribers:
            try:
                email = sub.get('email')
                beehiiv_id = sub.get('id')
                beehiiv_status = sub.get('status', 'active')

                if not email:
                    continue

                with db.connection() as conn:
                    existing = conn.execute(
                        "SELECT id, beehiiv_id, status FROM subscribers WHERE email = ?",
                        (email,)
                    ).fetchone()

                    if existing:
                        # Update existing: sync beehiiv_id and status
                        conn.execute(
                            """
                            UPDATE subscribers SET
                                beehiiv_id = COALESCE(?, beehiiv_id),
                                status = CASE
                                    WHEN ? = 'active' THEN 'active'
                                    WHEN ? = 'inactive' THEN 'unsubscribed'
                                    ELSE status
                                END
                            WHERE email = ?
                            """,
                            (beehiiv_id, beehiiv_status, beehiiv_status, email)
                        )
                        updated += 1
                    else:
                        # Insert new subscriber
                        db.add_subscriber(
                            email=email,
                            beehiiv_id=beehiiv_id,
                            source='beehiiv_sync',
                            utm_source=sub.get('utm_source'),
                            utm_medium=sub.get('utm_medium'),
                            utm_campaign=sub.get('utm_campaign')
                        )
                        synced += 1

            except Exception as e:
                logger.debug(f"Error syncing {sub.get('email')}: {e}")
                errors += 1

        # Step 4: Record daily metrics
        try:
            db.record_daily_metrics()
        except Exception as e:
            logger.warning(f"Failed to record daily metrics: {e}")

        logger.info(f"\nSync completed:")
        logger.info(f"  New subscribers: {synced}")
        logger.info(f"  Updated: {updated}")
        logger.info(f"  Errors: {errors}")
        logger.info(f"  Total from API: {len(subscribers)}")
        logger.info("=" * 50 + "\n")

        return {
            'status': 'success',
            'new': synced,
            'updated': updated,
            'errors': errors,
            'total_from_api': len(subscribers)
        }

    except ValueError as e:
        # Missing API key or publication ID
        logger.warning(f"Beehiiv not configured: {e}")
        logger.info("Skipping sync -- configure beehiiv.api_key and beehiiv.publication_id in config.yaml")
        return {
            'status': 'skipped',
            'reason': str(e)
        }

    except Exception as e:
        logger.error(f"Sync failed: {e}", exc_info=True)
        return {
            'status': 'failed',
            'error': str(e)
        }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Sync subscribers from Beehiiv API")
    parser.add_argument('--api-key', help='Beehiiv API key (overrides config)')
    parser.add_argument('--pub-id', help='Beehiiv publication ID (overrides config)')
    parser.add_argument('--verbose', '-v', action='store_true', help='Verbose output')

    args = parser.parse_args()

    result = sync_subscribers(
        api_key=args.api_key,
        publication_id=args.pub_id
    )

    print(f"\nSync result: {result['status']}")
    if result['status'] == 'success':
        print(f"  New: {result['new']}")
        print(f"  Updated: {result['updated']}")
        print(f"  Errors: {result['errors']}")
    elif result['status'] == 'skipped':
        print(f"  Reason: {result['reason']}")
    elif result['status'] == 'failed':
        print(f"  Error: {result['error']}")
