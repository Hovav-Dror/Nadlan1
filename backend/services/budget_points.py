"""Small, versioned, per-city blocks. No GIS runtime or live geocoding."""
import base64
import hashlib
import json
import math
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from .budget_identity import fingerprint
from .address_search import address_tokens, street_variants
from .calculations import CalculationServiceError

INDEX = Path(__file__).with_name('budget_points.zip')
LABELS = Path(__file__).with_name('budget_labels.json.gz')


def clusters_path():
    return INDEX.with_name('budget_clusters.zip')


def metadata(store):
    def load():
        manifest = store.load_manifest()
        if not INDEX.exists() or not manifest.get('generated_at'):
            return {}
        with ZipFile(INDEX) as archive:
            index = json.loads(archive.read('index'))
        if any(index[k] != manifest.get(k) for k in ('dataset_id', 'generated_at')):
            return {}
        if not clusters_path().is_file():
            return {}
        with ZipFile(clusters_path()) as companion:
            info = json.loads(companion.read('index'))
        if (hashlib.sha256(INDEX.read_bytes()).hexdigest() != info['points'] or
                info['cities'].keys() != index['bounds'].keys()):
            return {}
        for city, expected in info['cities'].items():
            record = manifest['cities'].get(city)
            if not record or fingerprint(store.data_dir/'cities'/record['file']) != expected:
                return {}
        index['clusters'] = True
        return index
    return store.metadata_cache.get_or_set('budget-point-index', load)


def addresses(meta, payload):
    if not isinstance(payload, dict) or not meta['points']:
        raise CalculationServiceError('אין נתוני מיקום למאגר הפעיל.')
    city = next((c for c in meta['cities'] if c['name'] == payload.get('city')), None)
    query = payload.get('address')
    if not city or not city['code'] or not isinstance(query, str) or not 2 <= len(query.strip()) <= 120:
        raise CalculationServiceError('יש לבחור יישוב ולהקליד רחוב ומספר בית.')
    words = address_tokens(query)
    number = int(words.pop()) if words and words[-1].isdecimal() else None
    if not words:
        raise CalculationServiceError('יש להקליד גם שם רחוב.')
    with ZipFile(INDEX) as archive:
        key = 'address/' + str(city['code'])
        if key not in archive.namelist():
            return []
        streets = json.loads(archive.read(key))
    matches = []
    for street, values in streets.items():
        tokens = address_tokens(street)
        if not any(all(any(t.startswith(w) for t in address_tokens(name)) for w in words)
                   for name in street_variants(city['name'], street)):
            continue
        for i in range(0, len(values), 2):
            if number is None or values[i] == number:
                lat, lon = divmod(values[i+1], 10000000)
                matches.append((sorted(words) != sorted(tokens), street, values[i], [lat/1e5, lon/1e5]))
                if number is None and i >= 22:
                    break
    return [dict(address=f'{street} {n}', point=point) for _, street, n, point in sorted(matches)[:12]]


def _valid_point(point):
    return (isinstance(point, list) and len(point) == 2 and
            all(type(n) in (float, int) for n in point) and 28 <= point[0] <= 35 and 33 <= point[1] <= 37)


def _cross(a, b, c):
    return (b[1]-a[1])*(c[0]-a[0]) - (b[0]-a[0])*(c[1]-a[1])


def _simple(poly):
    if len({tuple(p) for p in poly}) != len(poly):
        return False
    edges = list(zip(poly, poly[1:]+poly[:1]))
    if abs(sum(_cross(poly[0], a, b) for a, b in edges)) < 1e-12:
        return False
    for i, (a, b) in enumerate(edges):
        for c, d in edges[i+2:]:
            if a == d:
                continue
            if any(max(a[k], b[k]) < min(c[k], d[k]) or max(c[k], d[k]) < min(a[k], b[k]) for k in (0, 1)):
                continue
            if _cross(a, b, c)*_cross(a, b, d) <= 0 and _cross(c, d, a)*_cross(c, d, b) <= 0:
                return False
    return True


