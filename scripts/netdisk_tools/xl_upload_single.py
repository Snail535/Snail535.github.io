# -*- coding: utf-8 -*-
"""上传单个txt到迅雷：清理PENDING + create(parent_id) + OSS PUT(重试) + 验证COMPLETE。
每次独立进程调用，避免CDP长连接卡死。
用法: python xl_upload_single.py <folder路径> <本地文件绝对路径>
"""
import sys, json, hmac, hashlib, base64, urllib.request, urllib.error, datetime, time, os
sys.path.insert(0, r'D:/WorkBuddyTmp')
from cdp9445 import Tab
from xl_api_dynamic import API

TREE = json.load(open(r'D:/WorkBuddyTmp/xl_tree_live_1220.json', encoding='utf-8'))
OP = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def oss_put(p, data):
    ak=p['access_key_id']; sk=p['access_key_secret']; token=p['security_token']
    bucket=p['bucket']; endpoint=p['endpoint']; key=p['key']
    md5=base64.b64encode(hashlib.md5(data).digest()).decode()
    ctype='application/octet-stream'
    date=datetime.datetime.now(datetime.timezone.utc).strftime('%a, %d %b %Y %H:%M:%S GMT')
    canon='PUT\n%s\n%s\n%s\nx-oss-security-token:%s\n/%s/%s'%(md5,ctype,date,token,bucket,key)
    sig=base64.b64encode(hmac.new(sk.encode(),canon.encode(),hashlib.sha1).digest()).decode()
    hdr={'Authorization':'OSS %s:%s'%(ak,sig),'Content-MD5':md5,'Content-Type':ctype,
         'Date':date,'x-oss-security-token':token}
    hosts=['%s.%s'%(bucket,endpoint), endpoint]
    last=''
    for host in hosts:
        for attempt in range(4):
            try:
                req=urllib.request.Request('https://%s/%s'%(host,key),data=data,headers=hdr,method='PUT')
                r=OP.open(req,timeout=20)
                return r.status,''
            except urllib.error.HTTPError as e:
                return e.code,e.read().decode()[:300]
            except Exception as e:
                last=str(e)[:150]; time.sleep(1+attempt)
    return 0,last

def main():
    folder = sys.argv[1]
    local = sys.argv[2]
    name = local.replace('\\','/').split('/')[-1]
    fid = TREE['dirs'][folder]
    data = open(local,'rb').read()

    t = Tab('pan.xunlei.com/')
    # 先reload恢复CDP会话(页面长运行会拥塞)，等ready
    t.send('Page.reload', {'ignoreCache': False})
    for _ in range(25):
        time.sleep(1)
        try:
            if t.ev('document.readyState') == 'complete':
                break
        except Exception:
            pass
    api = API(t); api.ready = lambda: True

    base='https://api-pan.xunlei.com/drive/v1/files?parent_id=%s&usage=DISPLAY&_size=200'%fid
    raw=api.request('GET',base)
    obj=json.loads(raw['body']) if raw['status']==200 else {'files':[]}
    # 已完成则跳过
    hit=next((f for f in obj.get('files',[]) if f.get('name')==name),None)
    if hit and hit.get('phase')=='PHASE_TYPE_COMPLETE':
        print('ALREADY_COMPLETE',name,flush=True); return 0
    # 清理同名PENDING
    for f in obj.get('files',[]):
        if f.get('name')==name and f.get('phase')=='PHASE_TYPE_PENDING':
            api.delete(f['id']); print('CLEANED_PENDING',name,flush=True)
    # 清理本目录所有PENDING(避免占槽)
    for f in obj.get('files',[]):
        if f.get('phase')=='PHASE_TYPE_PENDING':
            api.delete(f['id']); print('CLEANED_PENDING',f['name'],flush=True)

    body={'kind':'drive#file','parent_id':fid,'name':name,'size':len(data),'space':'',
          'upload_type':'UPLOAD_TYPE_RESUMABLE',
          'resumable':{'supported_providers':['PROVIDER_ALIYUN','PROVIDER_TENGXUNYUN','PROVIDER_HUAWEIYUN','PROVIDER_HUOSHANYUN']}}
    d=api.request('POST','https://api-pan.xunlei.com/drive/v1/files',body)
    if d['status']!=200:
        print('CREATE_FAIL',name,d['status'],d['body'][:140],flush=True); return 2
    p=json.loads(d['body'])['resumable']['params']
    st,err=oss_put(p,data)
    if st!=200:
        print('PUT_FAIL',name,st,err,flush=True); return 3
    for _ in range(10):
        time.sleep(1)
        raw=api.request('GET',base)
        try:o2=json.loads(raw['body'])
        except:continue
        h2=next((f for f in o2.get('files',[]) if f.get('name')==name and f.get('phase')=='PHASE_TYPE_COMPLETE'),None)
        if h2:
            print('OK',folder,name,h2.get('size'),flush=True); return 0
    print('VERIFY_FAIL',name,flush=True); return 4

if __name__=='__main__':
    sys.exit(main())
