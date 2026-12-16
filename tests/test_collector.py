import json
import subprocess
import sys
import threading
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

COLLECTOR = Path(__file__).resolve().parents[1] / 'src-tauri/collector/pdd_collector.py'
sys.path.insert(0, str(COLLECTOR.parent))
from pdd_collector import EXTRACT, HOME, Worker, product_id, search_terms  # noqa: E402
import pdd_collector as collector  # noqa: E402


class CollectorTest(unittest.TestCase):
    def test_cloud_batch_identity_and_failure_are_emitted(self):
        worker = Worker()
        events = []
        worker.emit = lambda event, **data: events.append((event, data))
        with mock.patch.object(collector, 'cloud_request', return_value={'changed': 1}):
            worker.sync_cloud({
                'operation': 'upload', 'base': 'https://example.test',
                'token': 'a' * 64, 'items': [{'product_id': '123'}],
                'batch_id': 'auto-batch-1',
            })
        self.assertEqual(events[0][0], 'cloud_uploaded')
        self.assertEqual(events[0][1]['batch_id'], 'auto-batch-1')

        completed = threading.Event()
        failures = []

        def fail(_command):
            raise ValueError('network down')

        def capture(event, **data):
            failures.append((event, data))
            completed.set()

        worker.sync_cloud = fail
        worker.emit = capture
        worker.cloud_commands.put({'operation': 'upload', 'batch_id': 'auto-batch-2'})
        self.assertTrue(completed.wait(1))
        self.assertEqual(failures[0][0], 'cloud_error')
        self.assertEqual(failures[0][1]['batch_id'], 'auto-batch-2')
        self.assertEqual(failures[0][1]['operation'], 'upload')

    def test_ozon_store_actions_build_official_payloads(self):
        calls = []
        def fake_api(client_id, api_key, path, payload):
            calls.append((path, payload))
            if path == '/v2/warehouse/list':
                return {'warehouses': [{'warehouse_id': 99, 'name': '主仓', 'status': 'created'}], 'has_next': False}
            if path == '/v3/chat/list':
                return {'chats': [{'chat': {'chat_id': 'chat-1', 'chat_status': 'OPENED'},
                                   'unread_count': 1}], 'total_unread_count': 1, 'has_next': False}
            if path == '/v3/chat/history':
                return {'messages': [{'messageId': 7, 'created_at': '2026-12-16T00:00:00Z',
                                      'data': ['你好'], 'is_read': False,
                                      'user': {'id': '1', 'type': 'Customer'}}]}
            if path == '/v2/products/stocks':
                return {'result': [{'product_id': 123, 'updated': True}]}
            return {'result': True}
        with mock.patch.object(collector, 'ozon_api', side_effect=fake_api):
            self.assertEqual(collector.ozon_warehouses('6406005', 'key')[0]['warehouse_id'], 99)
            self.assertTrue(collector.ozon_archive('6406005', 'key', ['123'], True)['success'])
            stock = collector.ozon_update_stock('6406005', 'key',
                                                [{'product_id': 'p', 'ozon_product_id': 123}], 99, 5)
            self.assertEqual(stock['items'][0]['product_id'], 123)
            messages = collector.ozon_messages('6406005', 'key')
            self.assertEqual(messages['chats'][0]['messages'][0]['message_id'], '7')
        self.assertIn(('/v1/product/archive', {'product_id': [123]}), calls)
        stock_payload = next(payload for path, payload in calls if path == '/v2/products/stocks')
        self.assertEqual(stock_payload['stocks'][0]['warehouse_id'], 99)

    def test_urls(self):
        self.assertEqual(product_id('https://mobile.yangkeduo.com/goods.html?goods_id=12345&sn=1'), '12345')
        self.assertEqual(product_id('https://mobile.pinduoduo.com/goods1.html?goods_id=12345'), '12345')
        for url in ('https://mobile.yangkeduo.com.evil.example/goods.html?goods_id=12345',
                    'http://mobile.yangkeduo.com/goods.html?goods_id=12345',
                    'https://mobile.yangkeduo.com/search_result.html?goods_id=12345',
                    'https://mobile.yangkeduo.com/goods.html?goods_id=1&goods_id=2',
                    'https://pifa.pinduoduo.com/goods/detail/?gid=12345',
                    'https://mobile.yangkeduo.com/login.html?goods_id=12345'):
            with self.subTest(url=url):
                self.assertIsNone(product_id(url))

    def test_multiple_category_search_terms(self):
        self.assertEqual(search_terms('厨房收纳，露营灯\n宠物用品;露营灯'),
                         ['厨房收纳', '露营灯', '宠物用品'])
        self.assertEqual(len(search_terms(','.join(f'类目{i}' for i in range(30)))), 20)

    def test_protocol(self):
        result = subprocess.run([sys.executable, str(COLLECTOR)], text=True, check=True,
                                input='{"action":"shutdown"}\n', capture_output=True, timeout=10)
        self.assertEqual(json.loads(result.stdout), {'event': 'ready'})

    def test_rendered_fields_and_blockers(self):
        js = '''
const extract = new Function(JSON.parse(require('fs').readFileSync(0,'utf8')));
const element = innerText => ({innerText, getClientRects:()=>[{}]});
global.getComputedStyle = () => ({visibility:'visible'});
global.location = {pathname:'/goods.html'};
global.document = {
  title:'拼多多', body:{innerText:'收纳盒\\n￥12.90 起\\n已拼 1.2万+件\\n商品评价 2.3万+\\n包邮'},
  querySelector: () => null,
  querySelectorAll: s => s.includes('goods-name') ? [element('透明收纳盒')] :
    s.includes('mall-name') ? [element('收纳旗舰店')] :
    s.includes('goods-attr') ? [element('材质：塑料')] : [],
};
const product = extract(true);
document.body.innerText = '请拖动滑块';
const blocked = extract(true);
location.pathname = '/login.html'; document.body.innerText = '微信扫码登录';
const login = extract(false);
location.pathname = '/goods.html'; document.body.innerText = '手机登录\\n扫码登录\\n发送验证码';
const observedLogin = extract(true);
document.body.innerText = '';
document.querySelectorAll = () => [];
document.querySelector = () => ({content:'拼多多商城'});
console.log(JSON.stringify([product, blocked, login, observedLogin, extract(true)]));
'''
        proc = subprocess.run(['node', '-e', js], input=json.dumps(EXTRACT), encoding='utf-8',
                              capture_output=True, check=True, timeout=10)
        row, blocker, login, observed_login, shell = json.loads(proc.stdout)
        self.assertEqual(row['title'], '透明收纳盒')
        self.assertEqual(row['price'], '￥12.90 起')
        self.assertEqual(row['sales'], '已拼 1.2万+件')
        self.assertEqual(row['rating'], '商品评价 2.3万+')
        self.assertEqual(row['shop'], '收纳旗舰店')
        self.assertEqual(row['shipping'], '包邮')
        self.assertEqual(row['attributes'], ['材质：塑料'])
        self.assertEqual(blocker['state'], 'verification')
        self.assertEqual(login['state'], 'login')
        self.assertEqual(observed_login['state'], 'login')
        self.assertEqual(shell['state'], 'empty')

    def test_current_product_without_navigation(self):
        worker = Worker()
        worker.driver = SimpleNamespace(
            current_url=HOME + 'goods.html?goods_id=12345',
            execute_script=lambda *args: {'state': 'ok', 'title': '收纳盒', 'image_url': ''})
        events = []
        worker.emit = lambda event, **data: events.append((event, data))
        worker.collect({'current_page': True})
        self.assertEqual(events[1][0], 'product_collected')
        self.assertEqual(events[1][1]['product']['product_id'], '12345')
        self.assertEqual(events[-1][1], {'count': 1, 'reason': 'done'})

    def test_mobile_source_link_is_canonicalized(self):
        worker = Worker()
        worker.driver = SimpleNamespace(current_url='https://mobile.yangkeduo.com/goods.html?goods_id=123')
        events = []
        worker.emit = lambda event, **data: events.append(data)
        worker.record({'product_id': '123', 'title': '测试', 'image_url': ''}, 1, 1)
        self.assertEqual(events[0]['product']['product_url'],
                         'https://mobile.yangkeduo.com/goods.html?goods_id=123')

    def test_current_page_id_must_match(self):
        worker = Worker()
        worker.driver = SimpleNamespace(
            current_url=HOME + 'goods.html?goods_id=56789',
            execute_script=lambda *args: {'state': 'ok'})
        self.assertEqual(worker.inspect_current(True, '12345'), {'state': 'unexpected'})
        worker.driver.current_url = HOME
        self.assertEqual(worker.inspect_current(True), {'state': 'not_product'})

    def test_current_login_yields_no_product(self):
        worker = Worker()
        worker.driver = SimpleNamespace(current_url=HOME + 'login.html',
                                       execute_script=lambda *args: {'state': 'login'})
        events = []
        worker.emit = lambda event, **data: events.append((event, data))
        worker.collect({'current_page': True})
        self.assertEqual(events[-1], ('completed', {'count': 0, 'reason': 'login'}))

    def test_current_category_list_follows_next_page_and_deduplicates(self):
        worker = Worker()
        first, second = HOME + 'search_result.html?search_key=x', HOME + 'search_result.html?search_key=x&page=2'
        item1, item2 = (HOME + 'goods.html?goods_id=' + pid for pid in ('123', '456'))
        worker.driver = SimpleNamespace(current_url=first)
        visited, events = [], []
        worker.emit = lambda event, **data: events.append((event, data))
        worker.inspect_current = lambda detail: {'state': 'ok', 'links': [item1], 'next': second}

        def inspect(url, delay, detail):
            visited.append(url)
            worker.driver.current_url = url
            if not detail:
                return {'state': 'ok', 'links': [item1, item2], 'next': first}
            return {'state': 'ok', 'product_id': product_id(url), 'title': '测试商品', 'image_url': ''}

        worker.inspect = inspect
        worker.collect({'current_list': True, 'pages': 3})
        self.assertEqual(visited, [second, item1, item2])
        self.assertEqual(events[-1], ('completed', {'count': 2, 'reason': 'done'}))

    def test_cancel_before_navigation(self):
        worker = Worker()
        worker.stop.set()
        self.assertEqual(worker.inspect(HOME, 2, True), {'state': 'stopped'})