def configure(payload, meta, q):
    poly = payload.get('polygon')
    center = payload.get('pin')
    strict = payload.get('strict_points', False)
    origins = payload.get('origins', [])
    join = payload.get('join', 'any')
    holes = payload.get('holes', [])
    if (not isinstance(origins, list) or len(origins) > 4 or join not in ('all', 'any') or
            (origins and center is None) or not isinstance(holes, list) or len(holes) > 4 or
            (holes and poly is None and center is None)):
        raise CalculationServiceError('ניתן לבחור עד חמש נקודות ועד ארבע החרגות בשטח המסומן.')
    for extra in origins:
        if (not isinstance(extra, dict) or not _valid_point(extra.get('pin')) or
                type(extra.get('radius_max')) not in (float, int) or not 0.1 <= extra['radius_max'] <= 500):
            raise CalculationServiceError('בדקו את נקודות המוצא והמרחקים.')
    if poly is None and center is None:
        return
    if (not meta['points'] or type(strict) is not bool or payload.get('areas') or
            (poly is not None and (center is not None or 'radius_max' in q or 'radius_min' in q or payload.get('origin')))):
        raise CalculationServiceError('בחירת המיקום אינה זמינה או אינה תקינה.')
    for ring in holes + ([poly] if poly is not None else []):
        if (not isinstance(ring, list) or not 3 <= len(ring) <= 100 or
                not all(map(_valid_point, ring)) or not _simple(ring)):
            raise CalculationServiceError('יש לסמן 3–100 קודקודים שונים בלי לחצות את גבול המצולע.')
    q.update(origins=origins, join=join, holes=holes)
    if center is not None:
        if not _valid_point(center) or payload.get('origin') or not 0.1 <= q.get('radius_max', 0) <= 500:
            raise CalculationServiceError('יש לבחור נקודת מוצא ומרחק מרבי בין 0.1 ל־500 ק״מ.')
        boxes = []
        for item in [dict(pin=center, radius_max=q['radius_max']), *origins]:
            y, x = item['pin']
            dy, dx = item['radius_max']/110, item['radius_max']/90
            boxes.append([y-dy, x-dx, y+dy, x+dx])
        bounds = [op(values) for op, values in zip((min, min, max, max), zip(*boxes))]
    else:
        lat, lon = zip(*poly)
        bounds = [min(lat), min(lon), max(lat), max(lon)]
    # Round the coarse bounding box outwards. A floating point conversion
    # must not exclude a point that lies exactly on the boundary.
    q.update(pin=center, polygon=poly, strict_points=strict,
             bounds=[math.floor(n*1e5) for n in bounds[:2]] + [math.ceil(n*1e5) for n in bounds[2:]])


def _inside(lat, lon, poly):
    # Even-odd test with a separate boundary check, including horizontal edges.
    inside = np.zeros(len(lat), dtype=bool)
    boundary = inside.copy()
    for (y1, x1), (y2, x2) in zip(poly, poly[1:]+poly[:1]):
        cross = (x2-x1)*(lat-y1) - (y2-y1)*(lon-x1)
        boundary |= ((np.abs(cross) <= 1e-14) & (lon >= min(x1,x2)) & (lon <= max(x1,x2)) &
                     (lat >= min(y1,y2)) & (lat <= max(y1,y2)))
        if y1 != y2:
            inside ^= ((y1 > lat) != (y2 > lat)) & (lon < (x2-x1)*(lat-y1)/(y2-y1)+x1)
    return inside | boundary


