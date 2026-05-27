"""
Base scraper class for The 559 Newsletter.
"""

import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, Page, Playwright, sync_playwright

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.database import DatabaseManager
from utils.logging_setup import get_logger
from utils.date_helpers import (
    parse_date,
    format_date_iso,
    format_date_display,
    calculate_expiration,
    is_past_date,
    validate_event_date,
    validate_news_date,
    clean_date_prefix,
)


# =============================================================================
# CONTENT FILTERING - Reject crime, politics, and non-local content
# =============================================================================

# Crime and emergency keywords - ALWAYS reject
CRIME_KEYWORDS = [
    'missing', 'deputies', 'police', 'arrested', 'shooting', 'stabbing',
    'murder', 'homicide', 'robbery', 'assault', 'suspect', 'victim',
    'fatal', 'killed', 'death', 'dead', 'crash', 'accident', 'fire',
    'arson', 'theft', 'burglary', 'warrant', 'fugitive', 'manhunt',
    'amber alert', 'have you seen', 'investigation', 'crime', 'fraud',
    'dui', 'hit and run', 'hit-and-run', 'inmate', 'prison', 'jail',
    'bail', 'sentenced', 'convicted', 'indicted', 'felony', 'misdemeanor',
    'domestic violence', 'sexual assault', 'child abuse', 'kidnap',
    'drug bust', 'overdose', 'fentanyl', 'meth', 'carjack', 'armed',
    'body found', 'coroner', 'autopsy', 'hospitalized', 'critical condition',
]

# Politics keywords - ALWAYS reject
POLITICS_KEYWORDS = [
    'trump', 'biden', 'republican', 'democrat', 'congress', 'senate',
    'governor', 'legislation', 'political', 'election', 'ballot',
    'partisan', 'liberal', 'conservative', 'gop', 'dnc', 'rnc',
    'supreme court', 'pardon', 'impeach', 'executive order', 'white house',
    'capitol', 'lawmakers', 'bipartisan', 'filibuster', 'veto',
]

# Non-local keywords - reject ONLY if no Fresno/Valley connection
NON_LOCAL_KEYWORDS = [
    'nyc', 'new york', 'los angeles', 'hollywood', 'washington dc',
    'premiere held in', 'nationwide', 'across the country', 'national',
    'chicago', 'miami', 'seattle', 'boston', 'atlanta', 'denver',
    'san francisco', 'las vegas', 'phoenix',
]

# Local area cities we ACCEPT
LOCAL_CITIES = [
    'fresno', 'clovis', 'madera', 'sanger', 'selma', 'reedley', 'kerman',
    'kingsburg', 'fowler', 'parlier', 'orange cove', 'coalinga', 'mendota',
    'firebaugh', 'huron', 'san joaquin', 'central valley', 'the valley',
    'tower district', 'fig garden', 'old town clovis', 'river park',
]

# Cities that are too far - reject unless directly relevant to Fresno
DISTANT_CITIES = [
    'hanford', 'bakersfield', 'stockton', 'modesto', 'merced', 'visalia',
    'tulare', 'porterville', 'delano', 'lemoore',
]

# Word-boundary regex patterns for the keyword lists above. Substring matching
# (`"fire" in "Mrs Doubtfire"`) caused real false positives — movie titles and
# business names like "Doubtfire", "Campfire", "Firehouse Subs" were rejected
# as crime/emergency content. Word boundaries (\b) only match the keyword as
# a standalone token. Non-local/local-city lists keep substring semantics for
# now since "fresno" etc. are unlikely to cause false matches.
_CRIME_PATTERNS = [
    (kw, re.compile(rf"\b{re.escape(kw)}\b", re.IGNORECASE))
    for kw in CRIME_KEYWORDS
]
_POLITICS_PATTERNS = [
    (kw, re.compile(rf"\b{re.escape(kw)}\b", re.IGNORECASE))
    for kw in POLITICS_KEYWORDS
]



