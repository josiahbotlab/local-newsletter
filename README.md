# local-newsletter — The 559

Daily-scraped, AI-drafted local newsletter for the Fresno / Clovis metro ("The 559"). Playwright scrapes events, restaurants, weather, and news from a dozen local sources; an LLM backend (Ollama or Claude CLI) drafts each issue following the in-house "Jas formula" (5th-grade reading level, conversational, no crime/politics); the draft is published as a Listmonk campaign on the same VPS, mirrored to Telegram for a human approval gate, and only goes out once an authorized operator replies `send`. A parallel Beehiiv publish path is retained for the legacy direct-to-Beehiiv flow. The system also includes a lead scorer for survey responses and sponsor-prospect tracking on top of the subscriber base.

## Tech stack

- **Python 3.11+** — scrapers, generator, publish scripts, Flask webhook server (`api/webhook_server.py`).
- **Playwright (chromium)** — every scraper in `scrapers/` inherits from `scrapers/base.py` and drives a headless browser.
- **LLM backend**, selected by `ai_backend` in `config.yaml`:
  - **Ollama** (`generators/ollama_client.py`) — default `llama3.1:8b`, fallback `mistral:7b`.
  - **Claude CLI** (`generators/claude_client.py`) — shells out to the local `claude` binary.
- **Listmonk** (self-hosted on this VPS) — primary newsletter sender. Campaigns are created via the REST API at `LISTMONK_URL` and only marked `running` after Telegram approval.
- **Beehiiv** — parallel/legacy path. `publish_newsletter.py` (top-level) and `scripts/publish_to_beehiiv.py` push to the Beehiiv v2 API.
- **Telegram bot** — approval gate. `scripts/send_telegram_draft.py` posts the draft to a private chat; `scripts/telegram_approve.py` long-polls for `send` / `preview` replies.
- **n8n** — workflow JSON in `workflows/` (Facebook Lead Ads → Listmonk, Google Form lead scoring). Imported into a separate n8n instance, not run from this repo.
- **SQLite** — single file at `data/newsletter.db`, schema in `data/schema.sql`.

## Architecture overview

```
                 cron 6am PT                cron Tue/Fri 7:30am PT
                     |                                |
                     v                                v
        scrapers/run_all.py --cleanup     generators/newsletter.py
                     |                                |
                     v                                v
              data/newsletter.db --------------> data/drafts/newsletter_YYYYMMDD_HHMMSS.html
                                                     |
                                                     v
                                       scripts/publish_to_listmonk.py
                                          (POST /api/campaigns, status=draft)
                                                     |
                                                     v
                                      scripts/send_telegram_draft.py
                                       (sends HTML draft + campaign id
                                        to THE559_TELEGRAM_CHAT_ID)
                                                     |
                                                     v
                          (human reviews and replies "send" or "preview")
                                                     |
                                                     v
                            telegram-approve.service  (always-on, long-polls)
                                                     |
                            scripts/telegram_approve.py
                                                     |
                            PUT /api/campaigns/<id>/status {"status":"running"}
                                                     |
                                                     v
                                         Listmonk delivers to subscribers
```

Concrete daily / weekly invocations:

- **Daily 06:00 Pacific** (cron): `cd /home/agent/local-newsletter && python3 scrapers/run_all.py --cleanup`
- **Tue / Fri 07:30 Pacific** (cron): `python3 generators/newsletter.py && python3 scripts/publish_to_listmonk.py && python3 scripts/send_telegram_draft.py`
- **Always-on**: `systemctl --user status telegram-approve.service` runs `scripts/telegram_approve.py`, which long-polls `getUpdates` on the Telegram Bot API. Only messages whose `chat.id` matches `THE559_TELEGRAM_CHAT_ID` are honored.

Scraper inventory (registered in `scrapers/run_all.py`):

