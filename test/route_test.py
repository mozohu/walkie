"""自動分派（決策模型路由）的測試：去憑證、門檻、預設路徑、紀錄、改派、權限邊界與畫面。
另起測試實例（埠 3976）與假的決策模型（埠 3988），暫存目錄，不碰正式服務。需要 playwright，不要加 -I。
用法：cd /tmp && NODE=<node 20+ 路徑> python3 <程式目錄>/test/route_test.py
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import http.server, base64, hashlib, hmac, json, os, shutil, subprocess, tempfile, threading, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3976; JPORT = 3988; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-route-')
SECRET = 'x' * 40; TOKEN = 't' * 24; EMAIL = 'a@example.com'
# 假 claude：每則訊息回一段「done:<session>:<內容>」再結束這一輪；內容有 HOLD:<名字> 的先回「start」，等 <T>/release-<名字> 出現才回完
FAKE = os.path.join(T, 'fake-claude.py')
open(FAKE, 'w').write('''#!/usr/bin/env python3
import json, os, sys, time
T = %r
a = sys.argv[1:]
sid = a[a.index('--resume') + 1] if '--resume' in a else a[a.index('--session-id') + 1]
open(T + '/spawn.log', 'a').write(json.dumps({'sid': sid, 'resume': '--resume' in a, 'pid': os.getpid()}) + '\\n')
def out(o): sys.stdout.write(json.dumps(o) + '\\n'); sys.stdout.flush()
out({'type': 'system', 'subtype': 'init', 'session_id': sid})
n = 0
for line in sys.stdin:
    try: m = json.loads(line)
    except Exception: continue
    if m.get('type') == 'control_response':
        out({'type': 'assistant', 'message': {'id': 'mq%%d' %% n, 'role': 'assistant', 'content': [{'type': 'text', 'text': '收到決定'}]}})
        out({'type': 'result', 'subtype': 'success', 'is_error': False, 'duration_ms': 5, 'result': 'ok', 'total_cost_usd': 0})
        continue
    if m.get('type') != 'user': continue
    c = m['message']['content']
    text = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c if x.get('type') == 'text')
    n += 1
    open(T + '/stdin.log', 'a').write(json.dumps({'sid': sid, 'text': text}, ensure_ascii=False) + '\\n')
    if 'DIE' in text.splitlines()[-1]: sys.exit(3)
    if 'ASK' in text.splitlines()[-1]:
        out({'type': 'control_request', 'request_id': 'q%%d' %% n, 'request': {'subtype': 'can_use_tool', 'tool_name': 'AskUserQuestion', 'input': {'questions': [{'question': '要哪個', 'header': '選', 'options': [{'label': '甲'}, {'label': '乙'}], 'multiSelect': False}]}}})
        continue
    if 'HOLD:' in text.splitlines()[-1]:
        name = text.split('HOLD:')[1].split()[0]
        out({'type': 'assistant', 'message': {'id': 'm%%d-s' %% n, 'role': 'assistant', 'content': [{'type': 'text', 'text': 'start:' + sid + ':' + name}]}})
        while not os.path.exists(T + '/release-' + name): time.sleep(0.05)
    out({'type': 'assistant', 'message': {'id': 'm%%d' %% n, 'role': 'assistant', 'content': [{'type': 'text', 'text': 'done:' + sid + ':' + (text.splitlines()[-1] if 'SHORT' in text else text)}]}})
    out({'type': 'result', 'subtype': 'success', 'is_error': False, 'duration_ms': 5, 'result': 'ok', 'total_cost_usd': 0})
''' % T)
os.chmod(FAKE, 0o755)
users = [{'email': EMAIL, 'home': T, 'agents': [{'id': 'cv', 'name': '假 Claude', 'provider': 'claude', 'bin': FAKE},
                                               {'id': 'cv2', 'name': '另一支', 'provider': 'claude', 'bin': FAKE}]}]
json.dump(users, open(os.path.join(T, 'users.json'), 'w'), ensure_ascii=False)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'ADMIN_EMAILS', 'BACKGROUND_DEFAULT') and not k.startswith(('PUSH_', 'TEND_', 'QUICK_', 'INJECT_', 'CERT_', 'OAUTH_', 'TODO_'))}   # 在 agent 裡跑時不要繼承正式服務的設定
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json',
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN,
           MAX_ACTIVE_PER_USER='3', MAX_ACTIVE_TOTAL='9', IDLE_RUNNER_MIN='0.1')   # 閒置 6 秒就收程序（正式預設 20 分鐘）
env.update(JUDGE_API_KEY='k' * 20, JUDGE_URL=f'http://127.0.0.1:{JPORT}/v1/evaluate', ROUTE_SKIP_SOURCES='shop')

# 假的決策模型：狀態裡有「印表」就選標題有「印表」的那件；信心、要不要主人決定、逾時都可調
J = {'conf': 0.97, 'owner': 0.0, 'mode': 'ok', 'seen': [], 'asks': []}
class Judge(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers['Content-Length']))); J['asks' if 'waits' in b['questions'] else 'seen'].append(b)
        if J['mode'] == 'slow': time.sleep(2.5)
        if J['mode'] == 'bad': self.send_response(500); self.end_headers(); return
        ans, q = {}, b['questions']
        if 'work' in q:
            c = q['work']['criteria']; k = next((k for k, v in c.items() if '印表機' in v and k != 'none'), 'none') if '印表' in b['state'] else 'none'
            ans['work'] = {'type': 'choice', 'choice': k, 'probabilities': {k: J['conf']}, 'confidence': J['conf']}
        if 'answers' in q:
            c = q['answers']['criteria']; k = next((k for k, v in c.items() if k != 'none' and J.get('ans') and J['ans'] in v), 'none'); ans['answers'] = {'type': 'choice', 'choice': k, 'probabilities': {k: 0.9}}
        for name in q:
            if name.startswith('opt'): c = q[name]['criteria']; k = next((k for k, v in c.items() if k != 'none' and v in b['state']), 'none'); ans[name] = {'type': 'choice', 'choice': k, 'probabilities': {k: 0.8}}
        if 'waits' in q: ans['waits'] = {'type': 'boolean', 'probability': 0.0 if '印表' in b['state'] else J.get('waits', 0.0)}
        if 'owner' in q: ans['owner'] = {'type': 'boolean', 'probability': J['owner']}
        d = json.dumps({'answers': ans}).encode()
        try: self.send_response(200); self.send_header('Content-Length', str(len(d))); self.end_headers(); self.wfile.write(d)
        except OSError: pass
judge_srv = http.server.ThreadingHTTPServer(('127.0.0.1', JPORT), Judge); threading.Thread(target=judge_srv.serve_forever, daemon=True).start()
def start():
    return subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
srv = start()
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
H = {'Content-Type': 'application/json', 'Cookie': cookie(EMAIL), 'X-Agent-Web': '1'}
def req(path, body=None):
    r = urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None, H)
    try:
        with urllib.request.urlopen(r, timeout=20) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {}
def meta(agent='cv'):
    _, d = req('/api/agents')
    return next((x for x in (d.get('agents') or []) if x.get('id') == agent), {})
def conv(cid, agent='cv'): return next((c for c in meta(agent).get('conversations', []) if c['id'] == cid), {})
def hist(cid, agent='cv'):
    """直接問伺服器這一串的 snapshot（記憶體裡的，不等 2 秒一次的寫檔）"""
    r = urllib.request.Request(f'{B}/api/events?agent={agent}&conversation={cid}', None, H)
    with urllib.request.urlopen(r, timeout=10) as f:
        for raw in f:
            if raw.startswith(b'data: '):
                ev = json.loads(raw[6:])
                if ev.get('type') == 'snapshot': return ev
def texts(cid, agent='cv'): return [it.get('text', '') for it in hist(cid, agent)['items'] if it.get('t') in ('user', 'text')]
def wait(fn, secs=10):
    end = time.time() + secs * 4      # 等到就走；機器忙時多等
    while time.time() < end:
        try:
            v = fn()
            if v: return v
        except Exception: pass
        time.sleep(0.1)
    return None
def release(name): open(f'{T}/release-{name}', 'w').close()
def local(path, body):
    r = urllib.request.Request(B + path, json.dumps(body).encode(), {'Content-Type': 'application/json', 'Authorization': f'Bearer {TOKEN}', 'X-Agent-Web': '1'})
    try:
        with urllib.request.urlopen(r, timeout=20) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e: return e.code, json.load(e)
def issue(agent):
    tok = f'mk_{agent}_' + os.urandom(16).hex()
    local('/keys/import', {'keys': [{'token': tok, 'agentId': agent, 'name': agent, 'owner': EMAIL, 'role': 'agent', 'services': ['agent-inject'], 'enabled': True, 'expiresAt': None}], 'by': 'test'})
    return tok
def inject(tok, text, **kw):
    r = urllib.request.Request(B + '/api/inject', json.dumps({'session': 'cv', 'text': text, **kw}).encode(), {'Content-Type': 'application/json', 'Authorization': f'Bearer {tok}'})
    try:
        with urllib.request.urlopen(r, timeout=30) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e: return e.code, json.load(e)
def stdin(): 
    try: return [json.loads(l) for l in open(f'{T}/stdin.log', encoding='utf-8')]
    except FileNotFoundError: return []
def got(part): return [x['text'] for x in stdin() if x['text'].endswith(part)]     # 附在前面的背景更新會提到別串的內容，所以只比結尾
def say(cid, text): return req('/api/agents/cv/send', {'text': text, 'conversation': cid})
def state(cid): return (conv(cid).get('work') or {}).get('state')
def act(action, **kw): return req('/api/agents/cv/conversations', {'action': action, **kw})
def routes(): return req('/api/routes')[1]['routes']
def uitems(cid): return [i for i in hist(cid)['items'] if i['t'] == 'user']
UNIT = r"""
import * as R from './route.mjs';
const out = [], ok = (c, m, x) => out.push([Boolean(c), m, x ?? null]);
const secrets = ['密碼是 hunter2pass', 'password=abc123xyz', 'Authorization: Bearer abcdefgh12345678', 'eyJhbGciOiJFUzI1NiJ9.eyJzdWIiOiJ4In0.c2ln', 'sk-proj-abcdefghijklmnop1234', 'https://bob:s3cret@host/x', 'a.b@example.com', '0912-345-678', '4111111111111111', 'mk_one_' + '0123456789abcdef'.repeat(2), '-----BEGIN ' + 'PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----', '"api_key": "zzz999yyy"', '驗證碼：839201', 'mysql -uroot -pTr0ub4dor shop', 'curl -u bob:Tr0ub4dor http://h/api', 'sshpass -p Tr0ub4dor ssh h', 'redis-cli -h h -a Tr0ub4dor ping', "mysqldump -u root -p'Tr0ub4dor' shop", 'curl --user=bob:Tr0ub4dor http://h'];      // gitleaks:allow 假的，測遮蔽用
const raw = ['hunter2pass', 'abc123xyz', 'abcdefgh12345678', 'c2ln', 'abcdefghijklmnop', 's3cret', 'a.b@', '345-678', '41111111', '0123456789abcdef', 'MIIabc', 'zzz999yyy', '839201', ...Array(6).fill('Tr0ub4dor')];
secrets.forEach((s, i) => { const r = R.redact('前面 ' + s + ' 後面'); ok(!r.includes(raw[i]), '去憑證：' + s.slice(0, 14), r); });
// 空白、換行、引號、表格、換個說法，都要蓋
const V = 'Hunter2xyz', W = 'abcdefghijklmnopqrstuvwxy';
for (const f of ['token @', 'password @', 'API KEY @', 'api_key @', 'secret key @', 'token\n@', 'password\t@', 'token `@`', 'token「@」', '| token | @ |', 'token（@）', 'PIN @', '--password @', '密碼 @', '密碼改成 @', '密碼用@', '新的密碼給你 @', 'token is @', 'password for admin is @', 'passphrase @', 'tokens: @', 'token → @', 'to\u200bken @', 'Ｔｏｋｅｎ @', 'PASSWORD="@"', 't o k e n @', 'T-O-K-E-N @', 'p a s s w o r d @', 'p  a  s  s  w  o  r  d: @', 'A P I K E Y @', 'pass word @', '密 碼 @', '驗 證 碼：@', '"password": "@"'])
  for (const v of [V, W, 'hunter']) { if (v !== V && /給你/.test(f)) continue; const r = R.redact('前面 ' + f.replace('@', v) + ' 後面'); ok(!r.includes(v) && r.startsWith('前面') , '去憑證：' + JSON.stringify(f) + ' ' + v.slice(0, 6), r); }
ok(!R.redact('t o k e n h u n 7 e r').includes('h u n'), '值也隔開寫'); ok(!R.redact('用這組 k3jx9qm2vb7tzr4w 登入').includes('k3jx9qm2'), '沒寫關鍵字的英數長字串');
const sp = '選 A B C D 其中一個，1 2 3 4 5'; ok(R.redact(sp) === sp, '沒有關鍵字的隔字照原樣', R.redact(sp));
ok(!/correct|staple/.test(R.redact('passphrase correct horse battery staple')), '好幾個字的通關語');
const plain = '第 2 輪驗收通過 app 0a1b2c3，53/53，版本 0.1.278，11:14 上線'; ok(R.redact(plain) === plain, '一般內容不被改', R.redact(plain));
ok(R.redact('字'.repeat(5000)).length === 1500, '最多 1500 字');
for (const x of ['a'.repeat(64000), 'token a1' + 'x'.repeat(60000), 'token '.repeat(12000), 'a1-'.repeat(20000)]) { const t0 = performance.now(); R.redact(x); const ms = performance.now() - t0; ok(ms < 100, '很長的訊息不會卡住服務', ms); }
for (const n of [640, 650, 655, 660, 692, 2740, 2750, 2790, 2795, 2799]) ok(!/Hun|xyz/.test(R.turnTail('前'.repeat(3000) + '密碼是 Hunter2xyz' + '後'.repeat(n))), '取結尾：截斷處落在密碼中間也不外洩', n);
ok(R.turnTail('前'.repeat(5000) + '你選哪個？').endsWith('你選哪個？') && R.turnTail('短的，你選哪個？') === '短的，你選哪個？', '取結尾：內容照舊');
ok(!/Hun/.test(R.redact('password ' + '\n'.repeat(4488) + 'Hunter2xyz')), '截斷處切到半個密碼也不外洩');
const c = [{ id: 'a', no: '12', ticket: 'f'.repeat(24), title: 'A' }, { id: 'b', no: '乙庫#7', ticket: 'e'.repeat(24), title: 'B' }, { id: 'd', no: '', ticket: 'd'.repeat(24), title: 'D' }];
ok(R.mentioned('#12 好了', c) === 'a' && R.mentioned('#120 好了', c) === null && R.mentioned('工單 #' + 'e'.repeat(24), c) === 'b', '寫明工單號');
ok(R.mentioned('#12 和 #' + 'e'.repeat(24), c) === null && R.mentioned('#', c) === null, '寫了兩張或空的 → 不猜');
ok(R.decide(null, c, false).conversation === null && R.decide({}, c, true).owner === false, '沒有答案 → 預設');
const w = (p, k = 'w0') => ({ work: { choice: k, probabilities: { [k]: p } }, owner: { probability: 0.9 } });
ok(R.decide(w(.92), c, false).conversation === 'a' && R.decide(w(.92), c, true).conversation === null && R.decide(w(.89), c, false).conversation === null, '人的門檻比 agent 高');
ok(R.decide(w(.99, 'none'), c, false).conversation === null && R.decide(w(.99, 'w9'), c, false).conversation === null, '選都不是、或不存在的選項 → 預設');
ok(R.decide(w(.9), c, false, '請主人決定').owner && !R.decide(w(.9), c, false, '已完成').owner, '要主人決定：模型和字樣都要有');
console.log(JSON.stringify(out));
"""
try:
    open(f'{T}/unit.mjs', 'w').write(UNIT)
    for o, m, x in json.loads(subprocess.run([NODE, 'unit.mjs'], cwd=T, capture_output=True, text=True, check=True).stdout): mark(o, m, x)
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    one, two, shop = issue('one'), issue('two'), issue('shop')
    req('/api/me/background', {'on': True})
    tk = act('ticket', ticket={'id': 'a' * 24, 'no': '12', 'title': '印表機找零'})[1]['id']; tk2 = act('ticket', ticket={'id': 'b' * 24, 'no': '13', 'title': '部落格文章'})[1]['id']
    # ── 預設關 ──
    d = inject(one, '印表那件修好了')[1]
    mark(d['conversation'] not in (tk, 'main') and not J['seen'] and routes() == [], '預設關：不問模型、不留紀錄、照原本進來源的背景對話')
    mark(local('/api/me/background', {'route': True})[0] == 403, '本機 Bearer 不能替人開')
    bg = req('/api/me/background', {'route': True})[1]; mark(bg['on'] and bg['route'] and bg['routeAvailable'] and not bg['tend'], '開了；背景看門不會跟著開', bg)
    base = d['conversation']
    # ── agent 的訊息 ──
    s, d = inject(one, '[甲 → 乙] 印表那件修好了，token=abcdef123456')      # gitleaks:allow 假的，測遮蔽用
    mark(d['conversation'] == tk and d.get('background'), '很確定 → 進那張工單的對話', d)
    q = J['seen'][-1]; mark('abcdef123456' not in json.dumps(q) and 'work' in q['questions'], '送出去的內容沒有憑證', q['state'])
    r = wait(lambda: routes()[0]); mark(r['why'] == 'model' and r['to'] == tk and r['confidence'] == 0.97 and 'abcdef' not in r['head'] and r['from'] == 'agent', '留紀錄：去向、信心、去憑證的摘要', r)
    g = wait(lambda: got('token=abcdef123456')[-1]); mark('不是主人本人輸入' in g, '轉過去的仍標明不是主人；真正的內容一字不少', g)      # gitleaks:allow 假的，測遮蔽用
    J['conf'] = 0.8; d = inject(one, '印表那件好像又有問題')[1]; mark(d['conversation'] == base and routes()[0]['why'] == 'unsure', '把握不夠 → 照舊', routes()[0])
    J['conf'] = 0.97; n = len(J['seen'])
    d = inject(one, '#13 寫好了，印表也好了')[1]; mark(d['conversation'] == tk2 and routes()[0]['why'] == 'named', '寫明工單號 → 直接照號碼，不看模型的去向', routes()[0])
    J['mode'] = 'slow'; t0 = time.time(); d = inject(one, '印表等太久')[1]; mark(d['conversation'] == base and time.time() - t0 < 2.3 and routes()[0]['why'] == 'failed' and wait(lambda: got('印表等太久')), '模型逾時 → 1.5 秒左右就走預設，訊息有送到', (time.time() - t0, routes()[0]))
    J['mode'] = 'bad'; d = inject(one, '印表出錯時')[1]; mark(d['conversation'] == base and wait(lambda: got('印表出錯時')), '模型出錯 → 走預設，訊息有送到')
    J['mode'] = 'ok'; n = len(J['seen'])
    d = inject(shop, '客戶買東西，印表')[1]; mark(len(J['seen']) == n and d['conversation'] not in (tk, 'main') and routes()[0]['why'] == 'skipped', '設定不送的來源：不問模型', routes()[0])
    cid = tk; inject(one, '印表明講送這裡', conversation=tk2); mark(len(J['seen']) == n and got('印表明講送這裡'), '已指定工單對話 → 照送，不問模型')
    # agent 說的話不會變成人的對話
    mark(not any(i.get('text', '').startswith(('印表', '#13', '客戶')) for i in uitems('main')), 'agent 的訊息一則都沒進主對話')
    # ── 要主人決定 ──
    J['owner'] = 0.9; d = inject(two, '[甲 → 乙] 兩個做法，請主人決定', conversation='main')[1]; two_bg = d['conversation']
    mark(two_bg != 'main' and routes()[0].get('pick') is None, '指名主對話的回報：不改去向', routes()[0])
    mark(wait(lambda: state(two_bg) == 'decision') and '兩個做法' in conv(two_bg)['work']['last'], '要主人決定 → 狀態板標「要你決定」', conv(two_bg))
    inject(two, '已經做完了', conversation='main'); mark(wait(lambda: state(two_bg) == 'done'), '後來又有新訊息、不再要決定 → 標記拿掉', conv(two_bg))
    inject(two, '#12 要主人核准才能上線', conversation='main'); mark(wait(lambda: state(tk) == 'decision') and state(two_bg) != 'decision', '寫明工單號 → 標在那張工單上，不重複算', (conv(tk), conv(two_bg)))
    mark(local('/api/agents/cv/conversations', {'action': 'answered', 'id': tk})[0] == 403 and state(tk) == 'decision', '本機 Bearer 不能替主人按已處理')
    mark(act('answered', id=tk)[0] == 200 and state(tk) == 'idle', '主人按已處理')
    J['owner'] = 0.0; wait(lambda: not any(c['status'] == 'working' for c in meta()['conversations']))
    # ── 人的訊息 ──
    n = len(J['seen']); s, d = say('main', '印表那件現在做到哪裡了呢請說明'); wait(lambda: got('印表那件現在做到哪裡了呢請說明'))
    m = uitems('main')[-1]; mark(s == 200 and 'routed' not in d and 'routed' not in m and m['text'].startswith('印表那件現在') and not any(i['text'] == m['text'] for i in uitems(tk)), '人的話：再確定也一律進主對話，不分走、沒有去向標記', (d, m))
    x = got('印表那件現在做到哪裡了呢請說明')[-1]; mark('事前準備' in x and '可能在講（把握 97%）' in x and tk in x and len(J['seen']) == n + 1 and '事前準備' not in m['text'], '事前準備：模型同時判斷在講哪張工單，附註只給主對話、畫面上沒有', x[:500])
    def said(t): wait(lambda: conv('main')['status'] == 'idle'); t0 = time.time(); say('main', t); wait(lambda: got(t)); return got(t)[-1], time.time() - t0
    x, _ = said('#12 現在怎樣了請回報一下'); mark('寫明的工單：#12' in x, '寫明工單號：直接附那張的狀態', x[:400])
    J['conf'] = 0.4; x, _ = said('印表那件大概是怎樣你覺得呢'); mark('事前準備' not in x, '把握不夠就不附'); J['conf'] = 0.97
    J['mode'] = 'slow'; x, dt = said('印表那件模型很慢的時候也要照送'); mark('事前準備' not in x and dt < 2.2, '模型超過期限：不附，訊息照送', dt); J['mode'] = 'ok'; time.sleep(2)
    wait(lambda: conv('main')['status'] == 'idle'); n = len(J['seen'])
    say('main', '/印表 這是一個斜線指令喔喔'); wait(lambda: conv('main')['status'] == 'idle')
    local('/api/agents/cv/send', {'text': '印表本機腳本送的一整句話內容', 'conversation': 'main'}); wait(lambda: conv('main')['status'] == 'idle')
    say(tk2, '印表在別的工單對話裡說的話'); mark(len(J['seen']) == n, '斜線指令、本機腳本、人在工單對話裡說的 → 不做事前準備', J['seen'][n:])
    # ── 改派（只剩 agent 的訊息）──
    mark(local('/api/agents/cv/conversations', {'action': 'route', 'conversation': 'main', 'item': m['id'], 'to': tk})[0] == 403, '本機 Bearer 不能改派')
    mark(act('route', conversation='main', item=m['id'], to=tk)[0] == 400, '沒被分派過的訊息不能改派')
    ai = next(i for i in uitems(tk) if i.get('routed') and i.get('sourceAgent'))
    mark(act('route', conversation=tk, item=ai['id'], to='main')[0] == 400, 'agent 的訊息不能改派進主對話')
    mark(act('route', conversation=tk, item=ai['id'], to=tk2)[0] == 200 and wait(lambda: any(i['text'] == ai['text'] and i.get('sourceAgent') == 'one' for i in uitems(tk2))), 'agent 的訊息改派到別張工單，來源標示還在')
    # ── 用文字問主人（沒有跳出提問卡片）──
    wq = lambda: len(J['asks'])
    def ended(text, tok=two, **k):
        c = inject(tok, text, conversation='main')[1]['conversation']; wait(lambda: any('done:' in t and text in t for t in texts(c))); wait(lambda: conv(c)['status'] == 'idle'); time.sleep(.4); return c, conv(c).get('ask')
    J['waits'] = 0.9; c, a = ended('兩個做法 A、B，你選哪個？'); mark(a and '你選哪個' in a['why'] and state(c) == 'decision', '結尾在等主人回答 → 算要你決定，寫明在問什麼', a)
    mark('你選哪個' in J['asks'][-1]['state'] and 'token' not in J['asks'][-1]['state'], '只送結尾那一段給模型判斷')
    J['ans'] = '你選哪個'; say('main', '那個就選 A 做法吧不用再問'); wait(lambda: got('那個就選 A 做法吧不用再問')); x = got('那個就選 A 做法吧不用再問')[-1]; J['ans'] = None
    mark('可能在回答「等你」的這一題（把握 90%）' in x and c in x and '你選哪個' in x and '系統沒有替他回答' in x and conv(c).get('ask'), '事前準備：認出在回答哪一題，附題目全文與對話編號；那一題沒有被系統代答', x[:600])
    wait(lambda: conv('main')['status'] == 'idle')
    J['waits'] = 0.6; mark(not ended('做完了，之後再請主人決定下一步')[1], '接著又有進展：舊的標記清掉；信心不夠就不標')
    J['waits'] = 0.9; k = wq(); mark(not ended('SHORT 全部做完')[1] and wq() == k, '沒有在問的字樣：不必問模型')
    J['mode'] = 'bad'; mark(ended('要你決定：做或不做')[1] and not ended('之後會請主人決定')[1] and not ended('目前沒有要你決定的事')[1], '模型沒回應：只認寫得很明白的')
    mark(not any(ended(t)[1] for t in ('已上線，沒有其他要你決定的事。', '百科你選「先直接讀檔」，我已轉給負責的對話。', '手機只推「要你決定」和「失敗」。', '要你決定的都問過了。')), '只是描述、已經決定過的：不算在問（誤推過的實例）')
    a = ended('前' * 150 + '。' + '這是中間的說明，' * 12 + '寫完了。要你決定：先做哪一個')[1]; mark(a and a['why'].startswith('這是中間') and a['why'].endswith('哪一個'), '寫給主人看的那段從句子開頭切', a); J['mode'] = 'ok'
    k = wq(); say('main', '這樣可以嗎？'); wait(lambda: any('done:' in t and '這樣可以嗎' in t for t in texts('main'))); time.sleep(.4); mark(wq() == k and not conv('main').get('ask'), '人自己的對話不判斷'); J['waits'] = 0.0
    # ── 關掉 ──
    req('/api/me/background', {'route': False}); n = len(J['seen']); d = inject(one, '印表關掉之後')[1]; mark(d['conversation'] == base and len(J['seen']) == n, '關掉：馬上回到原本行為')
    req('/api/me/background', {'route': True}); req('/api/me/background', {'on': False}); say('main', '印表背景分流也關掉了喔'); mark(len(J['seen']) == n and not req('/api/me/background')[1]['route'], '背景分流關著時，自動分派也不作用')
    # ── 畫面 ──
    req('/api/me/background', {'on': True}); wait(lambda: not any(c['status'] == 'working' for c in meta()['conversations']))
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch(); cx = br.new_context(viewport={'width': 390, 'height': 844}, service_workers='block', locale='zh-TW'); cx.add_cookies([{'name': 'agentweb', 'value': cookie(EMAIL).split('=', 1)[1], 'url': B}])
        g = cx.new_page(); g.set_default_timeout(8000); errs = []; g.on('pageerror', lambda e: errs.append(str(e))); g.goto(B + '/#cv'); g.wait_for_selector('#conversationBar:not([hidden])')
        g.fill('#input', '印表那件從畫面上問的一句話'); g.press('#input', 'Enter'); me = g.locator('.msg-user', has_text='印表那件從畫面上問的一句話'); me.wait_for()
        mark(wait(lambda: got('印表那件從畫面上問的一句話')) and wait(lambda: conv('main')['status'] == 'idle') and me.locator('.route-chip').count() == 0, '從畫面送的話進主對話，底下沒有「→ 某串／改派」標籤')
        if os.environ.get('SHOTS'): g.screenshot(path=os.environ['SHOTS'] + '/route-390.png')
        g.click('#workStrip'); g.locator('#workPanel summary', has_text='分派記錄').click(); g.locator('#workPanel .rt').first.wait_for(); t = g.inner_text('#workPanel'); mark('已改派' in t and '寫明工單號' in t, '分派記錄看得到原因與信心', t[-600:])
        if os.environ.get('SHOTS'): g.screenshot(path=os.environ['SHOTS'] + '/route-log-390.png')
        mark(g.evaluate('document.documentElement.scrollWidth <= innerWidth'), '390 寬沒有橫向捲動'); g.keyboard.press('Escape')
        J['owner'] = 0.9; inject(two, '這件要主人決定才行', conversation='main'); g.locator('#workStrip .n[data-k=decision]').wait_for(state='attached'); g.click('#workStrip'); mark(g.locator('#workPanel .wq:not(.grp)').count() >= 1, '要主人決定的算進「等你」', g.inner_text('#workPanel')); g.keyboard.press('Escape')
        g.click('#workStrip'); g.locator('#workPanel [aria-label^="已處理"]').click(); g.locator('#workStrip .n[data-k=decision]').wait_for(state='detached'); mark(True, '按已處理就不再算')
        mark(not errs, '沒有 JS 錯誤', errs); br.close()
    f = open(f'{T}/data/routes.jsonl').read(); mark('abcdef123456' not in f and oct(os.stat(f'{T}/data/routes.jsonl').st_mode)[-3:] == '600', '紀錄檔沒有憑證、權限 600')
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    judge_srv.shutdown()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）')
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
