#!/usr/bin/env python3
"""Build the national OVER dataset: every settlement, enriched for low-memory serving.

Runs on the development machine only. The server receives the output directory,
never the raw inputs. Every input is a bulk file from OVER's storage (the Tax
Authority register, GovMap's deal layer, CBS statistical areas, the national gush
layer), so nothing here calls a government site.

Location enrichment, in order, never overwriting a value already present:
1. legacy strict match and legacy property reference (the 20 original cities,
   unchanged from scripts/import_over_pilot.py and link_over_pilot_locations.py);
2. GovMap, same deal (unit + date + amount): address and that deal's floor;
3. GovMap, same unit (gush-chelka-sub_chelka) when all its deals agree:
   address, and floor when all known floors agree;
4. GovMap, same parcel (gush-chelka) when all its deals agree: address only.

Each row records which step supplied its address in ``location_basis``.

    .venv/bin/python scripts/build_over_national.py --output-root data_over_national
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from shapely.geometry import shape

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_over_pilot import RUNTIME, coverage, transform  # noqa: E402
from link_over_pilot_locations import link_locations  # noqa: E402
from profile_over_nadlan import RAW, local_path  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
GOVMAP = ROOT / 'data/raw/govmap_deals_v10/govmap_deals_v10.parquet'
GOVMAP_SOURCE = {'label': 'GovMap — עסקאות נדל"ן (שכבה 16), דרך גרסאות לעם', 'version': 10,
                 'detected_at': '2026-12-04', 'url': 'https://www.over.org.il/versions/13e7d99a-1991-48ef-b382-3c3895aa7b04'}
STAT22 = ROOT / 'data/raw/cbs_stat_areas/a13c151c.geojson'
SOCIO11 = ROOT / 'data/raw/cbs_stat_areas/5fa5cab4.geojson'
GUSH_LAYER = ROOT / 'data/raw/gush_shape/sub_gush_all.geojson.gz'
LEGACY = ROOT / 'data'

REFERENCE_BASES = ['property_reference', 'govmap_property', 'govmap_building']

# Columns the running app never reads; kept in the raw build only.
DROP = ['source_file', 'source_row', 'source', 'source_version', 'legacy_record_id']

UNITS = {'אחת': 1, 'אחד': 1, 'שתים': 2, 'שתיים': 2, 'שניים': 2, 'שלוש': 3, 'שלושה': 3, 'ארבע': 4,
         'ארבעה': 4, 'חמש': 5, 'חמישה': 5, 'שש': 6, 'שישה': 6, 'שבע': 7, 'שבעה': 7, 'שמונה': 8,
         'תשע': 9, 'תשעה': 9}
ORDINALS = {'קרקע': 0, 'ראשונה': 1, 'שניה': 2, 'שנייה': 2, 'שלישית': 3, 'רביעית': 4, 'חמישית': 5,
            'שישית': 6, 'שביעית': 7, 'שמינית': 8, 'תשיעית': 9, 'עשירית': 10, 'מרתף': -1}
TENS = {'עשרים': 20, 'שלושים': 30, 'ארבעים': 40, 'חמישים': 50, 'שישים': 60}


def parse_floor(text: object) -> float:
    """One floor from GovMap's text; NaN for ranges, letters and anything unclear."""
    if text is None or (isinstance(text, float) and np.isnan(text)):
        return np.nan
    s = re.sub(r'[‎‏]', '', str(text)).strip()
    if not s:
        return np.nan
    m = re.fullmatch(r'קומה\s*(-?\d+)', s) or re.fullmatch(r'(-?\d+)', s)
    if m:
        return float(m.group(1))
    if s in ORDINALS:
        return float(ORDINALS[s])
    m = re.fullmatch(r'(\S+) עשרה', s)
    if m and m.group(1) in UNITS:
        return float(10 + UNITS[m.group(1)])
    m = re.fullmatch(r'(\S+)(?: ו(\S+))?', s)
    if m and m.group(1) in TENS and (m.group(2) is None or m.group(2) in UNITS):
        return float(TENS[m.group(1)] + (UNITS[m.group(2)] if m.group(2) else 0))
    return np.nan


