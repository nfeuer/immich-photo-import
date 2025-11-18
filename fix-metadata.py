#!/usr/bin/env python3
"""
Metadata Fixer for Immich Photos
Fix and restore metadata for photos with missing or incorrect EXIF data
"""

import os
import sys
import argparse
import json
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional
import logging

import yaml
from PIL import Image
import piexif
from tqdm import tqdm
from rich.console import Console
from rich.table import Table

console = Console()


class MetadataFixer:
    """Fix and restore photo metadata"""

    def __init__(self, config_path: str = "config.yaml"):
        """Initialize the metadata fixer"""
        try:
            with open(config_path, 'r') as f:
                self.config = yaml.safe_load(f)
        except FileNotFoundError:
            # Use default configuration
            self.config = {
                'filters': {
                    'image_extensions': ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.webp', '.heic']
                }
            }

        self._setup_logging()
        self.stats = {
            'total_files': 0,
            'fixed': 0,
            'skipped': 0,
            'errors': 0
        }

    def _setup_logging(self):
        """Setup logging"""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('fix-metadata.log'),
                logging.StreamHandler()
            ]
        )
        self.logger = logging.getLogger(__name__)

    def _is_image_file(self, file_path: Path) -> bool:
        """Check if file is an image"""
        ext = file_path.suffix.lower()
        return ext in self.config['filters']['image_extensions']

    def _extract_date_from_filename(self, filename: str) -> Optional[datetime]:
        """Try to extract date from filename"""
        # Common patterns:
        # IMG_20230815_143022.jpg
        # 2023-08-15_14-30-22.jpg
        # 20230815_143022.jpg
        # Screenshot_2023-08-15-14-30-22.png

        import re

        patterns = [
            # IMG_YYYYMMDD_HHMMSS
            r'(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})',
            # YYYY-MM-DD_HH-MM-SS
            r'(\d{4})-(\d{2})-(\d{2})[_-](\d{2})-(\d{2})-(\d{2})',
            # YYYYMMDD_HHMMSS
            r'(\d{4})(\d{2})(\d{2})[_-](\d{2})(\d{2})(\d{2})',
            # YYYYMMDD
            r'(\d{4})(\d{2})(\d{2})',
        ]

        for pattern in patterns:
            match = re.search(pattern, filename)
            if match:
                try:
                    groups = match.groups()
                    if len(groups) == 6:
                        year, month, day, hour, minute, second = groups
                        return datetime(
                            int(year), int(month), int(day),
                            int(hour), int(minute), int(second)
                        )
                    elif len(groups) == 3:
                        year, month, day = groups
                        return datetime(int(year), int(month), int(day))
                except ValueError:
                    continue

        return None

    def _get_file_dates(self, file_path: Path) -> Dict[str, datetime]:
        """Get file system dates"""
        stat = file_path.stat()
        return {
            'modified': datetime.fromtimestamp(stat.st_mtime),
            'created': datetime.fromtimestamp(stat.st_ctime),
            'accessed': datetime.fromtimestamp(stat.st_atime)
        }

    def _read_exif(self, file_path: Path) -> Optional[Dict]:
        """Read EXIF data from image"""
        try:
            image = Image.open(file_path)
            if 'exif' in image.info:
                return piexif.load(image.info['exif'])
            return None
        except Exception as e:
            self.logger.warning(f"Could not read EXIF from {file_path}: {e}")
            return None

    def _write_exif(self, file_path: Path, exif_dict: Dict) -> bool:
        """Write EXIF data to image"""
        try:
            image = Image.open(file_path)
            exif_bytes = piexif.dump(exif_dict)

            # Save image with new EXIF
            image.save(file_path, exif=exif_bytes, quality=95)
            return True
        except Exception as e:
            self.logger.error(f"Could not write EXIF to {file_path}: {e}")
            return False

    def _read_sidecar_metadata(self, file_path: Path) -> Optional[Dict]:
        """Read metadata from sidecar JSON file"""
        sidecar_path = file_path.with_suffix(file_path.suffix + '.json')
        if sidecar_path.exists():
            try:
                with open(sidecar_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                self.logger.warning(f"Could not read sidecar file {sidecar_path}: {e}")
        return None

    def _degrees_to_gps(self, degrees: float, ref: str) -> Tuple:
        """Convert decimal degrees to GPS EXIF format"""
        abs_degrees = abs(degrees)
        d = int(abs_degrees)
        m = int((abs_degrees - d) * 60)
        s = int(((abs_degrees - d) * 60 - m) * 60 * 100)

        return (
            ((d, 1), (m, 1), (s, 100)),
            ref.encode('utf-8')
        )

    def fix_date_from_filename(self, file_path: Path, dry_run: bool = False) -> bool:
        """Fix date metadata from filename"""
        # Extract date from filename
        date = self._extract_date_from_filename(file_path.name)
        if not date:
            return False

        if dry_run:
            console.print(f"[yellow]Would set date for {file_path.name} to {date}[/yellow]")
            return True

        # Read or create EXIF
        exif_dict = self._read_exif(file_path)
        if exif_dict is None:
            exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}

        # Set date in EXIF
        date_str = date.strftime('%Y:%m:%d %H:%M:%S')
        exif_dict['0th'][piexif.ImageIFD.DateTime] = date_str.encode('utf-8')
        exif_dict['Exif'][piexif.ExifIFD.DateTimeOriginal] = date_str.encode('utf-8')
        exif_dict['Exif'][piexif.ExifIFD.DateTimeDigitized] = date_str.encode('utf-8')

        # Write EXIF
        return self._write_exif(file_path, exif_dict)

    def fix_date_from_filesystem(self, file_path: Path, dry_run: bool = False) -> bool:
        """Fix date metadata from file system timestamps"""
        dates = self._get_file_dates(file_path)

        # Use the oldest date (likely the creation date)
        oldest_date = min(dates['modified'], dates['created'])

        if dry_run:
            console.print(f"[yellow]Would set date for {file_path.name} to {oldest_date}[/yellow]")
            return True

        # Read or create EXIF
        exif_dict = self._read_exif(file_path)
        if exif_dict is None:
            exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}

        # Set date in EXIF
        date_str = oldest_date.strftime('%Y:%m:%d %H:%M:%S')
        exif_dict['0th'][piexif.ImageIFD.DateTime] = date_str.encode('utf-8')
        exif_dict['Exif'][piexif.ExifIFD.DateTimeOriginal] = date_str.encode('utf-8')
        exif_dict['Exif'][piexif.ExifIFD.DateTimeDigitized] = date_str.encode('utf-8')

        # Write EXIF
        return self._write_exif(file_path, exif_dict)

    def fix_from_sidecar(self, file_path: Path, dry_run: bool = False) -> bool:
        """Fix metadata from sidecar JSON file"""
        metadata = self._read_sidecar_metadata(file_path)
        if not metadata:
            return False

        if dry_run:
            console.print(f"[yellow]Would apply sidecar metadata to {file_path.name}[/yellow]")
            return True

        # Read or create EXIF
        exif_dict = self._read_exif(file_path)
        if exif_dict is None:
            exif_dict = {"0th": {}, "Exif": {}, "GPS": {}, "1st": {}, "thumbnail": None}

        # Apply metadata
        modified = False

        # Date/time
        if 'fileCreatedAt' in metadata or 'timestamp' in metadata:
            timestamp = metadata.get('timestamp') or metadata.get('fileCreatedAt')
            if isinstance(timestamp, int):
                date = datetime.fromtimestamp(timestamp)
            else:
                try:
                    date = datetime.fromisoformat(timestamp.replace('Z', '+00:00'))
                except:
                    date = None

            if date:
                date_str = date.strftime('%Y:%m:%d %H:%M:%S')
                exif_dict['0th'][piexif.ImageIFD.DateTime] = date_str.encode('utf-8')
                exif_dict['Exif'][piexif.ExifIFD.DateTimeOriginal] = date_str.encode('utf-8')
                exif_dict['Exif'][piexif.ExifIFD.DateTimeDigitized] = date_str.encode('utf-8')
                modified = True

        # GPS coordinates
        if 'latitude' in metadata and 'longitude' in metadata:
            lat = metadata['latitude']
            lon = metadata['longitude']

            if lat != 0 and lon != 0:
                lat_ref = 'N' if lat >= 0 else 'S'
                lon_ref = 'E' if lon >= 0 else 'W'

                gps_lat, lat_ref_bytes = self._degrees_to_gps(lat, lat_ref)
                gps_lon, lon_ref_bytes = self._degrees_to_gps(lon, lon_ref)

                exif_dict['GPS'][piexif.GPSIFD.GPSLatitude] = gps_lat
                exif_dict['GPS'][piexif.GPSIFD.GPSLatitudeRef] = lat_ref_bytes
                exif_dict['GPS'][piexif.GPSIFD.GPSLongitude] = gps_lon
                exif_dict['GPS'][piexif.GPSIFD.GPSLongitudeRef] = lon_ref_bytes
                modified = True

        # Description
        if 'description' in metadata and metadata['description']:
            desc = metadata['description'][:255]  # EXIF limit
            exif_dict['0th'][piexif.ImageIFD.ImageDescription] = desc.encode('utf-8')
            modified = True

        if modified:
            return self._write_exif(file_path, exif_dict)

        return False

    def restore_metadata(self, directory: str, method: str = 'all', dry_run: bool = False):
        """Restore metadata for all photos in directory"""
        dir_path = Path(directory)
        if not dir_path.exists():
            console.print(f"[red]Error: Directory '{directory}' does not exist[/red]")
            return

        console.print(f"[cyan]Scanning directory: {dir_path}[/cyan]")

        # Find all image files
        image_files = [f for f in dir_path.rglob('*') if f.is_file() and self._is_image_file(f)]
        self.stats['total_files'] = len(image_files)

        console.print(f"[green]Found {len(image_files)} image files[/green]")

        if len(image_files) == 0:
            return

        # Process files
        with tqdm(total=len(image_files), desc="Fixing metadata", unit="file") as pbar:
            for file_path in image_files:
                try:
                    fixed = False

                    if method in ['sidecar', 'all']:
                        if self.fix_from_sidecar(file_path, dry_run):
                            fixed = True

                    if not fixed and method in ['filename', 'all']:
                        if self.fix_date_from_filename(file_path, dry_run):
                            fixed = True

                    if not fixed and method in ['filesystem', 'all']:
                        if self.fix_date_from_filesystem(file_path, dry_run):
                            fixed = True

                    if fixed:
                        self.stats['fixed'] += 1
                    else:
                        self.stats['skipped'] += 1

                except Exception as e:
                    self.logger.error(f"Error processing {file_path}: {e}")
                    self.stats['errors'] += 1

                pbar.update(1)
                pbar.set_postfix({
                    'fixed': self.stats['fixed'],
                    'skipped': self.stats['skipped'],
                    'errors': self.stats['errors']
                })

        # Display summary
        self._display_summary(dry_run)

    def _display_summary(self, dry_run: bool = False):
        """Display processing summary"""
        title = "Metadata Fix Summary (DRY RUN)" if dry_run else "Metadata Fix Summary"
        table = Table(title=title)
        table.add_column("Metric", style="cyan")
        table.add_column("Count", style="green")

        table.add_row("Total Files", str(self.stats['total_files']))
        table.add_row("Fixed", str(self.stats['fixed']))
        table.add_row("Skipped", str(self.stats['skipped']))
        table.add_row("Errors", str(self.stats['errors']))

        console.print(table)


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(description='Metadata Fixer for Immich Photos')
    parser.add_argument(
        'directory',
        help='Directory containing photos to fix'
    )
    parser.add_argument(
        '-c', '--config',
        default='config.yaml',
        help='Path to configuration file'
    )
    parser.add_argument(
        '-m', '--method',
        choices=['sidecar', 'filename', 'filesystem', 'all'],
        default='all',
        help='Method to use for fixing metadata (default: all)'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Perform a dry run without making changes'
    )

    args = parser.parse_args()

    try:
        fixer = MetadataFixer(args.config)
        fixer.restore_metadata(args.directory, args.method, args.dry_run)

    except KeyboardInterrupt:
        console.print("\n[yellow]Operation interrupted by user[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()
