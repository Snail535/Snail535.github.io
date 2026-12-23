# -*- coding: utf-8 -*-
"""Dynamic Xunlei API helper: builds auth/captcha headers from page localStorage."""
import sys, json, time, urllib.parse
sys.path.insert(0, r'D:/WorkBuddyTmp')
from cdp9445 import Tab

CLIENT = 'Xqp0kJBXWhwaTpB6'
CRED = 'credentials_' + CLIENT
CAPTCHA = 'captcha_' + CLIENT
FILTER = '%7B%22phase%22%3A%7B%22eq%22%3A%22PHASE_TYPE_COMPLETE%22%7D%2C%22trashed%22%3A%7B%22eq%22%3Afalse%7D%7D'


class API:
    def __init__(self, tab):
        self.t = tab

    def _headers_js(self):
        return '''(function(){
          var c=JSON.parse(localStorage.getItem(%s)||'{}');
          var p=JSON.parse(localStorage.getItem(%s)||'{}');
          var h={'Authorization':(c.token_type||'Bearer')+' '+(c.access_token||''),
                 'x-captcha-token':p.token||'',
                 'content-type':'application/json',
                 'x-client-id':%s,
                 'x-device-id':localStorage.getItem('deviceid')||''};
          return h;
        })()''' % (json.dumps(CRED), json.dumps(CAPTCHA), json.dumps(CLIENT))

    def ready(self):
        js = '''(()=>{var c=JSON.parse(localStorage.getItem(%s)||'{}');var p=JSON.parse(localStorage.getItem(%s)||'{}');
          return JSON.stringify({exp:Date.parse(c.expires_at||'')||0,cexp:Date.parse(p.expires_at||'')||0,now:Date.now()});})()''' % (json.dumps(CRED), json.dumps(CAPTCHA))
        d = json.loads(self.t.ev(js))
        return d['exp'] > d['now'] + 60000 and d['cexp'] > d['now'] + 30000

    def refresh(self):
        self.t.send('Page.reload', {'ignoreCache': False})
        for _ in range(20):
            time.sleep(1)
            try:
                if self.ready():
                    return True
            except Exception:
                pass
        return False

    def _init_js(self, method, body=None):
        s = '{method:%s,credentials:"include",headers:%s' % (
            json.dumps(method), self._headers_js())
        if body is not None:
            s += ',body:JSON.stringify(%s)' % json.dumps(body)
        return s + '}'

    def _fetch_js(self, method, url, body=None):
        return '''(async()=>{var init=%s;
          var r=await fetch(%s,init);var t=await r.text();
          return JSON.stringify({status:r.status,body:t});})()''' % (
              self._init_js(method, body), json.dumps(url))

    def request(self, method, url, body=None):
        if not self.ready():
            self.refresh()
        raw = self.t.ev(self._fetch_js(method, url, body))
        d = raw if isinstance(raw, dict) else json.loads(raw)
        if not isinstance(d, dict) or 'status' not in d:
            return {'status': 0, 'body': str(raw)[:800]}
        if d['status'] in (401, 403):
            self.refresh()
            raw = self.t.ev(self._fetch_js(method, url, body))
            d = raw if isinstance(raw, dict) else json.loads(raw)
        return d

    def list(self, parent_id):
        base = ('https://api-pan.xunlei.com/drive/v1/files?parent_id=' + parent_id +
                '&usage=DISPLAY&filters=' + FILTER)
        files = []
        token = ''
        pages = 0
        for _ in range(100):
            url = base + ('&page_token=' + urllib.parse.quote(token) if token else '')
            d = self.request('GET', url)
            if d['status'] != 200:
                return d
            try:
                obj = json.loads(d['body'])
            except Exception:
                d['files'] = files
                return d
            files.extend(obj.get('files', []))
            pages += 1
            token = obj.get('next_page_token') or ''
            if not token:
                break
        d['files'] = files
        d['pages'] = pages
        return d

    def create_folder(self, parent_id, name):
        d = self.request('POST', 'https://api-pan.xunlei.com/drive/v1/files',
                         {'parent_id': parent_id, 'name': name, 'kind': 'drive#folder', 'space': ''})
        if d['status'] == 200:
            try:
                obj = json.loads(d['body'])
                d['file'] = obj.get('file', obj)
            except Exception:
                d['file'] = None
        return d

    def delete(self, file_id):
        return self.request('DELETE', 'https://api-pan.xunlei.com/drive/v1/files/' + file_id)


if __name__ == '__main__':
    t = Tab('pan.xunlei.com/')
    api = API(t)
    print('ready', api.ready())
    d = api.list('VNT4CgJ7O_0sAFtlpFZLIR0ZA1')
    print('status', d['status'], [(f['name'], f['id']) for f in d.get('files', [])])
