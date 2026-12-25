"""Audit every city file and the picker independently against local GovMap v10.

Run .venv/bin/python scripts/audit_street_spellings.py data_over_national --output reports/street_audit
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.services.address_search import normalize_address
from backend.services.street_spellings import STREET_ALIASES


def reviewed_pairs():
    path = ROOT / 'reports/street_audit/decisions.csv'
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return {(r['יישוב'], r['שם א'], r['שם ב']): r for r in csv.DictReader(handle)}


@lru_cache(None)
def key(name):
    return ' '.join(sorted(normalize_address(name).split()))


def skeleton(name):
    return ' '.join(sorted(re.sub('[וי]', '', w) for w in key(name).split()))


def street_codes():
    path = ROOT / 'data/raw/govmap_deals_v10/govmap_deals_v10.parquet'
    table = pq.read_table(path, columns=['settlementId', 'streetCode', 'streetNameHeb'])
    totals = table.to_pandas().groupby(['settlementId', 'streetCode', 'streetNameHeb']).size()
    codes = defaultdict(Counter)
    for (city, code, name), count in totals.items():
        if int(code) // 10000 == city and code % 10000 and name.strip():
            codes[int(city), key(name)][int(code)] += int(count)
    return codes


def read_city(path, record):
    cols = ['street', 'Gush', 'GUSH', 'FULLADRESS']
    table = pq.read_table(path / 'cities' / record['file'], columns=cols)
    assert table.num_rows == record['rows']
    counts, labels, prefixes = Counter(), Counter(), Counter()
    blocks, numbers, addresses = (defaultdict(set) for _ in range(3))
    for street, block, unit, address in zip(*(c.to_pylist() for c in table.columns)):
        if not street or not street.strip():
            continue
        counts[street] += 1
        if block:
            blocks[street].add(block)
        if not address:
            continue
        line = address.partition(',')[0].strip()
        label, _, house = line.rpartition(' ')
        if not label or not re.fullmatch(r'[1-9]\d{0,3}[א-תa-zA-Z]?', house):
            continue
        labels[label] += 1
        if label != street:
            prefixes[street, label] += 1
        parcel = (unit or '').rsplit('-', 1)[0]
        if re.fullmatch(r'[1-9]\d*-[1-9]\d*', parcel):
            numbers[street].add((parcel, house))
            addresses[street].add((parcel, line))
    return counts, labels, blocks, numbers, addresses, prefixes


def candidates(city, record, codes, data):
    counts, labels, blocks, numbers, addresses, prefixes = data
    local = int(record.get('settlement_code') or 0)
    by_name = {s: codes.get((local, key(s)), Counter()) for s in counts}
    groups = defaultdict(set)
    for s in counts:
        k = key(s)
        groups['text', k].add(s)
        if re.search('[א-ת]', k):
            groups['spelling', skeleton(s)].add(s)
            groups['spacing', normalize_address(s).replace(' ', '')].add(s)
            # One insertion, deletion, substitution or adjacent transposition.
            for i in range(len(k) + 1):
                groups['edit', k[:i] + k[i+1:]].add(s)
            for word in k.split():
                if len(word) >= 3:
                    groups['word', word].add(s)
        for code in by_name[s]:
            groups['code', code].add(s)
        for point in numbers[s]:
            groups['house', point].add(s)
    pairs = defaultdict(set)
    for a, b in prefixes:
        if b in counts:
            pairs[tuple(sorted((a, b)))].add('prefix')
    for (kind, _), group in groups.items():
        for a, b in combinations(sorted(group), 2):
            if kind == 'word' and not (set(key(a).split()) <= set(key(b).split()) or
                                       set(key(b).split()) <= set(key(a).split())):
                continue
            if kind == 'edit':
                x, y = key(a), key(b)
                if len(x) == len(y):
                    changes = [i for i, (u, v) in enumerate(zip(x, y)) if u != v]
                    if len(changes) > 1 and not (len(changes) == 2 and changes[1] == changes[0]+1
                                                 and x[changes[0]:changes[1]+1] == y[changes[0]:changes[1]+1][::-1]):
                        continue
            pairs[a, b].add(kind)
    for (a, b), reasons in sorted(pairs.items()):
        left, right = by_name[a], by_name[b]
        common = left.keys() & right.keys()
        shared = len(blocks[a] & blocks[b])
        houses = len(numbers[a] & numbers[b])
        full = len(addresses[a] & addresses[b])
        code = max(common, key=lambda n: (min(left[n]/sum(left.values()), right[n]/sum(right.values())), n), default=None)
        confidence = min(left[code]/sum(left.values()), right[code]/sum(right.values())) if code else 0
        if not shared and reasons <= {'word', 'edit'}:
            continue
        if not houses and confidence < .2 and reasons <= {'code'}:
            continue
        yield dict(city=city, a=a, b=b, rows_a=counts[a], rows_b=counts[b],
                   labels_a=labels[a], labels_b=labels[b], blocks=shared, houses=houses, full=full,
                   code=code or '', support=round(confidence, 4), signals=' '.join(sorted(reasons)),
                   prefix=prefixes[a, b] + prefixes[b, a],
                   distinct_codes=bool(left and right and not common))


def classify(row, aliases, decisions):
    a, b = row['a'], row['b']
    left, right = aliases.get(a, a), aliases.get(b, b)
    decision = decisions.get((row['city'], a, b))
    if decision:
        assert (left == right) == (decision['החלטה'] == 'אוחד'), decision
        if left != right:
            return ('נבדק ונשאר נפרד' if decision['החלטה'] == 'נפרד' else 'לבדיקת כתיב'), ''
    if left == right:
        return 'מאוחד', left
    signals = set(row['signals'].split())
    similar = signals & {'edit', 'word', 'spacing', 'spelling'}
    evidence = row['support'] or row['houses'] or row['prefix']
    doubled = re.sub(r'([יו])\1+', r'\1', key(a)) == re.sub(r'([יו])\1+', r'\1', key(b))
    if doubled or (similar and evidence) or ('spelling' in signals and row['blocks']):
        return 'לבדיקת כתיב', ''
    if row['support'] >= .8 or row['full'] >= 3:
        return 'שמות שונים עם זיקה במקור', ''
    return 'עדות חלשה', ''


def scan(path, codes, decisions):
    manifest = json.loads((path / 'manifest.json').read_text())
    lookup = pq.read_table(path / 'metadata/unique_gush_streets.parquet').to_pandas()
    picker = {city: set(group.street.dropna()) for city, group in lookup.groupby('city')}
    stats, rows = [], []
    for city, record in sorted(manifest['cities'].items()):
        data = read_city(path, record)
        counts = data[0]
        names = picker.get(city, set())
        assert names == counts.keys(), (city, names ^ counts.keys())
        aliases = STREET_ALIASES.get(city, {})
        stats.append(dict(city=city, rows=record['rows'], with_street=sum(counts.values()),
                          street_names=len(counts), picker=len(names),
                          displayed=len({aliases.get(n, n) for n in names})))
        for row in candidates(city, record, codes, data):
            row['status'], row['display'] = classify(row, aliases, decisions)
            rows.append(row)
    assert sum(r['rows'] for r in stats) == manifest['total_city_rows']
    assert set(picker) <= manifest['cities'].keys()
    return stats, rows


def review_record(row, decisions):
    decision = decisions.get((row['city'], row['a'], row['b']))
    if decision:
        reason = decision['ממצאים']
    elif row['distinct_codes']:
        reason = 'לשמות יש קודי רחוב נפרדים במקור'
    elif not row['blocks']:
        reason = 'לא נמצא גוש משותף'
    elif row['support'] == 1:
        reason = 'קוד משותף אך אין מספר בית משותף באותה חלקה'
    elif row['support']:
        reason = 'הקוד המשותף מופיע רק בחלק מהדיווחים'
    else:
        reason = 'אין קוד משותף שמאמת את השמות'
    return {'יישוב': row['city'], 'שם א': row['a'], 'שם ב': row['b'],
            'עסקאות בשם א': row['rows_a'], 'עסקאות בשם ב': row['rows_b'],
            'גושים משותפים': row['blocks'], 'מספרי בית משותפים באותה חלקה': row['houses'],
            'קוד משותף': row['code'], 'סיבת הבדיקה': reason}


def write(path, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as handle:
        if not rows:
            return
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    decisions = reviewed_pairs()
    stats, rows = scan(args.snapshot, street_codes(), decisions)
    args.output.mkdir(exist_ok=True, parents=True)
    write(args.output / 'cities.csv', stats)
    write(args.output / 'pairs.csv', rows)
    review = [review_record(r, decisions) for r in rows if r['status'] == 'לבדיקת כתיב']
    write(args.output / 'review.csv', review)
    print(Counter(r['status'] for r in rows))
    print(len(stats), len(rows), {k:sum(s[k] for s in stats) for k in list(stats[0])[1:]})
