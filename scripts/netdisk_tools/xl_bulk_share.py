# -*- coding: utf-8 -*-
"""用UI验证过的请求体，为3328期批量创建迅雷永久分享链接。
- 读 key_to_jpg_map_1220.json 的 xl_file_id
- POST /drive/v1/share body 与网页版'创建链接'完全一致
- 断点续跑：结果写 xl_shares_1220.json
- 限速：批内延时 + 批间等待；遇错退避
"""
import sys, json, os, time
sys.path.insert(0, r'D:/WorkBuddyTmp')
from cdp9445 import Tab
from xl_api_dynamic import API

MAP = r'D:/WorkBuddyTmp/key_to_jpg_map_1220.json'
OUT = r'D:/WorkBuddyTmp/xl_shares_1220.json'
LIMIT = int(os.environ.get('XL_LIMIT', '0'))       # 0=全部
DELAY = float(os.environ.get('XL_DELAY', '0.35'))  # 每条之间延时秒
BATCH_PAUSE = float(os.environ.get('XL_BATCH_PAUSE', '20'))  # 每批后暂停
BATCH_SIZE = int(os.environ.get('XL_BATCH_SIZE', '50'))

SHARE_BODY = {
    "share_to": "copy",
    "params": {"subscribe_push": "false", "WithPassCodeInLink": "true", "share_file_order": "MODIFY_TIME_DESC"},
    "title": "云盘资源分享",
    "restore_limit": "-1",
    "expiration_days": "-1",
}

m = json.load(open(MAP, encoding='utf-8'))
todo = [(k, v['xl_file_id']) for k, v in m.items() if v.get('xl_file_id')]
print('TODO', len(todo), flush=True)

done = json.load(open(OUT, encoding='utf-8')) if os.path.exists(OUT) else {}
pending = [(k, fid) for k, fid in todo if k not in done]
if LIMIT:
    pending = pending[:LIMIT]
print('ALREADY', len(done), 'PENDING', len(pending), flush=True)

t = Tab('pan.xunlei.com/', timeout=25)
api = API(t); api.ready = lambda: True

ok = 0; fail = []
for i, (k, fid) in enumerate(pending):
    body = dict(SHARE_BODY); body['file_ids'] = [fid]
    try:
        r = api.request('POST', 'https://api-pan.xunlei.com/drive/v1/share', body)
        if r['status'] == 200:
            j = json.loads(r['body'])
            url = j.get('share_url', '')
            pwd = j.get('pass_code', '')
            if url:
                done[k] = {'url': url, 'pwd': pwd, 'share_id': j.get('share_id', ''),
                           'text': j.get('share_text', '')}
                ok += 1
            else:
                fail.append((k, 'no-url', r['body'][:120]))
        else:
            fail.append((k, 'http'+str(r['status']), r['body'][:120]) )
            # 频率错误退避
            if 'limit' in r['body'].lower() or '频繁' in r['body']:
                print('  rate-limit, pause 30s', flush=True)
                time.sleep(30)
    except Exception as e:
        fail.append((k, 'exc', str(e)[:120]))
        time.sleep(2)

    if (i + 1) % BATCH_SIZE == 0:
        json.dump(done, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('PROGRESS', i+1, '/', len(pending), 'ok', ok, 'fail', len(fail), flush=True)
        time.sleep(BATCH_PAUSE)

json.dump(done, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('=== SUMMARY ok', ok, 'fail', len(fail), 'total_done', len(done), '===', flush=True)
for f in fail[:30]:
    print('FAIL', f, flush=True)
