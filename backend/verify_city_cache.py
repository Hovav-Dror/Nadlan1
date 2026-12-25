"""Run python -m backend.verify_city_cache without a national snapshot."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
import weakref

import pandas as pd

from .services.cache import TTLCache
from .services.data_store import DataStore
from .services.valuation import ADDRESS_COLUMNS


def check_limits():
    cache = TTLCache(max_items=3, max_bytes=10, size_of=len)
    for key in ('a', 'b', 'c'):
        cache.get_or_set(key, lambda: b'123')
    assert cache.get_or_set('a', lambda: None) == b'123'
    cache.get_or_set('d', lambda: b'1234')
    assert cache.peek('b') is None and cache.stats()['bytes'] == 10
    assert cache.get_or_set('huge', lambda: b'x'*11) == b'x'*11
    assert cache.peek('huge') is None and cache.stats()['active_items'] == 3
    cache.get_or_set('e', lambda: b'')
    assert cache.peek('c') is None and cache.stats()['bytes'] == 7
    cache.clear()
    assert cache.stats()['bytes'] == 0
    disabled = TTLCache(max_bytes=0, size_of=len)
    assert disabled.get_or_set('f', lambda: b'1') == b'1' and disabled.peek('f') is None


def check_idle_expiry():
    class Entry:
        pass

    released = Event()
    trimmed = Event()
    cache = TTLCache(ttl_seconds=0.1, max_bytes=10, size_of=lambda _: 1)
    cache.on_idle_expire = trimmed.set
    entry = cache.get_or_set('city', Entry)
    weakref.finalize(entry, released.set)
    del entry
    # No request, stats call or other cache access should be needed for expiry.
    assert released.wait(3), 'Cache kept the expired city alive'
    assert trimmed.wait(3), 'Missing idle memory release'
    assert cache.stats()['bytes'] == 0


def check_reads(root):
    (root / 'cities').mkdir()
    manifest = {'cities': {'test': {'file': 'test.parquet'}}, 'metadata': {}}
    (root / 'manifest.json').write_text(json.dumps(manifest))
    frame = pd.DataFrame({
        'city': ['test', 'test'], 'source_id': ['a', 'b'], 'FULLADRESS': ['test 1', None],
        'address_status': ['estimated', None],
        'area': [100, 110], 'rooms': [4, 4], 'floor': [1, 2],
        'date': [date(2026, 1, 1)]*2, 'apt type': ['דירה']*2,
        'stat_area': pd.array([100, None], dtype='Int64'),
        'roof': pd.array([True, None], dtype='boolean'),
    })
    frame.to_parquet(root / 'cities/test.parquet', index=False, row_group_size=1)
    store = DataStore(root)
    narrow = store.city_columns('test', ADDRESS_COLUMNS, cache=True)
    assert set(narrow) == set(ADDRESS_COLUMNS)
    assert narrow['address_status'].iloc[0] == 'estimated' and pd.isna(narrow['address_status'].iloc[1])
    assert store.city_cache.peek(('city', 'test')) is None
    with patch.object(store, '_read_city_parquet', wraps=store._read_city_parquet) as read:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(store.load_city, ['test', 'test'])
        assert first is second and read.call_count == 1
    assert first['_record_id'].tolist() == ['a', 'b']
    for name in ('stat_area', 'roof'):
        pd.testing.assert_series_equal(first[name], frame[name])
    pd.testing.assert_frame_equal(narrow, store.city_columns('test', ADDRESS_COLUMNS))
    assert store.city_cache.stats()['bytes'] == sum(
        int(data.memory_usage(index=True, deep=True).sum()) for data in (first, narrow))
    store.city_cache.clear()


if __name__ == '__main__':
    check_limits()
    check_idle_expiry()
    with TemporaryDirectory(prefix='nadlan-city-cache-') as folder:
        check_reads(Path(folder))
    print('PASS: byte and count limits, idle expiry, concurrent reads, projections and nullable types')
