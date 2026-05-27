"""
Real Estate Market Data Scraper

Aggregates real estate market data for Fresno/Clovis area:
- Median prices
- Inventory levels
- Market trends
- Permit filings (indicator of new construction)
"""

from datetime import datetime
from typing import Any

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class RealEstateScraper(BaseScraper):
    """Scraper for local real estate market data."""

    SOURCES = {
        'redfin': {
            'url': 'https://www.redfin.com/city/6737/CA/Fresno/housing-market',
            'name': 'Redfin Fresno Market'
        },
        'redfin_clovis': {
            'url': 'https://www.redfin.com/city/3457/CA/Clovis/housing-market',
            'name': 'Redfin Clovis Market'
        },
        'zillow': {
            'url': 'https://www.zillow.com/fresno-ca/home-values/',
            'name': 'Zillow Fresno'
        }
    }

    @property
    def name(self) -> str:
        return "real_estate"

    @property
    def source_url(self) -> str:
        return "multiple"

    def scrape(self) -> list[ScrapedItem]:
        """
        Scrape real estate market data.

        Returns:
            List of scraped market data items
        """
        items: list[ScrapedItem] = []
        page = self.start_browser()

        # Scrape Redfin market data
        for source_id, source_info in self.SOURCES.items():
            try:
                self.logger.info(f"Scraping {source_info['name']}")
                source_items = self._scrape_source(page, source_id, source_info)
                items.extend(source_items)
                self.wait()
            except Exception as e:
                self.logger.warning(f"Failed to scrape {source_info['name']}: {e}")
                continue

        # Generate seasonal home maintenance tips
        items.extend(self._generate_seasonal_tips())

        return items

    def _scrape_source(self, page: Page, source_id: str, source_info: dict) -> list[ScrapedItem]:
        """Scrape a single real estate data source."""
        items = []

        try:
            page.goto(source_info['url'], wait_until='networkidle', timeout=45000)
            self.wait()
        except PlaywrightTimeout:
            self.logger.warning(f"Timeout loading {source_info['name']}")
            return items

        if 'redfin' in source_id:
            items = self._scrape_redfin(page, source_id, source_info)
        elif 'zillow' in source_id:
            items = self._scrape_zillow(page, source_info)

        return items

    def _scrape_redfin(self, page: Page, source_id: str, source_info: dict) -> list[ScrapedItem]:
        """Scrape Redfin housing market data."""
        items = []

        try:
            # Redfin shows key stats in their market overview
            page_text = page.inner_text('body')

            # Try to extract key metrics
            metrics = {}

            # Look for median sale price
            selectors_data = [
                ('.HomeMarketSummary', 'market_summary'),
                ('.MarketTrends', 'trends'),
                ('[data-rf-test-id="abp-homeEstimate"]', 'estimate'),
                ('.statsValue', 'stats')
            ]

            for selector, key in selectors_data:
                try:
                    el = page.query_selector(selector)
                    if el:
                        metrics[key] = el.inner_text()
                except Exception:
                    continue

            # Extract specific numbers using patterns
            import re

            # Median price pattern
            price_match = re.search(r'\$[\d,]+[KkMm]?', page_text)
            if price_match:
                metrics['median_price'] = price_match.group()

            # Homes sold pattern
            sold_match = re.search(r'(\d+)\s*homes?\s*(sold|were sold)', page_text, re.IGNORECASE)
            if sold_match:
                metrics['homes_sold'] = sold_match.group(1)

            # Days on market
            dom_match = re.search(r'(\d+)\s*days?\s*(on market|DOM)', page_text, re.IGNORECASE)
            if dom_match:
                metrics['days_on_market'] = dom_match.group(1)

            # Create market update item
            area = "Clovis" if "clovis" in source_id else "Fresno"

            if metrics:
                description_parts = []
                if metrics.get('median_price'):
                    description_parts.append(f"Median price: {metrics['median_price']}")
                if metrics.get('homes_sold'):
                    description_parts.append(f"{metrics['homes_sold']} homes sold recently")
                if metrics.get('days_on_market'):
                    description_parts.append(f"Average {metrics['days_on_market']} days on market")

                items.append(ScrapedItem(
                    title=f"{area} Real Estate Market Update",
                    source=f"{self.name}_redfin",
                    category='real_estate',
                    description=" | ".join(description_parts) if description_parts else f"Housing market data for {area}, CA",
                    url=source_info['url'],
                    homeowner_relevance_score=8,
                    raw_data={'metrics': metrics, 'area': area}
                ))

        except Exception as e:
            self.logger.warning(f"Error parsing Redfin data: {e}")

        return items

    def _scrape_zillow(self, page: Page, source_info: dict) -> list[ScrapedItem]:
        """Scrape Zillow home values data."""
        items = []

        try:
            page_text = page.inner_text('body')

            import re

            # Look for Zestimate/home value
            value_match = re.search(r'home value[:\s]+\$[\d,]+', page_text, re.IGNORECASE)
            change_match = re.search(r'([+-]?\d+\.?\d*%)\s*(over|from|change)', page_text, re.IGNORECASE)

            description = "Fresno area home value trends"
            if value_match:
                description = value_match.group()
            if change_match:
                description += f" ({change_match.group(1)} change)"

            items.append(ScrapedItem(
                title="Fresno Home Values Update",
                source=f"{self.name}_zillow",
                category='real_estate',
                description=description,
                url=source_info['url'],
                homeowner_relevance_score=8
            ))

        except Exception as e:
            self.logger.warning(f"Error parsing Zillow data: {e}")

        return items

    def _generate_seasonal_tips(self) -> list[ScrapedItem]:
        """Generate seasonal home maintenance tips based on current month."""
        items = []
        month = datetime.now().month

        # Seasonal tips for Central Valley climate
        seasonal_tips = {
            # Winter (Dec-Feb)
            12: [
                ("Winter Home Prep: Check Your Heating System",
                 "Central Valley winters can get cold! Schedule your HVAC inspection before the coldest months. Check weatherstripping and insulation."),
                ("Fog Season Safety",
                 "Tule fog is here. Check your outdoor lighting and make sure your address is visible for emergency services."),
            ],
            1: [
                ("New Year Home Maintenance Checklist",
                 "Start the year right: test smoke detectors, check fire extinguishers, clean gutters, and inspect your roof."),
                ("Winter Watering Tips",
                 "Even in winter, Valley landscapes need occasional watering. Water established trees once a month during dry spells."),
            ],
            2: [
                ("Spring Prep: Plan Your Garden",
                 "February is planning time! Start seeds indoors and prepare garden beds for Central Valley's early spring."),
            ],
            # Spring (Mar-May)
            3: [
                ("Spring HVAC Maintenance",
                 "Before the heat hits, schedule your AC tune-up. Valley summers demand a lot from cooling systems."),
                ("Allergy Season Home Tips",
                 "Valley pollen is intense. Replace HVAC filters, clean ducts, and consider a HEPA air purifier."),
            ],
            4: [
                ("Irrigation System Check",
                 "Turn on your sprinklers and check for leaks, broken heads, and coverage. Valley summers require efficient watering."),
                ("Termite Season Alert",
                 "Spring swarmers are active. Schedule a termite inspection if you haven't had one recently."),
            ],
            5: [
                ("Pool Opening Season",
                 "Time to open the pool! Check equipment, balance chemicals, and ensure fencing meets safety codes."),
                ("Pre-Summer AC Prep",
                 "Don't wait until the first 100° day. Get your AC serviced now and check attic insulation."),
            ],
            # Summer (Jun-Aug)
            6: [
                ("Beat the Valley Heat",
                 "100°+ temps are here. Check weatherstripping, add window film, and consider solar screens to reduce cooling costs."),
                ("Summer Watering Schedule",
                 "Water early morning only. Most Valley cities have watering restrictions - check your schedule."),
            ],
            7: [
                ("Mid-Summer Home Safety",
                 "Peak fire season: clear defensible space around your home, check smoke detectors, have an evacuation plan."),
                ("Energy Saving Tips for Triple-Digit Heat",
                 "Use ceiling fans, close blinds during the day, and consider a programmable thermostat to manage costs."),
            ],
            8: [
                ("Back to School Home Prep",
                 "Create homework spaces, check outdoor safety for playing kids, and review home security as routines change."),
                ("Late Summer Landscaping",
                 "Start planning fall planting. Valley gardeners can plant in September for best results."),
            ],
            # Fall (Sep-Nov)
            9: [
                ("Fall Planting Season",
                 "Best time to plant in the Valley! Cooler temps and winter rains help new plants establish."),
                ("Heating System Check",
                 "Before you need it, have your furnace inspected. Replace filters and check carbon monoxide detectors."),
            ],
            10: [
                ("Winter Prep Checklist",
                 "Clean gutters, check roof for damage, service heating system, and winterize irrigation."),
                ("Big Fresno Fair Season",
                 "It's fair time! Also a great time to meet local home service providers at vendor booths."),
            ],
            11: [
                ("Holiday Home Safety",
                 "Check electrical capacity for decorations, test smoke alarms, and plan for holiday guests."),
                ("End of Year Home Projects",
                 "Finish outdoor projects before winter rains. Check for tax-deductible home improvements."),
            ],
        }

        tips = seasonal_tips.get(month, [])
        for title, description in tips:
            items.append(ScrapedItem(
                title=title,
                source=f"{self.name}_seasonal",
                category='home',
                description=description,
                homeowner_relevance_score=9,  # Highly relevant to homeowners
                raw_data={'month': month, 'type': 'seasonal_tip'}
            ))

        return items

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Calculate relevance for real estate content."""
        # All real estate content is highly relevant to homeowners
        if item.category == 'real_estate':
            return 8
        elif 'seasonal' in item.source:
            return 9  # Seasonal tips are very actionable
        return 7


if __name__ == "__main__":
    scraper = RealEstateScraper(headless=False)
    result = scraper.run()
    print(f"Result: {result}")
