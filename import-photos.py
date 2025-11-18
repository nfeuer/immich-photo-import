#!/usr/bin/env python3
"""
Immich Photo Import Tool
Main script for bulk importing photos to Immich server
"""

import os
import sys
import hashlib
import json
import logging
import argparse
import mimetypes
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Tuple
import time

import yaml
import requests
from tqdm import tqdm
from PIL import Image
import piexif
from sqlalchemy import create_engine, Column, String, Integer, DateTime, Boolean
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
import imagehash
from rich.console import Console
from rich.table import Table

# Initialize console for rich output
console = Console()

# Database models for progress tracking
Base = declarative_base()


class ImportRecord(Base):
    """Track imported files to enable resume and skip duplicates"""
    __tablename__ = 'import_records'

    id = Column(Integer, primary_key=True)
    file_path = Column(String, unique=True, index=True)
    file_hash = Column(String, index=True)
    perceptual_hash = Column(String, index=True)
    immich_asset_id = Column(String)
    import_date = Column(DateTime, default=datetime.now)
    file_size = Column(Integer)
    status = Column(String)  # success, failed, skipped
    error_message = Column(String, nullable=True)


class ImmichImporter:
    """Main class for importing photos to Immich"""

    def __init__(self, config_path: str = "config.yaml"):
        """Initialize the importer with configuration"""
        self.config = self._load_config(config_path)
        self.session = requests.Session()
        self.session.headers.update({
            'x-api-key': self.config['immich']['api_key'],
            'Accept': 'application/json'
        })
        self.base_url = self.config['immich']['server_url'].rstrip('/')
        self.device_id = self.config['immich']['device_id']

        # Setup logging
        self._setup_logging()

        # Setup database for progress tracking
        if self.config['progress']['enabled']:
            self._setup_database()

        # Statistics
        self.stats = {
            'total': 0,
            'uploaded': 0,
            'skipped': 0,
            'failed': 0,
            'duplicates': 0
        }

    def _load_config(self, config_path: str) -> Dict:
        """Load configuration from YAML file"""
        try:
            with open(config_path, 'r') as f:
                return yaml.safe_load(f)
        except FileNotFoundError:
            console.print(f"[red]Error: Configuration file '{config_path}' not found[/red]")
            console.print("[yellow]Please copy config.yaml.example to config.yaml and update settings[/yellow]")
            sys.exit(1)

    def _setup_logging(self):
        """Setup logging configuration"""
        log_level = getattr(logging, self.config['progress']['log_level'])
        logging.basicConfig(
            level=log_level,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler(self.config['progress']['log_file']),
                logging.StreamHandler()
            ]
        )
        self.logger = logging.getLogger(__name__)

    def _setup_database(self):
        """Setup SQLite database for progress tracking"""
        db_file = self.config['progress']['database_file']
        engine = create_engine(f'sqlite:///{db_file}')
        Base.metadata.create_all(engine)
        Session = sessionmaker(bind=engine)
        self.db_session = Session()

    def _get_file_hash(self, file_path: Path) -> str:
        """Calculate SHA256 hash of file"""
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for byte_block in iter(lambda: f.read(4096), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()

    def _get_perceptual_hash(self, file_path: Path) -> Optional[str]:
        """Calculate perceptual hash for images (for duplicate detection)"""
        try:
            image = Image.open(file_path)
            return str(imagehash.average_hash(image))
        except Exception as e:
            self.logger.warning(f"Could not calculate perceptual hash for {file_path}: {e}")
            return None

    def _is_supported_file(self, file_path: Path) -> bool:
        """Check if file is a supported image or video format"""
        ext = file_path.suffix.lower()
        supported = (
            self.config['filters']['image_extensions'] +
            self.config['filters']['video_extensions']
        )
        return ext in supported

    def _should_exclude(self, file_path: Path) -> bool:
        """Check if file matches exclude patterns"""
        import fnmatch
        for pattern in self.config['filters']['exclude_patterns']:
            if fnmatch.fnmatch(file_path.name, pattern):
                return True
        return False

    def _check_file_size(self, file_path: Path) -> bool:
        """Check if file size is within configured limits"""
        size = file_path.stat().st_size
        min_size = self.config['filters']['min_file_size']
        max_size = self.config['filters']['max_file_size']

        if min_size > 0 and size < min_size:
            return False
        if max_size > 0 and size > max_size:
            return False
        return True

    def _is_already_imported(self, file_path: Path, file_hash: str) -> bool:
        """Check if file has already been imported"""
        if not self.config['progress']['enabled']:
            return False

        record = self.db_session.query(ImportRecord).filter_by(
            file_path=str(file_path)
        ).first()

        if record and record.status == 'success':
            return True

        # Check by hash
        if self.config['deduplication']['enabled']:
            hash_record = self.db_session.query(ImportRecord).filter_by(
                file_hash=file_hash,
                status='success'
            ).first()
            if hash_record:
                return True

        return False

    def _check_duplicate(self, file_hash: str, perceptual_hash: Optional[str]) -> bool:
        """Check for duplicates using hash-based or perceptual detection"""
        if not self.config['deduplication']['enabled']:
            return False

        method = self.config['deduplication']['method']

        # Hash-based duplicate detection
        if method in ['hash', 'both']:
            existing = self.db_session.query(ImportRecord).filter_by(
                file_hash=file_hash,
                status='success'
            ).first()
            if existing:
                self.logger.info(f"Duplicate detected (hash match): {file_hash}")
                return True

        # Perceptual hash duplicate detection
        if method in ['perceptual', 'both'] and perceptual_hash:
            threshold = self.config['deduplication']['perceptual_threshold']
            all_records = self.db_session.query(ImportRecord).filter(
                ImportRecord.perceptual_hash.isnot(None),
                ImportRecord.status == 'success'
            ).all()

            current_hash = imagehash.hex_to_hash(perceptual_hash)
            for record in all_records:
                try:
                    stored_hash = imagehash.hex_to_hash(record.perceptual_hash)
                    distance = current_hash - stored_hash
                    if distance <= threshold:
                        self.logger.info(
                            f"Duplicate detected (perceptual match, distance={distance}): {perceptual_hash}"
                        )
                        return True
                except Exception as e:
                    self.logger.warning(f"Error comparing perceptual hashes: {e}")

        return False

    def _extract_metadata(self, file_path: Path) -> Dict:
        """Extract metadata from image file"""
        metadata = {
            'fileCreatedAt': None,
            'fileModifiedAt': None,
            'latitude': None,
            'longitude': None,
            'description': None,
            'tags': []
        }

        try:
            # Get file timestamps
            stat = file_path.stat()
            metadata['fileModifiedAt'] = datetime.fromtimestamp(stat.st_mtime).isoformat()
            metadata['fileCreatedAt'] = datetime.fromtimestamp(stat.st_ctime).isoformat()

            # Extract EXIF data
            if self.config['metadata']['preserve_exif']:
                try:
                    image = Image.open(file_path)
                    exif_dict = piexif.load(image.info.get('exif', b''))

                    # Extract date taken
                    if '0th' in exif_dict and piexif.ImageIFD.DateTime in exif_dict['0th']:
                        date_str = exif_dict['0th'][piexif.ImageIFD.DateTime].decode('utf-8')
                        try:
                            dt = datetime.strptime(date_str, '%Y:%m:%d %H:%M:%S')
                            metadata['fileCreatedAt'] = dt.isoformat()
                        except ValueError:
                            pass

                    # Extract GPS coordinates
                    if self.config['metadata']['preserve_gps'] and 'GPS' in exif_dict:
                        gps = exif_dict['GPS']
                        if piexif.GPSIFD.GPSLatitude in gps and piexif.GPSIFD.GPSLongitude in gps:
                            lat = self._convert_gps_to_degrees(gps[piexif.GPSIFD.GPSLatitude])
                            lon = self._convert_gps_to_degrees(gps[piexif.GPSIFD.GPSLongitude])

                            if gps.get(piexif.GPSIFD.GPSLatitudeRef, b'N') == b'S':
                                lat = -lat
                            if gps.get(piexif.GPSIFD.GPSLongitudeRef, b'E') == b'W':
                                lon = -lon

                            metadata['latitude'] = lat
                            metadata['longitude'] = lon

                except Exception as e:
                    self.logger.warning(f"Could not extract EXIF from {file_path}: {e}")

            # Check for sidecar JSON file (Google Photos format)
            if self.config['metadata']['use_sidecar_files']:
                sidecar_path = file_path.with_suffix(file_path.suffix + '.json')
                if sidecar_path.exists():
                    metadata.update(self._parse_sidecar_file(sidecar_path))

        except Exception as e:
            self.logger.error(f"Error extracting metadata from {file_path}: {e}")

        return metadata

    def _convert_gps_to_degrees(self, gps_coords) -> float:
        """Convert GPS coordinates to degrees"""
        d, m, s = gps_coords
        return float(d[0]/d[1]) + float(m[0]/m[1])/60 + float(s[0]/s[1])/3600

    def _parse_sidecar_file(self, sidecar_path: Path) -> Dict:
        """Parse metadata from sidecar JSON file"""
        metadata = {}
        try:
            with open(sidecar_path, 'r', encoding='utf-8') as f:
                data = json.load(f)

            # Google Photos format
            if 'title' in data:
                metadata['description'] = data.get('description', '')

            if 'photoTakenTime' in data:
                timestamp = data['photoTakenTime'].get('timestamp')
                if timestamp:
                    metadata['fileCreatedAt'] = datetime.fromtimestamp(int(timestamp)).isoformat()

            if 'geoData' in data:
                geo = data['geoData']
                if 'latitude' in geo and 'longitude' in geo:
                    metadata['latitude'] = geo['latitude']
                    metadata['longitude'] = geo['longitude']

        except Exception as e:
            self.logger.warning(f"Could not parse sidecar file {sidecar_path}: {e}")

        return metadata

    def _upload_asset(self, file_path: Path, metadata: Dict) -> Optional[str]:
        """Upload asset to Immich server"""
        try:
            # Prepare the upload
            device_asset_id = f"{self.device_id}-{file_path.stem}-{file_path.stat().st_mtime}"

            # Prepare multipart form data
            with open(file_path, 'rb') as f:
                files = {
                    'assetData': (file_path.name, f, self._get_mime_type(file_path))
                }

                data = {
                    'deviceAssetId': device_asset_id,
                    'deviceId': self.device_id,
                    'fileCreatedAt': metadata.get('fileCreatedAt', datetime.now().isoformat()),
                    'fileModifiedAt': metadata.get('fileModifiedAt', datetime.now().isoformat()),
                }

                # Add optional metadata
                if metadata.get('latitude') is not None:
                    data['latitude'] = metadata['latitude']
                if metadata.get('longitude') is not None:
                    data['longitude'] = metadata['longitude']

                # Upload to Immich
                response = self.session.post(
                    f'{self.base_url}/api/assets',
                    files=files,
                    data=data,
                    timeout=300
                )

                if response.status_code in [200, 201]:
                    result = response.json()
                    asset_id = result.get('id')
                    self.logger.info(f"Successfully uploaded: {file_path.name} (ID: {asset_id})")
                    return asset_id
                elif response.status_code == 409:
                    # Asset already exists
                    self.logger.info(f"Asset already exists on server: {file_path.name}")
                    return "duplicate"
                else:
                    self.logger.error(
                        f"Upload failed for {file_path.name}: {response.status_code} - {response.text}"
                    )
                    return None

        except Exception as e:
            self.logger.error(f"Error uploading {file_path}: {e}")
            return None

    def _get_mime_type(self, file_path: Path) -> str:
        """Get MIME type for file"""
        mime_type, _ = mimetypes.guess_type(str(file_path))
        return mime_type or 'application/octet-stream'

    def _save_import_record(self, file_path: Path, file_hash: str, perceptual_hash: Optional[str],
                           asset_id: Optional[str], status: str, error_message: Optional[str] = None):
        """Save import record to database"""
        if not self.config['progress']['enabled']:
            return

        record = ImportRecord(
            file_path=str(file_path),
            file_hash=file_hash,
            perceptual_hash=perceptual_hash,
            immich_asset_id=asset_id,
            file_size=file_path.stat().st_size,
            status=status,
            error_message=error_message
        )

        self.db_session.add(record)
        self.db_session.commit()

    def _scan_directory(self, directory: Path) -> List[Path]:
        """Scan directory for supported files"""
        files = []
        for file_path in directory.rglob('*'):
            if file_path.is_file():
                if self._is_supported_file(file_path) and not self._should_exclude(file_path):
                    if self._check_file_size(file_path):
                        files.append(file_path)

        return sorted(files)

    def import_files(self, source_dir: Optional[str] = None):
        """Import files from source directory"""
        if source_dir is None:
            source_dir = self.config['import']['source_directory']

        source_path = Path(source_dir)
        if not source_path.exists():
            console.print(f"[red]Error: Source directory '{source_dir}' does not exist[/red]")
            return

        console.print(f"[cyan]Scanning directory: {source_path}[/cyan]")
        files = self._scan_directory(source_path)
        self.stats['total'] = len(files)

        console.print(f"[green]Found {len(files)} files to process[/green]")

        if len(files) == 0:
            return

        # Process files with progress bar
        batch_size = self.config['import']['batch_size']
        rate_limit = self.config['import']['rate_limit']

        with tqdm(total=len(files), desc="Importing", unit="file") as pbar:
            for i, file_path in enumerate(files):
                try:
                    # Calculate hashes
                    file_hash = self._get_file_hash(file_path)
                    perceptual_hash = None

                    if self.config['deduplication']['enabled'] and \
                       self.config['deduplication']['method'] in ['perceptual', 'both']:
                        ext = file_path.suffix.lower()
                        if ext in self.config['filters']['image_extensions']:
                            perceptual_hash = self._get_perceptual_hash(file_path)

                    # Check if already imported
                    if self.config['import']['skip_imported']:
                        if self._is_already_imported(file_path, file_hash):
                            self.stats['skipped'] += 1
                            pbar.update(1)
                            pbar.set_postfix({
                                'uploaded': self.stats['uploaded'],
                                'skipped': self.stats['skipped'],
                                'failed': self.stats['failed']
                            })
                            continue

                    # Check for duplicates
                    if self._check_duplicate(file_hash, perceptual_hash):
                        action = self.config['deduplication']['on_duplicate']
                        if action == 'skip':
                            self.stats['duplicates'] += 1
                            self.stats['skipped'] += 1
                            self._save_import_record(
                                file_path, file_hash, perceptual_hash, None, 'skipped_duplicate'
                            )
                            pbar.update(1)
                            pbar.set_postfix({
                                'uploaded': self.stats['uploaded'],
                                'skipped': self.stats['skipped'],
                                'failed': self.stats['failed']
                            })
                            continue

                    # Extract metadata
                    metadata = self._extract_metadata(file_path)

                    # Upload asset
                    asset_id = self._upload_asset(file_path, metadata)

                    if asset_id and asset_id != "duplicate":
                        self.stats['uploaded'] += 1
                        self._save_import_record(
                            file_path, file_hash, perceptual_hash, asset_id, 'success'
                        )
                    elif asset_id == "duplicate":
                        self.stats['duplicates'] += 1
                        self.stats['skipped'] += 1
                        self._save_import_record(
                            file_path, file_hash, perceptual_hash, None, 'skipped_duplicate'
                        )
                    else:
                        self.stats['failed'] += 1
                        self._save_import_record(
                            file_path, file_hash, perceptual_hash, None, 'failed', 'Upload failed'
                        )

                    # Rate limiting
                    if rate_limit > 0 and i > 0 and i % rate_limit == 0:
                        time.sleep(1)

                except Exception as e:
                    self.logger.error(f"Error processing {file_path}: {e}")
                    self.stats['failed'] += 1
                    if self.config['progress']['enabled']:
                        file_hash = self._get_file_hash(file_path)
                        self._save_import_record(
                            file_path, file_hash, None, None, 'failed', str(e)
                        )

                    if not self.config['error_handling']['continue_on_error']:
                        raise

                pbar.update(1)
                pbar.set_postfix({
                    'uploaded': self.stats['uploaded'],
                    'skipped': self.stats['skipped'],
                    'failed': self.stats['failed']
                })

        # Display summary
        self._display_summary()

    def _display_summary(self):
        """Display import summary"""
        table = Table(title="Import Summary")
        table.add_column("Metric", style="cyan")
        table.add_column("Count", style="green")

        table.add_row("Total Files", str(self.stats['total']))
        table.add_row("Uploaded", str(self.stats['uploaded']))
        table.add_row("Skipped", str(self.stats['skipped']))
        table.add_row("Duplicates", str(self.stats['duplicates']))
        table.add_row("Failed", str(self.stats['failed']))

        console.print(table)


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(description='Immich Photo Import Tool')
    parser.add_argument(
        '-c', '--config',
        default='config.yaml',
        help='Path to configuration file (default: config.yaml)'
    )
    parser.add_argument(
        '-s', '--source',
        help='Source directory to import from (overrides config)'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Perform a dry run without uploading'
    )

    args = parser.parse_args()

    try:
        importer = ImmichImporter(args.config)
        importer.import_files(args.source)

    except KeyboardInterrupt:
        console.print("\n[yellow]Import interrupted by user[/yellow]")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        sys.exit(1)


if __name__ == '__main__':
    main()
