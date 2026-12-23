# -*- coding: utf-8 -*-
"""迅雷UI建链最终版: hook网络响应拿share_url+pass_code,不依赖剪贴板
用法: python xl_ui_final.py <jpg文件名> <xl_file_id>
"""
import sys, json, time, re
sys.path.insert(0, r'D:/WorkBuddyTmp')
from cdp9445 import Tab

KW, FID = sys.argv[1], sys.argv[2]

HOOK_JS = '''(function(){
  window.__shares=[];
  var ox=XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open=function(m,u){this.__m=m;this.__u=String(u);return ox.apply(this,arguments);};
  var os=XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.send=function(body){
    var self=this;
    this.addEventListener('load',function(){
      try{
        if(self.__u&&self.__u.indexOf('/drive/v1/share')>=0&&self.__m==='POST'){
          window.__shares.push({u:self.__u.slice(0,150),body:String(body).slice(0,200),t:self.responseText.slice(0,1500)});
        }
      }catch(e){}
    });
    return os.apply(this,arguments);
  };
  var of=window.fetch;
  window.fetch=function(){
    var u=String(arguments[0]);var body=arguments[1]&&arguments[1].body;
    return of.apply(window,arguments).then(function(r){
      try{
        if(u.indexOf('/drive/v1/share')>=0){
          var cl=r.clone();
          cl.text().then(function(tx){window.__shares.push({u:u.slice(0,150),body:String(body).slice(0,200),t:tx.slice(0,1500)});});
        }
      }catch(e){}
      return r;
    });
  };
  return 1;})()'''

def stable(t, timeout=40):
    for _ in range(timeout):
        time.sleep(1)
        try:
            b = t.ev('(document.body.innerText||"")')
            if b and '正在加载' not in b and len(b) > 150:
                return b
        except Exception:
            pass
    return t.ev('(document.body.innerText||"")')

t = Tab('pan.xunlei.com/', timeout=20)

# 0. 回根目录
t.send('Page.navigate', {'url': 'https://pan.xunlei.com/'})
for _ in range(30):
    time.sleep(1)
    try:
        b = t.ev('(document.body.innerText||"")')
        if '新叶素材' in b and '正在加载' not in b:
            break
    except Exception:
        pass
else:
    print('F root-load'); sys.exit(1)
time.sleep(1)

# 装hook(在导航后的页面上下文)
t.ev(HOOK_JS)

# 1. 搜索(重试)
search_ok = False
for attempt in range(4):
    t.ev('''(function(){var ins=document.querySelectorAll('input');
     for(var i=0;i<ins.length;i++){if(ins[i].getAttribute('placeholder')==='搜索我的文件'){
       var set=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
       set.call(ins[i],%s);
       ins[i].dispatchEvent(new Event('input',{bubbles:true}));
       return 1;}}})()''' % json.dumps(KW))
    time.sleep(1)
    t.ev('''(function(){var ins=document.querySelectorAll('input');
     for(var i=0;i<ins.length;i++){if(ins[i].getAttribute('placeholder')==='搜索我的文件'){
       ins[i].dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',keyCode:13,bubbles:true}));
       ins[i].dispatchEvent(new KeyboardEvent('keyup',{key:'Enter',keyCode:13,bubbles:true}));
       return 1;}}})()''')
    b = stable(t, 25)
    if KW in b:
        search_ok = True
        break
if not search_ok:
    print('F search'); sys.exit(2)
time.sleep(2)

# 2. 勾选(先读状态再点,防抖动)
for i in range(5):
    st = t.ev('''(function(){
      var li=document.querySelector('li[data-file-id="%s"]');
      if(!li)return 'no-li';
      var cb=li.querySelector('input[type=checkbox]');
      if(!cb)return 'no-cb';
      return cb.checked?'checked':'unchecked';
    })()''' % FID)
    if st == 'checked':
        break
    if st == 'unchecked':
        t.ev('''(function(){var li=document.querySelector('li[data-file-id="%s"]');
          var cb=li&&li.querySelector('input[type=checkbox]');if(cb)cb.click();return 1;})()''' % FID)
    time.sleep(1.5)
else:
    print('F tick', st); sys.exit(3)
print('tick:', st, flush=True)

# 3. 分享
for i in range(5):
    t.ev('''(function(){var els=document.querySelectorAll('*');
     for(var j=0;j<els.length;j++){var tx=(els[j].textContent||'').trim();
      if(tx==='分享'&&els[j].children.length===0&&els[j].offsetParent){els[j].click();return 1;}}})()''')
    time.sleep(2)
    if t.ev('(document.body.innerText||"").indexOf("创建链接")>=0'):
        break
else:
    print('F share'); sys.exit(4)
print('share: ok', flush=True)

# 4. 创建链接
for i in range(5):
    t.ev('''(function(){var btns=document.querySelectorAll('button,[class*="button"],[class*="btn"]');
     for(var j=0;j<btns.length;j++){var tx=(btns[j].textContent||'').trim();
      if(tx==='创建链接'&&btns[j].offsetParent){btns[j].click();return 1;}}})()''')
    time.sleep(2)
    r = t.ev('JSON.stringify(window.__shares||[])')
    if '"pass_code"' in r or 'share_url' in r:
        break
else:
    print('F create'); sys.exit(5)
print('create: ok', flush=True)

# 5. 解析响应
r = json.loads(t.ev('JSON.stringify(window.__shares||[])'))
url = pwd = ''
for item in r:
    try:
        j = json.loads(item['t'])
        if j.get('share_url'):
            url = j['share_url']
            pwd = j.get('pass_code', '')
            break
    except Exception:
        pass

# 6. 关弹窗
t.ev('(function(){var c=document.querySelector(".dialog-web-create-share .td-dialog__close");'
     'if(c)c.click();return 1;})()')

if url:
    print('RESULT', json.dumps({'kw': KW, 'url': url, 'pwd': pwd}, ensure_ascii=False), flush=True)
else:
    print('RESULT {} FAIL no-response'.format(KW), flush=True)
