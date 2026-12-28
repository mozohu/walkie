"""右上角選單的訂閱用量。
用假的 claude（-p /usage 吐固定文字）與假的 codex app-server（回 account/rateLimits/read）驗：
解析、重設時間格式、60 秒快取與 ?fresh=1、別人的 agent 查不到、查失敗的回應、選單有接上。
另起測試實例（埠 3953、暫存目錄），不碰正式服務。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/usage_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, datetime, hashlib, hmac, json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3953; B = f'http://127.0.0.1:{PORT}'
SECRET = 'u' * 40; TOKEN = 'k' * 24
T = tempfile.mkdtemp(prefix='aw-usage-')
for h in ('home-a', 'home-b', 'home-c'): os.makedirs(f'{T}/{h}')
TZ = datetime.timezone(datetime.timedelta(hours=8))          # 測試用 DISPLAY_TZ=Asia/Taipei
today = datetime.datetime.now(TZ)
far = (today + datetime.timedelta(days=3)).replace(hour=20, minute=0, second=0, microsecond=0)   # 一定不是今天
MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][far.month - 1]
USAGE_TEXT = ('You are currently using your subscription to power your Claude Code usage\n\n'
              'Current session: 47% used · resets 7:49pm (Asia/Taipei)\n'
              f'Current week (all models): 81% used · day 6 of 7 · resets {MON} {far.day}, 8pm (Asia/Taipei)\n'
              f'Current week (Fable): 0% used · resets {MON} {far.day}, 8pm (Asia/Taipei)\n')
ULTRA_TEXT = ('You are currently using your subscription to power your Claude Code usage\n\n'      #Claude Ultra：沒有 5 小時
              f'Current week (all models): 55% used · day 6 of 7 · resets {MON} {far.day}, 8pm (Asia/Taipei)\n'
              f'Current week (Fable): 2% used · resets {MON} {far.day}, 8pm (Asia/Taipei)\n')
UL = f'{T}/ultra-claude.py'
open(UL, 'w').write(f'''#!/usr/bin/env python3
import json
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": {json.dumps(ULTRA_TEXT)}}}))
''')
CL = f'{T}/fake-claude.py'
open(CL, 'w').write(f'''#!/usr/bin/env python3
import json, sys, time
if '/usage' in sys.argv:
    open({json.dumps(T + '/claude-calls')}, 'a').write('x')
    print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": {json.dumps(USAGE_TEXT)}}}))
else:
    time.sleep(300)
''')
FIVE_AT = int(time.time()) + 3600; WEEK_AT = int(far.timestamp())
CX = f'{T}/fake-codex.py'
open(CX, 'w').write(f'''#!/usr/bin/env python3
import json, sys
open({json.dumps(T + '/codex-calls')}, 'a').write('x')
for line in sys.stdin:
    m = json.loads(line)
    if m.get('method') == 'initialize':
        print(json.dumps({{"id": m["id"], "result": {{"userAgent": "fake"}}}}), flush=True)
    elif m.get('method') == 'account/rateLimits/read':
        print(json.dumps({{"id": m["id"], "result": {{"rateLimits": {{"primary": {{"usedPercent": 12.6, "windowDurationMins": 300, "resetsAt": {FIVE_AT}}},
            "secondary": {{"usedPercent": 93, "windowDurationMins": 10080, "resetsAt": {WEEK_AT}}}, "planType": "plus"}}}}}}), flush=True)
''')
BAD = f'{T}/bad-claude.sh'; open(BAD, 'w').write('#!/bin/sh\necho "Invalid API key" >&2\nexit 1\n')
for f in (CL, CX, BAD, UL): os.chmod(f, 0o755)
A, Bm = 'a@example.com', 'b@example.com'
json.dump([{'email': A, 'home': f'{T}/home-a', 'agents': [
              {'id': 'ac', 'name': 'A Claude', 'provider': 'claude', 'bin': CL},
              {'id': 'ax', 'name': 'A Codex', 'provider': 'codex', 'bin': CX}]},
           {'email': 'c@example.com', 'home': f'{T}/home-c', 'agents': [{'id': 'cu', 'name': 'C Ultra', 'provider': 'claude', 'bin': UL}]},
           {'email': Bm, 'home': f'{T}/home-b', 'agents': [{'id': 'bc', 'name': 'B Claude', 'provider': 'claude', 'bin': BAD}]}],
          open(f'{T}/users.json', 'w'))
for f in os.listdir(SRC):
    if f.endswith('.mjs'): shutil.copy(os.path.join(SRC, f), T)
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'USERS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', ADMIN_EMAILS=A,
           DISPLAY_TZ='Asia/Taipei', GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def get(path, who=A):
    r = urllib.request.Request(B + path, headers={'Cookie': cookie(who)})
    try:
        with urllib.request.urlopen(r, timeout=40) as x: return x.status, json.loads(x.read() or b'{}')
    except urllib.error.HTTPError as e: return e.code, {}
def calls(n): return len(open(f'{T}/{n}-calls').read()) if os.path.exists(f'{T}/{n}-calls') else 0
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
try:
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); break
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)
    farlabel = f'{far.month}/{far.day} 20:00'

    s, d = get('/api/agents/ac/usage')
    mark(s == 200 and d.get('provider') == 'claude', 'Claude agent 查得到', d)
    mark(d.get('five', {}).get('pct') == 47 and d['five'].get('resets') == '19:49', '5 小時 47%、今天的重設只寫 19:49', d.get('five'))
    mark(d.get('week', {}).get('pct') == 81 and d['week'].get('resets') == farlabel, f'本週 81%、別天寫 {farlabel}', d.get('week'))
    mark(len(d.get('other', [])) == 1 and d['other'][0].get('label') == 'Fable', '各模型的週額度放在 other', d.get('other'))
    s, d2 = get('/api/agents/ac/usage')
    mark(calls('claude') == 1 and d2.get('at') == d.get('at'), '60 秒內再查吃快取（claude 只跑一次）', calls('claude'))
    s, d3 = get('/api/agents/ac/usage?fresh=1')
    mark(calls('claude') == 2 and d3.get('at', 0) >= d.get('at', 0), '?fresh=1 強制重查', calls('claude'))

    s, d = get('/api/agents/ax/usage')
    mark(s == 200 and d.get('provider') == 'codex', 'Codex agent 查得到', d)
    mark(d.get('five', {}).get('pct') == 12.6 and d.get('week', {}).get('pct') == 93, 'Codex：primary＝5 小時、secondary＝每週', d)
    mark(d.get('week', {}).get('resets') == farlabel, 'Codex 的 resetsAt（秒）轉成同樣的寫法', d.get('week'))
    mark(calls('codex') == 1, 'Codex 是一次性程序，查完就結束', calls('codex'))

    s, _ = get('/api/agents/bc/usage', who=A)
    mark(s == 404, '別人的 agent 查不到（404）')
    s, d = get('/api/agents/bc/usage', who=Bm)
    mark(s == 200 and d.get('error') and not d.get('five'), 'CLI 失敗：回 error、不回數字', d)
    s, d4 = get('/api/agents/bc/usage', who=Bm)
    mark('Invalid' in str(d4.get('error')) and d4.get('at') != d.get('at'), '查失敗不進快取，下次會重查', (d.get('at'), d4.get('at')))

    s, d = get('/api/agents/cu/usage', who='c@example.com')
    mark(s == 200 and d.get('five') is None and d.get('week', {}).get('pct') == 55, '沒有 5 小時的方案：five 是空的、本週照讀（新格式）', d)

    html = urllib.request.urlopen(B + '/').read().decode()
    mark("$('#u5Row').hidden = noFive" in html and 'usageNoFive' in html, '沒有 5 小時資料就隱藏那一列')
    mark('id="u5Row"' in html and 'id="u7Row"' in html, '選單有 5 小時、本週兩行')
    mark("loadUsage(false)" in html and "act === 'usage'" in html, '選單打開會查、點那兩行會重查')
    mark("'tab-week'" in html and 'function loadTabWeekUsage()' in html and 'row(d?.five), week = row(d?.week)' in html,
         '每個 agent 頁籤下方會讀同一支 API 的 5 小時／本週額度並畫細線')
finally:
    srv.terminate(); srv.wait(10)
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)}/{len(res)} 過')
sys.exit(0 if all(res) else 1)
