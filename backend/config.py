from __future__ import annotations

import os
from pathlib import Path


class Config:
    APP_NAME = os.environ.get("NADLAN2_APP_NAME", "Real Estate Analysis")
    APP_VERSION = os.environ.get("NADLAN2_VERSION", "0.2.0")

    PROJECT_ROOT = Path(__file__).resolve().parents[1]
    DATA_DIR = Path(os.environ.get("NADLAN2_DATA_DIR", PROJECT_ROOT / "data")).resolve()
    CACHE_DIR = Path(os.environ.get("NADLAN2_CACHE_DIR", PROJECT_ROOT / ".cache")).resolve()
    # Optional older dataset for address lookups; the national data needs none.
    LEGACY_DATA_DIR = (Path(os.environ["NADLAN2_LEGACY_DATA_DIR"]).resolve()
                       if os.environ.get("NADLAN2_LEGACY_DATA_DIR") else None)
    METADATA_CACHE_TTL_SECONDS = int(os.environ.get("NADLAN2_METADATA_CACHE_TTL_SECONDS", "3600"))
    CITY_CACHE_TTL_SECONDS = int(os.environ.get("NADLAN2_CITY_CACHE_TTL_SECONDS", "900"))
    CITY_CACHE_MAX_ITEMS = int(os.environ.get("NADLAN2_CITY_CACHE_MAX_ITEMS", "3"))
    RESPONSE_CACHE_TTL_SECONDS = int(os.environ.get("NADLAN2_RESPONSE_CACHE_TTL_SECONDS", "1800"))

    APPLICATION_ROOT = os.environ.get("SCRIPT_NAME", "/")
