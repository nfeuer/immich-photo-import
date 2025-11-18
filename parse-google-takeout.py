#!/usr/bin/env python3
"""
Google Photos Takeout Parser for Immich
Parses Google Photos Takeout archives and prepares them for import
"""

import os
import sys
import json
import shutil
import argparse
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Tuple, Optional
import logging

import yaml
from tqdm import tqdm
from rich.console import Console
from rich.table import Table

console = Console()


class GoogleTakeoutParser:
    """Parse Google Photos Takeout archives"""

    def __init__(self, config_path: str = "config.yaml"):
        """Initialize the parser"""
        self.config = self._load_config(config_path)
        self._setup_logging()
        self.stats = {
            'total_files': 0,
            'photos_processed': 0,
            'metadata_merged': 0,
            'errors': 0,
            'skipped': 0
        }

    def _load_config(self, config_path: str) -> Dict:
        """Load configuration from YAML file"""
        try:
            with open(config_path, 'r') as f:
                return yaml.safe_load(f)
        except FileNotFoundError:
            console.print(f"[red]Error: Configuration file '{config_path}' not found[/red]")
            sys.exit(1)

    def _setup_logging(self):
        """Setup logging"""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('google-takeout-parse.log'),
                logging.StreamHandler()
            ]
        )
        self.logger = logging.getLogger(__name__)

    def _find_media_files(self, takeout_dir: Path) -> List[Path]:
        """Find all media files in Takeout directory"""
        media_extensions = (
            self.config['filters']['image_extensions'] +
            self.config['filters']['video_extensions']
        )

        media_files = []
        for ext in media_extensions:
            media_files.extend(takeout_dir.rglob(f'*{ext}'))

        return media_files

    def _find_metadata_file(self, media_file: Path) -> Optional[Path]:
        """Find associated JSON metadata file for a media file"""
        # Google Takeout metadata files follow these patterns:
        # 1. filename.ext.json (most common)
        # 2. filename.json (less common)
        # 3. filename.ext(1).json (for duplicates)

        possible_paths = [
            media_file.with_suffix(media_file.suffix + '.json'),
            media_file.with_suffix('.json'),
        ]

        # Check for numbered duplicates
        stem = media_file.stem
        if '(' in stem and ')' in stem:
            base_name = stem.split('(')[0]
            json_name = f"{base_name}.json"
            possible_paths.append(media_file.parent / json_name)

        for json_path in possible_paths:
            if json_path.exists():
                return json_path

        return None

    def _parse_metadata(self, json_path: Path) -> Dict:
        """Parse metadata from Google Photos JSON file"""
        metadata = {
            'title': None,
            'description': None,
            'timestamp': None,
            'latitude': None,
            'longitude': None,
            'altitude': None,
            'url': None,
            'tags': [],
            'album': None
        }

        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            metadata['title'] = data.get('title', '')
            metadata['description'] = data.get('description', '')

            # Extract timestamp
            photo_taken = data.get('photoTakenTime', {})
            if 'timestamp' in photo_taken:
                metadata['timestamp'] = int(photo_taken['timestamp'])

            # Extract GPS data
            geo_data = data.get('geoData', {})
            if geo_data:
                metadata['latitude'] = geo_data.get('latitude', 0.0)
                metadata['longitude'] = geo_data.get('longitude', 0.0)
                metadata['altitude'] = geo_data.get('altitude', 0.0)

            # Extract URL
            metadata['url'] = data.get('url', '')

            # Extract people tags (faces)
            people = data.get('people', [])
            if people:
                metadata['tags'] = [person.get('name', '') for person in people if person.get('name')]

        except Exception as e:
            self.logger.error(f"Error parsing metadata from {json_path}: {e}")

        return metadata

    def _apply_metadata_to_file(self, media_file: Path, metadata: Dict, output_dir: Path) -> bool:
        """Copy file with metadata to output directory"""
        try:
            # Create output directory structure
            rel_path = media_file.relative_to(media_file.parents[2])  # Relative to Takeout root
            output_path = output_dir / rel_path.parent / media_file.name

            output_path.parent.mkdir(parents=True, exist_ok=True)

            # Copy file
            shutil.copy2(media_file, output_path)

            # Create sidecar JSON file with cleaned metadata
            sidecar_path = output_path.with_suffix(output_path.suffix + '.json')
            with open(sidecar_path, 'w', encoding='utf-8') as f:
                json.dump(metadata, f, indent=2)

            # Set file timestamps if available
            if metadata.get('timestamp'):
                timestamp = metadata['timestamp']
                os.utime(output_path, (timestamp, timestamp))

            return True

        except Exception as e:
            self.logger.error(f"Error applying metadata to {media_file}: {e}")
            return False

    def _extract_album_from_path(self, file_path: Path, takeout_root: Path) -> Optional[str]:
        """Extract album name from file path"""
        try:
            # Google Takeout structure: Takeout/Google Photos/Album Name/photo.jpg
            rel_path = file_path.relative_to(takeout_root)
            parts = rel_path.parts

            # Skip "Google Photos" and get album name
            if len(parts) >= 3 and parts[0] == 'Google Photos':
                album = parts[1]
                # Skip special folders
                if album not in ['Photos from 2024', 'Archive', 'Trash']:
                    return album

        except Exception as e:
            self.logger.warning(f"Could not extract album from path {file_path}: {e}")

        return None

    def parse_takeout(self, takeout_dir: Optional[str] = None, output_dir: Optional[str] = None):
        """Parse Google Takeout archive"""
        if takeout_dir is None:
            takeout_dir = self.config['google_takeout']['takeout_directory']

        if output_dir is None:
            output_dir = Path(takeout_dir).parent / 'google-photos-parsed'
        else:
            output_dir = Path(output_dir)

        takeout_path = Path(takeout_dir)
        if not takeout_path.exists():
            console.print(f"[red]Error: Takeout directory '{takeout_dir}' does not exist[/red]")
            return

        console.print(f"[cyan]Scanning Google Takeout directory: {takeout_path}[/cyan]")

        # Find all media files
        media_files = self._find_media_files(takeout_path)
        self.stats['total_files'] = len(media_files)

        console.print(f"[green]Found {len(media_files)} media files[/green]")

        if len(media_files) == 0:
            return

        # Create output directory
        output_dir.mkdir(parents=True, exist_ok=True)

        # Create album mapping file
        album_mapping = {}

        # Process files
        with tqdm(total=len(media_files), desc="Processing", unit="file") as pbar:
            for media_file in media_files:
                try:
                    # Find metadata file
                    metadata_file = self._find_metadata_file(media_file)

                    if metadata_file:
                        # Parse metadata
                        metadata = self._parse_metadata(metadata_file)

                        # Extract album from path
                        album = self._extract_album_from_path(media_file, takeout_path)
                        if album:
                            metadata['album'] = album
                            if album not in album_mapping:
                                album_mapping[album] = []
                            album_mapping[album].append(str(media_file.name))

                        # Apply metadata and copy file
                        if self._apply_metadata_to_file(media_file, metadata, output_dir):
                            self.stats['metadata_merged'] += 1
                    else:
                        # No metadata file found, just copy the file
                        self.logger.warning(f"No metadata file found for {media_file.name}")
                        rel_path = media_file.relative_to(media_file.parents[2])
                        output_path = output_dir / rel_path.parent / media_file.name
                        output_path.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(media_file, output_path)
                        self.stats['skipped'] += 1

                    self.stats['photos_processed'] += 1

                except Exception as e:
                    self.logger.error(f"Error processing {media_file}: {e}")
                    self.stats['errors'] += 1

                pbar.update(1)
                pbar.set_postfix({
                    'processed': self.stats['photos_processed'],
                    'metadata': self.stats['metadata_merged'],
                    'errors': self.stats['errors']
                })

        # Save album mapping
        if album_mapping:
            mapping_file = output_dir / 'album_mapping.json'
            with open(mapping_file, 'w', encoding='utf-8') as f:
                json.dump(album_mapping, f, indent=2)
            console.print(f"[green]Album mapping saved to: {mapping_file}[/green]")

        # Display summary
        self._display_summary(output_dir)

    def _display_summary(self, output_dir: Path):
        """Display parsing summary"""
        table = Table(title="Google Takeout Parsing Summary")
        table.add_column("Metric", style="cyan")
        table.add_column("Count", style="green")

        table.add_row("Total Files", str(self.stats['total_files']))
        table.add_row("Photos Processed", str(self.stats['photos_processed']))
        table.add_row("Metadata Merged", str(self.stats['metadata_merged']))
        table.add_row("Skipped (no metadata)", str(self.stats['skipped']))
        table.add_row("Errors", str(self.stats['errors']))

        console.print(table)
        console.print(f"\n[green]Parsed photos saved to: {output_dir}[/green]")
        console.print("[cyan]You can now import these photos using import-photos.py[/cyan]")

    def create_album_structure(self, parsed_dir: str, album_mapping_file: str):
        """Create album structure for Immich import"""
        console.print("[cyan]Creating album structure...[/cyan]")

        with open(album_mapping_file, 'r') as f:
            album_mapping = json.load(f)

        parsed_path = Path(parsed_dir)
        albums_dir = parsed_path.parent / 'google-photos-albums'
        albums_dir.mkdir(parents=True, exist_ok=True)

        for album_name, files in album_mapping.items():
            album_dir = albums_dir / album_name
            album_dir.mkdir(parents=True, exist_ok=True)

            console.print(f"  Creating album: {album_name} ({len(files)} files)")

            for file_name in files:
                # Find the file in parsed directory
                source_files = list(parsed_path.rglob(file_name))
                if source_files:
                    source = source_files[0]
                    dest = album_dir / file_name

                    # Create symlink or copy
                    try:
                        os.symlink(source, dest)
                    except OSError:
                        shutil.copy2(source, dest)

        console.print(f"[green]Album structure created at: {albums_dir}[/green]")


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(description='Google Photos Takeout Parser for Immich')
    parser.add_argument(
        '-c', '--config',
        default='config.yaml',
        help='Path to configuration file'
    )
    parser.add_argument(
        '-t', '--takeout',
        help='Path to Google Takeout directory'
    )
    parser.add_argument(
        '-o', '--output',
        help='Output directory for parsed photos'
    )
    parser.add_argument(
        '--create-albums',
        action='store_true',
        help='Create album structure from mapping file'
    )
    parser.add_argument(
        '--album-mapping',
        help='Path to album mapping JSON file'
    )

    args = parser.parse_args()

    try:
        takeout_parser = GoogleTakeoutParser(args.config)

        if args.create_albums and args.album_mapping:
            takeout_parser.create_album_structure(args.output, args.album_mapping)
        else:
            takeout_parser.parse_takeout(args.takeout, args.output)

    except KeyboardInterrupt:
        console.print("\n[yellow]Parsing interrupted by user[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
