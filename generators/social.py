"""
Social Content Generator

Generates Instagram carousels and Facebook posts from newsletter content.
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.database import DatabaseManager
from utils.logging_setup import get_logger
from generators.ollama_client import OllamaClient


class SocialContentGenerator:
    """
    Generates social media content from newsletter editions.

    Creates:
    - Instagram carousels (3 per newsletter)
    - Facebook posts (3 per newsletter)
    """

    SYSTEM_PROMPT = """You are a social media content creator for "The 559",
a community newsletter and insider guide for the Fresno/Clovis area.

Your style:
- Friendly and approachable - like a friend who knows everything going on
- Engaging hooks that stop the scroll
- Clear, simple language
- Positive Valley vibes - proud of the 559
- Uses relevant emojis naturally (not excessively)
- Encourages engagement and community
- Local references and slang where natural

Remember: NO politics, NO crime - just good local content.
CTA: "Subscribe to The 559 - link in bio" """

    HASHTAGS_INSTAGRAM = [
        "#the559", "#fresno", "#clovis", "#centralvalley",
        "#559events", "#fresnolife", "#clovisca", "#fresnoeats",
        "#valleylife", "#fresnolocal"
    ]

    def __init__(self):
        self.logger = get_logger('social_generator')
        self.db = DatabaseManager()
        self.ollama = OllamaClient()

        try:
            config = get_config()
            self.social_config = config.get('social', {})
        except Exception:
            self.social_config = {}

    def generate_from_newsletter(self, newsletter_id: int) -> dict[str, Any]:
        """
        Generate social content from a newsletter.

        Args:
            newsletter_id: ID of the newsletter to use

        Returns:
            Dictionary with generated posts
        """
        self.logger.info(f"Generating social content from newsletter {newsletter_id}")

        # Get newsletter data
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM newsletters WHERE id = ?",
                (newsletter_id,)
            ).fetchone()

        if not row:
            return {'error': f'Newsletter {newsletter_id} not found'}

        metadata = json.loads(row['json_metadata']) if row['json_metadata'] else {}
        sections = metadata.get('sections', {})

        # Generate Instagram carousels
        instagram_posts = self._generate_instagram(sections, newsletter_id)

        # Generate Facebook posts
        facebook_posts = self._generate_facebook(sections, newsletter_id)

        # Store posts in database
        for post in instagram_posts + facebook_posts:
            self.db.add_social_post(
                platform=post['platform'],
                post_type=post['type'],
                content=json.dumps(post['content']),
                newsletter_id=newsletter_id,
                caption=post.get('caption'),
                hashtags=json.dumps(post.get('hashtags', [])),
                utm_link=post.get('utm_link')
            )

        self.logger.info(
            f"Generated {len(instagram_posts)} Instagram + {len(facebook_posts)} Facebook posts"
        )

        return {
            'newsletter_id': newsletter_id,
            'instagram': instagram_posts,
            'facebook': facebook_posts,
            'total_posts': len(instagram_posts) + len(facebook_posts)
        }

    def _generate_instagram(self, sections: dict, newsletter_id: int) -> list[dict]:
        """Generate Instagram carousel posts."""
        posts = []

        # Carousel 1: Events carousel
        if sections.get('this_week_in_the_559', {}).get('items'):
            posts.append(self._create_events_carousel(sections['this_week_in_the_559']))

        # Carousel 2: Eats & Drinks carousel
        if sections.get('eats_and_drinks', {}).get('body'):
            posts.append(self._create_eats_carousel(sections['eats_and_drinks']))

        # Carousel 3: Poll/engagement carousel
        if sections.get('poll', {}).get('question'):
            posts.append(self._create_poll_carousel(sections['poll']))

        return posts

    def _create_events_carousel(self, twiv_section: dict) -> dict:
        """Create events carousel for Instagram."""
        events = twiv_section.get('items', [])[:4]

        if not events:
            return None

        events_text = "\n".join([
            f"- {e['title']} on {e.get('date', 'TBA')}"
            for e in events
        ])

        prompt = f"""Create an Instagram carousel about these local events.

Events:
{events_text}

Generate exactly 5 slides:
1. Hook slide - attention-grabbing question or statement
2-4. One slide per event (title + brief info)
5. CTA slide - subscribe to newsletter

