"""Apply the frozen national audit to original records, never to the user's sample."""
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

INDEX = Path(__file__).with_name('price_reviews.csv.gz')
REVIEW_COLUMNS = ('price_corrected', 'correction_ils', 'price_review_note', 'price_peer_count')


@lru_cache(maxsize=1)
def _reviews():
    reviews = pd.read_csv(INDEX, index_col='source_id')
    if not reviews.index.is_unique:
        raise ValueError('Duplicate price review IDs')
    return reviews


def apply_reviews(frame, prices, include_corrected):
    """Annotate a fresh price projection. Return the eligible whole-property values."""
    for column in REVIEW_COLUMNS[1:]:
        if column in frame:
            del frame[column]
    frame['price_corrected'] = False
    required = {'source_id', 'date', 'area', 'rooms', 'declared_amount'}
    if not required.issubset(frame) or frame.empty:
        return prices
    reviews = _reviews()
    # Only materialize evidence for the few affected records, including when
    # a subset has a non-contiguous index or contains repeated labels.
    pos = np.flatnonzero(frame.source_id.isin(reviews.index))
    if not len(pos):
        return prices
    rows = frame.iloc[pos]
    evidence = reviews.loc[rows.source_id]
    matches = pd.to_datetime(rows.date, errors='coerce').dt.strftime('%Y-%m-%d').to_numpy() == evidence.date.to_numpy()
    for source, field in [('price_ils', 'deal_amount'), ('sale_portion', 'sale_portion'),
                          ('declared_amount', 'declared_amount'), ('area', 'area'), ('rooms', 'rooms')]:
        actual = pd.to_numeric(rows[source], errors='coerce').to_numpy(dtype=float, na_value=np.nan)
        matches &= np.isclose(actual, evidence[field].to_numpy(), rtol=0, atol=1e-8)
    pos = pos[matches]
    if not len(pos):
        return prices
    evidence = evidence.iloc[matches]
    partial = evidence.status.eq('partial_near').to_numpy()
    eligible = partial | evidence.declared_near.to_numpy()
    alternatives = np.where(partial, evidence.deal_amount, evidence.declared_amount)
    note = np.select(
        [partial, eligible], ['סכום העסקה ללא חלוקה בחלק שנמכר', 'הסכום המוצהר במקום סכום העסקה'],
        default='ללא חלופה נתמכת')
    notes = [f'{text} · {n} השוואות מקומיות, חציון {median:,.0f} ₪'
             for text, n, median in zip(note, evidence.n, evidence.median_ils)]
    frame['price_review_note'] = pd.Series(index=frame.index, dtype=pd.CategoricalDtype(pd.unique(np.array(notes))))
    frame['price_peer_count'] = pd.Series(index=frame.index, dtype='Int32')
    frame['correction_ils'] = np.nan
    frame.iloc[pos, frame.columns.get_loc('price_review_note')] = notes
    frame.iloc[pos, frame.columns.get_loc('price_peer_count')] = evidence.n.to_numpy()
    frame.iloc[pos[eligible], frame.columns.get_loc('correction_ils')] = alternatives[eligible]
    reasons = frame.price_exclusion.cat.add_categories([
        'המחיר והמחיר למ״ר גבוהים מפי חמישה מהחציונים המקומיים',
        'המחיר והמחיר למ״ר נמוכים מחמישית מהחציונים המקומיים',
    ])
    reasons.iloc[pos[evidence.status.eq('full_high').to_numpy()]] = reasons.cat.categories[-2]
    reasons.iloc[pos[evidence.status.eq('full_low').to_numpy()]] = reasons.cat.categories[-1]
    if include_corrected:
        frame.iloc[pos[eligible], frame.columns.get_loc('price_corrected')] = True
        prices = prices.where(~frame.price_corrected, frame.correction_ils)
        reasons.iloc[pos[eligible]] = None
    frame['price_exclusion'] = reasons
    return prices
