"""帳號 → 家目錄 → agents 的權限隔離測試。另起測試用 agent-web（埠 3967、暫存目錄），不碰正式服務，也不叫真的 claude／codex
（agent 的 bin 換成假程式，只記下它看到的 HOME 和 cwd）。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I ~/agent-web/test/users_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = _iso.port(); B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-users-')
HOME_A = os.path.expanduser('~'); HOME_B = os.path.join(T, 'home-b'); os.makedirs(HOME_B)
FAKE = os.path.join(T, 'fake-agent.sh')
open(FAKE, 'w').write('#!/bin/sh\necho "$HOME|$(pwd)" >> "' + T + '/seen"\nsleep 2\n'); os.chmod(FAKE, 0o755)
SECRET = 'x' * 40; TOKEN = 't' * 24
users = [
  {'email': 'A@Example.com', 'home': HOME_A, 'agents': [{'id': 'ua-claude', 'name': 'A 的 claude', 'provider': 'claude', 'bin': FAKE}]},
  {'email': 'b@example.com', 'home': HOME_B, 'agents': [{'id': 'ub-claude', 'name': 'B 的 claude', 'provider': 'claude', 'bin': FAKE, 'cwd': 'work'}]},
  {'email': 'c@example.com', 'home': '/', 'agents': [{'id': 'uc-claude', 'name': '別人家目錄', 'provider': 'claude', 'bin': FAKE}]},
  {'email': 'd@example.com', 'home': os.path.join(T, 'nope'), 'agents': [{'id': 'ud-claude', 'name': '不存在', 'provider': 'claude', 'bin': FAKE}]},
]
os.makedirs(os.path.join(HOME_B, 'work'))
json.dump(users, open(os.path.join(T, 'users.json'), 'w'), ensure_ascii=False)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]; shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
# 管理員明確指定清單外的人：沒設的話清單第一個人（A）會自動當管理員，自助新增的上限就測不到
env['ADMIN_EMAILS'] = 'admin@example.com'
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json',
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN)
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg): res.append(bool(ok)); print('過  ' if ok else '不過', msg, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def req(path, who=None, body=None, as_=None, timeout=10):
    h = {'X-Agent-Web': '1', 'Content-Type': 'application/json'}
    if who == 'bearer': h['Authorization'] = 'Bearer ' + TOKEN
    elif who: h['Cookie'] = cookie(who)
    if as_: h['X-Agent-Web-As'] = as_
    r = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(), headers=h, method='GET' if body is None else 'POST')
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x: return x.status, x.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
try:
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); break
        except Exception: time.sleep(0.1)
    if srv.poll() is not None: raise SystemExit('測試用 agent-web 沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
    log = open(f'{T}/server.log').read()
    mark('跳過 c@example.com' in log and '主人不是一般帳號' in log, '家目錄屬於 root 的帳號被跳過（log 有寫原因）')
    mark('跳過 d@example.com' in log, '家目錄不存在的帳號被跳過')
    code, b = req('/api/agents', 'a@example.com'); d = json.loads(b)
    mark(code == 200 and [a['id'] for a in d['agents']] == ['ua-claude'] and d['home'] == HOME_A, f'A 登入只看到自己的 agent、家目錄 {HOME_A}（email 大小寫不拘）')
    code, b = req('/api/agents', 'b@example.com'); d = json.loads(b)
    mark(code == 200 and [a['id'] for a in d['agents']] == ['ub-claude'] and d['agents'][0]['cwd'] == os.path.join(HOME_B, 'work'), 'B 只看到自己的 agent，相對 cwd 以家目錄為準')
    mark(req('/api/agents', 'c@example.com')[0] == 401, '被跳過的帳號就算 cookie 簽章對也進不來')
    mark(req('/api/agents', 'x@example.com')[0] == 401, '沒登記的帳號進不來')
    mark(req('/api/agents/ub-claude/send', 'a@example.com', {'text': 'hi'})[0] == 404, 'A 送訊息給 B 的 agent → 404')
    mark(req('/api/agents/ub-claude/new', 'a@example.com', {})[0] == 404, 'A 重開 B 的 session → 404')
    # SSE：要別人的 agent 只拿到自己的清單、沒有 snapshot
    h = {'Cookie': cookie('a@example.com')}
    sse = urllib.request.urlopen(urllib.request.Request(B + '/api/events?agent=ub-claude', headers=h), timeout=5)
    evs = []
    for raw in sse:
        line = raw.decode().strip()
        if line.startswith('data: '): evs.append(json.loads(line[6:]))
        if evs: break
    sse.close()
    mark(evs and evs[0]['type'] == 'agents' and [a['id'] for a in evs[0]['agents']] == ['ua-claude'], 'A 的 SSE 拿 B 的 agent：只收到自己的清單')
    code, b = req('/api/agents', 'bearer'); ids = sorted(a['id'] for a in json.loads(b)['agents'])
    mark(ids == ['ua-claude', 'ub-claude'], '本機 Bearer 看得到全部（測試用）')
    mark(req('/api/agents/ua-claude/send', 'bearer', {'text': 'hi'}, as_='b@example.com')[0] == 404, 'Bearer 扮成 B 也用不了 A 的 agent')
    # 子程序的 HOME／cwd：用假程式記下來
    req('/api/agents/ua-claude/send', 'a@example.com', {'text': 'hi'}); req('/api/agents/ub-claude/send', 'b@example.com', {'text': 'hi'})
    _iso.until(lambda: len(set(_iso.read(f'{T}/seen').split())) >= 2)
    seen = set(open(f'{T}/seen').read().splitlines()) if os.path.exists(f'{T}/seen') else set()
    mark(f'{HOME_A}|{HOME_A}' in seen, f'A 的 agent 子程序 HOME＝cwd＝{HOME_A}')
    mark(f'{HOME_B}|{HOME_B}/work' in seen, 'B 的 agent 子程序 HOME＝B 的家目錄、cwd＝家目錄/work')

    # ── 使用者自己管理 agent：改名、新增（Claude Code／Codex，每人最多 2）、刪除（至少留一個） ──
    mark(req('/api/me/agents/rename', 'a@example.com', {'id': 'ub-claude', 'name': '偷改'})[0] == 404, 'A 改 B 的 agent 名字 → 404')
    code, b = req('/api/me/agents/rename', 'a@example.com', {'id': 'ua-claude', 'name': 'A 的新名字'}); d = json.loads(b)
    mark(code == 200 and [x['name'] for x in d['agents'] if x['id'] == 'ua-claude'] == ['A 的新名字'], f'A 改自己 agent 的名字立即生效（{code}）')
    saved = json.load(open(f'{T}/data/users.json'))
    mark(next(x for x in saved if x['email'].lower() == 'a@example.com')['agents'][0]['name'] == 'A 的新名字' and len(saved) == 4, '改名寫進 data/users.json，被跳過的帳號（c、d）原樣保留')
    mark(req('/api/me/agents/rename', 'a@example.com', {'id': 'ua-claude', 'name': ''})[0] == 400, '空名字 → 400')
    code, b = req('/api/me/agents/create', 'a@example.com', {'provider': 'codex', 'name': 'A 的 Codex', 'bin': FAKE}); d = json.loads(b)
    mark(code == 200 and d.get('id') == 'a-codex' and [x['id'] for x in d['agents']] == ['ua-claude', 'a-codex'] and d['self']['left'] == 0, f'A 新增一個 Codex → id a-codex、剩餘額度 0（{code} {b[:120]}）')
    code, b = req('/api/me/agents/create', 'a@example.com', {'provider': 'claude', 'bin': FAKE})
    mark(code == 400 and '最多' in json.loads(b).get('error', ''), '第三個被擋：每人最多 2 個')
    mark(req('/api/me/agents/create', 'b@example.com', {'provider': 'gemini', 'bin': FAKE})[0] == 400, '不認得的類型 → 400')
    mark(req('/api/me/agents/create', 'b@example.com', {'provider': 'codex', 'bin': f'{T}/no-such-bin'})[0] == 400, '執行檔不存在 → 400（服務帳號的家目錄會檢查）')
    code, b = req('/api/agents', 'b@example.com'); mark([x['id'] for x in json.loads(b)['agents']] == ['ub-claude'], 'B 看不到 A 新建的 agent')
    code, b = req('/api/agents', 'a@example.com'); d = json.loads(b)
    mark(sorted(d['self']['own']) == ['a-codex', 'ua-claude'] and d['self']['max'] == 2 and d['self']['left'] == 0, '/api/agents 帶 self.own 與上限')
    # 回歸：瀏覽器正開著新 agent 的 SSE 時刪掉它，服務不能崩
    import threading
    def sse_hold():
        try:
            with urllib.request.urlopen(urllib.request.Request(B + '/api/events?agent=a-codex', headers={'Cookie': cookie('a@example.com')}), timeout=15) as f:
                for _ in f: pass
        except Exception: pass
    th = threading.Thread(target=sse_hold, daemon=True); th.start(); time.sleep(0.8)
    code, b = req('/api/me/agents/delete', 'a@example.com', {'id': 'a-codex'}); d = json.loads(b)
    time.sleep(1)
    try: alive = urllib.request.urlopen(B + '/healthz', timeout=3).status == 200
    except Exception: alive = False
    mark(alive and srv.poll() is None, '刪掉正被瀏覽器開著（SSE）的 agent，服務還活著')
    mark(code == 200 and [x['id'] for x in d['agents']] == ['ua-claude'] and d['self']['left'] == 1, '刪掉自己新建的 agent，額度回來')
    mark(req('/api/me/agents/delete', 'a@example.com', {'id': 'ua-claude'})[0] == 400, '最後一個不能刪（否則帳號進不來）')
    mark(req('/api/me/agents/delete', 'b@example.com', {'id': 'ua-claude'})[0] == 404, 'B 刪不了 A 的 agent → 404')
    _iso.until(lambda: _iso.read(f'{T}/data/usage.jsonl').count('"self"') >= 3)
    us = [json.loads(l) for l in open(f'{T}/data/usage.jsonl') if '"self"' in l]
    mark([u['action'] for u in us] == ['rename', 'create', 'delete'] and us[1].get('provider') == 'codex', f'紀錄有改名／新增／刪除三筆（{[u.get("action") for u in us]}）')
finally:
    srv.terminate(); srv.wait(5)
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
