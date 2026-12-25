"""Read one locality at a time. No national copy, city cache or server export files."""
import csv
from collections import Counter
from datetime import date
import math
from pathlib import Path
import re
from threading import Lock
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from . import budget_points
from .location_notes import location_note
from .price_reviews import REVIEW_COLUMNS
from .data_store import DEFAULT_APARTMENT_TYPES
from .calculations import (CalculationServiceError, plausible_area, remove_price_outliers_by_year, with_sale_prices,
                           remove_metric_outliers, MIN_RELIABLE_YEAR_SAMPLE, MAX_PRICE_PER_M2_ILS)

_SCAN = Lock()
AREAS = Path(__file__).with_name('budget_areas.json.gz')
GEO = ('district', 'region', 'zone', 'kind', 'authority', 'council', 'metro')
HOMES = set(DEFAULT_APARTMENT_TYPES) - {'Not specified'}


def _key(name):
    return re.sub(r'[^א-ת0-9]', '', name)


def catalog(store):
    def load():
        manifest = store.load_manifest()['cities']
        with Path(__file__).with_name('cbs_localities.csv').open(encoding='utf8') as f:
            codes = {r['code']: r for r in csv.DictReader(f)}
        names = {}
        for row in codes.values():
            key = _key(row['name'])
            names[key] = None if key in names else row
        cities = []
        latest = ''
        for name, record in manifest.items():
            code = record.get('settlement_code')
            row = (codes.get(str(int(code))) if code and str(code).isdigit() else names.get(_key(name))) or {}
            cities.append(dict(name=name, code=int(row['code']) if row else None,
                               population=int(row['population']) if row.get('population') else None,
                               point=[float(row['lat']), float(row['lon'])] if row.get('lat') else None,
                               **{k: row.get(k) or 'לא מסווג' for k in GEO}))
            latest = max(latest, (record.get('coverage') or {}).get('max_date') or '')
        # Legacy snapshots have isolated future dates. Require a populated month.
        if not latest:
            months = Counter()
            last = {}
            for record in manifest.values():
                with pq.ParquetFile(store.data_dir / 'cities' / record['file']) as f:
                    for batch in f.iter_batches(columns=['date'], batch_size=8192, use_threads=False):
                        for item in pc.value_counts(batch.column(0).cast('date32')).to_pylist():
                            day = item['values']
                            if day and day <= date.today():
                                month = day.replace(day=1)
                                months[month] += item['counts']
                                last[month] = max(day, last.get(month, day))
            if not last:
                raise CalculationServiceError('אין תאריכי עסקאות זמינים.')
            latest = max((last[m] for m, n in months.items() if n >= 10), default=max(last.values())).isoformat()
        with pq.ParquetFile(store.data_dir / 'cities' / next(iter(manifest.values()))['file']) as f:
            full_only = 'sale_portion' in f.schema_arrow.names
            areas = {'stat_area', 'stat_area_basis'}.issubset(f.schema_arrow.names) and AREAS.is_file()
        point_meta = budget_points.metadata(store)
        address_codes = set(point_meta.get('address_codes', []))
        return dict(cities=cities, latest=latest, types=sorted(HOMES.intersection(store.load_apt_types()['apt_types'])),
                    full_only=full_only, areas=areas, points=bool(point_meta), clusters=bool(point_meta.get('clusters')),
                    address_codes=sorted(address_codes.intersection(c['code'] for c in cities)),
                    labels=areas and budget_points.LABELS.exists())
    return store.metadata_cache.get_or_set('budget-catalog', load)


