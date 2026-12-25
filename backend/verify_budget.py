"""Run python -m backend.verify_budget. Uses a small synthetic snapshot."""
from datetime import date
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pyarrow as pa
import pyarrow.parquet as pq

from .app import create_app
from .config import Config


def verify(root):
    class TestConfig(Config):
        DATA_DIR = root

    (root / 'cities').mkdir()
    (root / 'metadata').mkdir()
    (root / 'metadata/apt_types.json').write_text(json.dumps({'apt_types': ['דירה', 'משרד']}))
    records = {}
    for code, name in [('4000', 'חיפה'), ('9000', 'באר שבע'), (None, 'ללא התאמה')]:
        file = f'{code}.parquet'
        records[name] = dict(file=file, settlement_code=code, coverage={'max_date': '2026-09-17'})
        prices = [1, 2, 2.5, 3, 4, 1, 2, 2, 2]
        pq.write_table(pa.table({
            'price_millions': prices, 'sale_portion': [1]*5 + [0.25, None, 1, 1],
            'date': [date(2026, 9, 17)]*7 + [date(2025, 9, 17), date(2025, 9, 18)],
            'rooms': [3.5]*8 + [5], 'area': [90, 100, 80, 75, 85, 90, 90, 90, 90],
            'building age': [1, 2, 30, 40, 10, 1, 1, 1, 1], 'floor': [0]*9,
            'apt type': ['דירה']*9, 'FULLADRESS': [None]*9,
            'stat_area': [int(code or 0)*10000+1]*2 + [int(code or 0)*10000+2]*6 + [None],
            'stat_area_basis': ['parcel_point', 'gush_majority']+['parcel_point']*6+[None],
        }), root / 'cities' / file)
    (root / 'manifest.json').write_text(json.dumps(dict(cities=records, metadata={})))
    app = create_app(TestConfig)
    client = app.test_client()
    meta = client.get('/api/budget').json['data']
    assert meta['full_only'] and meta['types'] == ['דירה']
    assert meta['cities'][1]['district'] == 'הדרום'
    assert meta['cities'][2]['kind'] == 'לא מסווג'
    q = dict(price_min=2000000, price_max=2500000, rooms_max=3.5, minimum=2)

    def request(**filters):
        response = client.post('/api/budget', json={**q, **filters})
        assert response.status_code == 200, response.json
        return response.json['data']

    def search(**filters):
        return request(**filters)['rows']

    rows = search(district=['חיפה'], kind=['עיר'], floor_max=0)
    assert len(rows) == 1
    row = rows[0]
    assert row['city'] == 'חיפה' and row['total'] == 5 and row['count'] == 2
    group = row['groups']['3.5']
    assert row['price'] == group['price'] == 2250000
    assert group['count'] == group['area_n'] == 2 and group['area'] == 90
    assert group['age'] == 16 and group['age_n'] == 2 and group['total'] == 5
    assert group['sqm'] == 25625 and group['target'] == 2000000
    assert row['targets'] == {'10': 1000000, '25': 2000000, '50': 2500000, '75': 3000000}
    partial = dict(include_partial=True, include=['חיפה'], minimum=1, area_min=90, area_max=90)
    assert not search(**partial, price_min=1_000_000, price_max=1_000_000)[0]['partial_count']
    assert not search(**partial, price_max=3_999_999)
    hit, = search(**partial, price_max=4_000_000, sqm_min=44_444, sqm_max=44_445)
    assert hit['price'] == 4_000_000 and hit['count'] == hit['partial_count'] == 1
    assert hit['targets']['25'] == hit['groups']['3.5']['price'] == 4_000_000
    sale, = search(**partial, price_max=4_000_000, detail='חיפה')
    assert sale['sale_portion'] == .25 and sale['price_ils'] == 1_000_000 and sale['price'] == 4_000_000
    assert request(**partial, price_max=3_900_000)['scenarios'][0]['deals'] == 1
    assert meta['areas'] and meta['cities'][0]['point']
    layer = client.get('/api/budget/areas')
    assert layer.headers['Content-Encoding'] == 'gzip'
    areas = json.loads(gzip.decompress(layer.data))
    assert '50000124' in areas and '26500032' in areas
    near = search(origin='חיפה', radius_max=10)
    assert len(near) == 1 and near[0]['distance'] == 0
    far = search(origin='חיפה', radius_min=100, radius_max=250)
    assert len(far) == 1 and far[0]['city'] == 'באר שבע'
    assert len(search(authority=['עירייה'], population_min=100000)) == 2
    assert len(search(metro=['חיפה'])) == 1 and not search(population_max=1000)
    region = dict(areas=[40000001, 90000001], minimum=1)
    within = search(**region)
    assert len(within) == 2 and all(r['count'] == r['estimated'] == 1 for r in within)
    assert len(search(**region, radius_max=10, origin='חיפה')) == 1
    assert search(**region, detail='חיפה')[0]['stat_area'] == 40000001
    combined = dict(areas=[40000001, 40000002])
    sections = search(**combined)[0]['areas']
    assert sections['40000001']['count'] == sections['40000002']['count'] == 1
    assert sections['40000002']['price'] == 2500000
    assert len(search(**combined, detail='חיפה', detail_area=40000002)) == 1
    assert not search(**region, exclude=['חיפה', 'באר שבע'])
    missing = request(price_min=2100000, price_max=2200000)
    assert len(missing['others']) == 3 and missing['others'][0]['count'] == 0
    assert len(search(detail='חיפה', scope='eligible', detail_rooms=3.5)) == 5
    assert len(search(rooms_max=5, detail='חיפה', detail_rooms=5)) == 1
    assert request(rooms_max=5)['rows'][0]['groups']['5']['total'] == 1
    base = request(price_max=2400000)
    assert not base['rows'] and len(base['others']) == 3
    for scenario in base['scenarios']:
        after = search(price_max=scenario['ceiling'])
        assert scenario['cities'] == [r['city'] for r in after]
        assert scenario['count'] == len(after) == 3
        assert scenario['deals'] == sum(r['count'] for r in after) == 6
    assert len(search(detail='חיפה')) == 2 and search(detail='חיפה', page=2) == []
    filters = dict(area_min=85, rooms_min=3.5, age_max=20, radius_max=12, origin='חיפה', minimum=1)
    variants = request(**filters)['scenarios'][2:]
    assert len(variants) == 4
    for s in variants:
        rows = search(**{**filters, s['field']: s['value']})
        assert len(rows) == s['count'] and sum(r['count'] for r in rows) == s['deals']
    assert not search(area_min=90) and not search(age_max=2)
    assert len(search(include=['חיפה', 'באר שבע'], exclude=['חיפה'])) == 1
    assert len(search(project='new', minimum=1, rooms_max=5, detail='חיפה')) == 2
    assert not search(minimum=3)
    # Exact price and m² boundaries, invalid area, unknown and future dates.
    pq.write_table(pa.table({
        'price_millions': [0.1, 0.12, 0.2, 2., 2., 2., 2., 25., 26.],
        'date': [date(2026, 8, 14)]*9, 'sale_portion': [1.]*9,
        'rooms': [4.]*9, 'area': [40., 100., 100., None, 90., 85., 80., 100., 100.],
        'building age': [0, -1, -6, 22, 0, 4, None, 15, 0], 'floor': [2]*9,
        'apt type': ['דירה']*9, 'FULLADRESS': [None]*9,
    }), root / 'cities/4000.parquet')
    q.update(include=['חיפה'], price_min=0, price_max=26000000, rooms_max=5, minimum=1)
    clean = request()
    assert clean['flagged'][0]['count'] == 4 and len(clean['flagged'][0]['reasons']) == 4
    marks = search(detail='חיפה', scope='flagged')
    assert len(marks) == 4 and all(r['reason'] for r in marks)
    assert search(quality='all')[0]['count'] == 9
    city = clean['rows'][0]
    assert city['count'] == 5 and city['future'] == 1 and city['age'] == 4 and city['age_n'] == 3
    future = search(project='future', detail='חיפה')
    assert len(future) == 1 and future[0]['future'] and future[0]['age'] is None
    for project in ('new', 'recent', 'veteran', 'unknown'):
        assert len(search(project=project, detail='חיפה')) == 1
    assert len(search(age_max=2, detail='חיפה')) == 1
    assert len(search(project='old', detail='חיפה')) == 2
    assert not search(age_min=0, project='future')
    assert search(quality='all')[0]['groups']['4']['area_n'] == 8
    assert app.extensions['nadlan2_data_store'].city_cache.stats()['active_items'] == 0
    for bad in [dict(include_partial='false'), dict(radius_max=10), dict(origin='חיפה', radius_min=25, radius_max=10),
                dict(population_max=-1), dict(areas=['x']), dict(areas=[99999999]),
                dict(price_max=0), dict(months=37), dict(quality='bad'), dict(scope='bad'),
                dict(detail_rooms=2), dict(detail='חיפה', detail_rooms=True), dict(project='bad'), dict(types=['משרד']), dict(kind='עיר')]:
        assert client.post('/api/budget', json={**q, **bad}).status_code == 400


if __name__ == '__main__':
    with TemporaryDirectory(prefix='nadlan-budget-') as folder:
        verify(Path(folder))
    print('PASS: radius, CBS filters, areas, samples, quality, ages, ceilings, scenarios, details and uncached reads')
