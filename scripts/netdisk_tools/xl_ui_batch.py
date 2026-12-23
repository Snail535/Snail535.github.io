# -*- coding: utf-8 -*-
"""迅雷UI批量建链驱动: 逐文件调用xl_ui_final.py,失败重试,断点保存
用法: python xl_ui_batch.py
"""
import sys, json, time, subprocess, re

HERE = r'D:/WorkBuddyTmp'
MAP = HERE + r'/key_to_jpg_map_1220.json'
OUT = HERE + r'/xl_shares_1220.json'

m = json.load(open(MAP, encoding='utf-8'))

def load_done():
    return json.load(open(OUT, encoding='utf-8'))

print('BATCH START', flush=True)
fails = {}
n_ok = 0

while True:
    done = load_done()
    pending = [(k, v['netdisk_file'], v['xl_file_id'])
               for k, v in m.items() if k not in done and v.get('xl_file_id')]
    if not pending:
        print('=== ALL DONE ===', total=len(done), flush=True)
        break
    k, kw, fid = pending[0]
    if fails.get(k, 0) >= 3:
        print('GIVEUP', k, '(3次失败,转入hard清单)', flush=True)
        hardp = HERE + '/xl_hard_1220.json'
        try:
            hard = json.load(open(hardp, encoding='utf-8'))
        except Exception:
            hard = {}
        hard[k] = {'kw': kw, 'fid': fid}
        json.dump(hard, open(hardp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        del m[k]  # 从map剔除,避免死循环
        continue

    try:
        r = subprocess.run(['python', '-u', HERE + '/xl_ui_final.py', kw, fid],
                           capture_output=True, text=True, timeout=160, encoding='utf-8')
        out = (r.stdout or '') + (r.stderr or '')
    except subprocess.TimeoutExpired:
        out = 'TIMEOUT'
        r = None

    mm = re.search(r'RESULT (\{.*\})', out)
    if mm:
        info = json.loads(mm.group(1))
        if info.get('url') and info.get('pwd'):
            done = load_done()
            done[k] = {'url': info['url'], 'pwd': info['pwd'],
                       'share_id': info['url'].rsplit('/', 1)[-1], 'text': ''}
            json.dump(done, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            n_ok += 1
            fails.pop(k, None)
            print('OK', k, info['url'], info['pwd'], '| total', len(done), '| ok', n_ok, flush=True)
        else:
            fails[k] = fails.get(k, 0) + 1
            print('FAIL(no-pwd)', k, out[-200:], flush=True)
    else:
        fails[k] = fails.get(k, 0) + 1
        print('FAIL', k, 'tries', fails[k], '|', out[-160:].replace('\n', ' '), flush=True)
        # 失败后reload页面恢复
        try:
            subprocess.run(['python', '-u', '-c',
                            'import sys,time;sys.path.insert(0,r"D:/WorkBuddyTmp");'
                            'from cdp9445 import Tab;'
                            't=Tab("pan.xunlei.com/",timeout=15);'
                            't.send("Page.reload",{"ignoreCache":False});'
                            'time.sleep(8)'], timeout=30)
        except Exception:
            pass
        time.sleep(5)
        continue  # 立即重试同一个,不sleep

    time.sleep(0.5)  # 连续创建(按用户要求,不加间隔)

print('=== SUMMARY ok', n_ok, '===', flush=True)
