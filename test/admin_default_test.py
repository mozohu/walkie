"""ADMIN_EMAILS 沒設的時候誰是管理員。
規則：帳號清單的第一個人是管理員；有設 ADMIN_EMAILS 就只認它。舊設定（AGENTS_FILE＋ALLOWED_EMAILS）沒設 ALLOWED_EMAILS 要拒絕啟動。
另起測試實例（埠 3954、暫存目錄、假 agent），不碰正式服務。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/admin_default_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3954; B = f'http://127.0.0.1:{PORT}'
SECRET = 's' * 40; TOKEN = 't' * 24
T = tempfile.mkdtemp(prefix='aw-admdef-')
for h in ('home-a', 'home-b'): os.makedirs(f'{T}/{h}')
FAKE = f'{T}/slow.sh'; open(FAKE, 'w').write('#!/bin/sh\nsleep 300\n'); os.chmod(FAKE, 0o755)
A, Bm = 'first@example.com', 'second@example.com'
json.dump([{'email': A, 'home': f'{T}/home-a', 'agents': [{'id': 'a1', 'name': 'A', 'provider': 'claude', 'bin': FAKE}]},
           {'email': Bm, 'home': f'{T}/home-b', 'agents': [{'id': 'b1', 'name': 'B', 'provider': 'claude', 'bin': FAKE}]}],
          open(f'{T}/users.json', 'w'))
json.dump([{'id': 'l1', 'name': 'L', 'provider': 'claude', 'bin': FAKE}], open(f'{T}/agents.json', 'w'))
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))

BASE = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'ADMIN_EMAILS', 'USERS_FILE')}
BASE.update(PORT=str(PORT), HOST='127.0.0.1', SPEAK_MODEL='off', GOOGLE_CLIENT_ID='t.apps.googleusercontent.com',
            SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN, HOME=f'{T}/home-a')
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def status(path, who):
    r = urllib.request.Request(B + path, headers={'X-Agent-Web': '1', 'Cookie': cookie(who)})
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status
    except urllib.error.HTTPError as e: return e.code
srv = None
def start(n, **kv):
    """起一個實例；回傳 (有沒有起來, log)"""
    global srv
    stop()
    env = dict(BASE, DATA_DIR=f'{T}/data{n}', **kv)
    logf = f'{T}/server{n}.log'
    srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(logf, 'w'), stderr=subprocess.STDOUT)
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); return True, open(logf).read()
        except Exception:
            if srv.poll() is not None: return False, open(logf).read()
            time.sleep(0.1)
    return False, open(logf).read()
def stop():
    global srv
    if srv and srv.poll() is None: srv.terminate(); srv.wait(10)
    srv = None
try:
    ok, log = start(1, USERS_FILE='users.json')
    mark(ok, 'USERS_FILE、沒設 ADMIN_EMAILS：照樣起得來', log[-800:])
    mark('帳號清單第一個人當管理員' in log and A in log, 'log 寫出誰被當成管理員', log[-800:])
    mark(status('/api/admin/overview', A) == 200, '清單第一個人進得了管理介面')
    mark(status('/api/admin/overview', Bm) == 403, '第二個人進不了')

    ok, log = start(2, USERS_FILE='users.json', ADMIN_EMAILS=Bm)
    mark(ok, '有設 ADMIN_EMAILS：起得來', log[-800:])
    mark(status('/api/admin/overview', Bm) == 200, 'ADMIN_EMAILS 指定的人進得了管理介面')
    mark(status('/api/admin/overview', A) == 403, '有設 ADMIN_EMAILS 就不再自動認第一個人')

    ok, log = start(3, AGENTS_FILE='agents.json')
    mark(not ok, '舊設定沒設 ALLOWED_EMAILS：拒絕啟動（不再預設任何人的信箱）', log[-800:])

    ok, log = start(4, AGENTS_FILE='agents.json', ALLOWED_EMAILS=f'{A},{Bm}')
    mark(ok, '舊設定有設 ALLOWED_EMAILS：起得來', log[-800:])
    mark(status('/api/admin/overview', A) == 200 and status('/api/admin/overview', Bm) == 403, '舊設定：ALLOWED_EMAILS 第一個人是管理員')

    src = open(os.path.join(SRC, 'server.mjs'), encoding='utf8').read()
    mark('@gmail.' not in src, 'server.mjs 裡沒有寫死的 gmail 信箱')
finally:
    stop()
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)}/{len(res)} 過')
sys.exit(0 if all(res) else 1)
