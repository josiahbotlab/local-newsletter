#!/usr/bin/env python3
"""
Google Forms Survey Integration

Reads subscriber survey responses from a Google Sheet (connected to a Google Form)
and scores leads for the B2C pipeline.

Setup:
1. Create a Google Form with survey questions (see README for field mapping)
2. Link the form to a Google Sheet
3. Create a service account at console.cloud.google.com
4. Enable the Google Sheets API
5. Share the spreadsheet with the service account email
6. Download the service account JSON key to ~/local-newsletter/credentials/service_account.json
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.database import DatabaseManager
from utils.logging_setup import get_logger, setup_logging

try:
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    GOOGLE_API_AVAILABLE = True
except ImportError:
    GOOGLE_API_AVAILABLE = False


# Column mapping: Google Form question -> our database field
# Adjust these indices (0-based) to match your actual spreadsheet column order
DEFAULT_COLUMN_MAP = {
    'timestamp': 0,
    'email': 1,
    'area': 2,
    'owns_home': 3,
    'years_in_home': 4,
    'income_bracket': 5,
    'planning_improvements': 6,
    'improvement_types': 7,
    'is_business_owner': 8,
    'preferred_discovery': 9,
}


class GoogleFormsSurvey:
    """
    Reads survey responses from Google Sheets and processes them
    through the lead scoring pipeline.
    """

    SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']

    def __init__(
        self,
        spreadsheet_id: str | None = None,
        sheet_name: str = 'Form Responses 1',
        credentials_path: str | None = None,
        column_map: dict | None = None,
    ):
        self.logger = get_logger('google_forms')
        self.db = DatabaseManager()

        try:
            config = get_config()
            forms_config = config.get('google_forms', {})
        except Exception:
            forms_config = {}

        self.spreadsheet_id = (
            spreadsheet_id
            or forms_config.get('spreadsheet_id', '')
        )
        self.sheet_name = sheet_name or forms_config.get('sheet_name', 'Form Responses 1')
        self.credentials_path = Path(
            credentials_path
            or forms_config.get('credentials_path', '')
            or str(Path.home() / 'local-newsletter' / 'credentials' / 'service_account.json')
        )
        self.column_map = column_map or forms_config.get('column_map', DEFAULT_COLUMN_MAP)

        self._service = None

    def _get_sheets_service(self):
        """Build and return the Google Sheets API service."""
        if self._service:
            return self._service

        if not GOOGLE_API_AVAILABLE:
            raise ImportError(
                "Google API libraries not installed. Run:\n"
                "  pip install google-api-python-client google-auth"
            )

        if not self.credentials_path.exists():
            raise FileNotFoundError(
                f"Service account credentials not found at {self.credentials_path}\n"
                "Download from Google Cloud Console > IAM > Service Accounts"
            )

        creds = Credentials.from_service_account_file(
            str(self.credentials_path),
            scopes=self.SCOPES
        )
        self._service = build('sheets', 'v4', credentials=creds)
        return self._service

    def fetch_responses(self) -> list[dict[str, Any]]:
        """
        Fetch all survey responses from the Google Sheet.

        Returns:
            List of parsed response dictionaries
        """
        if not self.spreadsheet_id:
            raise ValueError(
                "Spreadsheet ID not configured. Set google_forms.spreadsheet_id in config.yaml"
            )

        service = self._get_sheets_service()
        sheet = service.spreadsheets()

        result = sheet.values().get(
            spreadsheetId=self.spreadsheet_id,
            range=f"'{self.sheet_name}'",
        ).execute()

        rows = result.get('values', [])
        if len(rows) < 2:
            self.logger.info("No survey responses found")
            return []

        # Skip header row
        responses = []
        for row in rows[1:]:
            parsed = self._parse_row(row)
            if parsed and parsed.get('email'):
                responses.append(parsed)

        self.logger.info(f"Fetched {len(responses)} survey responses from Google Sheets")
        return responses

    def _parse_row(self, row: list) -> dict[str, Any] | None:
        """Parse a spreadsheet row into a survey response dict."""
        def safe_get(idx: int) -> str:
            return row[idx].strip() if idx < len(row) and row[idx] else ''

        cm = self.column_map

        email = safe_get(cm['email'])
        if not email or '@' not in email:
            return None

        # Normalize area
        area_raw = safe_get(cm['area']).lower()
        area_map = {'fresno': 'fresno', 'clovis': 'clovis', 'madera': 'madera'}
        area = area_map.get(area_raw, 'other')

        # Normalize owns_home
        owns_raw = safe_get(cm['owns_home']).lower()
        owns_home = owns_raw in ('own', 'yes', 'homeowner', 'owner')

        # Normalize years_in_home
        years_raw = safe_get(cm['years_in_home']).lower()
        if '5' in years_raw and ('+' in years_raw or 'more' in years_raw):
            years_in_home = '5_plus'
        elif '1' in years_raw and '5' in years_raw:
            years_in_home = '1_to_5'
        else:
            years_in_home = 'less_than_1'

        # Normalize income
        income_raw = safe_get(cm['income_bracket']).lower().replace(',', '').replace('$', '')
        if '150' in income_raw:
            income_bracket = '150k_plus'
        elif '100' in income_raw:
            income_bracket = '100k_150k'
        elif '75' in income_raw:
            income_bracket = '75k_100k'
        elif '50' in income_raw:
            income_bracket = '50k_75k'
        else:
            income_bracket = 'under_50k'

        # Normalize planning_improvements
        planning_raw = safe_get(cm['planning_improvements']).lower()
        if planning_raw in ('yes', 'y', 'definitely'):
            planning = 1
        elif planning_raw in ('maybe', 'possibly', 'thinking about it'):
            planning = 2
        else:
            planning = 0

        # Parse improvement types (comma-separated or multi-select)
        types_raw = safe_get(cm['improvement_types']).lower()
        known_types = ['hvac', 'roofing', 'solar', 'landscaping', 'windows', 'kitchen', 'bathroom', 'plumbing', 'electrical']
        improvement_types = [t for t in known_types if t in types_raw]

        # Business owner
        biz_raw = safe_get(cm['is_business_owner']).lower()
        is_business_owner = biz_raw in ('yes', 'y')

        # Preferred discovery
        disc_raw = safe_get(cm['preferred_discovery']).lower()
        disc_map = {'referral': 'referrals', 'google': 'google', 'social': 'social', 'mail': 'mailers'}
        preferred_discovery = 'referrals'  # default
        for key, val in disc_map.items():
            if key in disc_raw:
                preferred_discovery = val
                break

        return {
            'timestamp': safe_get(cm['timestamp']),
            'email': email,
            'area': area,
            'owns_home': owns_home,
            'years_in_home': years_in_home,
            'income_bracket': income_bracket,
            'planning_improvements': planning,
            'improvement_types': improvement_types,
            'is_business_owner': is_business_owner,
            'preferred_service_discovery': preferred_discovery,
        }

    def process_responses(self) -> dict[str, Any]:
        """
        Fetch responses, score leads, and insert hot leads into the database.

        Returns:
            Summary of processing results
        """
        self.logger.info("Processing Google Form survey responses")

        responses = self.fetch_responses()
        if not responses:
            return {'status': 'no_responses', 'processed': 0}

        # Track which emails we've already processed
        with self.db.connection() as conn:
            existing = conn.execute(
                "SELECT email FROM subscribers WHERE survey_completed = 1"
            ).fetchall()
            already_processed = {row['email'] for row in existing}

        new_responses = [r for r in responses if r['email'] not in already_processed]
        self.logger.info(f"{len(new_responses)} new responses to process (skipping {len(responses) - len(new_responses)} already processed)")

        results = {
            'total_fetched': len(responses),
            'new_responses': len(new_responses),
            'subscribers_created': 0,
            'surveys_scored': 0,
            'hot_leads': 0,
            'warm_leads': 0,
            'errors': 0,
        }

        from api.lead_scorer import LeadScorer
        scorer = LeadScorer()

        for response in new_responses:
            try:
                email = response['email']

                # Ensure subscriber exists
                with self.db.connection() as conn:
                    existing_sub = conn.execute(
                        "SELECT id FROM subscribers WHERE email = ?",
                        (email,)
                    ).fetchone()

                if not existing_sub:
                    self.db.add_subscriber(
                        email=email,
                        source='google_form',
                    )
                    results['subscribers_created'] += 1

                # Process through lead scorer
                result = scorer.process_survey_response(email, response)

                if result.get('is_hot_lead'):
                    results['hot_leads'] += 1
                elif result.get('lead_status') == 'warm':
                    results['warm_leads'] += 1

                results['surveys_scored'] += 1

            except Exception as e:
                self.logger.error(f"Error processing response for {response.get('email')}: {e}")
                results['errors'] += 1

        self.logger.info(
            f"Processing complete: {results['surveys_scored']} scored, "
            f"{results['hot_leads']} hot leads, {results['warm_leads']} warm leads"
        )

        return results


def run_scheduled():
    """
    Entry point for scheduled execution via launchd or cron.
    Fetches new Google Form responses, scores them, and updates the database.
    """
    logger = setup_logging(
        name='google_forms_sync',
        log_file=Path.home() / 'local-newsletter' / 'logs' / 'google_forms.log'
    )

    logger.info("=" * 50)
    logger.info(f"Google Forms sync started at {datetime.now().isoformat()}")

    try:
        integration = GoogleFormsSurvey()
        results = integration.process_responses()

        logger.info(f"Results: {json.dumps(results, indent=2)}")
        print(f"Processed {results['surveys_scored']} surveys, {results['hot_leads']} hot leads")

        return results

    except ImportError as e:
        logger.error(f"Missing dependency: {e}")
        print(f"ERROR: {e}")
        return {'status': 'error', 'message': str(e)}

    except FileNotFoundError as e:
        logger.error(f"Credentials not found: {e}")
        print(f"ERROR: {e}")
        return {'status': 'error', 'message': str(e)}

    except Exception as e:
        logger.error(f"Google Forms sync failed: {e}", exc_info=True)
        print(f"ERROR: {e}")
        return {'status': 'error', 'message': str(e)}


def main():
    """Interactive test/run."""
    print("Google Forms Survey Integration")
    print("=" * 40)

    if not GOOGLE_API_AVAILABLE:
        print("\nGoogle API libraries not installed.")
        print("Install with: pip install google-api-python-client google-auth")
        print("\nTo configure:")
        print("1. Create a service account at console.cloud.google.com")
        print("2. Enable the Google Sheets API")
        print("3. Download JSON key to ~/local-newsletter/credentials/service_account.json")
        print("4. Share your Google Sheet with the service account email")
        print("5. Add to config.yaml:")
        print("   google_forms:")
        print("     spreadsheet_id: \"YOUR_SHEET_ID\"")
        print("     sheet_name: \"Form Responses 1\"")
        return

    results = run_scheduled()
    print(f"\nResults: {json.dumps(results, indent=2)}")


if __name__ == "__main__":
    main()
