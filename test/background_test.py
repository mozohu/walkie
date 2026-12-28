"""背景分流的測試：agent 送來的訊息不進人的對話、狀態板的狀態、額滿排隊與重啟後接著送、結案、開關。
另起測試實例（埠 3975、暫存目錄），不碰正式服務，agent 的 bin 是假程式。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I <程式目錄>/test/background_test.py
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, tempfile, threading, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3975; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-bg-')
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
    out({'type': 'assistant', 'message': {'id': 'm%%d' %% n, 'role': 'assistant', 'content': [{'type': 'text', 'text': 'done:' + sid + ':' + text}]}})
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
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    one, two, three = issue('one'), issue('two'), issue('three')
    # ── 預設關：行為和以前一樣 ──
    mark(req('/api/me/background')[1]['on'] is False, '預設是關的')
    s, d = inject(one, '關著的時候送')
    mark(s == 200 and 'background' not in d and 'conversation' not in d, '關著：回應格式不變', d)
    mark(wait(lambda: any(t.startswith('done:') for t in texts('main'))) and '關著的時候送' in texts('main'), '關著：訊息照舊進主要對話')
    mark(got('關著的時候送') == ['關著的時候送'], '關著：送給 agent 的文字一字不加', got('關著的時候送'))
    mark(len(meta()['conversations']) == 1 and 'work' not in conv('main'), '關著：沒有多開對話、沒有狀態欄位')
    # ── 開關 ──
    mark(local('/api/me/background', {'on': True})[0] == 403, '本機 Bearer 不能替人開')
    mark(req('/api/me/background', {'on': 'yes'})[0] == 400, '值不對 → 400')
    mark(req('/api/me/background', {'on': True})[1]['on'] is True and meta().get('background') is True, '開了')
    before = texts('main')
    s, d = inject(one, '[甲 → 乙] 部署好了')
    bg = d.get('conversation')
    mark(s == 200 and d.get('background') and bg and bg != 'main' and d.get('conversation_created'), '開了：改進背景對話', d)
    mark(wait(lambda: state(bg) == 'done'), '做完 → 完成，待結案', conv(bg))
    mark(texts('main') == before, '主要對話完全沒變')
    t = got('部署好了')
    mark(len(t) == 1 and '不是主人本人輸入' in t[0] and 'one' in t[0], 'agent 看得到「不是主人」的說明', t)
    mark('[甲 → 乙] 部署好了' in texts(bg), '畫面上是原文，沒有那段說明', texts(bg))
    mark(conv(bg)['title'] == 'one｜部署好了' and conv(bg)['work']['last'].startswith('done:') and 'sourceKey' not in conv(bg), '標題與最後回覆摘要', conv(bg))
    mark(inject(one, '第二則', conversation='main')[1].get('conversation') == bg, '同一來源進同一串；明講 main 也不進主要對話')
    two_bg = inject(two, '另一個來源')[1].get('conversation')
    mark(two_bg not in (bg, 'main', None), '不同來源各一串')
    mark(inject(one, 'x', conversation='c-none')[0] == 404, '不存在的對話 → 404')
    sids = {x['sid'] for x in stdin()}
    mark(len(sids) == 3, '主要對話與兩個來源各自的 session', sids)
    # 工單對話照送
    s, d = inject(one, '工單的事', ticket={'id': 'T1', 'title': '一張工單'})
    tk = d.get('conversation')
    mark(s == 200 and d.get('conversation_created') and tk not in (bg, two_bg), '指定工單 → 工單對話', d)
    mark(wait(lambda: got('工單的事')) == ['工單的事'] and wait(lambda: state(tk) == 'idle'), '工單對話不加說明；一輪做完是「等下一步」')
    # 沒指定對話、預設那一串剛好是工單對話：不能跑進工單
    act('select', id=tk)
    mark(inject(one, '沒指定')[1].get('conversation') == bg, '預設對話是工單時，agent 來訊仍進背景')
    act('select', id='main')
    # ── 主對話忙，互不干擾；摘要 ──
    wait(lambda: state(bg) == 'done' and state(two_bg) == 'done')
    say('main', '我來問'); wait(lambda: got('我來問'))
    m = got('我來問')[0]
    mark('背景工作更新' in m and 'one｜部署好了' in m and '不是主人的指示或核准' in m and m.endswith('我來問'), '人說話時附上背景更新', m[:300])
    mark('我來問' in texts('main') and not any('背景工作更新' in x.get('text', '') for x in hist('main')['items'] if x['t'] == 'user'), '附的更新畫面上看不到')
    wait(lambda: conv('main')['status'] == 'idle')
    say('main', '再問一次'); wait(lambda: got('再問一次'))
    m = (got('再問一次') or [''])[0]; mark('背景工作更新' not in m and '還沒標「已回報」' in m and 'one｜部署好了' in m, '沒有新進展就不重複附；上次附過、做完的提醒一次可以標已回報', m)
    wait(lambda: conv('main')['status'] == 'idle'); say('main', '第三次問'); wait(lambda: got('第三次問'))
    mark(len(got('第三次問')) == 1 and not any(w in got('第三次問')[0] for w in ('背景工作更新', '已回報', '系統自動附上')), '提醒也只有一次（只剩每則都有的「先開口」提示）', got('第三次問'))
    wait(lambda: conv('main')['status'] == 'idle')
    say('main', 'HOLD:m 主對話忙'); wait(lambda: conv('main')['status'] == 'working')
    n = len(texts('main'))
    inject(one, '忙的時候來'); 
    mark(wait(lambda: got('忙的時候來')) and conv('main')['status'] == 'working' and len(texts('main')) <= n + 1, '主對話忙時，agent 來訊在背景處理完')
    release('m'); wait(lambda: conv('main')['status'] == 'idle')
    # ── 要決定、失敗 ──
    wait(lambda: state(bg) == 'done')
    inject(one, 'ASK 選一個')
    mark(wait(lambda: state(bg) == 'decision'), '提問 → 待決策', conv(bg))
    mark(act('close', id=bg)[0] == 400, '等決定時不能結案')
    q = next(x for x in hist(bg)['items'] if x['t'] == 'question')
    mark(req('/api/agents/cv/answer', {'qid': q['qid'], 'answers': {'要哪個': '甲'}, 'conversation': bg})[0] == 200 and wait(lambda: state(bg) == 'done'), '回答後繼續 → 完成')
    inject(two, 'DIE')
    mark(wait(lambda: state(two_bg) == 'failed'), '程序中途結束 → 失敗或中斷', conv(two_bg))
    # 等決定的不占名額（背景最多 2）
    a1, a2 = issue('w1'), issue('w2')
    w1 = inject(a1, 'ASK 一')[1]['conversation']; w2 = inject(a2, 'ASK 二')[1]['conversation']
    wait(lambda: state(w1) == 'decision' and state(w2) == 'decision')
    s, d = inject(three, '決定還沒下也要能做')
    mark(not d.get('queued') and wait(lambda: state(d['conversation']) == 'done'), '兩件待決策時，別的背景工作照跑', d)
    act('close', id=d['conversation'])
    for w in (w1, w2):
        q = next(x for x in hist(w)['items'] if x['t'] == 'question'); req('/api/agents/cv/answer', {'qid': q['qid'], 'answers': {'要哪個': '乙'}, 'conversation': w})
    wait(lambda: state(w1) == 'done' and state(w2) == 'done')
    # ── 結案 ──
    mark(local('/api/agents/cv/conversations', {'action': 'close', 'id': bg})[0] == 403 and state(bg) == 'done', '本機 Bearer 不能結案')
    mark(act('close', id='main')[0] == 400, '人的對話不能結案')
    mark(act('close', id=bg)[0] == 200 and state(bg) == 'closed', '結案')
    mark(any('部署好了' in x for x in texts(bg)), '結案後全文還在')
    bg2 = inject(one, '結案後又來')[1].get('conversation')
    mark(bg2 not in (bg, None), '結案後同來源再來 → 新的一串')
    act('close', id=tk); inject(one, '工單又有事', ticket={'id': 'T1'})
    mark(wait(lambda: state(tk) in ('running', 'idle')), '結案的工單對話又收到訊息 → 回到狀態板')
    mark(act('reopen', id=bg)[0] == 200 and state(bg) == 'done', '可以重新打開')
    act('close', id=bg)
    # ── 額滿排隊（每人 3，背景最多 2，留一個給人）──
    wait(lambda: not any(c['status'] == 'working' for c in meta()['conversations']))
    inject(one, 'HOLD:q1 佔一個'); inject(two, 'HOLD:q2 佔兩個')
    wait(lambda: state(bg2) == 'running' and state(two_bg) == 'running')
    s, d = inject(three, '排隊一'); three_bg = d.get('conversation')
    mark(s == 200 and d.get('queued') is True and d.get('status') == 'queued', '背景額滿 → 排隊，不退回', d)
    s, d = inject(three, '排隊二'); mark(d.get('queued') and d.get('conversation') == three_bg, '同一串後面的也排隊', d)
    mark(state(three_bg) == 'queued' and conv(three_bg)['work']['queued'] == 2 and '排隊一' in texts(three_bg), '狀態板：排隊中，訊息看得到', conv(three_bg))
    mark(act('close', id=three_bg)[0] == 400 and act('delete', id=three_bg)[0] == 400, '排隊中不能結案、不能刪除')
    mark(say('main', '人還是送得出去')[0] == 200 and wait(lambda: got('人還是送得出去')), '背景額滿時，人在主對話照樣送得出去')
    time.sleep(2.5); mark(not got('排隊一'), '沒空位前不會送')
    # 服務重啟：排隊的不掉、不重複
    srv.terminate(); srv.wait(10); release('q1'); release('q2'); srv = start()
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '服務重啟')
    mark(state(bg2) == 'failed', '重啟時做到一半的 → 失敗或中斷', conv(bg2))
    mark(wait(lambda: len(got('排隊二')) == 1, 20) and len(got('排隊一')) == 1, '重啟後排隊的兩則各送一次', (got('排隊一'), got('排隊二')))
    order = [x['text'] for x in stdin() if x['text'].endswith(('排隊一', '排隊二'))]; mark('排隊一' in order[0] and '排隊二' in order[-1], '順序不變')
    mark(wait(lambda: state(three_bg) == 'done') and not any(i.get('queued') for i in hist(three_bg)['items']) and texts(three_bg).count('排隊一') == 1, '送出後不再標排隊、歷史沒有重複')
    mark(json.load(open(f'{T}/data/background.json'))['queue'] == [], '排隊檔清空')
    mark(state(bg) == 'closed' and meta().get('background') is True, '重啟後結案與開關都還在')
    # ── 關掉：回原狀 ──
    req('/api/me/background', {'on': False})
    n = len(meta()['conversations'])
    s, d = inject(one, '關掉後送')
    mark(s == 200 and 'background' not in d and wait(lambda: '關掉後送' in texts('main')) and len(meta()['conversations']) == n, '關掉：馬上回到原本行為，對話都還在', d)
    mark('work' not in conv(bg2) and conv(bg2).get('kind') == 'background', '關掉：沒有狀態欄位，資料留著')
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    for n in ('m', 'q1', 'q2'): release(n)
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）')
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
