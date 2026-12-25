"""Apply the reviewed MCP evidence to a new copy of the December 2026 crosswalk."""
import argparse
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from apply_nadlan_crosswalk import REPORT, load_rows, normalize, PARCEL, ARCHIVE, FLOOR, STREET
from build_over_national import street_key
from enrich_national_locations import BASIS, write_snapshot
from fetch_nadlan_crosswalk import checksum

FILE = REPORT / 'mcp_additions.csv'
DIGEST = '0cf9ee71c449736ca7a036b5f9bcdd4bd3608ee9ee5586ade55b6a1006a4ef01'
INFERRED = 'nadlan_street_house'


def fill(df, i, item, totals):
    row = df.loc[i]
    address, floor, text = (item[k] for k in ('address', 'floor', 'description'))
    if not (row.source_id == item['source_id'] and row.city == item['city']
            and row.GUSH == item['GUSH'] and re.fullmatch(r'[1-9]\d*-[1-9]\d*-[1-9]\d*', row.GUSH)
            and row.sale_portion == 1 and row.location_basis != 'strict_transaction'
            and str(row.date) == item['date'] and row.deal_amount == int(item['amount'])):
        raise ValueError('Incompatible sale ' + item['source_id'])
    for c in ('area', 'rooms'):
        if (pd.isna(row[c]) if not item[c] else row[c] == float(item[c])):
            continue
        raise ValueError('Changed sale characteristics ' + item['source_id'])
    if (not any((address, floor, text)) or (floor and text)
            or any(bool(item[k]) != bool(item[k + '_source']) for k in ('address', 'floor', 'description'))):
        raise ValueError('Inconsistent evidence')
    flags = [f for f in row.quality_flags.split(';') if f]
    if address:
        if pd.notna(row.FULLADRESS) or pd.notna(row.address_evidence):
            raise ValueError('Address already present')
        street, house = address.rsplit(' ', 1)
        if not re.fullmatch(r'[1-9]\d*[א-תA-Za-z]?', house):
            raise ValueError('Invalid house number')
        if pd.notna(row.street):
            if street_key(row.street) != normalize(row.city, address)[0]:
                raise ValueError('Street mismatch')
            street = row.street
            totals['previous_street'] += 1
        evidence = item['address_source']
        inferred = evidence.startswith('Nadlan LaAm') and 'NadlanGov v1 via MCP' not in evidence
        units = re.search(r' (\d+) units', evidence)
        if inferred and (STREET not in flags or not units or int(units[1]) < 2):
            raise ValueError('Insufficient street evidence')
        basis = INFERRED if inferred else ARCHIVE
        df.at[i, 'street'] = street
        df.at[i, 'FULLADRESS'] = f'{street} {house}, {row.city}'
        df.at[i, 'address_evidence'] = evidence
        df.at[i, 'location_basis'] = basis
        df.at[i, 'location_reference_id'] = basis + ':' + (row.GUSH if inferred else row.source_id)
        flags = [f for f in flags if f not in ('missing_address', STREET)] + [basis]
        totals['address'] += 1
        totals[basis] += 1
    if floor or text:
        if pd.notna(row.floor) or pd.notna(row.floor_text) or pd.notna(row.floor_evidence):
            raise ValueError('Floor already present')
        flags = [f for f in flags if f != 'missing_floor']
        if floor:
            if not -5 <= float(floor) <= 120:
                raise ValueError('Invalid floor')
            df.at[i, 'floor'] = float(floor)
            df.at[i, 'floor_evidence'] = item['floor_source']
            flags.append(FLOOR)
            totals['floor'] += 1
        else:
            df.at[i, 'floor_text'] = text
            df.at[i, 'floor_evidence'] = item['description_source']
            flags.append('floor_text')
            totals['description'] += 1
        totals['floor_existing_address' if floor else 'text_existing_address'] += int(pd.notna(row.FULLADRESS))
    df.at[i, 'quality_flags'] = ';'.join(flags)
    totals['changed'] += 1


