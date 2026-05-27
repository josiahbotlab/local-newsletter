"""
Database management utilities for The 559 Newsletter.
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Generator

from .config import get_config


def get_db_path() -> Path:
    """Get the database path from config or default."""
    try:
        config = get_config()
        return Path(config['database']['path'])
    except (KeyError, FileNotFoundError):
        return Path.home() / "local-newsletter" / "data" / "newsletter.db"


def get_db() -> sqlite3.Connection:
    """
    Get a database connection with row factory enabled.

    Returns:
        SQLite connection with Row factory
    """
    db_path = get_db_path()
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    # Enable foreign keys
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_connection() -> Generator[sqlite3.Connection, None, None]:
    """
    Context manager for database connections.

    Usage:
        with db_connection() as conn:
            cursor = conn.execute("SELECT * FROM subscribers")
    """
    conn = get_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


class DatabaseManager:
    """
    Database manager with helper methods for common operations.
    """

    def __init__(self, db_path: Path | str | None = None):
        """
        Initialize database manager.

        Args:
            db_path: Optional custom database path
        """
        self.db_path = Path(db_path) if db_path else get_db_path()

    def get_connection(self) -> sqlite3.Connection:
        """Get a database connection."""
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def connection(self) -> Generator[sqlite3.Connection, None, None]:
        """Context manager for connections."""
        conn = self.get_connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # =========================================================================
    # Content Queue Operations
    # =========================================================================

    def add_content(
        self,
        source: str,
        title: str,
        description: str | None = None,
        event_date: str | None = None,
        event_date_parsed: str | None = None,
        location: str | None = None,
        url: str | None = None,
        category: str = 'event',
        relevance_score: int = 5,
        expires_at: str | None = None,
        raw_data: str | None = None,
        skip_duplicates: bool = True
    ) -> int | None:
        """
        Add content to the queue with deduplication.

        Args:
            source: Source identifier (scraper name)
            title: Content title
            description: Content description
            event_date: Original event date string (for display)
            event_date_parsed: ISO date string (YYYY-MM-DD) for filtering
            location: Location text
            url: URL to original content
            category: Content category (event, news, weather, etc.)
            relevance_score: 0-10 relevance score
            expires_at: ISO date when content expires
            raw_data: JSON string with additional data
            skip_duplicates: Skip if duplicate URL or title+source exists

        Returns:
            ID of inserted row, or None if skipped as duplicate
        """
        with self.connection() as conn:
            # Check for duplicates against active items only (pending/used).
            # Expired items are allowed to be re-scraped so recurring/seasonal
            # content (and stories still live on source homepages) can re-enter
            # the queue after their short TTL.
            if skip_duplicates:
                if url:
                    existing = conn.execute(
                        "SELECT id FROM content_queue WHERE url = ? AND status IN ('pending','used')",
                        (url,)
                    ).fetchone()
                    if existing:
                        return None

                existing = conn.execute(
                    "SELECT id FROM content_queue WHERE title = ? AND source = ? AND status IN ('pending','used')",
                    (title, source)
                ).fetchone()
                if existing:
                    return None

            cursor = conn.execute(
                """
                INSERT INTO content_queue
                (source, title, description, event_date, event_date_parsed, location, url, category,
                 homeowner_relevance_score, scraped_at, expires_at, raw_data)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (source, title, description, event_date, event_date_parsed, location, url, category,
                 relevance_score, datetime.now().isoformat(), expires_at, raw_data)
            )
            return cursor.lastrowid

    def get_pending_content(
        self,
        days: int = 7,
        limit: int = 15,
        categories: list[str] | None = None,
        require_fresh: bool = True
    ) -> list[dict[str, Any]]:
        """
        Get pending content items for newsletter generation.
        Only returns non-expired content.

        Args:
            days: Look back this many days for scraped content
            limit: Maximum items to return
            categories: Filter by these categories
            require_fresh: If True, require expires_at >= today

        Returns:
            List of content items
        """
        with self.connection() as conn:
            query = """
                SELECT * FROM content_queue
                WHERE status = 'pending'
                AND scraped_at >= datetime('now', ?)
            """
            params: list[Any] = [f'-{days} days']

            # Only include non-expired content
            if require_fresh:
                query += " AND (expires_at IS NULL OR expires_at >= date('now'))"

            # Exclude events with dates in the past
            query += " AND (event_date_parsed IS NULL OR event_date_parsed >= date('now'))"

            if categories:
                placeholders = ','.join('?' * len(categories))
                query += f" AND category IN ({placeholders})"
                params.extend(categories)

            query += " ORDER BY homeowner_relevance_score DESC, scraped_at DESC LIMIT ?"
            params.append(limit)

            cursor = conn.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_fresh_content_for_newsletter(
        self,
        limit: int = 20
    ) -> list[dict[str, Any]]:
        """
        Get fresh, non-expired content specifically for newsletter generation.

        This is the preferred method for the newsletter generator.

        Returns:
            List of fresh content items
        """
        with self.connection() as conn:
            cursor = conn.execute(
                """
                SELECT * FROM content_queue
                WHERE status = 'pending'
                AND (expires_at IS NULL OR expires_at >= date('now'))
                AND (event_date_parsed IS NULL OR event_date_parsed >= date('now'))
                AND scraped_at >= date('now', '-7 days')
                ORDER BY homeowner_relevance_score DESC, scraped_at DESC
                LIMIT ?
                """,
                (limit,)
            )
            return [dict(row) for row in cursor.fetchall()]

    def count_fresh_content(self) -> int:
        """Count how many fresh, non-expired content items are available."""
        with self.connection() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) FROM content_queue
                WHERE status = 'pending'
                AND (expires_at IS NULL OR expires_at >= date('now'))
                AND (event_date_parsed IS NULL OR event_date_parsed >= date('now'))
                AND scraped_at >= date('now', '-7 days')
                """
            ).fetchone()
            return row[0] if row else 0

    def mark_content_used(self, content_ids: list[int], newsletter_id: int) -> None:
        """Mark content items as used in a newsletter."""
        with self.connection() as conn:
            placeholders = ','.join('?' * len(content_ids))
            conn.execute(
                f"""
                UPDATE content_queue
                SET status = 'used', used_in_newsletter_id = ?
                WHERE id IN ({placeholders})
                """,
                [newsletter_id] + content_ids
            )

    def expire_old_content(self, days: int = 14) -> dict[str, int]:
        """
        Mark expired content as 'expired' status.

        Uses expires_at column if set, otherwise falls back to scraped_at age.

        Args:
            days: Fallback expiration for items without expires_at

        Returns:
            Dictionary with counts: expired_by_date, expired_by_age, past_events
        """
        with self.connection() as conn:
            results = {'expired_by_date': 0, 'expired_by_age': 0, 'past_events': 0}

            # Expire content where expires_at has passed
            cursor = conn.execute(
                """
                UPDATE content_queue
                SET status = 'expired'
                WHERE status = 'pending'
                AND expires_at IS NOT NULL
                AND expires_at < date('now')
                """
            )
            results['expired_by_date'] = cursor.rowcount

            # Expire events with dates in the past
            cursor = conn.execute(
                """
                UPDATE content_queue
                SET status = 'expired'
                WHERE status = 'pending'
                AND category = 'event'
                AND event_date_parsed IS NOT NULL
                AND event_date_parsed < date('now')
                """
            )
            results['past_events'] = cursor.rowcount

            # Fallback: expire old content without expires_at
            cursor = conn.execute(
                """
                UPDATE content_queue
                SET status = 'expired'
                WHERE status = 'pending'
                AND expires_at IS NULL
                AND scraped_at < datetime('now', ?)
                """,
                (f'-{days} days',)
            )
            results['expired_by_age'] = cursor.rowcount

            return results

    def purge_expired_content(self, older_than_days: int = 30) -> int:
        """
        Permanently delete expired content older than specified days.

        Args:
            older_than_days: Delete expired content older than this

        Returns:
            Number of rows deleted
        """
        with self.connection() as conn:
            cursor = conn.execute(
                """
                DELETE FROM content_queue
                WHERE status = 'expired'
                AND scraped_at < datetime('now', ?)
                """,
                (f'-{older_than_days} days',)
            )
            return cursor.rowcount

    def get_content_stats(self) -> dict[str, Any]:
        """Get content queue statistics for logging."""
        with self.connection() as conn:
            stats = {}

            # Count by status
            cursor = conn.execute(
                "SELECT status, COUNT(*) FROM content_queue GROUP BY status"
            )
            stats['by_status'] = {row[0]: row[1] for row in cursor.fetchall()}

            # Fresh content count
            stats['fresh_count'] = self.count_fresh_content()

            # Expired but not yet marked
            row = conn.execute(
                """
                SELECT COUNT(*) FROM content_queue
                WHERE status = 'pending'
                AND (
                    (expires_at IS NOT NULL AND expires_at < date('now'))
                    OR (event_date_parsed IS NOT NULL AND event_date_parsed < date('now'))
                )
                """
            ).fetchone()
            stats['needs_expiration'] = row[0] if row else 0

            return stats

    # =========================================================================
    # Subscriber Operations
    # =========================================================================

    def add_subscriber(
        self,
        email: str,
        beehiiv_id: str | None = None,
        source: str | None = None,
        utm_source: str | None = None,
        utm_medium: str | None = None,
        utm_campaign: str | None = None
    ) -> int:
        """
        Add a new subscriber.

        Returns:
            ID of inserted row
        """
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO subscribers
                (email, beehiiv_id, source, utm_source, utm_medium, utm_campaign, subscribed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (email, beehiiv_id, source, utm_source, utm_medium, utm_campaign,
                 datetime.now().isoformat())
            )
            return cursor.lastrowid

    def update_subscriber_survey(
        self,
        email: str,
        area: str | None = None,
        owns_home: bool | None = None,
        years_in_home: str | None = None,
        income_bracket: str | None = None,
        planning_improvements: int | None = None,
        improvement_types: str | None = None,
        is_business_owner: bool = False,
        preferred_service_discovery: str | None = None
    ) -> None:
        """Update subscriber with survey responses."""
        with self.connection() as conn:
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
                    preferred_service_discovery = ?
                WHERE email = ?
                """,
                (datetime.now().isoformat(), area, owns_home, years_in_home,
                 income_bracket, planning_improvements, improvement_types,
                 is_business_owner, preferred_service_discovery, email)
            )

    def calculate_lead_score(self, subscriber_id: int) -> int:
        """
        Calculate and update lead score for a subscriber.

        Returns:
            Calculated lead score
        """
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM subscribers WHERE id = ?",
                (subscriber_id,)
            ).fetchone()

            if not row:
                return 0

            score = 0

            # Owns home: +30
            if row['owns_home']:
                score += 30

            # Planning improvements: +25
            if row['planning_improvements'] == 1:
                score += 25

            # High-value improvement types: +20
            if row['improvement_types']:
                high_value = {'hvac', 'solar', 'roofing', 'landscaping'}
                import json
                types = json.loads(row['improvement_types']) if row['improvement_types'] else []
                if any(t in high_value for t in types):
                    score += 20

            # Income 75k+: +15
            if row['income_bracket'] in ('75k_100k', '100k_150k', '150k_plus'):
                score += 15

            # 5+ years in home: +10
            if row['years_in_home'] == '5_plus':
                score += 10

            # Update score
            conn.execute(
                "UPDATE subscribers SET lead_score = ? WHERE id = ?",
                (score, subscriber_id)
            )

            return score

    def get_hot_leads(
        self,
        threshold: int = 50,
        unfed_only: bool = True
    ) -> list[dict[str, Any]]:
        """
        Get hot leads based on score threshold.

        Args:
            threshold: Minimum lead score
            unfed_only: Only return leads not yet fed to pipeline

        Returns:
            List of hot lead subscribers
        """
        with self.connection() as conn:
            query = """
                SELECT * FROM subscribers
                WHERE lead_score >= ?
                AND owns_home = 1
                AND planning_improvements = 1
            """
            params: list[Any] = [threshold]

            if unfed_only:
                query += " AND fed_to_pipeline = 0"

            query += " ORDER BY lead_score DESC"

            cursor = conn.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def mark_fed_to_pipeline(self, subscriber_ids: list[int]) -> None:
        """Mark subscribers as fed to B2C pipeline."""
        with self.connection() as conn:
            placeholders = ','.join('?' * len(subscriber_ids))
            conn.execute(
                f"""
                UPDATE subscribers
                SET fed_to_pipeline = 1,
                    fed_to_pipeline_at = ?,
                    lead_status = 'fed_to_pipeline'
                WHERE id IN ({placeholders})
                """,
                [datetime.now().isoformat()] + subscriber_ids
            )

    def get_business_owner_prospects(self) -> list[dict[str, Any]]:
        """Get subscribers who might be sponsor prospects."""
        with self.connection() as conn:
            cursor = conn.execute(
                """
                SELECT * FROM subscribers
                WHERE is_business_owner = 1
                OR email_domain NOT IN (
                    'gmail.com', 'yahoo.com', 'outlook.com', 'hotmail.com',
                    'icloud.com', 'aol.com', 'protonmail.com', 'live.com'
                )
                ORDER BY subscribed_at DESC
                """
            )
            return [dict(row) for row in cursor.fetchall()]

    # =========================================================================
    # Newsletter Operations
    # =========================================================================

    def create_newsletter(
        self,
        subject: str,
        preview_text: str | None = None,
        html_content: str | None = None,
        json_metadata: str | None = None,
        poll_question: str | None = None
    ) -> int:
        """
        Create a new newsletter draft.

        Returns:
            ID of created newsletter
        """
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO newsletters
                (subject, preview_text, html_content, json_metadata, poll_question)
                VALUES (?, ?, ?, ?, ?)
                """,
                (subject, preview_text, html_content, json_metadata, poll_question)
            )
            return cursor.lastrowid

    def update_newsletter_stats(
        self,
        newsletter_id: int,
        open_rate: float | None = None,
        click_rate: float | None = None,
        subscriber_count: int | None = None
    ) -> None:
        """Update newsletter statistics from Beehiiv."""
        with self.connection() as conn:
            updates = []
            params = []

            if open_rate is not None:
                updates.append("open_rate = ?")
                params.append(open_rate)
            if click_rate is not None:
                updates.append("click_rate = ?")
                params.append(click_rate)
            if subscriber_count is not None:
                updates.append("subscriber_count = ?")
                params.append(subscriber_count)

            if updates:
                params.append(newsletter_id)
                conn.execute(
                    f"UPDATE newsletters SET {', '.join(updates)} WHERE id = ?",
                    params
                )

    # =========================================================================
    # Sponsor Operations
    # =========================================================================

    def add_sponsor(
        self,
        business_name: str,
        category: str,
        contact_email: str | None = None,
        contact_name: str | None = None,
        phone: str | None = None,
        subscriber_id: int | None = None
    ) -> int:
        """Add a new sponsor prospect."""
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO sponsors
                (business_name, category, contact_email, contact_name, phone, subscriber_id)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (business_name, category, contact_email, contact_name, phone, subscriber_id)
            )
            return cursor.lastrowid

    def get_sponsor_summary(self) -> dict[str, Any]:
        """Get sponsor pipeline summary for reporting."""
        with self.connection() as conn:
            summary = {}

            # Active sponsors
            row = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(annual_value), 0) FROM sponsors WHERE status = 'active'"
            ).fetchone()
            summary['active_count'] = row[0]
            summary['active_revenue'] = row[1]

            # Pipeline by status
            cursor = conn.execute(
                "SELECT status, COUNT(*) FROM sponsors GROUP BY status"
            )
            summary['by_status'] = {row[0]: row[1] for row in cursor.fetchall()}

            return summary

    # =========================================================================
    # Social Posts Operations
    # =========================================================================

    def add_social_post(
        self,
        platform: str,
        post_type: str,
        content: str,
        newsletter_id: int | None = None,
        caption: str | None = None,
        hashtags: str | None = None,
        utm_link: str | None = None
    ) -> int:
        """Add a social media post to the queue."""
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO social_posts
                (newsletter_id, platform, post_type, content, caption, hashtags, utm_link)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (newsletter_id, platform, post_type, content, caption, hashtags, utm_link)
            )
            return cursor.lastrowid

    def get_pending_social_posts(
        self,
        platform: str | None = None
    ) -> list[dict[str, Any]]:
        """Get pending social posts for approval/posting."""
        with self.connection() as conn:
            query = "SELECT * FROM social_posts WHERE status = 'pending'"
            params = []

            if platform:
                query += " AND platform = ?"
                params.append(platform)

            query += " ORDER BY created_at"

            cursor = conn.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    # =========================================================================
    # Metrics Operations
    # =========================================================================

    def record_daily_metrics(self) -> None:
        """Calculate and record daily metrics."""
        with self.connection() as conn:
            today = datetime.now().strftime('%Y-%m-%d')

            # Get metrics
            total_subs = conn.execute(
                "SELECT COUNT(*) FROM subscribers WHERE status = 'active'"
            ).fetchone()[0]

            new_subs = conn.execute(
                "SELECT COUNT(*) FROM subscribers WHERE DATE(subscribed_at) = ?",
                (today,)
            ).fetchone()[0]

            surveys = conn.execute(
                "SELECT COUNT(*) FROM subscribers WHERE DATE(survey_completed_at) = ?",
                (today,)
            ).fetchone()[0]

            hot_leads = conn.execute(
                "SELECT COUNT(*) FROM hot_leads WHERE DATE(created_at) = ?",
                (today,)
            ).fetchone()[0]

            sponsor_summary = self.get_sponsor_summary()

            # Insert or update
            conn.execute(
                """
                INSERT OR REPLACE INTO daily_metrics
                (date, total_subscribers, new_subscribers, surveys_completed,
                 hot_leads_generated, active_sponsors, sponsor_revenue)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (today, total_subs, new_subs, surveys, hot_leads,
                 sponsor_summary['active_count'], sponsor_summary['active_revenue'])
            )

    def get_metrics_for_report(self, days: int = 7) -> dict[str, Any]:
        """Get metrics for the daily report."""
        with self.connection() as conn:
            # Subscriber growth
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM subscribers WHERE status = 'active') as total,
                    (SELECT COUNT(*) FROM subscribers
                     WHERE subscribed_at >= datetime('now', ?)) as new_this_period
                """,
                (f'-{days} days',)
            ).fetchone()

            metrics = {
                'total_subscribers': row['total'],
                'new_this_period': row['new_this_period'],
            }

            # Recent newsletter stats
            row = conn.execute(
                """
                SELECT AVG(open_rate) as avg_open, AVG(click_rate) as avg_click
                FROM newsletters
                WHERE sent_at >= datetime('now', ?)
                """,
                (f'-{days} days',)
            ).fetchone()

            metrics['avg_open_rate'] = row['avg_open'] or 0
            metrics['avg_click_rate'] = row['avg_click'] or 0

            # Survey completion
            row = conn.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE survey_completed = 1) as completed,
                    COUNT(*) as total
                FROM subscribers WHERE status = 'active'
                """
            ).fetchone()
            metrics['survey_completion_rate'] = (
                (row['completed'] / row['total'] * 100) if row['total'] > 0 else 0
            )

            # Hot leads
            row = conn.execute(
                """
                SELECT
                    COUNT(*) FILTER (WHERE created_at >= datetime('now', ?)) as this_period,
                    COUNT(*) FILTER (WHERE status = 'fed_to_pipeline') as fed
                FROM hot_leads
                """,
                (f'-{days} days',)
            ).fetchone()
            metrics['hot_leads_this_period'] = row['this_period']
            metrics['hot_leads_fed'] = row['fed']

            # Sponsor summary
            metrics['sponsors'] = self.get_sponsor_summary()

            return metrics

    # =========================================================================
    # Scraper Run Logging
    # =========================================================================

    def log_scraper_start(self, scraper_name: str) -> int:
        """Log the start of a scraper run."""
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO scraper_runs (scraper_name, started_at, status)
                VALUES (?, ?, 'running')
                """,
                (scraper_name, datetime.now().isoformat())
            )
            return cursor.lastrowid

    def log_scraper_end(
        self,
        run_id: int,
        status: str,
        items_scraped: int = 0,
        items_added: int = 0,
        error_message: str | None = None
    ) -> None:
        """Log the end of a scraper run."""
        with self.connection() as conn:
            started_at = conn.execute(
                "SELECT started_at FROM scraper_runs WHERE id = ?",
                (run_id,)
            ).fetchone()

            duration = None
            if started_at:
                start = datetime.fromisoformat(started_at[0])
                duration = (datetime.now() - start).total_seconds()

            conn.execute(
                """
                UPDATE scraper_runs SET
                    completed_at = ?,
                    status = ?,
                    items_scraped = ?,
                    items_added = ?,
                    error_message = ?,
                    duration_seconds = ?
                WHERE id = ?
                """,
                (datetime.now().isoformat(), status, items_scraped,
                 items_added, error_message, duration, run_id)
            )

    # =========================================================================
    # Webhook Event Logging
    # =========================================================================

    def log_webhook_event(
        self,
        source: str,
        event_type: str,
        payload: str
    ) -> int:
        """Log a webhook event."""
        with self.connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO webhook_events (source, event_type, payload)
                VALUES (?, ?, ?)
                """,
                (source, event_type, payload)
            )
            return cursor.lastrowid

    def mark_webhook_processed(
        self,
        event_id: int,
        error_message: str | None = None
    ) -> None:
        """Mark a webhook event as processed."""
        with self.connection() as conn:
            conn.execute(
                """
                UPDATE webhook_events SET
                    processed = 1,
                    processed_at = ?,
                    error_message = ?
                WHERE id = ?
                """,
                (datetime.now().isoformat(), error_message, event_id)
            )
