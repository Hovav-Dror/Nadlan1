from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

import pandas as pd

from .street_spellings import street_selection
from .price_reviews import apply_reviews

PRICE_TYPE_PRICE = "Price"
PRICE_TYPE_M2 = "Price / m²"
PRICE_TYPE_ROOM = "Price / Room"

SPECIAL_UNKNOWN_VALUE = 999
# The source uses placeholder areas (commonly 1 or 10 m²); dividing by them yields
# prices of millions of shekels per m². Areas outside this range, or too small for
# the recorded room count, are treated as unknown for price-per-m² purposes.
MIN_PLAUSIBLE_AREA = 15
MAX_PLAUSIBLE_AREA = 1000
MIN_AREA_PER_ROOM = 8
# Apply the valuation ceiling to extrapolated prices only. Without usable
# area, 50M is above the 99.99th percentile of national full sales (~34M).
MAX_PRICE_PER_M2_ILS = 250_000
MAX_PARTIAL_VALUE_WITHOUT_AREA_ILS = 50_000_000
MIN_RELIABLE_YEAR_SAMPLE = 10
MAX_OUTLIER_YEAR_WINDOW = 5


class CalculationServiceError(Exception):
    def __init__(self, public_message: str):
        super().__init__(public_message)
        self.public_message = public_message


def _partial_price_exclusions(df: pd.DataFrame, shares: pd.Series, prices: pd.Series) -> pd.Series:
    """Flag unreliable extrapolations without assuming what a reported share refers to."""
    high_unit_price = f"שווי מחושב מעל {MAX_PRICE_PER_M2_ILS:,} ₪ למ״ר"
    high_total = f"שווי מחושב מעל {MAX_PARTIAL_VALUE_WITHOUT_AREA_ILS // 1_000_000} מיליון ₪ ללא שטח אמין"
    reasons = pd.Series(index=df.index, dtype=pd.CategoricalDtype([high_unit_price, high_total]))
    partial = shares.gt(0) & shares.lt(1)
    if not partial.any():
        return reasons
    area = pd.to_numeric(df["area"], errors="coerce") if "area" in df else pd.Series(index=df.index, dtype=float)
    rooms = df["rooms"] if "rooms" in df else pd.Series(index=df.index, dtype=float)
    usable = plausible_area(area, rooms).fillna(False)
    reasons.loc[partial & usable & prices.gt(area * MAX_PRICE_PER_M2_ILS)] = high_unit_price
    reasons.loc[partial & ~usable & prices.gt(MAX_PARTIAL_VALUE_WITHOUT_AREA_ILS)] = high_total
    return reasons


def with_sale_prices(df: pd.DataFrame, *, include_corrected: bool = False) -> pd.DataFrame:
    """Keep reported ILS separately and use whole-property millions for analysis.

    Work on a projection, never on cached city data. Legacy snapshots have no
    portion column and retain their existing price semantics.
    """
    if type(include_corrected) is not bool:
        raise CalculationServiceError("בחירת הכללת המחירים המתוקנים אינה תקינה.")
    if "sale_portion" not in df or not ("price_millions" in df or "price_ils" in df):
        return df
    result = df.copy(deep=False)
    if "price_ils" in df:
        reported = df["price_ils"]
    else:
        reported = pd.to_numeric(df["price_millions"], errors="coerce") * 1e6
        if "deal_amount" in df:
            reported = pd.to_numeric(df["deal_amount"], errors="coerce").fillna(reported)
    result["price_ils"] = reported
    shares = pd.to_numeric(df["sale_portion"], errors="coerce")
    prices = pd.to_numeric(reported, errors="coerce") / shares.where(shares.gt(0) & shares.le(1))
    prices = prices.replace([float("inf"), -float("inf")], float("nan"))
    # Keep the original amount and share for inspection, even when the
    # implied price is unsafe to use. This runs before optional IQR trimming.
    result["price_exclusion"] = _partial_price_exclusions(df, shares, prices)
    prices = apply_reviews(result, prices, include_corrected)
    result["full_price_ils"] = prices.where(result["price_exclusion"].isna())
    result["price_millions"] = result["full_price_ils"] / 1e6
    return result


