"""Run python -m backend.verify_valuation. Add --backtest for two dated samples."""
import sys
from pathlib import Path
from statistics import median
from types import SimpleNamespace

import pandas as pd

from .config import Config
from .services.data_store import DataStore
from .services.valuation import (
    ValuationError,
    build_address_options,
    build_valuation_response,
    weighted_quantile,
)


def check_selection():
    # A known market with 70 identical sales. Two further records are partial
    # and one lacks a share. None of those three is a full sale.
    class Store:
        def load_city(self, city):
            return pd.DataFrame({
                "city": city, "date": "2025-01-01", "FULLADRESS": "הגפן 8", "street": "הגפן",
                "Gush": 123, "area": 80, "rooms": 3, "floor": 1, "build_year": 2000,
                "apt type": "דירה בבית קומות", "price_millions": 2,
                "sale_portion": [1] * 70 + [0.5, 0.99, None],
                "source_id": [str(i) for i in range(73)],
            })

    store = Store()
    request = {"city": "דוגמה", "area": 80, "address": "הגפן 8"}
    original = build_valuation_response(store, request)
    assert original["estimate"]["count"] == 70, original["estimate"]
    assert original["estimate"]["value"] == 2_000_000
    first = original["comparables"][0]["id"]
    edited = build_valuation_response(store, {**request, "toggle_ids": [first]})
    assert edited["estimate"]["count"] == 69
    assert original['asking'] is None
    wanted = build_valuation_response(store, {**request, "asking_price": "2000000"})["asking"]
    assert wanted["sqm"] == 25000 and wanted["percentile"] == 100 and wanted["distribution"] == [0,0,70,0,0]
    wanted = build_valuation_response(store, {**request, "asking_price": 1600000, "toggle_ids":[first]})["asking"]
    assert wanted["percentile"] == 0 and wanted["nearby"][0]["count"] == sum(wanted["distribution"]) == 69
    for value in (-1, True, "NaN", 1.3):
        try:
            build_valuation_response(store, {**request, "asking_price": value})
        except ValuationError:
            continue
        raise AssertionError(value)
    assert sum(t["count"] for t in edited["tiers"]) == 69
    assert not edited["comparables"][0]["included"]
    # Only the normalized amounts satisfy the lower price and per-m² gates
    # for the smallest share. Invalid shares cannot contribute to the estimate.
    frame = store.load_city('דוגמה').iloc[:11].copy()
    frame["sale_portion"] = [1, 1, .25, .25, .5, .5, .02, None, 0, -1, 1.1]
    frame["price_millions"] = [4., 4., 1., 1., 2., 2., .08, 4., 4., 4., 4.]
    raw = frame.copy()
    market = SimpleNamespace(load_city=lambda _: frame)
    for options in [{}, {"include_partial": False}, {"include_partial": "false"}]:
        try:
            build_valuation_response(market, {**request, "options": options})
        except ValuationError:
            continue
        raise AssertionError("Partial sales must require explicit opt-in")
    enabled = {**request, "options": {"include_partial": True}}
    mixed = build_valuation_response(market, enabled)
    assert mixed["estimate"]["value"] == 4_000_000 and mixed["estimate"]["price_per_m2"] == 50_000
    assert mixed["estimate"]["count"] == 7 and mixed["partial_count"] == 5
    quarter = next(row for row in mixed["comparables"] if row["sale_portion"] == .25)
    assert quarter["price_ils"] == 1_000_000 and quarter["price"] == quarter["full_price_ils"] == 4_000_000
    revised = build_valuation_response(market, {**enabled, "toggle_ids": [quarter["id"]]})
    assert revised["estimate"]["count"] == 6 and revised["partial_count"] == 4
    pd.testing.assert_frame_equal(frame, raw)
    for query in ["הגפן", "גפן 80", "הג 8", "8", "רחוב לא קיים 8"]:
        invalid = {**request, "address": query}
        assert not build_address_options(store, invalid)["options"]
        try:
            build_valuation_response(store, invalid)
        except ValuationError:
            continue
        raise AssertionError(f"Unresolved address accepted: {query}")

    class SimilarStreets(Store):
        def load_city(self, city):
            rows = super().load_city(city)
            rows.loc[0, "FULLADRESS"] = "ציון 13, חיפה"
            rows.loc[1, "FULLADRESS"] = "שיבת ציון 13, חיפה"
            rows.loc[2, "FULLADRESS"] = "ציוני ציון 13, חיפה"
            return rows

    for address in ("ציון 13", "ציון 13, חיפה"):
        result = build_address_options(SimilarStreets(), {"city": "חיפה", "address": address})
        assert result["building"] == "ציון 13, חיפה", result