def should_exclude_content(
    title: str,
    description: str | None = None,
    source_url: str | None = None,
    logger=None
) -> tuple[bool, str]:
    """
    Check if content should be excluded based on keywords and location.

    Args:
        title: Content title
        description: Content description (optional)
        source_url: Source URL (optional)
        logger: Logger instance for recording rejections

    Returns:
        Tuple of (should_exclude: bool, reason: str)
    """
    # Combine all text for checking
    combined = f"{title} {description or ''} {source_url or ''}".lower()

    # Check crime keywords (word-boundary match — see _CRIME_PATTERNS)
    for keyword, pattern in _CRIME_PATTERNS:
        if pattern.search(combined):
            reason = f"Crime/emergency content: '{keyword}'"
            if logger:
                logger.debug(f"REJECTED: {title[:60]} - {reason}")
            return (True, reason)

    # Check politics keywords (word-boundary match — see _POLITICS_PATTERNS)
    for keyword, pattern in _POLITICS_PATTERNS:
        if pattern.search(combined):
            reason = f"Political content: '{keyword}'"
            if logger:
                logger.debug(f"REJECTED: {title[:60]} - {reason}")
            return (True, reason)

    # Check if it's local content
    is_local = any(city in combined for city in LOCAL_CITIES)

    # Check non-local keywords (only reject if NOT local)
    if not is_local:
        for keyword in NON_LOCAL_KEYWORDS:
            if keyword in combined:
                reason = f"Non-local content: '{keyword}' with no Fresno connection"
                if logger:
                    logger.debug(f"REJECTED: {title[:60]} - {reason}")
                return (True, reason)

    # Check distant cities (only reject if NOT local)
    if not is_local:
        for city in DISTANT_CITIES:
            if city in combined:
                reason = f"Content about distant city: '{city}'"
                if logger:
                    logger.debug(f"REJECTED: {title[:60]} - {reason}")
                return (True, reason)

    # Content passed all filters
    return (False, "")


@dataclass
class ScrapedItem:
    """Represents a single scraped content item."""
    title: str
    source: str
    category: str  # event, home, real_estate, business, weather, deal, news
    description: str | None = None
    event_date: str | None = None  # Original date string for display
    event_date_parsed: datetime | None = None  # Parsed datetime for filtering
    expires_at: str | None = None  # ISO date string when content expires
    location: str | None = None
    url: str | None = None
    homeowner_relevance_score: int = 5
    raw_data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        d = asdict(self)
        # Convert datetime to ISO string
        if d.get('event_date_parsed'):
            d['event_date_parsed'] = d['event_date_parsed'].isoformat()
        return d


