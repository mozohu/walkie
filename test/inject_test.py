"""補充說明（turn 跑到一半把話插進去）的隔離測試。

驗三件事：跑到一半送 inject 會直接寫進子程序的 stdin、不開新的一輪；
沒跑的時候 inject 當一般送出；所有 Claude agent 都必須支援即時插入。
另起測試實例（埠 3968、暫存目錄），不碰正式服務，agent 的 bin 是假程式。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I ~/agent-web/test/inject_test.py
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3968; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-inject-')
SECRET = 'x' * 40; TOKEN = 't' * 24; EMAIL = 'a@example.com'
# 假 claude：吐一個 init 事件讓 session 成立，然後只把收到的每一行記下來、永遠不回 result
#            → 伺服器會一直認為這一輪還在跑，正好用來測「跑到一半插話」
FAKE = os.path.join(T, 'fake-claude.sh')
open(FAKE, 'w').write(
    '#!/bin/sh\n'
    'printf \'{"type":"system","subtype":"init","session_id":"S-TEST"}\\n\'\n'
    'while IFS= read -r line; do printf \'%s\\n\' "$line" >> "' + T + '/stdin.log"; done\n')
os.chmod(FAKE, 0o755)
# 假 Codex app-server：只實作握手、thread/start、turn/start、turn/steer，藉此驗證官方 steer 參數。
FAKE_CODEX = os.path.join(T, 'fake-codex.cjs')
open(FAKE_CODEX, 'w').write(
    '#!/usr/bin/env node\n'
    "const fs=require('fs'), readline=require('readline'); const log='" + T + "/codex-rpc.log';\n"
    "const out=(id,result)=>console.log(JSON.stringify({jsonrpc:'2.0',id,result}));\n"
    "readline.createInterface({input:process.stdin}).on('line', line=>{ const m=JSON.parse(line); if(!m.id)return; fs.appendFileSync(log, line+'\\n');\n"
    "if(m.method==='initialize') return out(m.id,{}); if(m.method==='thread/start') return out(m.id,{thread:{id:'thread-test'}});\n"
    "if(m.method==='turn/start'){ out(m.id,{turn:{id:'turn-test'}}); return console.log(JSON.stringify({jsonrpc:'2.0',method:'turn/started',params:{turn:{id:'turn-test'}}})); }\n"
    "if(m.method==='turn/steer') return out(m.id,{}); out(m.id,{}); });\n")
os.chmod(FAKE_CODEX, 0o755)
# 假 claude（用量上限版）：收到任何一則就回 error_kind=usage_limit_reached 的 result
LIMIT = os.path.join(T, 'fake-limit.sh')
RESET = int(time.time()) + 3600
json.dump({'type': 'system', 'subtype': 'init', 'session_id': 'S-LIMIT'}, open(f'{T}/init.json', 'w'))
json.dump({'type': 'result', 'is_error': True, 'subtype': 'error_during_execution',
           'result': 'Claude AI usage limit reached', 'error_kind': 'usage_limit_reached',
           'api_error_params': {'rate_limit_info': {'rateLimitType': 'session', 'resetsAt': RESET}}},
          open(f'{T}/limit.json', 'w'))
open(LIMIT, 'w').write('#!/bin/sh\n'
                       f'cat {T}/init.json; echo\n'
                       f'while IFS= read -r line; do cat {T}/limit.json; echo; done\n')
os.chmod(LIMIT, 0o755)
users = [{'email': EMAIL, 'home': T, 'agents': [
    {'id': 'ij-claude', 'name': '假 Claude', 'provider': 'claude', 'bin': FAKE},
    {'id': 'ij-codex', 'name': '假 Codex', 'provider': 'codex', 'bin': FAKE_CODEX},
    {'id': 'ij-limit', 'name': '假 用量上限', 'provider': 'claude', 'bin': LIMIT},
    {'id': 'ij-noinject', 'name': '假 關掉注入', 'provider': 'claude', 'bin': FAKE, 'inject': False}]}]
json.dump(users, open(os.path.join(T, 'users.json'), 'w'), ensure_ascii=False)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json',
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN,
           MAX_ACTIVE_PER_USER='9', MAX_ACTIVE_TOTAL='9')   # 這支同時開好幾個假 agent，預設上限 2 會被 429 擋掉
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def req(path, body=None):
    r = urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None,
                               {'Content-Type': 'application/json', 'Cookie': cookie(EMAIL), 'X-Agent-Web': '1'})
    try:
        with urllib.request.urlopen(r, timeout=20) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {}
def meta(agent):
    """agent 清單裡的這一支（GET /api/agents 的 meta）。"""
    _, d = req('/api/agents')
    return next((x for x in (d.get('agents') or []) if x.get('id') == agent), {})

def history(agent):
    try: 
        d = json.load(open(f'{T}/data/{agent}.history.json', encoding='utf-8'))
    except OSError:
        return []
    return d if isinstance(d, list) else (d.get('items') or [])

def stdin_log():
    try: return open(f'{T}/stdin.log', encoding='utf-8').read()
    except OSError: return ''
def codex_log():
    try: return open(f'{T}/codex-rpc.log', encoding='utf-8').read()
    except OSError: return ''
try:
    for _ in range(600):
        try: urllib.request.urlopen(f'{B}/healthz', timeout=1); break
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)

    # 1) 沒在跑的時候：直接開始跑
    st, r = req('/api/agents/ij-claude/send', {'text': 'FIRST'})
    mark(st == 200 and not r.get('injected'), '沒在跑時直接開始跑', f'{st} {r}')
    for _ in range(400):
        if 'FIRST' in stdin_log(): break
        time.sleep(0.1)
    mark('FIRST' in stdin_log(), '第一則有寫進子程序 stdin')

    # 2) 跑到一半再送：直接注入同一個 session，不排隊
    st, r = req('/api/agents/ij-claude/send', {'text': 'SECOND'})
    mark(st == 200 and r.get('injected') is True, '跑到一半送出＝直接注入', f'{st} {r}')
    for _ in range(400):
        if 'SECOND' in stdin_log(): break
        time.sleep(0.1)
    mark('SECOND' in stdin_log(), '第二則立刻寫進同一個 session 的 stdin')
    st, r = req('/api/agents/ij-claude/send', {'text': 'THIRD'})
    for _ in range(400):
        if 'THIRD' in stdin_log(): break
        time.sleep(0.1)
    mark('THIRD' in stdin_log(), '再送一則也是直接注入')
    m = meta('ij-claude')
    mark('queue' not in m and 'queueList' not in m, 'meta 不再暴露佇列控制欄位', str(m))
    mark([x for x in stdin_log().split('\n') if 'FIRST' in x or 'SECOND' in x or 'THIRD' in x] ==
         sorted([x for x in stdin_log().split('\n') if 'FIRST' in x or 'SECOND' in x or 'THIRD' in x],
                key=lambda x: ['FIRST', 'SECOND', 'THIRD'].index('FIRST' if 'FIRST' in x else 'SECOND' if 'SECOND' in x else 'THIRD')),
         '送進去的順序就是使用者送出的順序')
    mark(m.get('canInject') is True, 'claude 預設 canInject=true')

    # 3) 不再有 inject:false 的排隊逃生口，所有 Claude 都必須即時插入。
    st, r = req('/api/agents/ij-noinject/send', {'text': 'Q-FIRST'})
    st, r = req('/api/agents/ij-noinject/send', {'text': 'Q-SECOND'})
    mark(st == 200 and r.get('injected') is True, 'inject:false 舊設定也改成即時插入', str(r))
    mark(meta('ij-noinject').get('canInject') is True, '所有 Claude 都回報 canInject=true')

    # 4) 用量上限要講清楚是額度、不是憑證
    st, r = req('/api/agents/ij-limit/send', {'text': 'HELLO'})
    mark(st == 200, '用量上限那支送得出去', f'{st} {r}')
    note = None
    for _ in range(400):
        ns = [it for it in history('ij-limit') if it.get('t') == 'notice']
        if ns: note = ns[-1]; break
        time.sleep(0.1)
    txt = (note or {}).get('text', '')
    mark('5 小時額度' in txt, '認得出是 5 小時額度', txt)
    mark('不是憑證問題' in txt and '不用重新登入' in txt, '明講不是憑證問題、不用重新登入', txt)
    mark('恢復' in txt, '有寫幾點恢復', txt)

    # 5) Codex 也以 app-server turn/steer 支援即時插入。
    st, r = req('/api/agents/ij-codex/send', {'text': 'CODEX-FIRST'})
    mark(st == 200 and not r.get('injected'), 'Codex 第一則走 turn/start', str(r))
    for _ in range(400):
        if 'turn/start' in codex_log(): break
        time.sleep(0.1)
    st, r = req('/api/agents/ij-codex/send', {'text': 'CODEX-STEER'})
    mark(st == 200 and r.get('injected') is True, 'Codex 工作中送出＝即時 steer', str(r))
    for _ in range(400):
        if 'turn/steer' in codex_log(): break
        time.sleep(0.1)
    calls = [json.loads(x) for x in codex_log().splitlines() if x.strip()]
    steer = next((x for x in calls if x.get('method') == 'turn/steer'), {})
    mark(steer.get('params', {}).get('threadId') == 'thread-test' and steer.get('params', {}).get('expectedTurnId') == 'turn-test'
         and steer.get('params', {}).get('input', [{}])[-1].get('text') == 'CODEX-STEER', 'Codex steer 帶 threadId、expectedTurnId、input', str(steer))
    mark(meta('ij-codex').get('canInject') is True, 'codex 回報 canInject=true', str(meta('ij-codex').get('canInject')))
finally:
    if os.environ.get('KEEP'): print('暫存目錄保留：', T, flush=True)
    srv.terminate()
    try: srv.wait(10)
    except Exception: srv.kill()
    if not os.environ.get('KEEP'): shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)} 過 / {len(res) - sum(res)} 不過')
raise SystemExit(0 if all(res) else 1)
