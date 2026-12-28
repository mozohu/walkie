"""對話注入 API（access token）的隔離測試。

驗：沒 token／亂 token／撤銷／沒勾服務一律 401；可列出自己能注入的 session；
指定 session 送得進去（訊息真的到了子程序 stdin）；沒指定就用金鑰綁的 agent；
別人的 session 當作不存在（404）；空字串 400、超長 413。
另起測試實例（埠 3969、暫存目錄），不碰正式服務，agent 的 bin 是假程式。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I ~/agent-web/test/inject_api_test.py
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import json, os, shutil, subprocess, tempfile, threading, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3969; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-injapi-')
SECRET = 'y' * 40; TOKEN = 'w' * 24
ME, OTHER = 'me@example.com', 'other@example.com'

FAKE = os.path.join(T, 'fake-claude.sh')
open(FAKE, 'w').write(
    '#!/bin/sh\n'
    'printf \'{"type":"system","subtype":"init","session_id":"S-API"}\\n\'\n'
    'while IFS= read -r line; do printf \'%s\\n\' "$line" >> "' + T + '/stdin.log"; done\n')
os.chmod(FAKE, 0o755)
BROKEN = os.path.join(T, 'broken-claude.sh')   # 起不來的 agent
open(BROKEN, 'w').write('#!/bin/sh\nsleep 0.6\necho "boom: cannot start" >&2\nexit 1\n')
os.chmod(BROKEN, 0o755)
os.makedirs(f'{T}/home-other', exist_ok=True)
users = [{'email': ME, 'home': T, 'agents': [
            {'id': 'ia-one', 'name': '假 Claude 一號', 'provider': 'claude', 'bin': FAKE},
            {'id': 'ia-two', 'name': '假 Claude 二號', 'provider': 'claude', 'bin': FAKE},
            {'id': 'ia-broken', 'name': '起不來的', 'provider': 'claude', 'bin': BROKEN}]},
         {'email': OTHER, 'home': f'{T}/home-other', 'agents': [
            {'id': 'ia-theirs', 'name': '別人的', 'provider': 'claude', 'bin': FAKE}]}]
json.dump(users, open(os.path.join(T, 'users.json'), 'w'), ensure_ascii=False)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'KEY_SERVICES')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json',
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN,
           MAX_ACTIVE_PER_USER='9', MAX_ACTIVE_TOTAL='9',
           INJECT_PER_MIN='40', KEY_SERVICES=json.dumps([{'name': 'kb', 'label': '知識庫'}]))
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)

def call(path, body=None, token=None, method=None):
    r = urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None,
                               {'Content-Type': 'application/json'}, method=method)
    if token: r.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(r, timeout=20) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {}

def local(path, body):
    """本機金鑰管理端點（要 WEB_TOKEN）。"""
    r = urllib.request.Request(B + path, json.dumps(body).encode(),
                               {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + TOKEN})
    with urllib.request.urlopen(r, timeout=20) as f: return json.load(f)

for _ in range(600):
    try:
        urllib.request.urlopen(B + '/healthz', timeout=2); break
    except Exception: time.sleep(0.25)

# 發三把金鑰：正常、沒勾 agent-inject、已撤銷
def issue(agent_id, name, services, owner=ME, enabled=True, expires=None):
    tok = f'mk_{agent_id}_' + os.urandom(16).hex()
    local('/keys/import', {'keys': [{'token': tok, 'agentId': agent_id, 'name': name, 'owner': owner,
                                     'role': 'agent', 'services': services, 'enabled': enabled,
                                     'expiresAt': expires}], 'by': 'test'})
    return tok

ok_tok = issue('ia-one', '注入金鑰', ['agent-inject'])
rate_tok, rate2_tok = issue('ia-one', '測速率', ['agent-inject']), issue('ia-one', '測速率二', ['agent-inject'])
nosvc_tok = issue('ia-two', '沒勾服務', ['kb'])
dead_tok = issue('ia-two', '已撤銷', ['agent-inject'], enabled=False)
old_tok = issue('ia-two', '已過期', ['agent-inject'], expires=int(time.time() * 1000) - 60000)

s, d = call('/api/inject', {'text': 'x'})
mark(s == 401, '沒帶 token → 401', (s, d))
s, d = call('/api/inject', {'text': 'x'}, token='mk_nope_' + '0' * 32)
mark(s == 401 and d.get('error') == 'unknown token', '亂 token → 401 unknown token', (s, d))
s, d = call('/api/inject', {'text': 'x'}, token=nosvc_tok)
mark(s == 401 and d.get('error') == 'wrong_service', '金鑰沒勾 agent-inject → 401 wrong_service', (s, d))

s, d = call('/api/inject', {'text': 'x'}, token=dead_tok)
mark(s == 401 and d.get('error') == 'revoked', '撤銷的金鑰 → 401 revoked', (s, d))
s, d = call('/api/inject', {'text': 'x'}, token=old_tok)
mark(s == 401 and d.get('error') == 'expired', '過期的金鑰 → 401 expired', (s, d))

s, d = call('/api/inject/sessions', token=ok_tok, method='GET')
ids = sorted(x['session'] for x in (d.get('sessions') or []))
mark(s == 200 and ids == ['ia-broken', 'ia-one', 'ia-two'] and d.get('defaultSession') == 'ia-one',
     '列出自己能注入的 session（含金鑰綁定的預設）', (s, d))

s, d = call('/api/inject', {'session': 'ia-two', 'text': '指定 session 的注入', 'from': 'other'}, token=ok_tok)
mark(s == 200 and d.get('ok') and d.get('session') == 'ia-two', '指定 session 送出 → 200', (s, d))

s, d = call('/api/inject', {'text': '不指定就用金鑰綁的'}, token=ok_tok)
mark(s == 200 and d.get('session') == 'ia-one', '不指定 session → 用金鑰綁定的 agent', (s, d))

s, d = call('/api/inject', {'session': 'ia-theirs', 'text': 'x'}, token=ok_tok)
mark(s == 404, '別人的 session → 404', (s, d))
s, d = call('/api/inject', {'session': 'ia-one', 'text': '   '}, token=ok_tok)
mark(s == 400, '空白文字 → 400', (s, d))
s, d = call('/api/inject', {'session': 'ia-one', 'text': 'x' * 9000}, token=ok_tok)
mark(s == 413, '超過長度上限 → 413', (s, d))

# 訊息真的送進子程序：假 claude 把每一行 stdin 記進 stdin.log
_iso.until(lambda: '指定 session 的注入' in _iso.read(f'{T}/stdin.log') and '不指定就用金鑰綁的' in _iso.read(f'{T}/stdin.log'))
stdin_log = open(f'{T}/stdin.log', encoding='utf-8').read() if os.path.exists(f'{T}/stdin.log') else ''
mark('指定 session 的注入' in stdin_log, '訊息真的寫進了 agent 的 stdin')
mark('不指定就用金鑰綁的' in stdin_log, '預設 session 的訊息也送到了')

# 畫面用來源必須取自已驗證的金鑰綁定 agent，而不是呼叫方任填的 from。
_iso.until(lambda: '指定 session 的注入' in _iso.read(f'{T}/data/ia-two.history.json'))
hist_two = json.load(open(f'{T}/data/ia-two.history.json', encoding='utf-8'))
injected = next((x for x in hist_two if x.get('t') == 'user' and x.get('text') == '指定 session 的注入'), {})
mark(injected.get('sourceAgent') == 'ia-one', '注入訊息紀錄已標示金鑰 agent（不信任 from）', injected)

# 沒送達不可以回 200：開新一輪失敗、以及啟動途中插話失敗，兩條路都要回 503
out = {}
def broken(n): out[n] = call('/api/inject', {'session': 'ia-broken', 'text': f'送不到 {n}', 'from': 'other'}, token=ok_tok)
t1 = threading.Thread(target=broken, args=(1,)); t1.start(); time.sleep(0.25)
t2 = threading.Thread(target=broken, args=(2,)); t2.start(); t1.join(); t2.join()
for n, what in ((1, 'agent 起不來'), (2, '啟動途中插話、agent 起不來')):
    s, d = out[n]
    mark(s == 503 and d.get('ok') is False and 'boom' in str(d.get('error')), f'{what} → 503 並帶原因', (s, d))
use = [json.loads(l) for l in open(f'{T}/data/usage.jsonl', encoding='utf-8')]
bad = [u for u in use if u.get('k') == 'inject' and u.get('agent') == 'ia-broken']
mark(len(bad) == 2 and not any(u['ok'] for u in bad), '沒送達的用量紀錄記成失敗', bad)

# 稽核：keyStore 有記、usage 有記
audit = open(f'{T}/data/key-audit.jsonl', encoding='utf-8').read() if os.path.exists(f'{T}/data/key-audit.jsonl') else ''
mark('agent-inject' in audit, '金鑰稽核有記下 agent-inject 的使用')

# 速率限制：有效的金鑰照每分鐘次數擋，換一把不受影響；亂試的金鑰照 IP 擋
codes = [call('/api/inject/sessions', token=rate_tok)[0] for _ in range(42)]
mark(codes[:40] == [200] * 40 and codes[40:] == [429] * 2, '同一把金鑰超過 INJECT_PER_MIN → 429', codes)
mark(call('/api/inject/sessions', token=rate2_tok)[0] == 200, '別把金鑰不受影響')
codes = [call('/api/inject/sessions', token='mk_x_' + os.urandom(16).hex())[0] for _ in range(32)]
mark(codes[0] == 401 and codes[-1] == 429, '一直試不認得的金鑰 → 429', codes)

srv.terminate()
try: srv.wait(timeout=10)
except Exception: srv.kill()
print(f"\n{sum(res)}／{len(res)} 過")
if not all(res): print('server.log：\n' + open(f'{T}/server.log', encoding='utf-8').read()[-3000:])
shutil.rmtree(T, ignore_errors=True)
raise SystemExit(0 if all(res) else 1)
