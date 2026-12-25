"""Offline enrichment, snapshot and API checks: python backend/verify_over_pilot.py."""
import json
import sys
from io import StringIO
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from import_over_pilot import transform, coverage
from backend.app import create_app
from backend.pilot import PilotConfig as RunningPilotConfig


class PilotConfig(RunningPilotConfig):
    # This suite validates the original strict enrichment snapshot. Normal-route
    # reference links are verified separately by verify_linked_pilot.py.
    DATA_DIR = ROOT / 'data_over'
from backend.services.calculations import apply_transaction_filters, apply_common_filters, summary_by_city_year, with_sale_prices
from backend.services.address_lookup import lookup_address
from backend.services.downloads import _normalize_value
from backend.services.analysis_deals import _table_rows, build_analysis_deals_response
from backend.services.deal_history import deal_history
from backend.services.downloads import build_analysis_download
from backend.services.filter_metadata import build_filter_options_from_frame


def verify_matching():
    raw = pd.DataFrame([dict(settlement_code='1', gush='10', chelka='20', sub_chelka='1',
        deal_date='01/01/2020', deal_amount='2000000', declared_amount='2000000', portion='1',
        year_built='2000', asset_area='80', room_num='4', deal_nature='דירה בבית קומות', scraped_at='2026-09-01')])
    old = pd.DataFrame([dict(GUSH='10-20-1', date='2020-01-01', price_millions=2., area=80.,
        rooms=4., build_year=2000., street='בדיקה', FULLADRESS='בדיקה 1', floor=3., build_floors=8.)])
    def run(new=raw, legacy=old):
        return transform(new.copy(), legacy.copy(), city='בדיקה', source_file='test.csv',
            source_version=5, cutoff=pd.Timestamp('2026-09-19'))
    good = run()
    assert good.legacy_match.tolist() == ['strict_transaction']
    assert good.floor.tolist() == [3.]
    assert good.roof.isna().all() and good.New_Project.isna().all()
    assert run(legacy=old.assign(price_millions=1.999, area=80.5)).legacy_match.eq('strict_transaction').all()
    for column, value in [('portion', '.5'), ('room_num', '3'), ('asset_area', '81'),
                          ('year_built', '2001'), ('deal_amount', '1990000'), ('sub_chelka', '0')]:
        result = run(raw.assign(**{column:value}))
        assert result.legacy_match.eq('unmatched').all(), column
        assert result.floor.isna().all() and result.FULLADRESS.isna().all(), column
    assert run(legacy=pd.concat([old,old],ignore_index=True)).legacy_match.eq('unmatched').all()
    competing = pd.concat([raw,raw.assign(deal_nature='חנות')],ignore_index=True)
    assert len(run(competing)) == 1
    assert run(competing).legacy_match.eq('unmatched').all()
    other_date = pd.concat([raw,raw.assign(deal_date='01/01/2021')],ignore_index=True)
    assert run(other_date).legacy_match.tolist() == ['strict_transaction','unmatched']
    assert run(legacy=old.assign(floor=999)).floor.isna().all()
    assert run(raw.assign(deal_date='01/01/2027')).empty
    mixed = pd.concat([good.assign(sale_portion=1.),good.assign(sale_portion=.5),good.assign(sale_portion=None)],ignore_index=True)
    assert len(apply_transaction_filters(mixed,{})) == 1
    assert len(apply_transaction_filters(mixed,{'sale_portion':'all'})) == 3
    assert len(apply_transaction_filters(mixed,{'sale_portion':'unknown'})) == 1
    missing = mixed.assign(floor=[3.,None,999.], FULLADRESS=['כתובת',None,None])
    assert len(apply_common_filters(missing,{'floor_range':[0,4]})) == 3
    assert len(apply_common_filters(missing,{'floor_range':[0,4],'include_unknown':{'floor':False}})) == 1
    assert len(apply_transaction_filters(missing,{'sale_portion':'all','data_completeness':'with_address_and_floor'})) == 1
    assert _normalize_value('sale_portion', .0001) == .0001
    table_frame=good.assign(sale_portion=.0001, FULLADRESS=None, _date_sort=pd.Timestamp('2020-01-01'), _deal_id='test')
    table_row=_table_rows(table_frame)[0]
    assert table_row['sale_portion']==.0001 and table_row['address'] is None


