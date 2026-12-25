"""Prepare a compact, offline index from OVER's two versioned public downloads."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ADDRESS_DATASET = '88670e58-8320-41cf-8f30-b5856ee97f1b'
PARCEL_DATASET = 'ff3176b1-aafc-49c2-976d-ba25571e3564'


def checksum(path):
    digest = hashlib.sha256()
    with path.open('rb') as src:
        for part in iter(lambda: src.read(1024 ** 2), b''):
            digest.update(part)
    return digest.hexdigest()


def latest(path, fragment):
    version = max(json.loads(path.read_text()), key=lambda v: v['version_number'])
    url, = [r['download_url'] for r in version['resources'] if fragment in r['download_url']]
    return dict(version=version['version_number'], date=version['detected_at'], url=url), version['change_summary']


def gazetteer(csv, target):
    fields = ['ID', 'StreetNameHeb', 'SettlmentID', 'BuildingYear', 'Type']
    gaz = pd.read_csv(csv, usecols=fields, low_memory=False)
    if len(gaz) != 3654266 or not gaz.ID.is_unique or gaz.ID.isna().any():
        raise ValueError('Expected the complete 2025 gazetteer')
    gaz = gaz.loc[gaz.StreetNameHeb.notna() & gaz.SettlmentID.gt(0)
                  & gaz.Type.isin(['דירת מגורים', 'דירת מגורים חדשה'])
                  & ~gaz.ID.str.endswith('-0')].drop(columns='Type')
    gaz.to_parquet(target, index=False, compression='zstd')
    return dict(rows=len(gaz), url='https://www.odata.org.il/dataset/gaztir/resource/41720377-abad-4f50-a7ea-447b0a6e1cf1',
                source_sha256=checksum(csv), sha256=checksum(target))


def prepare(directory, target):
    gaz_path = target.with_name('gazetteer.parquet')
    if gaz_path.exists() or target.exists() or target.with_suffix('.json').exists():
        raise FileExistsError(target)
    source, summary = latest(directory / 'versions', 'addresses.csv')
    layer, info = latest(directory / 'pversions', 'shape.csv.gz')
    csv, shape = directory / 'addresses.csv', directory / 'shape.csv.gz'
    for path, item, dataset in [(csv, source, ADDRESS_DATASET), (shape, layer, PARCEL_DATASET)]:
        item['sha256'] = checksum(path)
        if dataset not in item['url']:
            raise ValueError(f'Unexpected resource for {path}')
    names = {'settlement_code': 'address_city', 'street_name': 'street', 'house_num': 'house',
             'house_suffix': 'letter', 'parcel_match': 'match', 'entrance': 'entrance',
             'point_source': 'point_source', 'parcel_key': 'parcel_key', 'address_key': 'address_key'}
    a = pd.read_csv(csv, usecols=names.keys(), low_memory=False).rename(columns=names)
    counts = summary['counts']
    if (len(a) != counts['rows'] or not a.address_key.is_unique or
            a.parcel_key.count() != counts['with_parcel'] or csv.stat().st_size != summary['bytes']):
        raise ValueError('Incomplete national address file')
    a = a.dropna(subset=['parcel_key']).drop(columns=['address_key'])
    fields = {'GUSH_NUM': 'gush', 'GUSH_SUFFI': 'suffix', 'PARCEL': 'parcel', 'LOCALITY_I': 'parcel_city'}
    p = pd.read_csv(shape, usecols=fields.keys(), low_memory=False).rename(columns=fields)
    if len(p) != info['total_rows']:
        raise ValueError('Incomplete parcel layer')
    keys = ['gush', 'suffix', 'parcel']
    p['suffix'] = p.suffix.fillna(0)
    for col in fields.values():
        p[col] = p[col].astype('Int64')
    p['ambiguous'] = p.duplicated(['gush', 'parcel'], keep=False)
    p = p.drop_duplicates(keys)
    a[keys] = a.parcel_key.str.split('-', expand=True).astype('Int64')
    df = p.merge(a, how='outer', on=keys, validate='one_to_many')
    # Non-settled parcels added by OVER may be absent from this cadastral release.
    df.loc[df.groupby(['gush', 'parcel']).suffix.transform('nunique').gt(1), 'ambiguous'] = True
    for col in ['house', 'address_city']:
        df[col] = df[col].astype('Int64')
    meta = dict(addresses=source, parcels=layer, counts=counts, parcel_keys=len(p),
                linked_outside_layer=int((df.ambiguous.isna() & df.parcel_key.notna()).sum()),
                created_at=datetime.now(timezone.utc).isoformat())
    target.parent.mkdir(parents=True, exist_ok=True)
    df.drop(columns='parcel_key').to_parquet(target, compression='zstd', index=False)
    meta['sha256'] = checksum(target)
    meta['gazetteer'] = gazetteer(directory / 'gaz.csv', gaz_path)
    target.with_suffix('.json').write_text(json.dumps(meta, indent=2) + '\n')
    print(json.dumps(meta, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    prepare(args.directory, args.target)
