#!/usr/bin/env python3
"""
Hot Leads Processor

Processes hot leads and feeds them to the B2C pipeline.
Designed to run hourly via launchd.

Integration with AI Outreach Machine:
1. Get hot leads from newsletter survey responses
2. Insert into B2C pipeline leads table
3. Trigger: Street View scrape -> AI mockup -> postcard flow
"""

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.logging_setup import setup_logging
from utils.database import DatabaseManager
from utils.config import get_config
from api.lead_scorer import LeadScorer


def process_hot_leads():
    """Process hot leads and feed to B2C pipeline."""
    logger = setup_logging(
        name='lead_processor',
        log_file=Path.home() / 'local-newsletter' / 'logs' / 'leads.log'
    )

    logger.info(f"Processing hot leads at {datetime.now().isoformat()}")

    try:
        db = DatabaseManager()
        scorer = LeadScorer()

        # Get pending hot leads
        hot_leads = scorer.get_hot_leads_for_pipeline(limit=50)

        if not hot_leads:
            logger.info("No pending hot leads to process")
            return {'status': 'success', 'processed': 0}

        logger.info(f"Found {len(hot_leads)} hot leads to process")

        # In a full integration, this would insert into the B2C pipeline database
        # For now, we'll prepare the lead data and mark as processed

        processed_ids = []
        pipeline_leads = []

        for lead in hot_leads:
            try:
                # Parse service interest
                service_interest = lead.get('service_interest', '[]')
                if isinstance(service_interest, str):
                    try:
                        service_interest = json.loads(service_interest)
                    except json.JSONDecodeError:
                        service_interest = [service_interest]

                # Prepare lead for B2C pipeline
                pipeline_lead = {
                    'email': lead['email'],
                    'source': 'newsletter_survey',
                    'source_id': lead['id'],
                    'lead_score': lead['lead_score'],
                    'service_interest': service_interest,
                    'area': lead.get('area'),
                    'income_bracket': lead.get('income_bracket'),
                    'years_in_home': lead.get('years_in_home'),
                    'discovery_method': lead.get('preferred_service_discovery'),
                    'created_at': datetime.now().isoformat(),
                    'status': 'pending_scrape'  # Next step: Street View scrape
                }

                pipeline_leads.append(pipeline_lead)
                processed_ids.append(lead['id'])

                logger.info(
                    f"Prepared lead: {lead['email']} "
                    f"(score: {lead['lead_score']}, services: {service_interest})"
                )

            except Exception as e:
                logger.error(f"Error processing lead {lead.get('id')}: {e}")
                continue

        # Mark leads as fed to pipeline
        if processed_ids:
            result = scorer.feed_to_pipeline(processed_ids)
            logger.info(f"Marked {result['fed']} leads as fed to pipeline")

        # Export leads for B2C pipeline integration
        # Option 1: Write to shared database (if using same SQLite)
        # Option 2: Export to JSON file for pickup
        # Option 3: POST to B2C pipeline API

        export_path = _export_leads_for_pipeline(pipeline_leads)
        logger.info(f"Exported leads to: {export_path}")

        # Summary
        summary = scorer.get_scoring_summary()
        logger.info(f"\nLead Scoring Summary:")
        logger.info(f"  Hot: {summary['score_distribution'].get('hot', 0)}")
        logger.info(f"  Warm: {summary['score_distribution'].get('warm', 0)}")
        logger.info(f"  Cold: {summary['score_distribution'].get('cold', 0)}")
        logger.info(f"  Fed to pipeline: {summary['hot_leads_fed']}")

        return {
            'status': 'success',
            'processed': len(processed_ids),
            'export_path': str(export_path) if export_path else None
        }

    except Exception as e:
        logger.error(f"Hot lead processing failed: {e}", exc_info=True)
        return {
            'status': 'failed',
            'error': str(e)
        }


def _export_leads_for_pipeline(leads: list) -> Path | None:
    """
    Export leads for B2C pipeline pickup.

    This creates a JSON file that the B2C pipeline can monitor and process.
    """
    if not leads:
        return None

    export_dir = Path.home() / 'local-newsletter' / 'data' / 'pipeline_exports'
    export_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    export_path = export_dir / f'hot_leads_{timestamp}.json'

    export_data = {
        'exported_at': datetime.now().isoformat(),
        'source': 'newsletter_survey',
        'lead_count': len(leads),
        'leads': leads
    }

    with open(export_path, 'w') as f:
        json.dump(export_data, f, indent=2)

    return export_path


def integrate_with_outreach_db():
    """
    Direct integration with AI Outreach Machine database.

    Call this function if you want direct database integration instead of
    file-based export.
    """
    try:
        config = get_config()
        outreach_db_path = config.get('database', {}).get('outreach_db_path')

        if not outreach_db_path:
            return None

        outreach_db_path = Path(outreach_db_path).expanduser()
        if not outreach_db_path.exists():
            return None

        import sqlite3
        conn = sqlite3.connect(str(outreach_db_path))
        cursor = conn.cursor()

        # Check if leads table exists
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='leads'"
        )

        if cursor.fetchone():
            return conn

        conn.close()
        return None

    except Exception:
        return None


if __name__ == "__main__":
    process_hot_leads()
