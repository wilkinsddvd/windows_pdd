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

PIFA_HOME = 'https://pifa.pinduoduo.com/'
HOME = PIFA_HOME
APP_DATA = (Path(os.getenv('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'PddPositive'
            if os.name == 'nt' else Path.home() / 'Library/Application Support/PddPositive')


def site_url(value):
    try:
        url = urlsplit(value)
        host = url.hostname or ''
        if (url.scheme == 'https' and url.port in (None, 443) and url.username is None
                and host == 'pifa.pinduoduo.com'):
            return url
    except ValueError:
        pass
    return None


def product_id(value):
    url = site_url(value)
    if not url:
        return None
    if url.path.rstrip('/') != '/goods/detail':
        return None
    ids = parse_qs(url.query).get('gid', [])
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
const price = match(/(?:¥|￥)\s*\d+(?:\.\d{1,2})?(?:\s*[-–~～至]\s*[¥￥]?\s*\d+(?:\.\d{1,2})?)?\s*起?/, first('[class*="goodsPrice" i],[class*="goods-price" i],[class*="wholesale" i],[class*="wholesale-price" i]')) || match(/(?:批发价|参考价|价格)\s*[:：]?\s*[¥￥]\s*\d+(?:\.\d{1,2})?(?:\s*[-–~～至]\s*[¥￥]?\s*\d+(?:\.\d{1,2})?)?\s*起?/);
const image = select('[class*="gallery" i] img,[class*="carousel" i] img,[class*="goods-image" i] img').map(i=>i.currentSrc || i.src).find(Boolean) || meta('og:image');
const attributes = select('[class*="goods-attr" i] tr,[class*="goods-attr" i] [class*="item" i],[class*="goods-property" i] [class*="item" i]').map(e=>clean(e.innerText)).filter(t=>t && t.length <= 160);
return {state:'ok', title:title.slice(0,500), price:clean(price), image_url:image,
  sales:match(/(?:已售|销量[:：]?|成交)\s*[\d.,]+\s*[万千]?[+＋]?\s*(?:件|单|笔)?/),
  rating:match(/好评率\s*\d+(?:\.\d+)?%/),
  shop:first('[class*="mall-name" i],[class*="shop-name" i],[class*="mallName" i]').slice(0,120),
  shipping:match(/(?:承诺)?\d+\s*(?:小时|天)(?:内)?发货|包邮|免运费/), attributes:[...new Set(attributes)].slice(0,50)};
"""

def cloud_request(base, token, operation, items=None):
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

    opener = build_opener(ProxyHandler({}), NoRedirect())
    data = json.dumps({'items': items}, ensure_ascii=False).encode('utf-8') if operation == 'upload' else None
    endpoint = base.rstrip('/') + '/v1/products'
    if operation == 'download':
        endpoint += '?limit=100'
    req = Request(endpoint, data=data, headers={'Authorization': 'Bearer ' + token,
                                                 'Content-Type': 'application/json'})
    try:
        with opener.open(req, timeout=12) as result:
            raw = result.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError('API 返回的数据超过大小限制')
            return json.loads(raw)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        raise ValueError(f'云端 API 返回 HTTP {code}') from None
    except (URLError, TimeoutError):
        raise ValueError('无法连接云端 API，请检查地址或 SSH 隧道') from None



class Worker:
    def __init__(self):
        self.commands = queue.Queue()
        self.stop = threading.Event()
        self.driver = None

    def emit(self, event, **data):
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
                    break
            elif action in ('start_login', 'collect', 'cloud'):
                self.commands.put(cmd)
        self.stop.set()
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
        """Enter a keyword in the wholesale site's own visible search control."""
        from selenium.common.exceptions import TimeoutException
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys
        import time
        try:
            self.driver.get(PIFA_HOME)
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
            raise ValueError('未找到拼多多批发搜索框，请在 Edge 中打开批发站并确认页面已加载')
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
        item.update(product_url=f'{PIFA_HOME}goods/detail/?gid={pid}',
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
            raise ValueError('请输入拼多多批发 HTTPS 商品详情页链接（pifa.pinduoduo.com/goods/detail/?gid=…）；其他站点链接不受支持')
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
        if operation == 'upload':
            items = command['items']
            changed = 0
            for i in range(0, len(items), 50):
                result = cloud_request(base, token, operation, items[i:i + 50])
                changed += result['changed']
            self.emit('cloud_uploaded', count=len(items), changed=changed)
        elif operation == 'download':
            result = cloud_request(base, token, operation)
            self.emit('cloud_downloaded', items=result['items'], total=result['total'])
        else:
            raise ValueError('未知云端操作')

    def run(self):
        self.emit('ready')
        threading.Thread(target=self.read_commands, daemon=True).start()
        try:
            while (cmd := self.commands.get())['action'] != 'shutdown':
                try:
                    if cmd['action'] == 'start_login':
                        self.open()
                    elif cmd['action'] == 'cloud':
                        self.sync_cloud(cmd)
                    else:
                        self.collect(cmd)
                except Exception as exc:
                    if cmd['action'] == 'cloud':
                        self.emit('cloud_error', message=str(exc)[:200] if isinstance(exc, ValueError) else '云端响应格式无效或同步失败，可重试')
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
