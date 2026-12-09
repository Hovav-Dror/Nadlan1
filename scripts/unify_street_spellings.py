#!/usr/bin/env python3
"""Apply build_over_national's one-spelling-per-street rule to a finished build.

Copies the source build into a new directory and rewrites each city's ``street``
and ``FULLADRESS``, then rebuilds the street lookup and the gush descriptions'
representative street. The source directory is left untouched.

    .venv/bin/python scripts/unify_street_spellings.py data_over_national data_over_national_new
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_over_national import compact, unify_street_spellings  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path)
    args = parser.parse_args()
    if args.target.exists():
        raise SystemExit('Use a new output directory; existing data is never overwritten.')
    shutil.copytree(args.source, args.target)
    manifest = json.loads((args.target / 'manifest.json').read_text())

    renames, rows_changed = {}, 0
    for city, record in manifest['cities'].items():
        path = args.target / 'cities' / record['file']
        df = pd.read_parquet(path)
        before = df.street.astype('object').copy()
        df, rename = unify_street_spellings(df)
        if not rename:
            continue
        rows_changed += int((before.fillna('') != df.street.fillna('')).sum())
        renames[city] = rename
        compact(df).to_parquet(path, index=False, compression='zstd')

    meta = args.target / 'metadata'
    lookup = pd.read_parquet(meta / 'unique_gush_streets.parquet')
    desc = pd.read_parquet(meta / 'gush_descriptions.parquet')
    for frame in (lookup, desc):
        frame['street'] = frame.street.astype('object')
        for city, rename in renames.items():
            m = frame.city.eq(city) & frame.street.isin(list(rename))
            frame.loc[m, 'street'] = frame.loc[m, 'street'].map(rename)
        frame['street'] = frame.street.astype('string')
    lookup = lookup.drop_duplicates().reset_index(drop=True)
    lookup.to_parquet(meta / 'unique_gush_streets.parquet', index=False)
    desc.to_parquet(meta / 'gush_descriptions.parquet', index=False)
    manifest['metadata']['unique_gush_streets']['rows'] = len(lookup)
    manifest['street_spelling_policy'] = ('one spelling per street within a city: the same words in any order, '
                                          'ignoring quotes and hyphens, take the spelling most deals use')
    (args.target / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    (args.target / 'street_spelling_merges.json').write_text(json.dumps(renames, ensure_ascii=False, indent=2) + '\n')
    print('cities', len(renames), 'spellings merged', sum(map(len, renames.values())), 'rows changed', rows_changed)


if __name__ == '__main__':
    main()