def price_used(row_or_df: Any, price_type: str) -> Any:
    price_type_key = _normalize_price_type(price_type)

    if isinstance(row_or_df, pd.DataFrame):
        missing = pd.Series(index=row_or_df.index, dtype=float)
        price = pd.to_numeric(row_or_df.get("price_millions", missing), errors="coerce")
        price = price.replace([float("inf"), -float("inf")], float("nan"))
        if price_type_key == "price_per_m2":
            area = pd.to_numeric(row_or_df.get("area", missing), errors="coerce")
            rooms = pd.to_numeric(row_or_df.get("rooms", missing), errors="coerce")
            ratio = (price * 1000 / area).where(plausible_area(area, rooms))
            return ratio.replace([float("inf"), -float("inf")], float("nan"))
        if price_type_key == "price_per_room":
            rooms = pd.to_numeric(row_or_df.get("rooms", missing), errors="coerce")
            ratio = (price / rooms).where(rooms.gt(0) & rooms.ne(SPECIAL_UNKNOWN_VALUE) & rooms.lt(float("inf")))
            return ratio.replace([float("inf"), -float("inf")], float("nan"))
        return price

    row = row_or_df if isinstance(row_or_df, Mapping) else row_or_df.to_dict()
    price = _safe_number(row.get("price_millions"))
    if price_type_key == "price_per_m2":
        area = _safe_number(row.get("area"))
        plausible = area is not None and bool(plausible_area(pd.Series([area]), pd.Series([_safe_number(row.get("rooms"))], dtype=float)).iloc[0])
        return _safe_number(price * 1000 / area) if price is not None and plausible else None
    if price_type_key == "price_per_room":
        rooms = _safe_number(row.get("rooms"))
        return _safe_number(price / rooms) if price is not None and rooms and rooms > 0 and rooms != SPECIAL_UNKNOWN_VALUE else None
    return price


def plausible_area(area: pd.Series, rooms: pd.Series) -> pd.Series:
    area = pd.to_numeric(area, errors="coerce")
    rooms = pd.to_numeric(rooms, errors="coerce")
    known_rooms = rooms.gt(0) & rooms.lt(20)
    return area.between(MIN_PLAUSIBLE_AREA, MAX_PLAUSIBLE_AREA) & ~(known_rooms & area.lt(rooms * MIN_AREA_PER_ROOM))


def remove_price_outliers_by_year(df: pd.DataFrame, column: str = "price_millions") -> pd.DataFrame:
    if column not in df.columns or "deal year" not in df.columns:
        return df.copy()
    if df.empty:
        return df.copy()

    working = df.copy()
    working["_nadlan2_price"] = pd.to_numeric(working[column], errors="coerce")
    working["_nadlan2_year"] = pd.to_numeric(working["deal year"], errors="coerce")
    years = sorted(working["_nadlan2_year"].dropna().unique().tolist())
    if not years:
        return working.drop(columns=["_nadlan2_price", "_nadlan2_year"])

    # Rows without a year or price cannot be judged against a yearly range; keep them
    # so missing-value counts downstream stay truthful.
    filtered_frames: list[pd.DataFrame] = [
        working.loc[working["_nadlan2_year"].isna() | working["_nadlan2_price"].isna()]
    ]
    priced = working["_nadlan2_price"].notna()
    min_year = min(years)
    max_year = max(years)

    for current_year in years:
        year_data = working.loc[priced & working["_nadlan2_year"].eq(current_year)]
        if year_data.empty:
            continue
        reference_data = year_data

        if len(year_data) < MIN_RELIABLE_YEAR_SAMPLE:
            window_size = 1
            while len(reference_data) < MIN_RELIABLE_YEAR_SAMPLE and window_size <= MAX_OUTLIER_YEAR_WINDOW:
                window_start = max(min_year, current_year - window_size)
                window_end = min(max_year, current_year + window_size)
                reference_data = working.loc[
                    priced & working["_nadlan2_year"].between(window_start, window_end)
                ]
                window_size += 1

        q1 = reference_data["_nadlan2_price"].quantile(0.25)
        q3 = reference_data["_nadlan2_price"].quantile(0.75)
        iqr = q3 - q1
        lower_bound = q1 - 2.5 * iqr
        upper_bound = q3 + 2.5 * iqr

        filtered_frames.append(
            year_data.loc[
                (year_data["_nadlan2_price"] >= lower_bound) & (year_data["_nadlan2_price"] <= upper_bound)
            ]
        )

    if not any(len(frame) for frame in filtered_frames):
        return working.iloc[0:0].drop(columns=["_nadlan2_price", "_nadlan2_year"])
    return pd.concat(filtered_frames, ignore_index=True).drop(columns=["_nadlan2_price", "_nadlan2_year"])


