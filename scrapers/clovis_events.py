"""
Clovis City Events Scraper

Scrapes community events from clovisca.gov including Old Town Clovis events.
"""

from datetime import datetime
from typing import Any

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class ClovisEventScraper(BaseScraper):
    """Scraper for Clovis city events and Old Town Clovis."""

    @property
    def name(self) -> str:
        return "clovis_events"

    @property
    def source_url(self) -> str:
        return "https://cityofclovis.com/events/"

    def scrape(self) -> list[ScrapedItem]:
        """
        Scrape events from Clovis city calendar.

        Returns:
            List of scraped event items
        """
        items: list[ScrapedItem] = []
        page = self.start_browser()

        try:
            # Scrape main city events
            self.logger.info(f"Navigating to {self.source_url}")
            page.goto(self.source_url, wait_until='domcontentloaded')
            self.wait()
            items.extend(self._scrape_event_list(page))

            # Also try Old Town Clovis events if available
            old_town_urls = [
                "https://oldtownclovis.org/events",
                "https://cityofclovis.com/old-town-clovis/"
            ]

            for url in old_town_urls:
                try:
                    page.goto(url, wait_until='domcontentloaded', timeout=15000)
                    self.wait()
                    old_town_items = self._scrape_event_list(page, source_suffix="_oldtown")
                    items.extend(old_town_items)
                except Exception as e:
                    self.logger.warning(f"Could not scrape {url}: {e}")
                    continue

        except PlaywrightTimeout as e:
            self.logger.warning(f"Timeout while scraping: {e}")
        except Exception as e:
            self.logger.error(f"Error scraping Clovis events: {e}")
            raise

        return items

    def _scrape_event_list(self, page: Page, source_suffix: str = "") -> list[ScrapedItem]:
        """Extract events from page."""
        items = []

        # Try multiple selector patterns
        event_selectors = [
            '.event-item',
            '.calendar-event',
            '.tribe-events-calendar-list__event',
            'article.event',
            '.eventitem',
            '.event-card',
            '[class*="event"]',
            '.fc-event'  # FullCalendar events
        ]

        events = []
        for selector in event_selectors:
            try:
                events = page.query_selector_all(selector)
                if events:
                    self.logger.info(f"Found {len(events)} events using selector: {selector}")
                    break
            except Exception:
                continue

        if not events:
            # Try parsing structured data
            events = self._find_structured_events(page)

        for event in events[:25]:
            try:
                if isinstance(event, dict):
                    # Already parsed from structured data
                    items.append(ScrapedItem(
                        title=event.get('title', 'Untitled Event'),
                        source=f"{self.name}{source_suffix}",
                        category='event',
                        description=event.get('description'),
                        event_date=event.get('date'),
                        location=event.get('location', 'Clovis, CA'),
                        url=event.get('url')
                    ))
                else:
                    item = self._parse_event_element(event, source_suffix)
                    if item:
                        items.append(item)
            except Exception as e:
                self.logger.warning(f"Failed to parse event: {e}")
                continue

        return items

    def _find_structured_events(self, page: Page) -> list[dict]:
        """Try to find events in structured data (JSON-LD or similar)."""
        events = []

        try:
            # Look for JSON-LD
            scripts = page.query_selector_all('script[type="application/ld+json"]')
            for script in scripts:
                try:
                    import json
                    data = json.loads(script.inner_text())

                    # Handle arrays
                    if isinstance(data, list):
                        for item in data:
                            if item.get('@type') == 'Event':
                                events.append({
                                    'title': item.get('name'),
                                    'description': item.get('description'),
                                    'date': item.get('startDate'),
                                    'location': item.get('location', {}).get('name') if isinstance(item.get('location'), dict) else item.get('location'),
                                    'url': item.get('url')
                                })
                    elif data.get('@type') == 'Event':
                        events.append({
                            'title': data.get('name'),
                            'description': data.get('description'),
                            'date': data.get('startDate'),
                            'location': data.get('location', {}).get('name') if isinstance(data.get('location'), dict) else data.get('location'),
                            'url': data.get('url')
                        })

                except Exception:
                    continue

        except Exception as e:
            self.logger.debug(f"Error parsing structured data: {e}")

        return events

    def _parse_event_element(self, element: Any, source_suffix: str = "") -> ScrapedItem | None:
        """Parse a single event element."""
        try:
            # Get title
            title = None
            for sel in ['h2', 'h3', 'h4', '.event-title', '.title', 'a[class*="title"]', 'a']:
                title_el = element.query_selector(sel)
                if title_el:
                    title = title_el.inner_text().strip()
                    if title and len(title) > 3:
                        break

            if not title:
                return None

            # Skip calendar grid artifacts (day numbers, month headers, etc.)
            if title.isdigit():
                return None
            if title.upper() in (
                'JANUARY', 'FEBRUARY', 'MARCH', 'APRIL', 'MAY', 'JUNE',
                'JULY', 'AUGUST', 'SEPTEMBER', 'OCTOBER', 'NOVEMBER', 'DECEMBER',
            ):
                return None
            # Skip month+year headers like "JANUARY 2026"
            import re
            if re.match(r'^[A-Z]+ \d{4}$', title.strip()):
                return None

            # Get description
            description = None
            for sel in ['.description', '.event-description', '.excerpt', 'p']:
                desc_el = element.query_selector(sel)
                if desc_el:
                    description = desc_el.inner_text().strip()[:500]
                    break

            # Get date
            event_date = None
            for sel in ['.date', '.event-date', 'time', '[datetime]', '.start-date']:
                date_el = element.query_selector(sel)
                if date_el:
                    event_date = date_el.get_attribute('datetime') or date_el.inner_text().strip()
                    break

            # Get location
            location = "Clovis, CA"
            for sel in ['.location', '.venue', '.event-location', 'address', '.place']:
                loc_el = element.query_selector(sel)
                if loc_el:
                    loc_text = loc_el.inner_text().strip()
                    if loc_text:
                        location = loc_text
                    break

            # Get URL
            url = None
            link = element.query_selector('a')
            if link:
                href = link.get_attribute('href')
                if href:
                    if href.startswith('/'):
                        url = f"https://cityofclovis.com{href}"
                    elif href.startswith('http'):
                        url = href

            return ScrapedItem(
                title=title,
                source=f"{self.name}{source_suffix}",
                category='event',
                description=description,
                event_date=event_date,
                location=location,
                url=url
            )

        except Exception as e:
            self.logger.debug(f"Error parsing element: {e}")
            return None

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance score for Clovis events."""
        score = 7  # Clovis events tend to be family-friendly

        text = f"{item.title} {item.description or ''}".lower()

        # Old Town Clovis events are highly relevant for community
        if 'old town' in text or '_oldtown' in item.source:
            score += 1

        # High relevance keywords
        high_keywords = [
            'family', 'kids', 'children', 'farmers market', 'rodeo',
            'big hat days', 'festival', 'parade', 'concert', 'music',
            'community', 'neighborhood', 'fourth of july', 'christmas'
        ]

        for keyword in high_keywords:
            if keyword in text:
                score += 1

        # Medium relevance
        if any(k in text for k in ['workshop', 'class', 'senior', 'recreation']):
            score += 0.5

        return max(0, min(10, int(score)))


if __name__ == "__main__":
    scraper = ClovisEventScraper(headless=False)
    result = scraper.run()
    print(f"Result: {result}")
