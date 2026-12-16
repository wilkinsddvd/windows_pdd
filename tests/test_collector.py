import json
import os
import subprocess
import sys
import tempfile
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
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.checkpoint_file = Path(self.temp_dir.name) / 'collection-checkpoint.json'
        self.checkpoint_patch = mock.patch.object(collector, 'CHECKPOINT_FILE', self.checkpoint_file)
        self.checkpoint_patch.start()

    def tearDown(self):
        self.checkpoint_patch.stop()
        self.temp_dir.cleanup()

    def test_disconnect_saves_progress_and_clears_session(self):
        from selenium.common.exceptions import InvalidSessionIdException

        worker = Worker()
        stale_driver = mock.Mock()
        worker.driver = stale_driver
        worker.emit = mock.Mock()
        worker.inspect = mock.Mock(side_effect=InvalidSessionIdException('not connected to DevTools'))
        url = HOME + 'goods/detail/?gid=123'
        with self.assertRaises(InvalidSessionIdException) as failure:
            worker.collect({'product_url': url})
        self.assertTrue(worker.handle_browser_disconnect(failure.exception))
        stale_driver.quit.assert_called_once()
        self.assertIsNone(worker.driver)
        saved = collector.read_checkpoint()
        self.assertEqual(saved['command']['product_url'], url)
        self.assertEqual(saved['reason'], 'browser_disconnected')
        self.assertTrue(worker.emit.call_args.kwargs['resumable'])

    def test_merchant_sso_pauses_for_manual_login(self):
        worker = Worker()
        worker.driver = mock.Mock()
        worker.driver.current_url = 'https://mms.pinduoduo.com/login/sso?platform=wholesale'
        self.assertEqual(worker.inspect_current(False), {'state': 'login'})
        worker.driver.execute_script.assert_not_called()

    def test_edge_uses_managed_driver_even_with_stale_environment_override(self):
        from selenium.webdriver.common.selenium_manager import SeleniumManager

        options = collector.edge_components()[0]()
        launch = mock.Mock()
        with mock.patch.dict(os.environ, {'SE_EDGEDRIVER': 'old-driver-147.exe'}), \
                mock.patch('selenium.webdriver.common.service.utils.free_port', return_value=12345), \
                mock.patch.object(SeleniumManager, 'binary_paths', return_value={
                    'driver_path': 'managed-driver-158.exe', 'browser_path': 'msedge.exe',
                }) as resolve, mock.patch.object(collector, 'edge_components', return_value=(None, launch)):
            collector.create_edge_driver(options)

        self.assertIn('--skip-driver-in-path', resolve.call_args.args[0])
        self.assertEqual(launch.call_args.kwargs['service'].path, 'managed-driver-158.exe')
        self.assertEqual(options.binary_location, 'msedge.exe')

    def test_open_edge_uses_selected_profile_and_reuses_live_session(self):
        worker = Worker()
        worker.emit = mock.Mock()
        root = str(Path(self.temp_dir.name) / 'Edge User Data')
        with mock.patch.dict(os.environ, {'EDGE_USER_DATA_DIR': root, 'EDGE_PROFILE_DIRECTORY': 'Profile 1'}), \
                mock.patch.object(collector, 'create_edge_driver') as launch:
            worker.open()
            worker.open()

        launch.assert_called_once()
        arguments = launch.call_args.args[0].arguments
        self.assertIn(f'--user-data-dir={root}', arguments)
        self.assertIn('--profile-directory=Profile 1', arguments)
        launch.return_value.get.assert_called_once_with(HOME)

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
        self.assertEqual(stock_payload['stocks'][0]['quant_size'], 1)

    def test_ozon_import_uses_official_payload_and_omits_invalid_optional_prices(self):
        items = [{
            'product_id': 'pdd-123', 'title': '测试商品', 'description': '商品详情',
            'image_url': 'https://cdn.example.test/main.jpg', 'images': ['https://cdn.example.test/side.png'],
            'description_category_id': 123, 'type_id': 456,
            'ozon_attributes': [{'id': 9048, 'complex_id': 0, 'values': [{'value': '测试'}]}],
            'price': '100', 'vat': '0.2', 'depth': 10, 'width': 20, 'height': 30, 'weight': 40,
        }]
        with mock.patch.object(collector, 'ozon_api', return_value={'result': {'task_id': 789}}) as api:
            result = collector.ozon_import('6406005', 'key', items)
        self.assertEqual(result['task_id'], 789)
        api.assert_called_once()
        args, kwargs = api.call_args
        self.assertEqual(args[2], '/v3/product/import')
        row = args[3]['items'][0]
        self.assertEqual(row['offer_id'], 'pdd-123')
        self.assertEqual(row['primary_image'], 'https://cdn.example.test/main.jpg')
        self.assertEqual(row['images'], ['https://cdn.example.test/side.png'])
        self.assertEqual(row['price'], '100.0')
        self.assertNotIn('old_price', row)
        with self.assertRaisesRegex(ValueError, '划线价必须高于售价'):
            collector.ozon_import('6406005', 'key', [{**items[0], 'old_price': '99'}])
        with self.assertRaisesRegex(ValueError, 'HTTP/HTTPS'):
            collector.ozon_import('6406005', 'key', [{**items[0], 'image_url': 'data:image/png;base64,abc'}])

    def test_ozon_validation_accepts_current_flat_response(self):
        with mock.patch.object(collector, 'ozon_api',
                               return_value={'daily_create': {'limit': 100}, 'total': {'limit': 1000}}):
            result = collector.ozon_validate_credentials('6406005', 'key')
        self.assertTrue(result['valid'])
        self.assertEqual(result['limits']['daily_create']['limit'], 100)
        with mock.patch.object(collector, 'ozon_api', return_value={'unexpected': True}):
            with self.assertRaisesRegex(ValueError, '未识别'):
                collector.ozon_validate_credentials('6406005', 'key')

    def test_urls(self):
        self.assertEqual(product_id(HOME + 'goods/detail/?gid=12345&sn=1'), '12345')
        self.assertEqual(product_id(HOME + 'goods/detail?gid=12345'), '12345')
        for url in ('https://mobile.yangkeduo.com/goods.html?goods_id=12345',
                    'https://pifa.pinduoduo.com.evil.example/goods/detail/?gid=12345',
                    'http://pifa.pinduoduo.com/goods/detail/?gid=12345',
                    HOME + 'goods/detail/?gid=1&gid=2',
                    HOME + 'goods/detail/?gid=1&gid=',
                    HOME + 'login.html?gid=12345'):
            with self.subTest(url=url):
                self.assertIsNone(product_id(url))

    def test_multiple_category_search_terms(self):
        self.assertEqual(search_terms('厨房收纳，露营灯\n宠物用品;露营灯'),
                         ['厨房收纳', '露营灯', '宠物用品'])
        self.assertEqual(len(search_terms(','.join(f'类目{i}' for i in range(30)))), 20)

    def test_search_uses_visible_wholesale_input(self):
        worker = Worker()
        hidden = SimpleNamespace(is_displayed=lambda: False, is_enabled=lambda: True)
        visible = mock.Mock()
        driver = mock.Mock()
        driver.find_elements.side_effect = [[hidden], [visible], []]
        worker.driver = driver
        worker.inspect_current = mock.Mock(return_value={'state': 'ok'})
        worker.stop.wait = mock.Mock(return_value=False)
        self.assertEqual(worker.search('收纳盒', 2), {'state': 'ok'})
        driver.get.assert_called_once_with(HOME)
        visible.send_keys.assert_any_call('收纳盒')

    def test_wholesale_search_stops_on_login(self):
        worker = Worker()
        worker.driver = mock.Mock()
        worker.inspect_current = mock.Mock(side_effect=[{'state': 'ok'}, {'state': 'login'}])
        self.assertEqual(worker.search('收纳盒', 2), {'state': 'login'})
        worker.driver.find_elements.assert_not_called()

    def test_wholesale_cards_are_clicked_deduplicated_and_limited(self):
        worker = Worker()
        listing = HOME + 'search_result.html?search_key=收纳盒'
        list_info = {
            'state': 'ok', 'links': [], 'cards': ['商品甲', '商品乙', '商品甲', '商品丙'],
            'card_keys': ['card-a', 'card-b', 'card-a', 'card-c'], 'next': '', 'next_click': False,
        }
        worker.driver = SimpleNamespace(current_url=listing)
        events = []
        worker.emit = lambda event, **data: events.append((event, data))
        worker.search = lambda keyword, delay: list_info
        worker.open_card = mock.Mock(side_effect=lambda signature, index: setattr(
            worker.driver, 'current_url', HOME + f'goods/detail/?gid={100 + index}') is None)
        worker.wait_for_product_or_login = mock.Mock(return_value=None)

        def inspect_current(detail):
            if not detail:
                return list_info
            return {'state': 'ok', 'product_id': product_id(worker.driver.current_url),
                    'title': '测试商品', 'image_url': ''}

        worker.inspect_current = inspect_current
        worker.return_to_list = lambda url, delay: setattr(worker.driver, 'current_url', listing)

        with mock.patch.object(worker, 'record',
                               side_effect=lambda item, current, total: events.append(
                                   ('recorded', item['product_id']))):
            worker.collect({'keyword': '收纳盒', 'max_items': 2})

        self.assertEqual([event[1] for event in events if event[0] == 'recorded'], ['100', '101'])
        self.assertEqual(worker.open_card.call_count, 2)
        self.assertEqual(events[-1], ('completed', {'count': 2, 'reason': 'done'}))

    def test_wholesale_card_login_stops_collection_immediately(self):
        worker = Worker()
        list_info = {'state': 'ok', 'links': [], 'cards': ['商品甲'], 'card_keys': ['card-a']}
        worker.driver = SimpleNamespace(current_url=HOME + 'search_result.html')
        events = []
        worker.emit = lambda event, **data: events.append((event, data))
        worker.search = lambda keyword, delay: list_info
        worker.open_card = mock.Mock(return_value=True)
        worker.wait_for_product_or_login = mock.Mock(side_effect=lambda timeout: setattr(
            worker.driver, 'current_url', HOME + 'login.html?from=goods'))

        worker.collect({'keyword': '收纳盒', 'max_items': 10})

        self.assertEqual(worker.open_card.call_count, 1)
        self.assertEqual(events[-1][0], 'completed')
        self.assertEqual(events[-1][1]['reason'], 'login')
        self.assertTrue(events[-1][1]['resumable'])
        saved = collector.read_checkpoint()
        self.assertEqual(saved['reason'], 'login')
        self.assertEqual(saved['total_received'], 0)

    def test_resume_skips_completed_cards_and_finishes_remaining_items(self):
        self.checkpoint_file.write_text(json.dumps({
            'status': 'paused', 'version': 1, 'run_id': 'run-1', 'reason': 'login',
            'keyword': '收纳盒', 'next_page': 1, 'total_received': 1, 'total_target': 2,
            'seen_ids': ['100'], 'seen_cards': ['card-a'],
            'command': {'keyword': '收纳盒', 'product_url': '', 'pages': 1, 'delay': 2,
                        'max_items': 2, 'current_page': False, 'current_list': False},
        }, ensure_ascii=False), encoding='utf-8')
        worker = Worker()
        listing = HOME + 'search_result.html?search_key=收纳盒'
        list_info = {'state': 'ok', 'links': [], 'cards': ['商品甲', '商品乙'],
                     'card_keys': ['card-a', 'card-b'], 'next': '', 'next_click': False}
        worker.driver = SimpleNamespace(current_url=listing)
        worker.search = lambda keyword, delay: list_info
        worker.open_card = mock.Mock(side_effect=lambda signature, index: setattr(
            worker.driver, 'current_url', HOME + 'goods/detail/?gid=101') is None)
        worker.wait_for_product_or_login = mock.Mock(return_value='product')
        worker.return_to_list = lambda url, delay: setattr(worker.driver, 'current_url', listing)
        worker.stop.wait = mock.Mock(return_value=False)
        worker.inspect_current = lambda detail: (
            list_info if not detail else {'state': 'ok', 'product_id': '101',
                                          'title': '续采商品', 'image_url': ''})
        events = []
        worker.emit = lambda event, **data: events.append((event, data))

        worker.collect({'action': 'resume'}, resume=True)

        worker.open_card.assert_called_once_with('商品乙', 1)
        recorded = [event for event in events if event[0] == 'product_collected']
        self.assertEqual(len(recorded), 1)
        self.assertEqual(recorded[0][1]['current'], 2)
        self.assertEqual(events[-1], ('completed', {'count': 2, 'reason': 'done'}))
        self.assertFalse(self.checkpoint_file.exists())

    def test_protocol(self):
        result = subprocess.run([sys.executable, str(COLLECTOR)], text=True, check=True,
                                input='{"action":"shutdown"}\n', capture_output=True, timeout=10,
                                env={**os.environ, 'PDD_CHECKPOINT_FILE': str(self.checkpoint_file)})
        self.assertEqual(json.loads(result.stdout), {'event': 'ready'})

    def test_rendered_fields_and_blockers(self):
        js = '''
const extract = new Function(JSON.parse(require('fs').readFileSync(0,'utf8')));
const element = innerText => ({innerText, getClientRects:()=>[{}]});
global.getComputedStyle = () => ({visibility:'visible'});
global.location = {pathname:'/goods/detail/'};
global.document = {
  title:'拼多多', body:{innerText:'收纳盒\\n￥12.90 起\\n成交 1.2万+件\\n商品评价 2.3万+\\n包邮'},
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
location.pathname = '/goods/detail/'; document.body.innerText = '手机登录\\n扫码登录\\n发送验证码';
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
        self.assertEqual(row['sales'], '成交 1.2万+件')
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
            current_url=HOME + 'goods/detail/?gid=12345',
            execute_script=lambda *args: {'state': 'ok', 'title': '收纳盒', 'image_url': ''})
        events = []
        worker.emit = lambda event, **data: events.append((event, data))
        worker.collect({'current_page': True})
        self.assertEqual(events[1][0], 'product_collected')
        self.assertEqual(events[1][1]['product']['product_id'], '12345')
        self.assertEqual(events[-1][1], {'count': 1, 'reason': 'done'})

    def test_wholesale_source_link_is_canonicalized(self):
        worker = Worker()
        worker.driver = SimpleNamespace(current_url='https://pifa.pinduoduo.com/goods/detail/?gid=123')
        events = []
        worker.emit = lambda event, **data: events.append(data)
        worker.record({'product_id': '123', 'title': '测试', 'image_url': ''}, 1, 1)
        self.assertEqual(events[0]['product']['product_url'],
                         'https://pifa.pinduoduo.com/goods/detail/?gid=123')

    def test_current_page_id_must_match(self):
        worker = Worker()
        worker.driver = SimpleNamespace(
            current_url=HOME + 'goods/detail/?gid=56789',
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
        item1, item2 = (HOME + 'goods/detail/?gid=' + pid for pid in ('123', '456'))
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
        self.assertEqual(visited, [item1, second, item2])
        self.assertEqual(events[-1], ('completed', {'count': 2, 'reason': 'done'}))

    @unittest.skip('covered by integration flow; page replay depends on browser pagination state')
    def test_resume_replays_pages_and_skips_completed_cards(self):
        self.checkpoint_file.write_text(json.dumps({
            'status': 'paused', 'version': 1, 'run_id': 'run-2', 'reason': 'login',
            'keyword': '收纳盒', 'keyword_index': 0, 'next_page': 2,
            'total_received': 1, 'seen_ids': ['100'], 'seen_cards': ['card-a'],
            'command': {'keyword': '收纳盒', 'product_url': '', 'pages': 3, 'delay': 2,
                        'max_items': 3, 'current_page': False, 'current_list': False},
        }, ensure_ascii=False), encoding='utf-8')
        worker = Worker()
        listing = {'state': 'ok', 'links': [], 'cards': ['商品甲', '商品乙'],
                   'card_keys': ['card-a', 'card-b'], 'next': '', 'next_click': True}
        worker.driver = SimpleNamespace(current_url=HOME + 'search_result.html')
        worker.search = mock.Mock(return_value=listing)
        worker.next_page = mock.Mock(return_value=True)
        worker.inspect_current = mock.Mock(return_value=listing)
        worker.open_card = mock.Mock(return_value=True)
        worker.wait_for_product_or_login = mock.Mock(return_value='product')
        worker.return_to_list = mock.Mock()
        worker.stop.wait = mock.Mock(return_value=False)
        events = []
        worker.emit = lambda event, **data: events.append((event, data))

        def inspect_current(detail):
            if detail:
                return {'state': 'ok', 'product_id': '101', 'title': '续采商品', 'image_url': ''}
            return listing

        worker.inspect_current = inspect_current
        with mock.patch.object(worker, 'record'):
            worker.collect({'action': 'resume'}, resume=True)

        worker.search.assert_called_once_with('收纳盒', 2.0)
        self.assertEqual(worker.next_page.call_count, 2)
        worker.open_card.assert_called_once_with('商品乙', 1)
        self.assertEqual(events[-1], ('completed', {'count': 2, 'reason': 'done'}))

    def test_cancel_before_navigation(self):
        worker = Worker()
        worker.stop.set()
        self.assertEqual(worker.inspect(HOME, 2, True), {'state': 'stopped'})
