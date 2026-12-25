"""Build a compact offline parcel reference for historical views.
Run from the root with .venv/bin/python scripts/build_history_points.py.
Use a parcel only when all recorded coordinates agree. Never infer an address.
"""
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import shapely
from build_budget_points import OUT


def build():
    parts = []
    with pq.ParquetFile('data/raw/govmap_deals_v10/govmap_deals_v10.parquet') as f:
        cols = ['geometry', 'gushNum', 'parcelNum', 'subParcelNum']
        for b in f.iter_batches(columns=cols, batch_size=65536, use_threads=False):
            t = b.to_pandas(ignore_metadata=True)
            geom = shapely.from_wkb(t.pop('geometry').values)
            pt = shapely.centroid(geom)
            t['y'] = shapely.get_y(pt).round(5)
            t['x'] = shapely.get_x(pt).round(5)
            t['subParcelNum'] = t.subParcelNum.fillna(0)
            t = t.loc[(shapely.get_num_geometries(geom)==1) & t.y.between(29,34) &
                      t.x.between(34,36.5) & t.gushNum.between(1,999999) & t.parcelNum.between(1,99999)].copy()
            t['y'] = (t.y*100000).round()
            t['x'] = (t.x*100000).round()
            parts.append(t.astype('int32').drop_duplicates())
    g = pd.concat(parts,ignore_index=True).drop_duplicates()
    parcel = ['gushNum','parcelNum']
    lots = g.drop(columns='subParcelNum').drop_duplicates().drop_duplicates(parcel,keep=False)
    lots['subParcelNum'] = 0
    units = g[g.subParcelNum.between(1,99999)].drop_duplicates(parcel+['subParcelNum'],keep=False)
    units = units.loc[~pd.MultiIndex.from_frame(units[parcel]).isin(pd.MultiIndex.from_frame(lots[parcel]))]
    refs = pd.concat([lots,units]).sort_values(parcel+['subParcelNum'])
    print('Stable parcels:',len(lots),'additional units:',len(units))
    # Each block holds 100 consecutive gush numbers. Sorted columns compress well.
    with ZipFile(OUT/'history_points.zip','w') as archive:
        for k,d in refs.groupby(refs.gushNum//100):
            values = np.array([d.gushNum,d.parcelNum,d.subParcelNum,d.y,d.x],dtype='<i4')
            archive.writestr(ZipInfo(str(k)),values.tobytes(),compress_type=ZIP_DEFLATED,compresslevel=9)
    print('Bytes:',(OUT/'history_points.zip').stat().st_size)


if __name__=='__main__':
    build()
