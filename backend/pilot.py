"""Run the isolated OVER pilot: python -m backend.pilot --port 5051 [--data-dir data_over_national]."""
import argparse
import os
from pathlib import Path
from typing import Optional

from .app import create_app
from .config import Config


class PilotConfig(Config):
    DATA_DIR = Config.PROJECT_ROOT / os.environ.get('NADLAN2_PILOT_DATA_DIR', 'data_over_linked')
    LEGACY_DATA_DIR: Optional[Path] = Config.PROJECT_ROOT / 'data'
    APP_NAME = 'ניתוח נדל״ן — פיילוט גרסאות לעם'
    APP_VERSION = '0.3.0-over-pilot'
    CITY_CACHE_MAX_ITEMS = 4


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=5051)
    parser.add_argument('--data-dir', help='a built snapshot under the project, e.g. data_over_national')
    args = parser.parse_args()
    if args.data_dir:
        PilotConfig.DATA_DIR = (Config.PROJECT_ROOT / args.data_dir).resolve()
        # The national build already carries the legacy addresses it could match.
        PilotConfig.LEGACY_DATA_DIR = None
    if not (PilotConfig.DATA_DIR / 'manifest.json').exists():
        parser.error('Build data_over with scripts/import_over_pilot.py, then run scripts/link_over_pilot_locations.py.')
    create_app(PilotConfig).run(host='127.0.0.1', port=args.port, threaded=True)
