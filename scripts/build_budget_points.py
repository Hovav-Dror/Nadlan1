"""Build local-only GovMap indexes for the 36 months supported by budget.py.

Run .venv/bin/python scripts/build_budget_points.py from the project root
after rebuilding data_over_national. Pass --check to measure coverage and
agreement with earlier observations without writing any files.
After each rebuild run .venv/bin/python -m scripts.build_budget_clusters
before using the new index. The server checks the paired files and row
identities once per metadata cache cycle. It never reads raw GIS data.
"""
import argparse
import gzip
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import numpy as np
import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq
import shapely
from shapely.geometry import shape

ROOT = Path('data_over_national')
OUT = Path('backend/services')

def reference():
    pieces=[]
    with pq.ParquetFile('data/raw/govmap_deals_v10/govmap_deals_v10.parquet') as f:
        cols=['settlementId','geometry','streetNameHeb','neighborhood','houseNum',
              'gushNum','parcelNum','subParcelNum','dealDate','dealAmount']
        for b in f.iter_batches(columns=cols,batch_size=100000,use_threads=False):
            d=b.to_pandas(ignore_metadata=True)
            geom=shapely.from_wkb(d.pop('geometry').values)
            pt=shapely.centroid(geom)
            d['lat']=shapely.get_y(pt).round(5)
            d['lon']=shapely.get_x(pt).round(5)
            d['day']=d.pop('dealDate').dt.tz_convert('Asia/Jerusalem').dt.tz_localize(None).dt.normalize()
            pieces.append(d.loc[(shapely.get_num_geometries(geom)==1) & d.lat.between(29,34) &
                                d.lon.between(34,36.5) & d.gushNum.gt(0) & d.parcelNum.gt(0)])
    g=pd.concat(pieces,ignore_index=True)
    g['subParcelNum']=g.subParcelNum.fillna(0).astype('int64')
    return g


def sales(manifest):
    latest = max(r['coverage']['max_date'] for r in manifest['cities'].values())
    start = (pd.Timestamp(latest) - pd.DateOffset(months=36) + pd.Timedelta(days=1)).date()
    parts = []
    for name, record in manifest['cities'].items():
        if record['coverage']['max_date'] < start.isoformat():
            continue
        with pq.ParquetFile(ROOT / 'cities' / record['file']) as f:
            table = f.read(columns=['GUSH', 'date', 'deal_amount', 'sale_portion'], use_threads=False)
            # Index every usable share. The query selects full sales by default.
            portion = table['sale_portion']
            valid = pc.and_(pc.greater(portion, 0), pc.less_equal(portion, 1))
            keep = pc.fill_null(pc.and_(valid, pc.greater_equal(table['date'], start)), False)
            frame = table.filter(keep).to_pandas(ignore_metadata=True)
            if frame.empty:
                continue
            frame['city'] = name
            frame['day'] = pd.to_datetime(frame.date)
            frame['idx'] = np.flatnonzero(keep)
            parts.append(frame)
    s = pd.concat(parts, ignore_index=True)
    s[['gushNum', 'parcelNum', 'subParcelNum']] = s.GUSH.str.extract(
        r'^(\d+)-(\d+)-(\d+)$').fillna(0).astype('int64')
    s['dealAmount'] = s.deal_amount
    return s


def match(s, g):
    parcel = ['gushNum', 'parcelNum']
    unit = parcel + ['subParcelNum']
    deal = unit + ['day', 'dealAmount']
    # A reference key is usable only when every observation agrees to 5 decimals.
    for cols, label in [(deal, 'exact'), (unit, 'unit'), (parcel, 'lot')]:
        distinct = g[cols + ['point']].drop_duplicates()
        stable = distinct.loc[~distinct.duplicated(cols, keep=False)]
        s[label] = s[cols].merge(stable, how='left', on=cols, validate='m:1').point.values
    s.loc[s.subParcelNum.le(0), 'unit'] = np.nan
    s['basis'] = np.select([s.exact.notna(), s.unit.notna(), s.lot.notna()], [1, 2, 3], 0)
    s['point'] = s.exact.fillna(s.unit).fillna(s.lot)
    return s


def encode(data):
    return json.dumps(data, separators=(',', ':'), ensure_ascii=False).encode()


