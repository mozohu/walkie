"""多國語系：server 照 cookie aw_lang > Accept-Language 挑字典嵌進頁面與 manifest；帶參數的錯誤訊息附 k／p；
前端用 tt() 顯示、選單「語言」一點就換下一種並重新整理。另起測試實例（埠 3966、暫存目錄），不碰正式服務。
用法：cd ~ && NODE=<node 20+> python3 ~/agent-web/test/i18n_test.py（瀏覽器部分要 Playwright，所以不要加 -I）"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, re, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3966; B = f'http://127.0.0.1:{PORT}'
SECRET = 'a' * 40; ME = 'me@example.com'
T = tempfile.mkdtemp(prefix='aw-i18n-')
FAKE = f'{T}/fake-claude.cjs'
open(FAKE, 'w').write('''#!/usr/bin/env node
const rl = require('readline').createInterface({ input: process.stdin });
const out = o => console.log(JSON.stringify(o));
out({ type: 'system', subtype: 'init', session_id: 'S-I18N' });
rl.on('line', () => out({ type: 'result', subtype: 'success', is_error: false, result: 'ok', total_cost_usd: 0, session_id: 'S-I18N' }));
'''); os.chmod(FAKE, 0o755)
os.makedirs(f'{T}/home')
json.dump([{'email': ME, 'home': f'{T}/home', 'agents': [{'id': 'a1', 'name': '測試', 'provider': 'claude', 'bin': FAKE, 'cwd': f'{T}/home'}]}], open(f'{T}/users.json', 'w'))
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
shutil.copytree(os.path.join(SRC, 'i18n'), os.path.join(T, 'i18n'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'USERS_FILE', 'AGENT_PERMISSION')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=ME,
           GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET)
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie():
    p = base64.urlsafe_b64encode(json.dumps({'e': ME, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def get(path, headers=None):
    r = urllib.request.Request(B + path, headers=headers or {})
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status, x.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e: return e.code, e.read().decode('utf-8', 'replace')
def post(path, body, headers=None):
    h = {'Cookie': cookie(), 'X-Agent-Web': '1', 'Content-Type': 'application/json'}; h.update(headers or {})
    r = urllib.request.Request(B + path, data=json.dumps(body).encode(), method='POST', headers=h)
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b'{}')
def inj(html):
    m = re.search(r'window\.__I18N__=(\{.*?\});</script>', html, re.S); return json.loads(m.group(1)) if m else None
try:
    for _ in range(100):
        try: urllib.request.urlopen(B + '/api/version', timeout=1); break
        except Exception: time.sleep(0.1)
    dicts = {}
    for l in ('en', 'zh-Hans', 'ja', 'ko'):
        try: dicts[l] = json.load(open(f'{SRC}/i18n/{l}.json', encoding='utf-8'))
        except FileNotFoundError: mark(False, f'i18n/{l}.json 存在')
    keys = set(dicts['en'])
    mark(len(keys) > 800, f'en.json 有 {len(keys)} 條')
    for l, d in dicts.items():
        bad = [k for k, v in d.items() if sorted(re.findall(r'\{\w+\}', k)) != sorted(re.findall(r'\{\w+\}', v))]
        mark(not bad, f'{l}.json 佔位符一致', str(bad[:3]))
        TAG = r'</?(?:b|a|p|div|span|br|title|body|figcaption|h[1-6])\b'   # 「ssh <帳號>@…」的角括號不是標籤
        tags = [k for k, v in d.items() if '<' in k and sorted(re.findall(TAG, k)) != sorted(re.findall(TAG, v))]
        mark(not tags, f'{l}.json HTML 標籤一致', str(tags[:3]))
    # 語言判定
    s, h = get('/', {'Accept-Language': 'en-US,en;q=0.9'}); i = inj(h)
    mark(s == 200 and i and i['lang'] == 'en' and len(i['d']) > 800, 'Accept-Language en → 嵌英文字典', str((s, i and i['lang'], i and len(i['d']))))
    mark(i and i['d'].get('語言') == dicts['en']['語言'] and i['supported'] == ['zh-Hant', 'en', 'zh-Hans', 'ja', 'ko'], '嵌入的字典與 supported 正確')
    s, h = get('/', {'Accept-Language': 'en', 'Cookie': 'aw_lang=ja'}); i = inj(h)
    mark(i and i['lang'] == 'ja', 'cookie aw_lang=ja 蓋過 Accept-Language')
    s, h = get('/', {'Accept-Language': 'zh-TW,zh;q=0.9'}); i = inj(h)
    mark(i and i['lang'] == 'zh-Hant' and i['d'] == {}, '繁中：原文就是介面，字典空')
    s, h = get('/', {'Accept-Language': 'zh-CN'}); mark(inj(h)['lang'] == 'zh-Hans', 'zh-CN → 简体')
    s, h = get('/', {'Accept-Language': 'fr-FR,fr;q=0.9'}); mark(inj(h)['lang'] == 'zh-Hant', '不支援的語言退回繁中')
    s, h = get('/', {'Accept-Language': 'fr, ko;q=0.5'}); mark(inj(h)['lang'] == 'ko', 'Accept-Language 清單裡找得到的就用')
    s, h = get('/admin', {'Accept-Language': 'en', 'Cookie': cookie()}); i = inj(h)
    mark(s == 200 and i and i['lang'] == 'en', '管理頁也嵌字典', str(s))
    mark(re.search(r'<script src="i18n\.js\?v=[0-9a-f]{12}"></script>', h) and '{{I18N}}' not in h and '{{APP_VERSION}}' not in h, '管理頁載 i18n.js（帶版本，換版不吃舊快取）、樣板都換掉')
    # manifest
    s, m = get('/manifest.webmanifest', {'Accept-Language': 'en'}); m = json.loads(m)
    mark(m.get('lang') == 'en' and not re.search(r'[㐀-鿿]', m.get('description', '')), 'manifest 照語言：lang=en、description 英文', m.get('description'))
    mark(all(not re.search(r'[㐀-鿿]', sc.get('name', '') + sc.get('description', '')) for sc in m.get('shortcuts', [])), 'manifest 捷徑也翻了', str(m.get('shortcuts')))
    s, m = get('/manifest.webmanifest', {'Accept-Language': 'zh-TW'}); m = json.loads(m)
    mark(m.get('lang') == 'zh-Hant' and '語音' in json.dumps(m.get('shortcuts'), ensure_ascii=False), '繁中 manifest 原樣')
    # 帶參數的錯誤：前端用 k／p 以自己的語言重組
    s, j = post('/api/admin/keys/issue', {'agentId': 't1', 'services': ['nope'], 'role': 'agent'})
    mark(s == 400 and j.get('k') == '沒有這個服務：{0}' and j.get('p') == ['nope'] and j.get('error') == '沒有這個服務：nope', 'API 錯誤帶 k／p', str(j))
    mark(j.get('k') in keys, '這個 k 在字典裡')
    # i18n.js 本身
    s, js = get('/i18n.js'); mark(s == 200 and 'window.tt = t' in js, 'i18n.js 可取、全域叫 tt')
    s, sw = get('/sw.js?lang=en'); mark(s == 200 and 'SW_I18N' in sw, 'service worker 有自己的小字典')
    # 前端：Playwright
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sync_playwright = None; print('（沒有 playwright，跳過瀏覽器部分）')
    if sync_playwright:
        with sync_playwright() as p:
            b = p.chromium.launch()
            # service worker 關掉：換語言會換一支 sw.js?lang=…，剛換完又重新整理時，換頁偶爾永遠不回來（約 1/5，是程式或瀏覽器的問題，不是這支要驗的）
            c = b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, locale='en-US', service_workers='block', extra_http_headers={'Accept-Language': 'en-US,en;q=0.9'})
            c.add_cookies([{'name': 'agentweb', 'value': cookie().split('=', 1)[1], 'url': B}])
            pg = c.new_page(); errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
            pg.goto(B + '/'); pg.wait_for_selector('#menuBtn', timeout=10000); pg.wait_for_timeout(800)
            mark(not errs, '英文頁面沒有 JS 錯誤', str(errs[:2]))
            mark(pg.evaluate('document.documentElement.lang') == 'en', '<html lang> 是 en')
            pg.click('#menuBtn'); pg.wait_for_timeout(300)   # 選單的值（外觀／語言）是打開時才畫
            row = pg.locator('#menu .lang-row')
            mark(dicts['en']['語言'] in row.inner_text() and row.locator('.dd-btn').inner_text().strip() == 'English', '選單「語言」列翻成英文、下拉顯示 English', row.inner_text())
            row.locator('.dd-btn').click(); pg.wait_for_timeout(200)
            if os.environ.get('SHOT'): pg.screenshot(path=os.environ['SHOT'])
            opts = [b.inner_text() for b in row.locator('.dd-list button').all()]
            mark(opts == ['繁體中文', 'English', '简体中文', '日本語', '한국어'], '下拉列出五種語言（各用自己的名字）', str(opts))
            mark(not pg.locator('#menu').is_hidden(), '打開下拉時選單不會被關掉')
            theme = pg.locator('#menu [data-act="theme"]').inner_text()
            mark(dicts['en']['外觀'] in theme, '靜態選單文字（外觀）被 I18N.apply 換掉', theme)
            ph = pg.get_attribute('#input', 'placeholder') if pg.query_selector('#input') else None
            mark(ph is None or not re.search(r'[㐀-鿿]', ph), '輸入框 placeholder 不是中文', str(ph))
            cjk = pg.evaluate('''() => { const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT); const out = []; for (let n = w.nextNode(); n; n = w.nextNode()) { const p = n.parentElement; if (!p || ['SCRIPT','STYLE'].includes(p.tagName) || !p.offsetParent) continue; const t = n.nodeValue.trim(); if (/[㐀-鿿]/.test(t)) out.push(t.slice(0, 30)); } return out; }''')
            cjk = [t for t in cjk if not t.startswith('測試') and t not in ('繁體中文', '简体中文', '日本語', '한국어')]   # agent 名稱是資料、語言用自己的名字，都不翻
            mark(len(cjk) <= 3, f'英文介面看得到的中文殘留 ≤3（{len(cjk)}）', str(cjk[:8]))
            # 點「語言」→ 下一種（zh-Hans）、cookie 寫了、重新整理後字典換了
            with pg.expect_navigation(): row.locator('.dd-list button', has_text='日本語').click()
            pg.wait_for_load_state('load'); pg.wait_for_timeout(800)
            ck = {x['name']: x['value'] for x in c.cookies(B)}
            mark(ck.get('aw_lang') == 'ja', '直接選日本語：cookie aw_lang=ja', str(ck.get('aw_lang')))
            mark(pg.evaluate('window.I18N.lang') == 'ja' and pg.evaluate('document.documentElement.lang') == 'ja', '重新整理後是日文')
            pg.click('#menuBtn'); pg.wait_for_timeout(300)
            mark(pg.locator('#menu .lang-row .dd-btn').inner_text().strip() == '日本語', '下拉顯示 日本語')
            # I18N.set 直接切回繁中
            with pg.expect_navigation(): pg.evaluate("() => { setTimeout(() => window.I18N.set('zh-Hant'), 0); }")
            pg.wait_for_load_state('load'); pg.wait_for_timeout(500)
            mark(pg.evaluate('window.I18N.lang') == 'zh-Hant' and '外觀' in pg.locator('#menu [data-act="theme"]').inner_text(), 'I18N.set 切回繁中，原文回來')
            mark(pg.evaluate("window.tt('沒有這個服務：{0}', ['x'])") == '沒有這個服務：x', 'tt 填參數')
            c.close()
            c2 = b.new_context(locale='ja-JP', extra_http_headers={'Accept-Language': 'ja'})
            c2.add_cookies([{'name': 'agentweb', 'value': cookie().split('=', 1)[1], 'url': B}])
            pg2 = c2.new_page(); errs2 = []; pg2.on('pageerror', lambda e: errs2.append(str(e)))
            pg2.goto(B + '/admin'); pg2.wait_for_timeout(1500)
            mark(not errs2 and pg2.evaluate('window.I18N.lang') == 'ja', '管理頁日文沒有 JS 錯誤', str(errs2[:2]))
            b.close()
finally:
    srv.terminate(); srv.wait(timeout=5)
    if all(res): shutil.rmtree(T, ignore_errors=True)
    else: print('暫存：', T)
print(f'\n{sum(res)}/{len(res)} 過'); sys.exit(0 if all(res) else 1)
