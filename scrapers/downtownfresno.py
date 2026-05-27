"""
Downtown Fresno Partnership Events Scraper — Playwright

downtownfresno.org runs on the ctykit.com CMS and embeds events via a JS
widget. Tries multiple candidate URLs since the calendar location moves; uses
networkidle + wait + broad selector probes since the markup has no stable
"event"-class anchor.

Returns 0 cleanly when the widget hasn't loaded any events for the period —
which appears to be the common case during slow weeks on this site.
"""

from urllib.parse import urljoin

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class DowntownFresnoScraper(BaseScraper):
    """Scraper for downtownfresno.org events calendar."""

    CANDIDATE_URLS = [
        "https://www.downtownfresno.org/things-to-do/events-calendar",
        "https://www.downtownfresno.org/things-to-do/",
        "https://www.downtownfresno.org/calendar",
        "https://www.downtownfresno.org/events",
    ]

    @property
    def name(self) -> str:
        return "downtownfresno"

    @property
    def source_url(self) -> str:
        return self.CANDIDATE_URLS[0]

    def scrape(self) -> list[ScrapedItem]:
        items: list[ScrapedItem] = []
        page = self.start_browser()

        for url in self.CANDIDATE_URLS:
            try:
                self.logger.info(f"Navigating to {url}")
                page.goto(url, wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(3500)
                page_items = self._extract(page, base_url=url)
                if page_items:
                    self.logger.info(f"  {len(page_items)} items from {url}")
                    items.extend(page_items)
                    break
            except PlaywrightTimeout:
                self.logger.warning(f"  timeout on {url}")
                continue
            except Exception as e:
                self.logger.warning(f"  error on {url}: {e}")
                continue

        return items

    def _extract(self, page: Page, base_url: str) -> list[ScrapedItem]:
        """Probe several selector strategies — Tribe Events, ctykit cards, and
        bare event-link patterns. First strategy that yields items wins."""

        results = page.evaluate("""() => {
            const out = [];
            const seen = new Set();

            const addCandidate = (title, href, date, location) => {
                if (!title || title.length < 5) return;
                const key = href || title.toLowerCase();
                if (seen.has(key)) return;
                // Filter out obvious nav links
                const low = title.toLowerCase();
                if (/^(home|about|contact|menu|toggle|search|skip to|main menu)$/i.test(title)) return;
                if (/event and meeting spaces|submit (an? )?event|sponsor|advertise/i.test(low)) return;
                seen.add(key);
                out.push({ title: title.slice(0, 300), href: href || null, date, location });
            };

            // Strategy 1: Tribe Events (The Events Calendar plugin)
            document.querySelectorAll('.tribe-events-calendar-list__event').forEach(el => {
                const t = el.querySelector('.tribe-events-calendar-list__event-title');
                const link = el.querySelector('a');
                const time = el.querySelector('time, [class*="event-datetime"]');
                const loc = el.querySelector('[class*="venue"]');
                if (t) addCandidate(t.textContent.trim(),
                    link ? link.getAttribute('href') : null,
                    time ? (time.getAttribute('datetime') || time.textContent.trim()) : null,
                    loc ? loc.textContent.trim() : null);
            });
            if (out.length) return out;

            // Strategy 2: ctykit card structure — cards in a calendar grid
            document.querySelectorAll('[class*="card" i][class*="event" i], .listing-card, article').forEach(el => {
                const headEl = el.querySelector('h1, h2, h3, h4');
                if (!headEl) return;
                const linkEl = el.querySelector('a');
                const date = el.querySelector('time, [class*="date" i]');
                const loc = el.querySelector('[class*="location" i], [class*="venue" i]');
                addCandidate(headEl.textContent.trim(),
                    linkEl ? linkEl.getAttribute('href') : null,
                    date ? (date.getAttribute('datetime') || date.textContent.trim()) : null,
                    loc ? loc.textContent.trim() : null);
            });
            if (out.length) return out;

            // Strategy 3: bare event-path links (whatever the CMS settled on)
            document.querySelectorAll('a[href*="/event/"], a[href*="/events/"]').forEach(a => {
                const href = a.getAttribute('href') || '';
                if (/\\/events?\\/?$/.test(href)) return;
                const heading = a.querySelector('h1, h2, h3, h4, h5');
                const title = (heading ? heading.textContent : a.textContent).trim();
                addCandidate(title, href, null, null);
            });
            return out;
        }""")

        items: list[ScrapedItem] = []
        for r in results[:40]:
            try:
                href = r.get("href") or ""
                url = urljoin(base_url, href) if href else None
                items.append(
                    ScrapedItem(
                        title=r.get("title") or "Untitled",
                        source=self.name,
                        category="event",
                        description=None,
                        event_date=r.get("date"),
                        location=r.get("location") or "Downtown Fresno, CA",
                        url=url,
                    )
                )
            except Exception as e:
                self.logger.debug(f"  build item fail: {e}")
                continue
        return items

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        score = 7  # downtown content is high-signal local
        text = f"{item.title} {item.description or ''}".lower()
        for kw in [
            "festival", "concert", "art hop", "arthop", "market",
            "parade", "show", "live music", "free", "family",
        ]:
            if kw in text:
                score += 1
        return max(0, min(10, int(score)))


if __name__ == "__main__":
    scraper = DowntownFresnoScraper(headless=True)
    print(scraper.run())
