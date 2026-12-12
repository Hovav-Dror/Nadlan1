"""Regression checks for analysis population, missing-value filters and summaries."""
import json
import unittest

import pandas as pd

from backend.services.analysis_deals import build_analysis_deals_response
import numpy as np

from backend.services.analysis_insights import (build_adjusted_index, build_analysis_insights, build_repeat_sales_index,
                                                build_segment_breakdown)
from backend.services.calculations import apply_common_filters, price_used


class Store:
    def __init__(self, frame):
        self.frame = frame

    def load_cities(self, cities, exclude_columns=()):
        return self.frame.copy()


def transactions():
    return pd.DataFrame({
        "city": ["test"] * 6, "street": ["one"] * 6, "Gush": [1] * 6,
        "date": pd.to_datetime(["2020-01-01"] * 4 + ["2022-01-01", "2022-03-01"]),
        "deal year": [2020] * 4 + [2022] * 2,
        "price_millions": [1, 2, 3, 4, 5, 6], "area": [50] * 6,
        "rooms": [2, 999, None, 4, 2, 3], "floor": [1, 999, None, 4, 2, 3],
        "build_floors": [4, 999, None, 6, 7, 8],
        "build_year": [2000, 0, None, 2001, 2002, 2003],
        "building age": [20, 999, None, 19, 18, 17],
    })


