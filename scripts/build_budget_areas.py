"""Prepare the display layer locally with Shapely 2. No GIS dependency at runtime.

CBS statistical areas 2022, demographic layer 2024 (OVER a13c151c, v1).
Use the same identifiers as build_over_national.py. Boundaries are for display
only. The search uses the original assignments in the city Parquet files.
"""
import csv
import gzip
import json
from pathlib import Path

import shapely
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / 'backend/services'


def build():
    with (SERVICES / 'cbs_localities.csv').open(encoding='utf8') as fh:
        codes = {int(row['code']) for row in csv.DictReader(fh)}
    with (ROOT / 'data/raw/cbs_stat_areas/a13c151c.geojson').open(encoding='utf8') as fh:
        source = json.load(fh)
    areas = {}
    for feature in source['features']:
        props = feature['properties']
        key = int(props['YISHUV_STAT22'])
        if key // 10000 not in codes or key // 10000 != props['SEMEL_YISHUV']:
            continue
        geom = shape(feature['geometry'])
        if not geom.is_valid:
            geom = geom.buffer(0)
        geom = shapely.set_precision(geom.simplify(.00009), .00001)
        if geom.is_empty or key in areas or geom.geom_type not in ('Polygon', 'MultiPolygon'):
            raise ValueError(key)
        # Leaflet expects latitude first. Store the same nesting for all polygons.
        polygons = getattr(geom, 'geoms', [geom])
        areas[key] = [[[[round(lat, 5), round(lon, 5)] for lon, lat in ring.coords]
                       for ring in (poly.exterior, *poly.interiors)] for poly in polygons]
    raw = json.dumps(areas, separators=(',', ':'), sort_keys=True).encode()
    packed = gzip.compress(raw, compresslevel=9, mtime=0)
    (SERVICES / 'budget_areas.json.gz').write_bytes(packed)
    print(len(areas), 'areas, bytes:', len(packed))


if __name__ == '__main__':
    build()
