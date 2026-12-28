"""左上角 App 圖示的測試：圖示要是「這台主機」的（ICON_SET），這樣才分得出開的是哪一台 agent-web。
另起測試實例（埠 3955、暫存目錄、兩組假圖示），不碰正式服務。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/logo_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import json, os, re, shutil, subprocess, sys, tempfile, time, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3955; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-logo-')
os.makedirs(f'{T}/home-a')
FAKE = f'{T}/slow.sh'; open(FAKE, 'w').write('#!/bin/sh\nsleep 300\n'); os.chmod(FAKE, 0o755)
EMAIL = 'a@example.com'; APP = '測試機'
json.dump([{'email': EMAIL, 'home': f'{T}/home-a', 'agents': [{'id': 'a1', 'name': 'A', 'provider': 'claude', 'bin': FAKE}]}],
          open(f'{T}/users.json', 'w'), ensure_ascii=False)
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(f'{SRC}/public', f'{T}/public')

# 兩組假圖示：aaa（字母序在前，等於沒設 ICON_SET 時的預設）與 zzz（這次要用的）。內容不同才驗得出拿到哪一組。
ICONS = {}
for s in ('aaa', 'zzz'):
    d = f'{T}/public/icons/{s}'; shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    for n in ('icon-192.png', 'icon-512.png', 'icon-512-maskable.png', 'apple-touch-icon.png'):
        body = f'PNG-{s}-{n}'.encode(); open(f'{d}/{n}', 'wb').write(body)
        if n == 'icon-192.png': ICONS[s] = body
for s in os.listdir(f'{T}/public/icons'):
    if s not in ('aaa', 'zzz'): shutil.rmtree(f'{T}/public/icons/{s}', ignore_errors=True)

env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json',
           GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET='l' * 40, WEB_TOKEN='w' * 24,
           ICON_SET='zzz', APP_NAME=APP, APP_SHORT_NAME='測試')
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
srv = None
def start():
    global srv
    srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); return
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)
def get(p):
    with urllib.request.urlopen(B + p, timeout=5) as r: return r.read()
try:
    start()
    html = get('/').decode()
    hdr = re.search(r'<header id="hdr".*?</header>', html, re.S)
    mark(hdr, '找得到 header')
    img = hdr and re.search(r'<img[^>]*class="app-logo"[^>]*>', hdr.group(0))
    mark(img, 'header 裡有 app-logo 圖示')
    tag = img.group(0) if img else ''
    mark(hdr and hdr.group(0).index(tag) < hdr.group(0).index('class="tabs"'), '圖示在頁籤前面（最左上角）')
    mark('src="icons/logo.png?v=' in tag, '標頭圖示用 icons/logo.png（帶版本）', tag)
    mark(get('/icons/logo.png') == ICONS['zzz'], '這組沒有 logo.png 時退回 icon-192（不破圖）')
    mark(f'alt="{APP}"' in tag and f'title="{APP}"' in tag, 'alt／title 是這台的 App 名稱（唸得出、滑過看得到）', tag)
    mark('{{' not in tag, '樣板變數都換掉了', tag)
    mark('.app-logo {' in html, 'app-logo 有樣式（才有固定大小、不會擠掉頁籤）')
    mark("lg.src = 'icons/icon-192.png?v=zzz-2'" in html, 'logo 載不到會換成一般圖示（樣板變數有換掉）')
    mark(get('/icons/icon-192.png') == ICONS['zzz'], '圖示路由給的是 ICON_SET=zzz 這組')
    mark(get('/icons/icon-192.png') != ICONS['aaa'], '不是字母序第一組（aaa）—— 分得出主機')
    mark(get('/favicon.ico') == ICONS['zzz'], 'favicon 也是同一組（瀏覽器頁籤分得出來）')
    man = json.loads(get('/manifest.webmanifest'))
    mark(man['name'] == APP, f"manifest 名稱＝APP_NAME（{man['name']}）")
    mark(man['short_name'] == '測試', f"有設 APP_SHORT_NAME 就用它（{man['short_name']}）")
    req = urllib.request.Request(B + '/share', data=b'x', method='POST')
    with urllib.request.urlopen(req, timeout=5) as r: share = r.read().decode()
    mark(f'開啟 {APP}' in share and 'Agent Web' not in share, '分享失敗頁用這台的 App 名稱', share[:200])

    # 產品名 Walkie：沒設 APP_NAME 才叫 Walkie；短名沒設就跟著 APP_NAME
    def restart(**kv):
        global srv
        srv.terminate(); srv.wait(10)
        for k in ('APP_NAME', 'APP_SHORT_NAME'): env.pop(k, None)
        env.update(kv); start()
    restart()
    man = json.loads(get('/manifest.webmanifest'))
    mark(man['name'] == 'Walkie' and man['short_name'] == 'Walkie', f"沒設名稱＝Walkie（{man['name']}／{man['short_name']}）")
    mark('<title>Walkie</title>' in get('/').decode(), '頁面標題也是 Walkie')
    restart(APP_NAME='助理')
    man = json.loads(get('/manifest.webmanifest'))
    mark(man['name'] == '助理' and man['short_name'] == '助理', f"只設 APP_NAME：短名跟著它（{man['short_name']}）")
    restart(APP_NAME='一個超過十二個字的很長很長的名字')
    man = json.loads(get('/manifest.webmanifest'))
    mark(man['short_name'] == 'Walkie', f"APP_NAME 太長：短名退回 Walkie（{man['short_name']}）")
finally:
    if srv: srv.terminate(); srv.wait(10)
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)}/{len(res)} 過')
sys.exit(0 if all(res) else 1)
