"""
Fresno Bee Events Scraper — curl via subprocess + BeautifulSoup

Why subprocess instead of requests?
  Cloudflare's WAF on McClatchy properties drops urllib3-based connections
  silently (TLS / HTTP-fingerprint sensitivity) and returns read timeouts.
  curl from the same host succeeds with a 200 — different TLS handshake
  signature and HTTP/2 support. We shell out to the system curl binary,
  feed the body to BeautifulSoup, and extract <article> story-card titles
  from the Entertainment landing.

Even with curl, this site is *unreliable* from datacenter IPs: Cloudflare
intermittently challenges or rate-limits after pattern detection. The
scraper logs each attempt, gracefully returns 0 on failure, and never
crashes the broader pipeline.
"""

import subprocess
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import BaseScraper, ScrapedItem


_CURL_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

_NON_EVENT_TITLE_WORDS = {
    "killed", "crash", "shooting", "stabbing", "arrested", "fire",
    "victim", "suspect", "police", "deputies", "fatal", "investigation",
    "lawsuit", "indicted", "convicted", "homicide", "burglary",
}


class FresnoBeeEventsScraper(BaseScraper):
    """Scraper for Fresno Bee entertainment / things-to-do listings."""

    CANDIDATE_URLS = [
        "https://www.fresnobee.com/entertainment/",
        "https://www.fresnobee.com/things-to-do/",
        "https://www.fresnobee.com/things-to-do/local-events/",
    ]

    @property
    def name(self) -> str:
        return "fresno_bee_events"

    @property
    def source_url(self) -> str:
        return self.CANDIDATE_URLS[0]

    def scrape(self) -> list[ScrapedItem]:
        items: list[ScrapedItem] = []
        seen_urls: set[str] = set()

        for url in self.CANDIDATE_URLS:
            html = self._curl_fetch(url)
            if not html:
                continue
            page_items = self._parse_html(html, base_url=url)
            added = 0
            for item in page_items:
                key = item.url or item.title.lower()
                if key in seen_urls:
                    continue
                seen_urls.add(key)
                items.append(item)
                added += 1
            self.logger.info(f"  parsed {added} unique items from {url}")
            if added > 0:
                break  # one productive page is enough; don't antagonize the WAF

        return items

    def _curl_fetch(self, url: str) -> str | None:
        """Run system curl with browser-realistic headers. Returns body text or None."""
        cmd = [
            "curl", "-sS",
            "-A", _CURL_UA,
            "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "-H", "Accept-Language: en-US,en;q=0.9",
            "-H", "Referer: https://www.google.com/",
            "--compressed", "-L", "--max-time", "15",
            "-w", "\n___HTTP_STATUS:%{http_code}",
            url,
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        except subprocess.TimeoutExpired:
            self.logger.warning(f"  curl timeout on {url}")
            return None

        body = r.stdout or ""
        # Split off the http-status sentinel we appended via -w
        if "___HTTP_STATUS:" in body:
            body, _, status = body.rpartition("___HTTP_STATUS:")
            status_code = status.strip()
        else:
            status_code = "?"

        if r.returncode != 0:
            self.logger.warning(f"  curl rc={r.returncode} on {url}: {(r.stderr or '').strip()[:120]}")
            return None
        if status_code != "200":
            self.logger.warning(f"  HTTP {status_code} on {url} (Cloudflare may be blocking)")
            return None
        if len(body) < 1000:
            self.logger.warning(f"  body too small ({len(body)} bytes) on {url}")
            return None

        self.logger.info(f"  curl HTTP 200, {len(body)} bytes from {url}")
        return body

    def _parse_html(self, html: str, base_url: str) -> list[ScrapedItem]:
        soup = BeautifulSoup(html, "html.parser")
        out: list[ScrapedItem] = []

        articles = soup.find_all("article")
        if not articles:
            return out

        for art in articles[:40]:
            try:
                heading = art.find(["h1", "h2", "h3", "h4"]) or art.find(
                    "a", class_=lambda c: c and "headline" in c.lower()
                )
                if not heading:
                    continue
                title = heading.get_text(strip=True)
                if not title or len(title) < 5:
                    continue
                low = title.lower()
                if any(w in low for w in _NON_EVENT_TITLE_WORDS):
                    continue

                link = heading.find("a") if heading.name in ("h1", "h2", "h3", "h4") else heading
                href = link.get("href") if link else None
                url = urljoin(base_url, href) if href else None

                deck = art.find(
                    ["p", "div"],
                    class_=lambda c: c and ("summary" in c.lower() or "deck" in c.lower() or "excerpt" in c.lower()),
                )
                description = deck.get_text(strip=True)[:500] if deck else None

                out.append(
                    ScrapedItem(
                        title=title,
                        source=self.name,
                        category="event",
                        description=description,
                        location="Fresno, CA",
                        url=url,
                    )
                )
            except Exception as e:
                self.logger.debug(f"  parse fail: {e}")
                continue

        return out

    def calculate_relevance_score(self, item: ScrapedItem) -> int:
        score = 5
        text = f"{item.title} {item.description or ''}".lower()
        for kw in [
            "festival", "concert", "parade", "farmers market", "fair",
            "tasting", "opening", "show", "exhibit", "live music",
            "things to do", "weekend",
        ]:
            if kw in text:
                score += 1
        return max(0, min(10, int(score)))


if __name__ == "__main__":
    scraper = FresnoBeeEventsScraper(headless=True)
    print(scraper.run())
