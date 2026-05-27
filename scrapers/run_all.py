#!/usr/bin/env python3
"""
Content Scraper Runner

Runs all scrapers and aggregates content into the database.
Handles content expiration and cleanup.
Designed to be run via launchd daily.
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.logging_setup import setup_logging
from utils.database import DatabaseManager

from scrapers.fresno_events import FresnoEventscraper
from scrapers.clovis_events import ClovisEventScraper
from scrapers.venues import VenueEventsScraper
from scrapers.real_estate import RealEstateScraper
from scrapers.weather import WeatherScraper
from scrapers.eventbrite import EventbriteScraper
from scrapers.local_news import LocalNewsScraper
from scrapers.food_events import FoodEventsScraper
from scrapers.nightlife import NightlifeScraper
# Import retained but unregistered — Cloudflare blocks this VPS IP
from scrapers.fresno_bee_events import FresnoBeeEventsScraper  # noqa: F401
from scrapers.visit_fresno import VisitFresnoScraper
from scrapers.downtownfresno import DowntownFresnoScraper


# All available scrapers
# Order matters: food and nightlife run early to prioritize that content
SCRAPERS = {
    'food_events': FoodEventsScraper,
    'nightlife': NightlifeScraper,
    'local_news': LocalNewsScraper,
    'weather': WeatherScraper,
    'clovis_events': ClovisEventScraper,
    'fresno_events': FresnoEventscraper,
    'venues': VenueEventsScraper,
    'real_estate': RealEstateScraper,
    'eventbrite': EventbriteScraper,
    # 'fresno_bee_events': disabled — Cloudflare WAF blocks this VPS IP
    'visit_fresno': VisitFresnoScraper,
    'downtownfresno': DowntownFresnoScraper,
}


def expire_and_cleanup(db: DatabaseManager, logger, purge_days: int | None = None) -> dict:
    """
    Expire old content and optionally purge ancient expired items.

    Args:
        db: Database manager instance
        logger: Logger instance
        purge_days: If set, delete expired content older than this many days

    Returns:
        Dictionary with counts
    """
    result = {
        'expired_by_date': 0,
        'expired_by_age': 0,
        'past_events': 0,
        'purged': 0,
    }

    # Get stats before
    stats_before = db.get_content_stats()
    logger.info(f"Content before expiration: {stats_before['by_status']}")
    logger.info(f"Fresh content available: {stats_before['fresh_count']}")
    logger.info(f"Needs expiration: {stats_before['needs_expiration']}")

    # Run expiration
    expired = db.expire_old_content(days=14)
    result['expired_by_date'] = expired['expired_by_date']
    result['expired_by_age'] = expired['expired_by_age']
    result['past_events'] = expired['past_events']

    total_expired = sum(expired.values())
    if total_expired > 0:
        logger.info(f"Expired {total_expired} items: {expired}")

    # Optionally purge old expired content
    if purge_days:
        purged = db.purge_expired_content(older_than_days=purge_days)
        result['purged'] = purged
        if purged > 0:
            logger.info(f"Purged {purged} expired items older than {purge_days} days")

    return result


def run_scrapers(
    scrapers: list[str] | None = None,
    headless: bool = True,
    cleanup: bool = False,
    purge_days: int = 30,
    stats_only: bool = False
) -> dict:
    """
    Run content scrapers and store results in database.

    Args:
        scrapers: List of scraper names to run (None = all)
        headless: Run browsers in headless mode
        cleanup: Run cleanup/purge before scraping
        purge_days: When cleaning, purge expired items older than this
        stats_only: Only show stats, don't run scrapers

    Returns:
        Summary of scraper runs
    """
    log_file = Path.home() / 'local-newsletter' / 'logs' / 'scrapers.log'
    log_file.parent.mkdir(parents=True, exist_ok=True)

    logger = setup_logging(
        name='scraper_runner',
        log_file=log_file
    )

    logger.info("=" * 60)
    logger.info(f"Starting scraper run at {datetime.now().isoformat()}")
    logger.info("=" * 60)

    db = DatabaseManager()

    results = {
        'started_at': datetime.now().isoformat(),
        'scrapers': {},
        'totals': {
            'scraped': 0,
            'added': 0,
            'skipped_past': 0,
            'skipped_dup': 0,
            'skipped_filtered': 0,
            'failed': 0
        },
        'expiration': {},
    }

    # Step 1: Expire old content BEFORE scraping
    logger.info("\n--- Step 1: Expiring old content ---")
    results['expiration'] = expire_and_cleanup(
        db, logger,
        purge_days=purge_days if cleanup else None
    )

    # If stats only, show stats and exit
    if stats_only:
        stats = db.get_content_stats()
        logger.info("\n--- Content Stats ---")
        logger.info(f"By status: {stats['by_status']}")
        logger.info(f"Fresh content: {stats['fresh_count']}")
        results['stats'] = stats
        results['completed_at'] = datetime.now().isoformat()
        return results

    # Step 2: Run scrapers
    logger.info("\n--- Step 2: Running scrapers ---")
    to_run = scrapers if scrapers else list(SCRAPERS.keys())

    for scraper_name in to_run:
        if scraper_name not in SCRAPERS:
            logger.warning(f"Unknown scraper: {scraper_name}")
            continue

        logger.info(f"\n--- Running {scraper_name} ---")

        try:
            scraper_class = SCRAPERS[scraper_name]
            scraper = scraper_class(headless=headless)
            result = scraper.run()

            results['scrapers'][scraper_name] = result
            results['totals']['scraped'] += result.get('items_scraped', 0)
            results['totals']['added'] += result.get('items_added', 0)
            results['totals']['skipped_past'] += result.get('items_skipped_past', 0)
            results['totals']['skipped_dup'] += result.get('items_skipped_dup', 0)
            results['totals']['skipped_filtered'] += result.get('items_skipped_filtered', 0)

            if result.get('status') == 'failed':
                results['totals']['failed'] += 1

        except Exception as e:
            logger.error(f"Fatal error running {scraper_name}: {e}", exc_info=True)
            results['scrapers'][scraper_name] = {
                'status': 'failed',
                'error': str(e)
            }
            results['totals']['failed'] += 1

    # Step 3: Final stats
    final_stats = db.get_content_stats()
    results['final_stats'] = final_stats

    # Summary
    results['completed_at'] = datetime.now().isoformat()

    logger.info("\n" + "=" * 60)
    logger.info("SCRAPER RUN SUMMARY")
    logger.info("=" * 60)
    logger.info(f"Total scraped: {results['totals']['scraped']}")
    logger.info(f"Total added: {results['totals']['added']}")
    logger.info(f"Skipped (past): {results['totals']['skipped_past']}")
    logger.info(f"Skipped (dup): {results['totals']['skipped_dup']}")
    logger.info(f"Filtered (crime/politics/non-local): {results['totals']['skipped_filtered']}")
    logger.info(f"Failed scrapers: {results['totals']['failed']}")
    logger.info(f"Fresh content now: {final_stats['fresh_count']}")
    logger.info("=" * 60 + "\n")

    return results


def main():
    parser = argparse.ArgumentParser(
        description="Run content scrapers for The 559 Newsletter"
    )
    parser.add_argument(
        '--scrapers',
        nargs='+',
        choices=list(SCRAPERS.keys()),
        help='Specific scrapers to run (default: all)'
    )
    parser.add_argument(
        '--no-headless',
        action='store_true',
        help='Run browsers with UI (for debugging)'
    )
    parser.add_argument(
        '--cleanup',
        action='store_true',
        help='Purge expired content older than 30 days before running'
    )
    parser.add_argument(
        '--purge-days',
        type=int,
        default=30,
        help='When using --cleanup, purge expired items older than this (default: 30)'
    )
    parser.add_argument(
        '--stats',
        action='store_true',
        help='Show content stats and exit without running scrapers'
    )
    parser.add_argument(
        '--list',
        action='store_true',
        help='List available scrapers and exit'
    )

    args = parser.parse_args()

    if args.list:
        print("Available scrapers:")
        for name in SCRAPERS:
            print(f"  - {name}")
        return

    results = run_scrapers(
        scrapers=args.scrapers,
        headless=not args.no_headless,
        cleanup=args.cleanup,
        purge_days=args.purge_days,
        stats_only=args.stats
    )

    # Print summary to stdout
    if args.stats:
        print("\nContent Queue Statistics:")
        print(f"  By status: {results.get('stats', {}).get('by_status', {})}")
        print(f"  Fresh content: {results.get('stats', {}).get('fresh_count', 0)}")
    else:
        print(f"\nScraper Run Complete:")
        print(f"  Scraped: {results['totals']['scraped']}")
        print(f"  Added: {results['totals']['added']}")
        print(f"  Skipped (past dates): {results['totals']['skipped_past']}")
        print(f"  Skipped (duplicates): {results['totals']['skipped_dup']}")
        print(f"  Filtered (crime/politics/non-local): {results['totals']['skipped_filtered']}")
        print(f"  Failed: {results['totals']['failed']}")
        print(f"  Fresh content available: {results.get('final_stats', {}).get('fresh_count', 0)}")

    # Exit with error code if any scrapers failed
    if results['totals']['failed'] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
