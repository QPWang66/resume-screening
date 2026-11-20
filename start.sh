#!/bin/bash

echo "============================================"
echo "        Resume Screener - Starting Up"
echo "============================================"
echo ""

# Check if Docker is running
if ! docker info > /dev/null 2>&1; then
    echo "[ERROR] Docker is not running!"
    echo ""
    echo "Please start Docker Desktop and try again."
    exit 1
fi

echo "[OK] Docker is running"
echo ""

# Check if .env exists, if not create from example
if [ ! -f ".env" ]; then
    echo "[INFO] Creating configuration file from template..."
    cp ".env.example" ".env"
    echo "[OK] Configuration file created"
    echo ""
fi

echo "[INFO] Starting Resume Screener..."
echo "      This may take a few minutes on first run."
echo ""

# Start the containers
docker-compose up -d --build

if [ $? -ne 0 ]; then
    echo ""
    echo "[ERROR] Failed to start. Please check the error above."
    exit 1
fi

echo ""
echo "============================================"
echo "      Resume Screener is now running!"
echo "============================================"
echo ""
echo "Open your browser and go to:"
echo ""
echo "    http://localhost:3000"
echo ""
echo "============================================"

# Try to open browser (works on Mac and some Linux)
if command -v open &> /dev/null; then
    open http://localhost:3000
elif command -v xdg-open &> /dev/null; then
    xdg-open http://localhost:3000
fi
