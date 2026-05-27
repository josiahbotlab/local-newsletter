"""
Nightlife Scraper

Scrapes nightlife and entertainment events for The 559 Newsletter:
- ArtHop (first Thursday of every month)
- Tioga-Sequoia Brewing events
- Full Circle Brewing events
- Strummers live music
- The Revue events
- Local bars, clubs, and music venues
"""

import re
import time
from datetime import datetime, timedelta
from typing import Any

import requests as http_requests
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class NightlifeScraper(BaseScraper):
    """Scraper for nightlife, bars, breweries, and live music venues."""

    # Venue URLs to check
    VENUES = {
        'tioga_sequoia': {
            'name': 'Tioga-Sequoia Brewing',
            'url': 'https://tifrb.com',
            'alt_urls': ['https://tioga-sequoia.com'],
            'neighborhood': 'Tower District',
            'type': 'brewery',
        },
        'full_circle': {
            'name': 'Full Circle Brewing',
            'url': 'https://fullcirclebrewing.com',
            'neighborhood': 'Downtown',
            'type': 'brewery',
        },
        'strummers': {
            'name': "Strummer's",
            'url': 'https://strummersfresno.com',
            'alt_urls': ['https://www.strummersfresno.com'],
            'neighborhood': 'Tower District',
            'type': 'music_venue',
        },
        'the_revue': {
            'name': 'The Revue',
            'url': 'https://www.therevuefresno.com',
            'neighborhood': 'Tower District',
            'type': 'music_venue',
        },
    }

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    def __init__(self, **kwargs):
        kwargs.setdefault('timeout', 45000)
        super().__init__(**kwargs)

    @property
    def name(self) -> str:
        return "nightlife"

    @property
    def source_url(self) -> str:
        return "https://fresnoarthop.org"

    def scrape(self) -> list[ScrapedItem]:
        """
        Scrape nightlife events from multiple sources.

        Returns:
            List of nightlife event items
        """
        items: list[ScrapedItem] = []

        # 1. ArtHop - ALWAYS check (most important recurring event)
        items.extend(self._scrape_arthop())

        # 2. Brewery events
        items.extend(self._scrape_breweries())

        # 3. Music venues
        items.extend(self._scrape_music_venues())

        # 4. General nightlife search
        items.extend(self._scrape_nightlife_events())

        # Deduplicate by title
        seen = set()
        unique = []
        for item in items:
            title_key = item.title.lower().strip()
            if title_key not in seen:
                seen.add(title_key)
                unique.append(item)

        return unique

    def _scrape_arthop(self) -> list[ScrapedItem]:
        """
        Scrape ArtHop information.
        ArtHop is the first Thursday of every month - THE major recurring nightlife event.
        """
        items = []

        # Calculate next first Thursday
        today = datetime.now()
        first_thursday = self._get_first_thursday(today.year, today.month)

        # If first Thursday already passed this month, get next month's
        if first_thursday < today - timedelta(days=3):
            if today.month == 12:
                first_thursday = self._get_first_thursday(today.year + 1, 1)
            else:
                first_thursday = self._get_first_thursday(today.year, today.month + 1)

        # Check if ArtHop is coming up soon (within 10 days) or just happened (within 3 days)
        days_until = (first_thursday - today).days
        is_relevant = -3 <= days_until <= 10

        if is_relevant:
            arthop_date = first_thursday.strftime('%B %d, %Y')
            date_display = first_thursday.strftime('%A, %B %d')

            items.append(ScrapedItem(
                title="ArtHop - Tower District Monthly Art Walk",
                source=f"{self.name}_arthop",
                category='nightlife',
                description=f"ArtHop is {date_display}! The Valley's biggest monthly art and nightlife event. "
                           f"Food vendors, craft beer, live music, and art galleries throughout Tower District "
                           f"and downtown Fresno. Centered around Tioga-Sequoia Beer Garden. 5 PM - 9 PM. Free!",
                event_date=arthop_date,
                location="Tower District & Downtown Fresno",
                url="https://fresnoarthop.org",
                homeowner_relevance_score=9,
                raw_data={
                    'event_type': 'arthop',
                    'neighborhood': 'Tower District',
                    'recurring': True,
                    'frequency': 'first_thursday',
                }
            ))

        # Also try to scrape the ArtHop website for additional info
        try:
            self.logger.info("Checking ArtHop website")
            resp = http_requests.get("https://fresnoarthop.org", headers=self.HEADERS, timeout=15)
            if resp.status_code == 200:
                # Look for any special events or themes
                html = resp.text.lower()
                if 'special' in html or 'theme' in html or 'featuring' in html:
                    self.logger.info("ArtHop website has special event info")
        except Exception as e:
            self.logger.debug(f"Could not access ArtHop website: {e}")

        return items

    def _get_first_thursday(self, year: int, month: int) -> datetime:
        """Calculate the first Thursday of a given month."""
        first_day = datetime(year, month, 1)
        # Thursday is weekday 3
        days_until_thursday = (3 - first_day.weekday()) % 7
        return first_day + timedelta(days=days_until_thursday)

    def _scrape_breweries(self) -> list[ScrapedItem]:
        """Scrape events from local breweries."""
        items = []

        brewery_venues = {k: v for k, v in self.VENUES.items() if v['type'] == 'brewery'}

        for venue_id, venue_info in brewery_venues.items():
            try:
                self.logger.info(f"Checking {venue_info['name']} for events")

                # Try main URL
                resp = http_requests.get(venue_info['url'], headers=self.HEADERS, timeout=15)

                if resp.status_code != 200:
                    # Try alt URLs
                    for alt_url in venue_info.get('alt_urls', []):
                        resp = http_requests.get(alt_url, headers=self.HEADERS, timeout=15)
                        if resp.status_code == 200:
                            break

                if resp.status_code == 200:
                    items.extend(self._parse_venue_page(resp.text, venue_info))

            except Exception as e:
                self.logger.warning(f"Error fetching {venue_info['name']}: {e}")
                continue

            time.sleep(1)

        return items

    def _scrape_music_venues(self) -> list[ScrapedItem]:
        """Scrape events from music venues."""
        items = []

        music_venues = {k: v for k, v in self.VENUES.items() if v['type'] == 'music_venue'}

        try:
            page = self.start_browser()

            for venue_id, venue_info in music_venues.items():
                try:
                    self.logger.info(f"Checking {venue_info['name']} for shows")

                    urls_to_try = [venue_info['url']] + venue_info.get('alt_urls', [])

                    for url in urls_to_try:
                        try:
                            page.goto(url, wait_until='domcontentloaded', timeout=20000)
                            self.wait()

                            # Look for event listings
                            event_selectors = [
                                '[class*="event"]',
                                '[class*="show"]',
                                '[class*="calendar"]',
                                'article',
                                '.upcoming',
                            ]

                            for selector in event_selectors:
                                elements = page.query_selector_all(selector)
                                if elements:
                                    self.logger.info(f"{venue_info['name']}: found {len(elements)} potential events")
                                    for el in elements[:10]:
                                        item = self._parse_venue_event(el, venue_info)
                                        if item:
                                            items.append(item)
                                    break

                            break  # Success, don't try alt URLs

                        except PlaywrightTimeout:
                            continue

                except Exception as e:
                    self.logger.debug(f"Error scraping {venue_info['name']}: {e}")
                    continue

        except Exception as e:
            self.logger.warning(f"Error in music venue scraping: {e}")
        finally:
            self.stop_browser()

        return items

    def _parse_venue_page(self, html: str, venue_info: dict) -> list[ScrapedItem]:
        """Parse a venue's HTML page for events."""
        items = []
        html_lower = html.lower()

        # Look for common event patterns
        event_keywords = ['trivia', 'live music', 'open mic', 'karaoke', 'dj', 'show', 'concert', 'event']

        for keyword in event_keywords:
            if keyword in html_lower:
                # Found something, create a general event item
                items.append(ScrapedItem(
                    title=f"{venue_info['name']} - Check for {keyword.title()} Events",
                    source=f"{self.name}_{venue_info['type']}",
                    category='nightlife',
                    description=f"{venue_info['name']} has {keyword} events. Check their website or social media for the latest schedule.",
                    location=f"{venue_info['name']}, {venue_info['neighborhood']}",
                    url=venue_info['url'],
                    raw_data={
                        'venue': venue_info['name'],
                        'neighborhood': venue_info['neighborhood'],
                        'event_type': keyword,
                    }
                ))
                break  # One item per venue

        return items

    def _parse_venue_event(self, element: Any, venue_info: dict) -> ScrapedItem | None:
        """Parse a single event element from a venue page."""
        try:
            # Try to extract title
            title = None
            for sel in ['h2', 'h3', 'h4', '.title', '.event-title', 'a']:
                title_el = element.query_selector(sel)
                if title_el:
                    title = title_el.inner_text().strip()
                    if title and len(title) > 3:
                        break

            if not title:
                return None

            # Try to get date
            event_date = None
            for sel in ['time', '.date', '[class*="date"]', 'span']:
                date_el = element.query_selector(sel)
                if date_el:
                    date_text = date_el.inner_text().strip()
                    if date_text and any(c.isdigit() for c in date_text):
                        event_date = date_text
                        break

            # Try to get link
            url = venue_info['url']
            link = element.query_selector('a')
            if link:
                href = link.get_attribute('href')
                if href:
                    if href.startswith('/'):
                        url = venue_info['url'].rstrip('/') + href
                    elif href.startswith('http'):
                        url = href

            return ScrapedItem(
                title=f"{title} at {venue_info['name']}",
                source=f"{self.name}_{venue_info['type']}",
                category='nightlife',
                description=f"Live event at {venue_info['name']} in {venue_info['neighborhood']}",
                event_date=event_date,
                location=f"{venue_info['name']}, {venue_info['neighborhood']}",
                url=url,
                raw_data={
                    'venue': venue_info['name'],
                    'neighborhood': venue_info['neighborhood'],
                }
            )

        except Exception:
            return None

    def _scrape_nightlife_events(self) -> list[ScrapedItem]:
        """Search for general nightlife events via Eventbrite."""
        items = []

        search_terms = [
            'live music fresno',
            'comedy show fresno',
            'dj night fresno',
            'karaoke fresno',
        ]

        for term in search_terms[:2]:
            try:
                encoded_term = term.replace(' ', '-')
                url = f"https://www.eventbrite.com/d/ca--fresno/{encoded_term}/"

                self.logger.info(f"Searching Eventbrite for: {term}")
                resp = http_requests.get(url, headers=self.HEADERS, timeout=20)

                if resp.status_code == 200:
                    items.extend(self._parse_eventbrite_nightlife(resp.text, term))

                time.sleep(2)

            except Exception as e:
                self.logger.debug(f"Error searching {term}: {e}")
                continue

        return items

    def _parse_eventbrite_nightlife(self, html: str, search_term: str) -> list[ScrapedItem]:
        """Parse Eventbrite search results for nightlife events."""
        items = []

        import json as json_module
        pattern = r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>'
        matches = re.findall(pattern, html, re.DOTALL)

        for match in matches:
            try:
                data = json_module.loads(match)
                events = data if isinstance(data, list) else [data]

                for event in events:
                    if event.get('@type') != 'Event':
                        continue

                    title = event.get('name', '').strip()
                    if not title:
                        continue

                    items.append(ScrapedItem(
                        title=title,
                        source=f"{self.name}_eventbrite",
                        category='nightlife',
                        description=event.get('description', '')[:200] if event.get('description') else None,
                        event_date=event.get('startDate', ''),
                        location=event.get('location', {}).get('name', 'Fresno, CA'),
                        url=event.get('url', ''),
                        raw_data={
                            'search_term': search_term,
                            'source_type': 'eventbrite',
                        }
                    ))

            except (json_module.JSONDecodeError, TypeError):
                continue

        return items

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance score for nightlife events."""
        score = 7  # Higher base score for nightlife content

        text = f"{item.title} {item.description or ''}".lower()
        raw_data = item.raw_data or {}

        # ArtHop gets top score
        if 'arthop' in text or raw_data.get('event_type') == 'arthop':
            return 10

        # Tower District events get a boost
        if 'tower' in text or raw_data.get('neighborhood') == 'Tower District':
            score += 1

        # Live music and comedy boost
        if any(kw in text for kw in ['live music', 'concert', 'comedy', 'show']):
            score += 1

        return max(0, min(10, score))


if __name__ == "__main__":
    scraper = NightlifeScraper(headless=False)
    result = scraper.run()
    print(f"Result: {result}")
