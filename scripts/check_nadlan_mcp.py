"""Validate the versioned OVER export against the live MCP without sending local records.

Run from the repository root. Open the printed URL on this computer. The
authorization code is redeemed locally using PKCE and never logged or saved.
"""
import argparse
import base64
import csv
import re
from datetime import date
import gzip
import hashlib
import http.client
import http.server
import json
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

HOST = 'www.over.org.il'
ROOT = Path(__file__).resolve().parents[1]


def oauth(path, data, form=False):
    c = http.client.HTTPSConnection(HOST, timeout=30)
    try:
        content_type = 'application/x-www-form-urlencoded' if form else 'application/json'
        c.request('POST', '/mcp/oauth/' + path, urlencode(data) if form else json.dumps(data),
                  {'Content-Type': content_type})
        response = c.getresponse()
        if response.status not in (200, 201):
            raise RuntimeError(f'OVER OAuth HTTP {response.status}')
        return json.load(response)
    finally:
        c.close()


def authorize():
    secret = secrets.token_urlsafe(48)
    nonce = secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()).rstrip(b'=').decode()
    code = None

    class Callback(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            nonlocal code
            u = urlsplit(self.path)
            q = parse_qs(u.query)
            if (u.path != '/callback' or self.headers.get('Host') != host or not q.get('code')
                    or not secrets.compare_digest(q.get('state', [''])[0], nonce)):
                self.send_error(400)
                return
            code = q['code'][0]
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            self.wfile.write('האישור התקבל. אפשר לסגור ולבדוק את תוצאת החיבור במסוף.'.encode())

    with http.server.HTTPServer(('127.0.0.1', 0), Callback) as server:
        host = '127.0.0.1:' + str(server.server_port)
        redirect = 'http://' + host + '/callback'
        client = oauth('register', dict(client_name='Nadlan1 local address review', redirect_uris=[redirect],
                       token_endpoint_auth_method='none', grant_types=['authorization_code']))['client_id']
        print('https://' + HOST + '/mcp/oauth/authorize?' + urlencode(dict(response_type='code',
              client_id=client, redirect_uri=redirect, scope='mcp', resource='https://' + HOST + '/data/mcp',
              state=nonce, code_challenge=challenge, code_challenge_method='S256')), flush=True)
        server.timeout = 2
        end = time.monotonic() + 2400
        while not code and time.monotonic() < end:
            server.handle_request()
    if not code:
        raise TimeoutError('Sign-in expired')
    return oauth('token', dict(grant_type='authorization_code', client_id=client, code=code,
                 code_verifier=secret, redirect_uri=redirect), True)['access_token']


class MCP:
    def __init__(self, token, service='data'):
        self.path = '/' + service + '/mcp'
        self.headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                        'Accept': 'application/json, text/event-stream', 'Accept-Encoding': 'gzip'}
        self.rpc('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                                'clientInfo': {'name': 'Nadlan1', 'version': '1.0'}})
        self.rpc('notifications/initialized', {})

    def rpc(self, method, params):
        body = dict(jsonrpc='2.0', method=method, params=params)
        if not method.startswith('notifications/'):
            body['id'] = 1
        for attempt in range(4):
            c = http.client.HTTPSConnection(HOST, timeout=100)
            try:
                c.request('POST', self.path, json.dumps(body), self.headers)
                r = c.getresponse()
                raw = r.read()
                if r.status in (429, 502, 503, 504) and attempt < 3:
                    time.sleep(max(4 ** (attempt + 1), int(r.getheader('Retry-After', '0'))))
                    continue
                if not 200 <= r.status < 300:
                    raise ValueError(f'OVER HTTP {r.status}')
                if 'id' not in body:
                    return
                if r.getheader('Content-Encoding') == 'gzip':
                    raw = gzip.decompress(raw)
                if raw.startswith(b'event:'):
                    raw = next(x[5:] for x in raw.splitlines() if x.startswith(b'data:'))
                return json.loads(raw)['result']
            except (OSError, http.client.HTTPException):
                if attempt == 3:
                    raise
                time.sleep(4 ** (attempt + 1))
            finally:
                c.close()

    def tool(self, name, **arguments):
        result = self.rpc('tools/call', dict(name=name, arguments=arguments))
        text = result['content'][0]['text']
        if result.get('isError'):
            raise ValueError('MCP tool failed: ' + name)
        return json.loads(text)

    def sql(self, query):
        result = self.tool('run_sql', sql=query, max_rows=1000)
        if result.get('truncated'):
            raise ValueError('Truncated result')
        return result['rows']


COUNTS = """SELECT count(*) AS addresses, count(parcel_key) AS linked,
  min(refreshed_at) AS oldest, max(refreshed_at) AS newest,
  (SELECT count(*) FROM public.over_re_parcels) AS parcels,
  (SELECT max(refreshed_at) FROM public.over_re_parcels) AS parcel_version
  FROM public.over_re_addresses"""


# Hash each projected row locally and remotely. Sorting row digests retains
# duplicates without relying on locale-dependent Hebrew collation or row order.
LINKS = """SELECT left(parcel_key, 2) AS bucket, count(*) AS n,
    md5(string_agg(d, '' ORDER BY d COLLATE "C")) AS signature
 FROM (SELECT parcel_key, md5(concat_ws(chr(31),parcel_key,settlement_code::text,
         coalesce(street_name,''),coalesce(house_num::text,''),coalesce(house_suffix,''),
         coalesce(entrance,''),coalesce(parcel_match,''),coalesce(point_source,''))) AS d
       FROM public.over_re_addresses WHERE parcel_key IS NOT NULL) a
 GROUP BY left(parcel_key, 2) ORDER BY 1"""


def local_links(index):
    from collections import defaultdict
    import pandas as pd

    data = pd.read_parquet(index)
    groups = defaultdict(list)
    for r in data[data.address_city.notna()].itertuples(index=False):
        parcel = f'{r.gush}-{r.suffix}-{r.parcel}'
        parts = (parcel, r.address_city, r.street, r.house, r.letter, r.entrance, r.match, r.point_source)
        line = chr(31).join('' if pd.isna(x) else str(x) for x in parts)
        groups[parcel[:2]].append(hashlib.md5(line.encode()).hexdigest())
    return {k: (len(v), hashlib.md5(''.join(sorted(v)).encode()).hexdigest()) for k, v in groups.items()}


def compare_links(index, rows):
    local = local_links(index)
    remote = {r['bucket']: (int(r['n']), r['signature']) for r in rows}
    changed = sorted(k for k in local.keys() | remote.keys() if local.get(k) != remote.get(k))
    return dict(rows=sum(v[0] for v in remote.values()), groups=len(remote), different_groups=changed)


def verify_transactions(query, snapshot, evidence):
    """Read public unit histories, matching the amounts and dates locally."""
    cities = json.loads((snapshot / 'manifest.json').read_text())['cities']
    with evidence.open(encoding='utf-8-sig') as stream:
        items = list(csv.DictReader(stream))
    units = sorted({item['GUSH'] for item in items})
    if not units or not all(re.fullmatch(r'[1-9]\d*-[1-9]\d*-[1-9]\d*', key) for key in units):
        raise ValueError('Invalid or missing unit IDs')
    key = "(ltrim(gush,'0') || '-' || ltrim(chelka,'0') || '-' || ltrim(sub_chelka,'0'))"
    histories = {}
    for i in range(0, len(units), 480):
        keys = ','.join("'" + unit + "'" for unit in units[i:i + 480])
        for row in query(f"""SELECT {key} AS unit,
                json_agg(json_build_array(settlement_code,deal_date,deal_amount,portion,asset_area,room_num)) AS sales
                FROM public.append_taxes_nadlan_full_f41fb496_fd06f5ae
                WHERE {key} IN ({keys}) GROUP BY 1"""):
            sales = row['sales']
            histories[row['unit']] = json.loads(sales) if isinstance(sales, str) else sales
    errors = []
    for v in items:
        code = int(cities[v['city']]['settlement_code'])
        when = date.fromisoformat(v['date']).strftime('%d/%m/%Y')
        matches = [row for row in histories.get(v['GUSH'], ())
                   if int(row[0] or 0) == code and row[1] == when
                   and int(row[2] or 0) == int(v['amount']) and float(row[3] or 0) == 1]
        if len(matches) != 1 or any(v[k] and float(v[k]) != float(matches[0][i] or 0)
                                    for k, i in [('area', 4), ('rooms', 5)]):
            errors.append(v['source_id'])
    if errors:
        raise ValueError(f'{len(errors)} sale records did not match uniquely')
    return dict(reports=len(items), units=len(units), matched=len(items))


def check(token, verify_sales=False):
    index = ROOT / 'data/raw/nadlan_crosswalk_v285/index.parquet'
    meta = json.loads(index.with_suffix('.json').read_text())
    server = MCP(token)
    counts, = server.sql(COUNTS)
    linked = int(counts['linked'])
    total = int(counts['addresses'])
    result = dict(addresses=total, linked=linked, parcels=int(counts['parcels']),
                  counts_match=(linked == meta['counts']['with_parcel'] and total == meta['counts']['rows']
                                and int(counts['parcels']) == meta['parcel_keys']))
    print('OVER data MCP', result, flush=True)
    nadlan = MCP(token, 'nadlan')
    available = {tool['name'] for tool in nadlan.rpc('tools/list', {})['tools']}
    verified = False
    for name, args in [('lookup_property', dict(gush=34574, helka=88, include_deals=False)),
                       ('parcel_deals', dict(gush=16761, helka=27, limit=1)), ('coverage_stats', {})]:
        if name not in available:
            continue
        try:
            response = nadlan.tool(name, **args)
            print('Nadlan MCP', name, sorted(response.keys()), flush=True)
            verified |= name != 'coverage_stats'
        except (ValueError, KeyError, OSError) as error:
            print('Unavailable tool', name, type(error).__name__, flush=True)
    comparison = compare_links(index, server.sql(LINKS))
    print('Address links', comparison, flush=True)
    if verify_sales:
        print('Tax register', verify_transactions(server.sql, ROOT / 'data_over_national_crosswalk',
              ROOT / 'reports/national_sources_2026_12_25/mcp_additions.csv'))
    if not verified or not result['counts_match'] or comparison['different_groups']:
        raise ValueError('Could not verify both live sources against the export.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-sales', action='store_true', help='Check the public unit IDs from the review')
    args = parser.parse_args()
    check(authorize(), args.verify_sales)
