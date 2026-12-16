"""Loopback Pinduoduo product API; place behind HTTPS or an SSH tunnel."""
import argparse
import hmac
import json
import logging
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

PRODUCTS = '/v1/products'
POOL = '/v1/pool'
SETTINGS = '/v1/settings'
MAX_BODY = 8 * 1024 * 1024
MAX_POOL_ITEM = 512 * 1024
FIELDS = {'title': 500, 'price': 120, 'sales': 120, 'rating': 120,
          'shop': 120, 'shipping': 120, 'image_url': 2048}
PRODUCT_HOSTS = {'mobile.yangkeduo.com', 'mobile.pinduoduo.com'}
PRODUCT_PATHS = {'/goods.html', '/goods1.html', '/goods2.html', '/goods_detail.html'}
POOL_FIELDS = {
    'product_id', 'title', 'price', 'image_url', 'product_url', 'sales',
    'rating', 'shop', 'shipping', 'attributes', 'captured_at', 'description',
    'ozon_status', 'description_category_id', 'type_id', 'ozon_attributes',
    'vat', 'depth', 'width', 'height', 'weight', 'dimension_unit',
    'weight_unit', 'currency_code', 'barcode', 'offer_id',
    'images', 'old_price', 'ozon_product_id', 'ozon_task_id',
    'ozon_import_status', 'ozon_store_id',
}


def clean_timestamp(value, field='captured_at'):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError(f'invalid {field}')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise ValueError(f'invalid {field}') from None
    if stamp.utcoffset() is None:
        raise ValueError(f'{field} requires a timezone')
    return stamp.astimezone(timezone.utc).isoformat(timespec='microseconds')


def clean_product(item):
    if not isinstance(item, dict):
        raise ValueError('invalid product')
    pid = item.get('product_id')
    if not isinstance(pid, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', pid):
        raise ValueError('invalid product_id')
    source = item.get('product_url', '')
    if not isinstance(source, str) or len(source) > 2048:
        raise ValueError('invalid product_url')
    url = urlsplit(source)
    if url.scheme != 'https' or url.username is not None or url.port not in (None, 443):
        raise ValueError('invalid product URL origin')
    query = parse_qs(url.query, keep_blank_values=True)
    if (url.hostname == 'pifa.pinduoduo.com' and url.path.rstrip('/') == '/goods/detail'
            and query.get('gid') == [pid]):
        product_url = f'https://pifa.pinduoduo.com/goods/detail/?gid={pid}'
    elif (url.hostname in PRODUCT_HOSTS and url.path in PRODUCT_PATHS
          and query.get('goods_id') == [pid]):
        product_url = f'https://mobile.yangkeduo.com/goods.html?goods_id={pid}'
    else:
        raise ValueError('unsupported Pinduoduo product link')
    row = {'product_id': pid, 'product_url': product_url}
    for key, maximum in FIELDS.items():
        value = item.get(key, '')
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f'invalid {key}')
        row[key] = value.strip()
    if not row['title']:
        raise ValueError('title is required')
    if row['image_url']:
        image = urlsplit(row['image_url'])
        if image.scheme != 'https' or not image.hostname or image.username is not None:
            raise ValueError('invalid image_url')
    attrs = item.get('attributes', [])
    if (not isinstance(attrs, list) or len(attrs) > 50 or
            any(not isinstance(v, str) or len(v) > 160 for v in attrs)):
        raise ValueError('invalid attributes')
    row['attributes'] = attrs
    row['captured_at'] = clean_timestamp(item.get('captured_at'))
    return row