def backtest(store: DataStore) -> None:
    """Ten complete sales per city per sample, evaluated against pre-2026 sales only."""
    cities = ("ashdod", "netanya", "rishon_lezion", "beer_sheva", "petah_tikva",
              "holon", "haifa", "ramat_gan", "jerusalem", "tel_aviv_yafo")
    samples = {121226: [], 201226: []}
    seen = set()
    for city in cities:
        data = store.load_city(city)
        dates = pd.to_datetime(data.date)
        train = data.loc[dates < "2026-01-01"]
        market = SimpleNamespace(load_city=lambda _, frame=train: frame)
        test = data.loc[dates.ge("2026-01-01") & dates.lt("2026-07-01") & data.sale_portion.eq(1)
                        & data["apt type"].isin(["דירה בבית קומות", "ד. מגורים"]) & data.deal_amount.gt(0)
                        & data.area.between(30, 200) & data.rooms.between(1, 7) & data.FULLADRESS.notna()]
        for seed, sample in samples.items():
            for sale in test.sample(10, random_state=seed).to_dict("records"):
                key = (city, sale["source_id"])
                assert key not in seen, key
                seen.add(key)
                request = {"city": city, "address": sale["FULLADRESS"], "area": sale["area"], "rooms": sale["rooms"]}
                try:
                    data_out = build_valuation_response(market, request)
                except ValuationError:
                    continue
                assert data_out["data_through"] < "2026-01-01"
                estimate = data_out["estimate"]
                actual = sale["deal_amount"]
                simple = round(median(row["price_per_m2"] for row in data_out["comparables"]) * sale["area"])
                sample.append((abs(estimate["value"] - actual) / actual, abs(simple - actual) / actual,
                               estimate["low"] <= actual <= estimate["high"]))
    for seed, results in samples.items():
        errors, simple_errors, inside = zip(*results)
        print(f"{seed} · {len(results)}/100 · שגיאה חציונית {median(errors):.2%} · "
              f"חישוב פשוט {median(simple_errors):.2%} · בין הרבעונים {sum(inside)} · "
              f"שגיאה מעל 20% {sum(error > .20 for error in errors)}")


def main():
    check_selection()
    assert weighted_quantile(pd.Series([1.0, 2.0, 3.0]), pd.Series([1.0, 1.0, 1.0]), 0.5) == 2.0
    assert weighted_quantile(pd.Series([1.0, 10.0]), pd.Series([9.0, 1.0]), 0.5) < 2.0
    store = DataStore(Path(Config.PROJECT_ROOT) / "data_over_national")
    result = build_valuation_response(store, {"city": "ashdod", "address": "מאיר בעל הנס 24", "area": 97, "rooms": 3})
    estimate = result["estimate"]
    assert result["subject"]["matched"] == "building", result["subject"]
    assert estimate["low"] <= estimate["value"] <= estimate["high"], estimate
    assert 1_000_000 < estimate["value"] < 4_000_000, estimate
    assert all(row["tier"] < 4 for row in result["comparables"])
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
    print("Valuation checks passed:", estimate)
    if "--backtest" in sys.argv:
        backtest(store)


if __name__ == "__main__":
    main()
