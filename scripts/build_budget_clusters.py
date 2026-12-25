"""Run locally after building budget_points.zip, using its original city files."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import numpy as np
import shapely

from backend.services.budget_identity import fingerprint

ROOT = Path('data_over_national')
OUT = Path('backend/services')


def build():
    features = json.loads(Path('data/raw/cbs_stat_areas/5fa5cab4.geojson').read_text())['features']
    props = [f['properties'] for f in features]
    tree = shapely.STRtree([shapely.geometry.shape(f['geometry']) for f in features])
    del features
    # Retain the original CBS identifier. A 2022 statistical area can span several 2011 areas.
    ids = np.array([int(p['YISHUV_STAT11'] or 0) for p in props])
    grades = np.array([int(p['eshkol_madad2021'] or 0) for p in props])
    manifest = json.loads((ROOT/'manifest.json').read_text())
    source = OUT/'budget_points.zip'
    info = dict(points=hashlib.sha256(source.read_bytes()).hexdigest(), cities={})
    total = graded = 0
    with ZipFile(source) as points, ZipFile(OUT/'budget_clusters.zip', 'w') as out:
        def write(key, data):
            out.writestr(ZipInfo(key), data, compress_type=ZIP_DEFLATED, compresslevel=9)
        index = json.loads(points.read('index'))
        assert all(index[k] == manifest[k] for k in ('dataset_id', 'generated_at'))
        for city in index['bounds']:
            record = manifest['cities'][city]
            info['cities'][city] = fingerprint(ROOT/'cities'/record['file'])
            _, lat, lon, _ = np.frombuffer(points.read('sales/'+city), dtype='<i4').reshape(4, -1)
            result = np.zeros(len(lat), dtype='<u4')
            src, dst = tree.query(shapely.points(lon/1e5, lat/1e5), predicate='within')
            ok = ((np.bincount(src)[src] == 1) & (grades[dst] >= 1) & (grades[dst] <= 10)
                  & (ids[dst] // 10000 == int(record.get('settlement_code') or -1)))
            result[src[ok]] = ids[dst[ok]] * 10 + grades[dst[ok]] - 1
            total += len(result)
            graded += np.count_nonzero(result)
            write(city, result.tobytes())
        write('index', json.dumps(info, sort_keys=True).encode())
    print('Unique CBS area with index:', graded, '/', total)


if __name__ == '__main__':
    build()
