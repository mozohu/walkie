"""唯讀監控角色、同時執行上限、金鑰中心、稽核（帳號設定歷史與差異）、群組同步狀態的測試。
另起測試實例（埠 3957、暫存目錄、假 agent），不碰正式服務。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/features_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, glob, hashlib, hmac, json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3957; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-feat-')
for h in ('a', 'v', 'c', 'k'): os.makedirs(f'{T}/home-{h}')
SLOW = f'{T}/slow.sh'; open(SLOW, 'w').write('#!/bin/sh\nsleep 30\n'); os.chmod(SLOW, 0o755)
SECRET = 'f' * 40; TOKEN = 'g' * 24; ADMIN = 'boss@example.com'
users = [
  {'email': 'a@example.com', 'home': f'{T}/home-a', 'groups': ['ops'], 'agents': [
    {'id': 'a1', 'name': 'A 一號', 'provider': 'claude', 'bin': SLOW}, {'id': 'a2', 'name': 'A 二號', 'provider': 'claude', 'bin': SLOW}]},
  {'email': 'v@example.com', 'home': f'{T}/home-v', 'role': 'viewer', 'agents': [{'id': 'v1', 'name': 'V', 'provider': 'claude', 'bin': SLOW}]},
  {'email': 'c@example.com', 'home': f'{T}/home-c', 'agents': [{'id': 'c1', 'name': 'C', 'provider': 'claude', 'bin': SLOW}]},
  {'email': 'k@example.com', 'home': f'{T}/home-k', 'agents': [{'id': 'k1', 'name': 'K', 'provider': 'claude', 'bin': SLOW}]},
]
json.dump(users, open(f'{T}/users.json', 'w'), ensure_ascii=False)
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(f'{SRC}/public', f'{T}/public')
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=ADMIN, KEY_ADMIN_EMAILS='k@example.com,ghost@example.com',
           GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN,
           MAX_ACTIVE_PER_USER='1', MAX_ACTIVE_TOTAL='2', AGENT_WEB_GROUPS=f'{T}/no-such-helper',
           KEY_SERVICES=json.dumps([{'name': 'kb', 'label': '知識庫：查詢'}, {'name': 'kb-write', 'label': '知識庫：寫入'}]))
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    return 'agentweb=' + p + '.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
def req(path, who=None, body=None, headers=None):
    h = {'X-Agent-Web': '1', 'Content-Type': 'application/json', **(headers or {})}
    if who == 'bearer': h['Authorization'] = 'Bearer ' + TOKEN
    elif who: h['Cookie'] = cookie(who)
    r = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(), headers=h, method='GET' if body is None else 'POST')
    try:
        with urllib.request.urlopen(r, timeout=20) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e:
        d = e.read()
        try: return e.code, json.loads(d or b'{}')
        except Exception: return e.code, {}
try:
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); break
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)
    # ── 唯讀監控 ──
    c, d = req('/api/agents', 'v@example.com')
    mark(c == 200 and d.get('viewer') is True and d.get('admin') is False, '唯讀監控帳號：viewer=true、admin=false')
    mark(req('/api/admin/overview', 'v@example.com')[0] == 200 and req('/api/admin/users', 'v@example.com')[0] == 200, '唯讀監控看得到概覽與帳號設定')
    c, d = req('/api/admin/users', 'v@example.com', {'users': users})
    mark(c == 403, '唯讀監控不能存帳號設定')
    mark(req('/api/admin/agents/a1/stop', 'v@example.com', {})[0] == 403, '唯讀監控不能控制 agent')
    mark(req('/api/admin/keys', 'v@example.com')[0] == 403, '唯讀監控看不到金鑰')
    mark(req('/api/admin/overview', 'c@example.com')[0] == 403, '一般帳號進不了管理介面')
    c, d = req('/api/admin/overview', ADMIN)
    av = next(u for u in d['users'] if u['email'] == 'a@example.com')
    mark(av['groups'] == ['ops'] and next(u for u in d['users'] if u['email'] == 'v@example.com')['role'] == 'viewer', '概覽帶出角色與群組')
    mark(d['limits'] == {'perUser': 1, 'total': 2}, f'概覽帶出上限 {d.get("limits")}')
    mark(d['groupsState']['ok'] is False and 'no-such-helper' in d['groupsState'].get('note', ''), '群組小程式不在時：記下原因、服務照常')
    # ── 同時執行上限（假 agent 睡 30 秒＝一直在工作）──
    mark(req('/api/agents/a1/send', 'a@example.com', {'text': '一'})[0] == 200, '上限：A 送第一則給 a1')
    time.sleep(0.5)
    c, d = req('/api/agents/a2/send', 'a@example.com', {'text': '二'})
    mark(c == 429 and '同時在工作' in d.get('error', ''), f'上限：每人同時 1 個 → a2 被擋：{d.get("error")}')
    mark(req('/api/agents/a1/send', 'a@example.com', {'text': '即時插入'})[0] == 200, '上限：a1 工作中仍可即時插入')
    c, d = req('/api/agents/a1/send', 'a@example.com', {'text': '再排'})
    mark(c == 200, f'上限：後續訊息也不排隊、不被擋：{d}')
    mark(req('/api/agents/v1/send', 'v@example.com', {'text': 'v'})[0] == 200, '上限：別人照樣能送（全機 2 個）')
    time.sleep(0.5)
    c, d = req('/api/agents/c1/send', 'c@example.com', {'text': 'c'})
    mark(c == 429 and '主機上同時執行' in d.get('error', ''), f'上限：全機 2 個 → 第三個人被擋：{d.get("error")}')
    for a in ('a1', 'v1'): req(f'/api/admin/agents/{a}/stop', ADMIN, {})
    c, d = req('/api/admin/events?days=1&kinds=limit', ADMIN)
    mark(len(d.get('events', [])) == 2, f'被擋的送出有記在紀錄（上限）{len(d.get("events", []))} 筆')
    # ── 金鑰中心 ──
    mark(req('/api/admin/keys', 'bearer')[0] == 403, '本機 Bearer 不能管金鑰（只有管理員本人 Google 登入）')
    c, d = req('/api/admin/keys/issue', ADMIN, {'agentId': 'A-kb', 'name': 'A 的金鑰', 'owner': 'a@example.com', 'services': ['kb'], 'role': 'agent', 'install': True})
    key = d.get('key', '')
    mark(c == 200 and key.startswith('mk_a-kb_') and d.get('installed') is True, f'發行金鑰（mk_ 開頭、代號轉小寫、放進擁有者家目錄）')
    kf = f'{T}/home-a/.config/agent-web/service-key'
    mark(os.path.exists(kf) and open(kf).read() == key and oct(os.stat(kf).st_mode & 0o777) == '0o600', '家目錄的金鑰檔內容正確、權限 600')
    kj = open(f'{T}/data/keys.json').read()
    mark(key not in kj and hashlib.sha256(key.encode()).hexdigest() in kj, '金鑰檔只存雜湊')
    def verify(token, service, proxy=False):
        h = {'Content-Type': 'application/json', 'X-Caller': 'test'}
        if proxy: h['X-Real-IP'] = '1.2.3.4'
        r = urllib.request.Request(B + '/keys/verify', data=json.dumps({'token': token, 'service': service}).encode(), headers=h, method='POST')
        try:
            with urllib.request.urlopen(r, timeout=10) as x: return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e: return e.code, {}
    c, v = verify(key, 'kb')
    mark(c == 200 and v.get('ok') and v.get('owner') == 'a@example.com' and v.get('agentId') == 'a-kb', '查驗：放行，帶出擁有者與代號')
    mark(verify(key, 'kb', proxy=True)[0] == 404, '查驗只給本機，經 nginx 來的一律 404')
    mark(verify(key, 'kb-write')[1].get('reason') == 'wrong_service', '沒有寫入服務 → wrong_service')
    mark(verify('mk_x_' + '0' * 32, 'kb')[1] == {'known': False}, '不認得的金鑰 → known:false')
    # 匯入既有金鑰：只收本機＋Bearer、只存雜湊、冪等
    old = 'legacy-' + 'z' * 40
    imp = {'by': 'test', 'keys': [{'token': old, 'agentId': 'old-abc123', 'name': '舊金鑰', 'owner': 'a@example.com', 'services': ['kb'], 'role': 'agent', 'source': 'import'}]}
    c, d = req('/keys/import', 'bearer', imp)
    mark(c == 200 and d['results'][0].get('created') is True, '匯入既有金鑰（本機 Bearer）')
    mark(req('/keys/import', 'bearer', imp)[1]['results'][0].get('created') is False, '同一把再匯入不會重複')
    mark(req('/keys/import', ADMIN, imp)[0] == 404 and req('/keys/import', 'bearer', imp, headers={'X-Real-IP': '1.2.3.4'})[0] == 404, '匯入只收本機 Bearer（cookie、經 nginx 都 404）')
    mark(verify(old, 'kb')[1].get('ok') is True and old not in open(f'{T}/data/keys.json').read(), '匯入的舊金鑰查驗放行、檔案只存雜湊')
    kid0 = next(k['id'] for k in req('/api/admin/keys', ADMIN)[1]['keys'] if k['agentId'] == 'old-abc123')
    c, d = req('/keys/update', 'bearer', {'id': kid0, 'patch': {'owner': 'c@example.com'}})
    mark(c == 200 and d['apiKey']['owner'] == 'c@example.com', '本機改擁有者')
    mark(req('/keys/update', 'bearer', {'id': kid0, 'patch': {'owner': 'nobody@example.com'}})[0] == 400, '擁有者不在帳號清單 → 擋')
    mark(req('/keys/update', ADMIN, {'id': kid0, 'patch': {'owner': ''}})[0] == 404, '本機修改只收本機 Bearer')
    c, d = req('/api/admin/keys/issue', ADMIN, {'agentId': 'system', 'services': ['kb']})
    mark(c == 400, '保留字代號不能發')
    kid = next(k['id'] for k in req('/api/admin/keys', ADMIN)[1]['keys'] if k['agentId'] == 'a-kb')
    req(f'/api/admin/keys/{kid}/revoke', ADMIN, {})
    mark(verify(key, 'kb')[1].get('reason') == 'revoked', '撤銷後立即失效')
    req(f'/api/admin/keys/{kid}/enable', ADMIN, {})
    mark(verify(key, 'kb')[1].get('ok') is True, '恢復後又能用')
    # ── 金鑰管理員（KEY_ADMIN_EMAILS）：只能管金鑰，動不了管理員本人的金鑰 ──
    K = 'k@example.com'
    c, d = req('/api/agents', K); mark(c == 200 and d.get('keyAdmin') is True and d.get('admin') is False and d.get('viewer') is False, '金鑰管理員：keyAdmin=true、admin／viewer=false')
    mark(req('/api/agents', 'c@example.com')[1].get('keyAdmin') is False and req('/api/agents', ADMIN)[1].get('keyAdmin') is True, '一般帳號 keyAdmin=false、管理員本人 true')
    mark(req('/api/admin/keys', K)[0] == 200 and req('/api/admin/keys/audit', K)[0] == 200, '金鑰管理員看得到金鑰清單與金鑰稽核')
    mark(all(req(x, K)[0] == 403 for x in ('/api/admin/overview', '/api/admin/users', '/api/admin/events?days=1', '/api/admin/ssh')), '金鑰管理員進不了概覽、帳號、紀錄、SSH')
    mark(req('/api/admin/agents/a1/stop', K, {})[0] == 403 and req('/api/admin/users', K, {'users': users})[0] == 403, '金鑰管理員不能控制 agent、不能存帳號設定')
    mark(req('/api/admin/keys', 'c@example.com')[0] == 403 and req('/api/admin/keys', 'bearer')[0] == 403, '一般帳號、本機 Bearer 仍然不能管金鑰')
    c, d = req('/api/admin/keys/issue', K, {'agentId': 'c-kb', 'name': 'C 的金鑰', 'owner': 'c@example.com', 'services': ['kb'], 'role': 'readonly', 'install': True})
    ck = d.get('key', '')
    mark(c == 200 and verify(ck, 'kb')[1].get('ok') is True and d.get('installed') is True, '金鑰管理員可以發行，並放進擁有者家目錄')
    mark(open(f'{T}/home-c/.config/agent-web/service-key').read().strip() == ck, 'C 家目錄的金鑰檔就是剛發的那把')
    ckid = next(k['id'] for k in req('/api/admin/keys', K)[1]['keys'] if k['agentId'] == 'c-kb')
    mark(req(f'/api/admin/keys/{ckid}/revoke', K, {})[0] == 200 and verify(ck, 'kb')[1].get('reason') == 'revoked', '金鑰管理員可以撤銷')
    mark(req(f'/api/admin/keys/{ckid}/update', K, {'role': 'agent'})[0] == 200, '金鑰管理員可以修改金鑰')
    c, d = req('/api/admin/keys/issue', ADMIN, {'agentId': 'boss-k', 'owner': ADMIN, 'services': ['kb'], 'role': 'admin'})
    bk = d.get('key', ''); bkid = d.get('apiKey', {}).get('id')
    mark(c == 200 and bkid, '管理員本人發一把自己名下的金鑰')
    mark(req(f'/api/admin/keys/{bkid}/revoke', K, {})[0] == 403 and verify(bk, 'kb')[1].get('ok') is True, '金鑰管理員撤銷不了管理員本人的金鑰')
    mark(req(f'/api/admin/keys/{bkid}/update', K, {'owner': K})[0] == 403, '金鑰管理員改不了管理員本人的金鑰')
    mark(req('/api/admin/keys/issue', K, {'agentId': 'fake-boss', 'owner': ADMIN, 'services': ['kb']})[0] == 403, '金鑰管理員不能發行掛在管理員名下的金鑰')
    mark(req(f'/api/admin/keys/{ckid}/update', K, {'owner': ADMIN})[0] == 403, '金鑰管理員不能把金鑰改掛到管理員名下')
    mark(req('/api/admin/keys', 'ghost@example.com')[0] in (401, 403), '名單上但不在帳號清單的人沒有金鑰權限')
    # 擁有者被移出帳號清單 → 他的金鑰一起失效；同時驗證帳號設定的歷史與差異
    c, d = req('/api/admin/users', ADMIN)
    new = [u for u in d['users'] if u['email'] != 'a@example.com']
    new[1] = dict(new[1], groups=['fm'])
    c, d = req('/api/admin/users', ADMIN, {'users': new})
    mark(c == 200, '移除 A 並改 C 的群組')
    mark(verify(key, 'kb')[1].get('reason') == 'owner_disabled', '擁有者被移除 → 金鑰 owner_disabled')
    hist = glob.glob(f'{T}/data/users-history/*.json')
    mark(len(hist) == 1 and any(u['email'] == 'a@example.com' for u in json.load(open(hist[0]))), '存檔前的版本留在 users-history')
    c, d = req('/api/admin/events?days=1&kinds=admin', ADMIN)
    ev = next((e for e in d['events'] if e.get('action') == 'users'), {})
    mark('移除帳號 a@example.com' in ev.get('diff', []) and any('群組' in x for x in ev.get('diff', [])), f'紀錄寫出改了什麼：{ev.get("diff")}')
    c, d = req('/api/admin/keys/audit', ADMIN)
    rs = [a['result'] for a in d['audit']]
    mark(all(x in rs for x in ('admin:issue', 'admin:revoke', 'ok', 'revoked', 'owner_disabled', 'wrong_service')), f'金鑰稽核有發行、撤銷、各種查驗結果')
finally:
    srv.terminate(); srv.wait(5)
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