def verify_partial_prices():
    shares = [1, .25, 0, -1, 1.1, None]
    frame = pd.DataFrame({
        'city': 'test', 'date': '2025-06-01', 'deal year': 2025, 'GUSH': '1-2-3',
        'area': 100, 'rooms': 4, 'sale_portion': shares,
        'deal_amount': [2_000_000] + [1_000_000] * 5,
        'price_millions': [2.] + [1.] * 5, '_record_id': list('abcdef'),
    })
    original = frame.copy()

    class Store:
        def load_cities(self, cities):
            return frame

        def load_city(self, city):
            return frame

    store = Store()
    base = {'city': 'test', 'remove_price_outliers': False}
    assert build_analysis_deals_response(store, base)['points'][0]['y'] == 2
    partial = {**base, 'filters': {'sale_portion': 'partial', 'price_range': [4, 4],
                                   'price_per_m2_range': [40, 40]}}
    for metric, expected in [('Price', 4), ('Price / m²', 40), ('Price / Room', 1)]:
        data = build_analysis_deals_response(store, {**partial, 'price_type': metric})
        assert [point['y'] for point in data['points']] == [expected]
        assert data['insights']['median'] == expected
        row, = data['table_rows']
        assert (row['price_ils'], row['sale_portion'], row['full_price_ils']) == (1_000_000, .25, 4_000_000)
    assert apply_transaction_filters(frame, {'sale_portion': 'partial', 'price_range': [1, 1]}).empty
    projected = apply_transaction_filters(frame.drop(columns='deal_amount'), partial['filters'])
    assert apply_transaction_filters(projected, partial['filters']).price_millions.tolist() == [4]
    ranges = build_filter_options_from_frame(frame, [])['ranges']
    assert ranges['price_millions']['max'] == 4 and ranges['price_per_m2']['max'] == 40
    mixed = build_analysis_deals_response(store, {**base, 'filters': {'sale_portion': 'all'}})
    assert mixed['insights']['median'] == 3 and mixed['insights']['valid_price_deals'] == 2
    assert len(mixed['points']) == 2 and len(mixed['table_rows']) == 6
    unknown = build_analysis_deals_response(store, {**base, 'filters': {'sale_portion': 'unknown'}})
    assert not unknown['points'] and len(unknown['table_rows']) == 4
    assert all(r['price_ils'] == 1_000_000 and r['full_price_ils'] is None
               and r['price_per_m2'] is None and r['price_per_room'] is None for r in unknown['table_rows'])
    history = deal_history(store, None, 'test', 'b')['deal']
    assert history['price_ils'] == 1_000_000 and history['full_price_ils'] == 4_000_000
    csv = pd.read_csv(StringIO(build_analysis_download(store, partial)['content']))
    assert csv['Reported Price ILS'].tolist() == [1_000_000]
    assert csv['Whole Property Value ILS'].tolist() == [4_000_000]
    assert csv.deal_amount.tolist() == [1_000_000] and csv['Price Per M2'].tolist() == [40]
    pd.testing.assert_frame_equal(frame, original)


