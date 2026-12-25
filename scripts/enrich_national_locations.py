"""Audit and enrich a finished national snapshot without modifying it.

.venv/bin/python scripts/enrich_national_locations.py data_over_national data_over_national_enriched
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from build_over_national import GOVMAP, GOVMAP_SOURCE, RAW, REFERENCE_BASES, local_path, parse_floor, street_key

KEY = ['gush', 'chelka', 'deal_date', 'deal_amount']
BASIS = 'govmap_parcel_deal'


def tax_rows(version_number):
    versions = json.loads((RAW / 'metadata/versions.json').read_text())
    version = next(v for v in versions if v['version_number'] == version_number)
    inventory = {f['url']: f for f in json.loads((RAW / 'download_manifest.json').read_text())['files']}
    frames = []
    for resource in version['resources']:
        path = local_path(resource)
        info = inventory[resource['download_url']]
        if hashlib.sha256(path.read_bytes()).hexdigest() != info['sha256']:
            raise ValueError(f'Checksum mismatch: {path}')
        frame = pd.read_csv(path, usecols=KEY + ['settlement_code', 'portion', 'sub_chelka', 'asset_area', 'room_num'])
        if len(frame) != info['rows']:
            raise ValueError(f'Row count mismatch: {path}')
        frame['file'] = path.name
        frame['line'] = frame.index + 2
        frames.append(frame)
    raw = pd.concat(frames, ignore_index=True)
    raw['deal_date'] = pd.to_datetime(raw.deal_date, format='%d/%m/%Y', errors='coerce')
    return raw


def candidates(raw, gov):
    # Count competitors before filtering on share, property type, address or floor.
    unique = ~raw.duplicated(KEY, keep=False)
    sales = raw.loc[unique & raw.portion.eq(1) & raw.settlement_code.gt(0) & raw.asset_area.gt(1)
                    & raw.room_num.gt(0) & raw.deal_date.notna() & raw.gush.gt(0) & raw.chelka.gt(0)]
    hits = sales.merge(gov.drop_duplicates(KEY, keep=False), on=KEY, validate='one_to_one')
    hits = hits.loc[hits.settlement_code.eq(hits.settlementId) & hits.asset_area.eq(hits.assetArea)
                    & hits.room_num.eq(hits.assetRoomNum)].copy()
    # Never reconcile two different positive unit IDs by price and date alone.
    hits['parcel_only'] = hits.sub_chelka.eq(0) & hits.subParcelNum.gt(0)
    hits = hits.loc[hits.parcel_only | hits.sub_chelka.eq(hits.subParcelNum)].copy()
    hits.index = hits.file + ':' + hits.line.astype(str)
    if not hits.index.is_unique:
        raise ValueError('Duplicate source IDs')
    hits['street'] = hits.streetNameHeb.astype('string').str.strip().replace('', pd.NA)
    hits['house'] = hits.houseNum.where(hits.houseNum.gt(0)).astype('Int64').astype('string')
    text = hits.floorNo.astype('string').str.strip()
    # Some source entries are just punctuation, 'unknown', or listing notes.
    meaningful = text.str.contains(r'[א-ת0-9]', na=False) & ~text.str.contains(
        r'^(?:אין|לא ידוע|ללא|חסר)$|מרפס|מחסן|דיר[הת]', na=False)
    hits['floor_text'] = text.where(meaningful)
    hits['floor'] = hits.floor_text.map({v: parse_floor(v) for v in hits.floor_text.dropna().unique()})
    hits['floor'] = pd.to_numeric(hits.floor, errors='coerce').where(lambda x: x.between(-5, 120))
    return hits[['street', 'house', 'floor', 'floor_text', 'parcel_only', 'objectId']]


def fill_locations(df, hits):
    """Only add missing values, retaining original transaction IDs and numeric semantics."""
    df['floor_text'] = pd.Series(pd.NA, dtype='string', index=df.index)
    df['govmap_object_id'] = pd.Series(pd.NA, dtype='string', index=df.index)
    missing = df.FULLADRESS.isna() | df.floor.isna()
    rows = df.loc[missing & df.sale_portion.eq(1)]
    h = hits.reindex(rows.source_id).set_axis(rows.index).dropna(subset=['objectId'])
    if h.empty:
        return
    # Use the snapshot's existing spelling, including when validating a known address.
    names = {street_key(s): s for s in df.street.dropna().unique()}
    h['street'] = h.street.map(lambda s: names.setdefault(street_key(s), s), na_action='ignore').astype('string')
    addr = h.street + ' ' + h.house + ', ' + rows.city.loc[h.index]
    old = rows.loc[h.index]
    compatible = (old.FULLADRESS.isna() | addr.isna() | old.FULLADRESS.eq(addr))
    compatible &= old.street.isna() | h.street.isna() | old.street.eq(h.street)
    compatible &= old.floor.isna() | h.floor.isna() | old.floor.eq(h.floor)
    add_address = compatible & old.FULLADRESS.isna() & addr.notna()
    add_floor = compatible & old.floor.isna() & h.floor.notna()
    describe = compatible & old.floor.isna() & h.floor.isna() & h.floor_text.notna()
    changed = add_address | add_floor | describe
    idx = h.index[changed]
    if idx.empty:
        return
    df.loc[idx, 'govmap_object_id'] = h.loc[idx, 'objectId']
    for mask, col, values in [(add_address, 'street', h.street), (add_address, 'FULLADRESS', addr),
                              (add_floor, 'floor', h.floor), (describe, 'floor_text', h.floor_text)]:
        selected = h.index[mask]
        df.loc[selected, col] = values.loc[selected]
    # Retain the original address basis if only a floor was added.
    linked = h.index[add_address | (changed & old.location_basis.eq('unmatched'))]
    df.loc[linked, 'location_basis'] = h.parcel_only.loc[linked].map({True: BASIS, False: 'govmap_transaction'})
    df.loc[linked, 'location_reference_id'] = 'govmap:object:' + h.objectId.loc[linked]
    flags = []
    for i in idx:
        parts = [f for f in df.at[i, 'quality_flags'].split(';') if f]
        if add_address.at[i] and 'missing_address' in parts:
            parts.remove('missing_address')
        if (add_floor.at[i] or describe.at[i]) and 'missing_floor' in parts:
            parts.remove('missing_floor')
        if describe.at[i]:
            parts.append('floor_text')
        if h.at[i, 'parcel_only']:
            parts.append(BASIS)
        flags.append(';'.join(parts))
    df.loc[idx, 'quality_flags'] = flags


def build(source: Path, target: Path):
    if target.exists() or source.resolve() in target.resolve().parents:
        raise ValueError('Choose a new directory outside the source snapshot.')
    manifest = json.loads((source / 'manifest.json').read_text())
    legacy = dict(GOVMAP_SOURCE, url='https://www.over.org.il/versions/13e7d99a-1991-48ef-b382-3c3895aa7b04')
    sources = manifest['source'].get('enrichment_sources', [])
    if not any(item in sources for item in (legacy, GOVMAP_SOURCE)) or 'location_enrichment' in manifest:
        raise ValueError('Expected an original national snapshot with matching GovMap version.')
    sources[:] = [GOVMAP_SOURCE if item == legacy else item for item in sources]
    raw = tax_rows(manifest['source']['version'])
    gov = pd.read_parquet(GOVMAP, columns=['gushNum', 'parcelNum', 'dealDate', 'dealAmount', 'subParcelNum',
        'streetNameHeb', 'houseNum', 'floorNo', 'settlementId', 'assetArea', 'assetRoomNum', 'objectId'])
    gov = gov.rename(columns=dict(zip(['gushNum', 'parcelNum', 'dealDate', 'dealAmount'], KEY)))
    gov['deal_date'] = gov.deal_date.dt.tz_convert('Asia/Jerusalem').dt.tz_localize(None).dt.normalize()
    hits = candidates(raw, gov)
    print('Raw rows:', len(raw), 'GovMap rows:', len(gov), 'unique compatible full sales:', len(hits), flush=True)
    parcels = gov.groupby(['gush', 'chelka']).houseNum.count()
    parcels.index = parcels.index.map(lambda pair: f'{pair[0]}-{pair[1]}')
    del raw, gov

    totals = {'all': Counter(), 'full': Counter()}

    def enrich(city, record, df):
        missing_addr, missing_floor = df.FULLADRESS.isna(), df.floor.isna()
        counts = df.GUSH[missing_addr].str.rsplit('-', n=1).str[0].map(parcels)
        fill_locations(df, hits)
        for name, mask in [('all', pd.Series(True, index=df.index)), ('full', df.sale_portion.eq(1))]:
            subset = counts[mask.loc[counts.index]]
            totals[name].update(rows=int(mask.sum()), missing_address=len(subset),
                absent_parcel=int(subset.isna().sum()), parcel_without_address=int(subset.eq(0).sum()),
                missing_floor=int((mask & missing_floor).sum()),
                address_without_floor=int((mask & ~missing_addr & missing_floor).sum()),
                added_address=int((mask & missing_addr & df.FULLADRESS.notna()).sum()),
                added_floor=int((mask & missing_floor & df.floor.notna()).sum()),
                added_floor_existing_address=int((mask & ~missing_addr & missing_floor & df.floor.notna()).sum()),
                floor_text=int((mask & df.floor_text.notna()).sum()),
                text_existing_address=int((mask & ~missing_addr & df.floor_text.notna()).sum()),
                changed=int((mask & df.govmap_object_id.notna()).sum()))
    # Keep the base snapshot's timestamp and row order for the budget point index.
    manifest['location_enrichment'] = {'generated_at': datetime.now(timezone.utc).isoformat(), 'counts': totals}
    manifest['location_policy'][BASIS] = ('Full sale, unique parcel/date/amount in both raw sources, matching '
        'settlement code, area and rooms. Tax unit absent. Inferred, not a verified unit match.')
    manifest['location_policy']['floor_text'] = 'GovMap floor description without a usable single numeric floor.'
    write_snapshot(source, target, manifest, enrich, [BASIS])
    print(json.dumps(totals, indent=2))


def write_snapshot(source, target, manifest, enrich, extra_bases):
    if target.exists() or source.resolve() in target.resolve().parents:
        raise ValueError('Choose a new directory outside the source snapshot.')
    target.mkdir(parents=True)
    (target / 'cities').mkdir()
    meta = target / 'metadata'
    shutil.copytree(source / 'metadata', meta)
    if (source / 'street_spelling_merges.json').exists():
        shutil.copy2(source / 'street_spelling_merges.json', target)
    desc = pd.read_parquet(meta / 'gush_descriptions.parquet')
    reports, lookups = [], []
    for city, record in manifest['cities'].items():
        df = pd.read_parquet(source / 'cities' / record['file'])
        missing_street = df.street.isna()
        enrich(city, record, df)
        cov = record['coverage']
        cov.update(missing_address=int(df.FULLADRESS.isna().sum()), missing_floor=int(df.floor.isna().sum()),
                   floor_text=int(df.floor_text.notna().sum()), location_basis=df.location_basis.value_counts().to_dict(),
                   reference_linked_transactions=int(df.location_basis.isin(REFERENCE_BASES + extra_bases).sum()))
        reports.append({'city': city, **{k: v for k, v in cov.items() if k != 'location_basis'}})
        streets = df.dropna(subset=['Gush', 'street'])[['city', 'street', 'Gush']]
        lookups.append(streets.drop_duplicates())
        if (missing_street & df.street.notna()).any():
            popular = streets.groupby('Gush').street.agg(lambda x: x.value_counts().index[0])
            mask = desc.city.eq(city)
            desc.loc[mask, 'street'] = desc.loc[mask, 'Gush'].map(popular)
        df.to_parquet(target / 'cities' / record['file'], index=False, compression='zstd')

    lookup = pd.concat(lookups, ignore_index=True)
    lookup.to_parquet(meta / 'unique_gush_streets.parquet', index=False)
    desc.to_parquet(meta / 'gush_descriptions.parquet', index=False)
    manifest['metadata']['unique_gush_streets']['rows'] = len(lookup)
    for filename, value in [('import_report.json', reports), ('manifest.json', manifest)]:
        (target / filename).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    build(args.source, args.target)