def load_govmap() -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series, pd.Series]:
    cols = ['gushNum', 'parcelNum', 'subParcelNum', 'dealDate', 'dealAmount', 'streetNameHeb',
            'houseNum', 'floorNo', 'geometry']
    g = pq.read_table(GOVMAP, columns=cols).to_pandas()
    ok = g.gushNum.gt(0) & g.parcelNum.gt(0)
    g = g[ok].copy()
    g['parcel'] = g.gushNum.astype('int64').astype(str) + '-' + g.parcelNum.astype('int64').astype(str)
    g['unit'] = g.parcel + '-' + g.subParcelNum.fillna(0).astype('int64').astype(str)
    g['date'] = g.dealDate.dt.tz_convert('Asia/Jerusalem').dt.strftime('%Y-%m-%d')
    street = g.streetNameHeb.astype('string').str.strip().replace('', pd.NA)
    house = g.houseNum.where(g.houseNum.gt(0))
    g['street'] = street
    g['addr'] = (street + ' ' + house.astype('Int64').astype('string')).where(street.notna() & house.notna())
    g['floor'] = g.floorNo.map(parse_floor).where(lambda x: x.between(-5, 120))

    ga = g[g.addr.notna()]
    exact = ga.drop_duplicates(['unit', 'date', 'dealAmount'], keep=False)[['unit', 'date', 'dealAmount', 'street', 'addr', 'floor']]

    def consistent(frame: pd.DataFrame, key: str, cols: list[str]) -> pd.DataFrame:
        agg = frame.groupby(key).agg(**{f'n_{c}': (c, 'nunique') for c in cols},
                                     **{c: (c, 'first') for c in cols})
        return agg

    unit = consistent(ga, 'unit', ['addr', 'street'])
    unit = unit[(unit.n_addr == 1) & (unit.n_street == 1)][['addr', 'street']]
    floors = g.dropna(subset=['floor']).groupby('unit').floor.agg(['nunique', 'first'])
    unit_floor = floors.loc[floors['nunique'] == 1, 'first']
    parcel = consistent(ga, 'parcel', ['addr', 'street'])
    parcel = parcel[(parcel.n_addr == 1) & (parcel.n_street == 1)][['addr', 'street']]

    pts = g.dropna(subset=['geometry']).drop_duplicates('parcel')[['parcel', 'geometry']]
    geoms = shapely.from_wkb(pts.geometry.values)
    # A one-point MultiPoint per building; take its centroid as the point.
    pts = pd.Series(shapely.centroid(geoms), index=pts.parcel.values)
    print('govmap: rows', len(g), 'exact', len(exact), 'units', len(unit), 'unit floors', len(unit_floor),
          'parcels', len(parcel), 'points', len(pts), flush=True)
    return exact, unit, unit_floor, parcel, pts


def load_layer(path: Path, fields: list[str]) -> tuple[list, pd.DataFrame]:
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8') as fh:
        data = json.load(fh)
    geoms, rows = [], []
    for f in data['features']:
        if not f.get('geometry'):
            continue
        geoms.append(shapely.make_valid(shape(f['geometry'])))
        rows.append({k: f['properties'].get(k) for k in fields})
    return geoms, pd.DataFrame(rows)


