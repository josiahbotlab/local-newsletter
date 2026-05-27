"""
Venue Events Scraper

Scrapes events from major Fresno/Clovis venues:
- Tower Theatre (Playwright - homepage event cards)
- Save Mart Center (Playwright - ASM widget)
- Chukchansi Park / Fresno Grizzlies (MLB Stats API)
- Big Fresno Fair (seasonal)
"""

import json
from datetime import datetime, timedelta
from typing import Any

import requests as http_requests
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class VenueEventsScraper(BaseScraper):
    """Scraper for major Fresno area venue events."""

    VENUES = {
        'tower_theatre': {
            'name': 'Tower Theatre',
            'url': 'https://towertheatrefresno.com',
            'location': 'Tower Theatre, Fresno, CA'
        },
        'save_mart_center': {
            'name': 'Save Mart Center',
            'url': 'https://savemartcenter.com/events',
            'location': 'Save Mart Center, Fresno, CA'
        },
        'chukchansi_park': {
            'name': 'Chukchansi Park',
            'url': 'https://www.milb.com/fresno/schedule',
            'location': 'Chukchansi Park, Fresno, CA'
        },
        'big_fresno_fair': {
            'name': 'Big Fresno Fair',
            'url': 'https://www.fresnofair.com/events/',
            'location': 'Fresno Fairgrounds, Fresno, CA'
        }
    }

    def __init__(self, **kwargs):
        kwargs.setdefault('timeout', 45000)
        super().__init__(**kwargs)

    @property
    def name(self) -> str:
        return "venue_events"

    @property
    def source_url(self) -> str:
        return "multiple"

    def scrape(self) -> list[ScrapedItem]:
        """
        Scrape events from all configured venues.

        Returns:
            List of scraped event items
        """
        items: list[ScrapedItem] = []

        # Chukchansi uses API — no browser needed
        try:
            self.logger.info("Fetching Fresno Grizzlies schedule via MLB API")
            items.extend(self._scrape_grizzlies_api())
        except Exception as e:
            self.logger.warning(f"Failed to fetch Grizzlies schedule: {e}")

        # Browser-based venues
        page = self.start_browser()

        for venue_id in ['tower_theatre', 'save_mart_center', 'big_fresno_fair']:
            venue_info = self.VENUES[venue_id]
            try:
                self.logger.info(f"Scraping {venue_info['name']}: {venue_info['url']}")
                venue_items = self._scrape_venue(page, venue_id, venue_info)
                items.extend(venue_items)
                self.wait()
            except Exception as e:
                self.logger.warning(f"Failed to scrape {venue_info['name']}: {e}")
                continue

        return items

    def _scrape_venue(self, page: Page, venue_id: str, venue_info: dict) -> list[ScrapedItem]:
        """Scrape a single venue."""
        items = []

        try:
            page.goto(venue_info['url'], wait_until='domcontentloaded', timeout=45000)
        except PlaywrightTimeout:
            self.logger.warning(f"Timeout loading {venue_info['name']}")
            return items

        if venue_id == 'tower_theatre':
            items = self._scrape_tower_theatre(page, venue_info)
        elif venue_id == 'save_mart_center':
            items = self._scrape_save_mart(page, venue_info)
        elif venue_id == 'big_fresno_fair':
            items = self._scrape_fresno_fair(page, venue_info)

        return items

    def _scrape_tower_theatre(self, page: Page, venue_info: dict) -> list[ScrapedItem]:
        """Scrape Tower Theatre events from homepage cards."""
        items = []

        # Updated selectors based on current Tower Theatre site structure
        # Site uses .home_post_box containers with .home_post_text overlays
        selectors = [
            '.home_post_box',
            '.event', '.show', 'article',
            '[class*="event"]', '[class*="show"]',
            '.card',
        ]

        events = []
        for sel in selectors:
            try:
                events = page.query_selector_all(sel)
                if events:
                    self.logger.info(f"Tower Theatre: found {len(events)} items with {sel}")
                    break
            except Exception:
                continue

        if not events:
            events = self._find_events_by_pattern(page)

        for event in events[:15]:
            try:
                # Tower Theatre has: first h2 = title, second h2 = date, p = time/details
                h2_elements = event.query_selector_all('.home_post_text h2')

                title = None
                date = None

                if len(h2_elements) >= 1:
                    title = h2_elements[0].inner_text().strip()
                if len(h2_elements) >= 2:
                    date = h2_elements[1].inner_text().strip()

                # Fallback title extraction
                if not title or len(title) < 3:
                    title = self._extract_text(event, [
                        '.home_post_text h2', '.home_post_text h3',
                        '.home_post_text a', '.home_post_text',
                        'h2', 'h3', '.title', '.event-title', 'a'
                    ])

                if not title or len(title) < 3:
                    continue

                # Extract time from the p tag (e.g., "6:30pm Doors, 7:30pm Show - All Ages")
                time_info = self._extract_text(event, [
                    '.home_post_text p', '.description', 'p'
                ])

                # Parse the date to ISO format if we got one
                parsed_date = self._parse_tower_date(date) if date else None

                description = time_info
                url = self._extract_url(event, venue_info['url'])

                items.append(ScrapedItem(
                    title=title,
                    source=f"{self.name}_tower",
                    category='event',
                    description=description,
                    event_date=parsed_date or date,
                    location=venue_info['location'],
                    url=url,
                    homeowner_relevance_score=7
                ))

            except Exception as e:
                self.logger.debug(f"Error parsing Tower event: {e}")
                continue

        return items

    def _parse_tower_date(self, date_str: str) -> str | None:
        """Parse Tower Theatre date format like 'Tue Feb 03, 2026' to ISO format."""
        import re

        if not date_str:
            return None

        # Pattern: "DayOfWeek Mon DD, YYYY" like "Tue Feb 03, 2026"
        match = re.match(r'(\w+)\s+(\w+)\s+(\d+),?\s+(\d{4})', date_str)
        if match:
            day_name, month_str, day, year = match.groups()
            month_map = {
                'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
                'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12
            }
            month = month_map.get(month_str.lower()[:3])
            if month:
                try:
                    return f"{year}-{month:02d}-{int(day):02d}"
                except ValueError:
                    pass

        return date_str  # Return original if can't parse

    def _scrape_save_mart(self, page: Page, venue_info: dict) -> list[ScrapedItem]:
        """Scrape Save Mart Center events using ASM widget selectors."""
        items = []

        # Updated selectors based on current Save Mart Center site
        # Uses ASM widget with .slide containers
        selectors = [
            '.slide',
            '.asm-widget .slide',
            '.event-card', '.event-item', '.event',
            'article', '.list-item',
        ]

        events = []
        for sel in selectors:
            try:
                events = page.query_selector_all(sel)
                if events:
                    self.logger.info(f"Save Mart: found {len(events)} items with {sel}")
                    break
            except Exception:
                continue

        for event in events[:15]:
            try:
                title = self._extract_text(event, [
                    '.slide-title', '.slide-title a',
                    'h2', 'h3', 'h4', '.title', '.name', 'a'
                ])
                if not title or len(title) < 3:
                    continue

                date = self._extract_text(event, [
                    '.mini-date-section', '.slide-footer .details li',
                    '.date', 'time', '.event-date', '.when'
                ])
                description = self._extract_text(event, [
                    '.slide-footer', '.description', 'p'
                ])
                url = self._extract_url(event, venue_info['url'])

                items.append(ScrapedItem(
                    title=title,
                    source=f"{self.name}_savemart",
                    category='event',
                    description=description,
                    event_date=date,
                    location=venue_info['location'],
                    url=url,
                    homeowner_relevance_score=6
                ))

            except Exception as e:
                self.logger.debug(f"Error parsing Save Mart event: {e}")
                continue

        return items

    def _scrape_grizzlies_api(self) -> list[ScrapedItem]:
        """Fetch Fresno Grizzlies schedule from MLB Stats API."""
        items = []
        venue_info = self.VENUES['chukchansi_park']

        today = datetime.now().strftime('%Y-%m-%d')
        end_date = (datetime.now() + timedelta(days=30)).strftime('%Y-%m-%d')

        # Fresno Grizzlies team ID = 259, Single-A = sportId 14
        api_url = (
            f"https://statsapi.mlb.com/api/v1/schedule"
            f"?teamIds=259&startDate={today}&endDate={end_date}"
            f"&sportId=14&hydrate=team"
        )

        try:
            resp = http_requests.get(api_url, timeout=15)
            resp.raise_for_status()
            data = resp.json()

            for date_entry in data.get('dates', []):
                game_date = date_entry.get('date', '')

                for game in date_entry.get('games', []):
                    teams = game.get('teams', {})
                    away = teams.get('away', {}).get('team', {}).get('name', '')
                    home = teams.get('home', {}).get('team', {}).get('name', '')

                    # Determine opponent
                    if 'Fresno' in home or 'Grizzlies' in home:
                        opponent = away
                        title = f"Fresno Grizzlies vs {opponent}"
                    elif 'Fresno' in away or 'Grizzlies' in away:
                        opponent = home
                        title = f"Fresno Grizzlies @ {opponent}"
                    else:
                        continue

                    game_time = game.get('gameDate', game_date)
                    status = game.get('status', {}).get('detailedState', '')

                    items.append(ScrapedItem(
                        title=title,
                        source=f"{self.name}_grizzlies",
                        category='event',
                        description=f"Minor League Baseball - {status}" if status else "Minor League Baseball at Chukchansi Park",
                        event_date=game_time,
                        location=venue_info['location'],
                        url="https://www.milb.com/fresno/schedule",
                        homeowner_relevance_score=8
                    ))

            self.logger.info(f"Grizzlies API: found {len(items)} games")

        except Exception as e:
            self.logger.warning(f"MLB Stats API failed: {e}")

        return items

    def _scrape_fresno_fair(self, page: Page, venue_info: dict) -> list[ScrapedItem]:
        """Scrape Big Fresno Fair events (seasonal - usually October)."""
        items = []

        selectors = ['.event', '.concert', 'article', '.attraction', '.schedule-item']

        events = []
        for sel in selectors:
            try:
                events = page.query_selector_all(sel)
                if events:
                    break
            except Exception:
                continue

        current_month = datetime.now().month
        fair_season = 8 <= current_month <= 10

        for event in events[:15]:
            try:
                title = self._extract_text(event, ['h2', 'h3', '.title', '.name', 'a'])
                if not title:
                    continue

                date = self._extract_text(event, ['.date', 'time'])
                description = self._extract_text(event, ['.description', 'p'])
                url = self._extract_url(event, venue_info['url'])

                items.append(ScrapedItem(
                    title=f"Big Fresno Fair: {title}",
                    source=f"{self.name}_fair",
                    category='event',
                    description=description,
                    event_date=date,
                    location=venue_info['location'],
                    url=url,
                    homeowner_relevance_score=9 if fair_season else 6
                ))

            except Exception:
                continue

        if not items and fair_season:
            items.append(ScrapedItem(
                title="Big Fresno Fair",
                source=f"{self.name}_fair",
                category='event',
                description="Annual county fair with concerts, exhibits, food, and family fun",
                location=venue_info['location'],
                url=venue_info['url'],
                homeowner_relevance_score=9
            ))

        return items

    def _extract_text(self, element: Any, selectors: list[str]) -> str | None:
        """Try multiple selectors to extract text."""
        for sel in selectors:
            try:
                el = element.query_selector(sel)
                if el:
                    text = el.inner_text().strip()
                    if text:
                        return text[:500]
            except Exception:
                continue
        return None

    def _extract_url(self, element: Any, base_url: str) -> str | None:
        """Extract URL from element."""
        try:
            link = element.query_selector('a')
            if link:
                href = link.get_attribute('href')
                if href:
                    if href.startswith('/'):
                        # Extract domain from base_url
                        from urllib.parse import urlparse
                        parsed = urlparse(base_url)
                        return f"{parsed.scheme}://{parsed.netloc}{href}"
                    elif href.startswith('http'):
                        return href
        except Exception:
            pass
        return None

    def _find_events_by_pattern(self, page: Page) -> list:
        """Fallback method to find event-like elements."""
        patterns = [
            '[class*="event"]',
            '[class*="show"]',
            '[class*="performance"]',
            'article',
            '.card'
        ]

        for pattern in patterns:
            elements = page.query_selector_all(pattern)
            if elements and len(elements) > 2:
                return elements

        return []

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance for venue events."""
        # Base score depends on venue type
        if 'grizzlies' in item.source or 'fair' in item.source:
            score = 8  # Family-friendly
        elif 'tower' in item.source:
            score = 7  # Cultural events
        else:
            score = 6  # General entertainment

        text = f"{item.title} {item.description or ''}".lower()

        # Family-friendly keywords increase score
        family_keywords = ['family', 'kids', 'children', 'free', 'community']
        for kw in family_keywords:
            if kw in text:
                score += 1

        return max(0, min(10, score))


if __name__ == "__main__":
    scraper = VenueEventsScraper(headless=False)
    result = scraper.run()
    print(f"Result: {result}")
