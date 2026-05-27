#!/usr/bin/env bash
#
# install_cron.sh - Set up cron jobs for The 559 Newsletter on Linux VPS
#
# Replaces macOS launchd with cron.
# Scrapers: daily at 6:00 AM Pacific
# Newsletter generate: Tue/Fri at 7:30 AM Pacific
#

set -euo pipefail

NEWSLETTER_DIR="$HOME/local-newsletter"
VENV_ACTIVATE=""
PYTHON="python3"

# Check for virtualenv
if [ -f "$NEWSLETTER_DIR/venv/bin/activate" ]; then
    VENV_ACTIVATE="source $NEWSLETTER_DIR/venv/bin/activate &&"
    PYTHON="python"
    echo "Found virtualenv at $NEWSLETTER_DIR/venv/"
elif [ -f "$NEWSLETTER_DIR/.venv/bin/activate" ]; then
    VENV_ACTIVATE="source $NEWSLETTER_DIR/.venv/bin/activate &&"
    PYTHON="python"
    echo "Found virtualenv at $NEWSLETTER_DIR/.venv/"
else
    echo "No virtualenv found, using system python3"
fi

# Build the cron entries
SCRAPER_CMD="cd $NEWSLETTER_DIR && $VENV_ACTIVATE $PYTHON scrapers/run_all.py --cleanup >> logs/cron_scraper.log 2>&1"
GENERATOR_CMD="cd $NEWSLETTER_DIR && $VENV_ACTIVATE { $PYTHON generators/newsletter.py && $PYTHON scripts/publish_to_listmonk.py && $PYTHON scripts/send_telegram_draft.py; } >> logs/cron_generator.log 2>&1"

# Remove any existing 559 newsletter cron entries
EXISTING_CRON=$(crontab -l 2>/dev/null || true)
FILTERED_CRON=$(echo "$EXISTING_CRON" | grep -v '# the559-' || true)

# Build new crontab
NEW_CRON="$FILTERED_CRON
# the559-env
TZ=America/Los_Angeles

# the559-scrapers: daily at 6:00 AM Pacific
0 6 * * * $SCRAPER_CMD

# the559-generator: Tue and Fri at 7:30 AM Pacific
30 7 * * 2,5 $GENERATOR_CMD
"

# Remove blank lines at the top and ensure trailing newline
NEW_CRON=$(echo "$NEW_CRON" | sed '/^$/N;/^\n$/d')
echo "$NEW_CRON" | crontab -

echo ""
echo "Cron jobs installed:"
echo ""
crontab -l | grep -A1 'the559'
echo ""
echo "Done. Logs will be written to:"
echo "  $NEWSLETTER_DIR/logs/cron_scraper.log"
echo "  $NEWSLETTER_DIR/logs/cron_generator.log"
