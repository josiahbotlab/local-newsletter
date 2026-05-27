"""
Date Helpers for The 559 Newsletter

Utilities for date parsing, validation, expiration calculation,
and seasonal context awareness.
"""

import re
from datetime import datetime, timedelta
from typing import Tuple


def parse_date(date_str: str | None) -> datetime | None:
    """
    Parse a date string into a datetime object.
    Handles various formats commonly seen in scraped content.

    Args:
        date_str: Date string to parse

    Returns:
        datetime object or None if unparseable
    """
    if not date_str:
        return None

    date_str = str(date_str).strip()

    # Common date patterns to try
    patterns = [
        # ISO formats
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
        # US formats
        "%m/%d/%Y",
        "%m/%d/%y",
        "%m-%d-%Y",
        "%m-%d-%y",
        # Long formats
        "%B %d, %Y",
        "%b %d, %Y",
        "%A, %B %d, %Y",
        "%a, %b %d, %Y",
        # RSS/HTTP date format
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S %Z",
        # Event-style
        "%A, %B %d",
        "%B %d",
        "%b %d",
    ]

    for pattern in patterns:
        try:
            parsed = datetime.strptime(date_str, pattern)
            # If year is missing, assume current year (or next year if date has passed)
            if parsed.year == 1900:
                now = datetime.now()
                parsed = parsed.replace(year=now.year)
                # If the date is more than 2 months in the past, assume next year
                if parsed < now - timedelta(days=60):
                    parsed = parsed.replace(year=now.year + 1)
            return parsed
        except ValueError:
            continue

    # Try extracting date from text (e.g., "Saturday, February 8 at 7:00 PM")
    month_pattern = r'(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(\d{4}))?'
    match = re.search(month_pattern, date_str, re.IGNORECASE)
    if match:
        month_str, day_str, year_str = match.groups()
        try:
            month_fmt = "%B" if len(month_str) > 3 else "%b"
            date_part = f"{month_str} {day_str}"
            if year_str:
                date_part += f", {year_str}"
                parsed = datetime.strptime(date_part, f"{month_fmt} %d, %Y")
            else:
                parsed = datetime.strptime(date_part, f"{month_fmt} %d")
                now = datetime.now()
                parsed = parsed.replace(year=now.year)
                if parsed < now - timedelta(days=60):
                    parsed = parsed.replace(year=now.year + 1)
            return parsed
        except ValueError:
            pass

    return None


def format_date_iso(dt: datetime | None) -> str | None:
    """Format datetime as ISO date string for SQLite storage."""
    if not dt:
        return None
    return dt.strftime("%Y-%m-%d")


def format_date_display(dt: datetime | None) -> str:
    """Format datetime for display in newsletter (e.g., 'Saturday, Feb 8')."""
    if not dt:
        return "TBA"
    return dt.strftime("%A, %b %d")


def format_datetime_display(dt: datetime | None) -> str:
    """Format datetime with time for display (e.g., 'Sat, Feb 8 at 7:00 PM')."""
    if not dt:
        return "TBA"
    if dt.hour == 0 and dt.minute == 0:
        return dt.strftime("%a, %b %d")
    return dt.strftime("%a, %b %d at %-I:%M %p")


def is_past_date(dt: datetime | None) -> bool:
    """Check if a date is in the past (before today)."""
    if not dt:
        return False  # Unknown dates are not considered past
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    # Handle timezone-aware vs naive comparison
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt < today


def is_future_date(dt: datetime | None, days_ahead: int = 0) -> bool:
    """Check if a date is in the future (after today + days_ahead)."""
    if not dt:
        return True  # Unknown dates are considered future
    cutoff = datetime.now() + timedelta(days=days_ahead)
    return dt > cutoff


def is_within_days(dt: datetime | None, days: int) -> bool:
    """Check if a date is within the next N days."""
    if not dt:
        return True  # Unknown dates are included
    now = datetime.now()
    return now <= dt <= now + timedelta(days=days)


