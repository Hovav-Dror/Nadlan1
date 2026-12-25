"""Search the active snapshot directly. Only the two-source pilot needs matching."""
from __future__ import annotations

import pandas as pd

from .address_search import report_address_mask, address_tokens
from .calculations import CalculationServiceError, property_keys, with_sale_prices


def _number(value):
    result = pd.to_numeric(value, errors='coerce')
    return None if pd.isna(result) else float(result)


def _text(value):
    return '' if value is None or pd.isna(value) else str(value).strip()


def _prepare(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    result['_key'] = property_keys(result)
    result['_date'] = pd.to_datetime(result.date, errors='coerce').dt.strftime('%Y-%m-%d').fillna('')
    return result


def lookup_address(source, linked, payload):
    city = payload.get('city')
    query = payload.get('address')
    query = query.strip() if isinstance(query, str) else ''
    if not city or len(query) < 2 or len(query) > 160 or not address_tokens(query):
        raise CalculationServiceError('יש לבחור עיר ולהזין כתובת באורך 2–160 תווים.')
    try:
        start, end = int(payload.get('year_from', 1998)), int(payload.get('year_to', 2100))
        floor = None if payload.get('floor') in (None, '') else float(payload['floor'])
        if not 1900 <= start <= end <= 2100 or (floor is not None and not -10 <= floor <= 200):
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        raise CalculationServiceError('טווח השנים או הקומה אינם תקינים.') from None
    frame = source.load_city(city)
    selected = report_address_mask(frame, query)
    if floor is not None:
        selected &= pd.to_numeric(frame.floor, errors='coerce').eq(floor)
    matches = frame.loc[selected]
    if linked is None:
        matches = matches.loc[pd.to_datetime(matches.date, errors="coerce").dt.year.between(start, end)]
        if len(matches) > 500:
            raise CalculationServiceError('נמצאו יותר מ־500 דיווחים. הוסיפו מספר בית או קומה, או צמצמו את התקופה.')
    refs = _prepare(matches)
    keys = set(refs._key.dropna())
    city_name = _text(frame.city.iloc[0]) if len(frame) else str(city)
    if linked is not None:
        if len(keys) > 50:
            raise CalculationServiceError('נמצאו יותר מ־50 מזהים. הוסיפו מספר בית או קומה לחיפוש.')
        rows, consumed = _linked_rows(_prepare(frame), _prepare(linked.load_city(city)), refs, keys, city_name)
        refs = refs.drop(index=list(consumed))
        warning = 'החיפוש כולל גם דיווחים ממקור נוסף. מזהה משותף אינו מאמת שזו אותה דירה.'
    else:
        rows = []
        warning = ('החיפוש כולל מכירות חלקיות. כתובת חסרה עלולה למנוע איתור.'
                   if 'source_id' in frame else 'החיפוש במאגר מידע לעם — התמנון בלבד. נתוני רשות המסים אינם פעילים בגרסה זו.')

    rows.extend(_address_row(row, city_name) for _, row in refs.iterrows())
    rows = [r for r in rows if r['date'] and str(start) <= r['date'][:4] <= str(end)]
    rows.sort(key=lambda r: (r['date'], r['source_id']))
    if rows:
        prices = with_sale_prices(pd.DataFrame(rows), include_corrected=payload.get('include_corrected', False))
        for row, price in zip(rows, prices.to_dict('records')):
            row['full_price_ils'] = _number(price['full_price_ils'])
            row['price_exclusion'] = _text(price['price_exclusion']) or None
            row['price_corrected'] = price['price_corrected']
            row['price_review_note'] = _text(price.get('price_review_note')) or None
            row['correction_ils'] = _number(price.get('correction_ils'))
            row['price_peer_count'] = _number(price.get('price_peer_count'))
    return {'rows': rows, 'counts': {'records': len(rows), 'distinct_dates': len({r['date'] for r in rows}),
                                     'reference_properties': len(keys)}, 'warnings': [warning]}


def _address_row(row: pd.Series, city: str) -> dict:
    price = _number(row.get('deal_amount'))
    if price is None:
        millions = _number(row.price_millions)
        price = None if millions is None else millions * 1e6
    street = _text(row.get('street'))
    legacy = 'source_id' not in row
    address = _text(row.FULLADRESS)
    if not address and 'gazetteer_street' in _text(row.get('quality_flags')):
        address = street + ' (מספר בית חסר)'
    return {
        'city': city, 'date': row._date, 'gush_code': _text(row._key) or None, 'price_ils': price,
        'declared_amount': _number(row.get('declared_amount')),
        'source_id': _text(row.get('_record_id', row.get('source_id', f'legacy:{city}:{row.name}'))),
        'source': 'מידע לעם — התמנון' if legacy else 'גרסאות לעם — רשות המסים',
        'sale_portion': _number(row.get('sale_portion')), 'area': _number(row.area),
        'rooms': _number(row.rooms), 'build_year': _number(row.build_year),
        'address_status': _text(row.get('address_status')) or None,
        'floor_status': _text(row.get('floor_status')) or None,
        'reference_address': address, 'reference_streets': [street] if street else [],
        'floor_text': _text(row.get('floor_text')) or None,
        'quality_flags': _text(row.get('quality_flags')) or None,
        'reference_floor': _number(row.floor), 'location_basis': _text(row.get('location_basis')) or 'legacy_record',
        'legacy_reference_ids': [f'{city}:{row.name}'] if legacy else [],
        'legacy_area': None, 'legacy_rooms': None, 'legacy_build_year': None,
        'link': 'כתובת וקומה מדיווח מידע לעם — התמנון' if legacy else None,
        'conflicts': 'חלק המכירה אינו ידוע' if legacy else None,
    }


def _linked_rows(old, new, refs, keys, city_name):
    new_rows = new[new._key.isin(keys)]
    old_counts = old.groupby(['_key', '_date'], observed=True).size()
    new_counts = new.groupby(['_key', '_date'], observed=True).size()
    consumed = set()
    rows = []
    for _, row in new_rows.iterrows():
        reference = refs[refs._key.eq(row._key)]
        same_day = reference[reference._date.eq(row._date)]
        price = _number(row.price_millions)
        match = None
        if (old_counts.get((row._key, row._date), 0) == 1
                and new_counts.get((row._key, row._date), 0) == 1
                and _number(row.sale_portion) == 1 and len(same_day) == 1):
            candidate = same_day.iloc[0]
            old_price = _number(candidate.price_millions)
            if price is not None and old_price is not None and abs(price-old_price) <= .001000001:
                match = candidate
                consumed.add(candidate.name)
        source_refs = reference if match is None else same_day
        addresses = sorted(set(source_refs.FULLADRESS.map(_text)) - {''})
        floors = sorted(set(source_refs.floor.map(_number).dropna()) - {999.})
        conflicts = []
        if match is not None:
            for col, label, tolerance in [('area','שטח',.5),('rooms','חדרים',.001),('build_year','שנת בנייה',0)]:
                a, b = _number(match[col]), _number(row[col])
                if a is None or b is None or abs(a-b) > tolerance:
                    conflicts.append(label)
        global_refs = old[old._key.eq(row._key)]
        if global_refs.FULLADRESS.map(_text).nunique() > 1 or global_refs.floor.nunique() > 1:
            conflicts.append('מזהה המקושר לכתובות או לקומות שונות בנתוני מידע לעם — התמנון')
        rows.append({
            'date':row._date, 'gush_code':row._key, 'price_ils':_number(row.get('deal_amount')),
            'declared_amount':_number(row.get('declared_amount')),
            'sale_portion':_number(row.sale_portion), 'area':_number(row.area), 'rooms':_number(row.rooms),
            'build_year':_number(row.build_year), 'reference_address':' / '.join(addresses),
            'reference_streets':sorted(set(source_refs.get('street', pd.Series(dtype=str)).map(_text)) - {''}),
            'reference_floor':' / '.join(str(int(f)) if f.is_integer() else str(f) for f in floors),
            'source':'גרסאות לעם + דיווח מקביל ממידע לעם — התמנון' if match is not None else 'גרסאות לעם',
            'link':'מזהה, תאריך ומחיר תואמים' if match is not None else 'מועמד לפי מזהה בלבד; הכתובת והקומה אינן מאומתות לעסקה זו',
            'conflicts':', '.join(conflicts) or ('לא נבדקו מול אותה עסקה' if match is None else 'ללא סתירה בשדות שנבדקו'),
            'legacy_area':_number(match.area) if match is not None else None,
            'legacy_rooms':_number(match.rooms) if match is not None else None,
            'legacy_build_year':_number(match.build_year) if match is not None else None,
            'source_id':_text(row.source_id), 'city':city_name,
            'legacy_reference_ids':[f'{city_name}:{i}' for i in source_refs.index],
        })
    return rows, consumed
