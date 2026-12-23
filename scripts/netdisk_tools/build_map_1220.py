# -*- coding: utf-8 -*-
"""建立 博客key -> netdisk_file(jpg名) -> 百度fs_id / 迅雷file_id 的映射。"""
import json, os, re

ROOT = r'E:/BlogWork/myblog'
CONTENT = os.path.join(ROOT, 'content', 'magazines')

# 1. md -> netdisk_file
mdmap = {}
for dp, dn, fns in os.walk(CONTENT):
    for fn in fns:
        if fn == '_index.md' or not fn.endswith('.md'):
            continue
        p = os.path.join(dp, fn)
        txt = open(p, encoding='utf-8').read()
        m = re.search(r'^netdisk_file:\s*"?([^"\n]+?)"?\s*$', txt, re.M)
        key = os.path.relpath(p, CONTENT).replace(os.sep, '/')[:-3]
        if m:
            mdmap[key] = m.group(1).strip()
print('md keys with netdisk_file', len(mdmap))

# 2. 网盘 jpg basename -> [(fullpath, id)]
b = json.load(open(r'D:/WorkBuddyTmp/baidu_tree_1220.json', encoding='utf-8'))
x = json.load(open(r'D:/WorkBuddyTmp/xl_tree_live_1220.json', encoding='utf-8'))

def index_jpg(tree, idkey):
    idx = {}
    for path, v in tree['files'].items():
        if path.lower().endswith('.jpg'):
            idx.setdefault(os.path.basename(path), []).append((path, v.get(idkey)))
    return idx

bidx = index_jpg(b, 'fs_id')
xidx = index_jpg(x, 'id')
print('baidu jpg names', len(bidx), 'xunlei jpg names', len(xidx))

# 3. 匹配核对
hit_b = hit_x = 0
miss_b, miss_x, amb = [], [], []
out = {}
for key, fn in mdmap.items():
    bs = bidx.get(fn, [])
    xs = xidx.get(fn, [])
    if bs:
        hit_b += 1
        if len(bs) > 1: amb.append((key, fn, 'baidu', len(bs)))
    else:
        miss_b.append((key, fn))
    if xs: hit_x += 1
    else: miss_x.append((key, fn))
    out[key] = {
        'netdisk_file': fn,
        'bd_fs_id': bs[0][1] if bs else None,
        'bd_path': bs[0][0] if bs else None,
        'xl_file_id': xs[0][1] if xs else None,
        'xl_path': xs[0][0] if xs else None,
    }

print('HIT baidu', hit_b, 'miss', len(miss_b))
print('HIT xunlei', hit_x, 'miss', len(miss_x))
print('AMBIG', len(amb))
print('=== baidu miss (first 25) ===')
for k, f in miss_b[:25]: print('  ', k, '->', f)
print('=== xunlei miss (first 25) ===')
for k, f in miss_x[:25]: print('  ', k, '->', f)
print('=== ambig (first 10) ===')
for a in amb[:10]: print('  ', a)

json.dump(out, open(r'D:/WorkBuddyTmp/key_to_jpg_map_1220.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('SAVED key_to_jpg_map_1220.json', len(out))
