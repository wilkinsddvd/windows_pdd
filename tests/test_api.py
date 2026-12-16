import importlib.util
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / 'server/app.py'
spec = importlib.util.spec_from_file_location('pdd_api', MODULE)
api = importlib.util.module_from_spec(spec)
import sys
sys.path.insert(0, str(MODULE.parents[1] / 'src-tauri/collector'))
sys.modules[spec.name] = api
spec.loader.exec_module(api)


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'products.sqlite3'
        self.server = api.ApiServer(('127.0.0.1', 0), self.db, 'a' * 64)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, path, method='GET', token='a' * 64, data=None):
        body = json.dumps(data, ensure_ascii=False).encode() if data is not None else None
        req = urllib.request.Request(self.base + path, data=body, method=method,
                                     headers={**({'Authorization': 'Bearer ' + token} if token else {}),
                                              'Content-Type': 'application/json'})
        try:
            response = urllib.request.urlopen(req, timeout=2)
        except urllib.error.HTTPError as exc:
            response = exc
        self.addCleanup(response.close)
        return response

    def product(self, **updates):
        return {'product_id': '123456789', 'title': '测试收纳盒',
                'product_url': 'https://mobile.yangkeduo.com/goods1.html?goods_id=123456789',
                'captured_at': datetime.now(timezone.utc).isoformat(),
                'attributes': ['材质：塑料'], **updates}

    def test_health_and_auth(self):
        self.assertEqual(json.load(self.request('/health'))['status'], 'ok')
        self.assertEqual(self.request('/v1/products', token=None).code, 401)
        self.assertEqual(self.request('/v1/products', token='b' * 64).code, 401)

    def test_upsert_query_and_stable_id_url(self):
        for title in ('先采集', '后来更新'):
            response = self.request('/v1/products', 'POST', data={'items': [self.product(title=title)]})
            self.assertEqual(response.code, 200)
        result = json.load(self.request('/v1/products?limit=10'))
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['items'][0]['title'], '后来更新')
        self.assertEqual(result['items'][0]['product_url'],
                         'https://mobile.yangkeduo.com/goods.html?goods_id=123456789')
        self.assertEqual(json.load(self.request('/v1/products?limit=1&offset=1'))['items'], [])

    def test_reject_hostile_or_invalid_data(self):
        bad = [self.product(product_id='../etc/passwd'), self.product(title=''),
               self.product(image_url='file:///tmp/secrets'),
               self.product(product_url='https://pifa.pinduoduo.com/goods/detail/?gid=123456789'),
               self.product(captured_at='2026-01-01T00:00:00'),
               self.product(attributes={'secret': 'value'})]
        for item in bad:
            with self.subTest(item=item):
                self.assertEqual(self.request('/v1/products', 'POST', data={'items': [item]}).code, 400)

    def test_request_limit(self):
        self.assertEqual(self.request('/v1/products', 'POST', data={'items': []}).code, 400)
        self.assertEqual(self.request('/v1/products?limit=101').code, 400)

    def test_pool_last_write_wins_and_tombstone(self):
        base = {'product_id': '123456789', 'deleted': False}
        payload = {'title': 'AI 修改后的标题', 'description': '俄语详情', 'price': '1290',
                   'ozon_status': '待上架', 'attributes': ['材质：塑料'],
                   'description_category_id': 17028922, 'type_id': 97001}
        old = {**base, 'updated_at': '2026-12-16T01:00:00Z', 'payload': payload}
        newer = {**base, 'updated_at': '2026-12-16T02:00:00Z',
                 'payload': {**payload, 'title': '较新的标题'}}
        self.assertEqual(self.request('/v1/pool', 'POST', data={'items': [newer]}).code, 200)
        self.assertEqual(self.request('/v1/pool', 'POST', data={'items': [old]}).code, 200)
        result = json.load(self.request('/v1/pool?limit=10'))
        self.assertEqual(result['total'], 1)
        self.assertEqual(result['items'][0]['payload']['title'], '较新的标题')
        removed = {**base, 'updated_at': '2026-12-16T03:00:00Z', 'deleted': True}
        self.assertEqual(self.request('/v1/pool', 'POST', data={'items': [removed]}).code, 200)
        result = json.load(self.request('/v1/pool?limit=10'))
        self.assertTrue(result['items'][0]['deleted'])
        self.assertEqual(result['items'][0]['payload'], {})

    def test_pool_rejects_secrets_and_invalid_records(self):
        item = {'product_id': '123456789', 'updated_at': '2026-12-16T02:00:00Z',
                'deleted': False, 'payload': {'title': '标题', 'api_key': 'secret'}}
        self.assertEqual(self.request('/v1/pool', 'POST', data={'items': [item]}).code, 400)
        item['payload'] = {'title': '标题'}
        item['updated_at'] = '2026-12-16T02:00:00'
        self.assertEqual(self.request('/v1/pool', 'POST', data={'items': [item]}).code, 400)

    def test_settings_roundtrip_and_validation(self):
        payload = {'updated_at': '2026-12-16T02:00:00Z',
                   'selection_rules': [{'id': 'r1', 'name': '家居', 'keywords': '收纳,置物',
                                        'action': 'include', 'enabled': True}],
                   'work_logs': [{'id': 'l1', 'at': '2026-12-16T02:00:00Z',
                                  'action': '新增选品规则', 'detail': '家居：收纳,置物'}]}
        saved = json.load(self.request('/v1/settings', 'POST', data=payload))
        self.assertEqual(saved['selection_rules'], payload['selection_rules'])
        loaded = json.load(self.request('/v1/settings'))
        self.assertEqual(loaded['work_logs'], payload['work_logs'])
        payload['selection_rules'][0]['api_key'] = 'secret'
        self.assertEqual(self.request('/v1/settings', 'POST', data=payload).code, 400)

    def test_desktop_worker_roundtrip(self):
        from pdd_collector import cloud_download_all, cloud_request
        token = 'a' * 64
        product = self.product()
        self.assertEqual(cloud_request(self.base, token, 'upload', [product])['changed'], 1)
        self.assertEqual(cloud_request(self.base, token, 'upload', [product])['changed'], 0)
        data = cloud_request(self.base, token, 'download')
        self.assertEqual(data['items'][0]['title'], product['title'])
        pool = {'product_id': '123456789', 'updated_at': '2026-12-16T02:00:00Z',
                'deleted': False, 'payload': {'title': '商品池标题'}}
        self.assertEqual(cloud_request(self.base, token, 'upload_pool', [pool])['changed'], 1)
        items, total = cloud_download_all(self.base, token, 'download_pool')
        self.assertEqual(total, 1)
        self.assertEqual(items[0]['payload']['title'], '商品池标题')
        with self.assertRaisesRegex(ValueError, '401'):
            cloud_request(self.base, 'b' * 64, 'download')
