"""Publish the reviewed national snapshot with independent address and floor labels."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from build_over_national import GOVMAP, parse_floor


def sale_floors():
    # Same address and uniqueness rules as build_over_national.load_govmap,
    # without loading geometry, parcel groups or all source strings at once.
    keys = ['gushNum', 'parcelNum', 'subParcelNum', 'dealDate', 'dealAmount']
    parts = []
    for batch in pq.ParquetFile(GOVMAP).iter_batches(columns=keys + ['streetNameHeb', 'houseNum', 'floorNo']):
        g = batch.to_pandas()
        rows = g.loc[g.gushNum.gt(0) & g.parcelNum.gt(0) & g.subParcelNum.gt(0) &
                     g.houseNum.gt(0) & g.streetNameHeb.fillna('').str.strip().ne(''), keys + ['floorNo']].copy()
        rows['dealDate'] = rows.dealDate.dt.tz_convert('Asia/Jerusalem').dt.date
        rows['floorNo'] = rows.floorNo.map({s: parse_floor(s) for s in rows.floorNo.dropna().unique()})
        parts.append(rows)
    sales = pd.concat(parts, ignore_index=True).drop_duplicates(keys, keep=False)
    return pd.MultiIndex.from_frame(sales[sales.floorNo.between(-5, 120)])


def classify(df, original, exact):
    if not df.source_id.equals(original.source_id):
        raise ValueError("Original and reviewed row order differ")
    unit = df.GUSH.astype(str).str.fullmatch(r'[1-9]\d*-[1-9]\d*-[1-9]\d*', na=False)
    has_address = df.FULLADRESS.notna()
    has_floor = df.floor.notna() | df.floor_text.notna()
    address_match = df.verified_FULLADRESS.notna() | df.location_basis.isin(
        ['govmap_transaction', 'archive_address', 'strict_transaction'])
    # The original GovMap import could fill a floor from another sale even
    # when the address matched this sale. Replay its unique sale lookup.
    floor_match = df.verified_floor.notna() & df.verified_floor.eq(df.floor)
    probe = df.loc[unit & df.floor.notna() & ~floor_match,
                   ['GUSH', 'date', 'deal_amount', 'floor']].copy()
    if not probe.empty:
        codes = probe.pop('GUSH').str.split('-', expand=True).astype('int64')
        probe['date'] = pd.to_datetime(probe.date).dt.date
        probe = pd.concat([codes, probe], axis=1)
        floor_match.loc[probe.index] = exact.get_indexer(pd.MultiIndex.from_frame(probe)) >= 0
    added = original.floor.isna() & has_floor
    floor_match |= df.floor_evidence.notna() | (added & df.govmap_object_id.notna())
    # A zero subparcel never identifies an apartment, even on a unique sale.
    return {
        'address_status': np.select([has_address & unit & address_match, has_address, df.street.notna()],
                                    ['transaction', 'estimated', 'street_only'], default='missing'),
        'floor_status': np.select([has_floor & unit & floor_match, has_floor],
                                  ['transaction', 'estimated'], default='missing'),
    }


def build(original, reviewed, target):
    manifest = json.loads((reviewed / 'manifest.json').read_text())
    if not manifest.get('mcp_review') or manifest.get('location_release') or target.exists():
        raise ValueError('Expected the MCP snapshot and a new output directory')
    exact = sale_floors()
    print('Unique sale floors', len(exact), flush=True)
    target.mkdir()
    (target / 'cities').mkdir()
    shutil.copytree(reviewed / 'metadata', target / 'metadata')
    for name in ['import_report.json', 'street_spelling_merges.json']:
        shutil.copy2(reviewed / name, target / name)
    totals = {scope: Counter() for scope in ('all', 'whole')}
    for city in manifest['cities'].values():
        path = Path('cities') / city['file']
        table = pq.read_table(reviewed / path)
        df = table.to_pandas()
        old = pd.read_parquet(original / path, columns=['source_id', 'floor', 'FULLADRESS'])
        statuses = classify(df, old, exact)
        for key, values in statuses.items():
            table = table.append_column(key, pa.array(values))
        city['coverage'].update(estimated_address=int((statuses['address_status'] == 'estimated').sum()),
                                estimated_floor=int((statuses['floor_status'] == 'estimated').sum()))
        pq.write_table(table, target / path, compression='zstd')
        saved = pq.read_table(target / path)
        if not saved.equals(table):
            raise ValueError(f'Round trip failed for {path}')
        for scope, mask in [('all', np.ones(len(df), dtype=bool)), ('whole', df.sale_portion.eq(1))]:
            counts = totals[scope]
            counts['rows'] += int(mask.sum())
            for key, values in statuses.items():
                counts.update(key + '_' + k for k in values[mask])
            counts.update(added_address=int((mask & old.FULLADRESS.isna() & df.FULLADRESS.notna()).sum()),
                          added_floor=int((mask & old.floor.isna() & df.floor.notna()).sum()),
                          descriptions=int((mask & df.floor_text.notna()).sum()))
    if totals['all']['rows'] != manifest['total_city_rows']:
        raise ValueError('Incomplete release')
    manifest['location_release'] = {
        'id': 'national-mcp-20261225-v1', 'counts': totals,
        'parent_sha256': hashlib.sha256((reviewed / 'manifest.json').read_bytes()).hexdigest(),
    }
    (target / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print(totals)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ['original', 'reviewed', 'target']:
        parser.add_argument(arg, type=Path)
    build(**vars(parser.parse_args()))
