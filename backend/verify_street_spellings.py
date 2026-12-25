"""Run python -m backend.verify_street_spellings [national snapshot directory]."""
import csv
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

from .app import create_app
from .config import Config
from .services.address_search import address_mask
from .services.compare_areas import resolve_compare_selection
from .services.street_spellings import STREET_ALIASES, canonicalize_lookup, street_selection

CITY = 'תל אביב -יפו'
OLD, DISPLAY = 'טאגור רבינדרנארט', 'רבינדרנת טאגור'


def check_boundaries():
    frame = pd.DataFrame({'city': [CITY, CITY, 'חיפה', 'חיפה', CITY],
                          'street': [OLD, DISPLAY, OLD, DISPLAY, OLD + ' מזרח']})
    addresses = (frame.street + ' 6').astype('category')
    canonicalize_lookup(frame)
    assert frame.street.tolist() == [DISPLAY, DISPLAY, OLD, DISPLAY, OLD + ' מזרח']
    assert street_selection(frame, {OLD}).tolist() == [True, True, True, False, False]
    assert address_mask(addresses, DISPLAY + ' 6', cities=frame.city).tolist() == [True, True, False, True, False]
    assert not address_mask(addresses, OLD + ' 60', cities=frame.city).any()
    variants = pd.Series(['נוה יהושע 6', 'נווה יהושוע 6', 'נווה יהושע 60'], dtype='category')
    assert address_mask(variants, 'נווה יהושוע 6', cities=pd.Series(['רמת גן']*3)).tolist() == [True, True, False]
    assert 'הורדים' not in STREET_ALIASES.get('רכסים', {})
    assert 'הוורדים' not in STREET_ALIASES.get('רכסים', {})


def check_snapshot(root):
    class National(Config):
        DATA_DIR = root
        LEGACY_DATA_DIR = None

    app = create_app(National)
    store = app.extensions['nadlan2_data_store']
    client = app.test_client()
    decisions = Config.PROJECT_ROOT / 'reports/street_audit/decisions.csv'
    with decisions.open(encoding='utf-8-sig', newline='') as handle:
        reviews = list(csv.DictReader(handle))
    assert Counter(r['החלטה'] for r in reviews) == {'אוחד': 9, 'נפרד': 16, 'לבירור': 1}
    checked = 0
    for city in sorted(STREET_ALIASES.keys() | {r['יישוב'] for r in reviews}):
        aliases = STREET_ALIASES.get(city, {})
        assert not aliases.keys() & set(aliases.values()), city
        path = root / 'cities' / store.load_manifest()['cities'][city]['file']
        raw = pd.read_parquet(path, columns=['street', 'FULLADRESS', 'GUSH', 'source_id'])
        view = (store.city_columns(city, ['street', 'source_id']) if hasattr(store, 'city_columns')
                else store.load_city(city)[['street', 'source_id']])
        assert view.source_id.equals(raw.source_id.astype(view.source_id.dtype))
        streets = set(store.streets_for_city(city))
        names = set(raw.street.dropna())
        checked += len(names) - len(streets)
        assert streets == {aliases.get(s, s) for s in names}, city
        assert raw.street.replace(aliases).equals(view.street.astype(raw.street.dtype)), city
        for review in reviews:
            if review['יישוב'] != city:
                continue
            a, b = review['שם א'], review['שם ב']
            assert {a, b} <= names
            display = review['שם לתצוגה']
            if review['החלטה'] == 'אוחד':
                assert display in streets and aliases.get(a, a) == aliases.get(b, b) == display
                expected_rows = raw.street.isin([a, b, display])
                for spelling in {a, b, display}:
                    assert street_selection(view.assign(city=city), {spelling}).equals(expected_rows)
                    assert display in {r['street'] for r in store.search_streets(spelling, city, limit=500)}
            else:
                assert aliases.get(a, a) != aliases.get(b, b), review
        if city == CITY:
            pair = raw.loc[raw.street.isin([OLD, DISPLAY])].copy()
            expected = set(pair.source_id)
            pair['parcel'] = pair.GUSH.str.rsplit('-', n=1).str[0]
            overlap = pair.groupby(['FULLADRESS', 'parcel']).street.nunique()
            assert overlap[overlap.eq(2)].index.get_level_values(0).nunique() >= 5

    picker = client.get('/api/cities/tel_aviv_yafo/streets').get_json()['data']
    assert [s for s in picker['streets'] if 'טאגור' in s] == [DISPLAY]
    assert picker['street_aliases'][OLD] == DISPLAY
    blocks = [6629, 6630, 6649, 7223]
    assert [s for s in store.streets_for_gushes(CITY, blocks) if 'טאגור' in s] == [DISPLAY]
    for query in ('טאגור', 'רבינדרנא', OLD, DISPLAY):
        assert store.search_streets(query, CITY) == [{'city': CITY, 'street': DISPLAY, 'gush_ids': blocks}]
    for names in ([OLD], [DISPLAY], [OLD, DISPLAY]):
        payload = {'city': 'tel_aviv_yafo', 'streets': names, 'filters': {'sale_portion': 'all'},
                   'remove_price_outliers': False, 'limit': 1000}
        assert sorted(resolve_compare_selection(store, payload)['gush_ids']) == blocks
        assert [g['id'] for g in store.gushes_for_streets(CITY, names)] == blocks
        rows = client.post('/api/analysis/deals', json=payload).get_json()['data']['table_rows']
        assert len(rows) == len(expected) and {r['source_id'] for r in rows} == expected
        assert {r['street'] for r in rows} == {DISPLAY}
    print('PASS:', root.name, checked, 'aliases,', len(expected), 'Tagore sales')


if __name__ == '__main__':
    check_boundaries()
    check_snapshot(Path(sys.argv[1]) if len(sys.argv) > 1 else Config.PROJECT_ROOT / 'data_over_national')