def remove_price_outliers_global_iqr(df: pd.DataFrame, *, multiplier: float = 1.5) -> pd.DataFrame:
    if "price_millions" not in df.columns:
        return df.copy()
    if df.empty:
        return df.copy()

    values = pd.to_numeric(df["price_millions"], errors="coerce")
    q1 = values.quantile(0.25)
    q3 = values.quantile(0.75)
    iqr = q3 - q1
    lower_bound = q1 - multiplier * iqr
    upper_bound = q3 + multiplier * iqr
    return df.loc[values.isna() | values.between(lower_bound, upper_bound)].copy()


def requested_metric(payload: Mapping[str, Any]) -> Any:
    for key in ("y_variable", "yvar", "price_type"):
        if isinstance(payload, Mapping) and payload.get(key) is not None:
            return payload[key]
    return None


def remove_metric_outliers(df: pd.DataFrame, metric: Any, *, by_year: bool, multiplier: float = 1.5) -> pd.DataFrame:
    """Trim outliers of a plotted per-m² or per-room metric, after total-price trimming.

    A normal total price can still be an extreme ratio (a whole-building price recorded
    against one unit's area). Rows without a metric value are kept: they still count
    as transactions and are reported as lacking that metric.
    """
    price_type = {"price_per_m2": PRICE_TYPE_M2, "price_per_room": PRICE_TYPE_ROOM}.get(_normalize_price_type(str(metric or "")))
    if price_type is None or df.empty:
        return df
    working = df.assign(_nadlan2_metric=price_used(df, price_type))
    if by_year:
        return remove_price_outliers_by_year(working, "_nadlan2_metric").drop(columns="_nadlan2_metric")
    values = working["_nadlan2_metric"]
    q1, q3 = values.quantile(0.25), values.quantile(0.75)
    iqr = q3 - q1
    keep = values.isna() | values.between(q1 - multiplier * iqr, q3 + multiplier * iqr)
    return working.loc[keep].drop(columns="_nadlan2_metric")


def remove_outliers_from_var(df: pd.DataFrame, var_name: str) -> pd.DataFrame:
    if var_name not in df.columns:
        return df.copy()
    if df.empty:
        return df.copy()

    values = pd.to_numeric(df[var_name], errors="coerce")
    q1 = values.quantile(0.25)
    q3 = values.quantile(0.75)
    iqr = q3 - q1
    lower_bound = q1 - 1.5 * iqr
    upper_bound = q3 + 1.5 * iqr
    return df.loc[(values >= lower_bound) & (values <= upper_bound)].copy()


def apply_transaction_filters(df: pd.DataFrame, filters: Optional[Mapping[str, Any]]) -> pd.DataFrame:
    """Apply transaction defaults after location selection, including exports/overlays."""
    selected = dict(filters or {})
    if "sale_portion" in df.columns:
        selected.setdefault("sale_portion", "full")
    return apply_common_filters(df, selected)


