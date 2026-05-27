"""
Visit Fresno County Events Scraper — Playwright

The visitfresnocounty.org events calendar is a JS-rendered Simpleview widget;
events appear in the DOM only after the page reaches networkidle. The reliable
post-render selector pattern is anchor tags pointing at /event/... paths, each
containing a heading element with the event title.
"""

from urllib.parse import urljoin

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .base import BaseScraper, ScrapedItem


class VisitFresnoScraper(BaseScraper):
    """Scraper for visitfresnocounty.org events calendar."""

    CANDIDATE_URLS = [
        "https://www.visitfresnocounty.org/events/",
        "https://www.visitfresnocounty.org/things-to-do/events/",
    ]

    @property
    def name(self) -> str:
        return "visit_fresno"

    @property
    def source_url(self) -> str:
        return self.CANDIDATE_URLS[0]

    def scrape(self) -> list[ScrapedItem]:
        items: list[ScrapedItem] = []
        page = self.start_browser()

        for url in self.CANDIDATE_URLS:
            try:
                self.logger.info(f"Navigating to {url}")
                # Use networkidle so the JS-loaded calendar widget actually fills in.
                page.goto(url, wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(3000)  # extra settle for lazy chunks
                page_items = self._extract_via_event_links(page, base_url=url)
                if page_items:
                    self.logger.info(f"  {len(page_items)} items from {url}")
                    items.extend(page_items)
                    break  # one productive URL is enough
            except PlaywrightTimeout:
                self.logger.warning(f"  timeout on {url}")
                continue
            except Exception as e:
                self.logger.warning(f"  error on {url}: {e}")
                continue

        return items

    def _extract_via_event_links(self, page: Page, base_url: str) -> list[ScrapedItem]:
        """Pull events out of the rendered DOM via <a href="/event/..."> wrappers.

        Each event link contains a heading element with the title; we deduplicate
        by URL to collapse repeated cards from grid + list views.
        """
        results = page.evaluate("""() => {
            const seen = new Set();
            const out = [];
            const anchors = document.querySelectorAll('a[href*="/event/"], a[href*="/events/"]');
            for (const a of anchors) {
                const href = a.getAttribute("href") || "";
                // Skip the events index URL itself
                if (/\\/events\\/?$/.test(href)) continue;
                if (seen.has(href)) continue;

                const heading = a.querySelector("h1, h2, h3, h4, h5");
                let title = heading ? heading.textContent.trim() : "";
                if (!title) {
                    // Sometimes the title is just the anchor text
                    title = (a.textContent || "").trim();
                }
                if (!title || title.length < 4) continue;

                // Look for sibling/descendant date and location
                const dateEl = a.querySelector("time, [class*='date' i], [class*='Date']");
                const locEl = a.querySelector("[class*='location' i], [class*='venue' i]");

                seen.add(href);
                out.push({
                    title: title.slice(0, 300),
                    href,
                    date: dateEl ? (dateEl.getAttribute("datetime") || dateEl.textContent.trim()) : null,
                    location: locEl ? locEl.textContent.trim() : null,
                });
                if (out.length >= 40) break;
            }
            return out;
        }""")

        items: list[ScrapedItem] = []
        for r in results:
            try:
                href = r.get("href") or ""
                url = urljoin(base_url, href) if href else None
                items.append(
                    ScrapedItem(
                        title=r.get("title") or "Untitled",
                        source=self.name,
                        category="event",
                        description=None,  # not in card markup; would require detail-page fetch
                        event_date=r.get("date"),
                        location=r.get("location") or "Fresno County, CA",
                        url=url,
                    )
                )
            except Exception as e:
                self.logger.debug(f"  build item fail: {e}")
                continue

        return items

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        score = 6  # curated tourism listings
        text = f"{item.title} {item.description or ''}".lower()
        for kw in [
            "festival", "concert", "wine", "tasting", "food", "art",
            "outdoor", "family", "fair", "farmers market", "music",
            "exhibition", "show", "tour",
        ]:
            if kw in text:
                score += 1
        return max(0, min(10, int(score)))


if __name__ == "__main__":
    scraper = VisitFresnoScraper(headless=True)
    print(scraper.run())