- `food_events`, `nightlife`, `local_news`, `weather`
- `clovis_events`, `fresno_events`, `venues` (Tower Theatre, Save Mart Center, etc.)
- `real_estate`, `eventbrite`, `visit_fresno`, `downtownfresno`
- `fresno_bee_events` — **disabled**, imported only. Cloudflare WAF blocks this VPS IP.

Subscriber import path:

- `scripts/import_subscribers.py /path/to/beehiiv_export.csv` — reads a Beehiiv CSV export, POSTs each row to `POST /api/subscribers` on Listmonk, attaches the list id from `LISTMONK_LIST_ID` (defaults to `3`, "The 559"). Duplicates are skipped, not errored.

Parallel Beehiiv path (legacy / still wired):

- `publish_newsletter.py` (top-level) — push the latest draft to Beehiiv via `api/beehiiv_client.py`. Supports `--latest`, `--preview`, `--send`, and `--beehiiv-id` for editing an existing Beehiiv post.
- `scripts/publish_to_beehiiv.py` — minimal direct-API alternative used by ad-hoc runs.

n8n flows in `workflows/`:

- `facebook_leads_to_beehiiv.json` — Facebook Lead Ads webhook → Beehiiv subscriber API.
- `google_form_lead_scoring.json` — Google Form submission → lead scorer → DB.

Drafts land in `data/drafts/` as `newsletter_<timestamp>.html` (plus a `_beehiiv.txt` plaintext variant). The campaign id of the most recent Listmonk upload is cached at `data/drafts/.last_listmonk_campaign_id` and consumed by both the Telegram notifier and the approval listener.

## Running it locally

```bash
git clone git@github.com:josiahbotlab/local-newsletter.git
cd local-newsletter

# Python deps
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium

# Config
cp config.example.yaml config.yaml          # then fill in Beehiiv api_key / publication_id
cp .env.example .env                        # then fill in Listmonk + Telegram creds

# LLM backend — pick one
#   Option A: local Ollama
ollama serve &
ollama pull llama3.1:8b
#   Option B: Claude CLI — set ai_backend: "claude_cli" in config.yaml,
#             and make sure the `claude` binary is on PATH.

# DB
python3 scripts/init_db.py

# Smoke tests
python3 scrapers/run_all.py --scrapers weather --no-headless   # single scraper
python3 generators/newsletter.py                                # writes to data/drafts/
python3 scripts/publish_to_listmonk.py                          # creates Listmonk campaign
python3 scripts/send_telegram_draft.py                          # sends to Telegram

# Approval listener (run as a service in production; see scripts/install_cron.sh)
python3 scripts/telegram_approve.py
```

If `requirements.txt` is missing a dep your environment needs, the key direct imports are: `flask`, `requests`, `playwright`, `pyyaml`, `jinja2`, plus `google-api-python-client` and `google-auth` if you wire up `integrations/google_forms.py`.

## Environment variables

All env vars read by the code. Listmonk and Telegram vars are required for the production flow; Beehiiv vars are only needed for the legacy publish path (in practice Beehiiv creds normally live in `config.yaml` instead).

| Variable | Read by | Description |
|---|---|---|
| `LISTMONK_URL` | `scripts/publish_to_listmonk.py`, `scripts/telegram_approve.py`, `scripts/import_subscribers.py` | Base URL for the Listmonk API. Defaults to `http://localhost:9000`. |
| `LISTMONK_USER` | same | Listmonk admin username. Defaults to `admin`. |
| `LISTMONK_PASS` | same | Listmonk admin password. **Required** — scripts hard-exit with an error if unset. |
| `LISTMONK_LIST_ID` | `publish_to_listmonk.py`, `import_subscribers.py` | Numeric list id. Defaults to `3` ("The 559"). |
| `LISTMONK_TEMPLATE_ID` | `publish_to_listmonk.py` | Numeric template id. Defaults to `4`. |
| `LISTMONK_FROM_EMAIL` | `publish_to_listmonk.py` | From-address used on outbound campaigns. |
| `LISTMONK_PREVIEW_URL` | `telegram_approve.py` | Base URL used to build `/admin/campaigns/<id>` preview links. Defaults to `LISTMONK_URL`. |
| `THE559_TELEGRAM_BOT_TOKEN` | `send_telegram_draft.py`, `telegram_approve.py` | BotFather token. |
| `THE559_TELEGRAM_CHAT_ID` | same | The only chat id allowed to issue `send` / `preview`. |
| `BEEHIIV_API_KEY` | `scripts/publish_to_beehiiv.py` | Beehiiv v2 API key (legacy direct path). |
| `BEEHIIV_PUB_ID` | `scripts/publish_to_beehiiv.py` | Beehiiv publication id (legacy direct path). |
| `UNSPLASH_ACCESS_KEY` | `utils/image_search.py` | Optional. Enables Unsplash stock-image fallback for header images. |
| `NEWSLETTER_CONFIG` | `utils/config.py` | Optional. Explicit path to a non-default `config.yaml`. |

