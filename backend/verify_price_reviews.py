"""Offline price-review checks. Run python -B -m backend.verify_price_reviews."""
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from backend.services.analysis_deals import build_analysis_deals_response
from backend.services.calculations import CalculationServiceError, apply_transaction_filters, with_sale_prices
from backend.services.downloads import build_analysis_download
from backend.services.price_reviews import INDEX
from scripts.audit_sale_prices import audit, build_price_index


def verify_evidence():
    def sale(parcel, amount, share=1, declared=2_000_000):
        return dict(city='test', source_id=str(parcel), date='2020-06-01', GUSH=f'100-{parcel}-1',
                    Gush=100, area=100, rooms=4, deal_amount=amount, declared_amount=declared,
                    price_millions=amount / 1e6, sale_portion=share,
                    **{'building age': 12, 'apt type': 'דירה בבית קומות'})

    peers = [sale(i, 2_000_000) for i in range(1, 9)]
    targets = [sale(10, 2_000_000, .01), sale(11, 20_000_000), sale(12, 2)]
    for target, status in zip(targets, ['partial_near', 'full_high', 'full_low']):
        _, review = audit(pd.DataFrame(peers + [target]))
        assert review.status.tolist() == [status] and review.n.tolist() == [8]
        _, sparse = audit(pd.DataFrame(peers[1:] + [target]))
        assert not sparse.sufficient_peers.any()
    _, duplicate = audit(pd.DataFrame(peers + [targets[0], dict(targets[0], source_id='other')]))
    assert duplicate.status.eq('partial_near_multiple').all()
    _, review = audit(pd.DataFrame(peers + targets))
    legacy = pd.DataFrame([dict(source_id='10', reported_agrees=False)])
    with TemporaryDirectory(prefix='nadlan-price-test-') as directory:
        path = Path(directory) / 'reviews.csv.gz'
        build_price_index(review, legacy, path)
        assert set(pd.read_csv(path).status) == {'full_high', 'full_low'}


def verify_prices():
    # Exercise both directions of the full-sale screen, including rows with
    # no usable alternative, and a partial sale where the declaration differs.
    index = pd.read_csv(INDEX)
    sample = index.groupby(['status', 'declared_near']).head(1).reset_index(drop=True)
    assert len(sample) == 6
    raw = sample[['source_id', 'date', 'area', 'rooms', 'sale_portion', 'deal_amount', 'declared_amount']].copy()
    raw['price_millions'] = raw.deal_amount / 1e6
    raw['_record_id'] = raw.source_id
    raw['city'] = 'test'
    raw['deal year'] = pd.to_datetime(raw.date).dt.year
    original = raw.copy()
    partial = raw.sale_portion.lt(1)
    eligible = partial | sample.declared_near
    expected = raw.deal_amount.where(partial, raw.declared_amount).where(eligible)
    off = with_sale_prices(raw)
    assert off.full_price_ils.isna().all() and off.price_exclusion.notna().all()
    assert off.correction_ils.equals(expected) and not off.price_corrected.any()
    on = with_sale_prices(off, include_corrected=True)
    assert on.full_price_ils.equals(expected) and on.price_corrected.equals(eligible)
    assert on.price_exclusion.isna().equals(eligible) and on.price_ils.equals(raw.deal_amount)
    assert on.price_peer_count.ge(8).all()
    pd.testing.assert_frame_equal(off, with_sale_prices(on), check_like=True)
    pd.testing.assert_frame_equal(raw, original)
    stale = with_sale_prices(on.assign(area=raw.area + 1), include_corrected=True)
    assert not stale.price_corrected.any() and 'correction_ils' not in stale
    assert stale.loc[partial, 'full_price_ils'].isna().all()
    assert with_sale_prices(raw.set_axis([1] * len(raw)), include_corrected=True).price_corrected.sum() == 4
    assert apply_transaction_filters(raw, {'include_corrected': True}).price_corrected.sum() == 2
    assert apply_transaction_filters(raw, {'sale_portion': 'partial', 'include_corrected': True}).price_corrected.sum() == 2
    try:
        with_sale_prices(raw, include_corrected='false')
    except CalculationServiceError:
        pass
    else:
        raise AssertionError('Only explicit booleans can opt in')

    class Store:
        def load_cities(self, cities):
            return raw

    request = dict(city='test', remove_price_outliers=False, filters=dict(sale_portion='all'))
    before = build_analysis_deals_response(Store(), request)
    assert not before['points'] and before['insights']['missing_price_deals'] == 6
    request['filters']['include_corrected'] = True
    after = build_analysis_deals_response(Store(), request)
    assert after['counts']['corrected_rows'] == len(after['points']) == 4
    assert all(point['price_corrected'] and 'מחיר מתוקן' in point['tooltip'] for point in after['points'])
    assert after['insights']['missing_price_deals'] == 2 and len(after['table_rows']) == 6
    export = pd.read_csv(StringIO(build_analysis_download(Store(), request)['content']))
    assert export['Corrected Price Used'].sum() == 4
    assert sorted(export['Reported Price ILS']) == sorted(raw.deal_amount)
    assert sorted(export['Whole Property Value ILS'].dropna()) == sorted(expected.dropna())


if __name__ == '__main__':
    verify_evidence()
    verify_prices()
    print('PASS: price evidence, eligibility, raw amounts, chart, counts and export')