class BaseScraper(ABC):
    """
    Abstract base class for all scrapers.

    Provides common functionality:
    - Playwright browser management
    - Database connection
    - Logging
    - Rate limiting
    - Error handling
    """

    def __init__(
        self,
        headless: bool = True,
        slow_mo: int = 100,
        timeout: int = 30000,
        delay_seconds: float = 2.0
    ):
        """
        Initialize the scraper.

        Args:
            headless: Run browser in headless mode
            slow_mo: Slow down operations by this many ms
            timeout: Default timeout for operations in ms
            delay_seconds: Delay between requests
        """
        self.headless = headless
        self.slow_mo = slow_mo
        self.timeout = timeout
        self.delay_seconds = delay_seconds

        self.logger = get_logger(f'scraper.{self.name}')
        self.db = DatabaseManager()

        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique identifier for this scraper."""
        pass

    @property
    @abstractmethod
    def source_url(self) -> str:
        """Base URL for this scraper."""
        pass

    @abstractmethod
    def scrape(self) -> list[ScrapedItem]:
        """
        Execute the scraping logic.

        Returns:
            List of scraped items
        """
        pass

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """
        Calculate local relevance score for an item.

        Override in subclasses for source-specific logic.

        Args:
            item: The scraped item

        Returns:
            Score from 0-10
        """
        score = 5  # Base score

        # Keywords that increase relevance
        high_relevance = [
            'event', 'festival', 'concert', 'food', 'restaurant', 'opening',
            'family', 'community', 'neighbor', 'local', 'fresno', 'clovis',
            'valley', 'free', 'market', 'park', 'downtown',
            'home', 'garden', 'improvement'
        ]

        # Keywords that decrease relevance
        low_relevance = [
            'political', 'protest', 'crime', 'arrest', 'shooting',
            'court', 'sentenced'
        ]

        text = f"{item.title} {item.description or ''}".lower()

        for keyword in high_relevance:
            if keyword in text:
                score += 1

        for keyword in low_relevance:
            if keyword in text:
                score -= 2

        return max(0, min(10, score))

    def start_browser(self) -> Page:
        """
        Start the Playwright browser and return a new page.

        Returns:
            Playwright Page object
        """
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.launch(
            headless=self.headless,
            slow_mo=self.slow_mo
        )
        context = self._browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()
        page.set_default_timeout(self.timeout)
        return page

    def stop_browser(self) -> None:
        """Stop the Playwright browser."""
        if self._browser:
            self._browser.close()
            self._browser = None
        if self._playwright:
            self._playwright.stop()
            self._playwright = None

    def wait(self) -> None:
        """Wait between requests to be respectful."""
        time.sleep(self.delay_seconds)

    def run(self) -> dict[str, Any]:
        """
        Run the scraper with full logging, date validation, and database integration.

        Returns:
            Summary of scraper run
        """
        run_id = self.db.log_scraper_start(self.name)
        self.logger.info(f"Starting scraper: {self.name}")

        items_scraped = 0
        items_added = 0
        items_skipped_past = 0
        items_skipped_dup = 0
        items_skipped_filtered = 0
        error_message = None

        try:
            items = self.scrape()
            items_scraped = len(items)

            for item in items:
                # Clean time prefixes from title (e.g., "10:30a")
                item.title = clean_date_prefix(item.title)

                # CONTENT FILTER: Check for crime, politics, non-local content
                should_exclude, reason = should_exclude_content(
                    title=item.title,
                    description=item.description,
                    source_url=item.url,
                    logger=self.logger
                )
                if should_exclude:
                    self.logger.info(f"Filtered out: {item.title[:50]}... ({reason})")
                    items_skipped_filtered += 1
                    continue

                # Parse and validate event date
                if item.event_date and not item.event_date_parsed:
                    item.event_date_parsed = parse_date(item.event_date)

                # Validate dates: skip past events
                if item.category == 'event' and item.event_date_parsed:
                    if not validate_event_date(item.event_date_parsed, item.title):
                        self.logger.debug(f"Skipping past event: {item.title}")
                        items_skipped_past += 1
                        continue

                # Validate dates: skip old news (identified by source containing 'news')
                if 'news' in item.source.lower() and item.event_date_parsed:
                    if not validate_news_date(item.event_date_parsed, max_age_days=7):
                        self.logger.debug(f"Skipping old news: {item.title}")
                        items_skipped_past += 1
                        continue

                # Calculate expiration if not already set
                if not item.expires_at:
                    item.expires_at = calculate_expiration(
                        content_type=item.category,
                        event_date=item.event_date_parsed
                    )

                # Calculate relevance score if at default
                if item.homeowner_relevance_score == 5:
                    item.homeowner_relevance_score = self.calculate_relevance_score(item)

                # Add to database (with deduplication)
                try:
                    result = self.db.add_content(
                        source=item.source,
                        title=item.title,
                        description=item.description,
                        event_date=item.event_date,
                        event_date_parsed=format_date_iso(item.event_date_parsed),
                        location=item.location,
                        url=item.url,
                        category=item.category,
                        relevance_score=item.homeowner_relevance_score,
                        expires_at=item.expires_at,
                        raw_data=json.dumps(item.raw_data) if item.raw_data else None,
                        skip_duplicates=True
                    )
                    if result:
                        items_added += 1
                    else:
                        items_skipped_dup += 1
                except Exception as e:
                    self.logger.warning(f"Failed to add item '{item.title}': {e}")

            status = 'success'
            self.logger.info(
                f"Scraper completed: {items_scraped} scraped, {items_added} added, "
                f"{items_skipped_past} skipped (past), {items_skipped_dup} skipped (dup), "
                f"{items_skipped_filtered} filtered (crime/politics/non-local)"
            )

        except Exception as e:
            status = 'failed'
            error_message = str(e)
            self.logger.error(f"Scraper failed: {e}", exc_info=True)

        finally:
            self.stop_browser()
            self.db.log_scraper_end(
                run_id=run_id,
                status=status,
                items_scraped=items_scraped,
                items_added=items_added,
                error_message=error_message
            )

        return {
            'scraper': self.name,
            'status': status,
            'items_scraped': items_scraped,
            'items_added': items_added,
            'items_skipped_past': items_skipped_past,
            'items_skipped_dup': items_skipped_dup,
            'items_skipped_filtered': items_skipped_filtered,
            'error': error_message
        }

    def save_to_json(self, items: list[ScrapedItem], output_dir: Path | str | None = None) -> Path:
        """
        Save scraped items to a JSON file.

        Args:
            items: List of scraped items
            output_dir: Optional output directory

        Returns:
            Path to saved file
        """
        output_dir = Path(output_dir) if output_dir else Path.home() / "local-newsletter" / "data"
        output_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{self.name}_{timestamp}.json"
        output_path = output_dir / filename

        output = {
            'source': self.name,
            'scraped_at': datetime.now().isoformat(),
            'items': [item.to_dict() for item in items]
        }

        with open(output_path, 'w') as f:
            json.dump(output, f, indent=2)

        self.logger.info(f"Saved {len(items)} items to {output_path}")
        return output_path
