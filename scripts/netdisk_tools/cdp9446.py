# -*- coding: utf-8 -*-
"""Minimal CDP wrapper for Baidu pan Edge session on port 9446."""
import json, urllib.request, urllib.parse, sys, time
sys.path.append(r'C:/Users/WanQian/WorkBuddy/2026-10-16-19-27-30/_pylibs')
import websocket
OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ENDPOINT = 'http://127.0.0.1:9446'

def tabs():
    return json.load(OP.open(ENDPOINT + '/json'))

class Tab:
    def __init__(self, url_part, timeout=600):
        matched = [x for x in tabs() if x.get('type')=='page' and url_part in x.get('url','')]
        if not matched:
            raise IndexError('no tab %r' % url_part)
        t = matched[0]
        self.ws = websocket.create_connection(t['webSocketDebuggerUrl'], timeout=timeout, suppress_origin=True)
        self.i = 0; self.url = t['url']
    def send(self, method, params=None):
        self.i += 1; mid = self.i
        self.ws.send(json.dumps({'id':mid,'method':method,'params':params or {}}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get('id')==mid:
                if 'error' in m: raise RuntimeError(m['error'])
                return m.get('result')
    def ev(self, expr):
        r = self.send('Runtime.evaluate', {'expression':expr,'returnByValue':True,'awaitPromise':True})
        res = (r or {}).get('result', {})
        if res.get('subtype')=='error': raise RuntimeError((res.get('description') or '')[:500])
        return res.get('value')
