#!/bin/bash

echo "Starting Custom Agent Service..."

# Activate virtual environment
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

source venv/bin/activate

# Install dependencies
echo "Installing dependencies..."
pip install -q -r requirements.txt

# Create .env if it doesn't exist
if [ ! -f ".env" ]; then
    if [ -f ".env.example" ]; then
        cp .env.example .env
    else
        echo "PORT=5006" > .env
        echo "ULTRAVOX_API_KEY=" >> .env
        echo "OPENAI_API_KEY=" >> .env
    fi
    echo "⚠️  Please configure .env file with your API keys"
fi

# Start service
echo "Starting service on port 5006..."
python main.py