class AnalysisInsightsTests(unittest.TestCase):
    def test_unknowns_are_never_room_denominators(self):
        frame = transactions()
        result = price_used(frame, "Price / Room")
        self.assertEqual(result.iloc[0], 0.5)
        self.assertTrue(result.iloc[1:3].isna().all())
        self.assertIsNone(price_used(frame.iloc[1], "Price / Room"))
        for denominator in [0, -1, float("inf"), None]:
            row = {"price_millions": 2, "area": denominator, "rooms": denominator}
            for metric in ["Price / m²", "Price / Room"]:
                self.assertIsNone(price_used(row, metric))
                self.assertTrue(pd.isna(price_used(pd.DataFrame([row]), metric).iloc[0]))

    def test_unknown_toggles_work_without_ranges(self):
        frame = transactions()
        self.assertEqual(len(apply_common_filters(frame, {})), 6)
        for field in ["rooms", "floor", "building_floors", "built_year", "building_age"]:
            with self.subTest(field=field):
                filtered = apply_common_filters(frame, {"include_unknown": {field: False}})
                self.assertEqual(filtered.index.tolist(), [0, 3, 4, 5])
        self.assertEqual(apply_common_filters(frame, {"rooms": [999], "include_unknown": {"rooms": False}}).shape[0], 0)

    def test_style_and_sample_do_not_change_statistics_or_membership(self):
        store = Store(transactions())
        payload = {"city": "test", "remove_price_outliers": False, "limit": 100}
        base = build_analysis_deals_response(store, payload)
        for field in ["rooms", "floor", "build_floors", "price_millions"]:
            response = build_analysis_deals_response(store, {**payload, "facet_var": field})
            self.assertEqual(response["summary"], base["summary"])
            self.assertEqual(response["counts"], base["counts"])
            self.assertEqual(response["insights"], base["insights"])
            self.assertEqual([p["id"] for p in response["points"]], [p["id"] for p in base["points"]])
            if field == "floor":
                self.assertEqual([p["facet"] for p in response["points"]].count(None), 2)
        for seed in [1, 11]:
            response = build_analysis_deals_response(store, {**payload, "limit": 2, "sample_seed": seed})
            self.assertEqual(len(response["points"]), 2)
            self.assertEqual(response["insights"], base["insights"])

    def test_known_quantiles_missing_years_and_volume_population(self):
        response = build_analysis_deals_response(Store(transactions()), {"city": "test", "remove_price_outliers": False})
        insights = response["insights"]
        self.assertEqual(insights["median"], 3.5)
        self.assertEqual(insights["p25"], 2.25)
        self.assertEqual(insights["p75"], 4.75)
        annual = insights["annual"]
        self.assertEqual([row["year"] for row in annual], [2020, 2021, 2022])
        self.assertEqual(annual[0]["median"], 2.5)
        self.assertEqual(annual[0]["p25"], 1.75)
        self.assertEqual(annual[0]["p75"], 3.25)
        self.assertEqual(annual[1]["deals"], 0)
        self.assertIsNone(annual[1]["median"])
        per_room = build_analysis_deals_response(Store(transactions()), {"city": "test", "remove_price_outliers": False, "price_type": "Price / Room"})
        self.assertEqual(per_room["insights"]["matching_deals"], 6)
        self.assertEqual(per_room["insights"]["valid_price_deals"], 4)
        self.assertEqual(per_room["insights"]["missing_price_deals"], 2)
        self.assertEqual(sum(row["deals"] for row in per_room["insights"]["annual"]), 6)

    def test_empty_constant_invalid_and_large_selections(self):
        for values in [[], [3] * 12, [None, float("inf"), -float("inf")], [0, 1, 2, 1000000], list(range(10000))]:
            frame = pd.DataFrame({"PriceUsed": values, "deal year": [2024] * len(values)})
            insights = build_analysis_insights(frame)
            self.assertEqual(sum(row["count"] for row in insights["distribution"]), insights["valid_price_deals"])
            self.assertLessEqual(len(insights["distribution"]), 30)
            json.dumps(insights, allow_nan=False)
        frame = pd.DataFrame({"PriceUsed": [1, 2, 3, 4], "deal year": [None, float("inf"), 2020.5, 999999]})
        insights = build_analysis_insights(frame)
        self.assertEqual(insights["annual"], [])
        self.assertEqual(insights["undated_deals"], 4)
        self.assertEqual(insights["valid_price_deals"], 4)

    def test_all_missing_ratios_still_have_activity(self):
        frame = transactions()
        frame["rooms"] = 999
        response = build_analysis_deals_response(Store(frame), {"city": "test", "price_type": "Price / Room", "remove_price_outliers": False})
        self.assertEqual(response["points"], [])
        self.assertEqual(response["insights"]["matching_deals"], 6)
        self.assertEqual(sum(row["deals"] for row in response["insights"]["annual"]), 6)
        self.assertNotIn("No matching transactions were found.", response["warnings"])

    def test_999_is_retained_for_non_sentinel_fields(self):
        frame = transactions()
        frame["area"] = 999
        response = build_analysis_deals_response(Store(frame), {"city": "test", "facet_var": "area", "remove_price_outliers": False})
        self.assertEqual(response["summary"]["deals"], 6)
        self.assertEqual({row["facet"] for row in response["points"]}, {"999"})

    def test_adjusted_index_removes_mix_shift(self):
        # Prices rise exactly 10% a year per apartment, but later years sell far more
        # large new apartments. The raw median overstates growth; the index must not.
        rng = np.random.default_rng(7)
        rows = []
        for offset, year in enumerate([2020, 2021, 2022]):
            for i in range(200):
                large = rng.random() < (0.1 + 0.4 * offset)
                area = 120.0 if large else 60.0
                age = 1 if large else 40
                rooms = 5 if large else 2
                premium = 1.3 if large else 1.0
                noise = float(np.exp(rng.normal(0, 0.02)))
                rows.append({"deal year": year, "area": area, "rooms": rooms, "floor": 2, "building age": age,
                             "apt type": "flat", "price_millions": 0.02 * area * premium * 1.1 ** offset * noise})
        rows.append({"deal year": 2022, "area": 60.0, "rooms": 2, "floor": 2, "building age": 40,
                     "apt type": "flat", "price_millions": 500.0})  # whole-building misrecord
        index = build_adjusted_index(pd.DataFrame(rows))
        by_year = {row["year"]: row for row in index["years"]}
        self.assertEqual(index["base_year"], 2020)
        self.assertEqual(by_year[2020]["adjusted"], 100.0)
        self.assertAlmostEqual(by_year[2022]["adjusted"], 121.0, delta=1.5)
        self.assertGreater(by_year[2022]["raw"], 130)
        self.assertLess(by_year[2022]["adjusted_low"], 121.0)
        self.assertGreater(by_year[2022]["adjusted_high"], 121.0)
        self.assertGreaterEqual(index["excluded_outliers"], 1)
        json.dumps(index, allow_nan=False)

    def test_adjusted_index_requires_enough_years_and_deals(self):
        frame = pd.DataFrame({"deal year": [2020] * 40, "area": [80.0] * 40, "price_millions": [2.0] * 40})
        self.assertEqual(build_adjusted_index(frame)["reason"], "insufficient")
        frame = pd.DataFrame({"deal year": [2020, 2021] * 3, "area": [80.0] * 6, "price_millions": [2.0] * 6})
        self.assertEqual(build_adjusted_index(frame)["years"], [])
        self.assertEqual(build_adjusted_index(pd.DataFrame({"PriceUsed": []}))["reason"], "insufficient")

    def test_segment_premium_uses_same_year_median(self):
        # Large apartments sell only in the expensive year. Pooled medians would call
        # them a big premium; within-year comparison shows the true 20%.
        rows = [{"deal year": 2020, "rooms": 3, "price_per_m2": 1.0} for _ in range(20)]
        rows += [{"deal year": 2024, "rooms": 3, "price_per_m2": 2.0} for _ in range(20)]
        rows += [{"deal year": 2024, "rooms": 5, "price_per_m2": 2.4} for _ in range(20)]
        rows += [{"deal year": 2024, "rooms": 999, "price_per_m2": 2.0} for _ in range(3)]
        segments = build_segment_breakdown(pd.DataFrame(rows))
        rooms = {row["label"]: row for row in segments["dimensions"]["rooms"]}
        self.assertEqual(rooms["5–5.5"]["deals"], 20)
        self.assertEqual(rooms["לא ידוע"]["deals"], 3, "Sentinel rooms stay in the unknown band")
        self.assertTrue(rooms["לא ידוע"]["low_sample"])
        self.assertIsNone(rooms["לא ידוע"]["premium_pct"])
        self.assertAlmostEqual(rooms["5–5.5"]["premium_pct"] - rooms["3–3.5"]["premium_pct"], 20.0, delta=1)
        self.assertEqual(sum(row["deals"] for row in segments["dimensions"]["type"]), len(rows))


    def test_repeat_sales_index_recovers_growth(self):
        # Every apartment gains exactly 10% a year, with noise. Pairs are cheap units
        # early and expensive ones late, which a raw median would misread.
        rng = np.random.default_rng(3)
        rows = []
        for unit in range(400):
            base = rng.uniform(0.8, 3.0)
            years = sorted(rng.choice(np.arange(2010, 2021), size=rng.integers(2, 4), replace=False))
            for year in years:
                rows.append({"GUSH": f"100-{unit}-1", "date": pd.Timestamp(f"{year}-06-01"), "sale_portion": 1.0,
                             "price_millions": base * 1.1 ** (year - 2010) * rng.lognormal(0, 0.03),
                             "area": 80.0, "rooms": 3.0, "build_year": 1990.0})
        # A key with many sales and a pair whose area changed must not enter the model.
        rows += [{"GUSH": "200-1-1", "date": pd.Timestamp(f"{y}-01-01"), "sale_portion": 1.0, "price_millions": 9.0,
                  "area": 80.0, "rooms": 3.0, "build_year": 1990.0} for y in range(2010, 2018)]
        rows += [{"GUSH": "300-1-1", "date": pd.Timestamp("2011-01-01"), "sale_portion": 1.0, "price_millions": 1.0, "area": 60.0},
                 {"GUSH": "300-1-1", "date": pd.Timestamp("2015-01-01"), "sale_portion": 1.0, "price_millions": 5.0, "area": 160.0}]
        index = build_repeat_sales_index(pd.DataFrame(rows))
        self.assertEqual(index["base_year"], 2010)
        by_year = {row["year"]: row["index"] for row in index["years"]}
        self.assertAlmostEqual(by_year[2020], 100 * 1.1 ** 10, delta=4)
        self.assertAlmostEqual(by_year[2015], 100 * 1.1 ** 5, delta=3)
        self.assertEqual(index["busy_units"], 1)
        self.assertEqual(index["attribute_mismatch"], 1)
        # Padding one identifier and adding a malformed one must not erase valid resales.
        rows[4]["GUSH"] = "00" + rows[4]["GUSH"]
        mixed = build_repeat_sales_index(pd.DataFrame([*rows, {**rows[4], "GUSH": "1-2-3-4"}]))
        self.assertEqual(mixed["years"], index["years"])

    def test_repeat_sales_index_needs_pairs(self):
        frame = pd.DataFrame({"GUSH": ["1-1-1", "1-1-2"], "date": pd.to_datetime(["2020-01-01", "2021-01-01"]),
                              "price_millions": [1.0, 2.0], "sale_portion": [1.0, 1.0]})
        self.assertEqual(build_repeat_sales_index(frame)["reason"], "insufficient")
        self.assertEqual(build_repeat_sales_index(pd.DataFrame({"PriceUsed": []}))["reason"], "insufficient")


if __name__ == "__main__":
    unittest.main()
