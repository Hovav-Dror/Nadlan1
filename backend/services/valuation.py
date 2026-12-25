"""Estimate from comparable sales, using full sales unless partial sales are requested."""
from __future__ import annotations

import math
import re
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .address_search import address_mask, address_tokens
from .calculations import CalculationServiceError, MAX_PRICE_PER_M2_ILS, plausible_area, with_sale_prices
from .price_reviews import REVIEW_COLUMNS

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
]
SCOPE_TIERS = {"street": 2, "auto": len(TIERS)}
SIZE_TOLERANCE = {"narrow": 0.15, "normal": 0.25, "wide": 0.4}
RECENCY_HALF_LIFE = {"none": None, "normal": 2.0, "strong": 1.0}
KIND_BY_TYPE = {value: kind for kind, types in KIND_TYPES.items() for value in types}
TARGET_COMPS = 12
MIN_COMPS = 5
MAX_RETURNED = 60


class ValuationError(CalculationServiceError):
    pass


ADDRESS_COLUMNS = ("FULLADRESS", "area", "rooms", "floor", "date", "apt type", "address_status")
DEAL_COLUMNS = ADDRESS_COLUMNS + ("price_millions", "street", "build_year", "building age",
                                  "source_id", "GUSH", "Gush", "stat_area",
                                  "floor_status", "floor_text")


def build_valuation_response(data_store: Any, payload: Mapping[str, Any]) -> dict:
    subject = _subject(payload)
    raw_asking = payload.get("asking_price")
    asking = _num(raw_asking)
    if raw_asking not in (None, "") and (isinstance(raw_asking, bool) or asking is None or
                                         not 1 <= asking <= 1e10 or not asking.is_integer()):
        raise ValuationError("יש להזין מחיר מבוקש חיובי בשקלים שלמים.")
    options = _options(payload)
    columns = DEAL_COLUMNS + ("sale_portion", "deal_amount", "declared_amount")
    frame = (data_store.city_columns(subject["city"], columns)
             if hasattr(data_store, "city_columns") else data_store.load_city(subject["city"]))
    if frame.empty:
        raise ValuationError("אין עסקאות ביישוב שנבחר.")

    building = _building_rows(frame, subject["address"])
    if building.empty:
        raise ValuationError("לא זוהה בניין אחד. בדקו את שם הרחוב ומספר הבית או חפשו עסקאות באזור.")
    place = {"matched": "building", "building": str(building["FULLADRESS"].iloc[0]),
             "street": _mode(building["street"]), "gush": _num(_mode(building["Gush"])),
             "stat_area": _num(_mode(building["stat_area"])) if "stat_area" in building else None}
    if "GUSH" in building:
        # Only identify a subject marker if all known building keys agree.
        keys = building.GUSH.dropna().astype(str).unique()
        place["map_keys"] = list(keys) if len(keys) <= 500 else []
    deals = _usable_deals(frame, include_partial=options["include_partial"], include_corrected=options["include_corrected"])
    del frame, building
    if deals.empty:
        raise ValuationError("אין ביישוב מכירות מתאימות עם מחיר ושטח תקינים.")
    latest = deals["_date"].max()
    pool = deals.loc[(deals["_kind"] == subject["kind"])
                     & (deals["_date"] >= latest - pd.DateOffset(years=options["years"]))
                     & ((deals["area"] - subject["area"]).abs() <= subject["area"] * options["size_tolerance"])]
    if subject["rooms"] is not None:
        rooms = pool["rooms"]
        pool = pool.loc[rooms.isna() | (rooms - subject["rooms"]).abs().le(1)]
    if options["exclude_new"]:
        age = pd.to_numeric(pool["building age"], errors="coerce")
        pool = pool.loc[~age.between(-5, 2)]
    if options["exclude_ground"]:
        pool = pool.loc[~pd.to_numeric(pool["floor"], errors="coerce").eq(0)]

    pool = pool.assign(_tier=_tier(pool, place))
    for level in range(SCOPE_TIERS[options["scope"]]):
        chosen = pool.loc[pool["_tier"] <= level]
        if len(chosen) >= TARGET_COMPS:
            break
    if len(chosen) < MIN_COMPS:
        raise ValuationError(
            f"נמצאו רק {len(chosen)} עסקאות דומות. אפשר להרחיב את התקופה, את טווח הגודל או את אזור ההשוואה."
        )

    chosen = chosen.copy()
    # Only the final comparison set needs a time adjustment.
    index = _price_index(deals)
    now = _years(latest)
    chosen["_adjusted"] = chosen["_ppm2"]
    if index is not None:
        chosen["_adjusted"] *= np.interp(now, *index) / np.interp(chosen["_t"], *index)
    chosen["_weight"] = _weights(chosen, subject, options, latest)
    chosen["_outlier"] = _outliers(chosen["_adjusted"])
    chosen = chosen.sort_values("_weight", ascending=False, kind="stable")
    ids = chosen["source_id"].astype(str)
    toggles = payload.get("toggle_ids", [])
    if (not isinstance(toggles, list) or len(toggles) > MAX_RETURNED
            or not all(isinstance(key, str) for key in toggles)
            or not set(toggles).issubset(ids.head(MAX_RETURNED))):
        raise ValuationError("בחירת העסקאות השתנתה. חשבו מחדש.")
    chosen["_included"] = ~chosen["_outlier"] ^ ids.isin(toggles)
    kept = chosen.loc[chosen["_included"]]
    if len(kept) < MIN_COMPS:
        raise ValuationError(f"נדרשות לפחות {MIN_COMPS} עסקאות להשוואה אחרי הסינון.")

    return {
        "subject": {**subject, **place},
        "asking": _asking(kept, asking, subject["area"]) if asking else None,
        "data_through": latest.strftime("%Y-%m-%d"),
        "estimate": _estimate(kept["_adjusted"], kept["_weight"], subject["area"]),
        "tiers": [{"level": int(i), "label": TIERS[int(i)][1], "count": int(n)}
                  for i, n in kept["_tier"].value_counts().sort_index().items()],
        "comparables": [_comp_row(row) for _, row in chosen.head(MAX_RETURNED).iterrows()],
        "comparables_total": len(chosen),
        "partial_count": int(kept["sale_portion"].lt(1).sum()),
        "corrected_count": int(kept["price_corrected"].sum()),
        "warnings": [] if index is not None else ["אין די נתונים להתאמה לפי זמן. המחירים מוצגים בערכי מועד המכירה."],
    }