def apply_common_filters(df: pd.DataFrame, filters: Optional[Mapping[str, Any]]) -> pd.DataFrame:
    if filters is None:
        return df.copy()
    if df.empty:
        return with_sale_prices(df.copy(), include_corrected=filters.get("include_corrected", False)) if "sale_portion" in filters else df.copy()

    # Every filter below returns a new frame, so the source (often a cached city)
    # is never modified; copying it up front only doubled the request's memory.
    result = df
    if filters.get("address"):
        from .address_search import report_address_mask
        query = filters["address"]
        if not isinstance(query, str) or len(query) > 160:
            raise CalculationServiceError("כתובת לחיפוש ארוכה מדי או לא תקינה.")
        result = result.loc[report_address_mask(result, query)]
    location_choice = filters.get("location_basis", "all")
    if not isinstance(location_choice, str) or location_choice not in {"all", "verified", "no_estimates"}:
        raise CalculationServiceError("Unknown location basis filter.")
    if location_choice == "no_estimates":
        if not {"address_status", "floor_status"}.issubset(result.columns):
            raise CalculationServiceError("המאגר הנוכחי אינו כולל סיווג נפרד לכתובת ולקומה.")
        result = result.loc[result.address_status.ne("estimated") & result.floor_status.ne("estimated")]
    if location_choice == "verified" and "location_basis" in result.columns:
        result = result.loc[result["location_basis"].eq("strict_transaction")]
    share_choice = filters.get("sale_portion", "all")
    if not isinstance(share_choice, str) or share_choice not in {"all", "full", "partial", "unknown"}:
        raise CalculationServiceError("Unknown sale portion filter.")
    if "sale_portion" in result.columns and share_choice != "all":
        shares = pd.to_numeric(result["sale_portion"], errors="coerce")
        if share_choice == "full":
            result = result.loc[shares.eq(1)]
        elif share_choice == "partial":
            result = result.loc[shares.gt(0) & shares.lt(1)]
        else:
            result = result.loc[shares.isna() | shares.le(0) | shares.gt(1)]
    quality_choice = filters.get("data_completeness", "all")
    if not isinstance(quality_choice, str) or quality_choice not in {"all", "with_address", "with_floor", "with_address_and_floor"}:
        raise CalculationServiceError("Unknown data completeness filter.")
    if quality_choice in {"with_address", "with_address_and_floor"}:
        address = result.get("FULLADRESS", pd.Series(None, index=result.index, dtype=object))
        result = result.loc[address.notna() & address.astype(str).str.strip().ne("")]
    if quality_choice in {"with_floor", "with_address_and_floor"}:
        floor = pd.to_numeric(result.get("floor", pd.Series(None, index=result.index, dtype=float)), errors="coerce")
        result = result.loc[floor.notna() & floor.ne(SPECIAL_UNKNOWN_VALUE)]

    result = _apply_exact_filter(result, "city", _filter_value(filters, "cities", "city"))
    result = _apply_exact_filter(result, "street", _filter_value(filters, "streets", "street"))
    result = _apply_gush_filter(result, _filter_value(filters, "gushes", "gush", "gush_select", "Gush"))

    result = _apply_range_filter(
        result,
        "floor",
        _range_value(filters, "floor", "floor_range"),
        retain_special_values={SPECIAL_UNKNOWN_VALUE} if _include_unknown(filters, "floor") else None,
    )
    if not _include_unknown(filters, "floor") and "floor" in result.columns:
        floor = pd.to_numeric(result["floor"], errors="coerce")
        result = result.loc[floor.notna() & floor.ne(SPECIAL_UNKNOWN_VALUE)]
    result = _apply_rooms_filter(
        result,
        _filter_value(filters, "rooms", "rooms_select"),
        include_unknown=_include_unknown(filters, "rooms"),
    )
    result = _apply_range_filter(result, "area", _range_value(filters, "area", "area_range"))
    # A first, location-only pass must not change the source prices.
    if "sale_portion" in filters and "sale_portion" in result:
        result = with_sale_prices(result.copy() if result is df else result,
                                  include_corrected=filters.get("include_corrected", False))
    result = _apply_range_filter(result, "price_millions", _range_value(filters, "price_millions", "price_range"))
    result = _apply_price_per_m2_filter(result, _range_value(filters, "price_per_m2", "price_per_m2_range"))
    result = _apply_range_filter(result, "deal year", _range_value(filters, "deal year", "deal_year_range", "year"))
    result = _apply_build_year_filter(
        result,
        _range_value(filters, "build_year", "built_year_range"),
        include_unknown=_include_unknown(filters, "build_year", "built_year"),
    )
    result = _apply_building_age_filter(
        result,
        _range_value(filters, "building age", "building_age_range"),
        include_unknown=_include_unknown(filters, "building_age", "building age"),
    )
    result = _apply_building_floors_filter(
        result,
        _range_value(filters, "build_floors", "building_floors_range"),
        include_unknown=_include_unknown(filters, "build_floors", "building_floors"),
    )
    result = _apply_roof_filter(result, _filter_value(filters, "roof", "roof_select"))
    result = _apply_new_project_filter(result, _filter_value(filters, "new_project", "new_project_select"))
    result = _apply_exact_filter(result, "apt type", _filter_value(filters, "apartment_types", "apt_type_select", "apt type"))

    # A request that filtered nothing still must not hand out the cached frame.
    return result.copy() if result is df else result


