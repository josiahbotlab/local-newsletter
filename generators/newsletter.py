"""
Newsletter Generator

Generates The 559 newsletter content using Ollama.
Follows the "Jas formula": conversational, positive, 5th grade reading level.

Features:
- Date-aware content selection (only fresh, non-expired content)
- Season/month context in all prompts
- Anti-hallucination safeguards
- Quality checks before saving
- Fallback content for empty sections
- Content deduplication across sections
- Markdown stripping from LLM output
"""

import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader


def strip_markdown(text: str) -> str:
    """
    Strip markdown formatting from LLM output.

    Removes:
    - **bold** markers
    - *italic* markers
    - * bullet points at start of lines
    - # header markers
    - [text](url) markdown links (keeps just the text)
    - AI preamble lines like "Here's the section..."
    - Section label lines
    - Placeholder text like [TBD], [insert here], etc.
    """
    if not text:
        return text

    # Remove **bold** markers
    text = re.sub(r'\*\*([^*]+)\*\*', r'\1', text)

    # Remove *italic* markers (but not bullet points)
    text = re.sub(r'(?<!\n)\*([^*\n]+)\*', r'\1', text)

    # Remove bullet points at start of lines (- or *)
    text = re.sub(r'^[\*\-]\s+', '', text, flags=re.MULTILINE)

    # Remove # header markers
    text = re.sub(r'^#+\s*', '', text, flags=re.MULTILINE)

    # Remove markdown links [text](url) - keep just the text
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)

    # Remove AI preamble lines
    preamble_patterns = [
        r"^Here's the ['\"]?[^'\"]+['\"]? section.*?:?\s*$",
        r"^Here is the ['\"]?[^'\"]+['\"]? section.*?:?\s*$",
        r"^Here's what I.*?:?\s*$",
        r"^Here is what.*?:?\s*$",
        r"^The following is.*?:?\s*$",
        r"^Below is.*?:?\s*$",
    ]
    for pattern in preamble_patterns:
        text = re.sub(pattern, '', text, flags=re.MULTILINE | re.IGNORECASE)

    # Remove lines that contain both "section" and "newsletter"
    lines = text.split('\n')
    filtered_lines = []
    for line in lines:
        line_lower = line.lower()
        if 'section' in line_lower and 'newsletter' in line_lower:
            continue
        # Remove lines that start with section names in bold (redundant headers)
        if re.match(r'^\*?\*?(Eats|Around|This Week|Spotlight|Events)', line):
            if len(line) < 50:  # Short lines are probably headers
                continue
        filtered_lines.append(line)
    text = '\n'.join(filtered_lines)

    # Remove placeholder text and LLM artifacts
    placeholder_patterns = [
        r'\[TBD\]', r'\[tbd\]', r'\bTBD\b',
        r'\[insert here\]', r'\[INSERT HERE\]',
        r'\[link\]', r'\[LINK\]',
        r'\[date\]', r'\[DATE\]',
        r'\[venue\]', r'\[VENUE\]',
        r'\[location\]', r'\[LOCATION\]',
        r'\[time\]', r'\[TIME\]',
        r'\[date tbd\]', r'\[DATE TBD\]',
        r'\[venue not specified\]',
        r'\[undisclosed date\]',
        r'\[no specific date mentioned\]',
        r'\[no date mentioned\]',
        r'\[check website for date\]',
        r'\[date not specified\]',
        r' on \[no specific date[^\]]*\]',
        r' on \.\.\.',
        r'on\s+\[.*?\]',  # "on [anything in brackets]"
    ]
    for pattern in placeholder_patterns:
        text = re.sub(pattern, '', text, flags=re.IGNORECASE)

    # Clean up sentences that now have awkward phrasing from removed placeholders
    # e.g., "happening on  ." -> "happening soon."
    text = re.sub(r'\s+on\s+\.', ' soon.', text)
    text = re.sub(r'\s+at\s+\.', ' in the area.', text)
    text = re.sub(r'\s+on\s*$', '', text, flags=re.MULTILINE)

    # Clean up extra whitespace
    text = re.sub(r'\n{3,}', '\n\n', text)
    text = re.sub(r'  +', ' ', text)

    return text.strip()


def format_event_date(date_str: str, include_day: bool = True) -> str:
    """
    Format an event date string nicely.

    Input: Various date formats from scrapers
    Output: "Saturday, Feb 7" or "Feb 7" or "Check website for date"
    """
    if not date_str or date_str.lower() in ['tba', 'tbd', 'date tba', 'date tbd', '']:
        return "Check website for date"

    # Try to parse the date
    date_formats = [
        '%Y-%m-%d',
        '%m/%d/%Y',
        '%B %d, %Y',
        '%b %d, %Y',
        '%A, %B %d, %Y',
        '%a, %b %d, %Y',
    ]

    parsed_date = None
    for fmt in date_formats:
        try:
            parsed_date = datetime.strptime(date_str.strip(), fmt)
            break
        except ValueError:
            continue

    # Try to extract date from strings like "FRI, FEB 20, 2026"
    if not parsed_date:
        match = re.search(r'(\w+),?\s*(\w+)\s+(\d+),?\s*(\d{4})', date_str, re.IGNORECASE)
        if match:
            try:
                month_str = match.group(2)
                day = int(match.group(3))
                year = int(match.group(4))
                # Parse month
                month_map = {
                    'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
                    'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12,
                    'january': 1, 'february': 2, 'march': 3, 'april': 4, 'june': 6,
                    'july': 7, 'august': 8, 'september': 9, 'october': 10, 'november': 11, 'december': 12
                }
                month = month_map.get(month_str.lower())
                if month:
                    parsed_date = datetime(year, month, day)
            except (ValueError, TypeError):
                pass

    if parsed_date:
        if include_day:
            return parsed_date.strftime('%A, %b %d')
        else:
            return parsed_date.strftime('%b %d')

    # If we can't parse it but there's some date info, return cleaned version
    # Remove weird time prefixes like "6p" or "5p"
    cleaned = re.sub(r'^\d+[ap]m?\s*', '', date_str, flags=re.IGNORECASE)
    cleaned = re.sub(r'^\d+[ap]\s*', '', cleaned, flags=re.IGNORECASE)

    if cleaned and cleaned.lower() not in ['tba', 'tbd', 'date tba']:
        return cleaned.strip()

    return "Check website for date"


def format_time(time_str: str) -> str:
    """
    Format a time string properly.

    Input: "6p", "5pm", "7:30pm", "19:30"
    Output: "6:00 PM", "5:00 PM", "7:30 PM", "7:30 PM"
    """
    if not time_str:
        return ""

    time_str = time_str.strip().lower()

    # Handle "6p" or "5p" format
    match = re.match(r'^(\d{1,2})([ap])m?$', time_str)
    if match:
        hour = int(match.group(1))
        period = 'PM' if match.group(2) == 'p' else 'AM'
        return f"{hour}:00 {period}"

    # Handle "7:30pm" format
    match = re.match(r'^(\d{1,2}):(\d{2})\s*([ap])m?$', time_str)
    if match:
        hour = int(match.group(1))
        minute = match.group(2)
        period = 'PM' if match.group(3) == 'p' else 'AM'
        return f"{hour}:{minute} {period}"

    # Handle 24-hour format "19:30"
    match = re.match(r'^(\d{1,2}):(\d{2})$', time_str)
    if match:
        hour = int(match.group(1))
        minute = match.group(2)
        if hour >= 12:
            period = 'PM'
            if hour > 12:
                hour -= 12
        else:
            period = 'AM'
            if hour == 0:
                hour = 12
        return f"{hour}:{minute} {period}"

    return time_str

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.database import DatabaseManager
from utils.logging_setup import setup_logging
from utils.date_helpers import (
    get_current_date_context,
    contains_past_date_reference,
    contains_holiday_reference_out_of_season,
)
from generators.ollama_client import OllamaClient
from generators.claude_client import ClaudeCLIClient
from utils.image_search import get_section_images


def _get_ai_client():
    """Instantiate the AI client based on config."""
    try:
        config = get_config()
        backend = config.get('ai_backend', 'ollama')
    except Exception:
        backend = 'ollama'

    if backend == 'claude_cli':
        client = ClaudeCLIClient()
        if not client.is_available():
            raise RuntimeError("ai_backend is 'claude_cli' but 'claude' CLI not found in PATH")
        return client
    else:
        return OllamaClient()



