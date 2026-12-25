"""Run python -m backend.verify_location_release [https://host/site/]."""
import csv
import json
import sys
from io import StringIO
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import Config


def check(base=None):
    if not base:
        from .app import create_app

        class Release(Config):
            DATA_DIR = Config.PROJECT_ROOT / "data_over_national_live"
            LEGACY_DATA_DIR = None
        client = create_app(Release).test_client()

    def api(route, data=None):
        if base:
            body = json.dumps(data).encode() if data else None
            request = Request(base.rstrip('/') + '/api/' + route, data=body,
                              headers={'Content-Type': 'application/json'})
            with urlopen(request, timeout=60) as response:
                content = response.read()
        else:
            path = '/api/' + route
            res = client.post(path, json=data) if data else client.get(path)
            assert res.status_code == 200, (route, res.status_code, res.data[:300])
            content = res.data
        if route.startswith('download/'):
            return list(csv.DictReader(StringIO(content.decode('utf-8-sig'))))
        result = json.loads(content)
        return result if route == 'status' else result['data']

    state = api('status')['data_manifest']
    assert state['location_release'] == 'national-mcp-20261225-v1'
    meta = api('meta')
    counts = meta['data_summary']['location_release']['counts']
    assert state['total_city_rows'] == counts['all']['rows'] == 2496578
    assert len(meta['cities']) == state['city_count'] == 1112
    for name in ['address', 'floor']:
        assert sum(city['coverage']['estimated_' + name] for city in meta['cities']) == counts['all'][name+'_status_estimated']
    print('Checked release and all locality totals')
    city = 'גדרה'
    query = dict(city=city, address='דבורה הנביאה 2')
    sales = api('address-lookup', query)['rows']
    assert any(r['location_basis'] == 'nadlan_street_house' for r in sales)
    assert {r['address_status'] for r in sales} == {'estimated', 'transaction'}
    for pick in [next(r for r in sales if r['location_basis']=='nadlan_street_house'),
                 next(r for r in api('address-lookup', dict(city='רעננה', address='הגלים 13'))['rows']
                      if r['floor_status']=='estimated' and r['address_status']=='transaction')]:
        detail = api('deals/detail?' + urlencode(dict(city=pick['city'], record=pick['source_id'])))['deal']
        for name in ('address_status', 'floor_status'):
            assert pick[name] == detail[name]
    print('Checked mixed address/floor evidence from lookup through history')
    payload = dict(city=city, filters={'address':query['address']}, remove_price_outliers=False)
    results = api('analysis/deals', payload)
    rows = results['table_rows']
    assert rows and any(r['address_status']=='estimated' for r in rows)
    by_id = {p['id']: p['tooltip'] for p in results['points']}
    for row in rows:
        for field, label in [('address','כתובת משוערת'),('floor','קומה משוערת')]:
            assert (label in by_id[row['id']]) == (row[field+'_status']=='estimated')
    exported = api('download/analysis', payload)
    def values(items):
        return {(r['source_id'],r['address_status'],r['floor_status']) for r in items}
    assert values(exported) == values(rows)
    payload['filters']['location_basis'] = 'no_estimates'
    kept = values(api('analysis/deals', payload)['table_rows'])
    assert kept and kept == {t for t in values(rows) if 'estimated' not in t[1:]}
    assert values(api('download/analysis',payload)) == kept
    print('Checked points, table, filter and CSV',len(rows),len(kept))
    assert api('budget')['points']
    budget = api('budget', dict(price_max=6000000,detail=city,minimum=1))['rows']
    comps = api('valuation', dict(city='ashdod',address='מאיר בעל הנס 24',area=97,rooms=3))['comparables']
    for group in [budget, comps]:
        assert group and all(row['address_status'] and row['floor_status'] for row in group)
    print('Checked map availability, budget sales and valuation',len(budget),len(comps))


if __name__ == '__main__':
    check(*sys.argv[1:])
