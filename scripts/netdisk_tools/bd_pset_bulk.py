# -*- coding: utf-8 -*-
"""用UI同款 /share/pset 接口批量补完百度永久分享。
- pwd 由 fs_id 派生（与已建1405条方案一致）
- 断点续跑：bd_shares_1220.json
- 限速：每条0.4s，每50条停20s，31034退避
"""
import sys, json, os, time
sys.path.insert(0, r'D:/WorkBuddyTmp')
from cdp9446 import Tab

MAP = r'D:/WorkBuddyTmp/key_to_jpg_map_1220.json'
OUT = r'D:/WorkBuddyTmp/bd_shares_1220.json'
HARD = r'D:/WorkBuddyTmp/bd_hardfail_1220.json'
LIMIT = int(os.environ.get('BD_LIMIT', '0'))
DELAY = float(os.environ.get('BD_DELAY', '0.4'))
BATCH = int(os.environ.get('BD_BATCH', '50'))
PAUSE = float(os.environ.get('BD_PAUSE', '20'))

m = json.load(open(MAP, encoding='utf-8'))
todo = [(k, v['bd_fs_id']) for k, v in m.items() if v.get('bd_fs_id')]
done = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
done_fids = set(v['fs_id'] for v in done.values() if v.get('fs_id'))
hard = json.load(open(HARD, encoding='utf-8')) if os.path.exists(HARD) else {}
hard_fids = set(hard.keys())
pending = [(k, fid) for k, fid in todo if fid not in done_fids and fid not in hard_fids]
if LIMIT:
    pending = pending[:LIMIT]
print('TODO', len(todo), 'DONE', len(done), 'HARD', len(hard), 'PENDING', len(pending), flush=True)

def pwd_from_fid(fid):
    n = int(fid) % (36 ** 4); chars = '0123456789abcdefghijklmnopqrstuvwxyz'; s = ''
    for _ in range(4):
        s = chars[n % 36] + s; n //= 36
    return s

t = Tab('pan.baidu.com/', timeout=25)

EXPR = r'''(async function(){
 var r0=await fetch('/api/gettemplatevariable?clienttype=0&app_id=250528&web=1&fields=["bdstoken"]',{credentials:'include'});
 var j0=await r0.json(); var bdstoken=(j0.result&&j0.result.bdstoken)||'';
 var body=__BODY__;
 var ctl=new AbortController(); var to=setTimeout(function(){ctl.abort();},10000);
 try{
   var r=await fetch('/share/pset?channel=chunlei&bdstoken='+bdstoken+'&clienttype=0&app_id=250528&web=1&dp-logid='+Date.now(),
     {method:'POST',credentials:'include',headers:{'Content-Type':'application/x-www-form-urlencoded'},
      body:body,signal:ctl.signal});
   var tx=await r.text();
   return JSON.stringify({http:r.status,txt:tx.slice(0,2500)});
 }catch(e){ return JSON.stringify({http:0,txt:String(e).slice(0,120)}); }
 finally{ clearTimeout(to); }
})()'''

ok = 0; fail = []
for i, (k, fid) in enumerate(pending):
    pwd = pwd_from_fid(fid)
    body = ('is_knowledge=0&public=0&period=0&pwd=' + pwd + '&eflag_disable=true&auto_transfer=0'
            '&linkOrQrcode=link&channel_list=%5B%5D&schannel=4&fid_list=%5B' + str(fid) + '%5D')
    try:
        r = json.loads(t.ev(EXPR.replace('__BODY__', json.dumps(body))))
    except Exception as e:
        fail.append((k, 'exc', str(e)[:100])); time.sleep(3); continue
    http, txt = r['http'], r['txt']
    try:
        j = json.loads(txt)
    except Exception:
        j = {'errno': None}
    if j.get('errno') == 0 and j.get('link'):
        done[k] = {'fs_id': str(fid), 'pwd': pwd, 'url': j['link'], 'shareid': j.get('shareid', '')}
        ok += 1
    elif j.get('errno') == 31034:
        fail.append((k, '31034', ''))
        print('  RATE_LIMIT hit, pause 60s', flush=True)
        time.sleep(60)
    else:
        fail.append((k, 'errno%s' % j.get('errno'), (j.get('show_msg') or txt)[:80]))
    time.sleep(DELAY)

    if (i + 1) % BATCH == 0:
        json.dump(done, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('PROGRESS', i + 1, '/', len(pending), 'ok', ok, 'fail', len(fail), flush=True)
        time.sleep(PAUSE)

json.dump(done, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
if fail:
    hd = {}
    for k, e, msg in fail:
        if k not in done:
            fid = dict(todo).get(k, '')
            hd[k] = {'fs_id': fid, 'errno': e, 'msg': msg}
    json.dump(hard, open(HARD, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('=== SUMMARY ok', ok, 'fail', len(fail), 'total_done', len(done), '===', flush=True)
for f in fail[:20]:
    print('FAIL', f, flush=True)