# =============================================================================
# Subject-line style rotation. Each entry is a STYLE guide (not a literal
# subject) that Claude consults for the current edition. _next_subject_template
# rotates through them via data/subject_rotation.json.
# =============================================================================
SUBJECT_TEMPLATES = [
    {"name": "urgency_tomorrow",
     "style_hint": "Lead with imminent urgency — 'tomorrow' or 'tonight' if a specific event is happening that soon. One emoji at end.",
     "example": "ArtHop is tomorrow 🎨"},
    {"name": "place_first",
     "style_hint": "Lead with a specific Fresno venue or neighborhood. Reader visualizes where.",
     "example": "Tower Theatre: jazz Saturday 🎷"},
    {"name": "new_arrival",
     "style_hint": "Highlight something NEW — opening, debut, just-arrived.",
     "example": "New ramen spot in Tower 🍜"},
    {"name": "artist_at_venue",
     "style_hint": "Name an artist/performer paired with the venue.",
     "example": "Chris Duarte at Tower Theatre 🎸"},
    {"name": "weekend_plans",
     "style_hint": "Frame as weekend or specific-day plans. 'This weekend', 'Saturday', etc.",
     "example": "Fresno Street Eats this weekend"},
    {"name": "festival_named",
     "style_hint": "Highlight a named festival, parade, or fair.",
     "example": "Big Hat Days hits Old Town 🤠"},
    {"name": "insider_tip",
     "style_hint": "Insider / local-knowledge tone. No emoji, or 🤫.",
     "example": "Locals only: pop-up in Fig Garden"},
    {"name": "question_hook",
     "style_hint": "Open with a curiosity-piquing question.",
     "example": "Tried the new taco truck on Blackstone?"},
    {"name": "free_value",
     "style_hint": "Lead with the 'free' value angle.",
     "example": "Free concert at Woodward Park 🎶"},
    {"name": "time_of_day",
     "style_hint": "Specific time/day anchor — 'Sunday morning', 'tonight'.",
     "example": "Sunday morning: farmers market"},
    {"name": "comeback",
     "style_hint": "Announce the return of an annual or recurring event.",
     "example": "Rogue Festival is back 🎭"},
    {"name": "weather_tie",
     "style_hint": "Tie this week's weather to outdoor plans.",
     "example": "Sunny weekend + Shinzen Garden ☀️"},
    {"name": "listicle_teaser",
     "style_hint": "Numbered listicle teaser — '5 things to do…'.",
     "example": "5 things to do this weekend"},
    {"name": "dont_miss",
     "style_hint": "Strong direct recommendation. 'Don't miss', 'Mark the calendar'.",
     "example": "Don't miss: Greek Fest 🇬🇷"},
    {"name": "neighbor_voice",
     "style_hint": "Friendly, conversational neighbor tone. 'Hey…', '…, anyone?'",
     "example": "Hey, ArtHop's tomorrow 👋"},
    {"name": "calendar_specific",
     "style_hint": "Concrete calendar format — 'Friday 7pm: <event>'.",
     "example": "Friday 7pm: yoga at the Tower"},
    {"name": "seasonal",
     "style_hint": "Tie to the current season or seasonal mood.",
     "example": "Spring at Shinzen 🌸"},
]


def _subject_rotation_path() -> Path:
    return Path(__file__).parent.parent / "data" / "subject_rotation.json"


def _next_subject_template() -> dict:
    """Pick the next subject style template, persisting state."""
    p = _subject_rotation_path()
    try:
        state = json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        state = {}
    last_idx = state.get("last_template_index", -1)
    idx = (last_idx + 1) % len(SUBJECT_TEMPLATES)
    state["last_template_index"] = idx
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, indent=2))
    except OSError:
        pass
    return SUBJECT_TEMPLATES[idx]


def _load_recent_subjects(limit: int = 3) -> list[str]:
    p = _subject_rotation_path()
    try:
        state = json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    return list(state.get("recent_subjects", []))[-limit:]


def _save_recent_subject(subject: str) -> None:
    if not subject:
        return
    p = _subject_rotation_path()
    try:
        state = json.loads(p.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        state = {}
    recent = list(state.get("recent_subjects", []))
    if subject not in recent:
        recent.append(subject)
    recent = recent[-5:]  # keep last 5
    state["recent_subjects"] = recent
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, indent=2))
    except OSError:
        pass


