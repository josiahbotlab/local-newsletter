"""
Fresno City Events Scraper

Scrapes community events from fresno.gov events calendar.
"""

import time
from datetime import datetime
from typing import Any

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class FresnoEventscraper(BaseScraper):
    """Scraper for Fresno city government events calendar."""

    MAX_RETRIES = 3

    def __init__(self, **kwargs):
        kwargs.setdefault('timeout', 60000)
        super().__init__(**kwargs)

    @property
    def name(self) -> str:
        return "fresno_events"

    FRESNO_SOURCES = [
        {
            'name': 'Fresno Convention Center',
            'url': 'https://fresnoconventioncenter.com',
            'location': 'Fresno Convention Center, Fresno, CA',
        },
    ]

    @property
    def source_url(self) -> str:
        return "https://fresnoconventioncenter.com"

    def scrape(self) -> list[ScrapedItem]:
        """
        Scrape events from Fresno-area event sources with retry logic.

        Returns:
            List of scraped event items
        """
        all_items: list[ScrapedItem] = []
        last_error = None

        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                page = self.start_browser()

                for source in self.FRESNO_SOURCES:
                    try:
                        self.logger.info(
                            f"Attempt {attempt}/{self.MAX_RETRIES}: {source['name']}"
                        )
                        page.goto(source['url'], wait_until='domcontentloaded', timeout=60000)
                        self.wait()

                        items = self._scrape_convention_center(page, source)
                        if not items:
                            items = self._scrape_event_list(page)
                        if not items:
                            items = self._scrape_generic(page)

                        all_items.extend(items)

                    except PlaywrightTimeout as e:
                        self.logger.warning(f"Timeout on {source['name']}: {e}")
                    except Exception as e:
                        self.logger.warning(f"Error on {source['name']}: {e}")

                if all_items:
                    self.logger.info(f"Scraped {len(all_items)} events on attempt {attempt}")
                    return all_items

                self.logger.warning(f"Attempt {attempt}: no events found")

            except Exception as e:
                last_error = e
                self.logger.warning(f"Attempt {attempt}/{self.MAX_RETRIES} failed: {e}")
            finally:
                self.stop_browser()

            if attempt < self.MAX_RETRIES:
                wait_time = attempt * 5
                self.logger.info(f"Waiting {wait_time}s before retry...")
                time.sleep(wait_time)

        if last_error:
            self.logger.error(f"All {self.MAX_RETRIES} attempts failed. Last error: {last_error}")

        return all_items

    def _scrape_convention_center(self, page: Page, source: dict) -> list[ScrapedItem]:
        """Scrape Fresno Convention Center event tiles."""
        items = []

        # Convention center uses .tiles-three-across with .slide containers
        selectors = [
            '.tiles-three-across .slide',
            '.slide',
            '[class*="tile"]',
            'article',
        ]

        events = []
        for sel in selectors:
            try:
                events = page.query_selector_all(sel)
                if events:
                    self.logger.info(f"Convention Center: found {len(events)} items with {sel}")
                    break
            except Exception:
                continue

        for event in events[:15]:
            try:
                title = None
                # Try text from link or heading
                for sel in ['a', 'h2', 'h3', '.title']:
                    el = event.query_selector(sel)
                    if el:
                        title = el.inner_text().strip()
                        if title and len(title) > 2:
                            break

                if not title:
                    continue

                url = None
                link = event.query_selector('a')
                if link:
                    href = link.get_attribute('href')
                    if href:
                        if href.startswith('/'):
                            url = f"https://fresnoconventioncenter.com{href}"
                        elif href.startswith('http'):
                            url = href

                items.append(ScrapedItem(
                    title=title,
                    source=self.name,
                    category='event',
                    location=source['location'],
                    url=url,
                    raw_data={'venue': source['name']}
                ))

            except Exception as e:
                self.logger.debug(f"Error parsing convention center event: {e}")
                continue

        return items

    def _scrape_event_list(self, page: Page) -> list[ScrapedItem]:
        """Extract events from list view."""
        items = []

        # Common selectors for event listings - adjust based on actual site structure
        event_selectors = [
            '.event-item',
            '.calendar-event',
            '.tribe-events-calendar-list__event',
            'article.event',
            '.eventitem',
            '[class*="event"]'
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
            # Try scraping from any list-like structure
            self.logger.warning("No standard event selectors found, attempting generic scrape")
            return self._scrape_generic(page)

        for event in events[:20]:  # Limit to 20 events
            try:
                item = self._parse_event_element(event, page)
                if item:
                    items.append(item)
            except Exception as e:
                self.logger.warning(f"Failed to parse event: {e}")
                continue

        return items

    def _parse_event_element(self, element: Any, page: Page) -> ScrapedItem | None:
        """Parse a single event element."""
        try:
            # Try various selectors for title
            title = None
            for sel in ['h2', 'h3', '.event-title', '.title', 'a']:
                title_el = element.query_selector(sel)
                if title_el:
                    title = title_el.inner_text().strip()
                    break

            if not title:
                return None

            # Get description
            description = None
            for sel in ['.description', '.event-description', 'p', '.excerpt']:
                desc_el = element.query_selector(sel)
                if desc_el:
                    description = desc_el.inner_text().strip()[:500]
                    break

            # Get date
            event_date = None
            for sel in ['.date', '.event-date', 'time', '[datetime]']:
                date_el = element.query_selector(sel)
                if date_el:
                    event_date = date_el.get_attribute('datetime') or date_el.inner_text().strip()
                    break

            # Get location
            location = None
            for sel in ['.location', '.venue', '.event-location', 'address']:
                loc_el = element.query_selector(sel)
                if loc_el:
                    location = loc_el.inner_text().strip()
                    break

            # Get URL
            url = None
            link = element.query_selector('a')
            if link:
                href = link.get_attribute('href')
                if href:
                    if href.startswith('/'):
                        url = f"https://www.fresno.gov{href}"
                    elif href.startswith('http'):
                        url = href

            return ScrapedItem(
                title=title,
                source=self.name,
                category='event',
                description=description,
                event_date=event_date,
                location=location or "Fresno, CA",
                url=url,
                raw_data={'original_title': title}
            )

        except Exception as e:
            self.logger.debug(f"Error parsing element: {e}")
            return None

    def _scrape_generic(self, page: Page) -> list[ScrapedItem]:
        """Fallback generic scraping when standard selectors don't work."""
        items = []

        # Look for any links that might be events
        links = page.query_selector_all('a')

        for link in links[:50]:
            try:
                href = link.get_attribute('href') or ''
                text = link.inner_text().strip()

                # Filter for event-like links
                if not text or len(text) < 10:
                    continue

                event_indicators = ['event', 'calendar', 'class', 'workshop', 'meeting', 'fair', 'festival']
                if any(ind in href.lower() or ind in text.lower() for ind in event_indicators):
                    url = href if href.startswith('http') else f"https://www.fresno.gov{href}"

                    items.append(ScrapedItem(
                        title=text[:200],
                        source=self.name,
                        category='event',
                        url=url,
                        location="Fresno, CA"
                    ))

            except Exception:
                continue

        return items

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance for Fresno events."""
        score = 6  # City events are generally relevant

        text = f"{item.title} {item.description or ''}".lower()

        # High relevance for community/family events
        family_keywords = [
            'family', 'kids', 'children', 'community', 'neighborhood',
            'park', 'library', 'farmers market', 'fair', 'festival'
        ]

        # Medium relevance
        medium_keywords = [
            'workshop', 'class', 'meeting', 'council', 'planning'
        ]

        # Lower relevance for some government meetings
        low_keywords = [
            'commission', 'board meeting', 'budget', 'ordinance'
        ]

        for keyword in family_keywords:
            if keyword in text:
                score += 1

        for keyword in medium_keywords:
            if keyword in text:
                score += 0.5

        for keyword in low_keywords:
            if keyword in text:
                score -= 1

        return max(0, min(10, int(score)))


if __name__ == "__main__":
    # Test the scraper
    scraper = FresnoEventscraper(headless=False)
    result = scraper.run()
    print(f"Result: {result}")
