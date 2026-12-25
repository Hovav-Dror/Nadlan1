"""Offline, retrospective screen. Run .venv/bin/python -B scripts/audit_sale_prices.py
from the project root. Writes reports and optionally a price review index, never edits sales.
"""
from __future__ import annotations

import argparse
import gzip
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.services.calculations import plausible_area, with_sale_prices

COLUMNS = ['city', 'source_id', 'date', 'GUSH', 'Gush', 'stat_area', 'area', 'rooms',
           'building age', 'apt type', 'deal_amount', 'declared_amount', 'sale_portion', 'price_millions']
MIN_SALES = 8
WINDOW = 365


def peers(df, targets):
    """Same city, block, type, new/older category, other parcels only.
    Enumerate the date window in batches. No target amount is used to choose peers.
    """
    area, rooms, amount = (df[c].to_numpy(float) for c in ['area', 'rooms', 'deal_amount'])
    day = pd.to_datetime(df.date).to_numpy(dtype='datetime64[D]').astype('int64')
    parcel = df.GUSH.str.extract(r'^([1-9]\d*-[1-9]\d*)-\d+$', expand=False)
    parcel_id = pd.factorize(parcel)[0]
    age = df['building age']
    usable = (plausible_area(df.area, df.rooms) & df.rooms.between(.5, 19)
              & df.Gush.gt(0) & parcel.notna() & df.date.notna() & df['apt type'].notna()
              & age.between(-10, 250))
    # One full-sale reference per parcel and day. Use median prices across
    # those references, keeping the test record's entire parcel out.
    group = df.groupby(['Gush', 'apt type', age.le(2)], observed=True).ngroup()
    key = group.fillna(-1).to_numpy('int64') * 1_000_000 + day
    refs = usable & df.sale_portion.eq(1) & df.deal_amount.gt(0)
    order = np.flatnonzero(refs)
    order = order[np.argsort(key[order], kind='stable')]
    keys = key[order]
    rows = np.flatnonzero(usable & targets)
    low = np.searchsorted(keys, key[rows] - WINDOW)
    high = np.searchsorted(keys, key[rows] + WINDOW, side='right')
    counts = high - low
    ends = counts.cumsum()
    output = []
    start = 0
    while start < len(rows):
        stop = max(start + 1, np.searchsorted(ends, ends[start] + 500_000, side='right'))
        part = slice(start, stop)
        start = stop
        left = np.repeat(rows[part], counts[part])
        bases = low[part] - (ends[part] - counts[part]) + (ends[part.start] - counts[part.start])
        right = order[np.arange(len(left)) + np.repeat(bases, counts[part])]
        match = ((parcel_id[left] != parcel_id[right]) & (abs(rooms[left] - rooms[right]) <= .5)
                 & (abs(area[left] - area[right]) <= .20 * area[left]))
        if not match.any():
            continue
        i, j = left[match], right[match]
        pairs = pd.DataFrame(dict(target=i, parcel=parcel_id[j], date=day[j],
                                  total=amount[j], sqm=amount[j] / area[j]))
        # Aggregate simultaneous sales before counting independent parcel-days.
        by_day = pairs.groupby(['target', 'parcel', 'date'], sort=False)[['total','sqm']].median().reset_index()
        by_target = by_day.groupby('target', sort=False)
        stats = by_target.agg(n=('sqm','size'), parcels=('parcel','nunique'),
                              median_ils=('total','median'), median_sqm=('sqm','median'))
        quartiles = by_target.sqm.quantile([.25, .75]).unstack()
        stats['spread'] = quartiles[.75] / quartiles[.25]
        output.append(stats)
    columns = ['n', 'parcels', 'median_ils', 'median_sqm', 'spread']
    return (pd.concat(output) if output else pd.DataFrame(columns=columns, dtype=float)).reindex(df.index)


def audit(df):
    df = df.reset_index(drop=True)
    full = df.sale_portion.eq(1)
    partial = df.sale_portion.between(0, 1, inclusive='neither')
    # Evaluate the original share rule, independently of any prior review index.
    excluded = with_sale_prices(df.drop(columns='source_id')).price_exclusion.notna()
    parcel = df.GUSH.str.rsplit('-', n=1).str[0]
    same_day = pd.DataFrame({'parcel': parcel, 'day': df.date}).duplicated(keep=False)
    stats = peers(df, full | excluded)
    # A concentrated set of token prices can otherwise label ordinary sales as expensive.
    enough = (stats.n.ge(MIN_SALES) & stats.parcels.ge(4) & stats.spread.le(1.5)
              & stats.median_sqm.between(2_000, 250_000))
    total_ratio = df.deal_amount / stats.median_ils
    unit_ratio = (df.deal_amount / df.area) / stats.median_sqm
    low = full & enough & total_ratio.lt(.2) & unit_ratio.lt(.2)
    high = full & enough & total_ratio.gt(5) & unit_ratio.gt(5)
    declared_near = (df.declared_amount.div(stats.median_ils).between(.75, 1.25)
                     & (df.declared_amount / df.area / stats.median_sqm).between(.75, 1.25))
    flags = {}
    for pct in (15, 25, 35):
        near = (total_ratio.sub(1).abs().le(pct/100) & unit_ratio.sub(1).abs().le(pct/100))
        flags[f'near_{pct}'] = excluded & enough & near
        flags[f'alone_near_{pct}'] = flags[f'near_{pct}'] & ~same_day
    absolute = full & ((df.deal_amount.gt(50_000_000)) | (df.deal_amount.lt(50_000)))
    masks = dict(full=full, partial=partial, excluded=excluded, excluded_with_peers=excluded & enough,
                 high_declared_near=high & declared_near, low_declared_near=low & declared_near,
                 full_with_peers=full & enough, full_high=high, full_low=low, full_absolute=absolute,
                 full_absolute_no_peers=absolute & ~enough, **flags)
    counts = Counter({key:int(mask.sum()) for key, mask in masks.items()})
    counts['rows'] = len(df)
    review = excluded | low | high | absolute
    evidence = df.loc[review, ['source_id','city','date','GUSH','apt type','rooms','area',
                               'deal_amount','declared_amount','sale_portion']].join(stats)
    evidence['declared_near'] = (enough & declared_near)[review]
    evidence['same_parcel_day'] = same_day[review]
    evidence['sufficient_peers'] = enough[review]
    evidence['status'] = np.select(
        [x[review] for x in [low, high, full, ~enough, flags['alone_near_25'], flags['near_25']]],
        ['full_low','full_high','full_absolute_only','partial_insufficient','partial_near','partial_near_multiple'],
        default='partial_outside')
    return counts, evidence