class AreaIndex:
    """CBS statistical areas: 2022 division (code, population) and 2011 (socio cluster)."""

    def __init__(self):
        self.g22, self.p22 = load_layer(STAT22, ['YISHUV_STAT22', 'Pop_Total', 'Main_Function_Txt'])
        self.g11, self.p11 = load_layer(SOCIO11, ['YISHUV_STAT11', 'eshkol_madad2021'])
        self.t22, self.t11 = shapely.STRtree(self.g22), shapely.STRtree(self.g11)

    @staticmethod
    def _locate(tree, points: np.ndarray) -> np.ndarray:
        out = np.full(len(points), -1)
        if len(points):
            src, dst = tree.query(points, predicate='within')
            out[src] = dst
        return out

    def by_points(self, points: pd.Series) -> pd.DataFrame:
        arr = points.values
        i22, i11 = self._locate(self.t22, arr), self._locate(self.t11, arr)
        return self._frame(points.index, i22, i11)

    def by_polygons(self, polys: pd.Series, share: float = .8) -> pd.DataFrame:
        """An area only when one area holds at least ``share`` of the polygon."""
        def majority(tree, geoms):
            out = np.full(len(polys), -1)
            src, dst = tree.query(polys.values, predicate='intersects')
            if not len(src):
                return out
            inter = shapely.area(shapely.intersection(polys.values[src], np.asarray(geoms, dtype=object)[dst]))
            frame = pd.DataFrame({'s': src, 'd': dst, 'a': inter})
            frame['frac'] = frame.a / shapely.area(polys.values[frame.s])
            best = frame.sort_values('frac').drop_duplicates('s', keep='last')
            best = best[best.frac >= share]
            out[best.s.values] = best.d.values
            return out
        return self._frame(polys.index, majority(self.t22, self.g22), majority(self.t11, self.g11))

    def _frame(self, index, i22, i11) -> pd.DataFrame:
        def pick(table, idx, col):
            vals = pd.to_numeric(table[col], errors='coerce').to_numpy(dtype=float)
            return np.where(idx >= 0, vals[np.clip(idx, 0, None)], np.nan)
        return pd.DataFrame({
            'stat_area': pick(self.p22, i22, 'YISHUV_STAT22'),
            'stat_area_population': pick(self.p22, i22, 'Pop_Total'),
            'socio_cluster': pick(self.p11, i11, 'eshkol_madad2021'),
        }, index=index)


def enrich_govmap(df: pd.DataFrame, exact, unit, unit_floor, parcel) -> pd.DataFrame:
    if 'location_basis' not in df:
        df['location_basis'] = 'unmatched'
        for col in ['street', 'FULLADRESS', 'floor']:
            df['verified_' + col] = df[col]
        df['location_reference_id'] = None
    df['street'] = df.street.astype('object')
    df['FULLADRESS'] = df.FULLADRESS.astype('object')
    key = df.GUSH.astype('string')
    pkey = key.str.rsplit('-', n=1).str[0]
    date = pd.to_datetime(df.date).dt.strftime('%Y-%m-%d')
    city = df.city.astype(str)
    missing = df.FULLADRESS.isna()

    probe = pd.DataFrame({'unit': key, 'date': date, 'dealAmount': df.deal_amount}, index=df.index)
    hit = probe[missing].reset_index().merge(exact, on=['unit', 'date', 'dealAmount'], how='inner').set_index('index')
    steps = [('govmap_transaction', hit.street, hit.addr, hit.floor)]
    u = key.map(unit.addr)
    steps.append(('govmap_property', key.map(unit.street), u, key.map(unit_floor)))
    steps.append(('govmap_building', pkey.map(parcel.street), pkey.map(parcel.addr), None))
    for basis, street, addr, floor in steps:
        mask = df.FULLADRESS.isna() & addr.reindex(df.index).notna()
        idx = df.index[mask]
        df.loc[idx, 'street'] = street.reindex(idx).values
        df.loc[idx, 'FULLADRESS'] = (addr.reindex(idx) + ', ' + city.reindex(idx)).values
        df.loc[idx, 'location_basis'] = basis
        df.loc[idx, 'location_reference_id'] = 'govmap:' + key.reindex(idx)
        if floor is not None:
            f = floor.reindex(idx)
            fill = df.loc[idx, 'floor'].isna() & f.notna()
            df.loc[idx[fill.values], 'floor'] = f[fill].values
    # A known unit's floor also fills rows whose address came from elsewhere.
    f = key.map(unit_floor)
    fill = df.floor.isna() & f.notna()
    df.loc[fill, 'floor'] = f[fill]
    df['floor'] = pd.to_numeric(df.floor, errors='coerce')
    return df


