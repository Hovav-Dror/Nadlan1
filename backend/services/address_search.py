"""Literal, order-independent Hebrew address matching (never fuzzy linkage)."""
from collections import defaultdict
import re
import unicodedata

import pandas as pd

from .street_spellings import STREET_ALIASES


def normalize_address(value):
    text = unicodedata.normalize('NFKC', str(value or '')).lower()
    text = re.sub(r'[\u0591-\u05bd\u05bf-\u05c7]', '', text)
    text = re.sub(r"['\"׳״‘’“”]", '', text)
    return ' '.join(re.findall(r'[^\W_]+', text))


def address_tokens(query):
    return [token for token in normalize_address(query).split() if token not in {'רחוב', 'רח', 'מספר'}]


# Interior Ministry register, January 2024. Keep the spelling in each report.
# https://www.mevaker.gov.il/ombudsman/stories/2024-03-10
STREET_RENAMES = {'בית שמש': ('העונות', 'רועי קליין')}


def street_variants(city, street):
    names = STREET_RENAMES.get(city, ())
    return names if street in names else (street,)


def _spelling_groups():
    result = {}
    for city, aliases in STREET_ALIASES.items():
        groups = defaultdict(set)
        for alias, display in aliases.items():
            groups[display].update((display, alias))
        result[city] = [{name: normalize_address(name) for name in names} for names in groups.values()]
    return result


_SPELLINGS = _spelling_groups()


def _search_replacements(city, words):
    replacements = defaultdict(list)
    for group in _SPELLINGS.get(city, ()):
        for name, source in group.items():
            for other, target in group.items():
                if any(word in target and word not in source for word in words):
                    replacements[name].append(other)
    names = STREET_RENAMES.get(city)
    if names and any(set(address_tokens(name)) <= words for name in names):
        for name, other in (names, names[::-1]):
            replacements[name].append(other)
    return replacements


def address_mask(values, query, *, whole_words=False, cities=None):
    matched = _literal_mask(values, query, whole_words=whole_words)
    if cities is None:
        return matched
    # Replace only the street prefix. The house number and all remaining
    # query tokens must still match the same report.
    words = set(address_tokens(query))
    for city in cities.dropna().unique():
        replacements = _search_replacements(city, words)
        if not replacements:
            continue
        local = cities.eq(city) & ~matched
        if not local.any():
            continue
        # Match each distinct address once, even for streets with multiple aliases.
        prefix = re.compile(r'^(?:' + '|'.join(map(re.escape, sorted(replacements, key=len, reverse=True)))
                            + r')(?=$|,| +[0-9])')
        alternatives = []
        for value in values[local].dropna().unique():
            match = prefix.match(value)
            if match:
                alternatives.extend((value, name + value[match.end():]) for name in replacements[match[0]])
        if alternatives:
            original, replaced = zip(*alternatives)
            hits = _literal_mask(pd.Series(replaced), query, whole_words=whole_words)
            matched |= local & values.isin(pd.Series(original)[hits])
    return matched


def report_address_mask(frame, query):
    values = frame.get('FULLADRESS', pd.Series('', index=frame.index))
    selected = address_mask(values, query, cities=frame.get('city'))
    if 'street' in frame and 'quality_flags' in frame:
        partial = frame.quality_flags.str.contains('gazetteer_street', na=False)
        if partial.any():
            selected.loc[partial] |= address_mask(frame.loc[partial, 'street'], query,
                                                  cities=frame.loc[partial, 'city'])
    return selected


def _literal_mask(values, query, *, whole_words=False):
    tokens = address_tokens(query)
    if not tokens:
        return pd.Series(False, index=values.index)
    if isinstance(values.dtype, pd.CategoricalDtype):
        # Match each distinct address once, then spread the answer to its rows.
        found = _literal_mask(pd.Series(values.cat.categories.astype(str)), query, whole_words=whole_words).to_numpy()
        codes = values.cat.codes.to_numpy()
        return pd.Series((codes >= 0) & found[codes.clip(min=0)] if len(found) else False, index=values.index)
    normalized = values.astype(object).fillna('').astype(str).map(normalize_address)
    matched = pd.Series(True, index=values.index)
    for token in tokens:
        pattern = r'(?<!\d)' + re.escape(token) + r'(?!\d)' if token.isdigit() else re.escape(token)
        if whole_words:
            pattern = r'\b' + re.escape(token) + r'\b'
        matched &= normalized.str.contains(pattern, regex=True)
    return matched