## Configuration (`config.yaml`)

`config.yaml` is **gitignored** because it contains production credentials. `config.example.yaml` ships with placeholders. Top-level sections:

- `beehiiv` — `api_key`, `publication_id`, `webhook_secret`, `base_url`. Used by `api/beehiiv_client.py` and `publish_newsletter.py`.
- `ai_backend` — `"ollama"` or `"claude_cli"`. Selects which generator client `generators/newsletter.py` instantiates.
- `ollama` — `base_url`, `models.primary`, `models.fallback`, `temperature`, `max_tokens`.
- `database` — `path` to `newsletter.db`, optional `outreach_db_path` for the AI Outreach Machine integration.
- `api` — `host`, `port`, `debug`, `secret_key` for the Flask webhook server.
- `facebook` — `app_id`, `app_secret`, `page_access_token`, `webhook_verify_token` for Lead Ads webhook verification.
- `weather` — OpenWeatherMap API key + Fresno coordinates.
- `scrapers` — `user_agent`, `timeout`, `delay_seconds`, `playwright.headless`, `playwright.slow_mo`.
- `newsletter` — `name`, `tagline`, `slug`, send schedule, target word count, ordered section list.
- `lead_scoring` — point values per attribute and `hot_lead_threshold` / `warm_lead_threshold`.
- `social` — Instagram and Facebook posting config, default hashtags, UTM params.
- `sponsors` — target verticals and annual tier pricing.
- `logging` — level, file path, rotation settings.
- `n8n` — base URL and per-flow webhook paths.
- `paths` — absolute paths to repo subdirectories (rarely overridden).

## Status / scope

**Working today:**

- Daily 6am scrape across 11 sources (Fresno Bee disabled — see below).
- Tue/Fri generator → Listmonk draft → Telegram notification.
- Telegram approval gate via `telegram-approve.service`; only a single hard-coded chat id can release a campaign.
- Subscriber import from Beehiiv CSV exports into Listmonk.
- Lead scoring + hot-lead pipeline endpoints in `api/webhook_server.py`.

**Known issues / WIP:**

- **Fresno Bee scraper is disabled.** Cloudflare's WAF blocks the VPS IP. The module is still imported in `scrapers/run_all.py` but excluded from the `SCRAPERS` dict. Re-enable by routing through a residential proxy or running that scraper locally.
- **Beehiiv path is no longer the primary sender.** `publish_newsletter.py` and the n8n Facebook → Beehiiv flow still work, but production sends go through Listmonk. The two paths diverged in early 2026.
- **No auto-promote.** Every campaign requires a human `send` reply on Telegram. This is intentional, not a TODO.
- **No multi-tenant or multi-publication support.** List id, template id, chat id, and list name (`"The 559"`) are all hard-coded or single-valued.

**Out of scope (deliberate):**

- Crime / politics content (Jas-formula rule).
- Open subscriber self-service. Subscribers are imported from Facebook Lead Ads and Beehiiv exports, not from a public signup form on this repo.
