# Immich Photo Import Tool

A comprehensive bulk photo import tool for [Immich](https://immich.app/) with metadata preservation, deduplication, and Google Photos migration support.

## Features

- **Multiple Source Support**: Import from local directories, Google Photos Takeout, external drives, and network shares
- **Metadata Preservation**: Retain EXIF data, GPS coordinates, timestamps, and descriptions
- **Smart Deduplication**: Hash-based and perceptual duplicate detection with flexible handling options
- **Google Photos Migration**: Parse Google Takeout exports and merge metadata from JSON files
- **Progress Tracking**: Resume interrupted imports with SQLite-based progress tracking
- **Batch Processing**: Configurable batch sizes and rate limiting
- **Error Handling**: Comprehensive error logging and retry mechanisms
- **Metadata Fixing**: Restore missing metadata from filenames, file system, or sidecar files

## Installation

### Prerequisites

- Python 3.8 or higher
- Immich server (v1.100.0 or higher recommended)
- API key from your Immich server

### Setup

1. Clone or download this repository:
```bash
git clone <repository-url>
cd immich-photo-import
```

2. Install Python dependencies:
```bash
pip install -r requirements.txt
```

3. Configure the tool:
```bash
cp config.yaml.example config.yaml
```

4. Edit `config.yaml` with your settings:
   - Set your Immich server URL
   - Add your API key (generate in Immich: Account Settings → API Keys)
   - Configure import preferences

## Tools Overview

### 1. import-photos.py

Main import script for bulk uploading photos to Immich.

**Features:**
- Automatic file scanning and filtering
- EXIF metadata extraction and preservation
- GPS coordinate handling
- Duplicate detection and skipping
- Progress tracking and resume capability
- Rate limiting for large imports

**Usage:**

```bash
# Basic import
python import-photos.py

# Import from specific directory
python import-photos.py --source /path/to/photos

# Use custom config file
python import-photos.py --config my-config.yaml

# Dry run (scan without uploading)
python import-photos.py --dry-run
```

**Examples:**

```bash
# Import vacation photos
python import-photos.py --source /mnt/usb/vacation-2024

# Import with custom configuration
python import-photos.py --config /etc/immich/config.yaml --source ~/Pictures

# Resume interrupted import
python import-photos.py  # Automatically resumes from last position
```

### 2. parse-google-takeout.py

Parse Google Photos Takeout archives and prepare them for import.

**Features:**
- Extract photos from Takeout directory structure
- Parse companion JSON metadata files
- Merge metadata with photos
- Create album mappings
- Preserve GPS coordinates and timestamps

**Usage:**

```bash
# Parse Takeout archive
python parse-google-takeout.py --takeout /path/to/Takeout

# Specify output directory
python parse-google-takeout.py --takeout /path/to/Takeout --output /path/to/parsed

# Create album structure
python parse-google-takeout.py --create-albums --output /path/to/parsed --album-mapping album_mapping.json
```

**Workflow:**

```bash
# Step 1: Download Google Takeout
# Go to https://takeout.google.com and select Google Photos

# Step 2: Extract the archive
unzip takeout-*.zip -d ~/google-takeout

# Step 3: Parse the Takeout
python parse-google-takeout.py --takeout ~/google-takeout --output ~/google-photos-parsed

# Step 4: Import to Immich
python import-photos.py --source ~/google-photos-parsed
```

### 3. deduplicate-photos.py

Find and manage duplicate photos before or after import.

**Features:**
- Hash-based exact duplicate detection
- Perceptual hash for similar image detection
- Configurable similarity threshold
- Multiple duplicate handling options
- Detailed duplicate reports
- Space savings calculation

**Usage:**

```bash
# Scan for duplicates
python deduplicate-photos.py /path/to/photos

# Use perceptual hash only
python deduplicate-photos.py /path/to/photos --method perceptual

# Generate JSON report
python deduplicate-photos.py /path/to/photos --report duplicates.json

# Remove duplicates (dry run)
python deduplicate-photos.py /path/to/photos --remove --dry-run

# Remove duplicates (keep largest)
python deduplicate-photos.py /path/to/photos --remove --keep largest

# Replace duplicates with hardlinks
python deduplicate-photos.py /path/to/photos --hardlink
```

**Keep Options:**
- `first`: Keep the first file found (default)
- `last`: Keep the last file found
- `largest`: Keep the largest file
- `smallest`: Keep the smallest file
- `oldest`: Keep the oldest file (by modification time)
- `newest`: Keep the newest file

### 4. fix-metadata.py

Fix and restore metadata for photos with missing or incorrect EXIF data.

**Features:**
- Extract dates from filenames
- Use file system timestamps
- Apply metadata from sidecar JSON files
- Restore GPS coordinates
- Add descriptions and tags

**Usage:**

```bash
# Fix all metadata
python fix-metadata.py /path/to/photos

# Fix using specific method
python fix-metadata.py /path/to/photos --method filename

# Dry run to preview changes
python fix-metadata.py /path/to/photos --dry-run
```

**Methods:**
- `sidecar`: Use companion JSON files
- `filename`: Extract date from filename patterns
- `filesystem`: Use file modification/creation dates
- `all`: Try all methods in order (default)

**Supported Filename Patterns:**
- `IMG_20230815_143022.jpg`
- `2023-08-15_14-30-22.jpg`
- `20230815_143022.jpg`
- `Screenshot_2023-08-15-14-30-22.png`

## Configuration

The `config.yaml` file controls all aspects of the import process. Key sections:

### Immich Server Settings

```yaml
immich:
  server_url: "http://localhost:2283"
  api_key: "YOUR_API_KEY_HERE"
  device_id: "immich-import-tool"
```

### Import Settings

```yaml
import:
  source_directory: "/path/to/photos"
  batch_size: 50
  rate_limit: 5  # uploads per second
  resume_enabled: true
  skip_imported: true
```

### Deduplication Settings

```yaml
deduplication:
  enabled: true
  method: "both"  # hash, perceptual, or both
  on_duplicate: "skip"  # skip, keep, or report
  perceptual_threshold: 10  # 0-64, lower = more similar
```

### File Filters

```yaml
filters:
  image_extensions:
    - .jpg
    - .jpeg
    - .png
    - .heic
  min_file_size: 1024  # bytes
  exclude_patterns:
    - ".*"  # hidden files
    - "Thumbs.db"
```

## Common Workflows

### Workflow 1: Import Local Photo Library

```bash
# 1. Configure the tool
cp config.yaml.example config.yaml
# Edit config.yaml with your settings

# 2. Check for duplicates first
python deduplicate-photos.py /path/to/photos --report duplicates.json

# 3. Review and remove duplicates if desired
python deduplicate-photos.py /path/to/photos --remove --keep largest

# 4. Import to Immich
python import-photos.py --source /path/to/photos
```

### Workflow 2: Migrate from Google Photos

```bash
# 1. Download Google Takeout
# https://takeout.google.com

# 2. Extract and parse Takeout
python parse-google-takeout.py --takeout ~/Takeout --output ~/google-photos

# 3. Import to Immich
python import-photos.py --source ~/google-photos
```

### Workflow 3: Import with Metadata Fixing

```bash
# 1. Fix metadata first
python fix-metadata.py /path/to/photos --method all

# 2. Verify fixes
python fix-metadata.py /path/to/photos --dry-run

# 3. Import to Immich
python import-photos.py --source /path/to/photos
```

### Workflow 4: Incremental Imports

```bash
# 1. First import
python import-photos.py --source /mnt/photos

# 2. Add new photos to the directory
# ...

# 3. Run again - only new photos will be imported
python import-photos.py --source /mnt/photos
```

## Progress Tracking

The tool maintains a SQLite database (`.import_progress.db`) to track:
- Imported files
- File hashes
- Perceptual hashes
- Import status
- Error messages

This enables:
- Resuming interrupted imports
- Skipping already imported files
- Duplicate detection across import sessions

## Error Handling

Errors are logged to:
- `import.log` - Main import operations
- `google-takeout-parse.log` - Google Takeout parsing
- `deduplicate.log` - Deduplication operations
- `fix-metadata.log` - Metadata fixing operations

Check these files for detailed error information.

## Performance Tips

### Large Libraries (100k+ photos)

1. **Enable rate limiting** to avoid overwhelming the server:
   ```yaml
   import:
     rate_limit: 5
   ```

2. **Use batch processing**:
   ```yaml
   import:
     batch_size: 50
   ```

3. **Pre-deduplicate** before importing:
   ```bash
   python deduplicate-photos.py /path/to/photos --remove --keep largest
   ```

4. **Split imports** by subdirectory:
   ```bash
   python import-photos.py --source /photos/2023
   python import-photos.py --source /photos/2024
   ```

### Network Shares

For slow network connections:
- Reduce batch size
- Lower rate limit
- Enable resume to handle interruptions

### USB Drives

- Copy files locally first for faster processing
- Or use the tool directly with lower rate limits

## Troubleshooting

### "Configuration file not found"

```bash
cp config.yaml.example config.yaml
```

### "Upload failed: 401 Unauthorized"

Check your API key in `config.yaml`. Generate a new one in Immich if needed.

### "Upload failed: 409 Conflict"

The asset already exists on the server. This is normal and will be skipped.

### Missing metadata after import

1. Check EXIF data before import:
   ```bash
   python fix-metadata.py /path/to/photos --dry-run
   ```

2. Apply fixes and re-import:
   ```bash
   python fix-metadata.py /path/to/photos
   ```

### Perceptual hash errors

Some image formats may not support perceptual hashing. Use hash-only mode:
```yaml
deduplication:
  method: "hash"
```

### Import is too slow

1. Increase batch size
2. Increase rate limit
3. Disable duplicate detection temporarily
4. Run from a machine closer to the Immich server

## API Reference

### Immich API Endpoints Used

- `POST /api/assets` - Upload asset
- Headers: `x-api-key`, `Accept: application/json`
- Required fields: `deviceAssetId`, `deviceId`, `fileCreatedAt`, `fileModifiedAt`, `assetData`

### Response Codes

- `200/201` - Success
- `409` - Asset already exists
- `401` - Invalid API key
- `400` - Invalid request

## Security Notes

- Store your `config.yaml` securely (contains API key)
- Add `config.yaml` to `.gitignore`
- Use environment variables for sensitive data in production
- API keys can be revoked in Immich settings

## Advanced Usage

### Custom Device ID per Import

```bash
# Edit config.yaml
immich:
  device_id: "vacation-photos-2024"
```

This helps organize imports by source.

### Selective Import with Filters

```yaml
filters:
  image_extensions:
    - .jpg
    - .png
  exclude_patterns:
    - "*thumbnail*"
    - "*preview*"
  min_file_size: 102400  # 100KB minimum
```

### Album Creation from Folders

```yaml
organization:
  create_albums_from_folders: true
  album_naming: "folder_name"
```

## Contributing

Contributions are welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Submit a pull request

## License

MIT License - See LICENSE file for details

## Support

- GitHub Issues: Report bugs and request features
- Immich Discord: Get help from the community
- Documentation: https://immich.app/docs

## Acknowledgments

- [Immich](https://immich.app/) - Self-hosted photo and video backup solution
- [Pillow](https://python-pillow.org/) - Image processing
- [piexif](https://github.com/hMatoba/Piexif) - EXIF manipulation
- [imagehash](https://github.com/JohannesBuchner/imagehash) - Perceptual hashing

## Changelog

### Version 1.0.0
- Initial release
- Core import functionality
- Google Photos Takeout support
- Deduplication tool
- Metadata fixer
- Progress tracking
- Resume capability

---

Made with ❤️ for the Immich community