def build(source, target):
    m = json.loads((source / 'manifest.json').read_text())
    if ('mcp_review' in m or m['crosswalk']['addresses']['version'] != 285
            or m['source']['version'] != 5 or checksum(FILE) != DIGEST):
        raise ValueError('Unexpected snapshot or evidence file')
    evidence = load_rows(FILE)
    totals = Counter()
    m['mcp_review'] = dict(generated_at=datetime.now(timezone.utc).isoformat(), totals=totals,
                           evidence=FILE.name, sha256=DIGEST, parent_sha256=checksum(source / 'manifest.json'))
    m['location_policy'][INFERRED] = ('Inferred house on a multi-address parcel. Positive unit street, '
        'one house on that street and two or more corroborating units. No competing house on the street.')
    m['location_policy']['floor_text'] = 'Reported floor description without an unambiguous numeric floor.'

    def enrich(city, record, df):
        for i in df.index[df.source_id.isin(evidence)]:
            fill(df, i, evidence.pop(df.at[i, 'source_id']), totals)

    write_snapshot(source, target, m, enrich, [BASIS, PARCEL, ARCHIVE, INFERRED])
    if evidence:
        raise ValueError(f'{len(evidence)} evidence rows not applied')
    print(dict(totals), flush=True)


def compare(source, target):
    before, after = [json.loads((p / 'manifest.json').read_text()) for p in (source, target)]
    assert before['cities'].keys() == after['cities'].keys()
    for name in ['generated_at', 'dataset_id', 'total_city_rows', 'crosswalk']:
        assert before[name] == after[name]
    mutable = ['street', 'FULLADRESS', 'floor', 'floor_text', 'address_evidence', 'floor_evidence',
               'location_basis', 'location_reference_id', 'quality_flags']
    ids = load_rows(FILE)
    seen = set()
    counts = Counter()
    for city, record in before['cities'].items():
        path = Path('cities') / record['file']
        a, b = pq.read_table(source / path), pq.read_table(target / path)
        assert a.num_rows == b.num_rows == record['rows'] and a.column_names == b.column_names
        for col in set(a.column_names) - set(mutable):
            assert a[col].equals(b[col]), (city, col)
        x = a.select(mutable).to_pandas(ignore_metadata=True)
        y = b.select(mutable + ['source_id', 'sale_portion']).to_pandas(ignore_metadata=True)
        addr = x.FULLADRESS.isna() & y.FULLADRESS.notna()
        floor = x.floor.isna() & y.floor.notna()
        desc = x.floor_text.isna() & y.floor_text.notna()
        changed = addr | floor | desc
        assert not (floor & desc).any()
        assert not (y.floor.notna() & y.floor_text.notna()).any()
        assert y.sale_portion[changed].eq(1).all()
        assert not x.location_basis[changed].eq('strict_transaction').any()
        assert not y.quality_flags[addr].str.contains('missing_address|gazetteer_street').any()
        assert not y.quality_flags[floor | desc].str.contains('missing_floor').any()
        assert y.floor_evidence[floor | desc].notna().all() and y.address_evidence[addr].notna().all()
        for col in mutable:
            keep = ~changed
            if col not in ('location_basis', 'location_reference_id', 'quality_flags'):
                keep = keep | x[col].notna()
            assert x.loc[keep, col].equals(y.loc[keep, col]), (city, col)
        seen.update(y.source_id[changed])
        counts.update(rows=len(y), address=int(addr.sum()), floor=int(floor.sum()), description=int(desc.sum()),
                      changed=int(changed.sum()))
        cov = after['cities'][city]['coverage']
        assert y.FULLADRESS.isna().sum() == cov['missing_address']
        assert y.floor.isna().sum() == cov['missing_floor']
        assert y.floor_text.notna().sum() == cov['floor_text']
    assert seen == set(ids) and len(ids) == counts['changed']
    assert counts.pop('rows') == before['total_city_rows']
    assert all(after['mcp_review']['totals'][k] == v for k, v in counts.items())
    print('PASS:', len(before['cities']), 'cities', before['total_city_rows'], 'reports', dict(counts))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    if not args.verify_only:
        build(args.source, args.target)
    compare(args.source, args.target)
