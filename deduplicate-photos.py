#!/usr/bin/env python3
"""
Photo Deduplication Tool for Immich
Find and manage duplicate photos before or after import
"""

import os
import sys
import hashlib
import argparse
import json
from pathlib import Path
from typing import Dict, List, Set, Tuple
from collections import defaultdict
import logging

import yaml
from PIL import Image
import imagehash
from tqdm import tqdm
from rich.console import Console
from rich.table import Table
from rich.prompt import Confirm

console = Console()


class PhotoDeduplicator:
    """Find and manage duplicate photos"""

    def __init__(self, config_path: str = "config.yaml"):
        """Initialize the deduplicator"""
        self.config = self._load_config(config_path)
        self._setup_logging()
        self.duplicates = {
            'exact': defaultdict(list),      # Exact hash matches
            'perceptual': defaultdict(list)   # Perceptual hash matches
        }
        self.stats = {
            'total_files': 0,
            'unique_files': 0,
            'exact_duplicates': 0,
            'perceptual_duplicates': 0,
            'bytes_wasted': 0
        }

    def _load_config(self, config_path: str) -> Dict:
        """Load configuration from YAML file"""
        try:
            with open(config_path, 'r') as f:
                return yaml.safe_load(f)
        except FileNotFoundError:
            # Use default configuration
            return {
                'filters': {
                    'image_extensions': ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.webp', '.heic'],
                    'video_extensions': ['.mp4', '.mov', '.avi', '.mkv', '.webm']
                },
                'deduplication': {
                    'method': 'both',
                    'perceptual_threshold': 10
                }
            }

    def _setup_logging(self):
        """Setup logging"""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            handlers=[
                logging.FileHandler('deduplicate.log'),
                logging.StreamHandler()
            ]
        )
        self.logger = logging.getLogger(__name__)

    def _get_file_hash(self, file_path: Path) -> str:
        """Calculate SHA256 hash of file"""
        sha256_hash = hashlib.sha256()
        try:
            with open(file_path, "rb") as f:
                for byte_block in iter(lambda: f.read(4096), b""):
                    sha256_hash.update(byte_block)
            return sha256_hash.hexdigest()
        except Exception as e:
            self.logger.error(f"Error hashing {file_path}: {e}")
            return ""

    def _get_perceptual_hash(self, file_path: Path) -> Optional[str]:
        """Calculate perceptual hash for images"""
        try:
            image = Image.open(file_path)
            return str(imagehash.average_hash(image))
        except Exception as e:
            self.logger.warning(f"Could not calculate perceptual hash for {file_path}: {e}")
            return None

    def _is_media_file(self, file_path: Path) -> bool:
        """Check if file is a media file"""
        ext = file_path.suffix.lower()
        return ext in (
            self.config['filters']['image_extensions'] +
            self.config['filters']['video_extensions']
        )

    def _is_image_file(self, file_path: Path) -> bool:
        """Check if file is an image"""
        ext = file_path.suffix.lower()
        return ext in self.config['filters']['image_extensions']

    def scan_directory(self, directory: str, method: str = 'both') -> Dict:
        """Scan directory for duplicate files"""
        dir_path = Path(directory)
        if not dir_path.exists():
            console.print(f"[red]Error: Directory '{directory}' does not exist[/red]")
            return {}

        console.print(f"[cyan]Scanning directory: {dir_path}[/cyan]")

        # Find all media files
        media_files = [f for f in dir_path.rglob('*') if f.is_file() and self._is_media_file(f)]
        self.stats['total_files'] = len(media_files)

        console.print(f"[green]Found {len(media_files)} media files[/green]")

        if len(media_files) == 0:
            return {}

        # Hash storage
        exact_hashes = defaultdict(list)
        perceptual_hashes = defaultdict(list)

        # Calculate hashes
        with tqdm(total=len(media_files), desc="Analyzing", unit="file") as pbar:
            for file_path in media_files:
                try:
                    # Exact hash (always calculate)
                    if method in ['hash', 'both']:
                        file_hash = self._get_file_hash(file_path)
                        if file_hash:
                            exact_hashes[file_hash].append(file_path)

                    # Perceptual hash (only for images)
                    if method in ['perceptual', 'both'] and self._is_image_file(file_path):
                        perceptual_hash = self._get_perceptual_hash(file_path)
                        if perceptual_hash:
                            perceptual_hashes[perceptual_hash].append(file_path)

                except Exception as e:
                    self.logger.error(f"Error processing {file_path}: {e}")

                pbar.update(1)

        # Find exact duplicates
        if method in ['hash', 'both']:
            for file_hash, files in exact_hashes.items():
                if len(files) > 1:
                    self.duplicates['exact'][file_hash] = files
                    self.stats['exact_duplicates'] += len(files) - 1
                    # Calculate wasted space
                    file_size = files[0].stat().st_size
                    self.stats['bytes_wasted'] += file_size * (len(files) - 1)

        # Find perceptual duplicates
        if method in ['perceptual', 'both']:
            threshold = self.config['deduplication'].get('perceptual_threshold', 10)
            processed = set()

            for hash1, files1 in perceptual_hashes.items():
                if hash1 in processed:
                    continue

                similar_group = list(files1)
                hash1_obj = imagehash.hex_to_hash(hash1)

                for hash2, files2 in perceptual_hashes.items():
                    if hash1 == hash2 or hash2 in processed:
                        continue

                    hash2_obj = imagehash.hex_to_hash(hash2)
                    distance = hash1_obj - hash2_obj

                    if distance <= threshold:
                        similar_group.extend(files2)
                        processed.add(hash2)

                if len(similar_group) > 1:
                    # Remove exact duplicates already found
                    unique_files = []
                    seen_hashes = set()
                    for f in similar_group:
                        fhash = self._get_file_hash(f)
                        if fhash not in seen_hashes:
                            unique_files.append(f)
                            seen_hashes.add(fhash)

                    if len(unique_files) > 1:
                        self.duplicates['perceptual'][hash1] = unique_files
                        self.stats['perceptual_duplicates'] += len(unique_files) - 1

                processed.add(hash1)

        self.stats['unique_files'] = (
            self.stats['total_files'] -
            self.stats['exact_duplicates'] -
            self.stats['perceptual_duplicates']
        )

        return self.duplicates

    def generate_report(self, output_file: str = 'duplicate_report.json'):
        """Generate detailed duplicate report"""
        report = {
            'statistics': self.stats,
            'exact_duplicates': {},
            'perceptual_duplicates': {}
        }

        # Format exact duplicates
        for file_hash, files in self.duplicates['exact'].items():
            report['exact_duplicates'][file_hash] = {
                'count': len(files),
                'size': files[0].stat().st_size,
                'files': [str(f) for f in files]
            }

        # Format perceptual duplicates
        for phash, files in self.duplicates['perceptual'].items():
            report['perceptual_duplicates'][phash] = {
                'count': len(files),
                'files': [str(f) for f in files]
            }

        # Save report
        with open(output_file, 'w') as f:
            json.dump(report, f, indent=2)

        console.print(f"[green]Duplicate report saved to: {output_file}[/green]")
        return output_file

    def display_summary(self):
        """Display deduplication summary"""
        table = Table(title="Duplicate Detection Summary")
        table.add_column("Metric", style="cyan")
        table.add_column("Count", style="green")

        table.add_row("Total Files Scanned", str(self.stats['total_files']))
        table.add_row("Unique Files", str(self.stats['unique_files']))
        table.add_row("Exact Duplicates", str(self.stats['exact_duplicates']))
        table.add_row("Perceptual Duplicates", str(self.stats['perceptual_duplicates']))

        # Format bytes wasted
        mb_wasted = self.stats['bytes_wasted'] / (1024 * 1024)
        gb_wasted = mb_wasted / 1024
        if gb_wasted >= 1:
            size_str = f"{gb_wasted:.2f} GB"
        else:
            size_str = f"{mb_wasted:.2f} MB"

        table.add_row("Wasted Space", size_str)

        console.print(table)

    def remove_duplicates(self, keep: str = 'first', dry_run: bool = True):
        """Remove duplicate files"""
        if not self.duplicates['exact'] and not self.duplicates['perceptual']:
            console.print("[yellow]No duplicates found to remove[/yellow]")
            return

        total_to_remove = 0
        files_to_remove = []

        # Process exact duplicates
        for file_hash, files in self.duplicates['exact'].items():
            if keep == 'first':
                files_to_remove.extend(files[1:])
            elif keep == 'last':
                files_to_remove.extend(files[:-1])
            elif keep == 'largest':
                sorted_files = sorted(files, key=lambda f: f.stat().st_size, reverse=True)
                files_to_remove.extend(sorted_files[1:])
            elif keep == 'smallest':
                sorted_files = sorted(files, key=lambda f: f.stat().st_size)
                files_to_remove.extend(sorted_files[1:])
            elif keep == 'oldest':
                sorted_files = sorted(files, key=lambda f: f.stat().st_mtime)
                files_to_remove.extend(sorted_files[1:])
            elif keep == 'newest':
                sorted_files = sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)
                files_to_remove.extend(sorted_files[1:])

        total_to_remove = len(files_to_remove)

        if dry_run:
            console.print(f"\n[yellow]DRY RUN: Would remove {total_to_remove} duplicate files[/yellow]")
            console.print("[cyan]Remove --dry-run flag to actually delete files[/cyan]")

            # Show sample of files to be removed
            if total_to_remove > 0:
                console.print("\n[yellow]Sample of files to be removed:[/yellow]")
                for f in files_to_remove[:10]:
                    console.print(f"  - {f}")
                if total_to_remove > 10:
                    console.print(f"  ... and {total_to_remove - 10} more")
        else:
            # Confirm deletion
            if not Confirm.ask(f"[red]Delete {total_to_remove} duplicate files?[/red]"):
                console.print("[yellow]Operation cancelled[/yellow]")
                return

            # Delete files
            deleted = 0
            failed = 0

            with tqdm(total=total_to_remove, desc="Removing duplicates", unit="file") as pbar:
                for file_path in files_to_remove:
                    try:
                        file_path.unlink()
                        deleted += 1
                    except Exception as e:
                        self.logger.error(f"Error deleting {file_path}: {e}")
                        failed += 1
                    pbar.update(1)

            console.print(f"\n[green]Successfully deleted {deleted} files[/green]")
            if failed > 0:
                console.print(f"[red]Failed to delete {failed} files[/red]")

    def create_hardlinks(self, output_dir: str, dry_run: bool = True):
        """Replace duplicates with hardlinks to save space"""
        if not self.duplicates['exact']:
            console.print("[yellow]No exact duplicates found for hardlinking[/yellow]")
            return

        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        total_links = 0
        for file_hash, files in self.duplicates['exact'].items():
            total_links += len(files) - 1

        if dry_run:
            console.print(f"\n[yellow]DRY RUN: Would create {total_links} hardlinks[/yellow]")
            return

        created = 0
        with tqdm(total=total_links, desc="Creating hardlinks", unit="link") as pbar:
            for file_hash, files in self.duplicates['exact'].items():
                # Keep the first file as the original
                original = files[0]

                for duplicate in files[1:]:
                    try:
                        # Remove duplicate
                        duplicate.unlink()
                        # Create hardlink
                        os.link(original, duplicate)
                        created += 1
                    except Exception as e:
                        self.logger.error(f"Error creating hardlink for {duplicate}: {e}")
                    pbar.update(1)

        console.print(f"\n[green]Created {created} hardlinks[/green]")


