"""單一登入：sso_session 換本站 cookie、快取、拒絕、登出導 SSO、沒設＝關閉。
另起測試實例（埠 3951）＋假的 SSO userinfo（系統挑的空埠），不碰正式服務、不連真的 SSO。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/sso_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, http.server, json, os, shutil, subprocess, tempfile, threading, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3951; B = f'http://127.0.0.1:{PORT}'
SECRET = 's' * 40; ADMIN = 'admin@example.com'; OTHER = 'other@example.com'
T = tempfile.mkdtemp(prefix='aw-sso-')
os.makedirs(f'{T}/home'); os.makedirs(f'{T}/home-other')
# 假 SSO：只看 Cookie 標頭裡的 sso_session
WHO = {'tok-admin': ADMIN, 'tok-other': OTHER, 'tok-stranger': 'stranger@example.com'}
hits = []
class SSO(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        c = dict(x.strip().split('=', 1) for x in (self.headers.get('Cookie') or '').split(';') if '=' in x)
        v = c.get('sso_session', ''); hits.append(v)
        if v == 'tok-boom': self.send_response(502); self.end_headers(); return
        if self.path != '/sso/userinfo' or v not in WHO: self.send_response(401); self.end_headers(); return
        b = json.dumps({'email': WHO[v], 'name': 'x', 'picture': ''}).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(b)
sso = http.server.ThreadingHTTPServer(('127.0.0.1', 0), SSO); SSO_PORT = sso.server_address[1]
threading.Thread(target=sso.serve_forever, daemon=True).start()

fake = os.path.join(SRC, 'test', 'fake-agent.sh')
users = [{'email': ADMIN, 'home': f'{T}/home', 'agents': [{'id': 'sso-a', 'name': '假', 'provider': 'claude', 'bin': fake}]},
         {'email': OTHER, 'home': f'{T}/home-other', 'agents': [{'id': 'sso-b', 'name': '假二', 'provider': 'claude', 'bin': fake}]}]
json.dump(users, open(f'{T}/users.json', 'w'))
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
shutil.copytree(os.path.join(SRC, 'i18n'), os.path.join(T, 'i18n'))
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def start(sso_url):
    env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'USERS_FILE', 'SSO_USERINFO_URL', 'SSO_LOGOUT_URL', 'WEB_TOKEN')}
    env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=ADMIN,
               GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, HOME=f'{T}/home', SSO_USERINFO_URL=sso_url)
    srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); return srv
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)
    raise SystemExit('測試實例沒起來')
def stop(srv):
    srv.terminate()
    try: srv.wait(10)
    except Exception: srv.kill()
def req(path, body=None, cookie='', headers=None, xaw=True):
    h = {'Content-Type': 'application/json', **({'X-Agent-Web': '1'} if xaw else {}), **({'Cookie': cookie} if cookie else {}), **(headers or {})}
    r = urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None, h)
    try:
        with urllib.request.urlopen(r, timeout=20) as f: return f.status, json.loads(f.read() or b'{}'), f.headers
    except urllib.error.HTTPError as e:
        try: j = json.loads(e.read() or b'{}')
        except Exception: j = {}
        return e.code, j, e.headers
def own_cookie(hdrs):
    sc = hdrs.get('Set-Cookie') or ''
    return sc.split(';')[0] if sc.startswith('agentweb=') else '', sc
def google_cookie(email):   # 跟 Google 登入發的一樣（沒有 s 欄位）
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'

srv = None
try:
    # ── 沒設 SSO_USERINFO_URL：完全關閉 ──
    srv = start('')
    st, j, _ = req('/api/config', cookie='sso_session=tok-admin')
    mark(st == 200 and j.get('sso') is False, '沒設：/api/config sso=false', j)
    st, j, _ = req('/api/auth/sso', {}, cookie='sso_session=tok-admin')
    mark(st == 404, '沒設：/api/auth/sso 404', st)
    st, j, _ = req('/api/agents', cookie='sso_session=tok-admin')
    mark(st == 401, '沒設：只帶 sso_session 不能用 API', st)
    mark(not hits, '沒設：完全沒去問 SSO', hits)
    stop(srv)

    # ── 開啟 ──
    srv = start(f'http://127.0.0.1:{SSO_PORT}/sso/userinfo')
    st, j, _ = req('/api/config')
    mark(st == 200 and j.get('sso') is True and j.get('googleClientId'), '開啟：/api/config sso=true、Google 登入照舊有', j)
    st, j, _ = req('/api/auth/sso', {}, cookie='sso_session=tok-admin', xaw=False)
    mark(st == 403, '沒帶 X-Agent-Web 擋（CSRF）', st)
    st, j, _ = req('/api/auth/sso', {})
    mark(st == 401, '沒帶 sso_session 401', st)
    n0 = len(hits)
    st, j, h = req('/api/auth/sso', {}, cookie='sso_session=tok-admin')
    ck, sc = own_cookie(h)
    mark(st == 200 and j.get('email') == ADMIN and ck, 'SSO 換到本站 cookie', (st, j))
    mark('Max-Age=43200' in sc and 'HttpOnly' in sc and 'SameSite=Strict' in sc, 'SSO 換的 cookie 12 小時、HttpOnly、Strict', sc)
    st, j, _ = req('/api/agents', cookie=ck)
    mark(st == 200 and j.get('email') == ADMIN and j.get('admin'), '用換到的 cookie 進主畫面（自己的帳號、管理員）', (st, j.get('email')))
    st, j, _ = req('/api/auth/sso', {}, cookie='sso_session=tok-admin')
    mark(st == 200 and len(hits) == n0 + 1, '60 秒內同一個 sso_session 只問 SSO 一次', len(hits) - n0)
    st, j, h = req('/api/auth/sso', {}, cookie='sso_session=tok-stranger')
    mark(st == 401 and not own_cookie(h)[0], 'SSO 認得但不在本站帳號清單：401、不發 cookie', st)
    st, j, h = req('/api/auth/sso', {}, cookie='sso_session=tok-nobody')
    mark(st == 401 and not own_cookie(h)[0], 'SSO 不認得（401）：不發 cookie', st)
    n1 = len(hits)
    st, j, _ = req('/api/auth/sso', {}, cookie='sso_session=tok-boom')
    st2, j, _ = req('/api/auth/sso', {}, cookie='sso_session=tok-boom')
    mark(st == 401 and st2 == 401 and len(hits) == n1 + 2, 'SSO 5xx：當沒登入、不快取（每次都再問）', (st, st2, len(hits) - n1))
    st, j, _ = req('/api/agents', headers={'X-Auth-Email': ADMIN, 'X-Forwarded-User': ADMIN})
    mark(st == 401, '不信 X-Auth-Email 之類標頭', st)
    st, j, _ = req('/api/agents', cookie='sso_session=tok-admin')
    mark(st == 401, '一般 API 不直接收 sso_session（要先換本站 cookie）', st)
    st, j, h = req('/api/auth/sso', {}, cookie='sso_session=tok-other')
    ck2 = own_cookie(h)[0]
    st, j, _ = req('/api/agents', cookie=ck2)
    mark(st == 200 and j.get('email') == OTHER and not j.get('admin'), 'SSO 換到的是那個人自己的帳號與權限（非管理員）', (st, j.get('email'), j.get('admin')))
    # 原本的登入不受影響
    st, j, _ = req('/api/agents', cookie=google_cookie(ADMIN))
    mark(st == 200 and j.get('email') == ADMIN, 'Google 登入的 cookie 照常', st)
    # 登出
    st, j, h = req('/api/logout', {}, cookie=ck)
    mark(st == 200 and j.get('ssoLogout') == f'http://127.0.0.1:{SSO_PORT}/sso/logout' and 'Max-Age=0' in (h.get('Set-Cookie') or ''),
         'SSO 進來的登出：清本站 cookie＋回 SSO 登出網址', j)
    st, j, _ = req('/api/logout', {}, cookie=google_cookie(ADMIN))
    mark(st == 200 and 'ssoLogout' not in j, 'Google 登入的登出：不導 SSO', j)
    # 前端：主畫面與管理介面都有 SSO 嘗試
    st, _, _ = req('/api/version')
    html = urllib.request.urlopen(B + '/', timeout=10).read().decode()
    adm = urllib.request.urlopen(urllib.request.Request(B + '/admin', headers={'Cookie': ck2}), timeout=10).read().decode()
    mark("api/auth/sso" in html and 'out.ssoLogout' in html, '主畫面會先試 SSO、登出導 SSO')
    mark("api/auth/sso" in adm, '管理介面 401 時先試 SSO')
finally:
    if srv: stop(srv)
    sso.shutdown()
    shutil.rmtree(T, ignore_errors=True)
ok = sum(res); print(f'{ok} 過／{len(res) - ok} 不過')
raise SystemExit(0 if ok == len(res) else 1)
