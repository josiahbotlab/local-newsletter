"""
Beehiiv API Client

Python wrapper for Beehiiv API v2.
Handles posts, subscribers, and publication management.
"""

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.logging_setup import get_logger


class BeehiivClient:
    """
    Client for Beehiiv API v2.

    Handles:
    - Creating and managing posts
    - Subscriber management
    - Statistics retrieval
    """

    def __init__(
        self,
        api_key: str | None = None,
        publication_id: str | None = None
    ):
        """
        Initialize Beehiiv client.

        Args:
            api_key: Beehiiv API key
            publication_id: Publication ID
        """
        self.logger = get_logger('beehiiv')

        try:
            config = get_config()
            beehiiv_config = config.get('beehiiv', {})
            self.api_key = api_key or beehiiv_config.get('api_key')
            self.publication_id = publication_id or beehiiv_config.get('publication_id')
            self.base_url = beehiiv_config.get('base_url', 'https://api.beehiiv.com/v2')
        except Exception:
            self.api_key = api_key
            self.publication_id = publication_id
            self.base_url = 'https://api.beehiiv.com/v2'

        if not self.api_key:
            raise ValueError("Beehiiv API key is required")
        if not self.publication_id:
            raise ValueError("Beehiiv publication ID is required")

        self.session = requests.Session()
        self.session.headers.update({
            'Authorization': f'Bearer {self.api_key}',
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        })

    def _request(
        self,
        method: str,
        endpoint: str,
        data: dict | None = None,
        params: dict | None = None
    ) -> dict[str, Any]:
        """
        Make an API request.

        Args:
            method: HTTP method
            endpoint: API endpoint (relative to base URL)
            data: Request body
            params: Query parameters

        Returns:
            Response JSON

        Raises:
            Exception on API error
        """
        url = f"{self.base_url}{endpoint}"

        try:
            response = self.session.request(
                method=method,
                url=url,
                json=data,
                params=params,
                timeout=30
            )

            if response.status_code >= 400:
                self.logger.error(
                    f"Beehiiv API error: {response.status_code} - {response.text}"
                )
                response.raise_for_status()

            return response.json() if response.text else {}

        except requests.RequestException as e:
            self.logger.error(f"Beehiiv request failed: {e}")
            raise

    # =========================================================================
    # Post Management
    # =========================================================================

    def create_post(
        self,
        title: str,
        content: str,
        subtitle: str | None = None,
        status: str = 'draft',
        content_tags: list[str] | None = None
    ) -> dict[str, Any]:
        """
        Create a new post/newsletter.

        Args:
            title: Post title
            content: HTML content
            subtitle: Subtitle/preview text
            status: 'draft' or 'confirmed' (for immediate send)
            content_tags: List of tags

        Returns:
            Created post data
        """
        endpoint = f"/publications/{self.publication_id}/posts"

        data = {
            'title': title,
            'content': content,
            'status': status,
        }

        if subtitle:
            data['subtitle'] = subtitle
        if content_tags:
            data['content_tags'] = content_tags

        self.logger.info(f"Creating post: {title}")
        return self._request('POST', endpoint, data=data)

    def get_post(self, post_id: str) -> dict[str, Any]:
        """
        Get a specific post.

        Args:
            post_id: Post ID

        Returns:
            Post data including stats
        """
        endpoint = f"/publications/{self.publication_id}/posts/{post_id}"
        return self._request('GET', endpoint)

    def list_posts(
        self,
        status: str | None = None,
        limit: int = 20,
        page: int | None = None
    ) -> dict[str, Any]:
        """
        List posts with optional filtering.

        Args:
            status: Filter by status ('draft', 'confirmed', 'archived')
            limit: Number of results per page
            page: Page number

        Returns:
            List of posts with pagination info
        """
        endpoint = f"/publications/{self.publication_id}/posts"

        params = {'limit': limit}
        if status:
            params['status'] = status
        if page:
            params['page'] = page

        return self._request('GET', endpoint, params=params)

    def update_post(
        self,
        post_id: str,
        title: str | None = None,
        content: str | None = None,
        subtitle: str | None = None,
        status: str | None = None
    ) -> dict[str, Any]:
        """
        Update an existing post.

        Args:
            post_id: Post ID
            title: New title
            content: New HTML content
            subtitle: New subtitle
            status: New status

        Returns:
            Updated post data
        """
        endpoint = f"/publications/{self.publication_id}/posts/{post_id}"

        data = {}
        if title:
            data['title'] = title
        if content:
            data['content'] = content
        if subtitle:
            data['subtitle'] = subtitle
        if status:
            data['status'] = status

        if not data:
            return self.get_post(post_id)

        self.logger.info(f"Updating post: {post_id}")
        return self._request('PATCH', endpoint, data=data)

    def delete_post(self, post_id: str) -> bool:
        """
        Delete a post.

        Args:
            post_id: Post ID

        Returns:
            True if deleted
        """
        endpoint = f"/publications/{self.publication_id}/posts/{post_id}"
        self._request('DELETE', endpoint)
        self.logger.info(f"Deleted post: {post_id}")
        return True

    def publish_post(self, post_id: str) -> dict[str, Any]:
        """
        Publish a draft post immediately (sends to subscribers).

        Args:
            post_id: Post ID

        Returns:
            Updated post data
        """
        self.logger.info(f"Publishing post: {post_id}")
        return self.update_post(post_id, status='confirmed')

    def schedule_post(
        self,
        post_id: str,
        scheduled_at: str | datetime
    ) -> dict[str, Any]:
        """
        Schedule a draft post for future delivery.

        Args:
            post_id: Post ID
            scheduled_at: ISO timestamp or datetime for scheduled send

        Returns:
            Updated post data
        """
        endpoint = f"/publications/{self.publication_id}/posts/{post_id}"

        if isinstance(scheduled_at, datetime):
            scheduled_at = scheduled_at.isoformat()

        data = {
            'status': 'scheduled',
            'scheduled_at': scheduled_at,
        }

        self.logger.info(f"Scheduling post {post_id} for {scheduled_at}")
        return self._request('PATCH', endpoint, data=data)

    def get_latest_draft(self) -> dict[str, Any] | None:
        """
        Get the most recent draft post.

        Returns:
            Latest draft post data or None
        """
        result = self.list_posts(status='draft', limit=1)
        data = result.get('data', [])
        return data[0] if data else None

    def get_all_drafts(self) -> list[dict]:
        """
        Get all draft posts.

        Returns:
            List of draft posts
        """
        result = self.list_posts(status='draft', limit=100)
        return result.get('data', [])

    def upload_draft(
        self,
        title: str,
        html_content: str,
        preview_text: str | None = None,
        tags: list[str] | None = None
    ) -> dict[str, Any]:
        """
        Upload a newsletter as a draft to Beehiiv.

        Args:
            title: Newsletter subject line
            html_content: Full HTML content
            preview_text: Email preview text
            tags: Content tags for organization

        Returns:
            Created post data including post_id and preview URL
        """
        result = self.create_post(
            title=title,
            content=html_content,
            subtitle=preview_text,
            status='draft',
            content_tags=tags
        )

        post_data = result.get('data', {})
        self.logger.info(
            f"Draft uploaded: {post_data.get('id')} - {post_data.get('web_url')}"
        )

        return {
            'post_id': post_data.get('id'),
            'title': post_data.get('title'),
            'status': post_data.get('status'),
            'web_url': post_data.get('web_url'),
            'preview_url': post_data.get('preview_url'),
            'created_at': post_data.get('created_at'),
        }

    def get_post_stats(self, post_id: str) -> dict[str, Any]:
        """
        Get statistics for a specific post.

        Args:
            post_id: Post ID

        Returns:
            Post statistics including open rate, CTR, etc.
        """
        post = self.get_post(post_id)
        data = post.get('data', {})

        return {
            'id': data.get('id'),
            'title': data.get('title'),
            'status': data.get('status'),
            'publish_date': data.get('publish_date'),
            'stats': data.get('stats', {}),
            'web_url': data.get('web_url'),
        }

    # =========================================================================
    # Subscriber Management
    # =========================================================================

    def list_subscribers(
        self,
        limit: int = 100,
        page: int | None = None,
        status: str | None = None
    ) -> dict[str, Any]:
        """
        List subscribers.

        Args:
            limit: Results per page (max 100)
            page: Page token for pagination
            status: Filter by status ('active', 'inactive', 'pending', 'validating')

        Returns:
            List of subscribers with pagination
        """
        endpoint = f"/publications/{self.publication_id}/subscriptions"

        params = {'limit': min(limit, 100)}
        if page:
            params['page'] = page
        if status:
            params['status'] = status

        return self._request('GET', endpoint, params=params)

    def get_subscriber(self, subscriber_id: str) -> dict[str, Any]:
        """
        Get a specific subscriber.

        Args:
            subscriber_id: Subscriber ID

        Returns:
            Subscriber data
        """
        endpoint = f"/publications/{self.publication_id}/subscriptions/{subscriber_id}"
        return self._request('GET', endpoint)

    def get_subscriber_by_email(self, email: str) -> dict[str, Any] | None:
        """
        Find a subscriber by email.

        Args:
            email: Email address

        Returns:
            Subscriber data or None if not found
        """
        endpoint = f"/publications/{self.publication_id}/subscriptions"
        params = {'email': email}

        try:
            result = self._request('GET', endpoint, params=params)
            data = result.get('data', [])
            return data[0] if data else None
        except Exception:
            return None

    def create_subscriber(
        self,
        email: str,
        utm_source: str | None = None,
        utm_medium: str | None = None,
        utm_campaign: str | None = None,
        referring_site: str | None = None,
        custom_fields: list[dict] | None = None,
        send_welcome_email: bool = True
    ) -> dict[str, Any]:
        """
        Create a new subscriber.

        Args:
            email: Email address
            utm_source: UTM source
            utm_medium: UTM medium
            utm_campaign: UTM campaign
            referring_site: Referring website
            custom_fields: List of {"name": "...", "value": "..."} dicts
            send_welcome_email: Whether to send welcome email

        Returns:
            Created subscriber data
        """
        endpoint = f"/publications/{self.publication_id}/subscriptions"

        data = {
            'email': email,
            'send_welcome_email': send_welcome_email,
        }

        if utm_source:
            data['utm_source'] = utm_source
        if utm_medium:
            data['utm_medium'] = utm_medium
        if utm_campaign:
            data['utm_campaign'] = utm_campaign
        if referring_site:
            data['referring_site'] = referring_site
        if custom_fields:
            data['custom_fields'] = custom_fields

        self.logger.info(f"Creating subscriber: {email}")
        return self._request('POST', endpoint, data=data)

    def update_subscriber(
        self,
        subscriber_id: str,
        custom_fields: list[dict] | None = None
    ) -> dict[str, Any]:
        """
        Update a subscriber.

        Args:
            subscriber_id: Subscriber ID
            custom_fields: Updated custom fields

        Returns:
            Updated subscriber data
        """
        endpoint = f"/publications/{self.publication_id}/subscriptions/{subscriber_id}"

        data = {}
        if custom_fields:
            data['custom_fields'] = custom_fields

        return self._request('PATCH', endpoint, data=data)

    def delete_subscriber(self, subscriber_id: str) -> bool:
        """
        Delete a subscriber.

        Args:
            subscriber_id: Subscriber ID

        Returns:
            True if deleted
        """
        endpoint = f"/publications/{self.publication_id}/subscriptions/{subscriber_id}"
        self._request('DELETE', endpoint)
        self.logger.info(f"Deleted subscriber: {subscriber_id}")
        return True

    # =========================================================================
    # Publication Info
    # =========================================================================

    def get_publication(self) -> dict[str, Any]:
        """
        Get publication details.

        Returns:
            Publication data
        """
        endpoint = f"/publications/{self.publication_id}"
        return self._request('GET', endpoint)

    def get_publication_stats(self) -> dict[str, Any]:
        """
        Get publication-level statistics.

        Returns:
            Publication stats summary
        """
        pub = self.get_publication()
        data = pub.get('data', {})

        return {
            'name': data.get('name'),
            'subscriber_count': data.get('subscriber_count'),
            'active_subscriber_count': data.get('active_subscriber_count'),
            'total_posts': data.get('total_posts'),
        }

    # =========================================================================
    # Helper Methods
    # =========================================================================

    def sync_all_subscribers(self) -> list[dict]:
        """
        Fetch all subscribers (handles pagination).

        Returns:
            Complete list of all subscribers
        """
        all_subscribers = []
        page = None

        while True:
            result = self.list_subscribers(limit=100, page=page)
            data = result.get('data', [])
            all_subscribers.extend(data)

            # Check for next page
            page = result.get('next_page')
            if not page or not data:
                break

        self.logger.info(f"Synced {len(all_subscribers)} subscribers")
        return all_subscribers


def test_beehiiv():
    """Test Beehiiv connection."""
    try:
        client = BeehiivClient()
        print("Testing Beehiiv connection...")

        pub = client.get_publication_stats()
        print(f"Connected to: {pub.get('name')}")
        print(f"Subscribers: {pub.get('subscriber_count')}")

        return True

    except ValueError as e:
        print(f"Configuration error: {e}")
        return False
    except Exception as e:
        print(f"Connection failed: {e}")
        return False


if __name__ == "__main__":
    test_beehiiv()
