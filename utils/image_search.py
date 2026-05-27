"""
Unsplash Image Search for The 559 Newsletter

Searches Unsplash for section-relevant images and returns URLs.
Requires UNSPLASH_ACCESS_KEY environment variable.
"""

import os
import re
import json
import urllib.request
import urllib.parse
import urllib.error
import pathlib
from pathlib import Path


# Module-level cache: cleared each time the module is reloaded (once per generation run)
_query_cache: dict[str, str | None] = {}

# Header image queries — full Unsplash queries, one selected per edition.
HEADER_QUERIES = [
    "Fresno California skyline",
    "Central Valley California",
    "San Joaquin Valley sunset",
    "California agriculture landscape",
    "Fresno Tower District",
    "Central Valley farmland golden hour",
    "Fresno downtown architecture",
    "Sierra Nevada foothills California",
    "Fresno mural street art",
    "Central Valley vineyard",
]

# Section modifier rotation — appended to content-derived keywords so the
# same content theme maps to different image queries across editions.
THIS_WEEK_MODIFIERS = [
    "concert hall",
    "outdoor festival",
    "live music venue",
    "community event",
    "stage lights",
    "weekend crowd",
    "performing arts",
    "open mic night",
]

EATS_DRINKS_MODIFIERS = [
    "food truck",
    "farmers market",
    "brunch plate",
    "craft cocktails",
    "downtown restaurant",
    "tacos taqueria",
    "ramen bowl",
    "coffee shop interior",
    "wine bar",
    "Mexican food",
]

AROUND_TOWN_MODIFIERS = [
    "Fresno downtown",
    "neighborhood mural",
    "Central Valley park",
    "California suburb",
    "community garden",
    "farmers market booths",
    "evening street scene",
    "local storefront",
]

SPOTLIGHT_MODIFIERS = [
    "community portrait",
    "small business owner",
    "California neighborhood",
    "Central Valley life",
    "Fresno community",
    "local culture",
]


def _get_access_key() -> str | None:
    """Get Unsplash access key from environment."""
    return os.environ.get("UNSPLASH_ACCESS_KEY")


def search_image(query: str, fallback_query: str | None = None) -> str | None:
    """
    Search Unsplash for a landscape image matching the query.

    Args:
        query: Primary search query
        fallback_query: Fallback query if primary returns no results

    Returns:
        Image URL (regular size, 1080px wide) or None
    """
    access_key = _get_access_key()
    if not access_key:
        return None

    # Check cache first
    if query in _query_cache:
        return _query_cache[query]

    url = _fetch_unsplash(query, access_key)
    if url:
        _query_cache[query] = url
        return url

    # Try fallback query
    if fallback_query:
        if fallback_query in _query_cache:
            return _query_cache[fallback_query]
        url = _fetch_unsplash(fallback_query, access_key)
        _query_cache[fallback_query] = url
        return url

    _query_cache[query] = None
    return None


def _fetch_unsplash(query: str, access_key: str) -> str | None:
    """Make the actual Unsplash API request."""
    params = urllib.parse.urlencode({
        "query": query,
        "per_page": 1,
        "orientation": "landscape",
    })
    api_url = f"https://api.unsplash.com/search/photos?{params}"

    req = urllib.request.Request(api_url)
    req.add_header("Authorization", f"Client-ID {access_key}")

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
            results = data.get("results", [])
            if results:
                return results[0]["urls"]["regular"]
    except (urllib.error.URLError, json.JSONDecodeError, KeyError, OSError):
        pass

    return None


def extract_keywords(text: str, max_keywords: int = 3) -> str:
    """
    Extract 2-3 meaningful keywords from a text body for image searches.

    Strips common stop words and returns the most relevant terms.
    """
    if not text:
        return ""

    # Remove URLs, punctuation, numbers
    cleaned = re.sub(r'https?://\S+', '', text)
    cleaned = re.sub(r'[^\w\s]', ' ', cleaned)
    cleaned = re.sub(r'\d+', '', cleaned)

    stop_words = {
        'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
        'have', 'has', 'had', 'do', 'does', 'did', 'will', 'would', 'could',
        'should', 'may', 'might', 'shall', 'can', 'need', 'dare', 'ought',
        'used', 'to', 'of', 'in', 'for', 'on', 'with', 'at', 'by', 'from',
        'as', 'into', 'through', 'during', 'before', 'after', 'above',
        'below', 'between', 'out', 'off', 'over', 'under', 'again',
        'further', 'then', 'once', 'here', 'there', 'when', 'where', 'why',
        'how', 'all', 'each', 'every', 'both', 'few', 'more', 'most',
        'other', 'some', 'such', 'no', 'nor', 'not', 'only', 'own', 'same',
        'so', 'than', 'too', 'very', 'just', 'because', 'but', 'and', 'or',
        'if', 'while', 'about', 'up', 'its', 'it', 'this', 'that', 'these',
        'those', 'what', 'which', 'who', 'whom', 'their', 'them', 'they',
        'we', 'our', 'your', 'you', 'he', 'she', 'his', 'her', 'my',
        'me', 'us', 'i', 'also', 'get', 'got', 'like', 'know', 'going',
        'check', 'hit', 'reply', 'week', 'new', 'one', 'two', 'three',
        'really', 'thing', 'things', 'something', 'anything', 'everything',
        'happening', 'looking', 'coming', 'excited', 'love', 'great',
    }

    words = cleaned.lower().split()
    keywords = [w for w in words if w not in stop_words and len(w) > 2]

    # Return the first max_keywords unique keywords
    seen = []
    for kw in keywords:
        if kw not in seen:
            seen.append(kw)
        if len(seen) >= max_keywords:
            break

    return " ".join(seen)


