"""Build locally with python3 scripts/build_budget_localities.py govdata.json

Requires PROJ's cs2cs on the build machine only.

Source (CBS, localities in Israel, 2023 provisional classification):
https://data.gov.il/api/3/action/datastore_search?resource_id=d47a54ff-87f0-44b3-b33a-f284c0c38e5a&limit=2000
Zone names by code from https://api.cbs.gov.il/dictionary/geo/localities?format=json
and the 2023 file's area records (codes 622–627). Never infer a missing zone.
"""
import csv
import json
from pathlib import Path
import sys
import subprocess

KINDS = {191: 'מושב', 192: 'מושב שיתופי', 193: 'קיבוץ',
         310: 'מושב', 320: 'מושב שיתופי', 330: 'קיבוץ', 370: 'יישוב קהילתי',
         340: 'יישוב מוסדי', 440: 'יישוב מוסדי', 350: 'כפרי אחר', 450: 'כפרי אחר', 460: 'שבט'}

ZONES = {
 111: 'הרי יהודה',
 112: 'שפלת יהודה',
 211: 'עמק חולה',
 212: 'גליל עליון מזרחי',
 213: 'אזור חצור',
 214: 'גליל תחתון מרכזי',
 221: 'כנרות',
 222: 'גליל תחתון מזרחי',
 231: 'עמק בית שאן',
 232: 'עמק חרוד',
 233: 'רמת כוכב',
 234: 'עמק יזרעאל',
 235: 'אזור יקנעם',
 236: 'רמת מנשה',
 237: 'הרי נצרת-תירען',
 241: 'אזור שפרעם',
 242: 'אזור כרמיאל',
 243: 'אזור יחיעם',
 244: 'אזור אילון',
 245: 'אזור נהרייה',
 246: 'אזור עכו',
 291: 'אזור החרמון',
 292: 'גולן צפוני',
 293: 'גולן תיכוני',
 294: 'גולן דרומי',
 311: 'אזור חיפה',
 321: 'חוף הכרמל',
 322: 'אזור זכרון יעקב',
 323: 'הר אלכסנדר',
 324: 'אזור חדרה',
 411: 'מערב השרון',
 412: 'מזרח השרון',
 421: 'דרום השרון',
 422: 'אזור פתח תקווה',
 431: 'אזור מודיעין',
 432: 'אזור רמלה',
 441: 'אזור רחובות',
 442: 'אזור ראשון לציון',
 511: 'אזור תל אביב',
 512: 'אזור רמת גן',
 513: 'אזור חולון',
 611: 'אזור מלאכי',
 612: 'אזור לכיש',
 613: 'אזור אשדוד',
 614: 'אזור אשקלון',
 621: 'אזור גרר',
 622: 'אזור בשור',
 623: 'אזור באר שבע',
 624: 'אזור ים המלח',
 625: 'הערבה',
 626: 'הר הנגב הצפוני',
 627: 'הר הנגב הדרומי'}


def build(source):
    data = json.loads(source.read_text(encoding='utf8'))['result']
    records = data['records']
    if len(records) != data['total'] or len({r['סמל יישוב'] for r in records}) != len(records):
        raise ValueError('Incomplete or duplicate localities')
    rows = []
    points = []
    metros = {1: 'תל אביב', 2: 'חיפה', 3: 'באר שבע', 4: 'ירושלים'}
    for r in records:
        code = r['צורת יישוב שוטפת - ארעי']
        if code >= 500:  # Exclude non-locality records such as industrial zones.
            continue
        kind = KINDS.get(code)
        if not kind and 100 <= code < 300:
            kind = 'עיר' if r['שם מעמד מונציפאלי'] == 'עירייה' else 'יישוב עירוני אחר'
        if not kind or r['שנה'] != 2023:
            raise ValueError(r['שם יישוב'])
        status = r['שם מעמד מונציפאלי']
        regional = status.startswith('מועצה אזורית ')
        council = status[len('מועצה אזורית '):] if regional else ''
        metro = r['שיוך מטרופוליני']
        rows.append([r['סמל יישוב'], r['שם יישוב'], r['שם מחוז'], r['שם נפה'],
                     ZONES.get(r['אזור טבעי']), kind, r['סך הכל אוכלוסייה 2023 - ארעי'],
                     'מועצה אזורית' if regional else status, council,
                     metros[metro // 100] if metro else 'מחוץ למטרופולין'])
        x, y = divmod(r['קואורדינטות'], 1_000_000)
        points.append(f'{x} {y}\n')
    converted = subprocess.run(['cs2cs', '-f', '%.5f', 'EPSG:2039', 'OGC:CRS84'],
                               input=''.join(points), capture_output=True, text=True, check=True)
    lines = converted.stdout.splitlines()
    if len(lines) != len(rows):
        raise ValueError('Incomplete coordinate conversion')
    for row, line in zip(rows, lines):
        lon, lat = map(float, line.split()[:2])
        if not (29 < lat < 34 and 34 < lon < 36.5):
            raise ValueError(row[1])
        row.extend([lat, lon])
    target = Path(__file__).resolve().parents[1] / 'backend/services/cbs_localities.csv'
    with target.open('w', encoding='utf8', newline='') as out:
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow(['code', 'name', 'district', 'region', 'zone', 'kind', 'population',
                         'authority', 'council', 'metro', 'lat', 'lon'])
        writer.writerows(sorted(rows))


if __name__ == '__main__':
    build(Path(sys.argv[1]))