class NewsletterGenerator:
    """
    Generates newsletter content from aggregated content queue.

    Writing rules (the Jas formula):
    - 5th grade reading level
    - Conversational tone, like talking to a neighbor over the fence
    - Positive outlook - we're changing the narrative about the Valley
    - Everything EXCEPT crime and politics
    - Total 500-800 words per edition
    - Use "we" and "our" language to build community
    - Add local slang/references where natural
    """

    # Quality check keywords to reject
    REJECT_KEYWORDS = [
        'shooting', 'murder', 'homicide', 'arrest', 'sentenced',
        'robbery', 'assault', 'fatal', 'death', 'victim',
        'republican', 'democrat', 'trump', 'biden', 'congress',
        'election', 'vote', 'politician', 'political',
    ]

    # Government/municipal meeting keywords - these are NOT entertainment events
    GOVERNMENT_KEYWORDS = [
        'committee', 'commission', 'meeting', 'workshop', 'public hearing',
        'agenda', 'council', 'ordinance', 'resolution', 'budget session',
        'planning commission', 'zoning', 'advisory', 'board of supervisors',
        'city council', 'town hall', 'municipal', 'consolidated plan',
        'general plan', 'public meeting', 'application workshop',
    ]

    # Instructions to add to ALL Ollama prompts
    PLAIN_TEXT_INSTRUCTION = """
OUTPUT FORMAT - CRITICAL:
- Output plain text only. Do NOT use markdown formatting.
- No asterisks for bold (**text**), no asterisks for bullets (* item), no hashtags for headers.
- Write in plain conversational sentences and short paragraphs.
- The HTML formatting is handled separately - just write the words.
- Start writing the content immediately.
- Do NOT begin with phrases like "Here is the section" or "Here's the Around Town section" or anything that describes what you are about to write.
- Just write the actual newsletter content directly, as if you're in the middle of a conversation.
"""

    MIN_WORD_COUNT = 200  # Lowered since pre-written sections are shorter but hallucination-free
    MAX_WORD_COUNT = 1000

    SECTIONS = [
        'this_week_in_the_559',
        'eats_and_drinks',
        'around_town',
        'five59_spotlight',
        'poll'
    ]

    # Anti-hallucination instruction added to all prompts
    ANTI_HALLUCINATION_RULE = """
CRITICAL - DO NOT HALLUCINATE:
- NEVER invent or make up business names, restaurant names, event names, or specific addresses
- ONLY reference places and events from the provided data
- If no data is provided, write general seasonal recommendations WITHOUT naming specific businesses
- Say "check out the local coffee shops in Tower District" NOT "head to Joe's Coffee House on Olive Ave"
- You may reference these VERIFIED locations: Tower District, Old Town Clovis, Fig Garden Village, River Park (shopping center), Woodward Park, Tower Theatre, Save Mart Center, Maya Cinemas, Fresno Chaffee Zoo, Tioga-Sequoia Brewing, Full Circle Brewing, Strummer's
"""

    # Content rules to enforce in all prompts
    CONTENT_RULES = """
CONTENT RULES - STRICTLY ENFORCED:
- NEVER include crime, missing persons, accidents, or emergencies
- NEVER include political news of any kind
- NEVER include national or celebrity news unless the event is physically IN Fresno
- ONLY include events and news in Fresno, Clovis, and immediately surrounding areas
- If content mentions a tragedy, skip it even if there is a positive angle
- Cancer and illness stories: ONLY include if the focus is a COMMUNITY RESPONSE like a fundraiser or rally, not the illness itself
- Focus on POSITIVE, COMMUNITY-BUILDING content: food, events, local business, arts, entertainment
"""

    # Fresno facts to prevent common errors
    FRESNO_FACTS = """
FRESNO FACTS YOU MUST KNOW:
- It does NOT snow in Fresno city. Fresno is in the Central Valley with hot summers and mild winters. Snow is in the Sierra foothills (1+ hour east).
- River Park is a SHOPPING CENTER with stores and restaurants, NOT a park or hiking area.
- The San Joaquin River Trail is along the river NORTH of Fresno, not at River Park.
- Woodward Park is the main large park in Fresno with trails and Shinzen Japanese Garden.
- Tule fog is thick ground fog unique to the Central Valley in winter.
- Summer temperatures regularly exceed 100°F (38°C).
- The Big Fresno Fair is in October.
- Blossom Trail is in spring (February-March) east of Fresno in the foothills.
- Tower District is the arts/culture neighborhood around Tower Theatre on Olive Ave.
- Fig Garden is an upscale neighborhood in north Fresno.
- Old Town Clovis is the historic downtown of Clovis with antique shops and restaurants.
"""

    def __init__(self):
        log_file = Path.home() / 'local-newsletter' / 'logs' / 'generator.log'
        log_file.parent.mkdir(parents=True, exist_ok=True)

        self.logger = setup_logging(
            name='newsletter_generator',
            log_file=log_file
        )
        self.db = DatabaseManager()
        self.ollama = _get_ai_client()

        # Get date context for this generation
        self.date_context = get_current_date_context()

        # Load known venues whitelist
        self.known_venues = self._load_known_venues()

        # Load recurring events
        self.recurring_events = self._load_recurring_events()

        # Track used content IDs to prevent duplication across sections
        self.used_content_ids = set()

        # Set up Jinja2 template environment
        templates_dir = Path.home() / 'local-newsletter' / 'templates'
        self.jinja_env = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=True
        )

        try:
            config = get_config()
            self.newsletter_config = config.get('newsletter', {})
        except Exception:
            self.newsletter_config = {}

    def _load_known_venues(self) -> set[str]:
        """Load whitelist of known real venues from file."""
        venues = set()
        whitelist_path = Path.home() / 'local-newsletter' / 'data' / 'known_venues.txt'

        if whitelist_path.exists():
            with open(whitelist_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith('#'):
                        venues.add(line.lower())

        return venues

    def _load_recurring_events(self) -> list[dict]:
        """Load recurring events from JSON file."""
        events = []
        events_path = Path.home() / 'local-newsletter' / 'data' / 'recurring_events.json'

        if events_path.exists():
            try:
                with open(events_path, 'r') as f:
                    data = json.load(f)
                    events = data.get('recurring_events', [])
                    self.logger.info(f"Loaded {len(events)} recurring events")
            except Exception as e:
                self.logger.warning(f"Error loading recurring events: {e}")

        return events

    def _get_relevant_recurring_events(self) -> list[dict]:
        """Get recurring events that are relevant for this week."""
        from datetime import timedelta

        relevant = []
        today = datetime.now()
        day_of_week = today.weekday()  # Monday=0, Sunday=6

        for event in self.recurring_events:
            freq = event.get('frequency', '')

            # Check seasonal events
            seasons = event.get('season', [])
            if seasons and self.date_context['season'] not in seasons:
                continue

            # First Thursday (ArtHop) - most important
            if freq == 'first_thursday':
                # Calculate first Thursday of this month
                first_day = datetime(today.year, today.month, 1)
                days_until_thurs = (3 - first_day.weekday()) % 7
                first_thursday = first_day + timedelta(days=days_until_thurs)

                # Include if within 5 days before or 3 days after
                days_diff = (first_thursday - today).days
                if -3 <= days_diff <= 5:
                    event['upcoming_date'] = first_thursday.strftime('%A, %B %d')
                    relevant.append(event)

            # First Friday
            elif freq == 'first_friday':
                first_day = datetime(today.year, today.month, 1)
                days_until_fri = (4 - first_day.weekday()) % 7
                first_friday = first_day + timedelta(days=days_until_fri)
                days_diff = (first_friday - today).days
                if -3 <= days_diff <= 5:
                    event['upcoming_date'] = first_friday.strftime('%A, %B %d')
                    relevant.append(event)

            # Every Saturday (farmers markets)
            elif freq == 'every_saturday':
                # Check if Saturday is within next 7 days
                days_until_sat = (5 - day_of_week) % 7
                if days_until_sat == 0:
                    days_until_sat = 7  # Next Saturday if today is Saturday
                if days_until_sat <= 7:
                    next_sat = today + timedelta(days=days_until_sat)
                    event['upcoming_date'] = next_sat.strftime('%A, %B %d')
                    relevant.append(event)

            # Weekly events
            elif freq == 'weekly':
                relevant.append(event)

            # Check schedule events - always include if in season
            elif freq == 'check_schedule':
                relevant.append(event)

        return relevant

    def _rotate_recurring_events(self, events: list[dict], max_count: int = 2) -> list[dict]:
        """Pick up to max_count non-ArtHop recurring events, rotating via data/recurring_usage.json."""
        usage_path = Path(__file__).parent.parent / 'data' / 'recurring_usage.json'

        try:
            usage_data = json.loads(usage_path.read_text())
        except Exception:
            usage_data = {'last_used_indices': {}, 'max_non_arthop': 2, 'usage_history': []}

        last_indices = usage_data.get('last_used_indices', {})

        # Build a list of event names for stable ordering
        event_names = [e.get('name', '') for e in events]

        # Determine the global rotation offset: pick starting from where we left off
        last_global = last_indices.get('_global_offset', 0)
        start = last_global % len(events)

        # Rotate through the list starting from the offset
        rotated = events[start:] + events[:start]
        selected = rotated[:max_count]

        # Update tracking
        new_offset = (start + max_count) % len(events)
        last_indices['_global_offset'] = new_offset
        usage_data['last_used_indices'] = last_indices
        usage_data['usage_history'].append({
            'date': datetime.now().strftime('%Y-%m-%d'),
            'selected': [e.get('name', '') for e in selected],
            'available': event_names,
        })
        try:
            usage_path.write_text(json.dumps(usage_data, indent=2))
        except Exception:
            pass

        return selected

    def _get_system_prompt(self) -> str:
        """Generate the system prompt with current date context and anti-hallucination rules."""
        return f"""You are a friendly newsletter writer for "The 559", a community newsletter for the Fresno/Clovis metro area in California's Central Valley.

Today's date: {self.date_context['current_date_str']}
Current season: {self.date_context['season'].title()} in the Central Valley
{self.date_context['season_context']}

Your voice:
- Conversational and warm, like texting a friend who always knows what's happening
- 5th grade reading level - short sentences, common words
- Positive and community-focused - we're proud of the 559!
- Use "we" and "our" to build belonging
- NO crime, NO politics, NO negativity
- Tagline energy: "Your insider guide to the 559"

{self.FRESNO_FACTS}

{self.CONTENT_RULES}

{self.ANTI_HALLUCINATION_RULE}

DATE RULES:
- ONLY reference events that are AFTER {self.date_context['current_date_str']}
- NEVER mention past events or holidays that have already occurred
- Keep content relevant to {self.date_context['current_month']} {datetime.now().year}"""

    def generate(self, save_draft: bool = True) -> dict[str, Any]:
        """
        Generate a complete newsletter draft.

        Args:
            save_draft: Whether to save HTML draft to file

        Returns:
            Dictionary with:
            - subject: Email subject line
            - preview_text: Email preview text
            - sections: Dict of section content
            - html: Formatted HTML
            - metadata: Generation metadata
            - quality_check: Quality check results
        """
        self.logger.info("=" * 60)
        self.logger.info(f"Starting newsletter generation at {datetime.now().isoformat()}")
        self.logger.info(f"Date context: {self.date_context['current_date_str']}, {self.date_context['season']}")
        self.logger.info("=" * 60)

        # Step 1: Select fresh content (not expired, not past events)
        content = self._select_content()
        self.logger.info(f"Selected {len(content)} fresh content items")

        if not content:
            self.logger.warning("No fresh content available for newsletter")
            return {
                'error': 'No fresh content available',
                'suggestion': 'Run scrapers first: python scrapers/run_all.py'
            }

        # Log content breakdown
        categories = {}
        for item in content:
            cat = item.get('category', 'unknown')
            categories[cat] = categories.get(cat, 0) + 1
        self.logger.info(f"Content by category: {categories}")

        # Step 2: Generate sections with fallbacks
        # Track used content IDs to prevent duplication across sections
        self.used_content_ids = set()

        sections = {}
        # Generate sections in priority order for content assignment:
        # 1. This Week - gets first pick of events/entertainment
        # 2. Eats and Drinks - gets first pick of food/nightlife
        # 3. Around Town - gets remaining local news
        # 4. Spotlight - uses its own rotating content
        # 5. Poll - standalone
        section_order = [
            'this_week_in_the_559',
            'eats_and_drinks',
            'around_town',
            'five59_spotlight',
            'poll'
        ]

        for section in section_order:
            self.logger.info(f"Generating section: {section}")
            try:
                sections[section] = self._generate_section(section, content)
            except Exception as e:
                self.logger.error(f"Error generating {section}: {e}")
                sections[section] = self._get_fallback_section(section)

        # Step 3: Generate subject and preview
        subject, preview = self._generate_subject_preview(sections)

        # Step 4: Quality check (including hallucination detection)
        quality_result = self._quality_check(sections, subject, content)
        self.logger.info(f"Quality check: {quality_result}")

        if not quality_result['passed']:
            self.logger.warning(f"Quality check failed: {quality_result['issues']}")
            # Try to fix issues
            sections, subject, preview = self._fix_quality_issues(
                sections, subject, preview, quality_result['issues']
            )

        # Step 4b: Source images from Unsplash (skipped if UNSPLASH_ACCESS_KEY not set)
        section_images = {}
        try:
            section_images = get_section_images(sections)
            if section_images:
                self.logger.info(f"Sourced {sum(1 for v in section_images.values() if v)} images from Unsplash")
            else:
                self.logger.info("Image sourcing skipped (no UNSPLASH_ACCESS_KEY or no results)")
        except Exception as e:
            self.logger.warning(f"Image sourcing failed, continuing without images: {e}")

        # Step 5: Generate HTML
        html = self._generate_html(sections, subject, section_images=section_images)

        # Step 6: Save draft to file
        draft_path = None
        if save_draft:
            draft_path = self._save_draft(html, subject, sections)
            self.logger.info(f"Draft saved to: {draft_path}")

        # Step 7: Create newsletter record in database
        newsletter_id = self.db.create_newsletter(
            subject=subject,
            preview_text=preview,
            html_content=html,
            json_metadata=json.dumps({
                'sections': sections,
                'content_ids': [c['id'] for c in content],
                'date_context': {
                    'generated_for': self.date_context['current_date_str'],
                    'season': self.date_context['season'],
                },
                'generated_at': datetime.now().isoformat(),
                'quality_check': quality_result,
            }),
            poll_question=sections.get('poll', {}).get('question')
        )

        # Mark content as used
        self.db.mark_content_used(
            content_ids=[c['id'] for c in content],
            newsletter_id=newsletter_id
        )

        self.logger.info(f"Newsletter generated successfully: ID {newsletter_id}")
        self.logger.info("=" * 60)

        return {
            'newsletter_id': newsletter_id,
            'subject': subject,
            'preview_text': preview,
            'sections': sections,
            'html': html,
            'draft_path': str(draft_path) if draft_path else None,
            'quality_check': quality_result,
            'metadata': {
                'content_count': len(content),
                'date_context': self.date_context['current_date_str'],
                'season': self.date_context['season'],
                'generated_at': datetime.now().isoformat(),
                'model': getattr(self.ollama, 'model', 'claude_cli')
            }
        }

    def _select_content(self, limit: int = 20) -> list[dict]:
        """
        Select fresh, non-expired content from queue.

        Priority order:
        1. Has a real date (event_date_parsed IS NOT NULL) - these go FIRST
        2. Has a URL - these go before items without URLs
        3. Date is soonest - chronological order within dated events
        4. Items with no date go at the bottom
        """
        # Get fresh content from database
        content = self.db.get_fresh_content_for_newsletter(limit=limit * 3)

        if not content:
            # Fall back to get_pending_content if no fresh content
            self.logger.warning("No fresh content found, falling back to pending content")
            content = self.db.get_pending_content(days=7, limit=limit * 3)

        if not content:
            return []

        # Sort by priority: dated events first, then by date, then by URL presence
        def content_priority(item):
            # Get date - items with dates should come first
            date_str = item.get('event_date_parsed') or item.get('event_date') or ''
            has_date = bool(date_str and date_str.strip())

            # Parse date for sorting (items with dates sorted chronologically)
            parsed_date = datetime.max
            if has_date:
                try:
                    if len(date_str) >= 10 and date_str[4] == '-':
                        parsed_date = datetime.strptime(date_str[:10], '%Y-%m-%d')
                except (ValueError, TypeError):
                    pass

            # Has URL is better
            has_url = bool(item.get('url'))

            # Priority tuple: (no_date, parsed_date, no_url, negative_score)
            # Lower values = higher priority
            return (
                0 if has_date else 1,           # Dated events first
                parsed_date,                     # Earlier dates first
                0 if has_url else 1,            # Items with URLs first
                -item.get('homeowner_relevance_score', 5)  # Higher scores first
            )

        sorted_content = sorted(content, key=content_priority)

        # Log what we're selecting for debugging
        self.logger.info(f"Content selection - top 5 by priority:")
        for item in sorted_content[:5]:
            date = item.get('event_date_parsed') or item.get('event_date') or 'NO DATE'
            url = 'has URL' if item.get('url') else 'no URL'
            self.logger.info(f"  - {item.get('title', 'Unknown')[:40]} | {date} | {url}")

        # Select with category balancing, but respect the priority order
        selected = []
        category_counts = {}
        max_per_category = max(5, limit // 3)  # Increased to allow more events

        for item in sorted_content:
            cat = item.get('category', 'event')
            current_count = category_counts.get(cat, 0)

            if current_count < max_per_category:
                selected.append(item)
                category_counts[cat] = current_count + 1

                if len(selected) >= limit:
                    break

        # Fill remaining slots if needed
        if len(selected) < limit:
            for item in sorted_content:
                if item not in selected:
                    selected.append(item)
                    if len(selected) >= limit:
                        break

        return selected

    def _generate_section(self, section: str, content: list[dict]) -> dict[str, Any]:
        """Generate a single newsletter section."""
        if section == 'this_week_in_the_559':
            return self._gen_this_week(content)
        elif section == 'eats_and_drinks':
            return self._gen_eats_drinks(content)
        elif section == 'around_town':
            return self._gen_around_town(content)
        elif section == 'five59_spotlight':
            return self._gen_spotlight(content)
        elif section == 'poll':
            return self._gen_poll(content)
        else:
            return {'error': f'Unknown section: {section}'}

    def _gen_this_week(self, content: list[dict]) -> dict[str, Any]:
        """Generate 'This Week in the 559' section - top events and things to do."""
        # Filter for events only - exclude food_events and nightlife (those go in Eats & Drinks)
        # Also exclude content from news sources (that goes in Around Town)
        # Exclude already-used content IDs
        events = [
            c for c in content
            if c.get('category') in ['event', 'deal']
            and 'news' not in c.get('source', '').lower()
            and c.get('category') not in ['food_events', 'nightlife']
            and c.get('id') not in self.used_content_ids
        ]

        # Filter out government meetings - these are NOT entertainment events
        def is_government_meeting(item):
            text = f"{item.get('title', '')} {item.get('description', '')}".lower()
            return any(kw in text for kw in self.GOVERNMENT_KEYWORDS)

        events = [e for e in events if not is_government_meeting(e)]

        # Additional filter: exclude anything that looks like crime/politics/national news
        # Also exclude business networking events - not entertainment
        exclude_keywords = [
            'missing', 'police', 'arrest', 'shooting', 'murder', 'death', 'dead',
            'crash', 'fire', 'trump', 'biden', 'republican', 'democrat', 'congress',
            'nyc', 'new york', 'los angeles', 'hollywood', 'premiere',
            # Business/networking events - not entertainment
            'mixer', 'networking', 'business strategy', 'seminar', 'webinar',
            'conference', 'workshop', 'training', 'certification',
        ]
        filtered_events = []
        for e in events:
            text = f"{e.get('title', '')} {e.get('description', '')}".lower()
            if not any(kw in text for kw in exclude_keywords):
                filtered_events.append(e)

        events = filtered_events

        # Deduplicate events by normalized title (strip extra whitespace)
        seen_titles = set()
        deduplicated_events = []
        for e in events:
            # Normalize title: lowercase, strip, collapse multiple spaces
            title = e.get('title', '')
            normalized = ' '.join(title.lower().split())
            if normalized and normalized not in seen_titles:
                seen_titles.add(normalized)
                deduplicated_events.append(e)

        events = deduplicated_events

        # Sort events by date - soonest first
        today = datetime.now().date()
        next_week = today + timedelta(days=7)

        def get_event_date(e):
            date_str = e.get('event_date_parsed') or e.get('event_date') or ''
            if date_str:
                try:
                    if isinstance(date_str, str):
                        # Try ISO format first
                        if len(date_str) >= 10 and date_str[4] == '-':
                            return datetime.strptime(date_str[:10], '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass
            return datetime.max.date()  # Events without dates go last

        events = sorted(events, key=get_event_date)

        # Count events within next 7 days
        events_this_week = []
        events_later = []
        for e in events:
            event_date = get_event_date(e)
            if event_date <= next_week:
                events_this_week.append(e)
            else:
                events_later.append(e)

        # Prioritize this week's events, then add later events
        events = (events_this_week + events_later)[:6]

        if not events:
            return self._get_fallback_section('this_week_in_the_559')

        # Mark these content items as used
        for e in events:
            if e.get('id'):
                self.used_content_ids.add(e['id'])

        # Format events with dates prominently - use actual dates!
        items_text = []
        for e in events:
            date_str = format_event_date(e.get('event_date') or e.get('event_date_parsed') or '')
            location = e.get('location') or 'Fresno area'
            items_text.append(f"- {e['title']} - {date_str} at {location}")

        items_formatted = "\n".join(items_text)

        # Determine if we have events this week or need to look ahead
        has_this_week = len(events_this_week) > 0
        if has_this_week:
            time_context = "Focus on events happening THIS WEEK (next 7 days). Get readers excited about upcoming events they can attend soon."
        else:
            time_context = "All events are further out. Say something like 'Looking ahead this month...' or 'Coming up at Tower Theatre...' - do NOT pretend these events are happening this week."

        prompt = f"""Write an engaging 2-3 sentence introduction for "This Week in the 559" - our events section.

Today is {self.date_context['current_date_str']}.
It's {self.date_context['season']} in the Central Valley.

ACTUAL EVENTS FROM OUR DATABASE (use ONLY these):
{items_formatted}

IMPORTANT TIMING INSTRUCTION:
{time_context}

Instructions:
- Get readers excited about 1-2 of the LISTED events above
- ONLY mention events from the list - do NOT invent new ones
- Keep it conversational, like hyping up a friend
- If events are this week, emphasize the urgency ("this weekend", "coming up")
- If events are further out, acknowledge that ("looking ahead to March", "mark your calendars")
- 2-3 sentences MAX

{self.CONTENT_RULES}

{self.ANTI_HALLUCINATION_RULE}

{self.PLAIN_TEXT_INSTRUCTION}"""

        intro = self.ollama.generate(prompt, system=self._get_system_prompt())

        # Strip markdown and AI preamble from output
        intro = strip_markdown(intro)

        return {
            'title': 'This Week in the 559',
            'intro': intro.strip(),
            'items': [
                {
                    'title': self._clean_event_title(e['title']),
                    'date': format_event_date(e.get('event_date') or e.get('event_date_parsed') or ''),
                    'location': e.get('location'),
                    'url': e.get('url'),
                    'description': (e.get('description') or '')[:150]
                }
                for e in events[:5]
            ]
        }

    def _clean_event_title(self, title: str) -> str:
        """Clean up event title - remove time prefixes like 6p, fix caps."""
        if not title:
            return title
        # Remove time prefix like "6pGeneral Plan" -> "General Plan"
        title = re.sub(r'^\d+[ap]m?\s*', '', title, flags=re.IGNORECASE)
        # Fix ALL CAPS titles
        if title.isupper() and len(title) > 10:
            title = title.title()
        return title.strip()

    def _gen_eats_drinks(self, content: list[dict]) -> dict[str, Any]:
        """
        Generate Eats & Drinks section - THE PREMIUM SECTION.

        This is the most important section of the newsletter.
        Includes: restaurant news, food events, nightlife, brewery events.
        """
        # Filter content specifically for food and nightlife
        # Exclude already-used content IDs
        food_keywords = [
            'restaurant', 'food', 'eat', 'drink', 'coffee', 'bar', 'dining',
            'menu', 'chef', 'brewery', 'brewing', 'wine', 'tasting', 'brunch',
            'dinner', 'lunch', 'kitchen', 'grill', 'bistro', 'cafe', 'bakery',
            'food truck', 'night market', 'pop-up', 'grand opening',
        ]
        nightlife_keywords = [
            'live music', 'dj', 'concert', 'show', 'comedy', 'karaoke',
            'trivia', 'arthop', 'art hop', 'nightlife', 'club', 'bar',
        ]

        # Exclusion keywords - weather/fog and nature content should NOT be in Eats & Drinks
        eats_exclude_keywords = [
            'fog', 'weather', 'school schedule', 'fog tracker', 'fog delay',
            'forecast', 'temperature', 'rain', 'storm',
            # Nature/outdoor - not food or nightlife
            'blossom trail', 'hiking', 'trail', 'waterpark', 'water park',
            'zoo', 'botanical', 'garden tour', 'nature walk',
        ]

        # Get food events content - exclude already used content
        # ONLY allow food_events, nightlife, restaurants, breweries categories
        food_content = [
            c for c in content
            if c.get('category') in ['food_events', 'nightlife', 'restaurants', 'breweries']
            and any(kw in ((c.get('title') or '') + (c.get('description') or '')).lower()
                    for kw in food_keywords + nightlife_keywords)
            and c.get('id') not in self.used_content_ids
            and not any(excl in ((c.get('title') or '') + (c.get('description') or '')).lower()
                        for excl in eats_exclude_keywords)
        ]

        # Get relevant recurring events (ArtHop, farmers markets, etc.)
        recurring = self._get_relevant_recurring_events()
        recurring_food = [e for e in recurring if e.get('category') in ['food_events', 'nightlife']]

        # Check if we're adding ArtHop from recurring events
        has_recurring_arthop = any('arthop' in e.get('name', '').lower() for e in recurring_food)

        # Filter out scraped ArtHop items if we're adding it from recurring (avoid duplicates)
        if has_recurring_arthop:
            food_content = [
                c for c in food_content
                if 'arthop' not in (c.get('title') or '').lower()
                and 'art hop' not in (c.get('title') or '').lower()
            ]

        # Mark these content items as used
        for c in food_content[:6]:
            if c.get('id'):
                self.used_content_ids.add(c['id'])

        # Build the content items list
        all_items = []

        # Add ArtHop first if relevant (top billing!)
        arthop_items = [e for e in recurring_food if 'arthop' in e.get('name', '').lower()]
        for arthop in arthop_items[:1]:  # Only add once
            all_items.append({
                'title': f"ArtHop - {arthop.get('upcoming_date', 'This Month')}",
                'description': arthop.get('description', ''),
                'location': arthop.get('location', 'Tower District'),
                'type': 'recurring_event',
                'is_arthop': True,
            })

        # Add scraped food/nightlife content (already filtered for ArtHop duplicates)
        for c in food_content[:6]:
            date_str = format_event_date(c.get('event_date') or c.get('event_date_parsed') or '')
            all_items.append({
                'title': c.get('title', ''),
                'description': c.get('description', ''),
                'location': c.get('location', ''),
                'date': date_str,
                'url': c.get('url', ''),
                'type': 'scraped',
            })

        # Add other recurring events (farmers markets, brewery events) — cap at 2 with rotation
        non_arthop_recurring = [e for e in recurring_food if 'arthop' not in e.get('name', '').lower()]
        if non_arthop_recurring:
            non_arthop_recurring = self._rotate_recurring_events(non_arthop_recurring, max_count=2)
        for event in non_arthop_recurring:
            all_items.append({
                'title': event.get('name', ''),
                'description': event.get('description', ''),
                'location': event.get('location', ''),
                'time': format_time(event.get('time', '')),
                'upcoming_date': event.get('upcoming_date', ''),
                'type': 'recurring_event',
            })

        # If no content at all, use fallback
        if not all_items:
            return self._get_fallback_section('eats_and_drinks')

        # Build content summary for the prompt with proper dates
        content_lines = []
        for item in all_items[:8]:
            line = f"- {item['title']}"
            if item.get('upcoming_date'):
                line += f" - {item['upcoming_date']}"
            elif item.get('date') and item.get('date') != 'Check website for date':
                line += f" - {item['date']}"
            if item.get('location'):
                line += f" at {item['location']}"
            if item.get('time'):
                line += f" ({item['time']})"
            if item.get('description'):
                line += f" - {item['description'][:80]}"
            content_lines.append(line)

        content_summary = "\n".join(content_lines)

        # Check if ArtHop is this week
        has_arthop = any(item.get('is_arthop') for item in all_items)
        arthop_note = "\nIMPORTANT: ArtHop is THIS WEEK (Thursday)! Give it top billing - it's the biggest monthly nightlife event in Fresno." if has_arthop else ""

        prompt = f"""Write the "Eats & Drinks" section for The 559 newsletter.

THIS IS THE MOST IMPORTANT SECTION. Our readers LOVE food and going out.

Today is {self.date_context['current_date_str']}.
Season: {self.date_context['season'].title()} in the Central Valley.
{arthop_note}

ACTUAL FOOD & NIGHTLIFE FROM OUR DATABASE (use ONLY this):
{content_summary}

Instructions:
- Include ALL of these categories if we have them: restaurant openings, food events (food trucks, night markets, pop-ups), nightlife (bar events, live music, DJ nights, ArtHop), brewery events
- Lead with the most exciting or unique item (ArtHop if it's this week!)
- Include 3-5 items minimum
- For each item mention: what it is, when it's happening (if we have the date), where (include neighborhood)
- Use a casual, excited tone: "You're not gonna want to miss this" or "Finally, someone opened a good ramen spot in Tower"
- Include a mix of food AND nightlife - this isn't just a restaurant column
- 150-200 words
- NEVER invent business names. Only use what's in the provided data.

DATE RULES:
- If a date is provided in the data above, use it!
- If NO date is provided, say "coming soon" or "check their socials for dates" - NEVER write "[no date]" or brackets
- NEVER use placeholder text like [TBD], [date], [no specific date mentioned]
- If you don't know when something is, just don't mention the date at all

{self.ANTI_HALLUCINATION_RULE}

{self.CONTENT_RULES}

{self.PLAIN_TEXT_INSTRUCTION}"""

        body = self.ollama.generate(prompt, system=self._get_system_prompt())

        # Strip markdown and AI preamble from output
        body = strip_markdown(body)

        return {
            'title': 'Eats & Drinks',
            'body': body.strip(),
            'items': all_items[:8]
        }

    def _gen_around_town(self, content: list[dict]) -> dict[str, Any]:
        """Generate Around Town section - local news, business updates, community info.

        This section is for NEWS and COMMUNITY UPDATES, NOT events.
        Events belong in 'This Week in the 559' section.
        """
        # Get business, community, and local news content
        # EXCLUDE events (those go in This Week section)
        # EXCLUDE food_events and nightlife (those go in Eats & Drinks)
        # EXCLUDE already-used content IDs
        town_content = [
            c for c in content
            if c.get('category') in ['business', 'deal', 'home', 'real_estate', 'news', 'weather']
            and c.get('category') not in ['food_events', 'nightlife', 'event']
            and c.get('id') not in self.used_content_ids
        ]

        # Filter out government meetings
        def is_government_meeting(item):
            text = f"{item.get('title', '')} {item.get('description', '')}".lower()
            return any(kw in text for kw in self.GOVERNMENT_KEYWORDS)

        town_content = [c for c in town_content if not is_government_meeting(c)]

        # Filter out event-like content that might have slipped through
        # (concerts, shows, performances, screenings should not be in Around Town)
        event_keywords = [
            'concert', 'show', 'performance', 'screening', 'tour', 'live music',
            'film screening', 'ballet', 'symphony', 'tribute', 'comedy show',
        ]

        def is_event_content(item):
            text = f"{item.get('title', '')} {item.get('description', '')}".lower()
            return any(kw in text for kw in event_keywords)

        town_content = [c for c in town_content if not is_event_content(c)]

        # Strict filter: exclude crime, politics, national news
        exclude_keywords = [
            'missing', 'police', 'arrest', 'shooting', 'murder', 'death', 'dead',
            'crash', 'fire', 'arson', 'robbery', 'assault', 'suspect', 'victim',
            'trump', 'biden', 'republican', 'democrat', 'congress', 'election',
            'nyc', 'new york', 'los angeles', 'hollywood', 'premiere', 'nationwide',
            'deputies', 'warrant', 'fugitive', 'inmate', 'prison', 'jail',
        ]

        filtered_content = []
        for c in town_content:
            text = f"{c.get('title', '')} {c.get('description', '')}".lower()
            if not any(kw in text for kw in exclude_keywords):
                filtered_content.append(c)

        town_content = filtered_content[:5]

        # Mark these content items as used
        for c in town_content:
            if c.get('id'):
                self.used_content_ids.add(c['id'])

        if not town_content:
            return self._get_fallback_section('around_town')

        # Build content summary with dates where available
        content_lines = []
        for c in town_content:
            line = f"- {c['title']}"
            date_str = format_event_date(c.get('event_date') or c.get('event_date_parsed') or '')
            if date_str and date_str != 'Check website for date':
                line += f" ({date_str})"
            if c.get('description'):
                line += f": {c.get('description', '')[:100]}"
            content_lines.append(line)

        content_summary = "\n".join(content_lines)

        prompt = f"""Write the "Around Town" section (80-120 words) for The 559 newsletter.

Today is {self.date_context['current_date_str']}.

ACTUAL LOCAL UPDATES FROM OUR DATABASE (use ONLY this):
{content_summary}

Instructions:
- This section is for LOCAL NEWS and COMMUNITY UPDATES only
- Do NOT mention concerts, shows, performances, or events - those are in a separate section
- Summarize 2-3 of the most interesting updates from the list above
- ONLY reference items from the provided data
- Keep it conversational, not like a news broadcast
- End with: "Know something happening in your corner of the Valley? Hit reply!"
- 80-120 words MAX

DATE RULES:
- If a date is provided in the data above, use it!
- If NO date is provided, say "coming soon" or "check their website" - NEVER write brackets
- NEVER use placeholder text like [TBD], [date], [check website], "on ..."
- If you don't know when something is, just don't mention the date

{self.CONTENT_RULES}

{self.ANTI_HALLUCINATION_RULE}

{self.PLAIN_TEXT_INSTRUCTION}"""

        body = self.ollama.generate(prompt, system=self._get_system_prompt())

        # Strip markdown and AI preamble from output
        body = strip_markdown(body)

        return {
            'title': 'Around Town',
            'body': body.strip(),
            'items': town_content
        }

    def _gen_spotlight(self, content: list[dict]) -> dict[str, Any]:
        """Generate 559 Spotlight - rotating feature from data/spotlight_topics.json."""
        season = self.date_context['season']
        data_path = Path(__file__).parent.parent / 'data' / 'spotlight_topics.json'

        try:
            data = json.loads(data_path.read_text())
            topics = data['topics']
            last_idx = data.get('last_used_index', -1)

            # Find the next valid topic (skip seasonal mismatches)
            chosen = None
            attempts = 0
            idx = last_idx
            while attempts < len(topics):
                idx = (idx + 1) % len(topics)
                candidate = topics[idx]
                topic_season = candidate.get('season')
                if topic_season is None or topic_season == season:
                    chosen = candidate
                    break
                attempts += 1

            if chosen is None:
                # All topics are seasonal and none match — just use next in line
                idx = (last_idx + 1) % len(topics)
                chosen = topics[idx]

            # Persist updated index and history
            data['last_used_index'] = idx
            data['usage_history'].append({
                'index': idx,
                'topic_id': chosen['id'],
                'date': datetime.now().strftime('%Y-%m-%d')
            })
            data_path.write_text(json.dumps(data, indent=2))

            return {
                'title': f"559 Spotlight: {chosen['title']}",
                'topic': chosen['id'],
                'body': chosen['body']
            }

        except Exception:
            # Fallback: hardcoded seasonal spotlight
            fallback = {
                'winter': {'id': 'winter_activities', 'title': 'Winter in the Valley', 'body': "Bundle up and enjoy winter in the 559! Take a peaceful walk through Woodward Park — the trees are beautiful this time of year. Catch a movie at Maya Cinemas, explore the shops in Old Town Clovis, or warm up with coffee in Tower District. The Valley slows down in winter and honestly? That's kind of the best part."},
                'spring': {'id': 'blossom_trail', 'title': 'Blossom Trail Season', 'body': "Blossom Trail is calling! The self-guided driving tour east of Fresno through the orchards is free and absolutely gorgeous right now. Pink and white blossoms everywhere. Pack a picnic, grab some fruit stand snacks along the way, and make a morning of it. This is peak Valley beauty season."},
                'summer': {'id': 'beat_the_heat', 'title': 'Beat the Heat', 'body': "It's hot. You know it, we know it. Here's the survival guide: Island Waterpark and Wild Water Adventure Park for the kids (or you, no judgment). Evening walks at Woodward Park after sunset when it cools down. AC and a good book. Mountain escape to Shaver Lake. We'll get through this together, 559."},
                'fall': {'id': 'fair_season', 'title': 'Fair Season', 'body': "Fair season! Need we say more? The Big Fresno Fair is THE event of the year. Deep fried everything, carnival rides, concerts, livestock — it's a whole vibe. If you've never been, this is your year. If you're a regular, you already know. See you at the fair, 559!"},
            }
            topic = fallback.get(season, fallback['fall'])
            return {
                'title': f"559 Spotlight: {topic['title']}",
                'topic': topic['id'],
                'body': topic['body']
            }

    def _gen_poll(self, content: list[dict]) -> dict[str, Any]:
        """Generate a fun engagement poll from data/poll_questions.json."""
        data_path = Path(__file__).parent.parent / 'data' / 'poll_questions.json'

        try:
            data = json.loads(data_path.read_text())
            polls = data['polls']
            last_idx = data.get('last_used_index', -1)

            # Pick the next poll in rotation
            idx = (last_idx + 1) % len(polls)
            poll = polls[idx]

            # Persist updated index and history
            data['last_used_index'] = idx
            data['usage_history'].append({
                'index': idx,
                'poll_id': poll['id'],
                'date': datetime.now().strftime('%Y-%m-%d')
            })
            data_path.write_text(json.dumps(data, indent=2))

            return {
                'title': 'Quick Poll',
                'question': poll['question'],
                'options': poll['options']
            }

        except Exception:
            # Fallback: hardcoded poll
            fallback_polls = [
                {"question": "Best way to spend a foggy Valley morning?", "options": ["Coffee shop in Tower District", "Sleep in", "Cozy breakfast at home", "Early Woodward Park walk"]},
                {"question": "Big Fresno Fair must-have?", "options": ["Cinnamon rolls", "Deep fried anything", "Carnival rides", "Concerts"]},
            ]
            week_of_month = (datetime.now().day - 1) // 7
            poll = fallback_polls[week_of_month % len(fallback_polls)]
            return {
                'title': 'Quick Poll',
                'question': poll['question'],
                'options': poll['options']
            }

    def _generate_subject_preview(self, sections: dict) -> tuple[str, str]:
        """Generate email subject line and preview text."""
        # Gather highlights for context - be very specific
        highlights = []

        # Check for ArtHop - it's the biggest monthly event
        eats_section = sections.get('eats_and_drinks', {})
        has_arthop = False
        if eats_section.get('items'):
            for item in eats_section['items']:
                if item.get('is_arthop') or 'arthop' in item.get('title', '').lower():
                    has_arthop = True
                    highlights.insert(0, "ArtHop is tomorrow")  # Top priority
                    break

        # Get top events
        if sections.get('this_week_in_the_559', {}).get('items'):
            for item in sections['this_week_in_the_559']['items'][:2]:
                title = item.get('title', '')[:35]
                date = item.get('date', '')
                if title and date and date != 'Check website for date':
                    highlights.append(f"{title} ({date})")
                elif title:
                    highlights.append(title)

        # Build a very specific prompt
        arthop_instruction = ""
        if has_arthop:
            arthop_instruction = """
IMPORTANT: ArtHop is TOMORROW (Thursday). This should be the subject line hook!
Use something like "ArtHop is tomorrow 🎨" or "See you at ArtHop Thursday"
"""

        # Rotate through 17+ subject style templates; pass last 3 subjects as
        # anti-repetition context so Claude varies structure across editions.
        template = _next_subject_template()
        recent_subjects = _load_recent_subjects(limit=3)
        style_block = (
            f"STYLE FOR THIS EDITION ({template['name']}):\n"
            f"{template['style_hint']}\n"
            f"Example of this style: \"{template['example']}\""
        )
        if recent_subjects:
            recent_block = (
                "RECENT SUBJECTS (do NOT mimic structure, emoji, or vocabulary):\n"
                + "\n".join(f"- {s}" for s in recent_subjects)
            )
        else:
            recent_block = ""

        prompt = f"""Generate an email subject line and preview text for The 559 newsletter.

Today is {self.date_context['current_date_str']}.
{arthop_instruction}

This week's specific content:
{chr(10).join(['- ' + h for h in highlights[:4]]) if highlights else '- Valley happenings'}

{style_block}

{recent_block}

SUBJECT LINE RULES:
- Under 40 characters total
- Reference a SPECIFIC event or place from the list above
- Match the STYLE FOR THIS EDITION shape above
- Include ONE emoji that fits naturally (or zero, per style hint)
- Must be specific, NOT vague

BAD subject line examples (DO NOT USE):
- "What's happening this week"
- "Things to do in the Valley"
- "News from the 559"
- "What's coming to our Valley"
- "Your weekly 559 update"

PREVIEW TEXT: 60-80 characters, complements the subject, mentions something ELSE from the newsletter.

Return as JSON ONLY:
{{"subject": "...", "preview": "..."}}"""

        result = self.ollama.generate_with_json(prompt, system=self._get_system_prompt())

        if not result or 'subject' not in result:
            # Smart fallback based on content
            if has_arthop:
                result = {
                    "subject": "ArtHop is tomorrow 🎨",
                    "preview": "Tower District + Downtown Fresno. Plus this week's eats and events."
                }
            elif highlights:
                result = {
                    "subject": f"🗓️ {highlights[0][:30]}",
                    "preview": "Your insider guide to what's happening in the 559 this week."
                }
            else:
                result = {
                    "subject": f"📬 This week in the 559",
                    "preview": "Events, eats, and everything happening in Fresno/Clovis."
                }

        chosen_subject = result.get('subject', '')
        _save_recent_subject(chosen_subject)
        return chosen_subject, result.get('preview', '')

    def _get_fallback_section(self, section: str) -> dict[str, Any]:
        """Get fallback content for a section when data is unavailable.
        Uses ONLY verified, generic references - no invented business names.
        """
        season = self.date_context['season']

        # Season-specific Eats & Drinks fallbacks (generic, no fake names)
        eats_fallbacks = {
            'winter': "Quiet week on the food scene — but that just means it's a great time to explore. Tower District always has something good cooking, and Old Town Clovis has more restaurants than you'd think. Perfect weather for pho, ramen, or anything warm and comforting. Got a spot we should feature? Reply and tell us!",
            'spring': "No major food news this week, but spring weather means patio dining is back! Tower District and Fig Garden Village have great outdoor spots. Old Town Clovis is perfect for a weekend brunch stroll. Got a favorite spot? Hit reply!",
            'summer': "Beat the heat with your favorite local eats. Boba shops are clutch right now, and evening dining when it cools down is the way to go. Tower District and River Park have tons of options. What's your go-to summer food? Reply and tell us!",
            'fall': "Comfort food season is here! Time for all the warm, hearty stuff. Tower District, Old Town Clovis, Fig Garden — all great areas to explore. Got a fall favorite spot? Reply and let us know!"
        }

        # Season-specific spotlight fallbacks (verified locations only)
        spotlight_fallbacks = {
            'winter': {
                'title': '559 Spotlight: Winter Vibes',
                'topic': 'winter_vibes',
                'body': "Bundle up and enjoy winter in the 559! Take a walk through Woodward Park, catch a movie at Maya Cinemas, or explore the shops in Old Town Clovis. The Valley slows down in winter and honestly? That's kind of the best part."
            },
            'spring': {
                'title': '559 Spotlight: Spring Has Sprung',
                'topic': 'spring',
                'body': "Blossom Trail is calling! The self-guided driving tour east of Fresno is free and gorgeous right now. Pack a picnic and make a morning of it. This is the Valley at its most beautiful."
            },
            'summer': {
                'title': '559 Spotlight: Summer Survival',
                'topic': 'summer_survival',
                'body': "It's hot. You know it, we know it. Island Waterpark, evening walks at Woodward Park after sunset, or just AC and a good book. No judgment on how you survive summer in the Valley."
            },
            'fall': {
                'title': '559 Spotlight: Fair Season',
                'topic': 'fair_season',
                'body': "Fair season! Need we say more? The Big Fresno Fair is THE event of the year. Deep fried everything, carnival rides, concerts — it's a whole vibe. See you there, 559!"
            }
        }

        fallbacks = {
            'this_week_in_the_559': {
                'title': 'This Week in the 559',
                'intro': "It's a chill week in the 559 — perfect for exploring a new spot or revisiting a favorite. Check below for what's on our radar, or hit reply and tell us what you're up to!",
                'items': []
            },
            'eats_and_drinks': {
                'title': 'Eats & Drinks',
                'body': eats_fallbacks.get(season, eats_fallbacks['fall']),
                'items': []
            },
            'around_town': {
                'title': 'Around Town',
                'body': "Quiet news week in the 559. Know something we should share? This newsletter is built by the community, for the community. Hit reply and tell us what's happening in your corner of the Valley!",
                'items': []
            },
            'five59_spotlight': spotlight_fallbacks.get(season, spotlight_fallbacks['fall']),
            'poll': {
                'title': 'Quick Poll',
                'question': f"What's your favorite thing about {self.date_context['current_month']} in the Valley?",
                'options': ['The weather', 'Local events', 'The food scene', 'Just vibing']
            }
        }
        return fallbacks.get(section, {'error': f'No fallback for {section}'})

    def _extract_potential_business_names(self, text: str) -> list[str]:
        """
        Extract phrases that look like invented business/venue names.

        Only flags things that look like actual business names, not generic phrases.
        Business names typically contain words like: Restaurant, Grill, Cafe, Bar,
        Bistro, Kitchen, Deli, Pub, Brewing, etc.
        """
        # Remove newlines and extra whitespace first
        text = ' '.join(text.split())

        # Business name indicators - if a phrase contains these, it might be a made-up business
        business_indicators = [
            'restaurant', 'grill', 'cafe', 'café', 'bar', 'bistro', 'kitchen',
            'deli', 'pub', 'brewing', 'brewery', 'winery', 'bakery', 'pizzeria',
            'taqueria', 'steakhouse', 'house', 'inn', 'hotel', 'lodge', 'resort',
            'spa', 'salon', 'studio', 'gallery', 'boutique', 'shop', 'store',
            'market', 'mart', 'center', 'theatre', 'theater', 'cinema', 'arena',
        ]

        # Pattern: 2-4 capitalized words followed by a business indicator
        # e.g., "Joe's Coffee House", "Valley Grill", "Sunset Bistro"
        potential_businesses = []

        # First, look for phrases with business indicators
        for indicator in business_indicators:
            # Case-insensitive search for "Word Word Indicator"
            pattern = rf'\b([A-Z][a-z]+(?:\'s)?(?:\s+[A-Z][a-z]+){{0,2}}\s+{indicator})\b'
            matches = re.findall(pattern, text, re.IGNORECASE)
            potential_businesses.extend(matches)

        # Also look for "The Something Something" patterns common in business names
        the_pattern = r'\b(The\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b'
        the_matches = re.findall(the_pattern, text)

        # Filter "The" matches to only include suspicious ones
        for match in the_matches:
            match_lower = match.lower()
            # Skip common phrases like "The Valley", "The 559"
            if match_lower in {'the valley', 'the 559', 'the big fresno fair', 'the tower district'}:
                continue
            # Only flag if it contains a business indicator
            if any(ind in match_lower for ind in business_indicators):
                potential_businesses.append(match)

        # Deduplicate and filter
        filtered = []
        seen = set()

        # Known safe phrases to never flag
        safe_phrases = {
            'tower theatre', 'save mart center', 'fresno convention center',
            'maya cinemas', 'fresno chaffee zoo', 'woodward park',
            'river park', 'fig garden village', 'fashion fair mall',
            'sierra vista mall', 'chukchansi park', 'selland arena',
            'table mountain casino', 'island waterpark', 'wild water adventure park',
        }

        for match in potential_businesses:
            m_lower = match.lower()
            if m_lower in seen:
                continue
            if m_lower in safe_phrases:
                continue
            if len(match) < 10:  # Skip very short matches
                continue
            filtered.append(match)
            seen.add(m_lower)

        return filtered

    def _quality_check(self, sections: dict, subject: str, content: list[dict] = None) -> dict[str, Any]:
        """
        Run quality checks on generated content including hallucination detection.

        Args:
            sections: Generated newsletter sections
            subject: Email subject line
            content: Original scraped content (used to avoid false positive hallucinations)

        Returns:
            Dictionary with passed (bool), issues (list), and possible_hallucinations (list)
        """
        issues = []
        possible_hallucinations = []

        # Build set of trusted names from scraped content
        # These are real names from our database, not hallucinations
        trusted_from_content = set()
        if content:
            for item in content:
                title = item.get('title', '')
                # Add the full title (lowercased)
                trusted_from_content.add(title.lower())
                # Also extract multi-word capitalized phrases from titles
                for name in self._extract_potential_business_names(title):
                    trusted_from_content.add(name.lower())
                # Add location if present
                if item.get('location'):
                    trusted_from_content.add(item['location'].lower())

        # Also trust recurring events
        for event in self.recurring_events:
            trusted_from_content.add(event.get('name', '').lower())
            if event.get('location'):
                trusted_from_content.add(event['location'].lower())

        # Combine all text for checking
        all_text = subject
        for section_data in sections.values():
            if isinstance(section_data, dict):
                for key, value in section_data.items():
                    if isinstance(value, str):
                        all_text += ' ' + value

        all_text_lower = all_text.lower()

        # Check for rejected keywords
        for keyword in self.REJECT_KEYWORDS:
            if keyword in all_text_lower:
                issues.append(f"Contains rejected keyword: '{keyword}'")

        # Check word count
        word_count = len(all_text.split())
        if word_count < self.MIN_WORD_COUNT:
            issues.append(f"Content too short: {word_count} words (min {self.MIN_WORD_COUNT})")
        if word_count > self.MAX_WORD_COUNT:
            issues.append(f"Content too long: {word_count} words (max {self.MAX_WORD_COUNT})")

        # Check for past date references
        if contains_past_date_reference(all_text_lower):
            issues.append("Contains reference to past dates")

        # Check for out-of-season holiday references
        if contains_holiday_reference_out_of_season(all_text_lower):
            issues.append("Contains out-of-season holiday reference")

        # Check for placeholder text (specific patterns, not just brackets)
        placeholder_patterns = [
            '[tbd]', '[date tbd]', '[venue not specified]', '[insert',
            'insert here', 'todo:', 'placeholder', '[location]',
        ]
        for pattern in placeholder_patterns:
            if pattern in all_text_lower:
                issues.append(f"Contains placeholder text: '{pattern}'")

        # HALLUCINATION CHECK: Extract potential business names and verify
        # Skip names that are in known_venues OR came from scraped content
        potential_names = self._extract_potential_business_names(all_text)
        for name in potential_names:
            name_lower = name.lower()

            # Check if it's a known venue (exact match)
            if name_lower in self.known_venues:
                continue

            # Check if any known venue is contained in this name
            # e.g., "Tower Theatre" should match "the iconic Tower Theatre"
            if any(venue in name_lower for venue in self.known_venues):
                continue

            # Check if this name contains any known venue
            if any(name_lower in venue for venue in self.known_venues):
                continue

            # Check if it came from the scraped content
            if name_lower in trusted_from_content:
                continue

            # Check if it's part of any scraped title (partial match)
            if any(name_lower in trusted for trusted in trusted_from_content):
                continue

            # Check if any trusted name is in this name
            if any(trusted in name_lower for trusted in trusted_from_content):
                continue

            # It's a potential hallucination
            possible_hallucinations.append(name)
            self.logger.warning(f"Possible hallucination detected: '{name}'")

        # Check for factual errors about Fresno
        factual_errors = []
        if 'snow' in all_text_lower and 'fresno' in all_text_lower:
            if not any(word in all_text_lower for word in ['sierra', 'mountain', 'foothills', 'shaver']):
                factual_errors.append("Mentions snow in Fresno (it doesn't snow in Fresno city)")

        if 'river park' in all_text_lower and any(word in all_text_lower for word in ['hike', 'hiking', 'trail', 'trails', 'walk through']):
            if 'shopping' not in all_text_lower:
                factual_errors.append("River Park is a shopping center, not a hiking area")

        for error in factual_errors:
            issues.append(f"Factual error: {error}")

        return {
            'passed': len(issues) == 0 and len(possible_hallucinations) == 0,
            'issues': issues,
            'possible_hallucinations': possible_hallucinations,
            'word_count': word_count
        }

    def _fix_quality_issues(
        self,
        sections: dict,
        subject: str,
        preview: str,
        issues: list[str]
    ) -> tuple[dict, str, str]:
        """Attempt to fix quality issues (basic fixes only)."""
        self.logger.info(f"Attempting to fix {len(issues)} quality issues")

        # Log the issues
        for issue in issues:
            self.logger.warning(f"Quality issue: {issue}")

        return sections, subject, preview

    def _save_draft(self, html: str, subject: str, sections: dict) -> Path:
        """Save newsletter draft to file."""
        drafts_dir = Path.home() / 'local-newsletter' / 'data' / 'drafts'
        drafts_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')

        # Save JSON metadata first
        metadata_path = drafts_dir / f"newsletter_{timestamp}.json"
        with open(metadata_path, 'w') as f:
            json.dump({
                'subject': subject,
                'generated_at': datetime.now().isoformat(),
                'date_context': self.date_context['current_date_str'],
                'season': self.date_context['season'],
                'sections': sections
            }, f, indent=2)

        # Convert Jinja2 placeholders to Listmonk Go template syntax
        html = html.replace('{{ unsubscribe_url }}', '{{ UnsubscribeURL }}')
        html = html.replace('{{unsubscribe_url}}', '{{ UnsubscribeURL }}')
        html = html.replace('{{ preferences_url }}', '{{ UnsubscribeURL }}')
        html = html.replace('{{preferences_url}}', '{{ UnsubscribeURL }}')

        # Save HTML version
        html_path = drafts_dir / f"newsletter_{timestamp}.html"
        with open(html_path, 'w') as f:
            f.write(html)

        # Save Beehiiv-formatted plain text version LAST (newest file)
        beehiiv_text = self._generate_beehiiv_text(sections, subject)
        beehiiv_path = drafts_dir / f"newsletter_{timestamp}_beehiiv.txt"
        with open(beehiiv_path, 'w') as f:
            f.write(beehiiv_text)

        return html_path

    def _generate_beehiiv_text(self, sections: dict, subject: str) -> str:
        """
        Generate plain text formatted for Beehiiv's block editor.

        Format rules:
        - Section titles on their own line with emoji prefix
        - Three dashes --- between each section (become dividers in Beehiiv)
        - Event names on their own line (user will bold manually)
        - Date and venue on the line below each event
        - URL on the line below that (user will convert to hyperlink)
        - Paragraphs separated by blank lines
        - No HTML tags, no markdown, pure plain text
        """
        lines = []

        # Subject line at top
        lines.append(subject)
        lines.append("")
        lines.append("---")
        lines.append("")

        # This Week in the 559
        this_week = sections.get('this_week_in_the_559', {})
        if this_week:
            lines.append("📅 This Week in the 559")
            lines.append("")

            intro = strip_markdown(this_week.get('intro', ''))
            if intro:
                lines.append(intro)
                lines.append("")

            for item in this_week.get('items', []):
                title = self._clean_event_title(item.get('title', ''))
                date = item.get('date', '')
                location = item.get('location', 'Fresno area')
                url = item.get('url', '')

                # Add time to date if available from description
                if date and date.lower() not in ['date tba', 'tba', 'tbd', 'check website for date']:
                    desc = item.get('description', '')
                    time_match = re.search(r'(\d{1,2}:\d{2}\s*[ap]m)', desc, re.IGNORECASE)
                    if time_match:
                        date = f"{date} at {time_match.group(1).upper()}"

                lines.append(title)
                if date:
                    lines.append(f"{date} • {location}")
                else:
                    lines.append(location)
                if url:
                    lines.append(url)
                lines.append("")

            lines.append("---")
            lines.append("")

        # Eats & Drinks
        eats = sections.get('eats_and_drinks', {})
        if eats:
            lines.append("🍽️ Eats & Drinks")
            lines.append("")

            body = strip_markdown(eats.get('body', ''))
            if body:
                # Split into paragraphs and rejoin with blank lines
                paragraphs = [p.strip() for p in body.split('\n\n') if p.strip()]
                for para in paragraphs:
                    # Clean up single newlines within paragraphs
                    para = ' '.join(para.split())
                    lines.append(para)
                    lines.append("")

            lines.append("---")
            lines.append("")

        # Around Town
        around = sections.get('around_town', {})
        if around:
            lines.append("📍 Around Town")
            lines.append("")

            body = strip_markdown(around.get('body', ''))
            if body:
                paragraphs = [p.strip() for p in body.split('\n\n') if p.strip()]
                for para in paragraphs:
                    para = ' '.join(para.split())
                    lines.append(para)
                    lines.append("")

            lines.append("---")
            lines.append("")

        # 559 Spotlight
        spotlight = sections.get('five59_spotlight', {})
        if spotlight:
            title = spotlight.get('title', '559 Spotlight')
            lines.append(f"✨ {title}")
            lines.append("")

            body = strip_markdown(spotlight.get('body', ''))
            if body:
                paragraphs = [p.strip() for p in body.split('\n\n') if p.strip()]
                for para in paragraphs:
                    para = ' '.join(para.split())
                    lines.append(para)
                    lines.append("")

            lines.append("---")
            lines.append("")

        # Poll
        poll = sections.get('poll', {})
        if poll and poll.get('question'):
            question = poll.get('question', '')
            options = poll.get('options', [])

            lines.append(f"📊 {question}")
            if options:
                options_str = ' | '.join(options)
                lines.append(f"Reply with your answer: {options_str}")
            lines.append("")
            lines.append("---")
            lines.append("")

        # Footer
        lines.append("You're getting this because you subscribed to The 559.")
        lines.append("Got a tip? Know something cool? Hit reply - we read every email.")

        return '\n'.join(lines)

    def _generate_html(self, sections: dict, subject: str, section_images: dict | None = None) -> str:
        """Generate HTML for the newsletter using Jinja2 template."""
        try:
            template = self.jinja_env.get_template('newsletter_base.html')
        except Exception as e:
            self.logger.warning(f"Could not load template, using fallback: {e}")
            return self._generate_html_fallback(sections, subject)

        # Prepare data for template
        # Process This Week section - format event items with dates and times
        this_week_data = sections.get('this_week_in_the_559', {})
        this_week = None
        if this_week_data and this_week_data.get('items'):
            processed_events = []
            for item in this_week_data.get('items', []):
                # Format date with time if available
                event_date = item.get('date', '')
                if event_date and event_date.lower() not in ['date tba', 'tba', 'tbd', 'check website for date']:
                    # Extract time from description
                    desc = item.get('description', '')
                    time_match = re.search(r'(\d{1,2}:\d{2}\s*[ap]m)', desc, re.IGNORECASE)
                    if time_match:
                        event_date = f"{event_date} at {time_match.group(1).upper()}"
                else:
                    event_date = ''

                processed_events.append({
                    'title': self._clean_event_title(item.get('title', '')),
                    'date': event_date,
                    'location': item.get('location', 'Fresno area'),
                    'url': item.get('url'),
                })
            this_week = {
                'intro': strip_markdown(this_week_data.get('intro', '')),
                'events': processed_events  # Use 'events' instead of 'items' to avoid dict method conflict
            }

        # Process Eats & Drinks
        eats_drinks = sections.get('eats_and_drinks', {})
        if eats_drinks:
            eats_drinks = {
                'body': strip_markdown(eats_drinks.get('body', ''))
            }

        # Process Around Town
        around_town = sections.get('around_town', {})
        if around_town:
            around_town = {
                'body': strip_markdown(around_town.get('body', ''))
            }

        # Process Spotlight
        spotlight = sections.get('five59_spotlight', {})
        if spotlight:
            spotlight = {
                'title': spotlight.get('title', '559 Spotlight'),
                'body': strip_markdown(spotlight.get('body', ''))
            }

        # Process Poll
        poll = sections.get('poll', {})

        # Format display date (e.g. "Tuesday, February 24, 2026")
        date_display = datetime.now().strftime("%A, %B %d, %Y")
        # Remove leading zero from day (e.g. "02" -> "2")
        date_display = re.sub(r' 0(\d),', r' \1,', date_display)

        # Render template
        html = template.render(
            subject=subject,
            date_display=date_display,
            this_week=this_week if this_week and this_week.get('intro') else None,
            eats_drinks=eats_drinks if eats_drinks and eats_drinks.get('body') else None,
            around_town=around_town if around_town and around_town.get('body') else None,
            spotlight=spotlight if spotlight and spotlight.get('body') else None,
            poll=poll if poll and poll.get('question') else None,
            sponsor=None,  # No sponsor for now
            section_images=section_images or {},
            unsubscribe_url='{{unsubscribe_url}}',
            preferences_url='{{preferences_url}}',
        )

        return html

    def _generate_html_fallback(self, sections: dict, subject: str) -> str:
        """Fallback HTML generation if template fails."""
        # Simple inline HTML fallback
        html = f"""<!DOCTYPE html>
<html>
<head><title>{subject}</title></head>
<body style="font-family: sans-serif; max-width: 600px; margin: 0 auto; padding: 20px;">
<h1>The 559</h1>
"""
        for section_name, section_data in sections.items():
            if isinstance(section_data, dict):
                title = section_data.get('title', section_name)
                body = section_data.get('body') or section_data.get('intro', '')
                if body:
                    html += f"<h2>{title}</h2><p>{strip_markdown(body)}</p>"
        html += "</body></html>"
        return html


def main():
    """Generate a newsletter."""
    import argparse

    parser = argparse.ArgumentParser(description="Generate The 559 newsletter")
    parser.add_argument(
        '--no-save',
        action='store_true',
        help='Do not save draft to file'
    )
    parser.add_argument(
        '--preview',
        action='store_true',
        help='Open draft in browser after generation'
    )
    args = parser.parse_args()

    generator = NewsletterGenerator()

    # Check AI backend
    if not generator.ollama.is_available():
        backend_name = type(generator.ollama).__name__
        print(f"ERROR: AI backend ({backend_name}) is not available.")
        if isinstance(generator.ollama, OllamaClient):
            print("Start Ollama with: ollama serve")
        else:
            print("Ensure 'claude' CLI is installed and in PATH.")
        return 1

    print("Generating newsletter...")
    print(f"Date context: {generator.date_context['current_date_str']}")
    print(f"Season: {generator.date_context['season']}")
    print()

    result = generator.generate(save_draft=not args.no_save)

    if 'error' in result:
        print(f"Error: {result['error']}")
        if result.get('suggestion'):
            print(f"Suggestion: {result['suggestion']}")
        return 1

    print(f"Newsletter ID: {result['newsletter_id']}")
    print(f"Subject: {result['subject']}")
    print(f"Preview: {result['preview_text']}")
    print()

    # Quality check results
    qc = result['quality_check']
    if qc['passed']:
        print("Quality check: PASSED")
    else:
        print("Quality check: ISSUES FOUND")
        for issue in qc.get('issues', []):
            print(f"  ⚠️  {issue}")

    # Hallucination warnings
    hallucinations = qc.get('possible_hallucinations', [])
    if hallucinations:
        print()
        print("⚠️  POSSIBLE HALLUCINATIONS DETECTED:")
        for name in hallucinations:
            print(f"     '{name}' - verify this is a real business before sending")

    print()
    print(f"Word count: {qc.get('word_count', 'N/A')}")
    print(f"Generated at: {result['metadata']['generated_at']}")
    print(f"Content items used: {result['metadata']['content_count']}")

    if result.get('draft_path'):
        print(f"\nDraft saved to: {result['draft_path']}")

        if args.preview:
            import webbrowser
            webbrowser.open(f"file://{result['draft_path']}")

    return 0


if __name__ == "__main__":
    exit(main())
