"""管理介面（/admin、/api/admin/*）測試。另起測試用 agent-web（埠 3965、暫存目錄），不碰正式服務，也不叫真的 claude／codex
（agent 的 bin 換成假程式）。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I ~/agent-web/test/admin_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = _iso.port(); B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-admin-')
HOME_A = os.path.join(T, 'home-a'); HOME_B = os.path.join(T, 'home-b'); HOME_C = os.path.join(T, 'home-c')
for h in (HOME_A, HOME_B, HOME_C): os.makedirs(h)
FAST = os.path.join(T, 'fast.sh'); SLOW = os.path.join(T, 'slow.sh')
open(FAST, 'w').write('#!/bin/sh\nsleep 1\n'); open(SLOW, 'w').write('#!/bin/sh\nsleep 30\n')
for f in (FAST, SLOW): os.chmod(f, 0o755)
SECRET = 's' * 40; TOKEN = 'k' * 24; ADMIN = 'boss@example.com'
users = [
  {'email': 'a@example.com', 'home': HOME_A, 'agents': [{'id': 'a1', 'name': 'A 一號', 'provider': 'claude', 'bin': FAST}]},
  {'email': 'b@example.com', 'home': HOME_B, 'agents': [{'id': 'b1', 'name': 'B 一號', 'provider': 'claude', 'bin': SLOW}]},
]
json.dump(users, open(os.path.join(T, 'users.json'), 'w'), ensure_ascii=False)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]; shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=ADMIN,
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN)
res = []
def mark(ok, msg): res.append(bool(ok)); print('過  ' if ok else '不過', msg, flush=True)
def start():
    p = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); return p
        except Exception:
            if p.poll() is not None: raise SystemExit('測試用 agent-web 沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)
    return p
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def req(path, who=None, body=None, raw=False):
    h = {'X-Agent-Web': '1', 'Content-Type': 'application/json'}
    if who: h['Cookie'] = cookie(who)
    r = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(), headers=h, method='GET' if body is None else 'POST')
    try:
        with urllib.request.urlopen(r, timeout=10) as x: d = x.read(); return x.status, (d if raw else json.loads(d or b'{}'))
    except urllib.error.HTTPError as e:
        d = e.read()
        try: return e.code, (d if raw else json.loads(d or b'{}'))
        except Exception: return e.code, d
srv = start()
try:
    # 權限
    code, d = req('/api/agents', ADMIN)
    mark(code == 200 and d['admin'] is True and d['agents'] == [], '管理員不在帳號清單也能登入，admin=true、沒有 agent')
    code, d = req('/api/agents', 'a@example.com')
    mark(code == 200 and d['admin'] is False, '一般帳號 admin=false')
    mark(req('/api/admin/overview', 'a@example.com')[0] == 403, '一般帳號打管理 API → 403')
    mark(req('/api/admin/overview')[0] == 401, '沒登入打管理 API → 401')
    code, html = req('/admin', raw=True)
    mark(code == 200 and b'\xe7\xae\xa1\xe7\x90\x86\xe4\xbb\x8b\xe9\x9d\xa2' in html, '/admin 回管理頁（頁面本身不用登入，資料要）')
    code, html = req('/', raw=True)
    mark(code == 200 and b'adminBtn' in html, '主畫面選單有「管理介面」入口（只對管理員顯示）')
    # 用量紀錄
    req('/api/agents/a1/send', 'a@example.com', {'text': '你好世界'})
    req('/api/agents/b1/send', 'b@example.com', {'text': '慢慢做'})
    _iso.until(lambda: (o := req('/api/admin/overview', ADMIN)[1])['daily'][-1]['sends'] == 2 and next(a for a in o['agents'] if a['id'] == 'b1')['pid'])
    code, d = req('/api/admin/overview', ADMIN)
    ua = next((u for u in d['users'] if u['email'] == 'a@example.com'), {})
    mark(code == 200 and ua.get('sends1') == 1 and ua.get('agents') == ['a1'], '概覽：A 今天送出 1 則、agents 正確')
    mark(any(u['email'] == ADMIN and u['admin'] for u in d['users']), '概覽：管理員列在帳號表')
    b1 = next(a for a in d['agents'] if a['id'] == 'b1')
    mark(b1['status'] in ('working', 'starting') and b1['pid'], f'概覽：B 的 agent 正在工作、看得到 PID（{b1["status"]}）')
    mark(d['daily'][-1]['sends'] == 2 and len(d['daily']) == 30, '每日統計：今天 2 則、共 30 天')
    code, d = req('/api/admin/events?days=1&kinds=send', ADMIN)
    mark(code == 200 and [e['email'] for e in d['events']] == ['b@example.com', 'a@example.com'] and d['events'][1]['chars'] == 4 and 'text' not in d['events'][1],
         '紀錄：送訊息只記誰、哪個 agent、幾個字，不存內容')
    # 帳號編輯
    code, d = req('/api/admin/users', ADMIN)
    mark(code == 200 and len(d['users']) == 2 and d['checks'][HOME_A]['exists'] and d['checks'][HOME_A]['owned'], '讀帳號設定＋家目錄檢查')
    cur = d['users']
    bad = cur + [{'email': 'c@example.com', 'home': '/', 'agents': [{'id': 'c1', 'name': 'C', 'provider': 'claude', 'bin': FAST}]}]
    code, d = req('/api/admin/users', ADMIN, {'users': bad})
    mark(code == 400 and any('主人不是一般帳號' in e for e in d['errors']), '家目錄屬於 root → 退回、列出原因')
    code, d = req('/api/admin/users', ADMIN, {'users': cur + [{'email': 'x@example.com', 'home': HOME_C, 'agents': [{'id': 'a1', 'name': '撞號', 'provider': 'claude', 'bin': FAST}]}]})
    mark(code == 400 and any('重複' in e for e in d['errors']), 'agent id 撞號 → 退回')
    code, d = req('/api/admin/users', ADMIN, {'users': cur + [{'email': 'y@example.com', 'home': HOME_C, 'agents': [{'id': 'y1', 'name': 'Y', 'provider': 'claude', 'bin': '/no/such/bin'}]}]})
    mark(code == 400 and any('執行檔' in e for e in d['errors']), '執行檔不存在 → 退回')
    # 正在工作的 B 不能被拿掉
    code, d = req('/api/admin/users', ADMIN, {'users': [cur[0]]})
    mark(code == 409 and any('b1' in e for e in d['errors']), '正在工作的 agent 不能被拿掉（409）')
    mark(req('/api/agents', 'b@example.com')[0] == 200, '…而且什麼都沒動（B 還能用）')
    mark(not os.path.exists(f'{T}/data/users.json'), '…也沒有寫檔')
    # 中斷不了假程式，改用停止程序，B 閒下來後就能拿掉
    req('/api/admin/agents/b1/stop', ADMIN, {}); _iso.until(lambda: next(a for a in req('/api/admin/overview', ADMIN)[1]['agents'] if a['id'] == 'b1')['status'] not in ('working', 'starting'))
    new = [dict(cur[0], agents=[dict(cur[0]['agents'][0], name='A 改名')]),
           {'email': 'C@Example.com', 'home': HOME_C, 'agents': [{'id': 'c1', 'name': 'C 一號', 'provider': 'codex', 'bin': FAST}]}]
    # B 開著畫面（SSE），拿掉帳號後應該被斷線
    sse = urllib.request.urlopen(urllib.request.Request(B + '/api/events?agent=b1', headers={'Cookie': cookie('b@example.com')}), timeout=10)
    sse.readline()
    code, d = req('/api/admin/users', ADMIN, {'users': new})
    mark(code == 200 and sorted(map(tuple, d['plan'])) == [('add', 'c1'), ('remove', 'b1')], f'存檔並套用：新增 c1、移除 b1、改名不重建（{d.get("plan")}）')
    t0 = time.time(); closed = False
    try:
        while time.time() - t0 < 5:
            if not sse.readline(): closed = True; break
    except Exception: closed = True
    mark(closed, '被拿掉的帳號開著的畫面馬上斷線')
    mark(req('/api/agents', 'b@example.com')[0] == 401, '被拿掉的帳號登不進來')
    code, d = req('/api/agents', 'c@example.com')
    mark(code == 200 and [a['id'] for a in d['agents']] == ['c1'] and d['home'] == HOME_C, '新帳號馬上能用、看到自己的 agent（不用重啟）')
    code, d = req('/api/agents', 'a@example.com')
    mark(d['agents'][0]['name'] == 'A 改名', '改名直接生效')
    saved = json.load(open(f'{T}/data/users.json'))
    mark([u['email'] for u in saved] == ['a@example.com', 'C@Example.com'], '存到 data/users.json')
    # 重啟後以 data/users.json 為準
    srv.terminate(); srv.wait(5); srv = start()
    code, d = req('/api/agents', 'c@example.com')
    mark(code == 200 and [a['id'] for a in d['agents']] == ['c1'], '重啟後讀 data/users.json（不是 USERS_FILE）')
    code, d = req('/api/admin/users', ADMIN)
    mark(d['saved'] is True and d['source'].endswith('data/users.json'), '管理介面顯示設定來源是 data/users.json')
    # 本機測試腳本（Bearer）的流量：紀錄標 test、統計不算
    tr = urllib.request.Request(B + '/api/agents/a1/send', data=json.dumps({'text': '測試'}).encode(),
        headers={'Authorization': 'Bearer ' + TOKEN, 'Content-Type': 'application/json', 'X-Agent-Web': '1'}, method='POST')
    urllib.request.urlopen(tr, timeout=10).read(); _iso.until(lambda: any(e.get('test') for e in req('/api/admin/events?days=1&kinds=send&test=1', ADMIN)[1]['events'])); time.sleep(.5)
    code, d = req('/api/admin/overview', ADMIN)
    mark(d['daily'][-1]['sends'] == 2, '本機測試送的訊息不算進每日統計')
    code, d = req('/api/admin/events?days=1&kinds=send', ADMIN)
    code2, d2 = req('/api/admin/events?days=1&kinds=send&test=1', ADMIN)
    mark(all(not e.get('test') for e in d['events']) and any(e.get('test') for e in d2['events']), '紀錄預設不列測試、勾「含測試」才看得到')
    code, d = req('/api/admin/events?days=1&kinds=admin', ADMIN)
    mark(code == 200 and any(e['action'] == 'users' for e in d['events']) and any(e['action'] == 'stop' for e in d['events']), '管理操作有留紀錄')
finally:
    srv.terminate(); srv.wait(5)
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
