"""快速回應：主對話忙的時候，一段時間沒開始回就先答一句。
主對話忙、排隊沒讀到、等核准／等回答、程序沒開、重啟中、連送多句；小模型失敗、逾時、亂講；語音會念；一則只回一次；正式回覆看得到它說過什麼。
另起測試實例（埠 3993），門檻縮成 2 秒、小模型最多 1.5 秒；agent 與小模型都是假程式。需要 playwright，不要加 -I。
用法：cd /tmp && NODE=<node 20+ 路徑> python3 <程式目錄>/test/quick_test.py；SHOTS=<目錄> 會存截圖
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, http.server, json, os, shutil, signal, subprocess, tempfile, threading, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3993; LIB = 3992; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-quick-')
SECRET = 'x' * 40; TOKEN = 't' * 24; EMAIL = 'a@example.com'
# 假 Claude：和真的一樣，讀到才回報；停在提問時後面的訊息只排隊
open(f'{T}/fake.py', 'w').write('''#!/usr/bin/env python3
import json, os, sys, time, threading, queue
T = %r; a = sys.argv[1:]; sid = a[a.index('--resume') + 1] if '--resume' in a else a[a.index('--session-id') + 1]
where = os.environ.get('AGENT_WEB_SESSION', '') + '/' + os.environ.get('AGENT_WEB_CONVERSATION', ''); ACK = '--replay-user-messages' in a and not os.path.exists(T + '/noack')
def out(o): sys.stdout.write(json.dumps(o, ensure_ascii=False) + '\\n'); sys.stdout.flush()
n = 0
def msg(*c):
    global n; n += 1; out({'type': 'assistant', 'message': {'id': 'm%%d-%%d' %% (os.getpid(), n), 'role': 'assistant', 'content': list(c)}})
def end(ok=True): out({'type': 'result', 'subtype': 'success' if ok else 'error', 'is_error': not ok, 'duration_ms': 5, 'result': 'ok', 'total_cost_usd': 0})
def seen(m):
    c = m['message']['content']; s = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c)
    open(T + '/read.log', 'a').write(json.dumps({'where': where, 's': s}, ensure_ascii=False) + '\\n')
    if ACK and m.get('uuid'): out({'type': 'user', 'uuid': m['uuid'], 'isReplay': True, 'message': m['message']})
    return s.splitlines()[-1]
q = queue.Queue(); ans = queue.Queue(); stop = threading.Event()
def rd():
    for line in sys.stdin:
        m = json.loads(line); t = m.get('type')
        if t == 'user': q.put(m)
        elif t == 'control_response': ans.put(m)
        elif t == 'control_request': stop.set()
    os._exit(0)
threading.Thread(target=rd, daemon=True).start()
out({'type': 'system', 'subtype': 'init', 'session_id': sid})
while True:
    s = seen(q.get()); stop.clear()
    if 'DIE' in s: sys.exit(3)
    if 'BAD' in s: end(False); continue
    if 'ASK' in s:
        out({'type': 'control_request', 'request_id': 'q%%d-%%d' %% (os.getpid(), n), 'request': {'subtype': 'can_use_tool', 'tool_name': 'AskUserQuestion', 'input': {'questions': [{'question': '要哪個', 'header': '選', 'options': [{'label': '甲'}, {'label': '乙'}], 'multiSelect': False}]}}}); ans.get()
    if 'CARD' in s:
        out({'type': 'control_request', 'request_id': 'c%%d-%%d' %% (os.getpid(), n), 'request': {'subtype': 'can_use_tool', 'tool_name': 'Bash', 'input': {'command': 'ls'}}}); ans.get()
    if 'HOLD' in s:
        while not os.path.exists(T + '/go') and not stop.is_set(): time.sleep(.05)
        if stop.is_set(): out({'type': 'result', 'subtype': 'error_during_execution', 'is_error': True, 'duration_ms': 5, 'total_cost_usd': 0}); time.sleep(1.5); continue
    if 'SAY ' in s:                                    # 說一段話，再執行一條指令（等測試放行才有結果）
        say, cmd = s.split('SAY ')[1].split(' RUN ')
        msg({'type': 'text', 'text': say}); msg({'type': 'tool_use', 'id': 't%%d' %% n, 'name': 'Bash', 'input': {'command': cmd}}); k = 't%%d' %% (n - 1)
        while not os.path.exists(T + '/ran'): time.sleep(.05)
        os.remove(T + '/ran'); out({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': k, 'content': 'ok'}]}})
    while not q.empty(): seen(q.get())                 # 工具做完後，讀進這一輪中間排隊的訊息
    msg({'type': 'text', 'text': '好了'}); end()
''' % T); os.chmod(f'{T}/fake.py', 0o755)
# 假小模型：mode 檔決定怎麼回；收到的內容記下來
open(f'{T}/haiku.py', 'w').write('''#!/usr/bin/env python3
import json, sys, time
T = %r
for line in sys.stdin:
    s = json.loads(line)['message']['content'][0]['text']; m = open(T + '/mode').read()
    open(T + '/haiku.log', 'a').write(json.dumps({'s': s, 'argv': sys.argv}, ensure_ascii=False) + '\\n')
    if m == 'dead': sys.exit(1)
    if m == 'slow': time.sleep(9)
    t = {'bad': '我會馬上處理好，五分鐘內給你', 'lag': '晚到的回應'}.get(m, '收到你的話，主對話還在忙，讀到後正式回你。')
    if m == 'lag': time.sleep(1)
    print(json.dumps({'type': 'result', 'is_error': False, 'result': t}, ensure_ascii=False), flush=True)
''' % T); os.chmod(f'{T}/haiku.py', 0o755)
def mode(m): open(f'{T}/mode', 'w').write(m)
mode('ok')
ag = lambda i, n: {'id': i, 'name': n, 'provider': 'claude', 'bin': f'{T}/fake.py'}
json.dump([{'email': EMAIL, 'home': T, 'agents': [{**ag('one', '甲機'), 'permission': 'ask'}, ag('two', '乙機')]}], open(f'{T}/users.json', 'w'), ensure_ascii=False)
for f in os.listdir(SRC):
    if f.endswith('.mjs') and not f.startswith('cert-auth'): shutil.copy(f'{SRC}/{f}', T)
for d in ('public', 'i18n'): shutil.copytree(f'{SRC}/{d}', f'{T}/{d}')
open(f'{T}/cert-auth.mjs', 'w').write("export const identity = ({ subject }) => ({ token: aud => `${subject}|${aud}` });\nexport const createPep = () => null;\n")
TK = {}
class Lib(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        i = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['variables']['id']
        b = json.dumps({'data': {'backlogItem': {'id': i, 'status': TK[i]} if i in TK and self.headers['Authorization'] == 'Bearer agent:me|service:lib' else None}}).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
lib = http.server.ThreadingHTTPServer(('127.0.0.1', LIB), Lib); threading.Thread(target=lib.serve_forever, daemon=True).start()
env = {k: v for k, v in os.environ.items() if k in ('PATH', 'HOME', 'LANG')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_BIN=f'{T}/haiku.py', QUICK_REPLY_SEC='2', QUICK_BUDGET_MS='1500', PUNCT_MODEL='off', USERS_FILE='users.json', GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN,
           MAX_ACTIVE_PER_USER='12', MAX_ACTIVE_TOTAL='20', TODO_GRAPHQL=f'http://127.0.0.1:{LIB}/graphql', TODO_AUD='service:lib', TODO_SUBJECT='agent:me')
def start(): return subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
srv = start(); res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie():
    p = base64.urlsafe_b64encode(json.dumps({'e': EMAIL, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    return p + '.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
def call(path, body=None, auth=None):
    h = {'Content-Type': 'application/json', 'X-Agent-Web': '1', **({'Authorization': 'Bearer ' + auth} if auth else {'Cookie': 'agentweb=' + cookie()})}
    try:
        with urllib.request.urlopen(urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None, h), timeout=20) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {}
def convs(a='one'): return next(x for x in call('/api/agents')[1]['agents'] if x['id'] == a)['conversations']
def conv(c, a='one'): return next((x for x in convs(a) if x['id'] == c), {})
def act(a='one', **k): return call(f'/api/agents/{a}/conversations', k)
def new(title, a='one'): return act(a, action='create', title=title)[1]['id']
def ticket(i, a='one'): return act(a, action='ticket', ticket={'id': i, 'title': i})[1]['id']
def say(c, t, a='one', auth=None): return call(f'/api/agents/{a}/send', {'text': t, 'conversation': c}, auth)
def items(c, a='one'):
    with urllib.request.urlopen(urllib.request.Request(f'{B}/api/events?agent={a}&conversation={c}', None, {'Cookie': 'agentweb=' + cookie()}), timeout=10) as f:
        for raw in f:
            if raw.startswith(b'data: ') and (ev := json.loads(raw[6:])).get('type') == 'snapshot': return ev['items']
def item(c, t): return next((x for x in items(c) if x['t'] == 'user' and x.get('text') == t), {})
def read(c, a='one'): return [x['s'] for x in map(json.loads, open(f'{T}/read.log', encoding='utf-8')) if x['where'] == f'{a}/{c}'] if os.path.exists(f'{T}/read.log') else []
def wait(fn, secs=10):
    end = time.time() + secs * 4      # 等到就走；機器忙時多等
    while time.time() < end:
        try:
            v = fn()
            if v: return v
        except Exception: pass
        time.sleep(.1)
def idle(c): return wait(lambda: conv(c)['status'] in ('idle', 'stopped') and not conv(c).get('unread'))
def key(agent):
    tok = f'mk_{agent}_' + os.urandom(16).hex()
    call('/keys/import', {'keys': [{'token': tok, 'agentId': agent, 'name': agent, 'owner': EMAIL, 'role': 'agent', 'services': ['agent-inject'], 'enabled': True, 'expiresAt': None}], 'by': 't'}, TOKEN); return tok
def inject(tok, **k): return call('/api/inject', k, tok)
quicks = lambda c='main': [x for x in items(c) if x['t'] == 'quick']
hk = lambda: [json.loads(x)['s'] for x in open(f'{T}/haiku.log', encoding='utf-8')] if os.path.exists(f'{T}/haiku.log') else []
def go(c='main'): open(f'{T}/go', 'w').close(); idle(c); os.remove(f'{T}/go')
def busy(t, c='main'): say(c, t); wait(lambda: conv(c)['status'] in ('working', 'waiting') and not item(c, t).get('unread'))
def quiet(n, c='main', secs=4.5): time.sleep(secs); return len(quicks(c)) == n
from playwright.sync_api import sync_playwright
try:
    mark(wait(lambda: call('/api/agents')[0] == 200, 15), '測試實例起來了'); k2 = key('two')
    say('main', '你好'); idle('main'); mark(quiet(0, secs=3), '很快就回的不插話')
    # 忙、排隊沒讀到、連送
    t1 = act(action='ticket', ticket={'id': 'T1', 'title': 'T-工單甲'})[1]['id']; say(t1, 'HOLD 背景'); busy('HOLD 整理進度'); say('main', '首頁圖換一下'); time.sleep(.5); say('main', '還有標題'); mark(wait(lambda: len(quicks()) == 1, 6), '主對話忙、訊息還沒讀到：先回一句', items('main')[-4:])
    q = quicks()[0]; its = {x['id']: x for x in items('main')}
    mark([its[i]['text'] for i in q['for']][-2:] == ['首頁圖換一下', '還有標題'] and quiet(1), '連著說的合成一次，之後不再重複', q)
    mark(q['by'] == 'model' and 1900 <= q['ms'] < 4500, '說完話到快速回應的時間有記', q)
    h = hk()[-1]; mark('首頁圖換一下' in h and 'T-工單甲' not in h and '進行中' not in h and '主對話現在' not in h, '給小模型的只有他說的話，不給狀態：沒得猜', h)
    say('main', '又想到一件'); mark(wait(lambda: len(quicks()) == 2, 6) and len(quicks()[1]['for']) == 1, '之後再說的，另外回一次', quicks())
    n = len(read('main')); go(); r = read('main')[n:]; mark(sum('快速回應' in x and '不是主人說的話' in x for x in r) == 2 and conv('main')['status'] == 'idle', '主對話看得到快速回應說過什麼', r)
    mark(not any(x['t'] == 'user' and '快速回應' in x.get('text', '') for x in items('main')), '那段說明不出現在畫面上')
    # 讀到了但一直沒回；讀到之前寫的話不算回他
    busy('HOLD 讀到了還在查'); mark(wait(lambda: len(quicks()) == 3, 6), '讀到了、還沒開始回：也先回一句'); go()
    # 等回答：打字＝回覆；等的是別的
    busy('ASK 選一個'); mark(quiet(3), '主對話已經在問他：不插話', quicks()); say('main', '甲'); idle('main')
    say('main', 'CARD'); wait(lambda: conv('main')['status'] == 'waiting'); k = len(quicks()); say('main', '好了嗎'); mark(wait(lambda: len(quicks()) == k + 1, 6) and '好了嗎' in hk()[-1], '停在核准卡片：照樣先回一句收到', hk()[-1])
    c = next(x for x in reversed(items('main')) if x['t'] == 'question'); call('/api/agents/one/answer', {'qid': c['qid'], 'answers': {'approve': '允許'}, 'conversation': 'main'}); idle('main')
    # 小模型出狀況
    for m, why in (('dead', '起不來'), ('slow', '太慢'), ('bad', '承諾時間')):
        mode(m); k = len(quicks()); busy(f'HOLD {m}'); wait(lambda: len(quicks()) == k + 1, 7); x = quicks()[-1]; mark(len(quicks()) == k + 1 and x['by'] == 'fixed' and x['text'] == '收到，正在處理。' and x['ms'] < 5000, f'小模型{why}：用固定文字，照樣有回應', x); go()
    mode('lag'); k = len(quicks()); busy('HOLD 剛好'); time.sleep(1.5); open(f'{T}/go', 'w').close(); mark(quiet(k, secs=3), '等小模型時主對話已經回了：不插話', quicks()[k:]); os.remove(f'{T}/go'); mode('ok')
    # 不觸發的
    k = len(quicks()); busy('HOLD 別人'); wait(lambda: len(quicks()) == k + 1, 6); say('main', '本機說的', auth=TOKEN); inject(k2, session='one', conversation='main', text='agent 說的'); mark(quiet(k + 1), 'agent、本機腳本說的不觸發'); go()
    mark(not quicks(t1), '工單對話不觸發')
    # 程序沒開
    call('/api/agents/one/restart', {'conversation': 'main'}); srv.terminate(); srv.wait(10); srv = start(); wait(lambda: call('/api/agents')[0] == 200, 15)
    k = len(quicks()); say('main', 'HOLD 程序剛開'); mark(wait(lambda: len(quicks()) == k + 1, 8), '程序沒開：開起來還沒回，一樣先回一句')
    # 重啟：沒讀到的補送，快速回應照樣來，而且只有一次
    say('main', '重啟前說的'); wait(lambda: conv('main').get('unread')); srv.terminate(); srv.wait(10); srv = start(); wait(lambda: call('/api/agents')[0] == 200, 15)
    mark(wait(lambda: any(item('main', '重啟前說的')['id'] in x['for'] for x in quicks()) or any('重啟前說的' in x for x in read('main')), 8), '重啟前說的不會沒人理'); time.sleep(3); mark(sum(item('main', '重啟前說的')['id'] in x['for'] for x in quicks()) <= 1 and sum(x.endswith('重啟前說的') for x in read('main')) == 1, '補送一次、快速回應最多一次', quicks()[-2:]); go()
    # 起不來：看得到失敗，不說「正在處理」
    shutil.move(f'{T}/fake.py', f'{T}/x.py'); call('/api/agents/one/conversations', {'action': 'create', 'title': '壞'}); b = conv('main') and convs()[0]['id']; s, d = say(b, '起不來'); mark(quiet(0, b, 3.5), '送不出去的：畫面已寫失敗，不再說收到', (d, quicks(b))); shutil.move(f'{T}/x.py', f'{T}/fake.py')
    u = [json.loads(x) for x in open(f'{T}/data/usage.jsonl') if '"quick"' in x]; mark(u and all(x['ms'] > 0 and x['by'] in ('model', 'fixed') for x in u) and len(u) == sum(len(quicks(c['id'])) for c in convs()), '每一次都有量測紀錄', len(u))
    with sync_playwright() as pw:
        br = pw.chromium.launch(); cx = br.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=3, service_workers='block', locale='zh-TW', color_scheme='dark')
        cx.add_cookies([{'name': 'agentweb', 'value': cookie(), 'url': B}]); g = cx.new_page(); errs = []; g.on('pageerror', lambda e: errs.append(str(e))); call('/api/agents/one/conversations', {'action': 'select', 'id': 'main'}); g.goto(f'{B}/#one'); g.locator('.msg-quick').last.wait_for(); mark('快速回應 · 正式回覆稍後由主對話給' in g.locator('.msg-quick').last.inner_text(), '畫面標明是快速回應')
        g.evaluate("() => { window.__said = []; speak = t => window.__said.push(t); V.on = true; }"); n = g.locator('.msg-quick').count(); say('main', 'HOLD 語音'); g.wait_for_function('n => document.querySelectorAll(".msg-quick").length > n', arg=n, timeout=8000)
        mark(g.evaluate('window.__said').count('快速回應。收到你的話，主對話還在忙，讀到後正式回你。') == 1, '語音模式念得出來，只念一次', g.evaluate('window.__said')); g.wait_for_timeout(300)
        if os.environ.get('SHOTS'): g.screenshot(path=os.environ['SHOTS'] + '/quick-390.png')
        go(); mark(not errs, '沒有 JS 錯誤', errs); br.close()
    log = open(f'{T}/server.log', encoding='utf-8').read(); mark('TypeError' not in log and 'ReferenceError' not in log and '出錯' not in log, '伺服器沒有程式錯誤', [x for x in log.splitlines() if 'Error' in x or '出錯' in x][:5])
except Exception as e:
    mark(False, '測試中斷', repr(e)); import traceback; traceback.print_exc()
finally:
    srv.terminate(); srv.wait(10); lib.shutdown(); subprocess.run(['pkill', '-9', '-f', f'{T}/fake.py'])
    if all(res): shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）')
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過'); raise SystemExit(0 if res and all(res) else 1)
