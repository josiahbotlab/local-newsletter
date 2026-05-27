#!/bin/bash
# Install launchd agents for scheduled newsletter tasks

set -e

LAUNCHD_DIR="$HOME/local-newsletter/scripts/launchd"
AGENTS_DIR="$HOME/Library/LaunchAgents"

echo "Installing The 559 Newsletter launchd agents..."
echo ""

# Ensure LaunchAgents directory exists
mkdir -p "$AGENTS_DIR"

# Copy plist files
for plist in "$LAUNCHD_DIR"/*.plist; do
    filename=$(basename "$plist")
    echo "Installing $filename..."
    cp "$plist" "$AGENTS_DIR/"

    # Unload if already loaded
    launchctl unload "$AGENTS_DIR/$filename" 2>/dev/null || true

    # Load the agent
    launchctl load "$AGENTS_DIR/$filename"
done

echo ""
echo "Installed agents:"
launchctl list | grep cvhomeowners || echo "No agents running yet (will start on schedule)"

echo ""
echo "=============================================="
echo "Launchd agents installed!"
echo "=============================================="
echo ""
echo "Schedules:"
echo "  - Content Scraper: Daily at 6:00 AM"
echo "  - Newsletter Generator: Tue/Fri at 8:00 AM"
echo "  - Social Generator: Tue/Fri at 9:00 AM"
echo "  - Subscriber Sync: Every 4 hours"
echo "  - Lead Processor: Every hour"
echo ""
echo "To manually trigger a job:"
echo "  launchctl start com.cvhomeowners.content-scraper"
echo ""
echo "To check logs:"
echo "  tail -f ~/local-newsletter/logs/scraper_stdout.log"
echo ""
