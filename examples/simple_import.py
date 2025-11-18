#!/usr/bin/env python3
"""
Simple import example
Demonstrates basic usage of the import functionality
"""

import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from import_photos import ImmichImporter

def main():
    """Simple import example"""
    # Initialize importer
    importer = ImmichImporter('config.yaml')

    # Import photos
    importer.import_files('/path/to/photos')

if __name__ == '__main__':
    main()