def summary_by_gush_year(df: pd.DataFrame, statistic: str = "median", metric: str = "price_millions") -> pd.DataFrame:
    if df.empty:
        return _empty_summary(["city", "Gush", "deal year"] if "city" in df.columns else ["Gush", "deal year"])

    group_columns = [column for column in ["city", "Gush", "deal year"] if column in df.columns]
    return _summary_by(df, group_columns, statistic, metric)


def summary_by_city_year(df: pd.DataFrame, statistic: str = "median", metric: str = "price_millions") -> pd.DataFrame:
    if df.empty:
        return _empty_summary(["city", "deal year"])
    return _summary_by(df, [column for column in ["city", "deal year"] if column in df.columns], statistic, metric)


def sp500_normalized(years: Sequence[Any], base_value: Any) -> pd.DataFrame:
    numeric_years = pd.to_numeric(pd.Series(list(years)), errors="coerce").dropna()
    base = _safe_number(base_value)
    if numeric_years.empty or base is None:
        return _empty_sp500()

    first_year = int(numeric_years.min())
    last_year = int(numeric_years.max())
    sp500 = _load_sp500_data()
    sp500_filtered = sp500.loc[sp500["Year"].between(first_year, last_year)].copy()
    if sp500_filtered.empty:
        return _empty_sp500()

    first_year_index = sp500_filtered.loc[sp500_filtered["Year"] == first_year, "index_shekels"]
    if first_year_index.empty or pd.isna(first_year_index.iloc[0]) or first_year_index.iloc[0] <= 0:
        return _empty_sp500()

    sp500_filtered["PriceUsed"] = base * (sp500_filtered["index_shekels"] / first_year_index.iloc[0])
    sp500_filtered["date"] = pd.to_datetime(sp500_filtered["Year"].astype(int).astype(str) + "-01-01").dt.date
    sp500_filtered["story"] = sp500_filtered.apply(
        lambda row: (
            "S&P 500 (normalized)<br>"
            f"Year: {int(row['Year'])}<br>"
            f"Value: {round(row['PriceUsed'], 2)}<br><br>"
            "S&P 500 (normalized)<br>"
            "Value is relative to the first year"
        ),
        axis=1,
    )
    return sp500_filtered[["Year", "date", "PriceUsed", "story"]].sort_values("date").reset_index(drop=True)


def comparison_index(df: pd.DataFrame, metric: str, statistic: str) -> list[dict[str, Any]]:
    """Use only years with observations for the plotted metric, including the base."""
    if df.empty or metric == "n_deals":
        return []
    years = pd.to_numeric(df["deal year"], errors="coerce")
    values = price_used(df, metric).groupby(years, sort=True).agg(statistic).dropna()
    if values.empty:
        return []
    index = sp500_normalized(values.index, values.iloc[0])
    return [
        {"year": int(row.Year), "date": row.date.isoformat(),
         "y": round(float(row.PriceUsed), 3), "tooltip": row.story}
        for row in index.loc[index["Year"].isin(values.index)].itertuples(index=False)
    ]


