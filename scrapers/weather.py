"""
Weather and Utility Information Scraper

Aggregates weather data and utility information for Fresno/Clovis:
- Weather forecasts and alerts (heat advisories, fog warnings)
- PG&E rate information
- Water district announcements
"""

import json
from datetime import datetime
from typing import Any

import requests

from .base import BaseScraper, ScrapedItem

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config


class WeatherScraper(BaseScraper):
    """Scraper for weather and utility information."""

    # Fresno coordinates
    FRESNO_LAT = 36.7378
    FRESNO_LON = -119.7871

    @property
    def name(self) -> str:
        return "weather_utility"

    @property
    def source_url(self) -> str:
        return "https://api.openweathermap.org"

    def scrape(self) -> list[ScrapedItem]:
        """
        Fetch weather data and generate relevant homeowner content.

        Returns:
            List of scraped items
        """
        items: list[ScrapedItem] = []

        # Get weather data
        items.extend(self._get_weather_data())

        # Generate weather-related homeowner tips
        items.extend(self._generate_weather_tips())

        return items

    def _get_weather_data(self) -> list[ScrapedItem]:
        """Fetch weather from OpenWeatherMap API."""
        items = []

        try:
            config = get_config()
            api_key = config.get('weather', {}).get('api_key')

            if not api_key or api_key == 'your_openweathermap_api_key':
                self.logger.warning("Weather API key not configured")
                return self._get_nws_weather()

            # Current weather
            current_url = (
                f"https://api.openweathermap.org/data/2.5/weather"
                f"?lat={self.FRESNO_LAT}&lon={self.FRESNO_LON}"
                f"&appid={api_key}&units=imperial"
            )

            response = requests.get(current_url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                items.extend(self._parse_current_weather(data))

            # Forecast
            forecast_url = (
                f"https://api.openweathermap.org/data/2.5/forecast"
                f"?lat={self.FRESNO_LAT}&lon={self.FRESNO_LON}"
                f"&appid={api_key}&units=imperial"
            )

            response = requests.get(forecast_url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                items.extend(self._parse_forecast(data))

        except Exception as e:
            self.logger.warning(f"Error fetching weather: {e}")
            # Fallback to NWS
            items.extend(self._get_nws_weather())

        return items

    def _get_nws_weather(self) -> list[ScrapedItem]:
        """Fallback: Get weather from National Weather Service (free, no API key)."""
        items = []

        try:
            # NWS API for Fresno
            point_url = f"https://api.weather.gov/points/{self.FRESNO_LAT},{self.FRESNO_LON}"

            headers = {
                'User-Agent': 'The559Newsletter/1.0 (contact@example.com)'
            }

            response = requests.get(point_url, headers=headers, timeout=10)
            if response.status_code != 200:
                return items

            point_data = response.json()
            forecast_url = point_data.get('properties', {}).get('forecast')

            if forecast_url:
                response = requests.get(forecast_url, headers=headers, timeout=10)
                if response.status_code == 200:
                    forecast_data = response.json()
                    periods = forecast_data.get('properties', {}).get('periods', [])

                    if periods:
                        # Get next few days
                        for period in periods[:4]:
                            name = period.get('name', '')
                            forecast = period.get('detailedForecast', '')
                            temp = period.get('temperature', '')
                            temp_unit = period.get('temperatureUnit', 'F')

                            # Check for alerts/advisories
                            if any(word in forecast.lower() for word in ['advisory', 'warning', 'alert', 'excessive']):
                                items.append(ScrapedItem(
                                    title=f"Weather Alert: {name}",
                                    source=f"{self.name}_nws",
                                    category='weather',
                                    description=f"{temp}°{temp_unit} - {forecast}",
                                    homeowner_relevance_score=9,
                                    raw_data={'period': name, 'temp': temp}
                                ))

                        # Create weekly summary
                        items.append(ScrapedItem(
                            title="Fresno Weather This Week",
                            source=f"{self.name}_nws",
                            category='weather',
                            description=self._create_weekly_summary(periods[:7]),
                            url="https://forecast.weather.gov/MapClick.php?lat=36.7378&lon=-119.7871",
                            homeowner_relevance_score=6,
                            raw_data={'periods': [p.get('name') for p in periods[:7]]}
                        ))

        except Exception as e:
            self.logger.warning(f"Error fetching NWS weather: {e}")

        return items

    def _parse_current_weather(self, data: dict) -> list[ScrapedItem]:
        """Parse OpenWeatherMap current weather data."""
        items = []

        try:
            temp = data.get('main', {}).get('temp')
            feels_like = data.get('main', {}).get('feels_like')
            humidity = data.get('main', {}).get('humidity')
            description = data.get('weather', [{}])[0].get('description', '')

            # Check for extreme conditions
            if temp and temp > 100:
                items.append(ScrapedItem(
                    title="Excessive Heat in Fresno",
                    source=f"{self.name}_owm",
                    category='weather',
                    description=f"Current: {temp:.0f}°F (feels like {feels_like:.0f}°F). {description.title()}. Stay hydrated and check on neighbors!",
                    homeowner_relevance_score=9,
                    raw_data={'temp': temp, 'type': 'heat_alert'}
                ))
            elif temp and temp < 32:
                items.append(ScrapedItem(
                    title="Freeze Warning for Fresno",
                    source=f"{self.name}_owm",
                    category='weather',
                    description=f"Current: {temp:.0f}°F. Protect outdoor plants and exposed pipes!",
                    homeowner_relevance_score=9,
                    raw_data={'temp': temp, 'type': 'freeze_alert'}
                ))

        except Exception as e:
            self.logger.debug(f"Error parsing current weather: {e}")

        return items

    def _parse_forecast(self, data: dict) -> list[ScrapedItem]:
        """Parse OpenWeatherMap forecast data."""
        items = []

        try:
            forecasts = data.get('list', [])

            # Check for upcoming extreme conditions
            extreme_heat = []
            freeze = []

            for fc in forecasts[:16]:  # Next 2 days
                temp = fc.get('main', {}).get('temp')
                dt_txt = fc.get('dt_txt', '')

                if temp and temp > 105:
                    extreme_heat.append((dt_txt, temp))
                elif temp and temp < 32:
                    freeze.append((dt_txt, temp))

            if extreme_heat:
                items.append(ScrapedItem(
                    title="Extreme Heat Expected",
                    source=f"{self.name}_owm",
                    category='weather',
                    description=f"Temps above 105°F expected. Limit outdoor activities and keep pets inside.",
                    homeowner_relevance_score=9,
                    raw_data={'forecast': extreme_heat[:3]}
                ))

            if freeze:
                items.append(ScrapedItem(
                    title="Freeze Warning Coming",
                    source=f"{self.name}_owm",
                    category='weather',
                    description="Freezing temps expected. Protect citrus trees, wrap exposed pipes, bring pets inside.",
                    homeowner_relevance_score=9,
                    raw_data={'forecast': freeze[:3]}
                ))

        except Exception as e:
            self.logger.debug(f"Error parsing forecast: {e}")

        return items

    def _create_weekly_summary(self, periods: list) -> str:
        """Create a readable weekly forecast summary."""
        if not periods:
            return "Forecast unavailable"

        summary_parts = []
        for period in periods[:4]:
            name = period.get('name', '')
            temp = period.get('temperature', '')
            short = period.get('shortForecast', '')
            summary_parts.append(f"{name}: {temp}°F, {short}")

        return " | ".join(summary_parts)

    def _generate_weather_tips(self) -> list[ScrapedItem]:
        """Generate weather-related homeowner tips based on season."""
        items = []
        month = datetime.now().month

        # Valley-specific weather tips
        if month in [12, 1, 2]:  # Fog season
            items.append(ScrapedItem(
                title="Tule Fog Safety Reminder",
                source=f"{self.name}_tips",
                category='weather',
                description="Dense tule fog is common in the Valley. Drive with low beams, maintain distance, and ensure your home's outdoor lighting is working for visibility.",
                homeowner_relevance_score=8,
                raw_data={'type': 'seasonal_tip', 'season': 'fog'}
            ))

        if month in [6, 7, 8, 9]:  # Heat season
            items.append(ScrapedItem(
                title="Beat the Valley Heat",
                source=f"{self.name}_tips",
                category='weather',
                description="Triple-digit temps mean higher energy bills. Close blinds by 10am, run major appliances at night, and have your AC serviced.",
                homeowner_relevance_score=9,
                raw_data={'type': 'seasonal_tip', 'season': 'heat'}
            ))

        if month in [7, 8, 9, 10]:  # Fire season
            items.append(ScrapedItem(
                title="Fire Season Preparedness",
                source=f"{self.name}_tips",
                category='weather',
                description="Peak fire season in California. Maintain defensible space, check smoke detectors, and have a family emergency plan.",
                homeowner_relevance_score=9,
                raw_data={'type': 'seasonal_tip', 'season': 'fire'}
            ))

        return items

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        """Weather alerts are highly relevant."""
        if 'alert' in item.title.lower() or 'warning' in item.title.lower():
            return 9
        return item.homeowner_relevance_score


if __name__ == "__main__":
    scraper = WeatherScraper()
    result = scraper.run()
    print(f"Result: {result}")
