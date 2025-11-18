# Quick Start Guide

Get started with Immich Photo Import Tool in 5 minutes!

## Step 1: Install Dependencies

```bash
# Run the setup script
./setup.sh
```

Or manually:

```bash
# Create virtual environment
python3 -m venv venv

# Activate it
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

## Step 2: Configure

```bash
# Copy example config
cp config.yaml.example config.yaml

# Edit with your settings
nano config.yaml
```

Required settings:
- `immich.server_url`: Your Immich server URL (e.g., `http://localhost:2283`)
- `immich.api_key`: Generate in Immich → Account Settings → API Keys

## Step 3: Import Photos

### Option A: Simple Import

```bash
python import-photos.py --source /path/to/your/photos
```

### Option B: Google Photos Migration

```bash
# Parse Google Takeout
python parse-google-takeout.py --takeout ~/Takeout --output ~/google-photos

# Import to Immich
python import-photos.py --source ~/google-photos
```

### Option C: Deduplicate First

```bash
# Find duplicates
python deduplicate-photos.py /path/to/photos --report duplicates.json

# Remove duplicates (keeps largest)
python deduplicate-photos.py /path/to/photos --remove --keep largest

# Import to Immich
python import-photos.py --source /path/to/photos
```

## Common Commands

### Import with dry run
```bash
python import-photos.py --source /path/to/photos --dry-run
```

### Fix missing metadata
```bash
python fix-metadata.py /path/to/photos
```

### Check for duplicates
```bash
python deduplicate-photos.py /path/to/photos
```

### Resume interrupted import
```bash
# Just run the same command again
python import-photos.py --source /path/to/photos
```

## Troubleshooting

### "Configuration file not found"
```bash
cp config.yaml.example config.yaml
```

### "Upload failed: 401"
Check your API key in config.yaml

### "No files found"
Check file extensions in config.yaml → filters → image_extensions

### Import is slow
Increase rate_limit in config.yaml (default: 5 uploads/second)

## Need Help?

- Read the full [README.md](README.md) for detailed documentation
- Check logs in `import.log`
- Run with `--help` for command options:
  ```bash
  python import-photos.py --help
  ```

## Example Workflows

### Import from USB Drive
```bash
# Mount drive at /mnt/usb
python import-photos.py --source /mnt/usb/DCIM
```

### Import Multiple Folders
```bash
python import-photos.py --source ~/Pictures/2023
python import-photos.py --source ~/Pictures/2024
```

### Import with Custom Config
```bash
python import-photos.py --config /etc/immich/config.yaml --source ~/Photos
```

---

Happy importing! 📸
