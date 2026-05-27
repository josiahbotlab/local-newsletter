#!/usr/bin/env python3
"""
Webhook Server for The 559 Newsletter

Flask endpoints for:
- Beehiiv webhooks (new subscribers, survey responses)
- Facebook Lead Ads webhooks
- Internal API endpoints
"""

import hashlib
import hmac
import json
import sys
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.config import get_config
from utils.database import DatabaseManager
from utils.logging_setup import setup_logging
from api.beehiiv_client import BeehiivClient
from api.lead_scorer import LeadScorer


# Initialize Flask app
app = Flask(__name__)

# Initialize components
logger = setup_logging(
    name='webhook_server',
    log_file=Path.home() / 'local-newsletter' / 'logs' / 'webhooks.log'
)
db = DatabaseManager()
lead_scorer = LeadScorer()

# Load config
try:
    config = get_config()
    app.config['SECRET_KEY'] = config.get('api', {}).get('secret_key', 'dev-secret-key')
    BEEHIIV_WEBHOOK_SECRET = config.get('beehiiv', {}).get('webhook_secret', '')
    FB_VERIFY_TOKEN = config.get('facebook', {}).get('webhook_verify_token', '')
    FB_APP_SECRET = config.get('facebook', {}).get('app_secret', '')
except Exception as e:
    logger.warning(f"Config not loaded, using defaults: {e}")
    app.config['SECRET_KEY'] = 'dev-secret-key'
    BEEHIIV_WEBHOOK_SECRET = ''
    FB_VERIFY_TOKEN = ''
    FB_APP_SECRET = ''


# =============================================================================
# Helper Functions
# =============================================================================