def verify_extreme_partial_prices():
    # Same fraction, very different amounts. A tiny share alone is not a reason to exclude a sale.
    frame = pd.DataFrame({
        'city': 'test', 'date': '2016-03-17', 'deal year': 2016, 'GUSH': '1-2-3',
        'FULLADRESS': 'הרצל 95', 'floor': 2, 'build_year': 1960, 'rooms': 3,
        'area': [318, 80, 80, None, 10, 80, 400],
        'sale_portion': [.001, .001, .5, .01, .01, .5, 1],
        'deal_amount': [1_413_333, 2_000, 10_000_000, 500_000, 500_001, 10_000_001, 110_000_000],
        '_record_id': list('abcdefg'),
    })
    frame['price_millions'] = frame.deal_amount / 1e6
    original = frame.copy()
    priced = with_sale_prices(frame)
    assert priced.price_exclusion.notna().tolist() == [True, False, False, False, True, True, False]
    assert priced.price_millions.dropna().tolist() == [2, 20, 50, 110]
    pd.testing.assert_frame_equal(priced, with_sale_prices(priced))
    assert with_sale_prices(frame.drop(columns='deal_amount')).price_exclusion.equals(priced.price_exclusion)
    assert build_filter_options_from_frame(frame, [])['ranges']['price_millions']['max'] == 110
    summary = summary_by_city_year(priced, 'mean').iloc[0]
    assert (summary.n_deals, summary.n_valid, summary.price_millions) == (7, 4, 45.5)
    assert apply_transaction_filters(frame, {'sale_portion': 'partial', 'price_range': [51, 2000]}).empty

    class Store:
        def load_cities(self, cities):
            return frame

        def load_city(self, city):
            return frame

    store = Store()
    query = {'city': 'test', 'filters': {'sale_portion': 'partial'}, 'remove_price_outliers': False}
    result = build_analysis_deals_response(store, query)
    assert result['insights']['matching_deals'] == 6 and len(result['points']) == 3
    assert any('מתוכן 3 עקב שווי חריג' in warning for warning in result['warnings'])
    row = next(r for r in result['table_rows'] if r['record_id'] == 'a')
    assert (row['price_ils'], row['sale_portion']) == (1_413_333, .001)
    assert all(row[key] is None for key in ('price_used', 'full_price_ils', 'price_per_m2', 'price_per_room'))
    assert '250,000' in row['price_exclusion']
    for trim in (True, False):
        only = build_analysis_deals_response(store, {
            **query, 'remove_price_outliers': trim, 'filters': {'sale_portion': 'partial', 'area_range': [318, 318]},
        })
        assert not only['points'] and only['insights']['matching_deals'] == 1
        assert only['table_rows'][0]['price_exclusion'] == row['price_exclusion']
    history = deal_history(store, None, 'test', 'a')['deal']
    lookup = lookup_address(store, None, {'city': 'test', 'address': 'הרצל 95'})['rows']
    for item in (history, next(r for r in lookup if r['source_id'] == 'a')):
        assert item['full_price_ils'] is None and item['price_exclusion'] == row['price_exclusion']
    csv = pd.read_csv(StringIO(build_analysis_download(store, query)['content']))
    excluded = csv[csv['Price Exclusion Reason'].notna()]
    assert sorted(excluded['Reported Price ILS']) == [500_001, 1_413_333, 10_000_001]
    assert excluded[['Whole Property Value ILS', 'Price Millions', 'Price Per M2', 'Price Per Room']].isna().all().all()
    pd.testing.assert_frame_equal(frame, original)


