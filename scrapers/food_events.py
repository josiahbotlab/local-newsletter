"""
Food Events Scraper

Scrapes food-related events for The 559 Newsletter:
- Eventbrite food events (food trucks, night markets, tastings, cooking classes)
- Fresno Street Eats Instagram/social media
- Restaurant openings and food festivals
"""

import json
import re
import time
from datetime import datetime
from typing import Any

import requests as http_requests
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class FoodEventsScraper(BaseScraper):
    """Scraper for food events, restaurants, and culinary happenings."""

    # Food-specific search terms for Eventbrite
    FOOD_SEARCH_TERMS = [
        'food',
        'food truck',
        'night market',
        'wine tasting',
        'beer festival',
        'cooking class',
        'restaurant',
        'brunch',
        'dinner',
        'tasting',
        'culinary',
        'chef',
    ]

    EVENTBRITE_BASE = "https://www.eventbrite.com/d/ca--fresno/"

    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    # Fresno Street Eats - popular local food account
    FRESNO_STREET_EATS_SOURCES = [
        "https://www.instagram.com/fresnostreeteats/",
        # Linktree or website if found
    ]

    def __init__(self, **kwargs):
        kwargs.setdefault('timeout', 60000)
        super().__init__(**kwargs)

    @property
    def name(self) -> str:
        return "food_events"

    @property
    def source_url(self) -> str:
        return "https://www.eventbrite.com/d/ca--fresno/food/"

    def scrape(self) -> list[ScrapedItem]:
        """
        Scrape food events from multiple sources.

        Returns:
            List of food event items
        """
        items: list[ScrapedItem] = []

        # 1. Eventbrite food events with specific search terms
        items.extend(self._scrape_eventbrite_food())

        # 2. Try to find Fresno Street Eats events
        items.extend(self._scrape_fresno_street_eats())

        # 3. Look for Facebook food events (if accessible)
        items.extend(self._scrape_facebook_food_events())

        # Deduplicate by title
        seen = set()
        unique = []
        for item in items:
            title_key = item.title.lower().strip()
            if title_key not in seen:
                seen.add(title_key)
                unique.append(item)

        return unique

    def _scrape_eventbrite_food(self) -> list[ScrapedItem]:
        """Scrape Eventbrite for food-related events."""
        items = []

        for search_term in self.FOOD_SEARCH_TERMS[:6]:  # Limit to avoid rate limiting
            try:
                # URL encode the search term
                encoded_term = search_term.replace(' ', '-')
                url = f"{self.EVENTBRITE_BASE}{encoded_term}/"

                self.logger.info(f"Searching Eventbrite for: {search_term}")
                resp = http_requests.get(url, headers=self.HEADERS, timeout=30)

                if resp.status_code != 200:
                    self.logger.warning(f"HTTP {resp.status_code} for {url}")
                    continue

                html = resp.text
                items.extend(self._parse_eventbrite_html(html, search_term))

                # Be respectful with rate limiting
                time.sleep(2)

            except Exception as e:
                self.logger.warning(f"Error fetching Eventbrite {search_term}: {e}")
                continue

        return items

    def _parse_eventbrite_html(self, html: str, search_term: str) -> list[ScrapedItem]:
        """Parse Eventbrite HTML for food events."""
        items = []

        # Look for JSON-LD structured data
        pattern = r'<script[^>]*type="application/ld\+json"[^>]*>(.*?)</script>'
        matches = re.findall(pattern, html, re.DOTALL)

        for match in matches:
            try:
                data = json.loads(match)
                events = data if isinstance(data, list) else [data]

                for event in events:
                    if event.get('@type') != 'Event':
                        continue

                    title = event.get('name', '').strip()
                    if not title:
                        continue

                    # Extract location
                    location = "Fresno, CA"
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

                    # Determine neighborhood
                    neighborhood = self._detect_neighborhood(location, title)

                    items.append(ScrapedItem(
                        title=title,
                        source=f"{self.name}_eventbrite",
                        category='food_events',
                        description=event.get('description', '')[:300] if event.get('description') else None,
                        event_date=event.get('startDate', ''),
                        location=location,
                        url=event.get('url', ''),
                        raw_data={
                            'search_term': search_term,
                            'neighborhood': neighborhood,
                            'source_type': 'eventbrite',
                        }
                    ))

            except (json.JSONDecodeError, TypeError):
                continue

        return items

    def _scrape_fresno_street_eats(self) -> list[ScrapedItem]:
        """Try to scrape Fresno Street Eats social media for food events."""
        items = []

        # Try to find their Linktree or website
        try:
            page = self.start_browser()

            # Check if they have a Linktree
            linktree_url = "https://linktr.ee/fresnostreeteats"
            try:
                self.logger.info(f"Checking Fresno Street Eats Linktree: {linktree_url}")
                page.goto(linktree_url, wait_until='domcontentloaded', timeout=15000)
                self.wait()

                # Look for event links
                links = page.query_selector_all('a[href*="eventbrite"], a[href*="event"]')
                for link in links[:5]:
                    try:
                        href = link.get_attribute('href')
                        text = link.inner_text().strip()
                        if href and text and len(text) > 5:
                            items.append(ScrapedItem(
                                title=text,
                                source=f"{self.name}_fresnostreeteats",
                                category='food_events',
                                description="Food event from Fresno Street Eats",
                                location="Fresno area",
                                url=href,
                                raw_data={'source_type': 'fresno_street_eats'}
                            ))
                    except Exception:
                        continue

            except PlaywrightTimeout:
                self.logger.debug("Fresno Street Eats Linktree not accessible")

        except Exception as e:
            self.logger.warning(f"Error scraping Fresno Street Eats: {e}")
        finally:
            self.stop_browser()

        return items

    def _scrape_facebook_food_events(self) -> list[ScrapedItem]:
        """
        Try to find food events from Facebook.
        Note: Facebook heavily restricts scraping, so this is best-effort.
        """
        items = []

        # Facebook events search URL patterns
        search_terms = ['food truck fresno', 'night market fresno', 'food festival fresno']

        try:
            page = self.start_browser()

            for term in search_terms[:2]:
                try:
                    # Try Google search for Facebook events
                    google_url = f"https://www.google.com/search?q={term.replace(' ', '+')}+site:facebook.com/events"
                    self.logger.info(f"Searching Google for Facebook events: {term}")
                    page.goto(google_url, wait_until='domcontentloaded', timeout=15000)
                    self.wait()

                    # Extract any Facebook event links from Google results
                    links = page.query_selector_all('a[href*="facebook.com/events"]')
                    for link in links[:3]:
                        try:
                            href = link.get_attribute('href')
                            # Get parent element text for title
                            parent = link.query_selector('h3')
                            if parent:
                                title = parent.inner_text().strip()
                                if title and 'facebook' not in title.lower():
                                    items.append(ScrapedItem(
                                        title=title,
                                        source=f"{self.name}_facebook",
                                        category='food_events',
                                        description="Food event found via search",
                                        location="Fresno area",
                                        url=href,
                                        raw_data={'source_type': 'facebook_search'}
                                    ))
                        except Exception:
                            continue

                except PlaywrightTimeout:
                    continue

        except Exception as e:
            self.logger.warning(f"Error searching Facebook events: {e}")
        finally:
            self.stop_browser()

        return items

    def _detect_neighborhood(self, location: str, title: str) -> str:
        """Detect Fresno neighborhood from location or title."""
        combined = f"{location} {title}".lower()

        neighborhoods = {
            'tower': 'Tower District',
            'tower district': 'Tower District',
            'olive ave': 'Tower District',
            'fig garden': 'Fig Garden',
            'old town clovis': 'Old Town Clovis',
            'clovis old town': 'Old Town Clovis',
            'pollasky': 'Old Town Clovis',
            'river park': 'River Park',
            'blackstone': 'North Fresno',
            'herndon': 'North Fresno',
            'downtown fresno': 'Downtown',
            'fulton': 'Downtown',
            'mariposa': 'Downtown',
        }

        for keyword, neighborhood in neighborhoods.items():
            if keyword in combined:
                return neighborhood

        return 'Fresno'

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance score for food events."""
        score = 7  # Higher base score for food content

        text = f"{item.title} {item.description or ''}".lower()

        # High relevance keywords
        high_keywords = [
            'food truck', 'night market', 'tasting', 'grand opening',
            'new restaurant', 'pop-up', 'festival', 'fresno', 'clovis',
            'tower', 'free', 'family',
        ]

        for keyword in high_keywords:
            if keyword in text:
                score += 1

        return max(0, min(10, score))


if __name__ == "__main__":
    scraper = FoodEventsScraper(headless=False)
    result = scraper.run()
    print(f"Result: {result}")