def _asking(kept, asking, area):
    """Equal-weight empirical CDF, with ties counted at the asking price."""
    unit = asking / area
    prices = kept["_adjusted"].to_numpy(dtype=float)
    bands = np.searchsorted([.8, .95, 1.05, 1.2], prices / unit, side="right")
    nearby = []
    for tier in (0, 1):
        values = kept.loc[kept["_tier"].eq(tier), "_adjusted"]
        if len(values):
            nearby.append(dict(tier=tier, count=len(values), median=round(values.median())))
    return dict(price=int(asking), sqm=round(unit), percentile=round(100 * float((prices <= unit).mean()), 1),
                median=round(float(np.median(prices))), distribution=np.bincount(bands, minlength=5).tolist(),
                nearby=nearby)


def _building_rows(frame: pd.DataFrame, address: str) -> pd.DataFrame:
    """A text search can have many hits. An estimate requires one numbered address."""
    tokens = address_tokens(address)
    if not any(re.fullmatch(r"\d+[א-ת]?", t) for t in tokens) or not any(t.isalpha() for t in tokens):
        return frame.iloc[:0]
    addresses = frame["FULLADRESS"]
    exact = addresses.eq(address)
    if exact.any():
        return frame.loc[exact]
    hits = frame.loc[address_mask(addresses, address, whole_words=True)]
    if hits["FULLADRESS"].nunique() <= 1:
        return hits
    # "ציון 13" is also part of "שיבת ציון 13". Prefer a complete street
    # and house number, without picking between two partial matches.
    names = [name for name in hits["FULLADRESS"].unique() if address_tokens(name.split(",")[0]) == tokens]
    return hits.loc[hits["FULLADRESS"].eq(names[0])] if len(names) == 1 else hits.iloc[:0]


def build_address_options(data_store: Any, payload: Mapping[str, Any]) -> dict:
    """Common apartment profiles sold at an address, to prefill the valuation form."""
    city = str(payload.get("city") or "").strip()
    address = str(payload.get("address") or "").strip()[:160]
    if not city or not address:
        raise ValuationError("יש לבחור יישוב ולהזין כתובת.")
    frame = (data_store.city_columns(city, ADDRESS_COLUMNS, cache=True)
             if hasattr(data_store, "city_columns") else data_store.load_city(city))
    rows = _building_rows(frame, address).copy()
    if rows.empty:
        return {"building": None, "options": [], "deals": 0}
    building = str(rows["FULLADRESS"].iloc[0])
    has_estimates = "address_status" in rows and bool(rows.address_status.eq("estimated").any())
    rows["area"] = pd.to_numeric(rows["area"], errors="coerce")
    rows["rooms"] = pd.to_numeric(rows["rooms"], errors="coerce").where(lambda r: r.between(0.5, 19))
    rows = rows.loc[plausible_area(rows["area"], rows["rooms"])]
    # A sale split between buyers appears as several rows of one property on one date.
    rows = rows.drop_duplicates(subset=["date", "area", "rooms", "floor"])
    rows["_kind"] = rows["apt type"].astype(object).map(KIND_BY_TYPE)
    rows = rows.dropna(subset=["_kind", "date"])
    clusters: list[list[int]] = []
    for _, group in rows.groupby(["_kind", rows["rooms"].fillna(0)]):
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
    options.sort(key=lambda option: (option["deals"], option["last_date"]), reverse=True)
    return {"building": building, "has_estimates": has_estimates, "options": options[:4], "deals": int(len(rows))}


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
    raw = payload.get("options", {})
    if not isinstance(raw, Mapping):
        raise ValuationError("אפשרויות השוואה לא תקינות.")
    size = raw.get("size", "normal")
    scope = raw.get("scope", "auto")
    recency = raw.get("recency", "normal")
    if (type(raw.get("include_partial", False)) is not bool
            or type(raw.get("include_corrected", False)) is not bool
            or not isinstance(size, str) or size not in SIZE_TOLERANCE
            or not isinstance(scope, str) or scope not in SCOPE_TIERS
            or not isinstance(recency, str) or recency not in RECENCY_HALF_LIFE):
        raise ValuationError("אפשרות השוואה לא תקינה.")
    years = int(_num(raw.get("years")) or 3)
    return {
        "years": years if years in (2, 3, 5) else 3,
        "size_tolerance": SIZE_TOLERANCE[size],
        "scope": scope,
        "recency": recency,
        "include_partial": raw.get("include_partial", False),
        "include_corrected": raw.get("include_corrected", False),
        "exclude_new": bool(raw.get("exclude_new")),
        "exclude_ground": bool(raw.get("exclude_ground")),
    }


