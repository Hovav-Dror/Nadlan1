"""Run synthetic checks, optionally followed by a full before/after snapshot comparison."""
import argparse
import json
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from enrich_national_locations import BASIS, candidates, fill_locations


def synthetic():
    keys = dict(gush=5, chelka=12, deal_date=pd.Timestamp('2025-01-02'), deal_amount=1500000)
    tax = dict(**keys, file='a.csv', line=2, portion=1, settlement_code=100, asset_area=85, room_num=3, sub_chelka=0)
    gov = dict(**keys, settlementId=100, assetArea=85, assetRoomNum=3, subParcelNum=4, streetNameHeb='הרצל',
               houseNum=10, floorNo='קרקע', objectId='70')

    def match(raw=tax, donor=gov):
        return candidates(pd.DataFrame([raw]), pd.DataFrame([donor]))

    def apply(hits, **values):
        row = dict(source_id='a.csv:2', sale_portion=1, city='בדיקה', street=None, FULLADRESS=None, floor=float('nan'),
                   location_basis='unmatched', location_reference_id=None, quality_flags='missing_address;missing_floor')
        df = pd.DataFrame([{**row, **values}], index=[8])
        fill_locations(df, hits)
        return df.iloc[0]

    result = apply(match())
    assert result.FULLADRESS == 'הרצל 10, בדיקה' and result.floor == 0
    assert result.location_basis == result.quality_flags == BASIS and result.govmap_object_id == '70'
    assert pd.isna(apply(match(), FULLADRESS='הרצל 11, בדיקה').floor)
    assert pd.isna(apply(match(), floor=1.).FULLADRESS)
    floor_only = apply(match(donor=dict(gov, houseNum=None, streetNameHeb=None)))
    assert floor_only.floor == 0 and pd.isna(floor_only.FULLADRESS)
    text = apply(match(dict(tax, sub_chelka=4), dict(gov, floorNo='קרקע וראשונה')))
    assert pd.isna(text.floor) and text.floor_text == 'קרקע וראשונה'
    assert pd.isna(apply(match(donor=dict(gov, floorNo='---'))).floor_text)
    for change in [dict(portion=.5), dict(sub_chelka=5), dict(asset_area=1), dict(asset_area=84),
                   dict(room_num=4), dict(settlement_code=101), dict(deal_amount=1500001), dict(chelka=1)]:
        assert match(dict(tax, **change)).empty, change
    assert candidates(pd.DataFrame([tax, dict(tax, portion=.5)]), pd.DataFrame([gov])).empty
    assert candidates(pd.DataFrame([tax]), pd.DataFrame([gov, dict(gov, houseNum=None)])).empty
    print('PASS: uniqueness, conflicts, numeric zero, floor text, incomplete donors and shares')


def compare(before, after):
    old = json.loads((before / 'manifest.json').read_text())
    new = json.loads((after / 'manifest.json').read_text())
    assert old['cities'].keys() == new['cities'].keys()
    assert all(old[k] == new[k] for k in ['dataset_id', 'generated_at', 'total_city_rows'])
    changed_ids = set()
    allowed = {'street', 'FULLADRESS', 'floor', 'location_reference_id', 'location_basis', 'quality_flags'}
    for city, record in old['cities'].items():
        assert record['file'] == new['cities'][city]['file']
        path = Path('cities') / record['file']
        a = pq.read_table(before / path)
        b = pq.read_table(after / path)
        for col in set(a.column_names) - allowed:
            assert a[col].equals(b[col]), (city, col)
        original = a.select(sorted(allowed)).to_pandas(ignore_metadata=True)
        enriched = b.select(sorted(allowed) + ['sale_portion', 'govmap_object_id', 'floor_text']).to_pandas(ignore_metadata=True)
        changed = enriched.govmap_object_id.notna()
        assert enriched.loc[changed, 'sale_portion'].eq(1).all()
        ids = enriched.govmap_object_id[changed]
        assert ids.is_unique and changed_ids.isdisjoint(ids)
        changed_ids.update(ids)
        assert enriched.floor_text.dropna().str.contains('[א-ת0-9]').all()
        assert not (enriched.floor_text.notna() & enriched.floor.notna()).any()
        for col in allowed:
            keep = ~changed
            if col in ['street', 'FULLADRESS', 'floor']:
                keep = keep | original[col].notna()
            assert original.loc[keep, col].equals(enriched.loc[keep, col]), (city, col)
        coverage = new['cities'][city]['coverage']
        assert enriched.floor.isna().sum() == coverage['missing_floor']
        assert enriched.FULLADRESS.isna().sum() == coverage['missing_address']
        assert enriched.floor_text.notna().sum() == coverage['floor_text']
    assert len(changed_ids) == new['location_enrichment']['counts']['all']['changed']
    print('PASS:', len(new['cities']), 'cities,', new['total_city_rows'], 'reports,', len(changed_ids), 'unique donors')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compare', type=Path, nargs=2, metavar=('BEFORE', 'AFTER'))
    args = parser.parse_args()
    synthetic()
    if args.compare:
        compare(*args.compare)
