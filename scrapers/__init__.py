"""
The 559 Newsletter - Content Scrapers

Playwright-based and API/RSS scrapers for aggregating local content
for the Fresno/Clovis metro area.
"""

from .base import BaseScraper, ScrapedItem
from .fresno_events import FresnoEventscraper
from .clovis_events import ClovisEventScraper
from .venues import VenueEventsScraper
from .real_estate import RealEstateScraper
from .weather import WeatherScraper
from .eventbrite import EventbriteScraper
from .local_news import LocalNewsScraper

__all__ = [
    'BaseScraper',
    'ScrapedItem',
    'FresnoEventscraper',
    'ClovisEventScraper',
    'VenueEventsScraper',
    'RealEstateScraper',
    'WeatherScraper',
    'EventbriteScraper',
    'LocalNewsScraper',
]
