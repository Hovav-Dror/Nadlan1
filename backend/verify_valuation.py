"""Smoke checks for the non-binding valuation: python -m backend.verify_valuation"""
from pathlib import Path

import pandas as pd

from .config import Config
from .services.data_store import DataStore
from .services.valuation import ValuationError, build_address_options, build_valuation_response, weighted_quantile


def main():
    assert weighted_quantile(pd.Series([1.0, 2.0, 3.0]), pd.Series([1.0, 1.0, 1.0]), 0.5) == 2.0
    assert weighted_quantile(pd.Series([1.0, 10.0]), pd.Series([9.0, 1.0]), 0.5) < 2.0
    store = DataStore(Path(Config.PROJECT_ROOT) / "data_over_national")
    result = build_valuation_response(store, {"city": "ashdod", "address": "מאיר בעל הנס 24", "area": 97, "rooms": 3})
    estimate = result["estimate"]
    assert result["subject"]["matched"] == "building", result["subject"]
    assert estimate["low"] <= estimate["value"] <= estimate["high"], estimate
    assert 1_000_000 < estimate["value"] < 4_000_000, estimate
    assert all(row["tier"] <= 4 for row in result["comparables"])
    try:
        build_valuation_response(store, {"city": "ashdod", "area": 5})
        raise AssertionError("tiny area should be rejected")
    except ValuationError:
        pass
    options = build_address_options(store, {"city": "tel_aviv_yafo", "address": "בזל 11"})
    assert options["options"] and options["options"][0]["area"] == 68, options
    small = build_valuation_response(store, {"city": "tel_aviv_yafo", "address": "בזל 11", "area": 46, "rooms": 2.5})
    assert all(tier["level"] < 4 for tier in small["tiers"]), small["tiers"]
    assert build_address_options(store, {"city": "ashdod", "address": "אין כזה 3"})["options"] == []
    print("Valuation checks passed:", estimate, result["confidence"]["label"])


if __name__ == "__main__":
    main()
