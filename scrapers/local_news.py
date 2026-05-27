"""
Local News RSS Scraper

Fetches local news from ABC30 (KFSN-TV Fresno) RSS feed.
No browser needed — uses requests + standard library XML parsing.
"""

import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any

import requests as http_requests

from .base import BaseScraper, ScrapedItem


class LocalNewsScraper(BaseScraper):
    """Scraper for local news RSS feeds (ABC30 Fresno)."""

    RSS_FEEDS = [
        {
            'name': 'ABC30 Fresno',
            'url': 'https://abc30.com/feed/',
            'source_tag': 'abc30',
        },
    ]

    # Skip articles that are primarily about crime/violence
    # (not the vibe for a community newsletter)
    SKIP_KEYWORDS = [
        'shooting', 'murder', 'homicide', 'killed', 'stabbing',
        'arrested', 'sentenced', 'robbery', 'assault', 'fatal',
        'crash', 'dead', 'death toll', 'suspect', 'guilty',
        'hit by', 'struck by', 'injured', 'victim', 'gun',
        'chase', 'manhunt', 'missing person', 'body found',
    ]

    # Boost articles about community/local life
    BOOST_KEYWORDS = [
        'community', 'event', 'festival', 'opening', 'restaurant',
        'park', 'school', 'family', 'volunteer', 'fundraiser',
        'farmers market', 'local business', 'new store', 'grand opening',
        'weather', 'traffic', 'road', 'construction', 'development',
        'fresno', 'clovis', 'tower district', 'fig garden', 'old town',
    ]

    def __init__(self, **kwargs):
        kwargs.setdefault('timeout', 30000)
        super().__init__(**kwargs)

    @property
    def name(self) -> str:
        return "local_news"

    @property
    def source_url(self) -> str:
        return "https://abc30.com/feed/"

    def scrape(self) -> list[ScrapedItem]:
        """
        Fetch and parse RSS feeds for local news.

        Returns:
            List of scraped news items
        """
        items: list[ScrapedItem] = []

        for feed_info in self.RSS_FEEDS:
            try:
                self.logger.info(f"Fetching RSS feed: {feed_info['name']}")
                feed_items = self._fetch_rss(feed_info)
                items.extend(feed_items)
                self.logger.info(f"Got {len(feed_items)} items from {feed_info['name']}")
            except Exception as e:
                self.logger.warning(f"Failed to fetch {feed_info['name']}: {e}")

        return items

    def _fetch_rss(self, feed_info: dict) -> list[ScrapedItem]:
        """Fetch and parse a single RSS feed."""
        items = []

        headers = {
            'User-Agent': 'The559Newsletter/1.0 (local community newsletter)',
        }

        resp = http_requests.get(feed_info['url'], headers=headers, timeout=20)
        resp.raise_for_status()

        root = ET.fromstring(resp.content)

        # Standard RSS 2.0: root > channel > item
        channel = root.find('channel')
        if channel is None:
            self.logger.warning("No <channel> element in RSS feed")
            return items

        for item_el in channel.findall('item'):
            try:
                parsed = self._parse_rss_item(item_el, feed_info)
                if parsed:
                    items.append(parsed)
            except Exception as e:
                self.logger.debug(f"Error parsing RSS item: {e}")
                continue

        return items

    def _parse_rss_item(self, item_el: ET.Element, feed_info: dict) -> ScrapedItem | None:
        """Parse a single RSS <item> element."""
        title = (item_el.findtext('title') or '').strip()
        if not title:
            return None

        # Check skip keywords
        title_lower = title.lower()
        description_text = (item_el.findtext('description') or '').strip()
        combined_lower = f"{title_lower} {description_text.lower()}"

        if any(kw in combined_lower for kw in self.SKIP_KEYWORDS):
            self.logger.debug(f"Skipping crime/violence article: {title[:60]}")
            return None

        # Clean description (remove HTML tags)
        description = self._strip_html(description_text)
        if description:
            description = description[:500]

        link = (item_el.findtext('link') or '').strip()
        pub_date = (item_el.findtext('pubDate') or '').strip()

        # Parse categories
        categories = []
        for cat_el in item_el.findall('category'):
            if cat_el.text:
                categories.append(cat_el.text.strip().lower())

        # Determine content category
        category = 'event'  # Default — "event" is the catch-all in the schema
        if any(c in categories for c in ['business', 'economy', 'money']):
            category = 'business'
        elif any(c in categories for c in ['real estate', 'housing']):
            category = 'real_estate'
        elif any(c in categories for c in ['weather', 'climate']):
            category = 'weather'

        # Check if it's local (Fresno/Clovis/Valley area)
        local_indicators = ['fresno', 'clovis', 'madera', 'central valley', '559', 'valley']
        is_local = any(ind in combined_lower for ind in local_indicators)

        # Skip national/international news with no local angle
        national_indicators = ['president', 'congress', 'white house', 'supreme court', 'national']
        is_national = any(ind in combined_lower for ind in national_indicators) and not is_local

        if is_national:
            self.logger.debug(f"Skipping national news: {title[:60]}")
            return None

        # Parse the publication date
        from utils.date_helpers import parse_date
        parsed_date = parse_date(pub_date)

        return ScrapedItem(
            title=title,
            source=f"{self.name}_{feed_info['source_tag']}",
            category='event',  # Use 'event' as news category until schema updated
            description=description,
            event_date=pub_date,
            event_date_parsed=parsed_date,
            location="Fresno, CA",
            url=link,
            raw_data={
                'categories': categories,
                'is_local': is_local,
                'feed': feed_info['name'],
            }
        )

    def _strip_html(self, text: str) -> str:
        """Remove HTML tags from text."""
        import re
        clean = re.sub(r'<[^>]+>', '', text)
        clean = re.sub(r'\s+', ' ', clean)
        return clean.strip()

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance for local news items."""
        score = 4  # Lower base — news is less relevant than events

        text = f"{item.title} {item.description or ''}".lower()
        raw = item.raw_data or {}

        # Boost for local content
        if raw.get('is_local'):
            score += 2

        for keyword in self.BOOST_KEYWORDS:
            if keyword in text:
                score += 1

        # Cap at 10
        return max(0, min(10, score))


if __name__ == "__main__":
    scraper = LocalNewsScraper()
    result = scraper.run()
    print(f"Result: {result}")
