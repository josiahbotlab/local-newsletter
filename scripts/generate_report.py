#!/usr/bin/env python3
"""
Daily Report Generator

Generates newsletter metrics for integration with existing daily report.
Outputs formatted text that can be appended to the AI Outreach Machine report.
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.logging_setup import setup_logging
from utils.database import DatabaseManager
from api.lead_scorer import LeadScorer


def generate_newsletter_report(days: int = 7) -> str:
    """
    Generate newsletter metrics section for daily report.

    Args:
        days: Look back period for metrics

    Returns:
        Formatted report string
    """
    db = DatabaseManager()
    scorer = LeadScorer()

    # Gather metrics
    metrics = db.get_metrics_for_report(days)
    scoring = scorer.get_scoring_summary()
    sponsor_summary = db.get_sponsor_summary()

    # Get recent newsletter stats
    with db.connection() as conn:
        recent_newsletters = conn.execute(
            """
            SELECT subject, sent_at, open_rate, click_rate, subscriber_count
            FROM newsletters
            WHERE sent_at IS NOT NULL
            ORDER BY sent_at DESC
            LIMIT 3
            """
        ).fetchall()

        # Hot leads this week
        week_ago = (datetime.now() - timedelta(days=7)).isoformat()
        hot_leads_week = conn.execute(
            """
            SELECT COUNT(*) as total,
                   COUNT(*) FILTER (WHERE status = 'fed_to_pipeline') as fed
            FROM hot_leads
            WHERE created_at >= ?
            """,
            (week_ago,)
        ).fetchone()

    # Format report
    report = []
    report.append("")
    report.append("=" * 50)
    report.append("THE 559 NEWSLETTER METRICS")
    report.append("=" * 50)
    report.append("")

    # Subscriber stats
    report.append(f"Subscribers: {metrics['total_subscribers']:,} (+{metrics['new_this_period']} this week)")

    # Open/click rates
    if recent_newsletters:
        avg_open = sum(n['open_rate'] or 0 for n in recent_newsletters) / len(recent_newsletters)
        avg_click = sum(n['click_rate'] or 0 for n in recent_newsletters) / len(recent_newsletters)
        report.append(f"Open Rate: {avg_open:.1f}% (7-day avg)")
        report.append(f"CTR: {avg_click:.1f}%")
    else:
        report.append("Open Rate: No recent sends")
        report.append("CTR: N/A")

    # Survey completion
    report.append(f"Survey Completion: {metrics['survey_completion_rate']:.0f}%")

    report.append("")
    report.append("Hot Leads Generated: {} this week".format(
        hot_leads_week['total'] if hot_leads_week else 0
    ))
    report.append("  - {} fed to B2C pipeline".format(
        hot_leads_week['fed'] if hot_leads_week else 0
    ))
    report.append("  - {} pending review".format(
        (hot_leads_week['total'] or 0) - (hot_leads_week['fed'] or 0) if hot_leads_week else 0
    ))

    report.append("")
    report.append("Sponsor Pipeline:")
    report.append(f"  - Active: {sponsor_summary.get('active_count', 0)} (${sponsor_summary.get('active_revenue', 0):,} annual)")
    report.append(f"  - Prospect: {sponsor_summary.get('by_status', {}).get('prospect', 0)}")
    report.append(f"  - Pitched: {sponsor_summary.get('by_status', {}).get('pitched', 0)}")

    report.append("")
    report.append("Lead Score Distribution:")
    report.append(f"  - Hot (50+): {scoring['score_distribution'].get('hot', 0)}")
    report.append(f"  - Warm (30-49): {scoring['score_distribution'].get('warm', 0)}")
    report.append(f"  - Cold (<30): {scoring['score_distribution'].get('cold', 0)}")

    # Recent newsletters
    if recent_newsletters:
        report.append("")
        report.append("Recent Newsletters:")
        for nl in recent_newsletters[:3]:
            sent_date = nl['sent_at'][:10] if nl['sent_at'] else 'Draft'
            open_rate = f"{nl['open_rate']:.1f}%" if nl['open_rate'] else 'N/A'
            report.append(f"  - [{sent_date}] {nl['subject'][:40]}... ({open_rate} open)")

    report.append("")
    report.append("=" * 50)
    report.append("")

    return "\n".join(report)


def main():
    """Generate and print the newsletter report."""
    logger = setup_logging(name='report_generator')

    try:
        report = generate_newsletter_report()
        print(report)

        # Optionally save to file
        output_path = Path.home() / 'local-newsletter' / 'data' / 'daily_report.txt'
        with open(output_path, 'w') as f:
            f.write(f"Generated: {datetime.now().isoformat()}\n")
            f.write(report)

        logger.info(f"Report saved to: {output_path}")

    except Exception as e:
        logger.error(f"Report generation failed: {e}", exc_info=True)
        raise


if __name__ == "__main__":
    main()