def select(archive, index, city, q):
    box = index['bounds'].get(city)
    south, west, north, east = q['bounds']
    if q.get('expand_radius'):
        south, west, north, east = south-1820, west-2224, north+1820, east+2224
    if not box or box[0] > north or box[1] > east or box[2] < south or box[3] < west:
        return None
    raw = np.frombuffer(archive.read('sales/' + city), dtype='<i4').reshape(4, -1)
    idx, y, x, basis = raw
    possible = (y >= south) & (y <= north) & (x >= west) & (x <= east)
    if q['strict_points']:
        possible &= basis != 3
    if not possible.any():
        return None
    idx, y, x, basis = raw[:, possible]
    lat, lon = y/1e5, x/1e5
    def distance(point):
        y0, x0 = point
        h = (np.sin(np.radians(lat-y0)/2)**2 +
             math.cos(math.radians(y0))*np.cos(np.radians(lat))*np.sin(np.radians(lon-x0)/2)**2)
        return 12742 * np.arcsin(np.sqrt(h))

    if q['pin']:
        km = distance(q['pin'])
        mask = (km >= q.get('radius_min', 0)) & (km <= q.get('expand_radius', q['radius_max']))
        original = mask & (km <= q['radius_max'])
        for extra in q['origins']:
            inside = distance(extra['pin']) <= extra['radius_max']
            mask = mask & inside if q['join'] == 'all' else mask | inside
            original = original & inside if q['join'] == 'all' else original | inside
    else:
        mask = _inside(lat, lon, q['polygon'])
    for ring in q['holes']:
        mask &= ~_inside(lat, lon, ring)
    if not mask.any():
        return None
    result = {'idx': idx[mask], 'lat': lat[mask], 'lon': lon[mask], 'basis': basis[mask]}
    if q['pin']:
        if q.get('expand_radius'):
            result['within_radius'] = original[mask]
        result['meters'] = np.rint(km[mask]*1000).astype(int)
    return result


def mapped_hits(archive, index, city, hits, locations):
    """Join after all filters. Missing coordinates must not change comparison totals."""
    if hits.empty or city not in index['bounds']:
        return np.empty((4, 0), dtype='<i4')
    if locations is None:
        raw = np.frombuffer(archive.read('sales/' + city), dtype='<i4').reshape(4, -1)
        return raw[:, np.isin(raw[0], hits.map_id.to_numpy(), assume_unique=True)]
    # The spatial search already read this block and carried its coordinates through the scan.
    return np.array([hits.map_id, np.rint(hits.lat*1e5), np.rint(hits.lon*1e5), hits.basis], dtype='<i4')


def pack(points):
    # Per-sale wire record: Parquet row, latitude E5, longitude E5 (little endian).
    # 16 ASCII bytes including Base64. No per-record JSON objects or address strings.
    return base64.b64encode(points[:3].T.tobytes()).decode('ascii')


def facts(archive, index, city, hits, locations):
    """One 24-byte record per hit, including unlocated sales for unbiased summaries.

    Little-endian aligned with budget-view.js. Price uses 40 bits for high ceilings.
    Dates are days from 1970. Full addresses stay in paginated detail reads.
    """
    if hits.empty:
        return ''
    out = np.zeros(len(hits), dtype=[('id','<i4'), ('y','<i4'), ('x','<i4'),
                                    ('ils','<u4'), ('area','<f4'), ('high','u1'),
                                    ('rooms','u1'), ('day','<u2')])
    out['id'] = hits.map_id
    coords = mapped_hits(archive, index, city, hits, locations)
    if coords.shape[1]:
        order = np.argsort(out['id'])
        pos = order[np.searchsorted(out['id'][order], coords[0])]
        out['y'][pos], out['x'][pos] = coords[1:3]
    price = hits.price.to_numpy(dtype=np.int64)
    out['ils'], out['high'] = price, price >> 32
    out['area'] = hits.area.to_numpy(dtype=float, na_value=np.nan)
    out['rooms'] = (hits.rooms.fillna(0)*2).round()
    out['day'] = hits.date.to_numpy(dtype='datetime64[D]').astype(int)
    return base64.b64encode(out.tobytes()).decode('ascii')