def _summary_by(df: pd.DataFrame, group_columns: list[str], statistic: str, metric: str) -> pd.DataFrame:
    if not group_columns:
        return _empty_summary([])

    # Count every transaction, but apply sample thresholds to the values
    # actually entering the chosen statistic. Count plots use every transaction.
    working = df[group_columns].copy()
    working["price_millions"] = price_used(df, PRICE_TYPE_PRICE)
    working["price_per_m2"] = price_used(df, PRICE_TYPE_M2)
    working["price_per_room"] = price_used(df, PRICE_TYPE_ROOM)
    count = ("price_millions", "size") if metric == "n_deals" else (metric, "count")
    return (
        working.groupby(group_columns, dropna=False, observed=True)
        .agg(
            n_deals=("price_millions", "size"),
            n_valid=count,
            price_millions=("price_millions", statistic),
            price_per_m2=("price_per_m2", statistic),
            price_per_room=("price_per_room", statistic),
        )
        .reset_index()
        .sort_values(group_columns)
        .reset_index(drop=True)
    )


def _empty_summary(group_columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame(columns=group_columns + ["n_deals", "n_valid", "price_millions", "price_per_m2", "price_per_room"])


def _apply_exact_filter(df: pd.DataFrame, column: str, selected: Any) -> pd.DataFrame:
    values = _as_list(selected)
    if column not in df.columns or not values:
        return df
    normalized_values = {_normalize_text(value) for value in values}
    if column == "street":
        return df.loc[street_selection(df, normalized_values)]
    mask = df[column].map(_normalize_text).isin(normalized_values)
    return df.loc[mask]


def property_key(value: object) -> Optional[str]:
    """A cadastral identifier needs three positive integers. Leading zeros are immaterial."""
    parts = str(value).split("-")
    if len(parts) != 3:
        return None
    try:
        numbers = [float(part) for part in parts]
    except ValueError:
        return None
    if any(n <= 0 or not n.is_integer() for n in numbers):
        return None
    return "-".join(str(int(n)) for n in numbers)


def property_keys(frame: pd.DataFrame) -> pd.Series:
    keys = frame["GUSH"]
    return keys.map({value: property_key(value) for value in keys.dropna().unique()})


def _apply_gush_filter(df: pd.DataFrame, selected: Any) -> pd.DataFrame:
    values = _as_list(selected)
    if "Gush" not in df.columns or not values:
        return df
    normalized_values = {_normalize_gush_id(value) for value in values}
    normalized_values.discard(None)
    if not normalized_values:
        return df
    mask = df["Gush"].map(_normalize_gush_id).isin(normalized_values)
    return df.loc[mask]


def _apply_range_filter(
    df: pd.DataFrame,
    column: str,
    value_range: Optional[tuple[Optional[float], Optional[float]]],
    *,
    retain_special_values: Optional[set[int | float]] = None,
) -> pd.DataFrame:
    if column not in df.columns or value_range is None:
        return df
    values = pd.to_numeric(df[column], errors="coerce")
    mask = _between_mask(values, value_range)
    if retain_special_values:
        mask = mask | values.isin(retain_special_values) | values.isna()
    return df.loc[mask]


def _apply_rooms_filter(df: pd.DataFrame, selected: Any, *, include_unknown: bool = True) -> pd.DataFrame:
    selected_values = _as_list(selected)
    if "rooms" not in df.columns:
        return df
    selected_numbers = {_safe_number(value) for value in selected_values}
    selected_numbers.discard(None)
    rooms = pd.to_numeric(df["rooms"], errors="coerce")
    rounded_rooms = (rooms * 2).round() / 2
    known = rooms.notna() & rooms.ne(SPECIAL_UNKNOWN_VALUE)
    mask = rounded_rooms.isin(selected_numbers) & known if selected_values else known
    if include_unknown:
        mask = mask | rooms.eq(SPECIAL_UNKNOWN_VALUE) | rooms.isna()
    return df.loc[mask]


def _apply_price_per_m2_filter(
    df: pd.DataFrame,
    value_range: Optional[tuple[Optional[float], Optional[float]]],
) -> pd.DataFrame:
    if value_range is None or "price_millions" not in df.columns or "area" not in df.columns:
        return df
    values = price_used(df, PRICE_TYPE_M2)
    return df.loc[_between_mask(values, value_range)]


def _apply_build_year_filter(
    df: pd.DataFrame,
    value_range: Optional[tuple[Optional[float], Optional[float]]],
    *,
    include_unknown: bool = True,
) -> pd.DataFrame:
    if "build_year" not in df.columns:
        return df
    values = pd.to_numeric(df["build_year"], errors="coerce")
    known = values.notna() & values.ge(1900)
    mask = _between_mask(values, value_range) & known if value_range is not None else known
    if include_unknown:
        mask = mask | values.isna() | (values < 1900)
    return df.loc[mask]


def _apply_building_age_filter(
    df: pd.DataFrame,
    value_range: Optional[tuple[Optional[float], Optional[float]]],
    *,
    include_unknown: bool = True,
) -> pd.DataFrame:
    if "building age" not in df.columns:
        return df
    values = pd.to_numeric(df["building age"], errors="coerce")
    known = values.notna() & values.le(150)
    mask = _between_mask(values, value_range) & known if value_range is not None else known
    if include_unknown:
        mask = mask | values.isna() | (values > 150)
    return df.loc[mask]


def _apply_building_floors_filter(
    df: pd.DataFrame,
    value_range: Optional[tuple[Optional[float], Optional[float]]],
    *,
    include_unknown: bool = True,
) -> pd.DataFrame:
    if "build_floors" not in df.columns:
        return df
    values = pd.to_numeric(df["build_floors"], errors="coerce")
    comparison_values = values.fillna(SPECIAL_UNKNOWN_VALUE)
    known = values.notna() & values.ne(SPECIAL_UNKNOWN_VALUE)
    mask = _between_mask(comparison_values, value_range) & known if value_range is not None else known
    if include_unknown:
        mask = mask | comparison_values.eq(SPECIAL_UNKNOWN_VALUE)
    return df.loc[mask]


def _apply_roof_filter(df: pd.DataFrame, selected: Any) -> pd.DataFrame:
    selected_key = _normalize_text(selected)
    if "roof" not in df.columns or selected_key in {"", "both", "all"}:
        return df
    roof = _normalize_roof_series(df["roof"])
    if selected_key in {"yes", "true", "1", "y"}:
        return df.loc[roof.eq(True)]
    if selected_key in {"no", "false", "0", "n"}:
        return df.loc[roof.eq(False)]
    return df


def _apply_new_project_filter(df: pd.DataFrame, selected: Any) -> pd.DataFrame:
    if "New_Project" not in df.columns:
        return df
    selected_key = _normalize_text(selected)
    if selected_key in {"", "both", "all"}:
        return df
    if selected_key in {"yes", "true", "1", "new", "new project"}:
        return df.loc[df["New_Project"].map(_normalize_text) == "new project"]
    if selected_key in {"no", "false", "0", "2nd hand", "second hand"}:
        return df.loc[df["New_Project"].map(_normalize_text) == "2nd hand"]
    values = _as_list(selected)
    if not values:
        return df
    normalized_values = {_normalize_text(value) for value in values}
    return df.loc[df["New_Project"].map(_normalize_text).isin(normalized_values)]


def _between_mask(values: pd.Series, value_range: tuple[Optional[float], Optional[float]]) -> pd.Series:
    low, high = value_range
    mask = pd.Series(True, index=values.index)
    if low is not None:
        mask = mask & values.ge(low)
    if high is not None:
        mask = mask & values.le(high)
    return mask & values.notna()


def _range_value(filters: Mapping[str, Any], *keys: str) -> Optional[tuple[Optional[float], Optional[float]]]:
    value = _filter_value(filters, *keys)
    if value is None:
        for container_key in ("numeric_ranges", "ranges"):
            container = filters.get(container_key)
            if isinstance(container, Mapping):
                value = _first_present(container, *keys)
                if value is not None:
                    break
    return _coerce_range(value)


def _filter_value(filters: Mapping[str, Any], *keys: str) -> Any:
    value = _first_present(filters, *keys)
    if value is not None:
        return value
    categorical = filters.get("categorical")
    if isinstance(categorical, Mapping):
        return _first_present(categorical, *keys)
    return None


def _include_unknown(filters: Mapping[str, Any], *keys: str) -> bool:
    lookup_keys = [str(key).replace(" ", "_") for key in keys]
    include_unknown = filters.get("include_unknown")
    if isinstance(include_unknown, Mapping):
        for key in lookup_keys:
            if key in include_unknown:
                return _coerce_bool(include_unknown[key], default=True)
    for key in lookup_keys:
        flat_key = f"include_unknown_{key}"
        if flat_key in filters:
            return _coerce_bool(filters[flat_key], default=True)
    return True


def _coerce_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    text = _normalize_text(value)
    if text in {"true", "1", "yes", "y", "on"}:
        return True
    if text in {"false", "0", "no", "n", "off"}:
        return False
    return default


def _first_present(values: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in values:
            value = values[key]
            if value is not None:
                return value
    return None


def _coerce_range(value: Any) -> Optional[tuple[Optional[float], Optional[float]]]:
    if value is None:
        return None
    if isinstance(value, Mapping):
        low = _safe_number(value.get("min"))
        high = _safe_number(value.get("max"))
    else:
        values = _as_list(value)
        if len(values) != 2:
            return None
        low = _safe_number(values[0])
        high = _safe_number(values[1])
    if low is None and high is None:
        return None
    return low, high


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (str, bytes)):
        return [value]
    if isinstance(value, Iterable):
        return list(value)
    return [value]


def _normalize_price_type(price_type: str) -> str:
    value = _normalize_text(price_type)
    if value in {"price / m²", "price / m2", "price per m2", "price_per_m2"}:
        return "price_per_m2"
    if value in {"price / room", "price per room", "price_per_room"}:
        return "price_per_room"
    return "price"


def _normalize_roof_series(values: pd.Series) -> pd.Series:
    def normalize(value: Any) -> Optional[bool]:
        if pd.isna(value):
            return None
        if isinstance(value, bool):
            return value
        text = _normalize_text(value)
        if text in {"true", "t", "yes", "y", "1", "כן"}:
            return True
        if text in {"false", "f", "no", "n", "0", "לא"}:
            return False
        return None

    return values.map(normalize)


def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, bytes)):
        try:
            is_missing = pd.isna(value)
        except (TypeError, ValueError):
            is_missing = False
        try:
            if not hasattr(is_missing, "__len__") and bool(is_missing):
                return ""
        except (TypeError, ValueError):
            pass
    return str(value).strip().casefold()


