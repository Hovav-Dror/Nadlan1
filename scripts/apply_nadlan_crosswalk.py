"""Audit all reports and build a separate snapshot with additive, traceable fills."""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import pandas as pd

from build_over_national import ROOT, GOVMAP_SOURCE, street_key
from enrich_national_locations import BASIS, write_snapshot
from fetch_nadlan_crosswalk import checksum

sys.path.insert(0, str(ROOT))
from backend.services.address_search import street_variants

REPORT = ROOT / 'reports/national_sources_2026_12_25'
INDEX = ROOT / 'data/raw/nadlan_crosswalk_v285/index.parquet'
PARCEL = 'nadlan_parcel'
ARCHIVE = 'archive_address'
FLOOR = 'archive_floor'
NO_UNIT = 'archive_no_unit'
STREET = 'gazetteer_street'


@lru_cache(maxsize=100000)
def normalize(city, address):
    line = address.split(',')[0].strip()
    street, _, house = line.rpartition(' ')
    return street_key(street_variants(city, street)[0]), house


def parcel_index(data):
    """Keep blockers as well as usable addresses. Do not filter by town before testing uniqueness."""
    gp = data.gush.astype(str) + '-' + data.parcel.astype(str)
    present = set(gp)
    ambiguous = set(gp[data.ambiguous.fillna(True)])
    linked = data.loc[data.address_city.notna()].copy()
    linked['gp'] = gp.loc[linked.index]
    linked['valid'] = (linked.address_city.eq(linked.parcel_city) & linked.address_city.gt(0)
                       & linked.street.str.contains('[א-ת]', na=False)
                       & ~linked.street.isin(['ללא שם', 'לא ידוע', 'ללא רחוב', 'ללא', 'אחר'])
                       & linked.house.between(1, 9998)
                       & linked.match.isin(['pip', 'govmap_parcel'])
                       & linked.point_source.notna()).fillna(False)
    invalid = set(linked.loc[~linked.valid, 'gp'])
    entries = defaultdict(list)
    for r in linked[linked.valid].itertuples(index=False):
        line = f"{r.street.strip()} {r.house}{r.letter or ''}"
        entries[r.gp].append((int(r.address_city), line, f'{r.match}/{r.point_source}', int(r.suffix)))
    return present, ambiguous, invalid, entries


def lookup(index, gp, city, code):
    present, ambiguous, invalid, entries = index
    if gp not in present:
        return 'no_parcel', {}, ''
    if gp in ambiguous:
        return 'ambiguous_parcel', {}, ''
    if gp in invalid:
        return 'incomplete_or_conflicting', {}, ''
    rows = entries.get(gp, ())
    if not rows:
        return 'no_address', {}, ''
    if any(c != code for c, *_ in rows):
        return 'other_city', {}, ''
    # Entrance letters do not identify separate house numbers. House suffixes do.
    names = {normalize(city, line): line for _, line, _, _ in rows}
    sources = '|'.join(sorted({r[2] for r in rows}))
    return ('unique' if len(names) == 1 else 'multiple'), names, f'{gp}/{rows[0][3]} {sources}'


