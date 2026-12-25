from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from .calculations import (
    PRICE_TYPE_M2,
    PRICE_TYPE_PRICE,
    PRICE_TYPE_ROOM,
    CalculationServiceError,
    apply_common_filters,
    apply_transaction_filters,
    comparison_index,
    price_used,
    remove_metric_outliers,
    remove_price_outliers_global_iqr,
    requested_metric,
    summary_by_city_year,
    summary_by_gush_year,
)
from .data_store import DataStore
from .street_spellings import street_selection

MAX_SELECTED_GUSHES = 15
LOCATION_FILTER_KEYS = {"cities", "city", "streets", "street", "gushes", "gush", "gush_select", "Gush"}
PRICE_COLUMN_BY_TYPE = {
    PRICE_TYPE_PRICE: "price_millions",
    PRICE_TYPE_M2: "price_per_m2",
    PRICE_TYPE_ROOM: "price_per_room",
    "price_millions": "price_millions",
    "price_per_m2": "price_per_m2",
    "price_per_room": "price_per_room",
    "n_deals": "n_deals",
}


class CompareAreasError(Exception):
    def __init__(self, public_message: str):
        super().__init__(public_message)
        self.public_message = public_message


def build_compare_summary_response(data_store: DataStore, payload: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    request_payload = _request_payload(payload)
    warnings: List[str] = []

    selection = resolve_compare_selection(data_store, request_payload)
    city_frame = data_store.load_cities(selection["city_ids"])
    raw_rows = int(len(city_frame))

    filtered, compare_counts, filter_warnings = _filtered_compare_deals(city_frame, selection["gush_ids"], request_payload)
    warnings.extend(filter_warnings)

    statistic = _statistic(request_payload.get("statistic", request_payload.get("stat")))
    y_variable = _y_variable(request_payload.get("y_variable", request_payload.get("price_type")))
    summary = summary_by_gush_year(filtered, statistic, y_variable)
    if summary.empty:
        warnings.append("No matching transactions were found.")

    table = _summary_rows(summary, selection["label_by_key"], y_variable)
    series = _series_rows(table)
    overlays, overlay_warnings = _overlays(city_frame, filtered, request_payload, y_variable, statistic)
    warnings.extend(overlay_warnings)

    return _json_ready(
        {
            "series": series,
            "table": table,
            "counts": {
                "raw_deals": raw_rows,
                "selected_deals": compare_counts["selected_deals"],
                "filtered_deals": compare_counts["filtered_deals"],
                "outlier_deals": compare_counts["outlier_deals"],
                "summary_points": len(table),
                "unique_gushes": len(selection["gush_ids"]),
                "unique_years": _nunique(summary.get("deal year")),
            },
            "selection": {
                "gushes": selection["gushes"],
                "cities": selection["cities"],
            },
            "overlays": overlays,
            "warnings": warnings,
            "y_variable": y_variable,
            "statistic": statistic,
        }
    )


def build_compare_raw_response(data_store: DataStore, payload: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    request_payload = _request_payload(payload)
    warnings: List[str] = []
    selection = resolve_compare_selection(data_store, request_payload)
    city_frame = data_store.load_cities(selection["city_ids"])
    filtered, compare_counts, filter_warnings = _filtered_compare_deals(city_frame, selection["gush_ids"], request_payload)
    warnings.extend(filter_warnings)
    if filtered.empty:
        warnings.append("No matching transactions were found.")
    return _json_ready(
        {
            "rows": _raw_rows(filtered),
            "counts": {
                "raw_deals": int(len(city_frame)),
                **compare_counts,
                "unique_gushes": len(selection["gush_ids"]),
                "unique_years": _nunique(filtered.get("deal year")),
            },
            "selection": {
                "gushes": selection["gushes"],
                "cities": selection["cities"],
            },
            "warnings": warnings,
            "y_variable": _y_variable(request_payload.get("y_variable", request_payload.get("price_type"))),
            "statistic": _statistic(request_payload.get("statistic", request_payload.get("stat"))),
        }
    )


def resolve_compare_selection(data_store: DataStore, payload: Mapping[str, Any]) -> Dict[str, Any]:
    metadata = data_store.load_metadata()
    lookup = metadata["unique_gush_streets"]
    descriptions = metadata["gush_descriptions"]

    requested_gushes = _selected_gushes(payload)
    requested_gushes.extend(_gushes_from_descriptions(descriptions, _as_list(_first_present(payload, "gush_descriptions", "gush_labels"))))
    requested_gushes.extend(_gushes_from_city_streets(data_store, lookup, payload))

    gush_ids = _unique_gushes(requested_gushes)
    if not gush_ids:
        raise CompareAreasError("At least one Gush or city/street selection is required.")
    if len(gush_ids) > MAX_SELECTED_GUSHES:
        raise CompareAreasError(f"Select up to {MAX_SELECTED_GUSHES} Gushes.")

    cities = data_store.cities_for_gushes(gush_ids)
    if not cities:
        raise CompareAreasError("No city data was found for the selected Gushes.")

    label_by_key = _label_by_key(data_store, gush_ids)
    return {
        "gush_ids": gush_ids,
        "city_ids": [city["id"] for city in cities],
        "cities": [{"id": city["id"], "name": city["name"]} for city in cities],
        "gushes": [_selection_gush_payload(gush_id, label_by_key) for gush_id in gush_ids],
        "label_by_key": label_by_key,
    }


def _filtered_compare_deals(
    city_frame: pd.DataFrame,
    gush_ids: Sequence[Any],
    request_payload: Mapping[str, Any],
) -> tuple[pd.DataFrame, Dict[str, int], List[str]]:
    warnings: List[str] = []
    selected_frame = apply_common_filters(city_frame, {"gushes": gush_ids})
    selected_rows = int(len(selected_frame))
    filtered = apply_transaction_filters(selected_frame, _non_location_filters(request_payload.get("filters")))
    filtered_rows = int(len(filtered))

    if _remove_price_outliers(request_payload):
        before = len(filtered)
        filtered = remove_price_outliers_global_iqr(filtered)
        filtered = remove_metric_outliers(filtered, requested_metric(request_payload), by_year=False)
        if len(filtered) < before:
            warnings.append(f"Removed {before - len(filtered)} price outlier deals.")

    return (
        filtered,
        {
            "selected_deals": selected_rows,
            "filtered_deals": filtered_rows,
            "outlier_deals": int(len(filtered)),
        },
        warnings,
    )


def _request_payload(payload: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    if payload is None:
        return {}
    if not isinstance(payload, Mapping):
        raise CompareAreasError("Request body must be a JSON object.")
    return payload


def _selected_gushes(payload: Mapping[str, Any]) -> List[Any]:
    return _as_list(_first_present(payload, "gushes", "gush", "gush_select", "Gush"))


def _gushes_from_city_streets(data_store: DataStore, lookup: pd.DataFrame, payload: Mapping[str, Any]) -> List[Any]:
    cities = [str(value).strip() for value in _as_list(_first_present(payload, "cities", "city")) if str(value).strip()]
    streets = [str(value).strip() for value in _as_list(_first_present(payload, "streets", "street")) if str(value).strip()]
    if not cities:
        return []

    city_names = {_city_name(data_store, city) for city in cities}
    working = lookup.loc[lookup["city"].isin(city_names)]
    if streets:
        normalized_streets = {_normalize_text(street) for street in streets}
        working = working.loc[street_selection(working, normalized_streets)]
    return working["Gush"].dropna().tolist()


def _gushes_from_descriptions(descriptions: pd.DataFrame, labels: Sequence[Any]) -> List[Any]:
    normalized_labels = {_normalize_text(label) for label in labels if _normalize_text(label)}
    if not normalized_labels:
        return []
    matches = descriptions.loc[descriptions["Gush_desc"].map(_normalize_text).isin(normalized_labels)]
    exact_match_count = int(matches["Gush_desc"].map(_normalize_text).nunique())
    if exact_match_count != len(normalized_labels):
        raise CompareAreasError("One or more Gush descriptions were not found.")
    return matches["Gush"].dropna().tolist()


def _city_name(data_store: DataStore, city: str) -> str:
    for record in data_store.list_cities():
        if city in {record.get("id"), record.get("name")}:
            return str(record["name"])
    raise CompareAreasError("Unknown city.")


def _unique_gushes(values: Sequence[Any]) -> List[Any]:
    seen: set[Any] = set()
    result: List[Any] = []
    for value in values:
        normalized = _normalize_gush_id(value)
        if normalized is None or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _label_by_key(data_store: DataStore, gush_ids: Sequence[Any]) -> Dict[tuple[str, str], str]:
    labels = {}
    for gush_id in gush_ids:
        for detail in data_store.gush_details(gush_id):
            key = (_gush_key(gush_id), str(detail.get("city") or ""))
            labels[key] = str(detail.get("label") or gush_id)
    return labels


def _selection_gush_payload(gush_id: Any, label_by_key: Mapping[tuple[str, str], str]) -> Dict[str, Any]:
    labels = [label for (key, _), label in label_by_key.items() if key == _gush_key(gush_id)]
    return {"id": gush_id, "label": " / ".join(labels) or str(gush_id)}


def _non_location_filters(filters: Any) -> Dict[str, Any]:
    if not isinstance(filters, Mapping):
        return {}
    return {key: value for key, value in filters.items() if key not in LOCATION_FILTER_KEYS}


def _remove_price_outliers(payload: Mapping[str, Any]) -> bool:
    value = _first_present(payload, "remove_price_outliers")
    filters = payload.get("filters")
    if value is None and isinstance(filters, Mapping):
        value = _first_present(filters, "remove_price_outliers")
    return value is not False


def _y_variable(value: Any) -> str:
    normalized = _normalize_text(value)
    if normalized in {"price / m²", "price / m2", "price per m2", "price_per_m2"}:
        return "price_per_m2"
    if normalized in {"price / room", "price per room", "price_per_room"}:
        return "price_per_room"
    if normalized in {"n_deals", "deals", "count"}:
        return "n_deals"
    if normalized in {"price_millions", "price", ""}:
        return "price_millions"
    raise CompareAreasError("Unsupported y variable.")


def _statistic(value: Any) -> str:
    normalized = _normalize_text(value)
    if normalized in {"", "median"}:
        return "median"
    if normalized == "mean":
        return "mean"
    raise CompareAreasError("Unsupported statistic.")


def _summary_rows(summary: pd.DataFrame, label_by_key: Mapping[tuple[str, str], str], y_variable: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for _, row in summary.iterrows():
        year = _safe_int(row.get("deal year"))
        gush_id = _normalize_gush_id(row.get("Gush"))
        city = str(_display_value(row.get("city")) or "")
        key = _gush_key(gush_id)
        label = label_by_key.get((key, city), label_by_key.get((key, ""), str(gush_id)))
        y_value = row.get(y_variable)
        rows.append(
            {
                "city": _display_value(row.get("city")),
                "gush": gush_id,
                "gush_label": label,
                "series_id": f"{_display_value(row.get('city'))}|{_gush_key(gush_id)}",
                "series_label": label if city in label else f"{city} - {label}",
                "deal_year": year,
                "date": f"{year}-01-01" if year is not None else None,
                "n_deals": _compact_number(row.get("n_deals")),
                "n_valid": _compact_number(row.get("n_valid")),
                "price_millions": _compact_number(row.get("price_millions")),
                "price_per_m2": _compact_number(row.get("price_per_m2")),
                "price_per_room": _compact_number(row.get("price_per_room")),
                "y": _compact_number(y_value),
            }
        )
    return rows


def _series_rows(table: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    grouped: Dict[str, Dict[str, Any]] = {}
    for row in table:
        series_id = str(row["series_id"])
        grouped.setdefault(
            series_id,
            {
                "id": series_id,
                "label": row["series_label"],
                "city": row["city"],
                "gush": row["gush"],
                "gush_label": row["gush_label"],
                "points": [],
            },
        )
        grouped[series_id]["points"].append(
            {
                "year": row["deal_year"],
                "date": row["date"],
                "y": row["y"],
                "n_deals": row["n_deals"],
                "n_valid": row["n_valid"],
                "price_millions": row["price_millions"],
                "price_per_m2": row["price_per_m2"],
                "price_per_room": row["price_per_room"],
            }
        )
    return list(grouped.values())


def _raw_rows(df: pd.DataFrame) -> List[Dict[str, Any]]:
    if df.empty:
        return []
    working = df.copy()
    working["price_per_m2"] = price_used(working, PRICE_TYPE_M2)
    working["price_per_room"] = price_used(working, PRICE_TYPE_ROOM)
    columns = [
        "location_basis",
        "location_reference_id",
        "sale_portion",
        "price_ils",
        "full_price_ils",
        "price_exclusion",
        "price_corrected", "correction_ils", "price_review_note", "price_peer_count",
        "quality_flags",
        "legacy_match",
        "city",
        "street",
        "Gush",
        "GUSH",
        "FULLADRESS",
        "date",
        "deal year",
        "price_millions",
        "price_per_m2",
        "price_per_room",
        "area",
        "rooms",
        "floor",
        "floor_text", "address_status", "floor_status",
        "roof",
        "apt type",
        "New_Project",
        "build_year",
        "building age",
        "build_floors",
        "story",
    ]
    if "date" in working.columns:
        working["_compare_date_sort"] = pd.to_datetime(working["date"], errors="coerce")
        working = working.sort_values(["_compare_date_sort"], kind="mergesort").drop(columns=["_compare_date_sort"])
    return [_json_ready(row) for row in working[[column for column in columns if column in working.columns]].to_dict(orient="records")]


def _overlays(
    city_frame: pd.DataFrame,
    selected_deals: pd.DataFrame,
    payload: Mapping[str, Any],
    y_variable: str,
    statistic: str,
) -> tuple[Dict[str, Any], List[str]]:
    overlays: Dict[str, Any] = {"city_comparison": [], "sp500": []}
    warnings: List[str] = []

    if payload.get("show_city_comparison") is True:
        city_filtered = apply_transaction_filters(city_frame, _non_location_filters(payload.get("filters")))
        if _remove_price_outliers(payload):
            city_filtered = remove_price_outliers_global_iqr(city_filtered)
            city_filtered = remove_metric_outliers(city_filtered, requested_metric(payload), by_year=False)
        overlays["city_comparison"] = _city_overlay_rows(summary_by_city_year(city_filtered, statistic, y_variable), y_variable)

    if payload.get("show_sp500") is True:
        try:
            overlays["sp500"] = comparison_index(selected_deals, y_variable, statistic)
        except CalculationServiceError:
            warnings.append("S&P 500 overlay could not be loaded.")

    return overlays, warnings


def _city_overlay_rows(summary: pd.DataFrame, y_variable: str) -> List[Dict[str, Any]]:
    value_column = PRICE_COLUMN_BY_TYPE.get(y_variable, "price_millions")
    if summary.empty or value_column not in summary.columns:
        return []
    rows: List[Dict[str, Any]] = []
    for _, row in summary.iterrows():
        year = _safe_int(row.get("deal year"))
        rows.append(
            {
                "city": _display_value(row.get("city")),
                "year": year,
                "date": f"{year}-01-01" if year is not None else None,
                "y": _compact_number(row.get(value_column)),
                "n_deals": _compact_number(row.get("n_deals")),
                "n_valid": _compact_number(row.get("n_valid")),
            }
        )
    return rows


def _first_present(values: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in values and values[key] is not None:
            return values[key]
    filters = values.get("filters")
    if isinstance(filters, Mapping):
        for key in keys:
            if key in filters and filters[key] is not None:
                return filters[key]
    return None


def _as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)):
        return [value]
    if isinstance(value, Sequence):
        return list(value)
    return [value]


def _normalize_gush_id(value: Any) -> Optional[int | str]:
    numeric = _safe_number(value)
    if numeric is None:
        text = _normalize_text(value)
        return text or None
    if float(numeric).is_integer():
        return int(numeric)
    return str(numeric)


def _gush_key(value: Any) -> str:
    normalized = _normalize_gush_id(value)
    return "" if normalized is None else str(normalized)


def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if not isinstance(value, (str, bytes)) and pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip().casefold()


def _safe_number(value: Any) -> Optional[float]:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(numeric):
        return None
    return numeric


def _safe_int(value: Any) -> Optional[int]:
    try:
        if pd.isna(value):
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _nunique(values: Any) -> int:
    if values is None:
        return 0
    return int(pd.Series(values).dropna().nunique())


def _date_value(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        if pd.isna(value):
            return None
        return value.date().isoformat()
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "isoformat"):
        return value.isoformat()
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.date().isoformat()


def _display_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except (TypeError, ValueError):
            pass
    return value


def _compact_number(value: Any) -> Any:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return _display_value(value)
    if pd.isna(numeric):
        return None
    if numeric.is_integer():
        return int(numeric)
    return round(numeric, 3)


def _json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_ready(item) for item in value]
    if isinstance(value, tuple):
        return [_json_ready(item) for item in value]
    if isinstance(value, pd.Timestamp):
        return _date_value(value)
    try:
        if value is None or pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "item"):
        try:
            return value.item()
        except (TypeError, ValueError):
            pass
    return value