def clean_pool_item(item):
    if not isinstance(item, dict):
        raise ValueError('invalid pool item')
    pid = item.get('product_id')
    if not isinstance(pid, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', pid):
        raise ValueError('invalid product_id')
    updated_at = clean_timestamp(item.get('updated_at'), 'updated_at')
    deleted = item.get('deleted', False)
    if not isinstance(deleted, bool):
        raise ValueError('invalid deleted flag')
    if deleted:
        return {'product_id': pid, 'updated_at': updated_at,
                'deleted': True, 'payload': {}}
    supplied = item.get('payload')
    if not isinstance(supplied, dict):
        raise ValueError('invalid pool payload')
    if any(key not in POOL_FIELDS for key in supplied):
        raise ValueError('pool payload contains an unsupported field')
    payload = dict(supplied)
    payload['product_id'] = pid
    title = payload.get('title')
    if not isinstance(title, str) or not title.strip() or len(title) > 500:
        raise ValueError('invalid pool title')
    for key in ('description', 'price', 'vat', 'barcode', 'offer_id',
                'dimension_unit', 'weight_unit', 'currency_code'):
        if key in payload and (not isinstance(payload[key], str) or len(payload[key]) > 20000):
            raise ValueError(f'invalid pool {key}')
    image = payload.get('image_url', '')
    if (not isinstance(image, str) or len(image.encode('utf-8')) > MAX_POOL_ITEM or
            (image and not (image.startswith('https://') or image.startswith('data:image/')))):
        raise ValueError('invalid pool image_url')
    attrs = payload.get('attributes', [])
    if (not isinstance(attrs, list) or len(attrs) > 50 or
            any(not isinstance(value, str) or len(value) > 160 for value in attrs)):
        raise ValueError('invalid pool attributes')
    ozon_attrs = payload.get('ozon_attributes', [])
    if not isinstance(ozon_attrs, list) or len(ozon_attrs) > 100:
        raise ValueError('invalid ozon_attributes')
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (TypeError, ValueError):
        raise ValueError('invalid pool payload') from None
    if len(encoded) > MAX_POOL_ITEM:
        raise ValueError('pool item is too large')
    return {'product_id': pid, 'updated_at': updated_at,
            'deleted': False, 'payload': payload}


class ApiServer(ThreadingHTTPServer):
    def __init__(self, address, database, token):
        self.database = database
        self.token = ('Bearer ' + token).encode('ascii')
        with closing(self.connect()) as conn, conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute('''CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY, captured_at TEXT NOT NULL, payload TEXT NOT NULL)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS pool (
                id TEXT PRIMARY KEY, updated_at TEXT NOT NULL, deleted INTEGER NOT NULL,
                payload TEXT NOT NULL)''')
            conn.execute('''CREATE TABLE IF NOT EXISTS settings (
                id TEXT PRIMARY KEY, updated_at TEXT NOT NULL, payload TEXT NOT NULL)''')
        super().__init__(address, Handler)

    def connect(self):
        return sqlite3.connect(self.database, timeout=5)

    def get_products(self, limit, offset):
        with closing(self.connect()) as conn, conn:
            total, = conn.execute('SELECT count(*) FROM products').fetchone()
            rows = conn.execute('SELECT payload FROM products ORDER BY captured_at DESC, id LIMIT ? OFFSET ?',
                                (limit, offset)).fetchall()
        return {'total': total, 'items': [json.loads(payload) for payload, in rows]}

    def save(self, rows):
        with closing(self.connect()) as conn, conn:
            conn.executemany('''INSERT INTO products(id, captured_at, payload) VALUES(?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET captured_at=excluded.captured_at, payload=excluded.payload
                WHERE excluded.captured_at > products.captured_at''',
                [(row['product_id'], row['captured_at'], json.dumps(row, ensure_ascii=False)) for row in rows])
            return conn.total_changes

    def get_pool(self, limit, offset):
        with closing(self.connect()) as conn, conn:
            total, = conn.execute('SELECT count(*) FROM pool').fetchone()
            rows = conn.execute(
                'SELECT id, updated_at, deleted, payload FROM pool '
                'ORDER BY updated_at DESC, id LIMIT ? OFFSET ?', (limit, offset)).fetchall()
        return {'total': total, 'items': [
            {'product_id': pid, 'updated_at': updated_at, 'deleted': bool(deleted),
             'payload': {} if deleted else json.loads(payload)}
            for pid, updated_at, deleted, payload in rows
        ]}

    def save_pool(self, rows):
        with closing(self.connect()) as conn, conn:
            before = conn.total_changes
            conn.executemany(
                '''INSERT INTO pool(id, updated_at, deleted, payload) VALUES(?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    updated_at=excluded.updated_at, deleted=excluded.deleted, payload=excluded.payload
                WHERE excluded.updated_at > pool.updated_at''',
                [(row['product_id'], row['updated_at'], int(row['deleted']),
                  json.dumps(row['payload'], ensure_ascii=False)) for row in rows])
            return conn.total_changes - before

    def get_settings(self):
        with closing(self.connect()) as conn, conn:
            row = conn.execute('SELECT updated_at, payload FROM settings WHERE id=?',
                               ('desktop_metadata',)).fetchone()
        return {'updated_at': row[0], **json.loads(row[1])} if row else {
            'updated_at': '1970-01-01T00:00:00+00:00', 'selection_rules': [], 'work_logs': []}

    def save_settings(self, value):
        rules, logs = value.get('selection_rules'), value.get('work_logs')
        if not isinstance(rules, list) or len(rules) > 1000 or not isinstance(logs, list) or len(logs) > 500:
            raise ValueError('invalid settings')
        for rule in rules:
            if (not isinstance(rule, dict) or not isinstance(rule.get('id'), str) or
                    set(rule) != {'id', 'name', 'keywords', 'action', 'enabled'} or
                    not isinstance(rule.get('name'), str) or len(rule['name']) > 200 or
                    not isinstance(rule.get('keywords'), str) or len(rule['keywords']) > 4000 or
                    rule.get('action') not in ('include', 'exclude') or
                    not isinstance(rule.get('enabled'), bool)):
                raise ValueError('invalid selection rule')
        for entry in logs:
            if (not isinstance(entry, dict) or not isinstance(entry.get('id'), str) or
                    set(entry) != {'id', 'at', 'action', 'detail'} or
                    not isinstance(entry.get('action'), str) or len(entry['action']) > 100 or
                    not isinstance(entry.get('detail'), str) or len(entry['detail']) > 1000):
                raise ValueError('invalid work log')
            clean_timestamp(entry.get('at'), 'log timestamp')
        try:
            encoded = json.dumps({'selection_rules': rules, 'work_logs': logs},
                                 ensure_ascii=False, allow_nan=False)
            if len(encoded.encode('utf-8')) > 2 * 1024 * 1024:
                raise ValueError
        except (TypeError, ValueError):
            raise ValueError('invalid settings') from None
        updated_at = clean_timestamp(value.get('updated_at'), 'updated_at')
        with closing(self.connect()) as conn, conn:
            conn.execute('''INSERT INTO settings(id, updated_at, payload) VALUES(?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at, payload=excluded.payload
                WHERE excluded.updated_at > settings.updated_at''',
                ('desktop_metadata', updated_at, encoded))
        return self.get_settings()


class Handler(BaseHTTPRequestHandler):
    timeout = 10
    server_version = 'PddProductAPI/1'

    def reply(self, status, value):
        body = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def route(self, upload=False):
        url = urlsplit(self.path)
        if not upload and url.path == '/health':
            return self.reply(200, {'status': 'ok'})
        if url.path not in (PRODUCTS, POOL, SETTINGS):
            return self.reply(404, {'error': 'not found'})
        auth = self.headers.get('Authorization', '').encode('utf-8')
        if not hmac.compare_digest(auth, self.server.token):
            return self.reply(401, {'error': 'invalid API token'})
        try:
            if not upload:
                if url.path == SETTINGS:
                    return self.reply(200, self.server.get_settings())
                params = parse_qs(url.query, max_num_fields=4)
                limit = int(params.get('limit', ['50'])[0])
                offset = int(params.get('offset', ['0'])[0])
                if not 1 <= limit <= 100 or not 0 <= offset <= 1000000:
                    raise ValueError('invalid pagination')
                getter = self.server.get_pool if url.path == POOL else self.server.get_products
                return self.reply(200, getter(limit, offset))
            size = int(self.headers.get('Content-Length', '0'))
            if not 1 <= size <= MAX_BODY:
                return self.reply(413, {'error': 'request body must be between 1 byte and 8 MiB'})
            data = json.loads(self.rfile.read(size))
            if url.path == SETTINGS:
                return self.reply(200, self.server.save_settings(data))
            items = data.get('items') if isinstance(data, dict) else None
            if not isinstance(items, list) or not 1 <= len(items) <= 100:
                raise ValueError('expected 1 to 100 products')
            if url.path == POOL:
                rows = [clean_pool_item(item) for item in items]
                return self.reply(200, {'received': len(rows),
                                        'changed': self.server.save_pool(rows)})
            rows = [clean_product(item) for item in items]
            return self.reply(200, {'received': len(rows), 'changed': self.server.save(rows)})
        except (ValueError, OverflowError, TimeoutError) as exc:
            reason = str(exc) if type(exc) is ValueError else 'invalid request'
            return self.reply(400, {'error': reason[:160]})
        except sqlite3.Error:
            logging.exception('database operation failed')
            return self.reply(503, {'error': 'database temporarily unavailable'})

    def do_GET(self):
        self.route()

    def do_POST(self):
        self.route(upload=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--database', type=Path, default=Path('pdd-products.sqlite3'))
    args = parser.parse_args()
    token = os.environ.get('PDD_API_TOKEN', '')
    if not re.fullmatch(r'[A-Za-z0-9_~-]{32,128}', token):
        parser.error('set PDD_API_TOKEN to a 32–128 character secret (e.g. openssl rand -hex 32)')
    with ApiServer((args.host, args.port), args.database, token) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
