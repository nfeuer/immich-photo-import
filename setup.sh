#!/bin/bash
# Setup script for Immich Photo Import Tool

set -e

echo "========================================"
echo "Immich Photo Import Tool - Setup"
echo "========================================"
echo ""

# Check Python version
echo "Checking Python version..."
if ! command -v python3 &> /dev/null; then
    echo "Error: Python 3 is not installed"
    echo "Please install Python 3.8 or higher"
    exit 1
fi

PYTHON_VERSION=$(python3 --version | cut -d' ' -f2 | cut -d'.' -f1,2)
REQUIRED_VERSION="3.8"

if [ "$(printf '%s\n' "$REQUIRED_VERSION" "$PYTHON_VERSION" | sort -V | head -n1)" != "$REQUIRED_VERSION" ]; then
    echo "Error: Python $REQUIRED_VERSION or higher is required"
    echo "Current version: $PYTHON_VERSION"
    exit 1
fi

echo "Python version: $PYTHON_VERSION ✓"
echo ""

# Create virtual environment
echo "Creating virtual environment..."
if [ ! -d "venv" ]; then
    python3 -m venv venv
    echo "Virtual environment created ✓"
else
    echo "Virtual environment already exists ✓"
fi
echo ""

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate

# Upgrade pip
echo "Upgrading pip..."
pip install --upgrade pip > /dev/null 2>&1
echo "pip upgraded ✓"
echo ""

# Install dependencies
echo "Installing dependencies..."
echo "This may take a few minutes..."
pip install -r requirements.txt

if [ $? -eq 0 ]; then
    echo "Dependencies installed ✓"
else
    echo "Error installing dependencies"
    exit 1
fi
echo ""

# Create config file if it doesn't exist
if [ ! -f "config.yaml" ]; then
    echo "Creating configuration file..."
    cp config.yaml.example config.yaml
    echo "config.yaml created ✓"
    echo ""
    echo "⚠️  IMPORTANT: Edit config.yaml with your Immich server details"
    echo "   - Set server_url to your Immich server"
    echo "   - Add your API key (generate in Immich settings)"
else
    echo "config.yaml already exists ✓"
fi
echo ""

# Make scripts executable
echo "Making scripts executable..."
chmod +x import-photos.py
chmod +x parse-google-takeout.py
chmod +x deduplicate-photos.py
chmod +x fix-metadata.py
echo "Scripts are executable ✓"
echo ""

echo "========================================"
echo "Setup Complete!"
echo "========================================"
echo ""
echo "Next steps:"
echo "1. Edit config.yaml with your Immich server details"
echo "2. Activate the virtual environment: source venv/bin/activate"
echo "3. Run the import tool: python import-photos.py --help"
echo ""
echo "Quick start:"
echo "  python import-photos.py --source /path/to/photos"
echo ""
echo "For more information, see README.md"
echo ""
