"""
Lead Scoring System

Scores newsletter subscribers based on survey responses for B2C pipeline integration.
Hot leads are fed to the existing AI Outreach Machine.
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.database import DatabaseManager
from utils.logging_setup import get_logger


class LeadScorer:
    """
    Calculates lead scores and identifies hot leads for B2C pipeline.

    Scoring criteria:
    - Owns home: +30 points
    - Planning improvements: +25 points
    - High-value improvement type (HVAC, solar, roofing, landscaping): +20 points
    - Income 75k+: +15 points
    - 5+ years in home: +10 points

    Hot Lead = Score >= 50 AND owns_home AND planning_improvements
    """

    # Default scoring weights
    DEFAULT_WEIGHTS = {
        'owns_home': 30,
        'planning_improvements': 25,
        'high_value_improvement': 20,
        'income_75k_plus': 15,
        'years_5_plus': 10,
    }

    HIGH_VALUE_IMPROVEMENTS = ['hvac', 'solar', 'roofing', 'landscaping']

    def __init__(self):
        self.logger = get_logger('lead_scorer')
        self.db = DatabaseManager()

        try:
            config = get_config()
            scoring_config = config.get('lead_scoring', {})
            self.weights = {
                'owns_home': scoring_config.get('owns_home', 30),
                'planning_improvements': scoring_config.get('planning_improvements', 25),
                'high_value_improvement': scoring_config.get('high_value_improvement', 20),
                'income_75k_plus': scoring_config.get('income_75k_plus', 15),
                'years_5_plus': scoring_config.get('years_in_home_5_plus', 10),
            }
            self.hot_lead_threshold = scoring_config.get('hot_lead_threshold', 50)
            self.warm_lead_threshold = scoring_config.get('warm_lead_threshold', 30)
        except Exception:
            self.weights = self.DEFAULT_WEIGHTS
            self.hot_lead_threshold = 50
            self.warm_lead_threshold = 30

    def calculate_score(self, survey_data: dict[str, Any]) -> int:
        """
        Calculate lead score from survey data.

        Args:
            survey_data: Dictionary with survey responses

        Returns:
            Lead score (0-100)
        """
        score = 0

        # Owns home: +30
        if survey_data.get('owns_home'):
            score += self.weights['owns_home']

        # Planning improvements: +25
        if survey_data.get('planning_improvements') == 1:  # 1 = Yes
            score += self.weights['planning_improvements']

        # High-value improvement types: +20
        improvement_types = survey_data.get('improvement_types', [])
        if isinstance(improvement_types, str):
            try:
                improvement_types = json.loads(improvement_types)
            except json.JSONDecodeError:
                improvement_types = [improvement_types]

        if any(t.lower() in self.HIGH_VALUE_IMPROVEMENTS for t in improvement_types):
            score += self.weights['high_value_improvement']

        # Income 75k+: +15
        income = survey_data.get('income_bracket', '')
        if income in ('75k_100k', '100k_150k', '150k_plus'):
            score += self.weights['income_75k_plus']

        # 5+ years in home: +10
        if survey_data.get('years_in_home') == '5_plus':
            score += self.weights['years_5_plus']

        return min(score, 100)  # Cap at 100

    def is_hot_lead(self, survey_data: dict[str, Any], score: int | None = None) -> bool:
        """
        Determine if a lead qualifies as HOT.

        Criteria: Score >= 50 AND owns_home AND planning_improvements

        Args:
            survey_data: Survey response data
            score: Pre-calculated score (optional)

        Returns:
            True if hot lead
        """
        if score is None:
            score = self.calculate_score(survey_data)

        return (
            score >= self.hot_lead_threshold
            and survey_data.get('owns_home')
            and survey_data.get('planning_improvements') == 1
        )

    def process_survey_response(self, email: str, survey_data: dict[str, Any]) -> dict[str, Any]:
        """
        Process a survey response and update subscriber.

        Args:
            email: Subscriber email
            survey_data: Survey response data

        Returns:
            Processing result with score and status
        """
        self.logger.info(f"Processing survey for: {email}")

        # Calculate score
        score = self.calculate_score(survey_data)
        is_hot = self.is_hot_lead(survey_data, score)

        # Determine lead status
        if is_hot:
            lead_status = 'hot'
        elif score >= self.warm_lead_threshold:
            lead_status = 'warm'
        else:
            lead_status = 'subscriber'

        # Update subscriber in database
        with self.db.connection() as conn:
            # Get subscriber ID
            row = conn.execute(
                "SELECT id FROM subscribers WHERE email = ?",
                (email,)
            ).fetchone()

            if not row:
                self.logger.warning(f"Subscriber not found: {email}")
                return {'error': 'Subscriber not found', 'email': email}

            subscriber_id = row['id']

            # Update subscriber with survey data and score
            improvement_types = survey_data.get('improvement_types', [])
            if isinstance(improvement_types, list):
                improvement_types = json.dumps(improvement_types)

            conn.execute(
                """
                UPDATE subscribers SET
                    survey_completed = 1,
                    survey_completed_at = ?,
                    area = ?,
                    owns_home = ?,
                    years_in_home = ?,
                    income_bracket = ?,
                    planning_improvements = ?,
                    improvement_types = ?,
                    is_business_owner = ?,
                    preferred_service_discovery = ?,
                    lead_score = ?,
                    lead_status = ?
                WHERE id = ?
                """,
                (
                    datetime.now().isoformat(),
                    survey_data.get('area'),
                    survey_data.get('owns_home'),
                    survey_data.get('years_in_home'),
                    survey_data.get('income_bracket'),
                    survey_data.get('planning_improvements'),
                    improvement_types,
                    survey_data.get('is_business_owner', False),
                    survey_data.get('preferred_service_discovery'),
                    score,
                    lead_status,
                    subscriber_id
                )
            )

            # If hot lead, add to hot_leads queue
            if is_hot:
                conn.execute(
                    """
                    INSERT INTO hot_leads
                    (subscriber_id, email, lead_score, service_interest, area)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        subscriber_id,
                        email,
                        score,
                        improvement_types,
                        survey_data.get('area')
                    )
                )
                self.logger.info(f"HOT LEAD identified: {email} (score: {score})")

        return {
            'email': email,
            'score': score,
            'lead_status': lead_status,
            'is_hot_lead': is_hot,
            'processed_at': datetime.now().isoformat()
        }

    def get_hot_leads_for_pipeline(self, limit: int = 50) -> list[dict]:
        """
        Get hot leads ready to feed to B2C pipeline.

        Args:
            limit: Maximum leads to return

        Returns:
            List of hot lead records
        """
        with self.db.connection() as conn:
            cursor = conn.execute(
                """
                SELECT
                    hl.id,
                    hl.subscriber_id,
                    hl.email,
                    hl.lead_score,
                    hl.service_interest,
                    hl.area,
                    s.improvement_types,
                    s.income_bracket,
                    s.years_in_home,
                    s.preferred_service_discovery
                FROM hot_leads hl
                JOIN subscribers s ON hl.subscriber_id = s.id
                WHERE hl.status = 'pending'
                ORDER BY hl.lead_score DESC, hl.created_at
                LIMIT ?
                """,
                (limit,)
            )
            return [dict(row) for row in cursor.fetchall()]

    def feed_to_pipeline(self, hot_lead_ids: list[int]) -> dict[str, Any]:
        """
        Mark hot leads as fed to B2C pipeline.

        In a full integration, this would:
        1. Insert leads into the B2C pipeline leads table
        2. Trigger Street View scrape
        3. Generate AI mockup
        4. Queue for postcard flow

        Args:
            hot_lead_ids: List of hot_leads.id values

        Returns:
            Summary of operation
        """
        if not hot_lead_ids:
            return {'fed': 0}

        self.logger.info(f"Feeding {len(hot_lead_ids)} leads to pipeline")

        with self.db.connection() as conn:
            placeholders = ','.join('?' * len(hot_lead_ids))

            # Update hot_leads status
            conn.execute(
                f"""
                UPDATE hot_leads
                SET status = 'fed_to_pipeline', processed_at = ?
                WHERE id IN ({placeholders})
                """,
                [datetime.now().isoformat()] + hot_lead_ids
            )

            # Update subscribers
            conn.execute(
                f"""
                UPDATE subscribers
                SET fed_to_pipeline = 1, fed_to_pipeline_at = ?, lead_status = 'fed_to_pipeline'
                WHERE id IN (
                    SELECT subscriber_id FROM hot_leads WHERE id IN ({placeholders})
                )
                """,
                [datetime.now().isoformat()] + hot_lead_ids
            )

        return {
            'fed': len(hot_lead_ids),
            'fed_at': datetime.now().isoformat()
        }

    def get_scoring_summary(self) -> dict[str, Any]:
        """
        Get summary of lead scoring across all subscribers.

        Returns:
            Scoring statistics
        """
        with self.db.connection() as conn:
            # Score distribution
            cursor = conn.execute(
                """
                SELECT
                    CASE
                        WHEN lead_score >= 50 THEN 'hot'
                        WHEN lead_score >= 30 THEN 'warm'
                        ELSE 'cold'
                    END as category,
                    COUNT(*) as count
                FROM subscribers
                WHERE survey_completed = 1
                GROUP BY category
                """
            )
            distribution = {row['category']: row['count'] for row in cursor.fetchall()}

            # Pipeline stats
            pipeline = conn.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE status = 'pending') as pending,
                    COUNT(*) FILTER (WHERE status = 'fed_to_pipeline') as fed,
                    COUNT(*) FILTER (WHERE status = 'converted') as converted
                FROM hot_leads
                """
            ).fetchone()

            return {
                'score_distribution': distribution,
                'hot_leads_pending': pipeline['pending'],
                'hot_leads_fed': pipeline['fed'],
                'hot_leads_converted': pipeline['converted'],
                'total_surveys': sum(distribution.values())
            }


def main():
    """Test lead scoring."""
    scorer = LeadScorer()

    # Test survey data
    test_survey = {
        'owns_home': True,
        'planning_improvements': 1,  # Yes
        'improvement_types': ['hvac', 'solar'],
        'income_bracket': '100k_150k',
        'years_in_home': '5_plus',
        'area': 'fresno',
        'is_business_owner': False,
        'preferred_service_discovery': 'referrals'
    }

    score = scorer.calculate_score(test_survey)
    is_hot = scorer.is_hot_lead(test_survey, score)

    print(f"Test Score: {score}")
    print(f"Is Hot Lead: {is_hot}")
    print(f"\nScoring breakdown:")
    print(f"  Owns home (+{scorer.weights['owns_home']}): {test_survey.get('owns_home')}")
    print(f"  Planning improvements (+{scorer.weights['planning_improvements']}): {test_survey.get('planning_improvements') == 1}")
    print(f"  High-value improvement (+{scorer.weights['high_value_improvement']}): {any(t in scorer.HIGH_VALUE_IMPROVEMENTS for t in test_survey.get('improvement_types', []))}")
    print(f"  Income 75k+ (+{scorer.weights['income_75k_plus']}): {test_survey.get('income_bracket') in ('75k_100k', '100k_150k', '150k_plus')}")
    print(f"  5+ years (+{scorer.weights['years_5_plus']}): {test_survey.get('years_in_home') == '5_plus'}")


if __name__ == "__main__":
    main()
