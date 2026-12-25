"""Run python -m backend.verify_budget_points. No browser or raw inputs."""
import base64
from datetime import date
import gzip
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .app import create_app
from .config import Config
from .services import budget_points as geo
from .services import history_points


def verify(root):
    class Fixture(Config):
        DATA_DIR = root

    n = 8197
    (root / 'cities').mkdir()
    (root / 'metadata').mkdir()
    (root / 'metadata/apt_types.json').write_text(json.dumps({'apt_types': ['דירה']}))
    record = dict(file='test.parquet', settlement_code='5000', coverage={'max_date':'2026-09-17'})
    city = 'תל אביב -יפו'
    identity = dict(dataset_id='test', generated_at='snapshot-1')
    manifest = dict(**identity, cities={city: record}, metadata={})
    (root / 'manifest.json').write_text(json.dumps(manifest))
    pq.write_table(pa.table({
        'date':[date(2026, 9, 17)]*n, 'price_millions':[2.0]*n, 'area':[80]*n, 'rooms':[3]*n,
        'sale_portion':[1.0]*n, 'building age':[20]*n, 'floor':[1]*n, 'apt type':['דירה']*n,
        'FULLADRESS':[str(i) for i in range(n)],
        'Gush':[123]*n,
        'stat_area':[50000001]*(n-3)+[50000002]*3, 'stat_area_basis':['parcel_point']*n,
    }), root / 'cities/test.parquet', row_group_size=4200)
    # Includes vertices, an edge, a point outside a concavity, and an interior parcel.
    coords = np.array([[0,8191,8192,8193,8194,8195],
                       [3200000,3200000,3200100,3200200,3200200,3200050],
                       [3480000,3480100,3480000,3480200,3480100,3480050],
                       [1,2,1,2,1,3]], dtype='<i4')
    with ZipFile(root/'points.zip', 'w') as z:
        z.writestr('index', json.dumps(dict(**identity, bounds={city:[3200000,3480000,3200200,3480200]},
                                            address_codes=[5000])))
        z.writestr('sales/'+city, coords.tobytes())
        z.writestr('address/5000', json.dumps({'רחוב הרצל':[1,32000003480000,10,32001003480100]}))
    with ZipFile(geo.clusters_path(), 'w') as z:
        z.writestr('index', json.dumps(dict(points=geo.hashlib.sha256(geo.INDEX.read_bytes()).hexdigest(),
                                            cities={city:geo.fingerprint(root/'cities/test.parquet')})))
        z.writestr(city, np.array([500000018,500000018,0,500000022,500000022,500000018],dtype='<u4').tobytes())
    client = create_app(Fixture).test_client()
    assert client.get('/api/budget').json['data']['points']
    addr = client.post('/api/budget/addresses', json=dict(city=city,address='הרצל 1')).json['data']
    assert addr == [dict(address='רחוב הרצל 1',point=[32.,34.8])]
    poly = [[32,34.8],[32,34.802],[32.001,34.802],[32.001,34.801],[32.002,34.801],[32.002,34.8]]
    base = dict(price_max=2000000, minimum=1)

    def search(**q):
        r = client.post('/api/budget', json={**base, **q})
        assert r.status_code == 200, r.json
        return r.json['data']['rows']

    row = search(polygon=poly)[0]
    assert row['count'] == row['total'] == 5 and row['parcel_only'] == 1
    assert 'points' not in row
    hole = [[32.0003,34.8003],[32.0003,34.8007],[32.0007,34.8007],[32.0007,34.8003]]
    assert search(polygon=poly, holes=[hole])[0]['count'] == 4
    origin = dict(pin=[32,34.8], radius_max=.1)
    extra = [dict(pin=[32.002,34.802],radius_max=.11)]
    assert search(**origin, origins=extra)[0]['count'] == 5
    assert not search(**origin, origins=extra, join='all')
    assert search(**origin, origins=extra, holes=[hole])[0]['count'] == 4
    assert search(**origin, origins=extra, radius_min=.09)[0]['count'] == 3
    assert search(**origin, origins=extra, join='all', detail=city) == []
    assert search(cluster_min=8)[0]['count'] == 3
    assert search(cluster_min=8,polygon=poly,strict_points=True)[0]['count'] == 2
    assert search(cluster_max=4)[0]['zones'][0]['count'] == 2
    assert len(search(cluster_min=1,detail=city,detail_zone=50000001)) == 3
    assert not search(cluster_min=8,detail=city,map_id=8192)
    for invalid in [dict(cluster_min=0),dict(cluster_min=True),dict(cluster_min=8,cluster_max=3),
                    dict(origins=extra),dict(**origin,origins=extra*5),dict(**origin,join='none'),
                    dict(**origin,holes=[hole[:2]]),dict(holes=[hole]),dict(**origin,origins=[{}])]:
        assert client.post('/api/budget',json={**base,**invalid}).status_code == 400
    def mapped(**q):
        r = search(map_points=True, **q)[0]
        packed = r.pop('points')
        points = np.frombuffer(base64.b64decode(packed), dtype='<i4').reshape(-1, 3)
        assert len(packed) == 16 * len(points)
        assert r == search(**q)[0]
        return points

    # Keep unmapped transactions in the ordinary table and retain original row
    # positions across both Parquet batches, spatial filters and price filters.
    assert search()[0]['count'] == n
    opts = dict(**base, map_points=True, map_facts=True, include=[city], gush_metrics=True)
    plain = client.post('/api/budget', json=opts, headers={'Accept-Encoding':'identity'})
    compressed = client.post('/api/budget', json=opts, headers={'Accept-Encoding':'gzip'})
    assert compressed.headers['Content-Encoding'] == 'gzip'
    assert json.loads(gzip.decompress(compressed.data)) == plain.json
    rich = plain.json['data']['rows'][0]
    assert rich['gush_metrics']['123']['sqm'] == 25000 and rich['gush_metrics']['123']['share'] == 100
    assert search(sqm_min=25000, sqm_max=25000)[0]['count'] == n
    assert not search(sqm_min=25001)
    facts = list(struct.iter_unpack('<iiiIfBBH',base64.b64decode(rich['facts'])))
    assert len(facts) == n and sum(y!=0 for _,y,*_ in facts)==6
    assert next(r for r in facts if r[0]==8195)[1:7] == (3200050,3480050,2000000,80,0,6)
    assert search(detail=city, map_facts=True)[1]['map_id'] == 1  # Unlocated sales can still be saved.
    with ZipFile(root/'historical.zip','w') as z:
        z.writestr('1',np.array([[123,123],[3,5],[0,2],[3200100,3200200],[3480000,3480200]],dtype='<i4').tobytes())
    with patch.object(history_points,'INDEX',root/'historical.zip'):
        keys=['0123-003-1','123-5-2','123-5-1','123-0-1','garbage']
        lookup=client.post('/api/history-points',json=dict(keys=keys))
        assert lookup.json['data']==[[32.001,34.8,3],[32.002,34.802,2],None,None,None]
        assert client.post('/api/history-points',json=dict(keys=keys*1001)).status_code == 400
    np.testing.assert_array_equal(mapped(), coords[:3].T)
    assert mapped(areas=[50000002])[:, 0].tolist() == [8194, 8195]
    assert mapped(polygon=poly)[:, 0].tolist() == [0,8191,8192,8194,8195]
    assert mapped(polygon=poly, strict_points=True)[:, 0].tolist() == [0,8191,8192,8194]
    assert search(detail=city, map_id=8195)[0]['basis'] == 3
    assert search(detail=city, map_id=0)[0]['address'] == '0'
    assert not search(detail=city, map_id=1)
    assert not search(detail=city, map_id=8195, price_max=1900000)
    assert not search(detail=city, map_id=8193, polygon=poly)
    assert not search(detail=city, map_id=8195, polygon=poly, strict_points=True)
    assert not search(detail=city, map_id=0, areas=[50000002])
    assert search(polygon=poly[::-1], strict_points=True)[0]['count'] == 4
    rows = search(polygon=poly, detail=city)
    assert [r['address'] for r in rows] == ['0','8191','8192','8194','8195']
    assert [r['basis'] for r in rows] == [1,2,1,1,3]
    q = dict(pin=[32,34.8],radius_max=.1)
    assert mapped(**q)[:, 0].tolist() == [0,8191,8195]
    assert 50 < search(detail=city, map_id=8195, **q)[0]['meters'] < 100
    assert len(search(detail=city,**q)) == 3
    assert search(**q,strict_points=True)[0]['count'] == 2
    assert all(50 <= r['meters'] <= 100 for r in search(**q,radius_min=.05,detail=city))
    assert not search(pin=[31,35],radius_max=2)
    # The same pin includes a quarter sale only on request. Keep its original
    # row ID for the packed list and the detail lookup, even across batches.
    path = root/'cities/test.parquet'
    table = pq.read_table(path)
    table = table.set_column(table.schema.get_field_index('sale_portion'), 'sale_portion',
                             pa.array([1.] * (n-2) + [.25, 0.]))
    table = table.set_column(table.schema.get_field_index('price_millions'), 'price_millions',
                             pa.array([2.] * (n-2) + [.5, 2.]))
    pq.write_table(table, path, row_group_size=4200)
    assert not search(detail=city, map_id=8195, **q)
    assert not search(detail=city, map_id=8195, include_partial=True, price_max=1_999_999, **q)
    hit, = search(detail=city, map_id=8195, include_partial=True, **q)
    assert hit['price_ils'] == 500_000 and hit['sale_portion'] == .25 and hit['price'] == 2_000_000
    visible, = search(map_points=True, map_facts=True, include_partial=True, polygon=poly)
    assert visible['partial_sales'] == {'8195': [500_000, .25]} and visible['count'] == 5
    assert search(include_partial=True)[0]['count'] == n-1
    assert search()[0]['count'] == n-2
    for invalid in [dict(map_id=1),dict(map_id=True, detail=city),dict(map_id=-1, detail=city),
                    dict(map_points='yes'),dict(map_id=0, detail=city, scope='eligible'),
                    dict(polygon=poly[:2]),dict(polygon=poly+[poly[0]]),dict(polygon=poly,pin=q['pin']),
                    dict(polygon=[poly[0],poly[2],poly[1],poly[-1]]),dict(pin=[32,34.8]),
                    dict(pin=[True,35],radius_max=1),dict(polygon=poly,strict_points='1')]:
        assert client.post('/api/budget',json={**base,**invalid}).status_code == 400
    # Same snapshot timestamps but different row identity.
    assert not create_app(Fixture).test_client().get('/api/budget').json['data']['points']
    manifest['generated_at'] = 'snapshot-2'
    (root / 'manifest.json').write_text(json.dumps(manifest))
    assert not create_app(Fixture).test_client().get('/api/budget').json['data']['points']


if __name__ == '__main__':
    with TemporaryDirectory(prefix='budget-points-') as temp:
        with patch.object(geo,'INDEX',Path(temp)/'points.zip'):
            verify(Path(temp))
    print('PASS: map points, sale detail, filters, polygon, radius, grade, addresses, batches and snapshot identity')