def is_recent(dt: datetime | None, days: int = 7) -> bool:
    """Check if a date is within the last N days."""
    if not dt:
        return False
    now = datetime.now()
    return now - timedelta(days=days) <= dt <= now


def calculate_expiration(
    content_type: str,
    event_date: datetime | None = None,
    scraped_at: datetime | None = None
) -> str:
    """
    Calculate when content should expire based on type.

    Args:
        content_type: Type of content (event, news, restaurant, weather, etc.)
        event_date: For events, the date of the event
        scraped_at: When the content was scraped (defaults to now)

    Returns:
        ISO date string for expires_at
    """
    scraped_at = scraped_at or datetime.now()

    if content_type == 'event':
        if event_date:
            # Expire the day after the event
            return format_date_iso(event_date + timedelta(days=1))
        else:
            # No date known — expire in 14 days
            return format_date_iso(scraped_at + timedelta(days=14))

    elif content_type == 'weather':
        # Weather expires same day
        return format_date_iso(scraped_at)

    elif content_type == 'news':
        # News expires after 7 days
        return format_date_iso(scraped_at + timedelta(days=7))

    elif content_type in ('restaurant', 'business', 'deal'):
        # Business/restaurant openings last 30 days
        return format_date_iso(scraped_at + timedelta(days=30))

    elif content_type == 'real_estate':
        # Real estate market info lasts 14 days
        return format_date_iso(scraped_at + timedelta(days=14))

    else:
        # Default: 14 days
        return format_date_iso(scraped_at + timedelta(days=14))


def get_season(dt: datetime | None = None) -> str:
    """Get the season for a date (default: now)."""
    dt = dt or datetime.now()
    month = dt.month

    if month in [12, 1, 2]:
        return "winter"
    elif month in [3, 4, 5]:
        return "spring"
    elif month in [6, 7, 8]:
        return "summer"
    else:
        return "fall"


def get_season_context(dt: datetime | None = None) -> Tuple[str, str]:
    """
    Get season and local context for the Central Valley.

    Args:
        dt: Date to check (default: now)

    Returns:
        Tuple of (season, context_description)
    """
    dt = dt or datetime.now()
    month = dt.month

    if month in [12, 1, 2]:
        return (
            "winter",
            "Tule fog season, cozy indoor activities, holiday aftermath"
        )
    elif month in [3, 4, 5]:
        return (
            "spring",
            "Blossom Trail, warming up, outdoor events returning"
        )
    elif month in [6, 7, 8]:
        return (
            "summer",
            "Triple digits, water parks, evening events, Big Fresno Fair prep"
        )
    else:
        return (
            "fall",
            "Big Fresno Fair, cooling down, football season, harvest"
        )


def get_current_date_context() -> dict:
    """
    Get full date context for newsletter generation.

    Returns:
        Dictionary with date strings and season info for prompt injection
    """
    now = datetime.now()
    season, season_context = get_season_context(now)

    return {
        "today": now,
        "current_date_str": now.strftime("%A, %B %d, %Y"),
        "current_week_str": f"Week of {now.strftime('%B %d')}",
        "current_month": now.strftime("%B"),
        "current_year": now.year,
        "season": season,
        "season_context": season_context,
        "day_of_week": now.strftime("%A"),
        "is_weekend": now.weekday() >= 5,
    }


def get_relative_day_label(dt: datetime | None) -> str:
    """
    Get a relative label for a date (Today, Tomorrow, This Saturday, etc.)

    Args:
        dt: The datetime to label

    Returns:
        Relative label string
    """
    if not dt:
        return ""

    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    target = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    diff = (target - today).days

    if diff == 0:
        return "Today"
    elif diff == 1:
        return "Tomorrow"
    elif diff == -1:
        return "Yesterday"
    elif 2 <= diff <= 6:
        return f"This {dt.strftime('%A')}"
    elif 7 <= diff <= 13:
        return f"Next {dt.strftime('%A')}"
    else:
        return dt.strftime("%A, %b %d")