def _usable_deals(frame: pd.DataFrame, *, include_partial: bool = False, include_corrected: bool = False) -> pd.DataFrame:
    if "sale_portion" not in frame:
        raise ValuationError("אין מידע על חלק הנכס שנמכר. אי אפשר לחשב אומדן ממאגר זה.")
    # Both the city time adjustment and the selected comparisons use these values.
    frame = with_sale_prices(frame, include_corrected=include_corrected)
    # Compute eligibility on individual columns before copying any sale rows.
    dates = pd.to_datetime(frame["date"], errors="coerce")
    area = pd.to_numeric(frame["area"], errors="coerce")
    rooms = pd.to_numeric(frame["rooms"], errors="coerce").where(lambda r: r.between(0.5, 19))
    price = pd.to_numeric(frame["price_millions"], errors="coerce")
    ppm2 = price * 1_000_000 / area
    keep = (dates.notna() & price.gt(0.1)
            & plausible_area(area, rooms) & ppm2.between(2_000, MAX_PRICE_PER_M2_ILS))
    if not include_partial:
        keep &= frame["sale_portion"].eq(1)
    deals = frame.loc[keep, frame.columns.intersection(DEAL_COLUMNS + REVIEW_COLUMNS)].copy()
    deals["sale_portion"] = pd.to_numeric(frame.loc[keep, "sale_portion"])
    deals["price_ils"] = frame.loc[keep, "price_ils"]
    deals["_date"] = dates.loc[keep]
    deals["area"] = area.loc[keep]
    deals["rooms"] = rooms.loc[keep]
    deals["_ppm2"] = ppm2.loc[keep]
    deals["_kind"] = deals["apt type"].astype(object).map(KIND_BY_TYPE)
    deals["_t"] = deals["_date"].dt.year + (deals["_date"].dt.dayofyear - 0.5) / 366.0
    return deals


def _years(date: pd.Timestamp) -> float:
    return date.year + (date.dayofyear - 0.5) / 366.0


def _price_index(deals: pd.DataFrame):
    """City median price per m² by half-year, smoothed, as a function of time."""
    recent = deals.loc[deals["_date"] >= deals["_date"].max() - pd.DateOffset(years=12), ["_t", "_ppm2"]]
    half = np.floor(recent["_t"] * 2) / 2
    grouped = recent.groupby(half)["_ppm2"].agg(["median", "size"])
    grouped = grouped.loc[grouped["size"] >= 20]
    if len(grouped) < 2:
        return None
    smooth = grouped["median"].rolling(3, center=True, min_periods=1).median()
    return smooth.index.to_numpy(dtype=float) + 0.25, smooth.to_numpy(dtype=float)


def _tier(pool: pd.DataFrame, place: dict) -> pd.Series:
    tier = pd.Series(len(TIERS), index=pool.index)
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


def _comp_row(row: pd.Series) -> dict:
    value = round(float(row["price_millions"]) * 1_000_000)
    return {
        "id": str(row["source_id"]),
        "included": bool(row["_included"]),
        "date": row["_date"].strftime("%Y-%m-%d"),
        "address": _text(row.get("FULLADRESS")) or _text(row.get("street")),
        "address_status": _text(row.get("address_status")) or None,
        "floor_status": _text(row.get("floor_status")) or None,
        "floor_text": _text(row.get("floor_text")) or None,
        "gush": _text(row.get("GUSH")),
        "area": _num(row.get("area")),
        "rooms": _num(row.get("rooms")),
        "floor": _num(row.get("floor")),
        "build_year": _num(row.get("build_year")),
        "price": value,
        "price_ils": round(float(row["price_ils"])),
        "sale_portion": float(row["sale_portion"]),
        "full_price_ils": value,
        "price_corrected": bool(row["price_corrected"]),
        "price_review_note": _text(row.get("price_review_note")) or None,
        "price_peer_count": _num(row.get("price_peer_count")),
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