Return as JSON:
{{
  "slides": [
    {{"slide_num": 1, "headline": "...", "subtext": "..."}},
    {{"slide_num": 2, "headline": "...", "subtext": "..."}},
    ...
  ]
}}

Keep headlines under 10 words. Subtext under 20 words."""

        result = self.ollama.generate_with_json(prompt, system=self.SYSTEM_PROMPT)

        # Build caption
        caption_prompt = f"""Write an Instagram caption for this events post.

Events: {events_text}

Requirements:
- Start with an engaging hook
- Brief mention of events
- End with CTA: "Link in bio for more!"
- Under 150 words"""

        caption = self.ollama.generate(caption_prompt, system=self.SYSTEM_PROMPT)

        return {
            'platform': 'instagram',
            'type': 'carousel',
            'content': {
                'slides': result.get('slides', []),
                'template_id': 'events_carousel'
            },
            'caption': caption.strip(),
            'hashtags': self.HASHTAGS_INSTAGRAM[:7],
            'utm_link': self._build_utm_link('instagram', 'events_carousel')
        }

    def _create_eats_carousel(self, eats_section: dict) -> dict:
        """Create eats & drinks carousel for Instagram."""
        body = eats_section.get('body', '')

        prompt = f"""Create an Instagram carousel from this local food & drinks content.

Content:
{body}

Generate exactly 5 slides:
1. Hook slide - mouth-watering question or statement about local eats
2-4. One spot/tip per slide (restaurant, food truck, or food news)
5. CTA slide - subscribe to The 559 for more local picks

Return as JSON:
{{
  "slides": [
    {{"slide_num": 1, "headline": "...", "subtext": "..."}},
    ...
  ]
}}

Headlines: under 8 words. Subtext: under 15 words."""

        result = self.ollama.generate_with_json(prompt, system=self.SYSTEM_PROMPT)

        caption_prompt = f"""Write an Instagram caption for local food picks.

Content: {body[:200]}

Requirements:
- Start with "559 foodies, this one's for you!" or similar
- Highlight what makes these spots special
- End with CTA: "Save this for your next meal out! 📌"
- Under 100 words"""

        caption = self.ollama.generate(caption_prompt, system=self.SYSTEM_PROMPT)

        return {
            'platform': 'instagram',
            'type': 'carousel',
            'content': {
                'slides': result.get('slides', []),
                'template_id': 'eats_carousel'
            },
            'caption': caption.strip(),
            'hashtags': self.HASHTAGS_INSTAGRAM[:7],
            'utm_link': self._build_utm_link('instagram', 'eats_carousel')
        }

    def _create_poll_carousel(self, poll_section: dict) -> dict:
        """Create engagement/poll carousel for Instagram."""
        question = poll_section.get('question', '')
        options = poll_section.get('options', [])

        slides = [
            {
                'slide_num': 1,
                'headline': question,
                'subtext': 'Swipe to see the options! 👉'
            }
        ]

        for i, option in enumerate(options[:4], 2):
            slides.append({
                'slide_num': i,
                'headline': option,
                'subtext': f'Option {chr(64+i-1)}' if i <= 5 else ''
            })

        slides.append({
            'slide_num': len(options) + 2,
            'headline': 'Drop your answer in the comments!',
            'subtext': 'Tag someone from the 559 who should vote too 👇'
        })

        caption = f"""We want to hear from you! 🗳️

{question}

Drop your answer in the comments - A, B, C, or D!

Tag your 559 crew so they can vote too! 🏡