def load_rows(path):
    with path.open(encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    result = {r['source_id']: r for r in rows}
    if len(result) != len(rows):
        raise ValueError(f'Duplicate report IDs in {path}')
    return result


def check_transaction(r, t):
    if not (r.city == t['city'] and r.GUSH == '-'.join(t[k] for k in ('gush', 'chelka', 'sub_chelka'))
            and str(r.date) == t['deal_date'] and r.deal_amount == int(t['deal_amount'])
            and r.area == float(t['asset_area']) and r.rooms == float(t['room_num'])
            and r.sale_portion == 1 and r.FULLADRESS == t['FULLADRESS']
            and (pd.isna(r.floor) if not t['floor'] else r.floor == float(t['floor']))
            and r.floor_text == t['floor_text']):
        raise ValueError(f'Transaction changed: {r.source_id}')
    if t['candidate_floor'] and (not pd.isna(r.floor) or r.floor_text or not t['floor_sources']
                                 or not -5 <= float(t['candidate_floor']) <= 120):
        raise ValueError(f'Invalid floor evidence: {r.source_id}')
    if t['candidate_address'] and (r.FULLADRESS or not t['address_sources'] or
                                   not re.fullmatch(r'.+ [1-9]\d*', t['candidate_address'])):
        raise ValueError(f'Invalid address evidence: {r.source_id}')


def decide(r, t, spatial, parcel, known, gaz_street, conflict):
    status, names, source = parcel
    archive = t.get('candidate_address', '')
    floor = t.get('candidate_floor', '')
    if t:
        check_transaction(r, t)
        if r.location_basis == 'strict_transaction':
            return '', '', 'verified_record'
        if '|' in t['govmap_deal_ids']:
            return '', '', 'multiple_ids'
        if conflict:
            return '', '', 'conflicting_unit'
        if status == 'incomplete_or_conflicting':
            return '', '', status
        # Even a multi-house parcel can corroborate a specific transaction.
        address = archive or r.FULLADRESS
        if address and gaz_street and normalize(r.city, address)[0] != gaz_street:
            return '', '', 'different_gazetteer_street'
        if address and names and normalize(r.city, address) not in names:
            return '', '', 'different_house'
        if status in ('other_city', 'ambiguous_parcel'):
            return '', '', status
    if archive and r.street and street_key(r.street) != normalize(r.city, archive)[0]:
        return '', '', 'different_street'
    if archive and spatial and normalize(r.city, archive) != normalize(r.city, spatial):
        return '', '', 'different_point'
    if archive:
        return archive, floor, ARCHIVE
    if r.FULLADRESS or status != 'unique':
        return '', floor, status
    key, line = next(iter(names.items()))
    if known and known != {key}:
        return '', floor, 'different_local_report'
    if spatial and normalize(r.city, spatial) != key:
        return '', floor, 'different_point'
    if r.street and street_key(r.street) != key[0]:
        return '', floor, 'different_street'
    if gaz_street and gaz_street != key[0]:
        return '', floor, 'different_gazetteer_street'
    # The separate 2024 point file also feeds OVER. Repetition is not independent.
    if not (known or gaz_street):
        return '', floor, 'point_only' if spatial else 'uncorroborated'
    return line, floor, PARCEL


def apply_city(df, code, index, transactions, points, review, gaz, conflicts):
    counts = Counter()
    city = df.city.iloc[0]
    gp = df.GUSH.str.rsplit('-', n=1).str[0].fillna('')
    parcels = {k: lookup(index, k, city, code) for k in gp.unique()}
    known, unit_streets = defaultdict(set), defaultdict(set)
    units = gaz.get(code, {})
    for key, unit, address in zip(gp, df.GUSH.fillna(''), df.FULLADRESS.fillna('')):
        if address and parcels[key][0] == 'multiple' and unit in units:
            unit_streets[unit].add(normalize(city, address)[0])
        if address and parcels[key][0] == 'unique':
            known[key].add(normalize(city, address))
    spellings = {street_key(s): s for s in df.street.dropna().unique()}
    for col in ('address_evidence', 'floor_evidence'):
        df[col] = pd.Series(pd.NA, index=df.index, dtype='string')
    cols = ['source_id', 'city', 'GUSH', 'FULLADRESS', 'floor', 'floor_text', 'street', 'date',
            'deal_amount', 'area', 'rooms', 'sale_portion']
    rows = df[cols + ['build_year', 'location_basis']].assign(gp=gp)
    for col in ('FULLADRESS', 'floor_text', 'street'):
        rows[col] = rows[col].fillna('')
    for r in rows.itertuples():
        status, names, source = parcels[r.gp]
        counts['rows'] += 1
        counts['all_' + status] += 1
        if not r.FULLADRESS:
            counts['missing_all'] += 1
        if r.sale_portion != 1:
            continue
        counts['full'] += 1
        street, year = units.get(r.GUSH, ('', None))
        gaz_street = street_key(street_variants(city, street)[0]) if street else ''
        year_conflict = bool(street and year > 0 and r.build_year > 0 and abs(year - r.build_year) > 2)
        if not r.FULLADRESS:
            counts['missing_address'] += 1
            counts['gazetteer_street'] += int(bool(gaz_street))
            if gaz_street and status == 'multiple':
                counts['one_house_on_street'] += int(sum(s == gaz_street for s, n in names) == 1)
            counts['missing_' + status] += 1
        elif status == 'unique':
            counts['known_unique'] += 1
            agrees = normalize(city, r.FULLADRESS) in names
            counts['agree_unique'] += int(agrees)
            if gaz_street and not year_conflict and gaz_street == next(iter(names))[0]:
                counts['known_gazetteer'] += 1
                counts['agree_gazetteer'] += int(agrees)
        if pd.isna(r.floor) and not r.floor_text:
            counts['missing_floor'] += 1
        t = transactions.pop(r.source_id, {})
        point = points.pop(r.source_id, {})
        if point:
            if point['city'] != city or point['GUSH'] != r.GUSH or r.FULLADRESS:
                raise ValueError(f'Stale point evidence: {r.source_id}')
            counts['point_' + status] += 1
        single_street = [v for (s, _), v in names.items() if s == gaz_street] if gaz_street else []
        if r.FULLADRESS and status == 'multiple' and single_street and not year_conflict:
            counts['known_multi_street'] += 1
            counts['agree_multi_street'] += int(normalize(city, r.FULLADRESS)[0] == gaz_street)
        if not t and not point and (r.FULLADRESS or (status != 'unique' and not gaz_street)):
            continue
        address, floor, reason = decide(r, t, point.get('addr', ''), parcels[r.gp], known.get(r.gp),
                                        gaz_street, (city, r.GUSH) in conflicts)
        if reason == PARCEL and year_conflict:
            address, reason = '', 'different_build_year'
        # Preserve a confirmed street as a separate field. Never guess a number
        # on a multi-house parcel, even if only one house matches this street.
        street_only = (reason == 'multiple' and single_street and not r.FULLADRESS and not r.street
                       and not year_conflict and r.location_basis != 'strict_transaction'
                       and not (unit_streets.get(r.GUSH, set()) - {gaz_street})
                       and (not point or normalize(city, point['addr'])[0] == gaz_street))
        counts['result_' + reason] += 1
        review.append(dict(source_id=r.source_id, city=city, GUSH=r.GUSH, parcel_status=status,
            parcel_address=next(iter(names.values())) if len(names) == 1 else '', parcel_source=source,
            gazetteer_street=street, added_street=street if street_only else '',
            year_conflict=year_conflict, single_on_street=single_street[0] if len(single_street) == 1 else '',
            point=point.get('addr', ''), decision=reason, added_address=address, added_floor=floor,
            address_sources=t.get('address_sources', ''), floor_sources=t.get('floor_sources', '')))
        if not address and not floor and not street_only:
            continue
        i = r.Index
        flags = list(filter(None, df.at[i, 'quality_flags'].split(';')))
        if street_only:
            df.at[i, 'street'] = spellings.setdefault(street_key(street), street)
            flags.append(STREET)
            counts['added_street_only'] += 1
        if address:
            street, house = address.rsplit(' ', 1)
            street = r.street or spellings.setdefault(street_key(street), street)
            df.at[i, 'street'] = street
            df.at[i, 'FULLADRESS'] = f'{street} {house}, {city}'
            df.at[i, 'location_basis'] = reason
            support = 'sales' if known.get(r.gp) else 'gazetteer'
            df.at[i, 'address_evidence'] = f'{source} + {support}' if reason == PARCEL else t['address_sources']
            df.at[i, 'location_reference_id'] = reason + ':' + (source.split()[0] if reason == PARCEL else r.source_id)
            flags = [f for f in flags if f != 'missing_address'] + [reason]
            counts['added_address'] += 1
            if reason == PARCEL:
                counts['supported_by_' + support] += 1
            elif names:
                counts['archive_confirmed_by_parcel'] += 1
        if floor:
            df.at[i, 'floor'] = float(floor)
            df.at[i, 'floor_evidence'] = t['floor_sources']
            flags = [f for f in flags if f != 'missing_floor'] + [FLOOR]
            counts['added_floor'] += 1
            counts['floor_existing_address'] += int(bool(r.FULLADRESS))
        if (address or floor) and t and t['sub_chelka'] == '0':
            flags.append(NO_UNIT)
            counts['no_unit'] += 1
        df.at[i, 'quality_flags'] = ';'.join(flags)
        counts['changed'] += 1
    return counts


def build(source, target, index_path=INDEX, report=REPORT):
    manifest = json.loads((source / 'manifest.json').read_text())
    if 'location_enrichment' not in manifest or 'crosswalk' in manifest or manifest['source']['version'] != 5:
        raise ValueError('Expected the national v5 enriched snapshot')
    meta = json.loads(index_path.with_suffix('.json').read_text())
    if checksum(index_path) != meta['sha256']:
        raise ValueError('Address index checksum mismatch')
    data = pd.read_parquet(index_path)
    if data.address_city.count() != meta['counts']['with_parcel']:
        raise ValueError('Incomplete parcel links')
    index = parcel_index(data)
    del data
    transactions = load_rows(report / 'transaction_candidates.csv')
    points = load_rows(report / 'parcel_candidates.csv')
    unit_names = defaultdict(set)
    for t in transactions.values():
        if t['sub_chelka'] != '0' and t['candidate_address']:
            unit = '-'.join(t[k] for k in ('gush', 'chelka', 'sub_chelka'))
            unit_names[t['city'], unit].add(normalize(t['city'], t['candidate_address']))
    conflicts = {k for k, names in unit_names.items() if len(names) > 1}
    gaz_path = index_path.with_name('gazetteer.parquet')
    if checksum(gaz_path) != meta['gazetteer']['sha256']:
        raise ValueError('Gazetteer checksum mismatch')
    gaz = defaultdict(dict)
    for r in pd.read_parquet(gaz_path).itertuples(index=False):
        gaz[int(r.SettlmentID)][r.ID] = (r.StreetNameHeb, r.BuildingYear)
    meta['inputs'] = {f: checksum(report / f) for f in ['transaction_candidates.csv', 'parcel_candidates.csv',
                                                         'govmap_versions.csv']}
    meta['generated_at'] = datetime.now(timezone.utc).isoformat()
    for item in manifest['source']['enrichment_sources']:
        if item['label'] == GOVMAP_SOURCE['label'] and item['version'] == GOVMAP_SOURCE['version']:
            item['url'] = GOVMAP_SOURCE['url']
    manifest['crosswalk'] = meta
    manifest['location_policy'].update(
        gazetteer_street='Unit street also present on multi-address parcel. House number unknown.',
        nadlan_parcel='Inferred single building address with supporting sales or a matching unit street in the gazetteer.',
        archive_address='Matched historical sale. See address_evidence and quality_flags.',
        archive_floor='Matched sale, never the number of storeys. See floor_evidence.',
        archive_no_unit='Inferred sale match without a tax subparcel.')
    totals, cities, review = Counter(), [], []
    meta['totals'] = totals

    def enrich(city, record, df):
        count = apply_city(df, int(record['settlement_code'] or 0), index, transactions, points, review, gaz, conflicts)
        cities.append(dict(city=city, **count))
        totals.update(count)

    write_snapshot(source, target, manifest, enrich, [BASIS, PARCEL, ARCHIVE])
    if transactions or points or totals['rows'] != manifest['total_city_rows']:
        raise ValueError(f'Unmatched evidence: {len(transactions)}, {len(points)}')
    pd.DataFrame(cities).fillna(0).convert_dtypes().to_csv(target / 'crosswalk_cities.csv', index=False, encoding='utf-8-sig')
    pd.DataFrame(review).to_csv(target / 'crosswalk_review.csv', index=False, encoding='utf-8-sig')
    print(json.dumps(totals, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    parser.add_argument('--index', type=Path, default=INDEX)
    parser.add_argument('--report', type=Path, default=REPORT)
    args = parser.parse_args()
    build(args.source, args.target, args.index, args.report)
