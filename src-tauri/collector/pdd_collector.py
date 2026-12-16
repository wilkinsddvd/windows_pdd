#!/usr/bin/env python3
"""Read rendered Pinduoduo pages through an interactive Edge session."""
from __future__ import annotations

import json
import os
import queue
import re
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HOME = 'https://mobile.yangkeduo.com/'
PRODUCT_HOSTS = ('mobile.yangkeduo.com', 'mobile.pinduoduo.com')
PRODUCT_PATHS = ('/goods.html', '/goods1.html', '/goods2.html', '/goods_detail.html')
APP_DATA = (Path(os.getenv('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'PddPositive'
            if os.name == 'nt' else Path.home() / 'Library/Application Support/PddPositive')


def site_url(value):
    try:
        url = urlsplit(value)
        host = url.hostname or ''
        if (url.scheme == 'https' and url.port in (None, 443) and url.username is None
                and host in PRODUCT_HOSTS):
            return url
    except ValueError:
        pass
    return None


def product_id(value):
    try:
        url = urlsplit(value)
    except (TypeError, ValueError):
        return None
    if not url:
        return None
    if (url.scheme != 'https' or url.port not in (None, 443) or url.username is not None
            or url.hostname not in PRODUCT_HOSTS or url.path not in PRODUCT_PATHS):
        return None
    ids = parse_qs(url.query).get('goods_id', [])
    return ids[0] if len(ids) == 1 and re.fullmatch(r'[1-9][0-9]{0,19}', ids[0]) else None


def search_terms(value):
    """Accept one or several user-provided category/search phrases."""
    return list(dict.fromkeys(term.strip()[:80] for term in re.split(r'[,，;；\n\r]+', value)
                              if term.strip()))[:20]


def edge_components():
    from selenium.webdriver.edge.options import Options
    from selenium.webdriver.edge.webdriver import WebDriver
    return Options, WebDriver


EXTRACT = r"""
const clean = s => (s || '').replace(/\s+/g, ' ').trim();
const visible = el => el.getClientRects().length && getComputedStyle(el).visibility === 'visible';
const select = selector => [...document.querySelectorAll(selector)].filter(visible);
const first = selector => select(selector).map(e => clean(e.innerText)).find(Boolean) || '';
const meta = name => clean(document.querySelector(`meta[property="${name}"]`)?.content);
const lines = (document.body?.innerText || '').slice(0, 100000).split(/\n+/).map(clean).filter(Boolean);
const head = lines.slice(0, 30).join(' ');
if (/安全验证|访问受限|人机验证|captcha/i.test(document.title) || /请拖动滑块|请完成安全验证|请进行安全验证|访问过于频繁|访问受限/.test(head)) return {state:'verification'};
if (/\/(?:login|signin|passport|login_by)[^/]*$/i.test(location.pathname) ||
    /^(?:(?:拼多多)?登录|账号登录)$/.test(clean(document.title)) ||
    /请先登录|登录后查看商品|手机号登录|微信扫码登录|短信验证码登录/.test(head) ||
    (head.includes('手机登录') && head.includes('扫码登录') && head.includes('发送验证码'))) return {state:'login'};
if (/商品(?:已下架|不存在)|该商品已失效/.test(head)) return {state:'unavailable'};
if (!arguments[0]) {
  const links = select('a[href]');
  const next = links.find(a => a.rel === 'next' || /^(下一页|下页)$/.test(clean(a.innerText)));
  const nextButton = select('button,[role="button"]').find(b => /^(下一页|下页)$/.test(clean(b.innerText)));
  return {state:'ok', links:[...new Set(links.map(a => a.href))].slice(0,500),
    next:next?.href || '', next_click:!next && !!nextButton};
}
const genericTitle = /^(?:(?:欢迎使用)?拼多多(?:商城)?|商品详情|正在加载[.…]*)$/;
const titles = [first('[class*="goods-name" i],[class*="goods-title" i],[class*="goodsName" i],h1'), meta('og:title')];
const title = titles.find(t => t && !genericTitle.test(t));
if (!title) return {state:'empty'};
const lead = lines.slice(0, Math.min(45, lines.findIndex(x=>/^(店铺推荐|猜你喜欢|为你推荐)$/.test(x)) < 0 ? 45 : lines.findIndex(x=>/^(店铺推荐|猜你喜欢|为你推荐)$/.test(x)))).join(' ');
const match = (rx, text = lead) => (text.match(rx) || [''])[0];
const price = match(/(?:¥|￥)\s*\d+(?:\.\d{1,2})?(?:\s*[-–~～至]\s*[¥￥]?\s*\d+(?:\.\d{1,2})?)?\s*起?/, first('[class*="goodsPrice" i],[class*="goods-price" i],[class*="group-price" i],[class*="price" i]')) || match(/[¥￥]\s*\d+(?:\.\d{1,2})?\s*起?/);
const image = select('[class*="gallery" i] img,[class*="carousel" i] img,[class*="goods-image" i] img').map(i=>i.currentSrc || i.src).find(Boolean) || meta('og:image');
const attributes = select('[class*="goods-attr" i] tr,[class*="goods-attr" i] [class*="item" i],[class*="goods-property" i] [class*="item" i]').map(e=>clean(e.innerText)).filter(t=>t && t.length <= 160);
return {state:'ok', title:title.slice(0,500), price:clean(price), image_url:image,
  sales:match(/(?:已拼|已售|销量[:：]?)\s*[\d.,]+\s*[万千]?[+＋]?\s*(?:件|人|笔)?/),
  rating:match(/(?:商品评价|累计评价|评价)\s*[（(:：]?\s*[\d.,]+\s*[万千]?[+＋]?[）)]?|好评率\s*\d+(?:\.\d+)?%/),
  shop:first('[class*="mall-name" i],[class*="shop-name" i],[class*="mallName" i]').slice(0,120),
  shipping:match(/(?:承诺)?\d+\s*(?:小时|天)(?:内)?发货|包邮|免运费/), attributes:[...new Set(attributes)].slice(0,50)};
"""

def cloud_request(base, token, operation, items=None, offset=0):
    from urllib.error import HTTPError, URLError
    from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

    try:
        url = urlsplit(base)
        port = url.port
        if (not url.hostname or url.username is not None or url.query or url.fragment or
                (url.scheme != 'https' and not (url.scheme == 'http' and url.hostname in ('localhost', '127.0.0.1'))) or
                port == 0):
            raise ValueError
    except ValueError:
        raise ValueError('请输入 HTTPS API 地址，或 SSH 隧道对应的本机 HTTP 地址') from None
    if not re.fullmatch(r'[A-Za-z0-9_~-]{32,128}', token):
        raise ValueError('请输入有效的 API 令牌')

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    if operation not in {'upload', 'download', 'upload_pool', 'download_pool'}:
        raise ValueError('未知云端操作')
    if not isinstance(offset, int) or not 0 <= offset <= 1000000:
        raise ValueError('无效的同步偏移')
    opener = build_opener(ProxyHandler({}), NoRedirect())
    upload = operation in {'upload', 'upload_pool'}
    data = json.dumps({'items': items}, ensure_ascii=False).encode('utf-8') if upload else None
    pool_operation = operation.endswith('_pool')
    endpoint = base.rstrip('/') + ('/v1/pool' if pool_operation else '/v1/products')
    if not upload:
        endpoint += f'?limit={10 if pool_operation else 100}&offset={offset}'
    req = Request(endpoint, data=data, headers={'Authorization': 'Bearer ' + token,
                                                 'Content-Type': 'application/json'})
    try:
        with opener.open(req, timeout=12) as result:
            raw = result.read(6 * 1024 * 1024 + 1)
            if len(raw) > 6 * 1024 * 1024:
                raise ValueError('API 返回的数据超过大小限制')
            return json.loads(raw)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        raise ValueError(f'云端 API 返回 HTTP {code}') from None
    except (URLError, TimeoutError):
        raise ValueError('无法连接云端 API，请检查地址或 SSH 隧道') from None


def cloud_download_all(base, token, operation):
    items, offset = [], 0
    while offset <= 1000000:
        result = cloud_request(base, token, operation, offset=offset)
        page = result.get('items')
        total = result.get('total')
        if not isinstance(page, list) or not isinstance(total, int) or total < 0:
            raise ValueError('云端 API 返回了无效的分页数据')
        items.extend(page)
        offset += len(page)
        if not page or offset >= total:
            return items, total
    raise ValueError('云端数据超过可分页范围')


def ozon_api(client_id, api_key, path, payload):
    from urllib.request import Request, urlopen
    from urllib.error import HTTPError
    req = Request('https://api-seller.ozon.ru' + path,
                  data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                  headers={'Client-Id': str(client_id), 'Api-Key': api_key,
                           'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=25) as response:
            return json.loads(response.read(2 * 1024 * 1024))
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read(256 * 1024)).get('message', '')
        except Exception:
            detail = ''
        raise ValueError(f'Ozon {path} 返回 HTTP {exc.code}' + (f'：{str(detail)[:160]}' if detail else '')) from None
    except Exception as exc:
        raise ValueError(f'Ozon {path} 请求失败：{str(exc)[:180]}') from None


def ozon_import(client_id, api_key, items):
    if not re.fullmatch(r'\d{1,20}', str(client_id)) or not api_key:
        raise ValueError('请填写有效的 Ozon Client-Id 和 Api-Key')
    if not 1 <= len(items) <= 100:
        raise ValueError('每次 Ozon 导入须提交 1 至 100 件商品')
    request_items = []
    required = ('description_category_id', 'type_id', 'price', 'vat', 'depth', 'width', 'height', 'weight')
    for item in items:
        missing = [key for key in required if str(item.get(key, '')).strip() == '']
        if not item.get('title') or not item.get('image_url'):
            missing.append('title/image_url')
        if not isinstance(item.get('ozon_attributes'), list) or not item['ozon_attributes']:
            missing.append('ozon_attributes')
        if missing:
            raise ValueError(f"商品 {item.get('product_id', '')} 缺少 Ozon 必填信息：{', '.join(missing)}")
        try:
            price = float(str(item['price']).replace('₽', '').replace('руб.', '').strip())
            dims = {key: int(item[key]) for key in ('depth', 'width', 'height', 'weight')}
        except (ValueError, TypeError, KeyError):
            raise ValueError(f"商品 {item.get('product_id', '')} 的价格或包装尺寸/重量无效") from None
        if price <= 0 or any(n <= 0 for n in dims.values()):
            raise ValueError(f"商品 {item.get('product_id', '')} 的价格和包装尺寸/重量必须大于 0")
        row = {'offer_id': str(item.get('offer_id') or item.get('product_id') or '')[:50],
               'name': str(item['title'])[:500], 'description': str(item.get('description') or item['title']),
               'description_category_id': int(item['description_category_id']), 'new_description_category_id': 0,
               'type_id': int(item['type_id']), 'attributes': item['ozon_attributes'],
               'barcode': str(item.get('barcode') or ''), 'price': str(price),
               'old_price': str(item.get('old_price') or price), 'currency_code': str(item.get('currency_code') or 'RUB'),
               'vat': str(item['vat']), 'primary_image': item['image_url'], 'images': item.get('images') or [],
               'depth': dims['depth'], 'width': dims['width'], 'height': dims['height'],
               'dimension_unit': str(item.get('dimension_unit') or 'mm'), 'weight': dims['weight'],
               'weight_unit': str(item.get('weight_unit') or 'g')}
        request_items.append(row)
    result = ozon_api(client_id, api_key, '/v3/product/import', {'items': request_items})
    task_id = result.get('result', {}).get('task_id')
    if not task_id:
        raise ValueError('Ozon 响应未包含 task_id')
    return {'task_id': task_id}


def ozon_validate_credentials(client_id, api_key):
    if not re.fullmatch(r'\d{1,20}', str(client_id)) or not api_key:
        raise ValueError('请填写有效的 Ozon Client-Id 和 Api-Key')
    result = ozon_api(client_id, api_key, '/v4/product/info/limit', {})
    return {'valid': True, 'limits': result.get('result', {})}


def ozon_warehouses(client_id, api_key):
    warehouses, cursor = [], ''
    for _ in range(10):
        result = ozon_api(client_id, api_key, '/v2/warehouse/list',
                          {'limit': 200, **({'cursor': cursor} if cursor else {})})
        page = result.get('warehouses', [])
        warehouses.extend({'warehouse_id': int(row['warehouse_id']),
                           'name': str(row.get('name') or row['warehouse_id']),
                           'status': str(row.get('status') or ''),
                           'is_rfbs': bool(row.get('is_rfbs'))}
                          for row in page if row.get('warehouse_id'))
        cursor = result.get('cursor', '')
        if not result.get('has_next') or not cursor or not page:
            return warehouses
    raise ValueError('Ozon 仓库数量超过可分页范围')


def ozon_archive(client_id, api_key, product_ids, archive):
    ids = []
    for value in product_ids:
        try:
            product_id = int(value)
        except (TypeError, ValueError):
            continue
        if product_id > 0 and product_id not in ids:
            ids.append(product_id)
    if not ids or len(ids) > 100:
        raise ValueError('每次只能归档或恢复 1 至 100 件已有 Ozon product_id 的商品')
    path = '/v1/product/archive' if archive else '/v1/product/unarchive'
    result = ozon_api(client_id, api_key, path, {'product_id': ids})
    return {'product_ids': ids, 'archived': archive, 'success': bool(result.get('result'))}


def ozon_update_stock(client_id, api_key, items, warehouse_id, stock):
    if not isinstance(warehouse_id, int) or warehouse_id <= 0:
        raise ValueError('请选择有效的 Ozon 仓库')
    if not isinstance(stock, int) or not 0 <= stock <= 1000000:
        raise ValueError('库存数量必须在 0 至 1,000,000 之间')
    stocks = []
    for item in items:
        if not isinstance(item.get('ozon_product_id'), int):
            raise ValueError(f"商品 {item.get('product_id', '')} 尚未取得 Ozon product_id")
        row = {'product_id': item['ozon_product_id'], 'stock': stock, 'warehouse_id': warehouse_id}
        if item.get('offer_id') or item.get('product_id'):
            row['offer_id'] = str(item.get('offer_id') or item.get('product_id'))
        stocks.append(row)
    if not 1 <= len(stocks) <= 100:
        raise ValueError('每次只能更新 1 至 100 件商品的库存')
    result = ozon_api(client_id, api_key, '/v2/products/stocks', {'stocks': stocks})
    return {'items': result.get('result', []), 'warehouse_id': warehouse_id, 'stock': stock}


def ozon_messages(client_id, api_key):
    chats, cursor = [], ''
    for _ in range(5):
        params = {'limit': 50, **({'cursor': cursor} if cursor else {})}
        result = ozon_api(client_id, api_key, '/v3/chat/list', params)
        page = result.get('chats', [])
        for entry in page:
            info = entry.get('chat') or {}
            chat_id = info.get('chat_id')
            if not chat_id:
                continue
            history = ozon_api(client_id, api_key, '/v3/chat/history',
                               {'chat_id': chat_id, 'direction': 'Backward', 'limit': 30})
            messages = [{'message_id': str(row.get('message_id') or row.get('messageId') or ''),
                         'created_at': row.get('created_at', ''),
                         'data': [str(text) for text in row.get('data', []) if isinstance(text, str)],
                         'is_read': bool(row.get('is_read')),
                         'is_image': bool(row.get('is_image')),
                         'user': {'id': str((row.get('user') or {}).get('id', '')),
                                  'type': str((row.get('user') or {}).get('type', ''))}}
                        for row in history.get('messages', [])]
            chats.append({'chat_id': str(chat_id), 'status': str(info.get('chat_status') or ''),
                          'type': str(info.get('chat_type') or ''),
                          'unread_count': int(entry.get('unread_count') or 0), 'messages': messages})
        cursor = result.get('cursor', '')
        if not result.get('has_next') or not cursor or not page:
            return {'chats': chats, 'unread': int(result.get('total_unread_count') or 0)}
    return {'chats': chats, 'unread': int(result.get('total_unread_count') or 0)}

def ozon_request(client_id, api_key, items, category_id, type_id, warehouse_id):
    """Submit a deliberately small, reviewable import batch to Ozon Seller API."""
    from urllib.request import Request, urlopen
    if not re.fullmatch(r'\d{3,20}', str(client_id)) or not api_key or not items:
        raise ValueError('请填写有效 Ozon Client-Id、Api-Key，并至少选择一件商品')
    products = []
    for item in items:
        title = str(item.get('title') or '').strip()
        if not title or not item.get('image_url'):
            raise ValueError('商品必须有标题和主图：' + str(item.get('product_id', '')))
        products.append({'offer_id': str(item.get('product_id') or ''), 'name': title,
            'description': str(item.get('description') or title), 'old_price': str(item.get('price') or '0'),
            'price': str(item.get('price') or '0'), 'vat': '0.000000',
            'primary_image': item['image_url'], 'category_id': int(category_id),
            'type_id': int(type_id), 'stock': {'present': 1, 'reserved': 0},
            'warehouse_id': int(warehouse_id) if warehouse_id else 0})
    body = json.dumps({'items': products}, ensure_ascii=False).encode('utf-8')
    req = Request('https://api-seller.ozon.ru/v3/product/import', data=body,
                  headers={'Client-Id': str(client_id), 'Api-Key': api_key, 'Content-Type': 'application/json'})
    try:
        with urlopen(req, timeout=20) as response:
            return json.loads(response.read(1024 * 1024))
    except Exception as exc:
        raise ValueError('Ozon 导入请求失败：' + str(exc)[:160]) from None



class Worker:
    def __init__(self):
        self.commands = queue.Queue()
        self.cloud_commands = queue.Queue()
        self.output_lock = threading.Lock()
        self.stop = threading.Event()
        self.driver = None
        threading.Thread(target=self.process_cloud_commands, daemon=True).start()

    def emit(self, event, **data):
        with self.output_lock:
            print(json.dumps({'event': event, **data}, ensure_ascii=False), flush=True)

    def read_commands(self):
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
            except ValueError:
                continue
            if not isinstance(cmd, dict):
                continue
            action = cmd.get('action')
            if action in ('stop', 'shutdown'):
                self.stop.set()
                if action == 'shutdown':
                    self.cloud_commands.put(None)
                    break
            elif action == 'cloud':
                # Cloud traffic has its own queue so collected items can upload while
                # the browser-driving collector is busy processing subsequent pages.
                self.cloud_commands.put(cmd)
            elif action in ('start_login', 'collect', 'ozon_import', 'ozon_status',
                            'ozon_validate', 'ozon_warehouses', 'ozon_archive',
                            'ozon_stock', 'ozon_messages'):
                self.commands.put(cmd)
        self.stop.set()
        self.cloud_commands.put(None)
        self.commands.put({'action': 'shutdown'})

    def close(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    def open(self):
        from selenium.common.exceptions import WebDriverException
        Options, WebDriver = edge_components()

        if self.driver:
            try:
                self.driver.get(HOME)
                self.emit('browser_ready', message='Edge 已打开，可手动登录后开始采集')
                return
            except WebDriverException:
                self.close()
        APP_DATA.mkdir(parents=True, exist_ok=True)
        options = Options()
        if os.getenv('EDGE_BINARY'):
            options.binary_location = os.environ['EDGE_BINARY']
        options.add_argument(f'--user-data-dir={APP_DATA / "EdgeProfile"}')
        self.driver = WebDriver(options=options)
        self.driver.set_page_load_timeout(25)
        self.driver.get(HOME)
        self.emit('browser_ready', message='Edge 已打开，可手动登录后开始采集')

    def inspect_current(self, detail, expected_id=None):
        current = self.driver.current_url
        if not site_url(current):
            return {'state': 'unexpected'}
        info = self.driver.execute_script(EXTRACT, detail)
        if detail and info['state'] in ('ok', 'empty'):
            pid = product_id(current)
            if not pid or (expected_id and pid != expected_id):
                return {'state': 'not_product' if not expected_id else 'unexpected'}
            info['product_id'] = pid
        return info

    def inspect(self, url, delay, detail):
        if self.stop.is_set():
            return {'state': 'stopped'}
        from selenium.common.exceptions import TimeoutException
        try:
            self.driver.get(url)
        except TimeoutException:
            raise TimeoutError from None
        if self.stop.wait(delay):
            return {'state': 'stopped'}
        return self.inspect_current(detail, product_id(url) if detail else None)

    def search(self, keyword, delay):
        """Enter a keyword in the mobile site's own visible search control."""
        from selenium.common.exceptions import TimeoutException
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys
        import time
        try:
            self.driver.get(HOME)
        except TimeoutException:
            raise TimeoutError from None
        info = self.inspect_current(False)
        if info['state'] != 'ok':
            return info
        deadline = time.monotonic() + 8
        while True:
            fields = self.driver.find_elements(
                By.CSS_SELECTOR,
                'input[type="search"],input[placeholder*="搜索"],input[placeholder*="商品"],'
                'input:not([type]):not([placeholder]),input[type="text"]')
            if fields or time.monotonic() >= deadline or self.stop.is_set():
                break
            time.sleep(0.25)
        field = next((e for e in fields if e.is_displayed() and e.is_enabled()), None)
        if field is None:
            raise ValueError('未找到拼多多搜索框，请在 Edge 中打开移动站并确认页面已加载')
        field.clear()
        field.send_keys(keyword)
        buttons = self.driver.find_elements(
            By.XPATH, '//button[normalize-space(.)="搜索"] | //*[@role="button" and normalize-space(.)="搜索"]')
        button = next((e for e in buttons if e.is_displayed() and e.is_enabled()), None)
        if button is not None:
            button.click()
        else:
            field.send_keys(Keys.ENTER)
        if self.stop.wait(delay):
            return {'state': 'stopped'}
        return self.inspect_current(False)

    def next_page(self):
        """Click a visible pagination button while keeping all navigation on the site."""
        return bool(self.driver.execute_script(r"""
            const text = el => (el.innerText || '').replace(/\s+/g, ' ').trim();
            const visible = el => el.getClientRects().length && getComputedStyle(el).visibility === 'visible';
            const next = [...document.querySelectorAll('button,[role="button"]')]
              .filter(visible).find(el => /^(下一页|下页)$/.test(text(el)) && !el.disabled);
            if (next) next.click();
            return !!next;
        """))

    def record(self, item, current, total):
        from datetime import datetime, timezone

        pid = item['product_id']
        try:
            image = urlsplit(item['image_url'])
            if image.scheme != 'https' or not image.hostname or image.username is not None:
                item['image_url'] = ''
        except ValueError:
            item['image_url'] = ''
        item.update(product_url=f'{HOME}goods.html?goods_id={pid}',
                    captured_at=datetime.now(timezone.utc).isoformat())
        self.emit('product_collected', current=current, total=total, title=item['title'][:90], product=item)

    def collect(self, command):
        if not self.driver:
            raise RuntimeError('请先打开 Edge')
        if self.stop.is_set():
            self.finish(0, 'stopped')
            return
        if command.get('current_page') is True:
            self.emit('started')
            item = self.inspect_current(True)
            state = item.pop('state')
            if self.stop.is_set():
                return self.finish(0, 'stopped')
            if state == 'ok':
                self.record(item, 1, 1)
                return self.finish(1, 'done')
            return self.finish(0, state)

        url = str(command.get('product_url') or '').strip()
        current_list = command.get('current_list') is True
        keywords = search_terms(str(command.get('keyword') or ''))
        if current_list:
            url, keywords = '', ['']
        if url and not product_id(url):
            raise ValueError('请输入拼多多移动站 HTTPS 商品详情页链接（mobile.yangkeduo.com/goods.html?goods_id=…）；其他站点链接不受支持')
        if not url and not keywords:
            raise ValueError('请输入品类/关键词或商品链接')
        pages = max(1, min(10, int(command.get('pages', 1))))
        limit = max(1, min(100, int(command.get('max_items', 50))))
        delay = max(2, min(30, float(command.get('delay', 4))))
        targets = {product_id(url): url} if url else {}
        count = 0
        self.emit('started')
        if not url:
            for keyword in keywords:
                visited = set()
                for i in range(1, pages + 1):
                    if self.stop.is_set():
                        break
                    self.emit('page_started', page=i, pages=pages, keyword=keyword)
                    try:
                        if current_list and i == 1:
                            info = self.inspect_current(False)
                            if info['state'] == 'ok' and product_id(self.driver.current_url):
                                return self.finish(0, 'not_listing')
                        elif i == 1 and not current_list:
                            info = self.search(keyword, delay)
                        elif i > 1 and next_click:
                            if not self.next_page():
                                break
                            if self.stop.wait(delay):
                                return self.finish(count, 'stopped')
                            info = self.inspect_current(False)
                        else:
                            info = self.inspect(next_url, delay, False)
                    except TimeoutError:
                        self.emit('warning', message='列表加载超时，已跳过')
                        break
                    if info['state'] != 'ok':
                        return self.finish(count, info['state'])
                    visited.add(self.driver.current_url)
                    for link in info['links']:
                        if (pid := product_id(link)) and pid not in targets:
                            targets[pid] = link
                            if len(targets) >= limit:
                                break
                    next_click = info.get('next_click', False)
                    next_url = info.get('next', '')
                    if len(targets) >= limit or not (
                            next_click or (site_url(next_url) and not product_id(next_url))):
                        break
                    if next_url in visited:
                        break
                if self.stop.is_set() or len(targets) >= limit:
                    break
            if not targets:
                return self.finish(0, 'stopped' if self.stop.is_set() else 'no_links')
        for i, (pid, link) in enumerate(targets.items(), 1):
            if self.stop.is_set():
                break
            try:
                item = self.inspect(link, delay, True)
            except TimeoutError:
                self.emit('warning', message=f'商品 {pid} 加载超时，已跳过')
                continue
            state = item.pop('state')
            if state in ('login', 'verification', 'stopped', 'unexpected'):
                return self.finish(count, state)
            if state != 'ok':
                self.emit('warning', message=f'商品 {pid} 未识别到详情或已下架')
                continue
            count += 1
            self.record(item, i, len(targets))
        self.finish(count, 'stopped' if self.stop.is_set() else 'done' if count else 'empty')

    def finish(self, count, reason):
        self.emit('completed', count=count, reason=reason)

    def sync_cloud(self, command):
        operation = command['operation']
        base, token = command['base'].strip(), command['token'].strip()
        batch_id = command.get('batch_id')
        if operation == 'upload':
            items = command['items']
            changed = 0
            for i in range(0, len(items), 50):
                result = cloud_request(base, token, operation, items[i:i + 50])
                changed += result['changed']
            self.emit('cloud_uploaded', count=len(items), changed=changed, batch_id=batch_id)
        elif operation == 'download':
            result = cloud_request(base, token, operation)
            self.emit('cloud_downloaded', items=result['items'], total=result['total'])
        elif operation == 'sync':
            products = command.get('items', [])
            pool = command.get('pool', [])
            product_changed = 0
            for i in range(0, len(products), 50):
                result = cloud_request(base, token, 'upload', products[i:i + 50])
                product_changed += result['changed']
            pool_changed = 0
            # Pool records can include images, so keep requests comfortably below MAX_BODY.
            for i in range(0, len(pool), 8):
                result = cloud_request(base, token, 'upload_pool', pool[i:i + 8])
                pool_changed += result['changed']
            remote_products, product_total = cloud_download_all(base, token, 'download')
            remote_pool, pool_total = cloud_download_all(base, token, 'download_pool')
            from datetime import datetime, timezone
            self.emit(
                'cloud_synced',
                products=remote_products,
                pool=remote_pool,
                product_total=product_total,
                pool_total=pool_total,
                product_changed=product_changed,
                pool_changed=pool_changed,
                synced_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
            )
        else:
            raise ValueError('未知云端操作')

    def process_cloud_commands(self):
        while True:
            cmd = self.cloud_commands.get()
            if cmd is None:
                return
            try:
                self.sync_cloud(cmd)
            except Exception as exc:
                self.emit(
                    'cloud_error',
                    message=(str(exc)[:200] if isinstance(exc, ValueError)
                             else '云端响应格式无效或同步失败，可重试'),
                    operation=cmd.get('operation'),
                    batch_id=cmd.get('batch_id'),
                )

    def import_ozon(self, command):
        result = ozon_import(command['client_id'], command['api_key'], command.get('items', []))
        self.emit('ozon_submitted', count=len(command.get('items', [])),
                  task_id=result['task_id'], store_id=command.get('store_id', ''))

    def ozon_status(self, command):
        result = ozon_api(command['client_id'], command['api_key'], '/v1/product/import/info', {'task_id': int(command['task_id'])})
        self.emit('ozon_task_status', task_id=command['task_id'],
                  store_id=command.get('store_id', ''), result=result.get('result', {}))

    def ozon_command(self, cmd):
        action, client_id, api_key = cmd['action'], cmd['client_id'], cmd['api_key']
        store_id = cmd.get('store_id', '')
        if action == 'ozon_validate':
            result = ozon_validate_credentials(client_id, api_key)
            self.emit('ozon_validated', store_id=store_id, **result)
        elif action == 'ozon_warehouses':
            self.emit('ozon_warehouses', store_id=store_id,
                      warehouses=ozon_warehouses(client_id, api_key))
        elif action == 'ozon_archive':
            self.emit('ozon_archive_result', store_id=store_id,
                      **ozon_archive(client_id, api_key, cmd.get('product_ids', []), bool(cmd.get('archive'))))
        elif action == 'ozon_stock':
            self.emit('ozon_stock_result', store_id=store_id,
                      **ozon_update_stock(client_id, api_key, cmd.get('items', []),
                                          cmd.get('warehouse_id'), cmd.get('stock')))
        elif action == 'ozon_messages':
            self.emit('ozon_messages', store_id=store_id, **ozon_messages(client_id, api_key))

    def run(self):
        self.emit('ready')
        threading.Thread(target=self.read_commands, daemon=True).start()
        try:
            while (cmd := self.commands.get())['action'] != 'shutdown':
                try:
                    if cmd['action'] == 'start_login':
                        self.open()
                    elif cmd['action'] == 'ozon_import':
                        self.import_ozon(cmd)
                    elif cmd['action'] == 'ozon_status':
                        self.ozon_status(cmd)
                    elif cmd['action'] in ('ozon_validate', 'ozon_warehouses', 'ozon_archive',
                                           'ozon_stock', 'ozon_messages'):
                        self.ozon_command(cmd)
                    else:
                        self.collect(cmd)
                except Exception as exc:
                    if cmd['action'] in ('ozon_import', 'ozon_status', 'ozon_validate',
                                        'ozon_warehouses', 'ozon_archive', 'ozon_stock', 'ozon_messages'):
                        self.emit('ozon_error', message=str(exc)[:240] if isinstance(exc, ValueError) else 'Ozon 响应格式无效或请求失败，可重试')
                    else:
                        self.emit('error', message=(str(exc).split('Stacktrace:')[0].strip())[:350])
                finally:
                    self.stop.clear()
        finally:
            self.close()


if __name__ == '__main__':
    if sys.argv[1:] == ['--smoke-test-edge']:
        Options, WebDriver = edge_components()
        options = Options()
        options.add_argument('--headless=new')
        with WebDriver(options=options) as driver:
            driver.set_page_load_timeout(15)
            driver.get('data:text/html,<title>edge-smoke-ok</title>')
            if driver.title != 'edge-smoke-ok':
                raise RuntimeError('Edge smoke test could not read the local page')
        print('edge-smoke-ok')
        sys.exit(0)
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    Worker().run()