def street_key(name: str) -> str:
    """Spelling-blind key: the same words in any order, ignoring quotes and hyphens."""
    return ' '.join(sorted(re.sub(r'[-־–"\'׳״]', ' ', name).split()))


def unify_street_spellings(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """One spelling per street within a city.

    Legacy rows write a street surname first ("בויאר אברהם") and GovMap rows first
    name first ("אברהם בויאר"), so one street showed up twice. Every spelling with
    the same words becomes the one most deals use; the address prefix follows.
    """
    streets = df.street.dropna().astype(str)
    if streets.empty:
        return df, {}
    # value_counts is sorted by count (ties by first seen), so the first spelling per key wins.
    canonical: dict[str, str] = {}
    rename: dict[str, str] = {}
    for spelling in streets.value_counts().index:
        winner = canonical.setdefault(street_key(spelling), spelling)
        if winner != spelling:
            rename[spelling] = winner
    if not rename:
        return df, {}
    old = df.street.astype('object')
    mask = old.isin(list(rename))
    df['street'] = old
    df.loc[mask, 'street'] = old[mask].map(rename)
    addr = df.FULLADRESS.astype('object')
    fixed = [rename[o] + a[len(o):] if isinstance(a, str) and (a == o or a.startswith(o + ' ')) else a
             for o, a in zip(old[mask], addr[mask])]
    addr.loc[mask] = fixed
    df['FULLADRESS'] = addr
    return df, rename


def compact(df: pd.DataFrame) -> pd.DataFrame:
    df = df.drop(columns=[c for c in DROP if c in df])
    for col in ['stat_area', 'stat_area_population', 'socio_cluster']:
        if col in df:
            df[col] = df[col].astype('Float64').round().astype('Int64')
    for col in df.columns:
        if df[col].dtype == object:
            non_null = df[col].dropna()
            if len(non_null) and non_null.map(type).eq(str).all() or not len(non_null):
                df[col] = df[col].astype('string')
    return df


def file_name(city: str, code: str, legacy_files: dict) -> str:
    if city in legacy_files:
        return legacy_files[city]
    if code and code.isdigit():
        return f's{int(code)}.parquet'
    return 'x' + hashlib.sha1(city.encode()).hexdigest()[:10] + '.parquet'


def polygons_table(gush_geoms, gush_props: pd.DataFrame) -> pa.Table:
    """National gush polygons, simplified, one row per sub-gush, sorted by gush."""
    simple = shapely.simplify(np.asarray(gush_geoms, dtype=object), 0.00002, preserve_topology=True)
    rows = []
    for geom, (_, p) in zip(simple, gush_props.iterrows()):
        if geom is None or geom.is_empty:
            continue
        gj = shapely.geometry.mapping(geom)
        gj = json.loads(json.dumps(gj), parse_float=lambda x: round(float(x), 6))
        props = {k: (None if isinstance(v, float) and np.isnan(v) else v) for k, v in p.items()}
        rows.append({'gush': int(p.GUSH_NUM), 'properties': json.dumps(props, ensure_ascii=False),
                     'geometry': json.dumps(gj, separators=(',', ':'))})
    table = pd.DataFrame(rows).sort_values('gush')
    return pa.Table.from_pandas(table, preserve_index=False)


def prepare(cache: Path | None) -> dict:
    """GovMap lookups, area assignments and the gush layer; cached between partial builds."""
    import pickle
    if cache and cache.exists():
        return pickle.loads(cache.read_bytes())
    exact, unit, unit_floor, parcel, points = load_govmap()
    areas = AreaIndex()
    gush_geoms, gush_props = load_layer(GUSH_LAYER, ['GUSH_NUM', 'GUSH_SUFFI', 'SUB_GUSH_I', 'STATUS_TEX',
                                                     'LOCALITY_N', 'REG_MUN_NA', 'COUNTY_NAM', 'REGION_NAM'])
    gush_props['GUSH_NUM'] = pd.to_numeric(gush_props.GUSH_NUM, errors='coerce')
    # Gush fallback for the socio-economic areas: the whole gush, majority rule.
    whole = pd.Series(gush_geoms, index=gush_props.GUSH_NUM.values)
    whole = whole[whole.index.notna()]
    whole = whole.groupby(level=0).agg(lambda s: shapely.union_all(list(s)))
    result = {'govmap': (exact, unit, unit_floor, parcel), 'gush_geoms': gush_geoms, 'gush_props': gush_props,
              'gush_area': areas.by_polygons(whole), 'parcel_area': areas.by_points(points)}
    if cache:
        cache.write_bytes(pickle.dumps(result))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output-root', type=Path, default=ROOT / 'data_over_national')
    parser.add_argument('--only', nargs='*', help='settlement names, for a quick partial build')
    parser.add_argument('--prep-cache', type=Path, help='pickle of the prepared lookups, reused when present')
    args = parser.parse_args()
    target = args.output_root.resolve()
    if target == LEGACY or target.exists():
        raise SystemExit('Use a new output directory; existing data is never overwritten.')

    versions = json.loads((RAW / 'metadata/versions.json').read_text())
    version = max(versions, key=lambda x: x['version_number'])
    cutoff = pd.Timestamp(version['detected_at']).tz_convert(None).normalize()
    inventory = {r['url']: r for r in json.loads((RAW / 'download_manifest.json').read_text())['files']}
    legacy_manifest = json.loads((LEGACY / 'manifest.json').read_text())
    legacy_files = {c: r['file'] for c, r in legacy_manifest['cities'].items()}

    prepared = prepare(args.prep_cache)
    exact, unit, unit_floor, parcel = prepared['govmap']
    gush_geoms, gush_props = prepared['gush_geoms'], prepared['gush_props']
    gush_area, parcel_area = prepared['gush_area'], prepared['parcel_area']
    print('areas: parcels', int(parcel_area.stat_area.notna().sum()), 'gushes', int(gush_area.stat_area.notna().sum()), flush=True)
    gush_locality = gush_props.dropna(subset=['GUSH_NUM']).groupby('GUSH_NUM').LOCALITY_N.agg(
        lambda s: s.dropna().iloc[0] if s.dropna().nunique() == 1 else None).dropna()

    raw_frames = []
    for resource in version['resources']:
        path = local_path(resource)
        info = inventory[resource['download_url']]
        if hashlib.sha256(path.read_bytes()).hexdigest() != info['sha256']:
            raise ValueError(f'Checksum mismatch: {path}')
        raw = pd.read_csv(path, dtype=str, keep_default_na=False)
        if len(raw) != info['rows']:
            raise ValueError(f'Row count mismatch: {path}')
        raw['_source_file'] = path.name
        raw['_source_row'] = raw.index + 2
        raw_frames.append(raw)
    raw = pd.concat(raw_frames, ignore_index=True)
    raw['settlement'] = raw.settlement.str.strip()
    # Rows without a settlement name: the gush layer names the locality when it is unambiguous.
    blank = raw.settlement.eq('')
    gush_num = pd.to_numeric(raw.gush, errors='coerce')
    raw.loc[blank, 'settlement'] = gush_num[blank].map(gush_locality).fillna('')
    unassigned = int(raw.settlement.eq('').sum())
    raw = raw[raw.settlement.ne('')]
    codes = raw[raw.settlement_code.str.strip().ne('')].groupby('settlement').settlement_code.first()

    target.mkdir(parents=True)
    (target / 'cities').mkdir()
    (target / 'metadata').mkdir()
    manifest = {'app': 'nadlan2', 'dataset_id': f'over-national-v{version["version_number"]}-govmap-v10',
                'generated_at': datetime.now(timezone.utc).isoformat(), 'required_city_columns': RUNTIME,
                'source': {'label': 'גרסאות לעם — רשות המסים, כל היישובים', 'url': 'https://www.over.org.il/versions/fd06f5ae-8a4f-4120-b275-8a514ad23499',
                           'version': version['version_number'], 'detected_at': version['detected_at'],
                           'location_references': True, 'enrichment_sources': [GOVMAP_SOURCE]},
                'default_filters': {'sale_portion': 'full'}, 'cities': {}, 'metadata': {}}
    descriptions, lookups, report, types = [], [], [], set()
    # One invalid key: transform() needs a legacy frame, and this row can never match.
    empty_legacy = pd.DataFrame({'GUSH': ['0-0-0'], 'date': [pd.NaT], 'price_millions': [np.nan], 'area': [np.nan],
                                 'rooms': [np.nan], 'build_year': [np.nan], 'street': [None], 'FULLADRESS': [None],
                                 'floor': [np.nan], 'build_floors': [np.nan]})
    names = sorted(raw.settlement.unique()) if not args.only else args.only
    for city in names:
        part = raw[raw.settlement.eq(city)]
        source_file = part._source_file.iloc[0]
        legacy = pd.read_parquet(LEGACY / 'cities' / legacy_files[city]) if city in legacy_files else empty_legacy
        df = transform(part.reset_index(drop=True), legacy, city=city, source_file=source_file,
                       source_version=version['version_number'], cutoff=cutoff)
        if df.empty:
            continue
        # transform numbers rows within its input; keep the true file line instead.
        rows = part._source_row.reset_index(drop=True).reindex(df.index)
        files = part._source_file.reset_index(drop=True).reindex(df.index)
        df['source_id'] = files + ':' + rows.astype(str)
        if city in legacy_files:
            df = link_locations(df, legacy, city)
        df = enrich_govmap(df, exact, unit, unit_floor, parcel)
        df, _ = unify_street_spellings(df)
        pkey = df.GUSH.astype('string').str.rsplit('-', n=1).str[0]
        by_parcel = parcel_area.reindex(pkey.values).set_axis(df.index)
        by_gush = gush_area.reindex(pd.to_numeric(df.Gush, errors='coerce').values).set_axis(df.index)
        df['stat_area_basis'] = np.where(by_parcel.stat_area.notna(), 'parcel_point',
                                         np.where(by_gush.stat_area.notna(), 'gush_majority', None))
        for col in ['stat_area', 'stat_area_population']:
            df[col] = by_parcel[col].fillna(by_gush[col])
        df['socio_cluster'] = by_parcel.socio_cluster.fillna(by_gush.socio_cluster)
        flags = pd.Series('', index=df.index)
        for flag, col in [('missing_address', 'FULLADRESS'), ('missing_floor', 'floor'), ('missing_area', 'area'), ('missing_rooms', 'rooms')]:
            m = df[col].isna()
            flags[m] += flag + ';'
        # A same-deal match is not a reference; only unit, building and legacy references are.
        flags[df.location_basis.isin(REFERENCE_BASES)] += 'location_reference;'
        df['quality_flags'] = flags.str.rstrip(';')
        code = str(codes.get(city, '') or '').strip()
        name = file_name(city, code, legacy_files)
        df = compact(df)
        df.to_parquet(target / 'cities' / name, index=False, compression='zstd')
        cov = coverage(df)
        cov['reference_linked_transactions'] = int(df.location_basis.isin(REFERENCE_BASES).sum())
        cov['location_basis'] = {k: int(v) for k, v in df.location_basis.value_counts().items()}
        cov['with_socio_cluster'] = int(df.socio_cluster.notna().sum())
        manifest['cities'][city] = {'file': name, 'rows': len(df), 'settlement_code': code or None, 'coverage': cov}
        report.append({'city': city, **{k: v for k, v in cov.items() if k != 'location_basis'}})
        types.update(df['apt type'].dropna().unique())
        lookups.append(df.dropna(subset=['Gush', 'street'])[['city', 'street', 'Gush']].drop_duplicates())
        groups = df.dropna(subset=['Gush']).groupby('Gush').size().rename('n').reset_index()
        representative = df.dropna(subset=['Gush', 'street']).groupby('Gush').street.agg(lambda x: x.value_counts().index[0])
        groups['street'] = groups.Gush.map(representative)
        groups['city'] = city
        groups['Gush_desc'] = groups.Gush.astype(int).astype(str) + ' — ' + city
        descriptions.append(groups)
        if len(df) > 20000:
            print(city, len(df), cov['location_basis'], flush=True)

    for name, frames in [('gush_descriptions', descriptions), ('unique_gush_streets', lookups)]:
        meta = pd.concat(frames, ignore_index=True)
        for col in meta.columns:
            if meta[col].dtype == object:
                meta[col] = meta[col].astype('string')
        meta.to_parquet(target / 'metadata' / f'{name}.parquet', index=False)
        manifest['metadata'][name] = {'file': f'metadata/{name}.parquet', 'rows': len(meta)}
    (target / 'metadata/apt_types.json').write_text(json.dumps({'apt_types': sorted(types)}, ensure_ascii=False, indent=2))
    manifest['metadata']['apt_types'] = {'file': 'metadata/apt_types.json', 'rows': len(types)}
    info = legacy_manifest['metadata']['sp500_shekels']
    (target / info['file']).write_bytes((LEGACY / info['file']).read_bytes())
    manifest['metadata']['sp500_shekels'] = info
    poly = polygons_table(gush_geoms, gush_props)
    pq.write_table(poly, target / 'metadata/gush_polygons.parquet', row_group_size=500, compression='zstd')
    manifest['metadata']['gush_polygons'] = {
        'file': 'metadata/gush_polygons.parquet', 'rows': poly.num_rows,
        'source': {'name': 'שכבת גושים (גושים shape)', 'url': 'https://www.over.org.il/versions/e14fd895-d3dd-4ac4-84c3-690905bf140a',
                   'disclaimer': 'Cadastral data is informational, not legal proof of block boundaries.'}}
    manifest['city_count'] = len(manifest['cities'])
    manifest['total_city_rows'] = sum(r['rows'] for r in manifest['cities'].values())
    manifest['unassigned_rows'] = unassigned
    manifest['location_policy'] = {
        'order': ['strict_transaction', 'property_reference', 'govmap_transaction', 'govmap_property', 'govmap_building'],
        'govmap_transaction': 'same gush-chelka-sub_chelka, date and amount, unique in GovMap; address and that deal\'s floor',
        'govmap_property': 'same gush-chelka-sub_chelka; every GovMap deal of the unit has the same address; floor only when all known floors agree',
        'govmap_building': 'same gush-chelka; every GovMap deal of the parcel has the same address; no floor',
        'never': 'source amounts, areas, rooms and dates are never replaced'}
    manifest['area_policy'] = {
        'stat_area': 'CBS statistical area, 2022 division (YISHUV_STAT22), with its 2024 population',
        'socio_cluster': 'CBS socio-economic cluster 1-10, 2021 index on the 2011 division',
        'parcel_point': 'the parcel\'s GovMap building point lies inside the area',
        'gush_majority': 'no point: at least 80% of the gush lies inside one area'}
    (target / 'import_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    (target / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print('Complete:', target, manifest['city_count'], manifest['total_city_rows'], 'unassigned', unassigned, flush=True)


if __name__ == '__main__':
    main()
