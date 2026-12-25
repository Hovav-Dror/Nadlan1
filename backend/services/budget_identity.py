"""Bind row-based map indexes to immutable city snapshots, independent of address edits."""
import hashlib

import pyarrow.parquet as pq


def fingerprint(path):
    digest = hashlib.sha256()
    with pq.ParquetFile(path) as parquet:
        for batch in parquet.iter_batches(columns=['source_id', 'GUSH', 'date', 'deal_amount', 'sale_portion'],
                                          batch_size=8192, use_threads=False):
            digest.update(batch.serialize())
    return digest.hexdigest()