def labels(g):
    # Indicative area labels from distinct reported locations, not official names.
    with (ROOT.parent / 'data/raw/cbs_stat_areas/a13c151c.geojson').open(encoding='utf8') as fh:
        areas = json.load(fh)['features']
    codes = np.array([a['properties']['YISHUV_STAT22'] for a in areas])
    polygons = [shape(a['geometry']) for a in areas]
    points = g[['point', 'lat', 'lon']].drop_duplicates()
    tree = shapely.STRtree(shapely.points(points.lon, points.lat))
    dst, src = tree.query(polygons, predicate='contains')
    lookup = pd.Series(codes[dst], index=points.point.to_numpy()[src])
    lookup = lookup[~lookup.index.duplicated(keep=False)]
    names = {}
    for field, limit in [('neighborhood', 2), ('streetNameHeb', 3)]:
        data = g[['point', field]].dropna().drop_duplicates()
        data[field] = data[field].str.strip()
        data = data[data[field].ne('')]
        data['area'] = data.point.map(lookup)
        counts = data.groupby(['area', field]).size().reset_index(name='n')
        counts = counts[counts.n >= 2].sort_values(['n', field], ascending=[False, True])
        for key, group in counts.groupby('area'):
            label = names.setdefault(int(key), ['', ''])
            label[int(field == 'streetNameHeb')] = ', '.join(group[field].head(limit))
    print('Area labels:', len(names))
    return names


def check_locations(s, g):
    # Agreement within GovMap is a consistency check, not surveyed accuracy.
    start = s.day.max() - pd.DateOffset(months=12) + pd.Timedelta(days=1)
    recent = s.loc[s.day.ge(start)]
    print('Sales with valid shares from', start.date(), len(recent), 'located', recent.point.notna().sum())
    print('Sources (0 unresolved, 1 deal, 2 unit, 3 parcel):', recent.basis.value_counts().to_dict())
    sample = recent.loc[recent.exact.notna()].copy().reset_index(drop=True)
    target = sample.exact.to_numpy(copy=True)
    # Only earlier deals may supply the estimated point for each held-out sale.
    predicted = match(sample, g.loc[g.day.lt(start)])
    y, x = np.divmod(target, 10000000)
    lat, lon = np.divmod(predicted.point.to_numpy(), 10000000)
    h = (np.sin(np.radians((lat-y)/1e5)/2)**2 +
         np.cos(np.radians(y/1e5))*np.cos(np.radians(lat/1e5))*np.sin(np.radians((lon-x)/1e5)/2)**2)
    predicted['meters'] = 12742000 * np.arcsin(np.sqrt(h))
    print('Direct matches:', len(sample), 'without a historical estimate:', predicted.point.isna().sum())
    for basis, group in predicted.loc[predicted.basis.ne(0)].groupby('basis'):
        print('Historical source', basis, 'within 25 m of reported point:', group.meters.le(25).sum(), '/', len(group))


def build(check=False):
    manifest = json.loads((ROOT / 'manifest.json').read_text())
    g = reference()
    g['point'] = (g.lat*1e5).round().astype('int64')*10000000 + (g.lon*1e5).round().astype('int64')
    s = match(sales(manifest), g)
    if check:
        return check_locations(s, g)
    print('Location sources (0 unresolved, 1 deal, 2 unit, 3 parcel):', s.basis.value_counts().to_dict())
    # Bind row positions to this snapshot. Rebuilding the data invalidates this index.
    meta = {key: manifest[key] for key in ('dataset_id', 'generated_at')}
    meta['bounds'] = {}
    meta['address_codes'] = []
    keys = ['settlementId', 'streetNameHeb', 'houseNum']
    addresses = g.loc[g.houseNum.gt(0), keys + ['point']].dropna()
    addresses['streetNameHeb'] = addresses.streetNameHeb.str.strip()
    addresses = addresses.drop_duplicates().drop_duplicates(keys, keep=False).sort_values(keys)
    print('Addresses:', len(addresses))
    with ZipFile(OUT / 'budget_points.zip', 'w') as out:
        def write(key, data):
            out.writestr(ZipInfo(key), data, compress_type=ZIP_DEFLATED, compresslevel=9)
        for city, part in s[s.basis > 0].groupby('city'):
            lat, lon = np.divmod(part.point.to_numpy().astype('int64'), 10000000)
            matrix = np.array([part.idx, lat, lon, part.basis], dtype='<i4')
            write('sales/' + city, matrix.tobytes())
            meta['bounds'][city] = [int(lat.min()), int(lon.min()), int(lat.max()), int(lon.max())]
        for code, group in addresses.groupby('settlementId'):
            streets = {}
            for street, number, point in group[['streetNameHeb', 'houseNum', 'point']].itertuples(index=False, name=None):
                streets.setdefault(street, []).extend([int(number), int(point)])
            meta['address_codes'].append(int(code))
            write('address/' + str(int(code)), encode(streets))
        write('index', encode(meta))
    (OUT / 'budget_labels.json.gz').write_bytes(gzip.compress(encode(labels(g)), mtime=0))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Check coverage and historical matches without writing files')
    build(check=parser.parse_args().check)