def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(description='Photo Deduplication Tool for Immich')
    parser.add_argument(
        'directory',
        help='Directory to scan for duplicates'
    )
    parser.add_argument(
        '-c', '--config',
        default='config.yaml',
        help='Path to configuration file'
    )
    parser.add_argument(
        '-m', '--method',
        choices=['hash', 'perceptual', 'both'],
        default='both',
        help='Duplicate detection method (default: both)'
    )
    parser.add_argument(
        '-r', '--report',
        help='Generate JSON report file'
    )
    parser.add_argument(
        '--remove',
        action='store_true',
        help='Remove duplicate files'
    )
    parser.add_argument(
        '--keep',
        choices=['first', 'last', 'largest', 'smallest', 'oldest', 'newest'],
        default='first',
        help='Which file to keep when removing duplicates (default: first)'
    )
    parser.add_argument(
        '--hardlink',
        action='store_true',
        help='Replace duplicates with hardlinks'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Perform a dry run without making changes'
    )

    args = parser.parse_args()

    try:
        deduplicator = PhotoDeduplicator(args.config)

        # Scan for duplicates
        deduplicator.scan_directory(args.directory, args.method)

        # Display summary
        deduplicator.display_summary()

        # Generate report if requested
        if args.report:
            deduplicator.generate_report(args.report)

        # Remove duplicates if requested
        if args.remove:
            deduplicator.remove_duplicates(args.keep, args.dry_run)

        # Create hardlinks if requested
        if args.hardlink:
            deduplicator.create_hardlinks(args.directory, args.dry_run)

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
