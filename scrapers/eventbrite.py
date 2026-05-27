"""
Eventbrite Scraper

Fetches events from Eventbrite for Fresno/Clovis area.
Uses requests with proper headers as primary method, falls back
to Playwright with stealth settings if needed.
"""

import json
import re
import time
from datetime import datetime
from typing import Any

import requests as http_requests
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class EventbriteScraper(BaseScraper):
    """Scraper for Eventbrite events in Fresno/Clovis area."""

    MAX_RETRIES = 2

    SEARCH_URLS = [
        ("https://www.eventbrite.com/d/ca--fresno/events/", "Fresno, CA"),
        ("https://www.eventbrite.com/d/ca--clovis/events/", "Clovis, CA"),
    ]

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip, deflate, br",
        "Cache-Control": "no-cache",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }

    # Stealth JS to inject before page load
    STEALTH_JS = """
    Object.defineProperty(navigator, 'webdriver', {get: () => false});
    Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3]});
    Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
    window.chrome = {runtime: {}};
    """

    def __init__(self, **kwargs):
        kwargs.setdefault('timeout', 60000)
        super().__init__(**kwargs)

    @property
    def name(self) -> str:
        return "eventbrite"

    @property
    def source_url(self) -> str:
        return "https://www.eventbrite.com/d/ca--fresno/events/"

    def scrape(self) -> list[ScrapedItem]:
        """
        Scrape events from Eventbrite using requests first, then
        falling back to Playwright with stealth mode.

        Returns:
            List of scraped event items
        """
        # Try requests-based approach first (faster, less detectable)
        items = self._scrape_via_requests()
        if items:
            self.logger.info(f"Got {len(items)} events via HTTP requests")
            return items

        # Fall back to Playwright with stealth
        self.logger.info("Requests approach returned no results, trying Playwright with stealth")
        items = self._scrape_via_playwright()
        return items

    def _scrape_via_requests(self) -> list[ScrapedItem]:
        """Fetch Eventbrite search pages via HTTP requests and parse JSON-LD."""
        items = []

        for url, default_location in self.SEARCH_URLS:
            try:
                self.logger.info(f"Fetching {url} via requests")
                resp = http_requests.get(url, headers=self.HEADERS, timeout=30)

                if resp.status_code != 200:
                    self.logger.warning(f"HTTP {resp.status_code} for {url}")
                    continue

                html = resp.text
                items.extend(self._parse_json_ld(html, default_location))
                items.extend(self._parse_html_events(html, default_location))

                time.sleep(2)

            except Exception as e:
                self.logger.warning(f"Requests failed for {url}: {e}")
                continue

        # Deduplicate by title
        seen = set()
        unique = []
        for item in items:
            if item.title not in seen:
                seen.add(item.title)
                unique.append(item)

        return unique

    def _parse_json_ld(self, html: str, default_location: str) -> list[ScrapedItem]:
        """Extract events from JSON-LD structured data embedded in HTML."""
        items = []

        # Find all JSON-LD script blocks
        pattern = r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>'
        matches = re.findall(pattern, html, re.DOTALL)

        for match in matches:
            try:
                data = json.loads(match)

                # Handle single event or list of events
                events = data if isinstance(data, list) else [data]

                for event in events:
                    if event.get('@type') != 'Event':
                        continue

                    title = event.get('name', '').strip()
                    if not title:
                        continue

                    location = default_location
                    loc_data = event.get('location', {})
                    if isinstance(loc_data, dict):
                        loc_name = loc_data.get('name', '')
                        loc_addr = loc_data.get('address', {})
                        if isinstance(loc_addr, dict):
                            city = loc_addr.get('addressLocality', '')
                            if loc_name and city:
                                location = f"{loc_name}, {city}"
                            elif loc_name:
                                location = loc_name

                    event_date = event.get('startDate', '')
                    url = event.get('url', '')
                    description = event.get('description', '')
                    if description:
                        description = description[:300]

                    price = ''
                    offers = event.get('offers', {})
                    if isinstance(offers, dict):
                        price = offers.get('price', '')
                        if price == '0':
                            price = 'Free'

                    # If no date from JSON-LD, try to extract from title
                    final_title = title
                    final_date = event_date
                    if not event_date:
                        final_title, extracted_date = self._extract_date_from_title(title)
                        if extracted_date:
                            final_date = extracted_date

                    items.append(ScrapedItem(
                        title=final_title,
                        source=self.name,
                        category=self._determine_category(final_title, location),
                        description=description,
                        event_date=final_date,
                        location=location,
                        url=url,
                        raw_data={'price': str(price), 'source_method': 'json_ld'}
                    ))

            except (json.JSONDecodeError, TypeError):
                continue

        return items

    def _parse_html_events(self, html: str, default_location: str) -> list[ScrapedItem]:
        """Fallback: extract events from HTML using regex patterns."""
        items = []

        # Look for event card patterns in HTML attributes
        # Eventbrite uses data attributes and aria labels
        title_pattern = r'data-testid="event-card-title"[^>]*>([^<]+)<'
        titles = re.findall(title_pattern, html)

        date_pattern = r'data-testid="event-card-date"[^>]*>([^<]+)<'
        dates = re.findall(date_pattern, html)

        link_pattern = r'href="(https://www\.eventbrite\.com/e/[^"]+)"'
        links = re.findall(link_pattern, html)

        # Match up what we found
        for i, title in enumerate(titles[:20]):
            title = title.strip()
            if not title:
                continue

            event_date = dates[i].strip() if i < len(dates) else None
            url = links[i] if i < len(links) else None

            # Try to extract date from title if not found
            final_title = title
            final_date = event_date
            if not event_date:
                final_title, extracted_date = self._extract_date_from_title(title)
                if extracted_date:
                    final_date = extracted_date

            items.append(ScrapedItem(
                title=final_title,
                source=self.name,
                category=self._determine_category(final_title, default_location),
                description=f"Event on {final_date}" if final_date else None,
                event_date=final_date,
                location=default_location,
                url=url,
                raw_data={'source_method': 'html_regex'}
            ))

        return items

    def _scrape_via_playwright(self) -> list[ScrapedItem]:
        """Fallback: use Playwright with stealth settings."""
        items: list[ScrapedItem] = []

        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                page = self.start_browser()

                # Inject stealth scripts before navigation
                page.add_init_script(self.STEALTH_JS)

                for url, default_location in self.SEARCH_URLS:
                    try:
                        self.logger.info(f"Playwright attempt {attempt}: {url}")
                        page.goto(url, wait_until='domcontentloaded', timeout=45000)
                        self.wait()

                        # Wait for any event content to appear
                        try:
                            page.wait_for_selector(
                                '[data-testid="event-card"], [class*="event-card"], article',
                                timeout=15000
                            )
                        except PlaywrightTimeout:
                            self.logger.warning("No event cards appeared")
                            continue

                        items.extend(self._scrape_events_from_page(page, default_location))

                    except PlaywrightTimeout:
                        self.logger.warning(f"Timeout on {url}")
                        continue

                if items:
                    return items

            except Exception as e:
                self.logger.warning(f"Playwright attempt {attempt} failed: {e}")
            finally:
                self.stop_browser()

            if attempt < self.MAX_RETRIES:
                time.sleep(attempt * 5)

        return items

    def _scrape_events_from_page(self, page: Page, default_location: str) -> list[ScrapedItem]:
        """Extract events from a loaded Playwright page."""
        items = []

        selectors = [
            '[data-testid="event-card"]',
            'a[class*="event-card"]',
            '[class*="SearchResultPanelContent"] > div > div',
            'article',
        ]

        events = []
        for selector in selectors:
            try:
                events = page.query_selector_all(selector)
                if events:
                    self.logger.info(f"Found {len(events)} events with selector: {selector}")
                    break
            except Exception:
                continue

        for event in events[:20]:
            try:
                item = self._parse_event_card(event, default_location)
                if item:
                    items.append(item)
            except Exception as e:
                self.logger.debug(f"Error parsing event: {e}")
                continue

        return items

    def _parse_event_card(self, element: Any, default_location: str) -> ScrapedItem | None:
        """Parse a single Eventbrite event card."""
        try:
            title = None
            title_selectors = [
                '[data-testid="event-card-title"]',
                'h2', 'h3',
                'a[class*="title"]',
                '[class*="Typography_root"]',
            ]

            for sel in title_selectors:
                title_el = element.query_selector(sel)
                if title_el:
                    title = title_el.inner_text().strip()
                    if title and len(title) > 3:
                        break

            if not title:
                return None

            event_date = None
            date_selectors = [
                '[data-testid="event-card-date"]',
                'time',
                'p:first-of-type',
                '[class*="date"]',
            ]

            for sel in date_selectors:
                date_el = element.query_selector(sel)
                if date_el:
                    event_date = date_el.inner_text().strip()
                    break

            location = default_location
            loc_selectors = [
                '[data-testid="event-card-venue"]',
                '[class*="location"]',
                '[class*="venue"]',
            ]

            for sel in loc_selectors:
                loc_el = element.query_selector(sel)
                if loc_el:
                    loc_text = loc_el.inner_text().strip()
                    if loc_text:
                        location = loc_text
                        break

            url = None
            link = element.query_selector('a')
            if link:
                href = link.get_attribute('href')
                if href:
                    if href.startswith('/'):
                        url = f"https://www.eventbrite.com{href}"
                    elif href.startswith('http'):
                        url = href

            price = None
            for sel in ['[data-testid="event-card-price"]', '[class*="price"]']:
                price_el = element.query_selector(sel)
                if price_el:
                    price = price_el.inner_text().strip()
                    break

            # Try to extract date from title if not found
            final_title = title
            final_date = event_date
            if not event_date:
                final_title, extracted_date = self._extract_date_from_title(title)
                if extracted_date:
                    final_date = extracted_date

            return ScrapedItem(
                title=final_title,
                source=self.name,
                category=self._determine_category(final_title, location),
                description=f"Event on {final_date}" if final_date else None,
                event_date=final_date,
                location=location,
                url=url,
                raw_data={'price': price, 'source_method': 'playwright'}
            )

        except Exception as e:
            self.logger.debug(f"Error parsing event card: {e}")
            return None

    def _determine_category(self, title: str, location: str) -> str:
        """Determine event category from title/location."""
        title_lower = title.lower()

        # Business/networking events
        if any(word in title_lower for word in ['workshop', 'class', 'seminar', 'training', 'networking']):
            return 'event'

        # Home-related
        if any(word in title_lower for word in ['home', 'garden', 'diy', 'renovation', 'real estate']):
            return 'home'

        # Deals/sales
        if any(word in title_lower for word in ['sale', 'market', 'fair', 'expo']):
            return 'deal'

        return 'event'

    def _extract_date_from_title(self, title: str) -> tuple[str, str]:
        """
        Extract date from title if it contains a date pattern.

        Many Eventbrite events have dates in titles like:
        "JESUS SEPULVEDA IN FRESNO: FRI, FEB 20, 2026"
        "Event Name - Saturday, March 15, 2026"

        Returns:
            Tuple of (clean_title, parsed_date_iso)
        """
        if not title:
            return title, None

        # Pattern 1: "EVENT NAME: DAY, MON DD, YYYY"
        pattern1 = r'^(.*?):\s*(\w+),?\s+(\w+)\s+(\d{1,2}),?\s+(\d{4})\s*$'
        match = re.match(pattern1, title, re.IGNORECASE)
        if match:
            clean_title = match.group(1).strip()
            day_name, month_str, day, year = match.group(2), match.group(3), match.group(4), match.group(5)
            parsed_date = self._parse_date_parts(month_str, day, year)
            if parsed_date:
                return clean_title, parsed_date

        # Pattern 2: "EVENT NAME - DAY, MON DD, YYYY"
        pattern2 = r'^(.*?)\s*[-–]\s*(\w+),?\s+(\w+)\s+(\d{1,2}),?\s+(\d{4})\s*$'
        match = re.match(pattern2, title, re.IGNORECASE)
        if match:
            clean_title = match.group(1).strip()
            day_name, month_str, day, year = match.group(2), match.group(3), match.group(4), match.group(5)
            parsed_date = self._parse_date_parts(month_str, day, year)
            if parsed_date:
                return clean_title, parsed_date

        # Pattern 3: Look for date anywhere in title "MON DD, YYYY" or "MON DD YYYY"
        pattern3 = r'(\w+)\s+(\d{1,2}),?\s+(\d{4})'
        match = re.search(pattern3, title, re.IGNORECASE)
        if match:
            month_str, day, year = match.groups()
            parsed_date = self._parse_date_parts(month_str, day, year)
            if parsed_date:
                # Remove the date part from title
                clean_title = re.sub(r'[:\-–]?\s*\w+,?\s+' + month_str + r'\s+' + day + r',?\s+' + year, '', title, flags=re.IGNORECASE).strip()
                clean_title = re.sub(r'\s+', ' ', clean_title).strip(' :-–')
                return clean_title or title, parsed_date

        return title, None

    def _parse_date_parts(self, month_str: str, day: str, year: str) -> str | None:
        """Parse month string to ISO date."""
        month_map = {
            'jan': 1, 'january': 1,
            'feb': 2, 'february': 2,
            'mar': 3, 'march': 3,
            'apr': 4, 'april': 4,
            'may': 5,
            'jun': 6, 'june': 6,
            'jul': 7, 'july': 7,
            'aug': 8, 'august': 8,
            'sep': 9, 'sept': 9, 'september': 9,
            'oct': 10, 'october': 10,
            'nov': 11, 'november': 11,
            'dec': 12, 'december': 12,
        }

        month = month_map.get(month_str.lower())
        if month:
            try:
                return f"{year}-{month:02d}-{int(day):02d}"
            except ValueError:
                pass
        return None

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance for Eventbrite events."""
        score = 5  # Base score

        text = f"{item.title} {item.description or ''}".lower()

        # High relevance keywords
        high_keywords = [
            'family', 'kids', 'children', 'community', 'neighborhood',
            'home', 'garden', 'diy', 'workshop', 'class', 'free',
            'farmers market', 'fair', 'festival'
        ]

        # Medium relevance
        medium_keywords = [
            'food', 'music', 'art', 'concert', 'show', 'tour'
        ]

        # Lower relevance
        low_keywords = [
            'bar', 'nightclub', '21+', 'adults only', 'political'
        ]

        for keyword in high_keywords:
            if keyword in text:
                score += 1

        for keyword in medium_keywords:
            if keyword in text:
                score += 0.5

        for keyword in low_keywords:
            if keyword in text:
                score -= 2

        # Free events get a boost
        raw_data = item.raw_data or {}
        price = (raw_data.get('price') or '').lower()
        if 'free' in price:
            score += 1

        return max(0, min(10, int(score)))


if __name__ == "__main__":
    scraper = EventbriteScraper(headless=False)
    result = scraper.run()
    print(f"Result: {result}")
