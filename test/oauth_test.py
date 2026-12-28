"""外部 App 用 OAuth 連進來叫醒 agent（oauth.mjs）的隔離測試：模擬對方 App 走完註冊→同意→換權杖→MCP，
加上冒名回呼網址、PKCE 不對、授權碼／refresh 重用、過期、撤銷、沒登入、不是管理員、超出勾選範圍。
另起測試實例（埠 3973）＋假 agent，不碰正式服務。
用法：cd ~ && NODE=<node 20+> python3 ~/agent-web/test/oauth_test.py（同意頁的瀏覽器部分要 Playwright，所以不加 -I；SHOT=<目錄> 會截圖）"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, secrets, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3973; B = f'http://127.0.0.1:{PORT}'
PUB = 'https://walkie.example.com/agent-web'; CB = 'https://app.example.com/oauth/callback'
SECRET = 'a' * 40; WEB = 'w' * 24; ME = 'me@example.com'; OTHER = 'other@example.com'
T = tempfile.mkdtemp(prefix='aw-oauth-')
FAKE = f'{T}/fake-claude.sh'
open(FAKE, 'w').write('#!/bin/sh\nprintf \'{"type":"system","subtype":"init","session_id":"S"}\\n\'\n'
                      'while IFS= read -r line; do printf \'%s\\n\' "$line" >> "' + T + '/stdin.log"; done\n')
ECHO = f'{T}/echo-claude.cjs'   # 會回話的假 agent：「慢」要等 go 檔出現才回，「敗」回失敗
open(ECHO, 'w').write('''#!/usr/bin/env node
const fs = require('fs'), out = o => console.log(JSON.stringify(o));
const text = t => out({ type: 'assistant', message: { id: 'm' + Math.random(), role: 'assistant', content: [{ type: 'text', text: t }] } });
out({ type: 'system', subtype: 'init', session_id: 'S-ECHO' });
let busy = Promise.resolve();
require('readline').createInterface({ input: process.stdin }).on('line', l => { const m = JSON.parse(l); if (m.type !== 'user') return;
  const c = m.message.content, t = (typeof c === 'string' ? c : c.at(-1).text).split('\\n').at(-1);
  if (t.includes('插')) return;
  busy = busy.then(async () => { text('先看一下'); if (t.includes('慢')) while (!fs.existsSync(process.argv[1] + '.go')) await new Promise(r => setTimeout(r, 100));
    text('答：' + t); out({ type: 'result', subtype: t.includes('敗') ? 'error_during_execution' : 'success', is_error: t.includes('敗'), result: 'x', total_cost_usd: 0, session_id: 'S-ECHO' }); }); });
'''); os.chmod(ECHO, 0o755)
os.chmod(FAKE, 0o755); os.makedirs(f'{T}/home')
ag = lambda i, n, b=FAKE: {'id': i, 'name': n, 'provider': 'claude', 'bin': b, 'cwd': f'{T}/home'}
json.dump([{'email': ME, 'home': T, 'agents': [ag('one', '一號'), ag('two', '二號'), ag('broken', '壞掉', '/nonexistent/x'), ag('echo', '會回話', ECHO)]},
           {'email': OTHER, 'home': T, 'agents': [ag('theirs', '別人的')]}], open(f'{T}/users.json', 'w'))
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
for d in ('public', 'i18n'): shutil.copytree(f'{SRC}/{d}', f'{T}/{d}')
env = {k: v for k, v in os.environ.items() if not k.startswith(('CERT_', 'AGENT_SUBJECT', 'INJECT', 'OAUTH', 'SSO')) and k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'KEY_SERVICES')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=ME, MAX_ACTIVE_PER_USER='9', APP_NAME='Walkie',
           GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=WEB, PUBLIC_URL=PUB + '/')
srv = None
def start(**extra):
    global srv
    srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env={**env, **extra}, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=2); return
        except Exception: time.sleep(0.2)
def stop():
    srv.terminate()
    try: srv.wait(timeout=10)
    except Exception: srv.kill(); srv.wait()
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def http(path, data=None, headers=None, method=None, ip='1.2.3.4'):
    h = {'X-Real-IP': ip}; h.update(headers or {})
    r = urllib.request.Request(B + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=40) as x: c, hd, b = x.status, x.headers, x.read()
    except urllib.error.HTTPError as e: c, hd, b = e.code, e.headers, e.read()
    try: return c, json.loads(b) if b else None, hd
    except ValueError: return c, b.decode('utf-8', 'replace'), hd
J = {'Content-Type': 'application/json'}
def ck(email=ME):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    return f'agentweb={p}.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
def ui(path, body=None, email=ME, hdr=True):
    h = dict(J); h.update({'X-Agent-Web': '1'} if hdr else {}); h.update({'Cookie': ck(email)} if email else {})
    return http(path, json.dumps(body).encode() if body is not None else None, h)
def reg(uris=(CB,), name='Acme', ip='1.2.3.4', **kw):
    return http('/oauth/register', json.dumps({'client_name': name, 'redirect_uris': list(uris), 'grant_types': ['authorization_code', 'refresh_token'],
        'response_types': ['code'], 'token_endpoint_auth_method': 'none', **kw}).encode(), J, ip=ip)
def pkce():
    v = secrets.token_urlsafe(48); return v, base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b'=').decode()
def q(cid, ch, **kw): return {'response_type': 'code', 'client_id': cid, 'redirect_uri': CB, 'code_challenge': ch, 'code_challenge_method': 'S256', 'state': 'st-1', 'scope': 'mcp', 'resource': PUB + '/mcp', **kw}
def tok(**f): return http('/oauth/token', urllib.parse.urlencode(f).encode(), {'Content-Type': 'application/x-www-form-urlencoded'})
def code_of(r): return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(r['redirect']).query))
def connect(cid, agents=('one',), replies=False, **kw):
    v, ch = pkce(); c, r, _ = ui('/api/oauth/approve', {'params': q(cid, ch, **kw), 'agents': list(agents), 'replies': replies})
    code = code_of(r)['code']
    return code, v, tok(grant_type='authorization_code', code=code, client_id=cid, redirect_uri=CB, code_verifier=v, resource=PUB + '/mcp')
def mcp(t, method, params=None, id=1):
    m = {'jsonrpc': '2.0', 'method': method, **({'id': id} if id is not None else {}), **({'params': params} if params is not None else {})}
    return http('/mcp', json.dumps(m).encode(), {**J, 'Accept': 'application/json, text/event-stream', **({'Authorization': 'Bearer ' + t} if t else {})})
def call(t, name, args): return mcp(t, 'tools/call', {'name': name, 'arguments': args})
stdin = lambda: open(f'{T}/stdin.log', encoding='utf-8').read() if os.path.exists(f'{T}/stdin.log') else ''

try:
    # 1) 沒設定＝整組不存在
    start()
    codes = [http(p, *a)[0] for p, a in (('/oauth/authorize', ()), ('/oauth/register', (b'{}', J)), ('/mcp', (b'{}', J)), ('/.well-known/oauth-authorization-server', ()))]
    mark(codes == [404] * 4, '沒設 OAUTH_REDIRECTS：相關路徑全部 404', codes); stop()

    start(OAUTH_REDIRECTS=f'{CB},https://app2.example.com/cb', OAUTH_SENDS_PER_10MIN='4')
    # 2) 探索
    c, _, h = mcp(None, 'initialize', {}); www = h.get('WWW-Authenticate', '')
    mark(c == 401 and 'resource_metadata="https://walkie.example.com/.well-known/oauth-protected-resource/agent-web/mcp"' in www, '沒帶權杖 → 401，告訴對方去哪裡找授權伺服器', (c, www))
    c, pr, _ = http('/.well-known/oauth-protected-resource/agent-web/mcp')
    mark(c == 200 and pr['resource'] == PUB + '/mcp' and pr['authorization_servers'] == [PUB], '資源探索文件', pr)
    c, a, _ = http('/.well-known/oauth-authorization-server/agent-web')
    mark(c == 200 and a['issuer'] == PUB and a['registration_endpoint'] == PUB + '/oauth/register' and a['code_challenge_methods_supported'] == ['S256'] and 'none' in a['token_endpoint_auth_methods_supported'], '授權伺服器探索文件（支援動態註冊、PKCE）', a)
    # 3) 註冊
    c, r, _ = reg(); cid = r.get('client_id'); mark(c == 201 and cid and r['token_endpoint_auth_method'] == 'none' and 'client_secret' not in r, '動態註冊成功，不發密鑰', r)
    mark(reg(name='M」\n［假］')[1]['client_name'] == 'M 假', 'App 名稱拿掉引號與換行，不能偽造來源標示')
    bad = [reg(u)[0:2] for u in (['https://evil.example.com/cb'], [CB + '/x'], [CB + '?a=1'], [CB, 'https://evil.example.com/cb'], [], ['http://app.example.com/oauth/callback'])]
    mark(all(x[0] == 400 and x[1]['error'] == 'invalid_redirect_uri' for x in bad), '不在清單的回呼網址都不能註冊', bad)
    mark('https://evil.example.com/cb' in open(f'{T}/server.log').read(), '被拒的回呼網址有進 log（排查用）')
    # 4) 同意
    v, ch = pkce()
    c, _, h = http('/oauth/authorize?' + urllib.parse.urlencode(q(cid, ch)))
    mark(c == 200 and "frame-ancestors 'none'" in h.get('Content-Security-Policy', ''), '同意頁可開、不能被嵌進別的網站')
    qs = '/api/oauth/request?' + urllib.parse.urlencode(q(cid, ch))
    mark(ui(qs, email=None)[0] == 401, '沒登入拿不到連線內容')
    mark(ui(qs, email=OTHER)[0] == 403 and ui('/api/oauth/approve', {'params': q(cid, ch), 'agents': ['theirs']}, OTHER)[0] == 403, '不是管理員不能同意')
    local = http('/api/oauth/approve', json.dumps({'params': q(cid, ch), 'agents': ['one']}).encode(), {**J, 'X-Agent-Web': '1', 'Authorization': 'Bearer ' + WEB, 'X-Real-IP': ''})[0]
    mark(local in (401, 403), '本機 Bearer 不能代按同意', local)
    mark(ui('/api/oauth/approve', {'params': q(cid, ch), 'agents': ['one']}, hdr=False)[0] == 403, '跨站送出（沒有自訂標頭）被擋')
    c, r, _ = ui(qs); mark(c == 200 and r['app'] == 'Acme' and r['host'] == 'app.example.com' and [x['id'] for x in r['agents']] == ['one', 'two', 'broken', 'echo'], '同意頁列出自己的 agent，沒有別人的', r)
    wrong = {k: ui('/api/oauth/approve', {'params': q(cid, ch, **kw), 'agents': ['one']})[0] for k, kw in {
        'client': {'client_id': 'wc_x'}, 'proto': {'client_id': '__proto__'}, 'redirect': {'redirect_uri': 'https://app2.example.com/cb'}, 'type': {'response_type': 'token'},
        'plain': {'code_challenge_method': 'plain'}, 'nochal': {'code_challenge': ''}, 'resource': {'resource': 'https://evil.example.com/mcp'}}.items()}
    mark(set(wrong.values()) == {400}, '參數不對一律拒絕（含沒有 PKCE、回呼不是這個 App 的）', wrong)
    mark(ui('/api/oauth/approve', {'params': q(cid, ch), 'agents': []})[0] == 400 and ui('/api/oauth/approve', {'params': q(cid, ch), 'agents': ['theirs']})[0] == 400, '沒勾 agent、勾別人的 agent 都不行')
    c, r, _ = ui('/api/oauth/deny', {'params': q(cid, ch)}); d = code_of(r); mark(d == {'error': 'access_denied', 'state': 'st-1', 'iss': PUB}, '拒絕 → 帶 access_denied 回去', d)
    c, r, _ = ui('/api/oauth/approve', {'params': q(cid, ch), 'agents': ['one', 'broken', 'theirs']}); d = code_of(r)
    mark(c == 200 and r['redirect'].startswith(CB + '?') and d['state'] == 'st-1' and d['iss'] == PUB, '同意 → 帶 code 與原本的 state 回去', r)
    # 5) 換權杖
    f = dict(grant_type='authorization_code', code=d['code'], client_id=cid, redirect_uri=CB, code_verifier=v)
    c, t, h = tok(**f); at, rt = t.get('access_token'), t.get('refresh_token')
    mark(c == 200 and t['token_type'] == 'Bearer' and at and rt and t['expires_in'] == 3600 and h['Cache-Control'] == 'no-store', '換到權杖，沒要 offline_access 也給 refresh', t)
    st = open(f'{T}/data/oauth.json').read(); mark(at not in st and rt not in st and oct(os.stat(f'{T}/data/oauth.json').st_mode & 0o777) == '0o600', '磁碟上只有雜湊、權限 600')
    # 6) MCP
    c, r, _ = mcp(at, 'initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'x', 'version': '1'}})
    mark(c == 200 and r['result']['protocolVersion'] == '2025-06-18' and 'tools' in r['result']['capabilities'], 'MCP initialize', r)
    mark(mcp(at, 'initialize', {'protocolVersion': '2099-01-01'})[1]['result']['protocolVersion'] == '2025-11-25', '不認得的版本回我們支援的最新版')
    mark(mcp(at, 'notifications/initialized', id=None)[0:2] == (202, None), '通知回 202')
    mark([x['name'] for x in mcp(at, 'tools/list')[1]['result']['tools']] == ['list_agents', 'send_message'], '兩個工具')
    mark(mcp(at, 'resources/list')[1]['error']['code'] == -32601 and http('/mcp', b'{', {**J, 'Authorization': 'Bearer ' + at})[0] == 400, '不支援的方法與壞 JSON 有正確錯誤')
    mark(http('/mcp', headers={'Authorization': 'Bearer ' + at})[0] == 405, 'GET 回 405（沒有串流）')
    c, r, _ = call(at, 'list_agents', {}); ids = [x['id'] for x in json.loads(r['result']['content'][0]['text'])['agents']]
    mark(ids == ['one', 'broken'], '只看得到同意時勾的', ids)
    c, r, _ = call(at, 'send_message', {'agent': 'one', 'text': '起床了'}); time.sleep(0.6)
    mark(c == 200 and not r['result'].get('isError') and '起床了' in stdin() and '外部 App「Acme」' in stdin(), '送得到 agent，而且 agent 看得出來源是外部 App', r)
    item = [json.loads(x) for x in open(f'{T}/data/usage.jsonl', encoding='utf-8') if '"inject"' in x][-1]
    mark(item['ok'] and item['from'] == 'Acme' and item['key'].startswith('oauth:'), '用量紀錄標來源', item)
    r = call(at, 'send_message', {'agent': 'two', 'text': 'x'})[1]['result']; mark(r.get('isError') and '"x"' not in stdin(), '沒勾的 agent 送不到', r)
    r = call(at, 'send_message', {'agent': 'one', 'text': '字' * 9000})[1]['result']; mark(r.get('isError'), '超過字數上限', r)
    r = call(at, 'send_message', {'agent': 'broken', 'text': 'x'})[1]['result']; mark(r.get('isError'), '沒送達要說沒送達', r)
    call(at, 'send_message', {'agent': 'one', 'text': '第四則'}); r = call(at, 'send_message', {'agent': 'one', 'text': '第五則'})[1]['result']; time.sleep(0.4)
    mark(r.get('isError') and '第五則' not in stdin(), '10 分鐘內太多則會擋', r)
    mark(all(http(p, headers={'Authorization': 'Bearer ' + at})[0] == 401 for p in ('/api/inject/sessions', '/api/agents', '/api/admin/overview')), '這把權杖不能用在其他 API')
    # 7) 更新與重用
    c, t2, _ = tok(grant_type='refresh_token', refresh_token=rt, client_id=cid); mark(c == 200 and t2['refresh_token'] != rt and mcp(t2['access_token'], 'ping')[0] == 200, '更新權杖，refresh 換新', t2)
    mark(tok(grant_type='refresh_token', refresh_token=t2['refresh_token'], client_id='wc_x')[0] == 400, '別的 App 拿 refresh 來換不行')
    mark(tok(grant_type='refresh_token', refresh_token=rt, client_id=cid)[0] == 200, '剛換過又重試同一把（對方沒收到回應）照給')
    stop()
    p = f'{T}/data/oauth.json'; db = json.load(open(p)); g = list(db['grants'].values())[0]
    for r in g['refresh']:
        if r.get('used'): r['used'] -= 120e3
    json.dump(db, open(p, 'w')); start(OAUTH_REDIRECTS=CB)
    mark(mcp(t2['access_token'], 'ping')[0] == 200, '重啟後連線還在')
    c, r, _ = tok(grant_type='refresh_token', refresh_token=rt, client_id=cid)
    mark(c == 400 and mcp(t2['access_token'], 'ping')[0] == 401 and tok(grant_type='refresh_token', refresh_token=t2['refresh_token'], client_id=cid)[0] == 400, '舊 refresh 事後又出現 → 整條連線撤銷', r)
    code, v, (c, t, _) = connect(cid); mark(c == 200, '可以重新連線')
    c2 = tok(grant_type='authorization_code', code=code, client_id=cid, redirect_uri=CB, code_verifier=v)[0]
    mark(c2 == 400 and mcp(t['access_token'], 'ping')[0] == 401, '授權碼用第二次 → 已發的權杖也撤銷')
    v, ch = pkce(); cc = code_of(ui('/api/oauth/approve', {'params': q(cid, ch), 'agents': ['one']})[1])['code']
    f = dict(grant_type='authorization_code', code=cc, client_id=cid, redirect_uri=CB)
    mark(tok(**f, code_verifier=pkce()[0])[0] == 400 and tok(**f, code_verifier=v)[0] == 400, 'PKCE 不對就拒絕，code 也跟著作廢')
    mark(tok(grant_type='password', username='a')[1]['error'] == 'unsupported_grant_type', '其他授權方式不收')
    # 8) 管理與撤銷
    _, _, (_, t, _) = connect(cid, ('one', 'two')); _, _, (_, t3, _) = connect(cid)
    mark(mcp(t['access_token'], 'ping')[0] == 401 and mcp(t3['access_token'], 'ping')[0] == 200, '同一個 App 重新連線，舊的作廢')
    c, r, _ = ui('/api/oauth/grants'); mark(c == 200 and len(r['grants']) == 1 and r['grants'][0]['agents'] == ['一號'] and 'access' not in r['grants'][0], '已連線清單（不含權杖資料）', r)
    mark(ui('/api/oauth/grants', email=OTHER)[0] == 403, '別人看不到清單')
    ui('/api/oauth/revoke', {'id': r['grants'][0]['id']}); mark(mcp(t3['access_token'], 'ping')[0] == 401 and tok(grant_type='refresh_token', refresh_token=t3['refresh_token'], client_id=cid)[0] == 400, '按中斷 → 立即失效')
    _, _, (_, t, _) = connect(cid); c = http('/oauth/revoke', urllib.parse.urlencode({'token': t['refresh_token']}).encode(), {'Content-Type': 'application/x-www-form-urlencoded'})[0]
    mark(c == 200 and mcp(t['access_token'], 'ping')[0] == 401, '對方 App 自己中斷也會失效')
    _, _, (_, t, _) = connect(cid); stop(); db = json.load(open(p))
    for g in db['grants'].values():
        for a in g['access']: a['x'] = 1
    json.dump(db, open(p, 'w')); start(OAUTH_REDIRECTS=CB)
    c, _, h = mcp(t['access_token'], 'ping'); mark(c == 401 and 'invalid_token' in h['WWW-Authenticate'] and tok(grant_type='refresh_token', refresh_token=t['refresh_token'], client_id=cid)[0] == 200, '權杖過期 → 401，可用 refresh 續')
    stop(); start(OAUTH_REDIRECTS=CB, ADMIN_EMAILS=OTHER)
    mark(tok(grant_type='refresh_token', refresh_token=t['refresh_token'], client_id=cid)[0] == 400, '同意的人不再是管理員 → 連線失效')
    stop(); start(OAUTH_REDIRECTS='https://app2.example.com/cb'); v, ch = pkce()
    mark(ui('/api/oauth/approve', {'params': q(cid, ch), 'agents': ['one']})[0] == 400, '回呼網址從清單拿掉，已註冊的也不能再用')
    codes = [reg(['https://app2.example.com/cb'], ip='reg-flood')[0] for _ in range(22)]; mark(codes[:20] == [201] * 20 and codes[20:] == [429] * 2, '同一來源大量註冊會擋', codes)
    # 8b) 讀回覆：同意時另外勾才有
    stop(); start(OAUTH_REDIRECTS=CB, OAUTH_SENDS_PER_10MIN='50'); GO = ECHO + '.go'
    body = lambda r: json.loads(r[1]['result']['content'][0]['text'])
    names = lambda t: [x['name'] for x in mcp(t, 'tools/list')[1]['result']['tools']]
    say = lambda t, s: body(call(t, 'send_message', {'agent': 'echo', 'text': s}))
    read = lambda t, m, a='echo': call(t, 'get_reply', {'agent': a, 'message_id': m})
    _, _, (_, t0, _) = connect(reg()[1]['client_id'], ('echo',)); t0 = t0['access_token']
    r = say(t0, '嗨')
    mark('get_reply' not in names(t0) and 'message_id' not in r and 'error' in read(t0, 'x')[1], '沒勾讀回覆：沒有這個工具、不給訊息編號', r)
    time.sleep(1); cidr = reg(name='Reader')[1]['client_id']
    _, _, (_, t, _) = connect(cidr, ('echo', 'one'), True); t = t['access_token']; mark(names(t) == ['list_agents', 'send_message', 'get_reply'], '有勾：多了 get_reply')
    r = body(read(t, m := say(t, '今天幾度')['message_id'])); mark(r == {'status': 'done', 'reply': '答：今天幾度'}, '讀得到自己那則的最後回覆（不含中間過程）', r)
    mark('最後的回覆會傳給對方' in open(f'{T}/data/echo.history.json', encoding='utf-8').read() or _iso.until(lambda: '最後的回覆會傳給對方' in _iso.read(f'{T}/data/echo.history.json')), 'agent 事先知道回覆會傳出去')
    _, _, (_, tb, _) = connect(reg(name='Other')[1]['client_id'], ('echo',), True)
    mark(body(read(tb['access_token'], m))['status'] == 'not_found', '別的 App 讀不到這則')
    mark(read(t, m, 'one')[1]['result'].get('isError') and read(t, m, 'two')[1]['result'].get('isError'), '換別的 agent 來問也讀不到')
    items = lambda: json.load(open(f'{T}/data/echo.history.json', encoding='utf-8'))
    ui('/api/agents/echo/send', {'text': '主人的祕密問題'}); _iso.until(lambda: any(x['t'] == 'user' and '祕密' in x['text'] for x in items())); own = [x['id'] for x in items() if x['t'] == 'user' and '祕密' in x['text']]
    mark(own and body(read(t, own[0]))['status'] == 'not_found', '主人自己的訊息讀不到', own)
    m = say(t, '慢慢做')['message_id']; t1 = time.time(); r = body(read(t, m)); mark(r['status'] == 'working' and 18 < time.time() - t1 < 30, '還在做 → 等約 20 秒後回「還在做」', r)
    open(GO, 'w').close(); r = body(read(t, m)); mark(r.get('reply') == '答：慢慢做', '做完再問就拿得到', r); os.remove(GO)
    m = say(t, '慢一點')['message_id']; ui('/api/agents/echo/send', {'text': '主人插話'}); open(GO, 'w').close(); time.sleep(1); r = body(read(t, m)); os.remove(GO)
    mark(r['status'] == 'mixed' and 'reply' not in r, '做到一半主人插話 → 回覆不給對方', r)
    ui('/api/agents/echo/send', {'text': '主人的慢工作'}); time.sleep(0.5); m = say(t, 'App 插進來')['message_id']; open(GO, 'w').close(); time.sleep(1); r = body(read(t, m)); os.remove(GO)
    mark(r['status'] == 'mixed' and 'reply' not in r, '插進主人正在做的工作 → 回覆不給對方', r)
    r = body(read(t, say(t, '敗')['message_id'])); mark(r['status'] == 'failed' and 'reply' not in r, '做失敗 → 說沒做完，不給內容', r)
    m = say(t, '重啟前')['message_id']; time.sleep(3); stop(); start(OAUTH_REDIRECTS=CB); mark(body(read(t, m)).get('reply') == '答：重啟前', '服務重啟後還讀得到')
    mark([g['replies'] for g in ui('/api/oauth/grants')[1]['grants'] if g['app'] == 'Reader'] == [True], '已連線清單看得出能不能讀回覆')
    stop(); open(p, 'w').write('{壞'); start(OAUTH_REDIRECTS=CB)
    mark(http('/mcp', b'{}', J)[0] == 404 and open(p).read() == '{壞', '資料檔壞掉：OAuth 不啟用、不覆寫，其他功能照常'); os.remove(p); stop()

    # 9) 同意頁（瀏覽器）
    try: from playwright.sync_api import sync_playwright
    except ImportError: sync_playwright = None; print('（沒有 playwright，跳過瀏覽器部分）')
    if sync_playwright:
        start(OAUTH_REDIRECTS=CB); cid = reg()[1]['client_id']; v, ch = pkce(); shot = os.environ.get('SHOT')
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            for lang, al in (('zh-Hant', 'zh-TW'), ('en', 'en-US')):
                c = b.new_context(viewport={'width': 390, 'height': 844}, locale=al, extra_http_headers={'Accept-Language': al})
                pg = c.new_page(); errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
                pg.route('https://accounts.google.com/**', lambda r: r.abort()); pg.route('https://app.example.com/**', lambda r: r.fulfill(body='back'))
                u = B + '/oauth/authorize?' + urllib.parse.urlencode(q(cid, ch))
                pg.goto(u); pg.wait_for_selector('#login:not([hidden])'); mark(pg.locator('#ask').is_hidden(), f'{lang}：沒登入先出現登入，看不到連線內容')
                c.add_cookies([{'name': 'agentweb', 'value': ck().split('=', 1)[1], 'url': B, 'sameSite': 'Strict'}])
                # 從別的網站跳過來（SameSite=Strict 的 cookie 不會跟著導覽走）
                pg.route('https://start.example.org/**', lambda r: r.fulfill(content_type='text/html', body=f'<a id=go href="{u.replace("&", "&amp;")}">go</a>'))
                pg.goto('https://start.example.org/'); pg.click('#go'); pg.wait_for_selector('#ask:not([hidden])')
                txt = pg.inner_text('main'); mark('Acme' in txt and 'app.example.com' in txt and pg.locator('#askAgents input:checked').count() == 4 and not errs and not pg.locator('#replies').is_checked(), f'{lang}：從別的網站跳來、已登入 → 直接看到同意頁', (txt, errs))
                if lang == 'en': import re; mark(not re.search(r'[㐀-鿿]', txt.replace('一號', '').replace('二號', '').replace('壞掉', '').replace('會回話', '')), '英文沒有中文殘留', txt)
                if shot: pg.screenshot(path=f'{shot}/consent-{lang}.png', full_page=True)
                for i in pg.locator('#askAgents input').all(): i.uncheck()
                mark(pg.locator('#ok').is_disabled(), f'{lang}：全部沒勾不能按同意'); pg.locator('#askAgents input').first.check()
                pg.click('#ok'); pg.wait_for_url('https://app.example.com/**'); d = code_of({'redirect': pg.url})
                mark(tok(grant_type='authorization_code', code=d['code'], client_id=cid, redirect_uri=CB, code_verifier=v)[0] == 200, f'{lang}：按同意 → 回到對方、code 換得到權杖')
                pg.goto(B + '/oauth/apps'); pg.wait_for_selector('#appList button'); 
                if shot: pg.screenshot(path=f'{shot}/apps-{lang}.png', full_page=True)
                pg.click('#appList button'); pg.wait_for_selector('#appList .muted.row'); mark(ui('/api/oauth/grants')[1]['grants'] == [], f'{lang}：清單按中斷')
                c.close()
            b.close()
finally:
    if srv and srv.poll() is None: stop()
    if all(res) and not sys.exc_info()[0]: shutil.rmtree(T, ignore_errors=True)
    else: print('暫存：', T)
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過'); sys.exit(0 if all(res) else 1)