def _query(payload, meta):
    def invalid():
        raise CalculationServiceError('יש לבדוק את טווחי החיפוש ואת הבחירות.')
    if not isinstance(payload, dict):
        invalid()
    q = {key: payload.get(key, False) for key in ('include_partial', 'include_corrected')}
    if any(type(v) is not bool or (v and not meta['full_only']) for v in q.values()):
        invalid()
    for key in ('price', 'rooms', 'area', 'floor', 'age', 'population', 'radius', 'sqm'):
        for side in ('min', 'max'):
            field = key + '_' + side
            n = payload.get(field)
            if n is None and field != 'price_max':
                continue
            if type(n) not in (int, float) or not (-100 if key == 'floor' else 0) <= n <= 1e10:
                invalid()
            q[field] = n
        if q.get(key+'_min', -100) > q.get(key+'_max', math.inf):
            invalid()
    if q['price_max'] <= 0 or any(q.get(k, 0) % 1 for k in ('price_min', 'price_max', 'population_min', 'population_max')):
        invalid()
    budget_points.configure(payload, meta, q)
    if not q.get('pin') and ('radius_min' in q or 'radius_max' in q or payload.get('origin')):
        q['origin'] = next((c['point'] for c in meta['cities'] if c['name'] == payload.get('origin')), None)
        if not q['origin'] or not 0 < q.get('radius_max', 0) <= 500:
            invalid()
    areas = payload.get('areas', [])
    if not isinstance(areas, list) or len(areas) > 4000 or (areas and not meta['areas']):
        invalid()
    codes = {c['code'] for c in meta['cities']}
    if any(type(area) is not int or area // 10000 not in codes for area in areas):
        invalid()
    q['areas'] = set(areas)
    q['area_codes'] = {a // 10000 for a in areas}
    for field, default, high in [('months', 12, 36), ('minimum', 5, 10000), ('page', 1, 100000)]:
        value = payload.get(field, default)
        if type(value) is not int or not 1 <= value <= high:
            invalid()
        q[field] = value
    for k in (*GEO, 'include', 'exclude', 'types'):
        values = payload.get(k, [])
        choices = meta['types'] if k == 'types' else {c[k if k in GEO else 'name'] for c in meta['cities']}
        if not isinstance(values, list) or any(not isinstance(v, str) or v not in choices for v in values):
            invalid()
        q[k] = set(values)
    q['clusters'] = 'cluster_min' in payload or 'cluster_max' in payload
    if q['clusters']:
        low, high = payload.get('cluster_min', 1), payload.get('cluster_max', 10)
        if not meta.get('clusters') or type(low) is not int or type(high) is not int or not 1 <= low <= high <= 10:
            invalid()
        q.update(cluster_min=low, cluster_max=high)
    q['detail'] = payload.get('detail')
    q['detail_zone'] = payload.get('detail_zone')
    if q['detail_zone'] is not None and (not q['clusters'] or not q['detail'] or type(q['detail_zone']) is not int):
        invalid()
    q['gush_metrics'] = payload.get('gush_metrics', False)
    if type(q['gush_metrics']) is not bool or (q['gush_metrics'] and len(q['include']) != 1):
        invalid()
    q['map_id'] = payload.get('map_id')
    if any(type(payload.get(k, False)) is not bool for k in ('map_points', 'map_facts')):
        invalid()
    q['map_points'] = bool(meta['points'] and not q['detail'] and payload.get('map_points'))
    q['map_facts'] = bool(q['map_points'] and payload.get('map_facts'))
    q['detail_keys'] = bool(q['detail'] and meta['points'] and payload.get('map_facts'))
    if q['map_id'] is not None and (not meta['points'] or not q['detail'] or
            type(q['map_id']) is not int or not 0 <= q['map_id'] < 2**31 or
            payload.get('scope', 'hits') != 'hits' or q['page'] != 1):
        invalid()
    q['detail_area'] = payload.get('detail_area')
    if q['detail_area'] is not None and (not q['detail'] or type(q['detail_area']) is not int
                                          or q['detail_area'] not in q['areas']):
        invalid()
    q['project'] = payload.get('project', '')
    projects = ('', 'new', 'old')
    if meta['full_only']:
        projects += ('future', 'recent', 'veteran', 'unknown')
    if q['project'] not in projects or (q['detail'] is not None and
            q['detail'] not in [c['name'] for c in meta['cities']]):
        invalid()
    q['quality'] = payload.get('quality', 'market')
    q['scope'] = payload.get('scope', 'hits')
    if q['quality'] not in ('market', 'all') or q['scope'] not in ('hits', 'eligible', 'flagged'):
        invalid()
    room = payload.get('detail_rooms')
    if room is not None and (not q['detail'] or type(room) not in (float, int) or not 0.5 <= room <= 19.5):
        invalid()
    q['detail_rooms'] = room
    end = pd.Timestamp(meta['latest'])
    q['end'] = end.date()
    q['start'] = (end - pd.DateOffset(months=q['months']) + pd.Timedelta(days=1)).date()
    q['types'] = q['types'] or set(meta['types'])
    return q


def _distance(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 12742 * math.asin(math.sqrt(h))


def _read(path, q, locations=None):
    columns = ['date', 'price_millions', 'area', 'rooms', 'building age', 'apt type', 'sale_portion']
    columns += ['source_id', 'deal_amount', 'declared_amount']
    if q['gush_metrics']:
        columns.append('Gush')
    if q['detail'] or 'floor_min' in q or 'floor_max' in q:
        columns.append('floor')
    if q['detail']:
        columns += ['FULLADRESS', 'build_year', 'street', 'location_basis', 'floor_text', 'quality_flags', 'address_status', 'floor_status']
    if q['areas']:
        columns += ['stat_area', 'stat_area_basis']
    if q['project'] in ('new', 'old'):
        columns.append('New_Project')
    parts = []
    offset = 0
    with pq.ParquetFile(path) as f:
        for batch in f.iter_batches(columns=columns, batch_size=8192, use_threads=False):
            start = offset
            offset += batch.num_rows
            if locations is not None:
                # Row numbers refer to the original file, before any filters.
                indices = locations['idx']
                lo, hi = indices.searchsorted([start, offset])
                if lo == hi:
                    continue
                batch = batch.take(pa.array(indices[lo:hi] - start))
                for col in locations:
                    if col != 'idx':
                        batch = batch.append_column(col, pa.array(locations[col][lo:hi]))
            dates = batch.column('date').cast('date32')
            keep = pc.and_(pc.greater_equal(dates, q['start']), pc.less_equal(dates, q['end']))
            if 'sale_portion' in batch.schema.names:
                share = batch.column('sale_portion')
                valid = (pc.and_(pc.greater(share, 0), pc.less_equal(share, 1))
                         if q['include_partial'] else pc.equal(share, 1))
                keep = pc.and_(keep, valid)
            elif q['include_partial']:
                continue
            if q['areas']:
                keep = pc.and_(keep, pc.is_in(batch.column('stat_area'), value_set=q['area_values']))
            selected = batch.filter(keep)
            if selected.num_rows:
                if q['clusters'] or q['map_points'] or q['detail_keys'] or q['map_id'] is not None:
                    take = pc.indices_nonzero(keep).to_numpy().astype(np.int32)
                    ids = take + start if locations is None else indices[lo:hi][take]
                    selected = selected.append_column('map_id', pa.array(ids))
                parts.append(selected.to_pandas(ignore_metadata=True, use_threads=False))
    if not parts:
        return pd.DataFrame()
    df = pd.concat(parts, ignore_index=True)
    del parts
    df = df.rename(columns={'building age': 'age', 'apt type': 'type'})
    if 'sale_portion' in df:
        # Normalize before unit-price checks, outlier trimming and budget scenarios.
        df = with_sale_prices(df, include_corrected=q['include_corrected'])
        # The audit has consumed its evidence. Never carry source strings through scenario copies.
        discard = ['source_id', 'declared_amount', 'deal_amount', 'price_exclusion']
        if not q['detail']:
            discard += ['full_price_ils', 'price_peer_count', 'correction_ils']
            if not q['include_corrected']:
                discard += ['price_corrected', 'price_review_note']
                if not q['include_partial']:
                    discard.append('price_ils')
        df = df.drop(columns=discard, errors='ignore')
    df = df.loc[df.type.isin(q['types']) & df.price_millions.gt(0) & np.isfinite(df.price_millions)].copy()
    if df.empty:
        return df
    df['rooms'] = df.rooms.where(df.rooms.between(0.5, 19.5))
    df['area'] = df.area.where(plausible_area(df.area, df.rooms))
    if 'sqm_min' in q or 'sqm_max' in q:
        unit_price = (df.price_millions * 1e6).round() / df.area
        df = df.loc[unit_price.between(q.get('sqm_min', 0), q.get('sqm_max', math.inf))]
    # A future build year is not a completed building of age zero.
    df['future'] = df.age.between(-10, -1)
    df['age'] = df.age.where(df.age.between(0, 250))
    if 'floor' in df:
        df['floor'] = df.floor.where(df.floor.between(-10, 200))
    if q['project']:
        if 'sale_portion' in df:
            age_groups = {
                'future': df.future, 'new': df.age.le(2), 'old': df.age.gt(2),
                'recent': df.age.between(3, 10), 'veteran': df.age.gt(10),
                'unknown': df.age.isna() & ~df.future,
            }
            df = df.loc[age_groups[q['project']]]
        else:
            df = df.loc[df.New_Project.eq('New Project' if q['project'] == 'new' else '2nd hand')]
    df = df.assign(price=(df.price_millions * 1e6).round(), **{'deal year': pd.to_datetime(df.date).dt.year})
    return df


def _screen(df, mask):
    positions = np.flatnonzero(mask)
    if len(positions) >= MIN_RELIABLE_YEAR_SAMPLE:
        # Outlier helpers reset row indexes. Carry only the four required fields and position.
        narrow = df.loc[mask, ['price_millions', 'rooms', 'area', 'deal year']].copy()
        narrow['_position'] = positions
        narrow = remove_price_outliers_by_year(narrow)
        for metric in ('price_per_m2', 'price_per_room'):
            narrow = remove_metric_outliers(narrow, metric, by_year=True)
        positions = narrow._position.to_numpy()
    return df.take(positions)


def _quality_flags(df):
    # Same price and area bounds as valuation._usable_deals. Give each sale
    # one reason so the counts in the audit always add up.
    sqm = df.price / df.area
    return np.select(
        [df.price.le(100_000), df.area.isna(), sqm.lt(2_000), sqm.gt(MAX_PRICE_PER_M2_ILS)],
        ['מחיר עד 100,000 ₪', 'שטח חסר או לא סביר', 'פחות מ־2,000 ₪ למ״ר', 'מעל 250,000 ₪ למ״ר'],
        default='',
    )


def _variants(q):
    if q['detail']:
        return []
    choices = []
    for key, delta, bound in [('area_min', -5, 0), ('rooms_min', -.5, .5),
                              ('age_max', 5, 250), ('radius_max', 2, 500)]:
        if key not in q or (q[key] - bound) * delta >= 0:
            continue
        value = round((max if delta < 0 else min)(bound, q[key]+delta), 6)
        choices.append(dict(field=key, value=value, count=0, deals=0, cities=[]))
        if key == 'radius_max':
            q['expand_radius'] = value
    return choices


def _sample(df, q, choices, name, distance):
    """One parquet pass. Recompute yearly trimming only when a variant changes its sample."""
    masks = {}
    for key in ('rooms', 'area', 'age', 'floor'):
        for side in ('min', 'max'):
            field = key+'_'+side
            if field in q:
                masks[field] = (df[key].ge(q[field]) if side == 'min' else df[key].le(q[field])).to_numpy(dtype=bool, na_value=False)
    if 'within_radius' in df:
        masks['radius_max'] = df.within_radius.to_numpy()
    elif distance is not None:
        masks['radius_max'] = np.full(len(df), distance <= q['radius_max'])
    base = np.ones(len(df), dtype=bool)
    for m in masks.values():
        base &= m
    sample = _screen(df, base)
    if choices:
        def count(frame):
            if frame.empty:
                return 0
            keep = frame.price.between(q.get('price_min', 0), q['price_max']).to_numpy()
            if q['quality'] == 'market':
                keep &= _quality_flags(frame) == ''
            if q['clusters']:
                keep &= frame.cluster.between(q['cluster_min'], q['cluster_max']).to_numpy()
            return int(keep.sum())
        current = count(sample)
        for scenario in choices:
            field, value = scenario['field'], scenario['value']
            if masks[field].all():
                n = current
            else:
                variant = np.ones(len(df), dtype=bool)
                for k, mask in masks.items():
                    if k != field:
                        variant &= mask
                if field != 'radius_max':
                    series = df[field.split('_')[0]]
                    relaxed = series.ge(value) if field.endswith('_min') else series.le(value)
                    variant &= relaxed.to_numpy(dtype=bool, na_value=False)
                n = current if np.array_equal(variant, base) else count(_screen(df, variant))
            if n >= q['minimum']:
                scenario['count'] += 1
                scenario['deals'] += n
                if current < q['minimum']:
                    scenario['cities'].append(name)
    return sample


def _targets(prices):
    # The smallest actual ceiling covering at least the requested fraction.
    n = len(prices)
    return {str(p): int(prices[(n * p - 1) // 100]) for p in (10, 25, 50, 75)}


def _metrics(hits, total):
    result = dict(count=len(hits), total=total)
    if hits.empty:
        return result
    for key in ('price', 'rooms', 'area', 'age', 'sqm'):
        values = hits[key].to_numpy(dtype=float, na_value=np.nan)
        valid = values[~np.isnan(values)]
        result[key] = round(float(np.median(valid)), 1) if len(valid) else None
        if key in ('area', 'age'):
            result[key + '_n'] = len(valid)
    return result


def _summary(name, df, hits, prices):
    hits = hits.assign(sqm=hits.price / hits.area)
    row = _metrics(hits, len(df))
    groups = {}
    # Keep zero-hit groups so that 0% and no observations stay distinct.
    by_room = {room: part for room, part in hits.groupby('rooms')}
    for room, sample in df.groupby('rooms'):
        group = _metrics(by_room.get(room, hits.iloc[:0]), len(sample))
        group.pop('rooms', None)
        group['target'] = _targets(np.sort(sample.price.to_numpy()))['25']
        groups[f'{room:g}'] = group
    return dict(city=name, groups=groups, targets=_targets(prices),
                future=int(hits.future.sum()), **row)


def _details(df, q):
    # Drill down after the same city-wide outlier pass used for the table.
    if q['detail_zone'] is not None:
        df = df.loc[df.zone11.eq(q['detail_zone'])]
    if q['detail_area'] is not None:
        df = df.loc[df.stat_area.eq(q['detail_area'])]
    if q['detail_rooms'] is not None:
        df = df.loc[df.rooms.eq(q['detail_rooms'])]
    start = (q['page'] - 1) * 50
    page = df.sort_values('date', ascending=False, kind='stable').iloc[start:start+50].copy()
    page['date'] = page.date.astype(str)
    page['address'] = page.FULLADRESS
    if 'location_basis' in page and 'address_status' not in page:
        page.loc[page.location_basis.eq('property_reference'), 'address'] += ' (משוער)'
    fields = ['date', 'address', 'price', 'rooms', 'area', 'floor', 'age', 'future', 'type', 'reason']
    if 'sale_portion' in page:
        fields += ['sale_portion', 'price_ils', 'full_price_ils']
        fields += [key for key in REVIEW_COLUMNS if key in page]
    if q['clusters']:
        fields += ['cluster', 'zone11']
    if q['detail_keys']:
        fields.append('map_id')
    if 'quality_flags' in page:
        if 'street' in page:
            partial = page.quality_flags.str.contains('gazetteer_street', na=False)
            page.loc[partial, 'address'] = page.loc[partial, 'street'].astype(object) + ' (מספר בית חסר)'
        page['location_note'] = page.quality_flags.astype(object).map(location_note)
        if 'address_status' in page:
            page['inferred_location'] = page.address_status.eq('estimated') | page.floor_status.eq('estimated')
        else:
            page['inferred_location'] = page.location_note.ne('')
        fields.append('location_note')
    fields += [k for k in ('basis', 'meters', 'build_year', 'floor_text', 'address_status', 'floor_status', 'inferred_location') if k in page]
    if q['areas']:
        fields += ['stat_area', 'stat_area_basis']
    return dict(total=len(df), rows=page[fields].astype(object).where(page[fields].notna(), None).to_dict('records'))


def _by_gush(df, q):
    """One selected city. Use complete, comparable 12-month windows for changes."""
    work = df.assign(sqm=df.price / df.area, within=df.price.between(q.get('price_min',0),q['price_max']),
                     recent_build=df.age.le(2).where(df.age.notna()))
    by = work.groupby('Gush', observed=True)
    stats = by[['price','sqm','area','age']].median()
    stats['share'] = 100 * by.within.mean()
    stats['new'] = 100 * by.recent_build.mean()
    stats['count'] = by.size()
    stats['coverage'] = 100 * by.sqm.count() / stats['count']
    if q['months'] >= 24:
        first = pd.Timestamp(q['start']) + pd.DateOffset(years=1)
        last = pd.Timestamp(q['end']) - pd.DateOffset(years=1)
        d = pd.to_datetime(work.date)
        a = work.loc[d.lt(first)].groupby('Gush', observed=True).sqm
        b = work.loc[d.gt(last)].groupby('Gush', observed=True).sqm
        stats['change'] = ((b.median()/a.median()-1)*100).where((a.count()>=5)&(b.count()>=5))
    return {str(int(float(g))): {k: round(float(v), 1) if pd.notna(v) and np.isfinite(v) else None
                              for k,v in row.items()} for g,row in stats.to_dict('index').items()
            if str(g).split('.')[0].isdigit()}


def _classify(df, name, archive, index, clusters):
    # Unmapped and ambiguous points keep zero, never the city or block mean.
    codes = np.zeros(len(df), dtype=np.uint32)
    basis = np.zeros(len(df), dtype=np.uint8)
    if name in index['bounds']:
        ids, _, _, grades = np.frombuffer(archive.read('sales/'+name), dtype='<i4').reshape(4, -1)
        zones = np.frombuffer(clusters.read(name), dtype='<u4')
        keys = df.map_id.to_numpy()
        pos = np.minimum(ids.searchsorted(keys), len(ids)-1)
        ok = ids[pos] == keys
        codes[ok] = zones[pos[ok]]
        basis[ok] = grades[pos[ok]]
    df['zone11'] = codes // 10
    df['cluster'] = np.where(codes > 0, codes % 10 + 1, 0)
    df['basis'] = basis


def _zones(hits):
    if hits.empty:
        return []
    values = hits.assign(unit=hits.price/hits.area, parcel=hits.basis.eq(3).astype(int))
    grouped = values.groupby(['zone11', 'cluster'])
    medians = grouped[['price', 'unit', 'area', 'rooms']].median()
    medians['count'] = grouped.size()
    medians['parcel'] = grouped.parcel.sum()
    return [dict(zone=int(zone), cluster=int(level), count=int(row['count']), parcel=int(row['parcel']),
                 **{k: round(float(row[k]), 1) if pd.notna(row[k]) else None for k in ('price','unit','area','rooms')})
            for (zone, level), row in medians.iterrows()]


def search(store, payload):
    meta = catalog(store)
    q = _query(payload, meta)
    if not _SCAN.acquire(blocking=False):
        raise CalculationServiceError('חיפוש אחר עדיין מתבצע. נסו שוב בעוד כמה שניות.')
    archive = clusters = None
    coverage = dict(total=0, missing=0)
    try:
        if q['clusters']:
            clusters = ZipFile(budget_points.clusters_path())
        if q['clusters'] or 'bounds' in q or q['map_points'] or q['map_id'] is not None:
            index = budget_points.metadata(store)
            archive = ZipFile(budget_points.INDEX)
        records = store.load_manifest()['cities']
        rows, others, flagged = [], [], []
        scenarios = [dict(percent=p, ceiling=(q['price_max'] * (100 + p) + 50) // 100,
                          cities=[], deals=0, count=0) for p in (5, 10)
                     if q['price_max'] * (100 + p) <= 10**12]
        choices = _variants(q)
        lower = q.get('price_min', 0)
        for c in meta['cities']:
            name = c['name']
            if (q['detail'] and name != q['detail']) or name in q['exclude'] or (
                    q['include'] and name not in q['include']) or any(q[k] and c[k] not in q[k] for k in GEO):
                continue
            if 'population_min' in q or 'population_max' in q:
                if c['population'] is None or not q.get('population_min', 0) <= c['population'] <= q.get('population_max', math.inf):
                    continue
            distance = None
            if 'origin' in q:
                if not c['point']:
                    continue
                distance = _distance(q['origin'], c['point'])
                if not q.get('radius_min', 0) <= distance <= q.get('expand_radius', q['radius_max']):
                    continue
            if q['areas']:
                if c['code'] not in q['area_codes']:
                    continue
                q['area_values'] = pa.array([a for a in q['areas'] if a // 10000 == c['code']])
            record = records[name]
            if ((record.get('coverage') or {}).get('max_date') or '9999') < q['start'].isoformat():
                continue
            locations = None
            if 'bounds' in q:
                locations = budget_points.select(archive, index, name, q)
                if locations is None:
                    continue
            df = _read(store.data_dir / 'cities' / record['file'], q, locations)
            if df.empty:
                continue
            if clusters:
                _classify(df, name, archive, index, clusters)
            df = _sample(df, q, choices, name, distance)
            if df.empty:
                continue
            reasons = _quality_flags(df)
            suspect = reasons != ''
            if clusters:
                eligible = df.price.between(lower, q['price_max']).to_numpy()
                if q['quality'] == 'market':
                    eligible &= ~suspect
                coverage['total'] += int(eligible.sum())
                coverage['missing'] += int((eligible & df.cluster.eq(0).to_numpy()).sum())
                valid = df.cluster.between(q['cluster_min'], q['cluster_max']).to_numpy()
                df, reasons, suspect = df.loc[valid].copy(), reasons[valid], suspect[valid]
                if df.empty:
                    continue
            if q['detail']:
                df['reason'] = reasons
                if q['scope'] == 'flagged':
                    return _details(df.loc[suspect & df.price.between(lower, q['price_max'])], q)
            elif suspect.any():
                counts = Counter(reasons[suspect & df.price.between(lower, q['price_max']).to_numpy()])
                if counts:
                    flagged.append(dict(city=name, count=sum(counts.values()), reasons=dict(counts)))
            if q['quality'] == 'market' and suspect.any():
                df = df.loc[~suspect]
            if df.empty:
                continue
            hits = df.loc[df.price.between(lower, q['price_max'])]
            if q['map_id'] is not None:
                hit = hits.loc[hits.map_id.eq(q['map_id'])]
                points = budget_points.mapped_hits(archive, index, name, hit, locations)
                if not points.shape[1]:
                    return dict(rows=[], total=0)
                return _details(hit.assign(basis=int(points[3, 0])), q)
            if q['detail']:
                return _details(df if q['scope'] == 'eligible' else hits, q)
            prices = np.sort(df.price.to_numpy())
            enough = len(hits) >= q['minimum']
            row = _summary(name, df, hits, prices)
            if q['include_corrected']:
                corrected = hits.loc[hits.price_corrected]
                row['corrected_count'] = len(corrected)
                if q['map_facts'] and not corrected.empty:
                    row['corrected_sales'] = {str(i): [float(amount), note] for i, amount, note
                                              in zip(corrected.map_id, corrected.price_ils, corrected.price_review_note)}
            if clusters:
                row['zones'] = _zones(hits)
            if q['include_partial']:
                partial = hits.loc[hits.sale_portion.lt(1)]
                row['partial_count'] = len(partial)
                if q['map_facts'] and not partial.empty:
                    # Only partial rows need extra fields alongside the packed 24-byte records.
                    row['partial_sales'] = {str(i): [float(amount), float(share)] for i, amount, share
                                            in zip(partial.map_id, partial.price_ils, partial.sale_portion)}
                del partial
            if q['gush_metrics'] and 'Gush' in df:
                row['gush_metrics'] = _by_gush(df, q)
            if q['map_facts']:
                row['facts'] = budget_points.facts(archive, index, name, hits, locations)
            elif q['map_points']:
                row['points'] = budget_points.pack(budget_points.mapped_hits(archive, index, name, hits, locations))
            if locations is not None:
                sample = hits if len(hits) else df
                coords = sample[['lat', 'lon']].to_numpy()
                # Always place the symbol at an included point, even in a concave selection.
                closest = np.square(coords - coords.mean(axis=0)).sum(axis=1).argmin()
                row['marker'] = coords[closest].tolist()
                row['parcel_only'] = int(hits.basis.eq(3).sum())
            if distance is not None:
                row['distance'] = round(distance, 1)
            if q['areas']:
                row['estimated'] = int(hits.stat_area_basis.eq('gush_majority').sum())
                area_hits = hits.assign(sqm=hits.price / hits.area)
                groups = dict(tuple(area_hits.groupby('stat_area')))
                row['areas'] = {str(int(key)): _metrics(groups.get(key, area_hits.iloc[:0]), int(total))
                                for key, total in df.stat_area.value_counts().items() if total}
                del groups, area_hits
            (rows if enough else others).append(row)
            offset = prices.searchsorted(lower)
            for scenario in scenarios:
                n = int(prices.searchsorted(scenario['ceiling'], side='right') - offset)
                if n >= q['minimum']:
                    scenario['count'] += 1
                    scenario['deals'] += n
                    if not enough:
                        scenario['cities'].append(name)
            del df, hits, prices
        if q['detail']:
            return dict(rows=[], total=0)
        return dict(rows=rows, others=others, flagged=flagged, scenarios=scenarios + choices,
                    cluster_coverage=coverage if clusters else None, start=str(q['start']), end=str(q['end']))
    finally:
        if clusters:
            clusters.close()
        if archive:
            archive.close()
        _SCAN.release()
