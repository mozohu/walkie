"""新版偵測（「更新版本」按鈕）的測試：另起測試實例（埠 3956、暫存目錄、假 agent），不碰正式服務。
伺服器端：/api/version 不用登入、跟頁面嵌的版本一致；改前端檔版本立刻變、改後端程式要重啟才變。
瀏覽器端（有 playwright 才跑）：版本一樣不顯示按鈕；改了 index.html 後切回前景就出現，按下去重新載入、按鈕消失、草稿還在。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/update_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, re, shutil, subprocess, tempfile, time, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3956; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-upd-')
os.makedirs(f'{T}/home-a')
FAKE = f'{T}/slow.sh'; open(FAKE, 'w').write('#!/bin/sh\nsleep 300\n'); os.chmod(FAKE, 0o755)
SECRET = 'u' * 40; EMAIL = 'a@example.com'
json.dump([{'email': EMAIL, 'home': f'{T}/home-a', 'agents': [{'id': 'a1', 'name': 'A', 'provider': 'claude', 'bin': FAKE}]}],
          open(f'{T}/users.json', 'w'), ensure_ascii=False)
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(f'{SRC}/public', f'{T}/public')
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=EMAIL,
           GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN='w' * 24)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
srv = None
def start():
    global srv
    if srv: srv.terminate(); srv.wait(10)
    srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); return
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)
def version():
    with urllib.request.urlopen(B + '/api/version', timeout=5) as r: return r.headers.get('Cache-Control'), json.loads(r.read())
def page_version():
    html = urllib.request.urlopen(B + '/', timeout=5).read().decode()
    m = re.search(r"const APP_VERSION = '([^']*)'", html); return m and m.group(1)
def touch(f, extra):
    p = f'{T}/public/{f}'; open(p, 'a', encoding='utf8').write(extra); os.utime(p, (time.time() + 2, time.time() + 2))
def cookie():
    p = base64.urlsafe_b64encode(json.dumps({'e': EMAIL, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    return p + '.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
try:
    start()
    cc, v0 = version()
    mark(re.fullmatch(r'[0-9a-f]{12}', v0.get('version', '')), f'/api/version 不用登入就回版本 {v0}')
    mark(cc == 'no-store', f'/api/version 不可被快取（{cc}）')
    mark(page_version() == v0['version'], '頁面嵌的版本＝/api/version')
    mark(version()[1]['version'] == v0['version'], '沒改東西版本不變')
    touch('index.html', '\n<!-- t1 -->\n'); v1 = version()[1]['version']
    mark(v1 != v0['version'] and page_version() == v1, '改 index.html 不用重啟，版本就變、頁面跟著變')
    touch('sw.js', '\n// t2\n'); v2 = version()[1]['version']
    mark(v2 != v1, '改 sw.js 版本會變')
    open(f'{T}/server.mjs', 'a').write('\n// t3\n')
    mark(version()[1]['version'] == v2, '改後端程式但沒重啟：版本不變（跑的還是舊程式）')
    start(); v3 = version()[1]['version']
    mark(v3 != v2 and page_version() == v3, '重啟後版本變了')

    try: from playwright.sync_api import sync_playwright
    except ImportError: sync_playwright = None
    if not sync_playwright: print('（沒有 playwright，略過瀏覽器端）')
    else:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            for w, h in ((1280, 800), (390, 844)):
                ctx = br.new_context(viewport={'width': w, 'height': h}, device_scale_factor=2, locale='zh-TW')
                ctx.add_cookies([{'name': 'agentweb', 'value': cookie(), 'url': B}])
                pg = ctx.new_page(); pg.goto(B + '/'); pg.wait_for_selector('#hdr:not([hidden])', timeout=15000)
                pg.wait_for_function("document.querySelector('#verInfo').textContent.length > 0", timeout=10000)
                mark(pg.is_hidden('#updBtn'), f'[{w}] 版本一樣：不顯示更新鈕')
                pg.fill('#input', '草稿還在嗎')
                touch('index.html', f'\n<!-- t{w} -->\n')
                pg.evaluate("checkUpdate(true)")
                pg.wait_for_selector('#updBtn:not([hidden])', timeout=5000)
                mark(pg.is_visible('#updBtn') and pg.inner_text('#updBtn') == '更新版本', f'[{w}] 有新版：顯示「更新版本」')
                bb = pg.locator('#updBtn').bounding_box(); mb = pg.locator('#menuBtn').bounding_box()
                mark(bb['x'] + bb['width'] <= mb['x'] + 1 and pg.evaluate('document.documentElement.scrollWidth') <= w,
                     f'[{w}] 按鈕在選單鈕左邊、不撐出橫向捲動')
                time.sleep(0.5); pg.screenshot(path=f'{T}/upd-{w}.png')   # 等進場動畫跑完
                with pg.expect_navigation(): pg.click('#updBtn')
                pg.wait_for_selector('#hdr:not([hidden])', timeout=15000)
                pg.evaluate("checkUpdate(true)"); time.sleep(0.8)
                mark(pg.is_hidden('#updBtn'), f'[{w}] 重新載入後按鈕消失')
                mark(pg.input_value('#input') == '草稿還在嗎', f'[{w}] 草稿保留')
                pg.evaluate("window.__beforeReload = 1")
                pg.click('#menuBtn')
                with pg.expect_navigation(): pg.click('#menu [data-act=reload]')
                pg.wait_for_selector('#hdr:not([hidden])', timeout=15000)
                mark(pg.evaluate("window.__beforeReload") is None and pg.input_value('#input') == '草稿還在嗎',
                     f'[{w}] 選單「重新整理畫面」：真的重新載入、草稿保留')
                ctx.close()
            br.close()
finally:
    if srv: srv.terminate()
    if os.environ.get('KEEP'): print('保留暫存目錄', T)
    else: shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if all(res) else 1)
