"""Reviewed spellings, scoped to a locality. These are not street renames."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd


# Reviewed by locality against GovMap codes, parcels and numbered addresses.
# The audit reports candidates separately. No fuzzy matching at request time.
STREET_ALIASES = json.loads(Path(__file__).with_name('street_aliases.json').read_text(encoding='utf-8'))


def canonicalize_streets(frame: pd.DataFrame, city: str) -> None:
    """Normalize a freshly read city column, keeping reported addresses intact."""
    aliases = STREET_ALIASES.get(city)
    if aliases and 'street' in frame:
        streets = frame['street']
        frame['street'] = streets.map(lambda s: aliases.get(s, s), na_action='ignore').astype('category')


def canonicalize_lookup(frame: pd.DataFrame) -> None:
    for city, indices in frame.groupby('city', observed=True).groups.items():
        aliases = STREET_ALIASES.get(city)
        if aliases:
            names = frame.loc[indices, 'street']
            frame.loc[indices, 'street'] = names.replace(aliases)


def street_selection(frame: pd.DataFrame, requested: set[str]) -> pd.Series:
    """Accept older saved filters without expanding them in unrelated cities."""
    streets = frame['street']
    selected = streets.map(lambda name: str(name).strip().casefold(), na_action='ignore').isin(requested)
    if 'city' in frame:
        for city, aliases in STREET_ALIASES.items():
            names = [aliases[name] for name in requested.intersection(aliases)]
            if names:
                selected |= frame['city'].eq(city) & streets.isin(names)
    return selected