def verify_beehiiv_signature(payload: bytes, signature: str) -> bool:
    """Verify Beehiiv webhook signature."""
    if not BEEHIIV_WEBHOOK_SECRET:
        logger.warning("Beehiiv webhook secret not configured")
        return True  # Allow in development

    expected = hmac.new(
        BEEHIIV_WEBHOOK_SECRET.encode(),
        payload,
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(f"sha256={expected}", signature)


def verify_facebook_signature(payload: bytes, signature: str) -> bool:
    """Verify Facebook webhook signature."""
    if not FB_APP_SECRET:
        logger.warning("Facebook app secret not configured")
        return True  # Allow in development

    expected = hmac.new(
        FB_APP_SECRET.encode(),
        payload,
        hashlib.sha1
    ).hexdigest()

    return hmac.compare_digest(f"sha1={expected}", signature)


# =============================================================================
# Health Check
# =============================================================================

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint."""
    return jsonify({
        'status': 'healthy',
        'timestamp': datetime.now().isoformat(),
        'service': 'The 559 Newsletter API'
    })


# =============================================================================
# Beehiiv Webhooks
# =============================================================================

@app.route('/webhook/beehiiv/subscriber', methods=['POST'])
def beehiiv_subscriber_webhook():
    """
    Handle Beehiiv new subscriber notifications.

    Expected payload:
    {
        "type": "subscription.created",
        "data": {
            "email": "...",
            "id": "...",
            "utm_source": "...",
            "utm_campaign": "...",
            ...
        }
    }
    """
    # Verify signature
    signature = request.headers.get('X-Beehiiv-Signature', '')
    if not verify_beehiiv_signature(request.data, signature):
        logger.warning("Invalid Beehiiv webhook signature")
        return jsonify({'error': 'Invalid signature'}), 401

    payload = request.get_json()
    logger.info(f"Beehiiv subscriber webhook: {payload.get('type')}")

    # Log event
    event_id = db.log_webhook_event(
        source='beehiiv',
        event_type=payload.get('type', 'unknown'),
        payload=json.dumps(payload)
    )

    try:
        event_type = payload.get('type', '')
        data = payload.get('data', {})

        if event_type == 'subscription.created':
            # New subscriber
            db.add_subscriber(
                email=data.get('email'),
                beehiiv_id=data.get('id'),
                source='beehiiv',
                utm_source=data.get('utm_source'),
                utm_medium=data.get('utm_medium'),
                utm_campaign=data.get('utm_campaign')
            )
            logger.info(f"New subscriber added: {data.get('email')}")

        elif event_type == 'subscription.deleted':
            # Subscriber unsubscribed
            with db.connection() as conn:
                conn.execute(
                    "UPDATE subscribers SET status = 'unsubscribed' WHERE email = ?",
                    (data.get('email'),)
                )
            logger.info(f"Subscriber unsubscribed: {data.get('email')}")

        db.mark_webhook_processed(event_id)
        return jsonify({'status': 'processed'}), 200

    except Exception as e:
        logger.error(f"Error processing webhook: {e}", exc_info=True)
        db.mark_webhook_processed(event_id, error_message=str(e))
        return jsonify({'error': str(e)}), 500


@app.route('/webhook/beehiiv/survey', methods=['POST'])
def beehiiv_survey_webhook():
    """
    Handle Beehiiv survey response notifications.

    Expected payload contains survey answers.
    """
    signature = request.headers.get('X-Beehiiv-Signature', '')
    if not verify_beehiiv_signature(request.data, signature):
        return jsonify({'error': 'Invalid signature'}), 401

    payload = request.get_json()
    logger.info("Beehiiv survey webhook received")

    event_id = db.log_webhook_event(
        source='beehiiv',
        event_type='survey.completed',
        payload=json.dumps(payload)
    )

    try:
        data = payload.get('data', {})
        email = data.get('email')

        if not email:
            raise ValueError("Email not found in survey response")

        # Parse survey responses into our format
        answers = data.get('answers', {})
        survey_data = _parse_survey_answers(answers)

        # Process through lead scorer
        result = lead_scorer.process_survey_response(email, survey_data)

        db.mark_webhook_processed(event_id)

        return jsonify({
            'status': 'processed',
            'lead_score': result.get('score'),
            'is_hot_lead': result.get('is_hot_lead')
        }), 200

    except Exception as e:
        logger.error(f"Error processing survey: {e}", exc_info=True)
        db.mark_webhook_processed(event_id, error_message=str(e))
        return jsonify({'error': str(e)}), 500


def _parse_survey_answers(answers: dict) -> dict:
    """
    Parse Beehiiv survey answers into our format.

    Beehiiv survey questions should be configured with these IDs:
    - area: "What area do you live in?"
    - owns_home: "Do you own or rent?"
    - years_in_home: "How long have you lived there?"
    - income_bracket: "Approximate household income?"
    - planning_improvements: "Planning home improvements?"
    - improvement_types: "What type of improvements?"
    - is_business_owner: "Do you own a business?"
    - preferred_discovery: "How do you find local services?"
    """
    # Map answer values
    area_map = {
        'fresno': 'fresno',
        'clovis': 'clovis',
        'madera': 'madera',
    }

    owns_map = {
        'own': True,
        'rent': False,
    }

    years_map = {
        'less than 1 year': 'less_than_1',
        '1-5 years': '1_to_5',
        '5+ years': '5_plus',
    }

    income_map = {
        'under $50k': 'under_50k',
        '$50k - $75k': '50k_75k',
        '$75k - $100k': '75k_100k',
        '$100k - $150k': '100k_150k',
        '$150k+': '150k_plus',
    }

    planning_map = {
        'yes': 1,
        'no': 0,
        'maybe': 2,
    }

    discovery_map = {
        'referrals': 'referrals',
        'google': 'google',
        'social media': 'social',
        'mailers': 'mailers',
    }

    improvement_types = []
    if 'improvement_types' in answers:
        types_answer = answers['improvement_types'].lower()
        type_options = ['hvac', 'roofing', 'solar', 'landscaping', 'windows', 'kitchen', 'bathroom', 'plumbing', 'electrical']
        for opt in type_options:
            if opt in types_answer:
                improvement_types.append(opt)

    return {
        'area': area_map.get(answers.get('area', '').lower(), 'other'),
        'owns_home': owns_map.get(answers.get('owns_home', '').lower()),
        'years_in_home': years_map.get(answers.get('years_in_home', '').lower()),
        'income_bracket': income_map.get(answers.get('income_bracket', '').lower()),
        'planning_improvements': planning_map.get(answers.get('planning_improvements', '').lower()),
        'improvement_types': improvement_types,
        'is_business_owner': 'yes' in answers.get('is_business_owner', '').lower(),
        'preferred_service_discovery': discovery_map.get(answers.get('preferred_discovery', '').lower()),
    }


# =============================================================================
# Facebook Lead Ads Webhooks
# =============================================================================

@app.route('/webhook/facebook', methods=['GET'])
def facebook_webhook_verify():
    """
    Handle Facebook webhook verification challenge.
    """
    mode = request.args.get('hub.mode')
    token = request.args.get('hub.verify_token')
    challenge = request.args.get('hub.challenge')

    if mode == 'subscribe' and token == FB_VERIFY_TOKEN:
        logger.info("Facebook webhook verified")
        return challenge, 200
    else:
        logger.warning("Facebook webhook verification failed")
        return 'Verification failed', 403


@app.route('/webhook/facebook', methods=['POST'])
def facebook_lead_webhook():
    """
    Handle Facebook Lead Ads webhook.

    Expected payload:
    {
        "object": "page",
        "entry": [{
            "changes": [{
                "field": "leadgen",
                "value": {
                    "leadgen_id": "...",
                    "form_id": "...",
                    "page_id": "..."
                }
            }]
        }]
    }
    """
    signature = request.headers.get('X-Hub-Signature', '')
    if not verify_facebook_signature(request.data, signature):
        return jsonify({'error': 'Invalid signature'}), 401

    payload = request.get_json()
    logger.info("Facebook lead webhook received")

    event_id = db.log_webhook_event(
        source='facebook',
        event_type='leadgen',
        payload=json.dumps(payload)
    )

    try:
        # Process lead entries
        for entry in payload.get('entry', []):
            for change in entry.get('changes', []):
                if change.get('field') == 'leadgen':
                    lead_data = change.get('value', {})
                    _process_facebook_lead(lead_data)

        db.mark_webhook_processed(event_id)
        return jsonify({'status': 'processed'}), 200

    except Exception as e:
        logger.error(f"Error processing Facebook lead: {e}", exc_info=True)
        db.mark_webhook_processed(event_id, error_message=str(e))
        return jsonify({'error': str(e)}), 500


def _process_facebook_lead(lead_data: dict):
    """
    Process a Facebook lead.

    In production, you'd use the Graph API to fetch full lead details
    using the leadgen_id.
    """
    leadgen_id = lead_data.get('leadgen_id')
    logger.info(f"Processing Facebook lead: {leadgen_id}")

    # In a full implementation, fetch lead details:
    # GET /{leadgen_id}?access_token=...

    # For now, just log that we received it
    # The n8n workflow handles the actual Beehiiv integration


# =============================================================================
# Internal API Endpoints
# =============================================================================

@app.route('/api/hot-leads', methods=['GET'])
def get_hot_leads():
    """Get hot leads ready for pipeline."""
    limit = request.args.get('limit', 50, type=int)
    leads = lead_scorer.get_hot_leads_for_pipeline(limit)
    return jsonify({
        'leads': leads,
        'count': len(leads)
    })


@app.route('/api/hot-leads/feed', methods=['POST'])
def feed_hot_leads():
    """Feed hot leads to B2C pipeline."""
    data = request.get_json()
    lead_ids = data.get('lead_ids', [])

    if not lead_ids:
        return jsonify({'error': 'No lead IDs provided'}), 400

    result = lead_scorer.feed_to_pipeline(lead_ids)
    return jsonify(result)


@app.route('/api/metrics', methods=['GET'])
def get_metrics():
    """Get newsletter metrics for reporting."""
    days = request.args.get('days', 7, type=int)
    metrics = db.get_metrics_for_report(days)
    scoring = lead_scorer.get_scoring_summary()

    return jsonify({
        'newsletter_metrics': metrics,
        'lead_scoring': scoring,
        'generated_at': datetime.now().isoformat()
    })


@app.route('/api/subscribers/sync', methods=['POST'])
def sync_subscribers():
    """Trigger subscriber sync from Beehiiv."""
    try:
        client = BeehiivClient()
        subscribers = client.sync_all_subscribers()

        synced = 0
        for sub in subscribers:
            try:
                db.add_subscriber(
                    email=sub.get('email'),
                    beehiiv_id=sub.get('id'),
                    source='beehiiv_sync',
                    utm_source=sub.get('utm_source'),
                    utm_medium=sub.get('utm_medium'),
                    utm_campaign=sub.get('utm_campaign')
                )
                synced += 1
            except Exception as e:
                logger.debug(f"Sync skip (likely duplicate): {e}")

        return jsonify({
            'status': 'completed',
            'total_fetched': len(subscribers),
            'synced': synced
        })

    except Exception as e:
        logger.error(f"Subscriber sync failed: {e}")
        return jsonify({'error': str(e)}), 500


@app.route('/api/sponsor-prospects', methods=['GET'])
def get_sponsor_prospects():
    """Get potential sponsors from subscriber list."""
    prospects = db.get_business_owner_prospects()
    return jsonify({
        'prospects': prospects,
        'count': len(prospects)
    })


# =============================================================================
# Error Handlers
# =============================================================================

@app.errorhandler(404)
def not_found(e):
    return jsonify({'error': 'Not found'}), 404


@app.errorhandler(500)
def server_error(e):
    logger.error(f"Server error: {e}")
    return jsonify({'error': 'Internal server error'}), 500


# =============================================================================
# Main
# =============================================================================

def main():
    """Run the webhook server."""
    try:
        config = get_config()
        api_config = config.get('api', {})
        host = api_config.get('host', '0.0.0.0')
        port = api_config.get('port', 5050)
        debug = api_config.get('debug', False)
    except Exception:
        host = '0.0.0.0'
        port = 5050
        debug = True

    logger.info(f"Starting webhook server on {host}:{port}")
    app.run(host=host, port=port, debug=debug)


if __name__ == '__main__':
    main()