def _normalize_gush_id(value: Any) -> Optional[int | str]:
    numeric = _safe_number(value)
    if numeric is None:
        text = _normalize_text(value)
        return text or None
    if float(numeric).is_integer():
        return int(numeric)
    return str(numeric)


def _safe_number(value: Any) -> Optional[float]:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric):
        return None
    return numeric


def _empty_sp500() -> pd.DataFrame:
    return pd.DataFrame(columns=["Year", "date", "PriceUsed", "story"])


@lru_cache(maxsize=1)
def _load_sp500_data() -> pd.DataFrame:
    path = Path(__file__).resolve().parents[2] / "data" / "metadata" / "sp500_shekels.csv"
    try:
        frame = pd.read_csv(path)
    except (FileNotFoundError, OSError, ValueError) as exc:
        raise CalculationServiceError("S&P 500 metadata could not be loaded.") from exc

    if "Year" not in frame.columns or "index_shekels" not in frame.columns:
        raise CalculationServiceError("S&P 500 metadata is not in the expected format.")
    frame = frame.copy()
    frame["Year"] = pd.to_numeric(frame["Year"], errors="coerce").astype("Int64")
    frame["index_shekels"] = pd.to_numeric(frame["index_shekels"], errors="coerce")
    return frame.dropna(subset=["Year", "index_shekels"])
