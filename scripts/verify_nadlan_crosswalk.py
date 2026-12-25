"""Check the merge rules, then compare all source and result rows."""
import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from apply_nadlan_crosswalk import apply_city, parcel_index
from backend.services.address_search import address_mask, report_address_mask
from backend.services.location_notes import location_note


def synthetic():
    city = 'בית שמש'
    addr = pd.Series(['העונות 21, בית שמש', 'רועי קליין 21, בית שמש', 'העונות 21, חיפה',
                      'רועי קליין 210, בית שמש', None], dtype='category')
    towns = pd.Series([city, city, 'חיפה', city, city])
    assert address_mask(addr, 'רועי קליין 21', cities=towns).tolist() == [True, True, False, False, False]
    assert address_mask(addr, 'העונות 21', cities=towns).tolist() == [True, True, True, False, False]

    point = dict(gush=5, parcel=12, suffix=0, ambiguous=False, address_city=2610, parcel_city=2610,
                 house=21, letter=None, street='העונות', match='pip', point_source='address_register')
    sale = dict(location_basis='unmatched', GUSH='5-12-3', sale_portion=1, city=city, source_id='a', street=None, date='2021-01-01',
                FULLADRESS=None, floor=float('nan'), floor_text=None, area=80, build_year=2001,
                deal_amount=1200000, rooms=3, quality_flags='missing_address;missing_floor')
    donor = dict(city=city, gush='5', chelka='12', sub_chelka='3', deal_date=sale['date'],
                 deal_amount='1200000', asset_area='80', room_num='3', FULLADRESS='', floor='', floor_text='',
                 candidate_address='רועי קליין 21', candidate_floor='0', address_sources='GovMap v9',
                 floor_sources='GovMap v9', govmap_deal_ids='20')

    def test(points, t=None, street='רועי קליין', **changes):
        frame = pd.DataFrame([{**sale, **changes}])
        gaz = {2610: {'5-12-3': (street, 2001)}}
        index = parcel_index(pd.DataFrame(points))
        apply_city(frame, 2610, index, {'a': t} if t else {}, {}, [], gaz, set())
        return frame.iloc[0]

    single = test([point])
    assert single.FULLADRESS == 'העונות 21, בית שמש' and pd.isna(single.floor)
    assert 'משוערת' in location_note(single.quality_flags)
    for changes in [dict(ambiguous=True), dict(address_city=1), dict(parcel_city=1), dict(house=0)]:
        assert pd.isna(test([dict(point, **changes)]).FULLADRESS)
    assert pd.isna(test([point], sale_portion=.5).FULLADRESS)
    assert pd.isna(test([point], street='אחר').FULLADRESS)
    assert pd.isna(test([point], street='').FULLADRESS)
    multiple = [point, dict(point, house=31)]
    assert pd.isna(test(multiple).FULLADRESS)
    assert test(multiple).street == 'רועי קליין' and 'missing_address' in test(multiple).quality_flags
    partial = pd.DataFrame([test(multiple)])
    assert report_address_mask(partial, 'העונות').all()
    assert not report_address_mask(partial, 'העונות 21').any()
    assert pd.isna(test([point, dict(point, letter='א')]).FULLADRESS)
    assert pd.isna(test(multiple, donor, location_basis='strict_transaction').floor)
    assert pd.isna(test(multiple, dict(donor, govmap_deal_ids='20 | 30')).floor)
    assert pd.isna(test(multiple, dict(donor, candidate_address='העונות 30')).floor)
    matched = test(multiple, donor)
    assert matched.floor == 0 and matched.FULLADRESS == 'רועי קליין 21, בית שמש'
    assert matched.floor_evidence == donor['floor_sources']
    print('PASS: locality, alias, unit, full share, suffixes, competing houses and IDs, zero floor')


def compare(before, after):
    old, new = [json.loads((p / 'manifest.json').read_text()) for p in [before, after]]
    for k in ['dataset_id', 'generated_at', 'total_city_rows']:
        assert old[k] == new[k]
    assert old['cities'].keys() == new['cities'].keys()
    allowed = ['FULLADRESS', 'street', 'floor', 'quality_flags', 'location_basis', 'location_reference_id']
    evidence = ['address_evidence', 'floor_evidence']
    counts = Counter()
    for city, record in old['cities'].items():
        path = Path('cities') / record['file']
        a, b = pq.read_table(before / path), pq.read_table(after / path)
        assert a.num_rows == b.num_rows == record['rows']
        for col in set(a.column_names) - set(allowed):
            assert a[col].equals(b[col]), (city, col)
        x = a.select(allowed).to_pandas(ignore_metadata=True)
        y = b.select(allowed + evidence + ['sale_portion', 'floor_text']).to_pandas(ignore_metadata=True)
        address = x.FULLADRESS.isna() & y.FULLADRESS.notna()
        floor = x.floor.isna() & y.floor.notna()
        street = x.street.isna() & y.street.notna() & ~address
        assert street.equals(y.quality_flags.str.contains('gazetteer_street'))
        assert y.FULLADRESS[street].isna().all()
        changed = address | floor | street
        assert not x.location_basis[changed].eq('strict_transaction').any()
        assert address.equals(y.address_evidence.notna())
        assert floor.equals(y.floor_evidence.notna())
        assert y.sale_portion[changed].eq(1).all()
        assert y.floor_text[floor].isna().all()
        assert not y.location_basis[address].eq('strict_transaction').any()
        assert not y.quality_flags[address].str.contains('missing_address').any()
        assert not y.quality_flags[floor].str.contains('missing_floor').any()
        for col in allowed:
            keep = ~changed
            if col in ('street', 'FULLADRESS', 'floor'):
                keep |= x[col].notna()
            assert x[col][keep].equals(y[col][keep]), (city, col)
        cov = new['cities'][city]['coverage']
        assert y.FULLADRESS.isna().sum() == cov['missing_address']
        assert y.floor.isna().sum() == cov['missing_floor']
        counts.update(rows=len(x), changed=int(changed.sum()), added_address=int(address.sum()),
                      added_floor=int(floor.sum()), added_street_only=int(street.sum()))
    for k, v in counts.items():
        assert new['crosswalk']['totals'][k] == v
    print('PASS:', len(old['cities']), 'cities', dict(counts))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compare', nargs=2, type=Path)
    args = p.parse_args()
    synthetic()
    if args.compare:
        compare(*args.compare)