def check_legacy(review, folder):
    """Compare to the older snapshot, which may share an upstream source."""
    cities = json.loads((folder/'manifest.json').read_text())['cities']
    candidates = review[review.status.eq('partial_near') & ~review.GUSH.str.endswith('-0')].copy()
    candidates['date'] = pd.to_datetime(candidates.date)
    matched = []
    for city, group in candidates.groupby('city'):
        if city not in cities:
            continue
        old = pd.read_parquet(folder/'cities'/cities[city]['file'],
                              columns=['GUSH','date','area','rooms','price_millions'])
        old['date'] = pd.to_datetime(old.date)
        keys = ['GUSH','date']
        unique = old[~old.duplicated(keys, keep=False)]
        pairs = group.merge(unique, on=keys, suffixes=('', '_old'), validate='one_to_one')
        matched.append(pairs[pairs.area.sub(pairs.area_old).abs().le(.5) & pairs.rooms.eq(pairs.rooms_old)])
    if not matched:
        return pd.DataFrame(columns=['source_id','legacy_ils','reported_agrees','divided_agrees'])
    pairs = pd.concat(matched, ignore_index=True)
    pairs['legacy_ils'] = pairs.price_millions * 1e6
    pairs['reported_agrees'] = (pairs.deal_amount - pairs.legacy_ils).abs().le(1000)
    pairs['divided_agrees'] = (pairs.deal_amount / pairs.sale_portion - pairs.legacy_ils).abs().le(1000)
    return pairs[['source_id','city','date','GUSH','area','rooms','sale_portion','deal_amount',
                  'legacy_ils','reported_agrees','divided_agrees']]


def build_price_index(review, legacy, target):
    """Freeze only actionable results. The index contains no imputed prices."""
    full = review.status.isin(['full_high', 'full_low'])
    conflicts = legacy.loc[~legacy.reported_agrees, 'source_id']
    partial = review.status.eq('partial_near') & ~review.source_id.isin(conflicts)
    selected = review.loc[full | partial].copy()
    assert selected.source_id.is_unique and selected.sufficient_peers.all()
    assert not review.loc[partial, 'same_parcel_day'].any()
    selected['n'] = selected.n.astype(int)
    fields = ['source_id', 'date', 'area', 'rooms', 'sale_portion', 'deal_amount',
              'declared_amount', 'status', 'declared_near', 'n', 'median_ils']
    csv = selected[fields].sort_values('source_id').to_csv(index=False, float_format='%.12g')
    target.write_bytes(gzip.compress(csv.encode(), mtime=0))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=ROOT/'data_over_national_mcp')
    parser.add_argument('--legacy', type=Path, default=ROOT/'data')
    parser.add_argument('--output', type=Path, default=ROOT/'reports'/'price_audit')
    parser.add_argument('--index', type=Path, help='Optional application price_reviews.csv.gz output')
    args = parser.parse_args()
    manifest = json.loads((args.data/'manifest.json').read_text())
    totals, selected = Counter(), []
    for record in manifest['cities'].values():
        df = pd.read_parquet(args.data/'cities'/record['file'], columns=COLUMNS)
        assert len(df) == record['rows'] and df.source_id.is_unique and df.source_id.notna().all()
        counts, rows = audit(df)
        totals.update(counts)
        if len(rows):
            selected.append(rows)
    assert totals['rows'] == manifest['total_city_rows']
    review = pd.concat(selected, ignore_index=True)
    assert review.source_id.is_unique
    assert totals['excluded'] == review.status.str.startswith('partial_').sum()
    args.output.mkdir(exist_ok=True, parents=True)
    review.to_csv(args.output/'review.csv', index=False, encoding='utf-8-sig', float_format='%.10g')
    legacy = check_legacy(review, args.legacy)
    legacy.to_csv(args.output/'legacy.csv', index=False, encoding='utf-8-sig', float_format='%.10g')
    if args.index:
        build_price_index(review, legacy, args.index)
    summary = dict(dataset=manifest['dataset_id'], snapshot=args.data.name, cities=len(manifest['cities']),
                   counts=dict(totals), status=review.status.value_counts().to_dict())
    text = json.dumps(summary, indent=2, ensure_ascii=False)
    (args.output/'summary.json').write_text(text+'\n')
    print(text)


if __name__ == '__main__':
    main()
