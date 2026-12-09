"""Non-binding property value estimate from comparable reported sales.

Method, in brief:
1. Locate the property (address -> street, Gush, statistical area).
2. Take recent full sales of the same property kind and a similar size,
   starting at the building and widening (street, Gush, statistical area, city)
   until there are enough deals.
3. Bring each deal's price per m² to the latest data month with a city price
   trend, then weight it by closeness (place, time, size, floor, building age).
4. The estimate is the weighted median price per m² times the area; the range
   is the weighted 25th-75th percentile.

The frontend can drop single deals and recompute with the returned weights.
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .address_search import address_mask, address_tokens
from .calculations import CalculationServiceError, plausible_area

KIND_TYPES = {
    "apartment": {"דירה בבית קומות", "ד. מגורים"},
    "garden": {"דירת גן"},
    "roof": {"דירת גג"},
    "house": {"קוטג' חד משפחתי", "קוטג' דו משפחתי", "בית בודד"},
}
TIERS = [
    ("building", "אותו בניין", 1.0),
    ("street", "אותו רחוב", 0.8),
    ("gush", "אותו גוש", 0.7),
    ("stat_area", "אותו אזור סטטיסטי", 0.55),
    ("city", "שאר היישוב", 0.25),
]
SCOPE_TIERS = {"street": 2, "neighborhood": 4, "auto": 5}
SIZE_TOLERANCE = {"narrow": 0.15, "normal": 0.25, "wide": 0.4}
RECENCY_HALF_LIFE = {"none": None, "normal": 2.0, "strong": 1.0}
TARGET_COMPS = 12
MIN_COMPS = 5
MAX_RETURNED = 60


class ValuationError(CalculationServiceError):
    pass


def build_valuation_response(data_store: Any, payload: Mapping[str, Any]) -> dict:
    subject = _subject(payload)
    options = _options(payload)
    frame = data_store.load_city(subject["city"])
    if frame.empty:
        raise ValuationError("אין עסקאות ביישוב שנבחר.")

    deals = _usable_deals(frame)
    if deals.empty:
        raise ValuationError("אין ביישוב עסקאות מלאות עם מחיר ושטח.")
    latest = deals["_date"].max()
    index = _price_index(deals)
    deals["_adjusted"] = deals["_ppm2"] * deals["_t"].map(lambda t: index(_years(latest)) / index(t))

    place = _locate(frame, subject)
    warnings = list(place.pop("warnings"))

    pool = deals.loc[deals["_kind"] == subject["kind"]]
    pool = pool.loc[pool["_date"] >= latest - pd.DateOffset(years=options["years"])]
    tolerance = options["size_tolerance"]
    pool = pool.loc[(pool["area"] - subject["area"]).abs() <= subject["area"] * tolerance]
    if subject["rooms"] is not None:
        rooms = pool["rooms"]
        pool = pool.loc[rooms.isna() | (rooms - subject["rooms"]).abs().le(1)]
    if options["exclude_new"]:
        age = pd.to_numeric(pool["building age"], errors="coerce")
        pool = pool.loc[~age.between(-5, 2)]
    if options["exclude_ground"]:
        pool = pool.loc[~pd.to_numeric(pool["floor"], errors="coerce").eq(0)]

    tier = _tier(pool, place)
    pool = pool.assign(_tier=tier).loc[tier.notna()]
    allowed = SCOPE_TIERS[options["scope"]]
    chosen = pd.DataFrame()
    used_tiers = 0
    for level in range(allowed):
        # The whole city is a last resort: it would swamp a few nearby deals.
        if level == 4 and len(chosen) >= MIN_COMPS:
            break
        candidate = pool.loc[pool["_tier"] <= level]
        chosen, used_tiers = candidate, level + 1
        if len(candidate) >= TARGET_COMPS:
            break
    if len(chosen) < MIN_COMPS:
        raise ValuationError(
            f"נמצאו רק {len(chosen)} עסקאות דומות. אפשר להרחיב את התקופה, את טווח הגודל או את אזור ההשוואה."
        )

    chosen = chosen.copy()
    chosen["_weight"] = _weights(chosen, subject, options, latest)
    chosen["_outlier"] = _outliers(chosen["_adjusted"])
    chosen = chosen.sort_values("_weight", ascending=False)

    kept = chosen.loc[~chosen["_outlier"]]
    estimate = _estimate(kept["_adjusted"], kept["_weight"], subject["area"])
    tiers_used = sorted(set(chosen["_tier"].astype(int)))
    if tiers_used and tiers_used[-1] >= 4:
        warnings.append("חלק מהעסקאות מאזורים אחרים ביישוב, ולכן ההערכה פחות מדויקת.")

    trend_years = min(options["years"], 5)
    trend = index(_years(latest)) / index(_years(latest) - trend_years) - 1

    return {
        "subject": {**subject, **place},
        "options": options,
        "data_through": latest.strftime("%Y-%m-%d"),
        "city_trend": {"years": trend_years, "change": round(float(trend), 4)},
        "estimate": estimate,
        "confidence": _confidence(kept, estimate),
        "tiers": [{"level": i, "label": TIERS[i][1], "count": int((chosen["_tier"] == i).sum())} for i in tiers_used],
        "comparables": [_comp_row(row) for _, row in chosen.head(MAX_RETURNED).iterrows()],
        "comparables_total": int(len(chosen)),
        "warnings": warnings,
    }


def build_address_options(data_store: Any, payload: Mapping[str, Any]) -> dict:
    """Common apartment profiles sold at an address, to prefill the valuation form."""
    city = str(payload.get("city") or "").strip()
    address = str(payload.get("address") or "").strip()[:160]
    if not city or len(address) < 2:
        raise ValuationError("יש לבחור יישוב ולהזין כתובת.")
    frame = data_store.load_city(city)
    rows = frame.loc[address_mask(frame["FULLADRESS"], address)]
    if rows.empty:
        return {"building": None, "options": [], "deals": 0}
    building = _mode(rows["FULLADRESS"])
    rows = rows.loc[rows["FULLADRESS"].astype(object).eq(building)].copy()
    rows["area"] = pd.to_numeric(rows["area"], errors="coerce")
    rows["rooms"] = pd.to_numeric(rows["rooms"], errors="coerce").where(lambda r: r.between(0.5, 19))
    rows = rows.loc[plausible_area(rows["area"], rows["rooms"])]
    # A sale split between buyers appears as several rows of one property on one date.
    rows = rows.drop_duplicates(subset=["date", "area", "rooms", "floor"])
    kinds = {value: kind for kind, values in KIND_TYPES.items() for value in values}
    rows["_kind"] = rows["apt type"].astype(object).map(kinds)

    clusters: list[list[int]] = []
    for _, group in rows.groupby(rows["rooms"].fillna(0)):
        current: list[int] = []
        start = None
        for index, area in group["area"].sort_values().items():
            if start is None or area > start * 1.08:
                if current:
                    clusters.append(current)
                current, start = [], area
            current.append(index)
        if current:
            clusters.append(current)

    options = []
    for members in clusters:
        group = rows.loc[members]
        floors = pd.to_numeric(group["floor"], errors="coerce").dropna()
        rooms = group["rooms"].dropna()
        options.append({
            "area": float(round(group["area"].median())),
            "rooms": float(rooms.median()) if not rooms.empty else None,
            "kind": _mode(group["_kind"]) or "apartment",
            "floor_min": float(floors.min()) if not floors.empty else None,
            "floor_max": float(floors.max()) if not floors.empty else None,
            "deals": int(len(group)),
            "last_date": pd.to_datetime(group["date"], errors="coerce").max().strftime("%Y-%m-%d"),
        })
    options.sort(key=lambda option: option["last_date"], reverse=True)
    options.sort(key=lambda option: option["deals"], reverse=True)
    return {"building": building, "options": options[:4], "deals": int(len(rows))}


def _subject(payload: Mapping[str, Any]) -> dict:
    city = str(payload.get("city") or "").strip()
    if not city:
        raise ValuationError("יש לבחור יישוב.")
    area = _num(payload.get("area"))
    if area is None or not 15 <= area <= 1000:
        raise ValuationError("יש להזין שטח בין 15 ל־1,000 מ״ר.")
    kind = str(payload.get("kind") or "apartment")
    if kind not in KIND_TYPES:
        raise ValuationError("סוג הנכס אינו מוכר.")
    rooms = _num(payload.get("rooms"))
    floor = _num(payload.get("floor"))
    build_year = _num(payload.get("build_year"))
    return {
        "city": city,
        "address": str(payload.get("address") or "").strip()[:160],
        "area": area,
        "rooms": rooms if rooms and 0 < rooms < 20 else None,
        "floor": floor if floor is not None and -5 <= floor <= 200 else None,
        "build_year": build_year if build_year and 1900 <= build_year <= 2035 else None,
        "kind": kind,
    }


def _options(payload: Mapping[str, Any]) -> dict:
    raw = payload.get("options") if isinstance(payload.get("options"), Mapping) else {}
    years = int(_num(raw.get("years")) or 3)
    return {
        "years": years if years in (2, 3, 5) else 3,
        "size": raw.get("size") if raw.get("size") in SIZE_TOLERANCE else "normal",
        "size_tolerance": SIZE_TOLERANCE.get(raw.get("size"), SIZE_TOLERANCE["normal"]),
        "scope": raw.get("scope") if raw.get("scope") in SCOPE_TIERS else "auto",
        "recency": raw.get("recency") if raw.get("recency") in RECENCY_HALF_LIFE else "normal",
        "exclude_new": bool(raw.get("exclude_new")),
        "exclude_ground": bool(raw.get("exclude_ground")),
    }


def _usable_deals(frame: pd.DataFrame) -> pd.DataFrame:
    deals = frame.copy()
    deals["_date"] = pd.to_datetime(deals["date"], errors="coerce")
    deals["area"] = pd.to_numeric(deals["area"], errors="coerce")
    deals["rooms"] = pd.to_numeric(deals["rooms"], errors="coerce").where(lambda r: r.between(0.5, 19))
    price = pd.to_numeric(deals["price_millions"], errors="coerce")
    portion = pd.to_numeric(deals.get("sale_portion", pd.Series(1.0, index=deals.index)), errors="coerce").fillna(1.0)
    keep = deals["_date"].notna() & price.gt(0.1) & portion.ge(0.99) & plausible_area(deals["area"], deals["rooms"])
    deals = deals.loc[keep].copy()
    deals["_ppm2"] = pd.to_numeric(deals["price_millions"], errors="coerce") * 1_000_000 / deals["area"]
    deals = deals.loc[deals["_ppm2"].between(2_000, 250_000)]
    kinds = {value: kind for kind, values in KIND_TYPES.items() for value in values}
    deals["_kind"] = deals["apt type"].astype(object).map(kinds)
    deals["_t"] = deals["_date"].map(_years)
    return deals


def _years(date: pd.Timestamp) -> float:
    return date.year + (date.dayofyear - 0.5) / 366.0


def _price_index(deals: pd.DataFrame):
    """City median price per m² by half-year, smoothed, as a function of time."""
    recent = deals.loc[deals["_date"] >= deals["_date"].max() - pd.DateOffset(years=12)]
    half = (recent["_t"] * 2).apply(math.floor) / 2
    grouped = recent.groupby(half)["_ppm2"].agg(["median", "size"])
    grouped = grouped.loc[grouped["size"] >= 20]
    if len(grouped) < 2:
        return lambda t: 1.0
    smooth = grouped["median"].rolling(3, center=True, min_periods=1).median()
    xs = (smooth.index.to_numpy(dtype=float) + 0.25)
    ys = smooth.to_numpy(dtype=float)

    def index(t: float) -> float:
        return float(np.interp(t, xs, ys))

    return index


def _locate(frame: pd.DataFrame, subject: dict) -> dict:
    result = {"street": None, "gush": None, "stat_area": None, "matched": "none", "warnings": []}
    address = subject["address"]
    if not address:
        result["warnings"].append("לא הוזנה כתובת, ולכן ההשוואה היא לכל היישוב.")
        return result
    rows = frame.loc[address_mask(frame["FULLADRESS"], address)]
    if rows.empty and "verified_FULLADRESS" in frame:
        rows = frame.loc[address_mask(frame["verified_FULLADRESS"], address)]
    if not rows.empty:
        result["matched"] = "building"
        result["building"] = _mode(rows["FULLADRESS"])
    else:
        street_query = " ".join(token for token in address_tokens(address) if not re.fullmatch(r"\d+[א-ת]?", token))
        rows = frame.loc[address_mask(frame["street"], street_query)] if street_query else rows
        if rows.empty:
            result["warnings"].append("הכתובת לא נמצאה בעסקאות היישוב, ולכן ההשוואה היא לכל היישוב.")
            return result
        result["matched"] = "street"
        result["warnings"].append("הבניין לא נמצא בעסקאות, ולכן ההשוואה מתחילה ברחוב.")
    result["street"] = _mode(rows["street"])
    gush = _mode(pd.to_numeric(rows["Gush"], errors="coerce").dropna().astype(int))
    result["gush"] = int(gush) if gush is not None else None
    if "stat_area" in rows:
        stat = _mode(pd.to_numeric(rows["stat_area"], errors="coerce").dropna().astype(int))
        result["stat_area"] = int(stat) if stat is not None else None
    return result


def _tier(pool: pd.DataFrame, place: dict) -> pd.Series:
    tier = pd.Series(4.0, index=pool.index)
    if place.get("stat_area") is not None and "stat_area" in pool:
        tier = tier.mask(pd.to_numeric(pool["stat_area"], errors="coerce").eq(place["stat_area"]), 3)
    if place.get("gush") is not None:
        tier = tier.mask(pd.to_numeric(pool["Gush"], errors="coerce").eq(place["gush"]), 2)
    if place.get("street"):
        tier = tier.mask(pool["street"].astype(object).eq(place["street"]), 1)
    if place.get("building"):
        tier = tier.mask(pool["FULLADRESS"].astype(object).eq(place["building"]), 0)
    return tier


def _weights(comps: pd.DataFrame, subject: dict, options: dict, latest: pd.Timestamp) -> pd.Series:
    weight = comps["_tier"].astype(int).map(lambda level: TIERS[level][2]).astype(float)
    half_life = RECENCY_HALF_LIFE[options["recency"]]
    if half_life:
        age_years = (latest - comps["_date"]).dt.days / 365.25
        weight *= 0.5 ** (age_years / half_life)
    size_gap = (comps["area"] - subject["area"]).abs() / (subject["area"] * options["size_tolerance"])
    weight *= 1 - 0.5 * size_gap.clip(0, 1)
    if subject["floor"] is not None:
        floor = pd.to_numeric(comps["floor"], errors="coerce")
        weight *= (1 - 0.06 * (floor - subject["floor"]).abs().clip(0, 5)).fillna(0.85)
    if subject["build_year"] is not None:
        built = pd.to_numeric(comps["build_year"], errors="coerce")
        weight *= (1 - 0.02 * (built - subject["build_year"]).abs().clip(0, 25)).fillna(0.85)
    return weight.clip(lower=0.01)


def _outliers(values: pd.Series) -> pd.Series:
    if len(values) < 6:
        return pd.Series(False, index=values.index)
    q1, q3 = values.quantile(0.25), values.quantile(0.75)
    spread = q3 - q1
    return ~values.between(q1 - 1.5 * spread, q3 + 1.5 * spread)


def weighted_quantile(values: pd.Series, weights: pd.Series, q: float) -> float:
    order = np.argsort(values.to_numpy())
    v = values.to_numpy()[order]
    w = weights.to_numpy()[order]
    cumulative = np.cumsum(w) - 0.5 * w
    return float(np.interp(q * w.sum(), cumulative, v))


def _estimate(values: pd.Series, weights: pd.Series, area: float) -> dict:
    mid = weighted_quantile(values, weights, 0.5)
    low = weighted_quantile(values, weights, 0.25)
    high = weighted_quantile(values, weights, 0.75)
    return {
        "price_per_m2": round(mid),
        "value": _round_price(mid * area),
        "low": _round_price(low * area),
        "high": _round_price(high * area),
        "count": int(len(values)),
    }


def _confidence(kept: pd.DataFrame, estimate: dict) -> dict:
    weights = kept["_weight"]
    effective = float(weights.sum() ** 2 / (weights ** 2).sum()) if len(weights) else 0
    spread = (estimate["high"] - estimate["low"]) / estimate["value"] if estimate["value"] else 1
    near = int((kept["_tier"] <= 2).sum())
    if effective >= 8 and spread <= 0.2 and near >= 5:
        level, label = "high", "גבוהה"
    elif effective >= 4 and spread <= 0.35 and near >= 3:
        level, label = "medium", "בינונית"
    else:
        level, label = "low", "נמוכה"
    return {"level": level, "label": label, "effective_deals": round(effective, 1), "spread": round(spread, 3), "near_deals": near}


def _comp_row(row: pd.Series) -> dict:
    return {
        "id": str(row.get("source_id") or row.name),
        "date": row["_date"].strftime("%Y-%m-%d"),
        "address": _text(row.get("FULLADRESS")) or _text(row.get("street")),
        "gush": _text(row.get("GUSH")),
        "area": _num(row.get("area")),
        "rooms": _num(row.get("rooms")),
        "floor": _num(row.get("floor")),
        "build_year": _num(row.get("build_year")),
        "price": _round_price(float(row["price_millions"]) * 1_000_000),
        "price_per_m2": round(float(row["_ppm2"])),
        "adjusted_per_m2": round(float(row["_adjusted"])),
        "tier": int(row["_tier"]),
        "tier_label": TIERS[int(row["_tier"])][1],
        "weight": round(float(row["_weight"]), 4),
        "outlier": bool(row["_outlier"]),
    }


def _round_price(value: float) -> int:
    return int(round(value / 10_000) * 10_000)


def _mode(values: pd.Series):
    values = values.dropna()
    return None if values.empty else values.astype(object).value_counts().index[0]


def _num(value: Any):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) or math.isinf(number) else number


def _text(value: Any) -> str:
    return "" if value is None or (not isinstance(value, str) and pd.isna(value)) else str(value).strip()