#the559 #fresno #clovis #valleylife"""

        return {
            'platform': 'instagram',
            'type': 'carousel',
            'content': {
                'slides': slides,
                'template_id': 'poll_carousel'
            },
            'caption': caption,
            'hashtags': ['#the559', '#fresno', '#clovis', '#valleylife', '#559poll'],
            'utm_link': self._build_utm_link('instagram', 'poll_carousel')
        }

    def _generate_facebook(self, sections: dict, newsletter_id: int) -> list[dict]:
        """Generate Facebook posts."""
        posts = []

        # Post 1: Event announcement
        if sections.get('this_week_in_the_559', {}).get('items'):
            posts.append(self._create_fb_event_post(sections['this_week_in_the_559']))

        # Post 2: Eats & Drinks
        if sections.get('eats_and_drinks', {}).get('body'):
            posts.append(self._create_fb_eats_post(sections['eats_and_drinks']))

        # Post 3: Poll/question
        if sections.get('poll', {}).get('question'):
            posts.append(self._create_fb_poll_post(sections['poll']))

        return posts

    def _create_fb_event_post(self, twiv_section: dict) -> dict:
        """Create Facebook event announcement post."""
        events = twiv_section.get('items', [])[:3]
        intro = twiv_section.get('intro', '')

        events_text = "\n".join([
            f"📍 {e['title']} - {e.get('date', 'TBA')}"
            for e in events
        ])

        prompt = f"""Write a Facebook post announcing local events.

Intro: {intro}

Events:
{events_text}

Requirements:
- Friendly, community-focused tone
- Include the event details
- End with CTA to subscribe for more events
- Under 200 words
- Use some emojis naturally"""

        content = self.ollama.generate(prompt, system=self.SYSTEM_PROMPT)

        return {
            'platform': 'facebook',
            'type': 'event',
            'content': {
                'text': content.strip(),
                'link': self._build_utm_link('facebook', 'event_post')
            },
            'utm_link': self._build_utm_link('facebook', 'event_post')
        }

    def _create_fb_eats_post(self, eats_section: dict) -> dict:
        """Create Facebook eats & drinks post."""
        body = eats_section.get('body', '')

        prompt = f"""Write a Facebook post sharing local food picks and restaurant news.

Content: {body}

Requirements:
- Start with a mouth-watering hook
- Highlight the local spots and what makes them worth trying
- End with "Share with someone who needs to try this!"
- Under 150 words
- Conversational tone"""

        content = self.ollama.generate(prompt, system=self.SYSTEM_PROMPT)

        return {
            'platform': 'facebook',
            'type': 'eats',
            'content': {
                'text': content.strip(),
                'link': self._build_utm_link('facebook', 'eats_post')
            },
            'utm_link': self._build_utm_link('facebook', 'eats_post')
        }

    def _create_fb_poll_post(self, poll_section: dict) -> dict:
        """Create Facebook poll post."""
        question = poll_section.get('question', '')
        options = poll_section.get('options', [])

        options_text = "\n".join([f"{chr(65+i)}. {opt}" for i, opt in enumerate(options)])

        content = f"""🗳️ Quick Poll for the 559!

{question}

{options_text}

Drop your answer in the comments! Let's see what the 559 thinks. 👇

📬 Want more local updates? Subscribe to The 559 - link in comments!"""

        return {
            'platform': 'facebook',
            'type': 'poll',
            'content': {
                'text': content,
                'link': self._build_utm_link('facebook', 'poll_post')
            },
            'utm_link': self._build_utm_link('facebook', 'poll_post')
        }

    def _build_utm_link(self, platform: str, content_type: str) -> str:
        """Build UTM-tagged link for tracking."""
        base_url = "https://the559.com/subscribe"  # Replace with actual URL
        return (
            f"{base_url}?"
            f"utm_source={platform}&"
            f"utm_medium=organic&"
            f"utm_campaign=newsletter_social&"
            f"utm_content={content_type}"
        )


def main():
    """Test social content generation."""
    generator = SocialContentGenerator()

    # Check Ollama
    if not generator.ollama.is_available():
        print("ERROR: Ollama is not running. Start it with: ollama serve")
        return

    # Get most recent newsletter
    with generator.db.connection() as conn:
        row = conn.execute(
            "SELECT id FROM newsletters ORDER BY created_at DESC LIMIT 1"
        ).fetchone()

    if not row:
        print("No newsletters found. Generate a newsletter first.")
        return

    newsletter_id = row['id']
    print(f"Generating social content from newsletter {newsletter_id}...")

    result = generator.generate_from_newsletter(newsletter_id)

    if 'error' in result:
        print(f"Error: {result['error']}")
        return

    print(f"\nGenerated {result['total_posts']} posts:")
    print(f"  Instagram: {len(result['instagram'])}")
    print(f"  Facebook: {len(result['facebook'])}")

    # Save to JSON for review
    output_path = Path.home() / 'local-newsletter' / 'data' / f"social_content_{newsletter_id}.json"
    with open(output_path, 'w') as f:
        json.dump(result, f, indent=2)
    print(f"\nSaved to: {output_path}")


if __name__ == "__main__":
    main()
