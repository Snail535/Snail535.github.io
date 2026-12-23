# -*- coding: utf-8 -*-
"""Minimal CDP wrapper for the Xunlei Edge session on port 9445."""
import json
import urllib.request
import urllib.parse
import sys

sys.path.append(r'C:/Users/WanQian/WorkBuddy/2026-10-16-19-27-30/_pylibs')
import websocket

OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ENDPOINT = 'http://127.0.0.1:9445'


def tabs():
    return json.load(OP.open(ENDPOINT + '/json'))


def open_tab(url, wait=3):
    import time
    req = urllib.request.Request(
        ENDPOINT + '/json/new?' + urllib.parse.quote(url, safe=''), method='PUT')
    tid = json.loads(OP.open(req).read())['id']
    if wait:
        time.sleep(wait)
    return tid


class Tab:
    def __init__(self, url_part, timeout=600):
        matched = [x for x in tabs()
                   if x.get('type') == 'page' and url_part in x.get('url', '')]
        if not matched:
            raise IndexError('no tab matching %r; tabs=%s' %
                             (url_part, [x.get('url', '')[:80] for x in tabs()
                                         if x.get('type') == 'page']))
        t = matched[0]
        self.ws_url = t['webSocketDebuggerUrl']
        self.timeout = timeout
        self.ws = websocket.create_connection(
            self.ws_url, timeout=timeout, suppress_origin=True)
        self.i = 0
        self.url = t['url']
        self.tid = t['id']

    def _connect(self):
        self.ws = websocket.create_connection(
            self.ws_url, timeout=self.timeout, suppress_origin=True)

    def send(self, method, params=None):
        for attempt in range(2):
            self.i += 1
            msg_id = self.i
            try:
                self.ws.send(json.dumps({'id': msg_id, 'method': method,
                                         'params': params or {}}))
                while True:
                    m = json.loads(self.ws.recv())
                    if m.get('id') == msg_id:
                        if 'error' in m:
                            raise RuntimeError(m['error'])
                        return m.get('result')
            except websocket.WebSocketTimeoutException:
                if attempt == 0:
                    try:
                        self.ws.close()
                    except Exception:
                        pass
                    self._connect()
                    continue
                raise

    def ev(self, expr, await_promise=True):
        r = self.send('Runtime.evaluate', {
            'expression': expr,
            'returnByValue': True,
            'awaitPromise': await_promise,
        })
        res = (r or {}).get('result', {})
        if res.get('subtype') == 'error':
            raise RuntimeError((res.get('description') or '')[:500])
        return res.get('value')

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass
