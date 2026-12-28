"""執行權限 ask 時的核准卡片。
假 claude 每收到一則就用 can_use_tool 要求執行 Bash，把收到的回覆記下來；假 codex 每個 turn 送一個
item/commandExecution/requestApproval，把 decision 記下來。驗：ask 會出卡片、等人按；允許／拒絕／中斷各自回什麼；full 不出卡片。
另起測試實例（埠 3952、暫存目錄），不碰正式服務。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/approval_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3952; B = f'http://127.0.0.1:{PORT}'
SECRET = 'a' * 40; ME = 'me@example.com'
T = tempfile.mkdtemp(prefix='aw-approve-')
CL = f'{T}/fake-claude.cjs'
open(CL, 'w').write('''#!/usr/bin/env node
const fs = require('fs'), rl = require('readline').createInterface({ input: process.stdin });
const log = process.cwd() + '/claude-perm.log'; let n = 0, waiting = null;
const out = o => console.log(JSON.stringify(o));
out({ type: 'system', subtype: 'init', session_id: 'S-APPROVE' });
rl.on('line', line => {
  const m = JSON.parse(line);
  if (m.type === 'user') {
    waiting = 'r' + (++n);
    out({ type: 'control_request', request_id: waiting, request: { subtype: 'can_use_tool', tool_name: 'Bash',
      input: { command: 'rm -rf ./tmp/cache-' + n, description: '清暫存' } } });
  } else if (m.type === 'control_response' && m.response && m.response.request_id === waiting) {
    fs.appendFileSync(log, JSON.stringify(m.response.response) + '\\n'); waiting = null;
    out({ type: 'result', subtype: 'success', is_error: false, result: 'ok', total_cost_usd: 0, session_id: 'S-APPROVE' });
  } else if (m.type === 'control_request' && m.request && m.request.subtype === 'interrupt') {
    fs.appendFileSync(log, JSON.stringify({ interrupt: true }) + '\\n');
  }
});
''')
CX = f'{T}/fake-codex.cjs'
open(CX, 'w').write('''#!/usr/bin/env node
const fs = require('fs'), rl = require('readline').createInterface({ input: process.stdin });
const log = process.cwd() + '/codex-perm.log'; let n = 0;
const out = o => console.log(JSON.stringify({ jsonrpc: '2.0', ...o }));
rl.on('line', line => {
  const m = JSON.parse(line);
  if (m.method === 'initialize') return out({ id: m.id, result: {} });
  if (m.method === 'thread/start' || m.method === 'thread/resume') return out({ id: m.id, result: { thread: { id: 'thread-a' } } });
  if (m.method === 'turn/start') {
    n++; out({ id: m.id, result: { turn: { id: 'turn-' + n } } });
    out({ method: 'turn/started', params: { turn: { id: 'turn-' + n } } });
    return out({ id: 900 + n, method: 'item/commandExecution/requestApproval',
      params: { threadId: 'thread-a', turnId: 'turn-' + n, itemId: 'i' + n, command: 'rm -rf build-' + n, cwd: '/work', reason: '清建置' } });
  }
  if (m.method === 'turn/interrupt') { fs.appendFileSync(log, JSON.stringify({ interrupt: true }) + '\\n'); return out({ id: m.id, result: {} }); }
  if (m.id >= 900 && !m.method) {
    fs.appendFileSync(log, JSON.stringify(m.result) + '\\n');
    return out({ method: 'turn/completed', params: { turn: { id: 'turn-' + n, status: 'completed' } } });
  }
  if (m.id && m.method) out({ id: m.id, result: {} });
});
''')
for f in (CL, CX): os.chmod(f, 0o755)
H = {a: f'{T}/home-{a}' for a in ('ca', 'cf', 'xa', 'xf')}
for h in H.values(): os.makedirs(h)
json.dump([{'email': ME, 'home': f'{T}/home-ca', 'agents': [
    {'id': 'ca', 'name': 'Claude 問', 'provider': 'claude', 'bin': CL, 'cwd': H['ca']},
    {'id': 'cf', 'name': 'Claude 全開', 'provider': 'claude', 'bin': CL, 'cwd': H['cf'], 'permission': 'full'},
    {'id': 'xa', 'name': 'Codex 問', 'provider': 'codex', 'bin': CX, 'cwd': H['xa']},
    {'id': 'xf', 'name': 'Codex 全開', 'provider': 'codex', 'bin': CX, 'cwd': H['xf'], 'permission': 'full'}]}], open(f'{T}/users.json', 'w'))
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'USERS_FILE', 'AGENT_PERMISSION')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=ME,
           GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, MAX_ACTIVE_PER_USER='9', MAX_ACTIVE_TOTAL='9')
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie():
    p = base64.urlsafe_b64encode(json.dumps({'e': ME, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def post(path, body):
    r = urllib.request.Request(B + path, data=json.dumps(body).encode(), method='POST',
                               headers={'Cookie': cookie(), 'X-Agent-Web': '1', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e: return e.code, json.loads(e.read() or b'{}')
def items(a):
    r = urllib.request.Request(f'{B}/api/events?agent={a}', headers={'Cookie': cookie()})
    with urllib.request.urlopen(r, timeout=10) as x:
        for raw in x:
            line = raw.decode().strip()
            if line.startswith('data:'):
                d = json.loads(line[5:])
                if d.get('type') in ('snapshot', 'history', 'init'): return d.get('items', [])
    return []
def wait(fn, sec=8):
    end = time.time() + sec * 4      # 等到就走；機器忙時多等
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(0.2)
    return None
def idle(a):
    def st():
        with urllib.request.urlopen(urllib.request.Request(f'{B}/api/agents', headers={'Cookie': cookie()}), timeout=10) as x: return next(i for i in json.load(x)['agents'] if i['id'] == a)['status'] == 'idle'
    return wait(st)
def card(a):
    return wait(lambda: next((i for i in items(a) if i.get('t') == 'question' and i.get('approval') and not i.get('answer')), None))
def logl(h, name):
    f = f'{h}/{name}'
    return [json.loads(l) for l in open(f)] if os.path.exists(f) else []
try:
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); break
        except Exception: time.sleep(0.1)
    # Claude，ask（預設）
    post('/api/agents/ca/send', {'text': '第一則'})
    c = card('ca')
    mark(c and c['approval']['tool'] == 'Bash' and 'rm -rf ./tmp/cache-1' in c['approval']['body'], 'Claude ask：要執行 Bash 時出核准卡片，內容整份列出', c)
    mark(not logl(H['ca'], 'claude-perm.log'), '按之前 CLI 拿不到任何回覆（在等人）')
    code, _ = post('/api/agents/ca/answer', {'qid': c['qid'], 'answers': {'approve': '允許'}})
    got = wait(lambda: logl(H['ca'], 'claude-perm.log'))
    mark(code == 200 and got and got[0].get('behavior') == 'allow' and got[0].get('updatedInput', {}).get('command') == 'rm -rf ./tmp/cache-1', '按允許 → CLI 收到 allow（原本的輸入）', got)
    idle('ca'); post('/api/agents/ca/send', {'text': '第二則'})
    c = card('ca')
    post('/api/agents/ca/answer', {'qid': c['qid'], 'answers': {'approve': '拒絕'}})
    got = wait(lambda: len(logl(H['ca'], 'claude-perm.log')) >= 2 and logl(H['ca'], 'claude-perm.log'))
    mark(got and got[1].get('behavior') == 'deny', '按拒絕 → CLI 收到 deny', got)
    idle('ca'); post('/api/agents/ca/send', {'text': '第三則'})
    c = card('ca')
    code, _ = post('/api/agents/ca/interrupt', {})
    got = wait(lambda: len(logl(H['ca'], 'claude-perm.log')) >= 3 and logl(H['ca'], 'claude-perm.log'))
    mark(got and got[2].get('behavior') == 'deny', '等核准時按中斷 → 一律當拒絕', got)
    it = wait(lambda: next((i for i in items('ca') if i.get('qid') == c['qid'] and i.get('answer')), None))
    mark(it and it['answer'].get('note') == '已中斷', '卡片標成「已中斷」', it and it.get('answer'))
    # Claude，full
    post('/api/agents/cf/send', {'text': 'x'})
    got = wait(lambda: logl(H['cf'], 'claude-perm.log'))
    mark(got and got[0].get('behavior') == 'allow', 'Claude full：直接放行', got)
    mark(not any(i.get('approval') for i in items('cf')), 'Claude full：不出核准卡片')
    # Codex，ask
    post('/api/agents/xa/send', {'text': 'x'})
    c = card('xa')
    mark(c and c['approval']['tool'] == '指令' and 'rm -rf build-1' in c['approval']['body'] and c['approval']['reason'] == '清建置', 'Codex ask：出核准卡片（指令、原因）', c)
    mark(not logl(H['xa'], 'codex-perm.log'), 'Codex 按之前拿不到回覆')
    post('/api/agents/xa/answer', {'qid': c['qid'], 'answers': {'approve': '拒絕'}})
    got = wait(lambda: logl(H['xa'], 'codex-perm.log'))
    mark(got and got[0] == {'decision': 'decline'}, 'Codex 按拒絕 → decision: decline', got)
    idle('xa'); post('/api/agents/xa/send', {'text': 'y'})
    c = card('xa')
    post('/api/agents/xa/answer', {'qid': c['qid'], 'answers': {'approve': '允許'}})
    got = wait(lambda: len(logl(H['xa'], 'codex-perm.log')) >= 2 and logl(H['xa'], 'codex-perm.log'))
    mark(got and got[1] == {'decision': 'accept'}, 'Codex 按允許 → decision: accept', got)
    # Codex，full
    post('/api/agents/xf/send', {'text': 'x'})
    got = wait(lambda: logl(H['xf'], 'codex-perm.log'))
    mark(got and got[0] == {'decision': 'accept'}, 'Codex full：直接同意', got)
    mark(not any(i.get('approval') for i in items('xf')), 'Codex full：不出核准卡片')
    # 不是核准卡片的 qid 照舊報失效
    code, d = post('/api/agents/ca/answer', {'qid': 'nope', 'answers': {'approve': '允許'}})
    mark(code >= 400, '亂給的 qid 被擋', f'{code} {d}')
finally:
    srv.terminate(); srv.wait(10)
    if any(not r for r in res): print(open(f'{T}/server.log').read()[-2000:])
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)}/{len(res)} 過')
sys.exit(0 if all(res) else 1)
