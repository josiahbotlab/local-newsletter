#!/bin/bash
# The 559 Newsletter - Setup Script
# Run this script to set up the newsletter system

set -e

echo "=============================================="
echo "The 559 Newsletter Setup"
echo "=============================================="
echo ""

NEWSLETTER_DIR="$HOME/local-newsletter"
cd "$NEWSLETTER_DIR"

# Check Python version
echo "Checking Python version..."
python3 --version

# Create virtual environment if it doesn't exist
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Install dependencies
echo "Installing Python dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

# Install Playwright browsers
echo "Installing Playwright browsers..."
playwright install chromium

# Create logs directory
echo "Creating directories..."
mkdir -p logs
mkdir -p data/pipeline_exports

# Check for config file
if [ ! -f "config.yaml" ]; then
    echo ""
    echo "WARNING: config.yaml not found!"
    echo "Please copy config.example.yaml to config.yaml and fill in your credentials."
    echo ""
    echo "  cp config.example.yaml config.yaml"
    echo "  nano config.yaml"
    echo ""
else
    echo "Config file found."
fi

# Initialize database
echo "Initializing database..."
python scripts/init_db.py

# Check Ollama
echo ""
echo "Checking Ollama..."
if curl -s http://localhost:11434/api/tags > /dev/null 2>&1; then
    echo "Ollama is running."

    # Check for model
    if ollama list | grep -q "llama3.1"; then
        echo "llama3.1 model is available."
    else
        echo "Pulling llama3.1 model (this may take a while)..."
        ollama pull llama3.1:8b
    fi
else
    echo "WARNING: Ollama is not running."
    echo "Start it with: ollama serve"
    echo "Then pull the model: ollama pull llama3.1:8b"
fi

echo ""
echo "=============================================="
echo "Setup Complete!"
echo "=============================================="
echo ""
echo "Next steps:"
echo "1. Copy config.example.yaml to config.yaml and fill in credentials"
echo "2. Ensure Ollama is running: ollama serve"
echo "3. Test scrapers: python scrapers/run_all.py --scrapers weather"
echo "4. Test generator: python generators/newsletter.py"
echo ""
echo "To install launchd agents for scheduling:"
echo "  cp scripts/launchd/*.plist ~/Library/LaunchAgents/"
echo "  launchctl load ~/Library/LaunchAgents/com.cvhomeowners.*.plist"
echo ""