def verify_snapshot_and_api():
    app = create_app(PilotConfig)
    client = app.test_client()
    store = app.extensions['nadlan2_data_store']
    manifest = store.load_manifest()
    assert len(manifest['cities']) == 20
    totals = {}
    for city, info in manifest['cities'].items():
        frame = pd.read_parquet(PilotConfig.DATA_DIR/'cities'/info['file'])
        actual = coverage(frame)
        assert actual == info['coverage'], city
        assert len(frame) == info['rows']
        assert frame.source_id.is_unique
        assert frame.roof.isna().all() and frame.New_Project.isna().all()
        enriched = frame.legacy_match.eq('strict_transaction')
        assert frame.loc[enriched,'sale_portion'].eq(1).all()
        assert frame.loc[~enriched,['floor','FULLADRESS','street']].isna().all().all()
        for key in ['rows','whole_sales','partial_sales','unknown_share','enriched_transactions','missing_address','missing_floor']:
            totals[key] = totals.get(key,0)+actual[key]
    assert totals['rows'] == manifest['total_city_rows']
    assert totals['rows'] == totals['whole_sales']+totals['partial_sales']+totals['unknown_share']
    meta = client.get('/api/meta').get_json()['data']
    assert meta['source']['pilot'] and meta['default_filters']['sale_portion']=='full'
    assert all(c.get('coverage') for c in meta['cities'])
    assert 'parquet' not in str(meta) and 'source_root' not in str(meta)
    city = next(c for c in store.list_cities() if c['name']=='רעננה')
    frame = store.load_city(city['id'])
    base = {'city':city['id'],'cities':[city['id']], 'remove_price_outliers':False,'limit':10,'price_type':'Price'}
    def post(endpoint, payload):
        response = client.post(endpoint,json=payload)
        assert response.status_code == 200,(endpoint,response.data[:1000])
        return response.get_json()['data']
    for choice, count in [('full',city['coverage']['whole_sales']),('partial',city['coverage']['partial_sales']),
                          ('unknown',city['coverage']['unknown_share']),('all',len(frame))]:
        payload = {**base,'filters':{'sale_portion':choice}}
        analysis = post('/api/analysis/deals',payload)
        assert analysis['counts']['pre_outlier_rows']==count,(choice,analysis['counts'])
        assert post('/api/city-comparison/summary',payload)['counts']['filtered_deals']==count
        assert post('/api/gush-performance/summary',payload)['counts']['filtered_deals']==count
    default = post('/api/analysis/deals',base)
    assert default['counts']['pre_outlier_rows']==city['coverage']['whole_sales']
    assert all(row['sale_portion']==1 for row in default['table_rows'])
    assert post('/api/analysis/deals',{**base,'filters':{'data_completeness':'with_address_and_floor'}})['counts']['pre_outlier_rows']==int((frame.sale_portion.eq(1)&frame.FULLADRESS.notna()&frame.floor.notna()).sum())
    assert client.post('/api/analysis/deals',json={**base,'filters':{'sale_portion':'invalid'}}).status_code==400
    # Gush lookup must include areas with no enriched street at all.
    lookup = store.load_metadata()
    no_street = set(lookup['gush_descriptions'].Gush)-set(lookup['unique_gush_streets'].Gush)
    assert no_street and store.cities_for_gushes([next(iter(no_street))])
    gush = int(frame.Gush.dropna().mode().iloc[0])
    selected = frame[frame.Gush.eq(gush)]
    for choice in ['full','partial']:
        payload={**base,'gushes':[gush],'filters':{'sale_portion':choice}}
        expected=int((selected.sale_portion.eq(1) if choice=='full' else selected.sale_portion.gt(0)&selected.sale_portion.lt(1)).sum())
        compare_payload={key:value for key,value in payload.items() if key not in {'city','cities'}}
        compare_frame=store.load_cities([c['id'] for c in store.cities_for_gushes([gush])])
        compare_expected=len(apply_transaction_filters(compare_frame,{'gushes':[gush],'sale_portion':choice}))
        assert post('/api/compare/summary',compare_payload)['counts']['filtered_deals']==compare_expected
        compare_rows=post('/api/compare/raw',compare_payload)['rows']
        assert all({'sale_portion','quality_flags','legacy_match'} <= set(row) for row in compare_rows)
        for row in compare_rows:
            if row['price_exclusion']:
                assert row['full_price_ils'] is None and row['price_millions'] is None
                assert choice == 'partial' or row['price_peer_count'] >= 8
            else:
                assert abs(row['full_price_ils'] * row['sale_portion'] - row['price_ils']) < .01
        response=client.post('/api/download/analysis',json=payload)
        assert response.status_code==200
        csv=pd.read_csv(StringIO(response.data.decode('utf-8-sig')))
        assert len(csv)==expected
        assert {'Gush Code','sale_portion','source_id','source_version','quality_flags','legacy_match'}<=set(csv.columns)
        assert csv.sale_portion.eq(1).all() if choice=='full' else csv.sale_portion.between(0,1,inclusive='neither').all()
    legacy=create_app().extensions['nadlan2_data_store']
    assert legacy.load_manifest().get('dataset_id') != store.load_manifest().get('dataset_id')
    assert legacy.city_cache is not store.city_cache
    print(json.dumps({'result':'PASS','cities':20,'totals':totals},ensure_ascii=False,indent=2))


if __name__=='__main__':
    verify_matching()
    verify_partial_prices()
    verify_extreme_partial_prices()
    verify_snapshot_and_api()