def validate_event_date(event_date: datetime | None, title: str = "") -> bool:
    """
    Validate that an event date is acceptable for inclusion.

    Rules:
    - Past dates are rejected
    - Dates more than 90 days in the future are flagged as suspicious

    Args:
        event_date: The event's date
        title: Event title (for logging)

    Returns:
        True if the date is valid for inclusion
    """
    if not event_date:
        return True  # Unknown dates pass (will be handled elsewhere)

    now = datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    # Handle timezone-aware vs naive comparison
    if event_date.tzinfo is not None:
        event_date = event_date.replace(tzinfo=None)

    # Reject past events
    if event_date < today:
        return False

    # Accept events within 90 days
    if event_date <= now + timedelta(days=90):
        return True

    # Events more than 90 days out are accepted but could be flagged
    return True


def validate_news_date(pub_date: datetime | None, max_age_days: int = 7) -> bool:
    """
    Validate that a news item is recent enough.

    Args:
        pub_date: Publication date
        max_age_days: Maximum age in days (default 7)

    Returns:
        True if the news is recent enough
    """
    if not pub_date:
        return False  # Unknown pub dates for news should be rejected

    cutoff = datetime.now() - timedelta(days=max_age_days)

    # Handle timezone-aware vs naive comparison
    if pub_date.tzinfo is not None:
        pub_date = pub_date.replace(tzinfo=None)

    return pub_date >= cutoff


def clean_date_prefix(title: str) -> str:
    """
    Remove time prefixes from event titles (e.g., '10:30a' prefix).

    Args:
        title: Original title

    Returns:
        Cleaned title
    """
    # Pattern: starts with time like "10:30a" or "7:00PM"
    pattern = r'^(\d{1,2}:\d{2}\s*[apAP][mM]?)\s*'
    return re.sub(pattern, '', title).strip()


# Month name to number mapping for validation
MONTHS = {
    'january': 1, 'february': 2, 'march': 3, 'april': 4,
    'may': 5, 'june': 6, 'july': 7, 'august': 8,
    'september': 9, 'october': 10, 'november': 11, 'december': 12,
    'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'jun': 6,
    'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12
}


def contains_past_date_reference(text: str) -> bool:
    """
    Check if text contains references to dates that have passed.
    Useful for quality checking generated content.

    Args:
        text: Text to check

    Returns:
        True if past date references found
    """
    now = datetime.now()
    current_month = now.month
    current_day = now.day

    # Pattern: "January 15" or "Jan 15" style dates
    pattern = r'\b(January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})(?:st|nd|rd|th)?\b'

    for match in re.finditer(pattern, text, re.IGNORECASE):
        month_name = match.group(1).lower()
        day = int(match.group(2))

        if month_name in MONTHS:
            month = MONTHS[month_name]

            # Check if this date is in the past
            if month < current_month:
                return True
            elif month == current_month and day < current_day:
                return True

    return False


def contains_holiday_reference_out_of_season(text: str) -> bool:
    """
    Check if text contains holiday references outside their season.

    Args:
        text: Text to check

    Returns:
        True if out-of-season holiday references found
    """
    now = datetime.now()
    month = now.month
    text_lower = text.lower()

    # Christmas/New Year outside Nov-Jan
    if month not in [11, 12, 1]:
        if any(term in text_lower for term in ['christmas', 'new year', 'nye', 'xmas']):
            return True

    # Halloween outside Sep-Oct
    if month not in [9, 10]:
        if 'halloween' in text_lower:
            return True

    # Valentine's outside Jan-Feb
    if month not in [1, 2]:
        if "valentine" in text_lower:
            return True

    # 4th of July outside June-July
    if month not in [6, 7]:
        if any(term in text_lower for term in ['4th of july', 'fourth of july', 'independence day']):
            return True

    return False
