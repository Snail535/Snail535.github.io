# -*- coding: utf-8 -*-
"""把百度+迅雷分享结果合并进博客 KV 源文件并生成 bulk 增量。
- bd_shares_1220.json (3328) -> rec['baidu']={url,pwd}
- xl_shares_1220.json (3072) -> rec['xunlei']={url,pwd}
- --apply 才写文件；默认 dry-run
"""
import json, os, sys

ROOT = r'D:/BlogWork/myblog/scripts'
BD = r'D:/WorkBuddyTmp/bd_shares_1220.json'
XL = r'D:/WorkBuddyTmp/xl_shares_1220.json'
KV = os.path.join(ROOT, '.links_kv.json')
BULK = os.path.join(ROOT, '.links_bulk_bx_1221.json')
APPLY = '--apply' in sys.argv

bd = {k.replace('/', '-'): v for k, v in json.load(open(BD, encoding='utf-8')).items()}
xl = {k.replace('/', '-'): v for k, v in json.load(open(XL, encoding='utf-8')).items()}
kv = json.load(open(KV, encoding='utf-8'))
print('bd', len(bd), 'xl', len(xl), 'kv', len(kv), flush=True)

changed_bd = changed_xl = missing_bd = missing_xl = 0
changed_keys = set()

for key, info in bd.items():
    rec = kv.get(key)
    if not isinstance(rec, dict):
        missing_bd += 1; continue
    b = {'url': info['url'], 'pwd': info.get('pwd', '')}
    if rec.get('baidu') != b:
        rec['baidu'] = b; changed_bd += 1; changed_keys.add(key)

for key, info in xl.items():
    rec = kv.get(key)
    if not isinstance(rec, dict):
        missing_xl += 1; continue
    x = {'url': info['url'], 'pwd': info.get('pwd', '')}
    if rec.get('xunlei') != x:
        rec['xunlei'] = x; changed_xl += 1; changed_keys.add(key)

bulk = [{'key': 'i:' + k,
         'value': json.dumps(kv[k], ensure_ascii=False, separators=(',', ':'))}
        for k in sorted(changed_keys)]
print('changed_bd', changed_bd, 'changed_xl', changed_xl,
      'missing_bd', missing_bd, 'missing_xl', missing_xl,
      'bulk_keys', len(bulk), 'apply', APPLY, flush=True)

# 抽样核对
for k in ['the-week-junior-2026-12-05-uk', 'lingerie-plus/2026-10']:
    if k in kv:
        print('sample', k, json.dumps(kv[k], ensure_ascii=False)[:260], flush=True)

if APPLY:
    json.dump(kv, open(KV, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    json.dump(bulk, open(BULK, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('WRITTEN', KV, BULK, flush=True)