def _rotation_path() -> pathlib.Path:
    return pathlib.Path(__file__).parent.parent / "data" / "image_rotation.json"


def _next_rotation_value(section_key: str, choices: list[str]) -> str:
    """Pick the next item from `choices` for `section_key`, persisting state in
    data/image_rotation.json. Falls back to the first item on read errors."""
    if not choices:
        return ""
    path = _rotation_path()
    try:
        state = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        state = {}
    sec = state.get(section_key) or {}
    last_idx = sec.get("last_index", -1)
    idx = (last_idx + 1) % len(choices)
    pick = choices[idx]
    state[section_key] = {"last_index": idx, "last_value": pick}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=2))
    except OSError:
        pass
    return pick


def _get_header_query() -> str:
    """Get the next header image query, rotating through HEADER_QUERIES."""
    return _next_rotation_value("header", HEADER_QUERIES)


def get_section_images(sections_data: dict) -> dict[str, str | None]:
    """
    Take newsletter sections and return image URLs mapped to each section.

    Args:
        sections_data: The sections dict from newsletter generation

    Returns:
        Dict mapping section keys to image URLs:
        {
            "header": "url_or_none",
            "this_week": "url_or_none",
            "eats_drinks": "url_or_none",
            "around_town": "url_or_none",
            "spotlight": "url_or_none",
        }
    """
    if not _get_access_key():
        return {}

    images: dict[str, str | None] = {}

    # Header image - rotate through Fresno-related queries
    header_query = _get_header_query()
    images["header"] = search_image(header_query, fallback_query="Fresno California")

    # This Week in the 559 - use first event title + "Fresno"
    this_week = sections_data.get("this_week_in_the_559", {})
    if this_week:
        items = this_week.get("items", [])
        modifier = _next_rotation_value("this_week", THIS_WEEK_MODIFIERS)
        if items:
            first_title = items[0].get("title", "")
            query = f"{first_title} {modifier}"
            images["this_week"] = search_image(query, fallback_query=f"Fresno {modifier}")
        else:
            images["this_week"] = search_image(
                f"Fresno {modifier}",
                fallback_query="community events California"
            )
    else:
        images["this_week"] = None

    # Eats & Drinks - extract food keywords from body
    eats = sections_data.get("eats_and_drinks", {})
    if eats:
        body = eats.get("body", "")
        keywords = extract_keywords(body)
        modifier = _next_rotation_value("eats_drinks", EATS_DRINKS_MODIFIERS)
        if keywords:
            query = f"{keywords} {modifier}"
            images["eats_drinks"] = search_image(
                query,
                fallback_query=f"{modifier} Central Valley"
            )
        else:
            images["eats_drinks"] = search_image(
                f"{modifier} Central Valley",
                fallback_query="restaurant dining"
            )
    else:
        images["eats_drinks"] = None

    # Around Town - extract topic keywords from body
    around = sections_data.get("around_town", {})
    if around:
        body = around.get("body", "")
        keywords = extract_keywords(body)
        modifier = _next_rotation_value("around_town", AROUND_TOWN_MODIFIERS)
        if keywords:
            query = f"{keywords} {modifier}"
            images["around_town"] = search_image(
                query,
                fallback_query=f"{modifier} Fresno"
            )
        else:
            images["around_town"] = search_image(
                f"{modifier} Fresno",
                fallback_query="Central Valley community"
            )
    else:
        images["around_town"] = None

    # Spotlight - use spotlight title
    spotlight = sections_data.get("five59_spotlight", {})
    if spotlight:
        modifier = _next_rotation_value("spotlight", SPOTLIGHT_MODIFIERS)
        title = spotlight.get("title", "")
        if title:
            query = f"{title} {modifier}"
            images["spotlight"] = search_image(query, fallback_query=f"Fresno {modifier}")
        else:
            images["spotlight"] = search_image(modifier, fallback_query="Fresno community")
    else:
        images["spotlight"] = None

    return images
