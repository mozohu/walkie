"""多對話並行的隔離測試。

驗：A 串工作中可以開 B 串、送話、拿到回覆；兩串各有自己的程序與 session；A 的事件只進 A 的歷史與 A 的 SSE；
同一串在忙時重設／刪除被拒、別串可以刪；刪掉的對話檔案不會被寫回來；分頁狀態看全部的串。
另起測試實例（埠 3973、暫存目錄），不碰正式服務，agent 的 bin 是假程式。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I ~/agent-web/test/conversations_test.py
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, tempfile, threading, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3973; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-conv-')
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
    if m.get('type') != 'user': continue
    c = m['message']['content']
    text = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c if x.get('type') == 'text')
    n += 1
    if 'HOLD:' in text:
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
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json',
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN,
           MAX_ACTIVE_PER_USER='3', MAX_ACTIVE_TOTAL='9', IDLE_RUNNER_MIN='0.1')   # 閒置 6 秒就收程序（正式預設 20 分鐘）
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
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
class Sse(threading.Thread):
    """訂閱某一串，把收到的事件都記下來"""
    def __init__(self, cid, agent='cv'):
        super().__init__(daemon=True); self.cid = cid; self.agent = agent; self.evs = []; self.start()
    def run(self):
        try:
            r = urllib.request.Request(f'{B}/api/events?agent={self.agent}&conversation={self.cid}', None, H)
            with urllib.request.urlopen(r, timeout=120) as f:
                for raw in f:
                    if raw.startswith(b'data: '): self.evs.append(json.loads(raw[6:]))
        except Exception: pass
    def seen(self): return json.dumps([e for e in self.evs if e.get('type') in ('item', 'delta', 'patch')], ensure_ascii=False)
def release(name): open(f'{T}/release-{name}', 'w').close()
def spawns(): return [json.loads(l) for l in open(f'{T}/spawn.log')] if os.path.exists(f'{T}/spawn.log') else []
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    m0 = meta()
    mark(m0.get('multi') is True and [c['id'] for c in m0['conversations']] == ['main'] and m0['conversations'][0]['status'] == 'stopped', '一開始只有主要對話、各串帶狀態', m0)
    # ── A（main）開始工作、卡住 ──
    sA = Sse('main')
    st, r = req('/api/agents/cv/send', {'text': 'HOLD:a 第一件事', 'conversation': 'main'})
    mark(st == 200 and wait(lambda: 'start:' in sA.seen()), 'A 串送出、開始工作', (st, r))
    mark(conv('main').get('status') == 'working' and meta()['status'] == 'working', 'A 串狀態 working、分頁狀態也 working')
    # ── A 還在忙：開 B、切過去、送話、拿到回覆 ──
    st, r = req('/api/agents/cv/conversations', {'action': 'create', 'title': 'B 串'})
    bid = r.get('id')
    mark(st == 200 and bid and r.get('current') == bid, 'A 工作中可以開新對話（回傳新對話編號、預設指到它）', (st, r))
    mark(conv('main').get('status') == 'working', '開新對話沒有動到 A（仍在工作）')
    sB = Sse(bid)
    st, r = req('/api/agents/cv/send', {'text': 'B 的問題', 'conversation': bid})
    mark(st == 200 and wait(lambda: any(t.startswith('done:') and 'B 的問題' in t for t in texts(bid))), 'B 串送話、拿到回覆', (st, r, texts(bid)))
    mark(wait(lambda: conv(bid).get('status') == 'idle') and conv('main').get('status') == 'working', 'B 做完變 idle，A 仍 working')
    sp = spawns()
    mark(len(sp) == 2 and sp[0]['sid'] != sp[1]['sid'] and sp[0]['pid'] != sp[1]['pid'], '兩串各有自己的程序與 session', sp)
    ta, tb = texts('main'), texts(bid)
    mark(not any('B 的問題' in t for t in ta) and not any('第一件事' in t or t.endswith(':a') for t in tb), '歷史沒有互相混到', (ta, tb))
    mark('B 的問題' not in sA.seen() and '第一件事' not in sB.seen() and 'start:' not in sB.seen(), 'SSE：A 的訂閱收不到 B 的事件，B 的也收不到 A 的')
    sa, sb = hist('main')['agent'], hist(bid)['agent']
    mark(sa['conversationId'] == 'main' and sa['status'] == 'working' and sb['conversationId'] == bid and sb['status'] == 'idle' and sa['sessionId'] != sb['sessionId'],
         'snapshot 帶的是那一串自己的編號、狀態、sessionId', (sa, sb))
    # ── 沒帶對話編號＝預設那一串（最後選的）──
    st, r = req('/api/agents/cv/send', {'text': '沒指定對話'})
    mark(st == 200 and wait(lambda: any('沒指定對話' in t and t.startswith('done:') for t in texts(bid))) and not any('沒指定對話' in t for t in texts('main')), '沒帶對話編號的送出進預設那一串（剛開的 B）')
    st, r = req('/api/agents/cv/conversations', {'action': 'select', 'id': 'main'})
    mark(st == 200 and r.get('current') == 'main' and conv('main').get('status') == 'working' and len(spawns()) == 2, 'A 工作中切換預設對話：可以，而且沒有停掉任何程序', (st, r))
    # ── 破壞性操作只擋「那一串自己」──
    st, r = req('/api/agents/cv/new', {'conversation': 'main'})
    mark(st == 409 and '仍在工作' in r.get('error', ''), 'A 在忙：重設 A 被拒（409）', (st, r))
    st, r = req('/api/agents/cv/new', {'conversation': bid})
    mark(st == 200 and wait(lambda: hist(bid)['items'] == []) and any('第一件事' in t for t in texts('main')), 'A 在忙：重設 B 可以，A 的歷史不受影響', (st, r))
    st, r = req('/api/agents/cv/send', {'text': 'HOLD:b B 也卡住', 'conversation': bid})
    mark(st == 200 and wait(lambda: conv(bid).get('status') == 'working'), 'B 重設後再送：重新起程序、開始工作', (st, r))
    mark(meta().get('busyConversations') == 2, '分頁資訊：兩串都在工作', meta().get('busyConversations'))
    st, r = req('/api/agents/cv/conversations', {'action': 'delete', 'id': bid})
    mark(st == 400 and '仍在工作' in r.get('error', ''), 'B 在忙：刪除 B 被拒', (st, r))
    st, r = req('/api/agents/cv/conversations', {'action': 'create', 'title': 'C 串'}); cid = r.get('id')
    st, r = req('/api/agents/cv/send', {'text': 'C 的事', 'conversation': cid})
    mark(st == 200 and wait(lambda: conv(cid).get('status') == 'idle'), 'A、B 都在忙時第三串照樣能做完', (st, r))
    # 同時工作的對話數上限（MAX_ACTIVE_PER_USER=3）：A、B 佔 2，再卡一串到 3，第四串要被擋
    st, r = req('/api/agents/cv/send', {'text': 'HOLD:c C 卡住', 'conversation': cid})
    wait(lambda: conv(cid).get('status') == 'working')
    st, r = req('/api/agents/cv2/send', {'text': '第四個'})
    mark(st == 429, '同時工作的對話數算進上限（3 串在忙，另一支 agent 送出被擋 429）', (st, r))
    st, r = req('/api/agents/cv/send', {'text': '補充', 'conversation': cid})
    mark(st == 200 and r.get('injected') is True, '已經在忙的那一串照樣即時插入、不吃上限', (st, r))
    release('c'); wait(lambda: conv(cid).get('status') == 'idle')
    sC = Sse(cid); time.sleep(0.3)
    st, r = req('/api/agents/cv/conversations', {'action': 'rename', 'id': bid, 'title': '改過名'})
    mark(st == 200 and conv(bid).get('title') == '改過名' and conv(bid).get('status') == 'working', 'B 在忙：改名可以')
    st, r = req('/api/agents/cv/conversations', {'action': 'delete', 'id': cid})
    mark(st == 200 and not conv(cid) and conv('main').get('status') == 'working' and conv(bid).get('status') == 'working', 'A、B 在忙：刪除閒置的 C 可以，A、B 不受影響', (st, r))
    mark(wait(lambda: any(e.get('type') == 'conversation-deleted' and e.get('id') == cid for e in sC.evs), 3), '看著 C 的畫面收到「對話已刪除」')
    time.sleep(2.6)
    left = [f for f in os.listdir(f'{T}/data') if cid in f]
    mark(not left, '刪掉的對話：檔案清掉、過了一個寫檔週期也沒有被寫回來', left)
    h = hist(cid)
    mark(h['agent']['conversationId'] == 'main', '訂閱已刪除的對話：退回預設那一串，snapshot 帶實際的對話編號', h['agent']['conversationId'])
    st, r = req('/api/agents/cv/send', {'text': 'x', 'conversation': cid})
    mark(st == 404, '送話給不存在的對話：404，不會跑去別串', (st, r))
    # ── A 做完：只有 A 結束，B 還在 ──
    release('a')
    mark(wait(lambda: conv('main').get('status') == 'idle') and conv(bid).get('status') == 'working', 'A 放行後做完，B 仍在工作')
    ta = texts('main')
    mark(any(t.startswith('done:') and '第一件事' in t for t in ta) and not any('B 也卡住' in t or 'C 的事' in t for t in ta), 'A 的回覆寫在 A，沒有混到 B、C 的內容', ta)
    mark(meta()['status'] == 'working' and meta()['conversationId'] == 'main', '預設那一串（A）閒了，但 B 還在忙：分頁狀態仍是 working')
    hz = json.load(urllib.request.urlopen(f'{B}/healthz', timeout=5))
    mark(next(a for a in hz['agents'] if a['id'] == 'cv')['status'] == 'working', 'healthz（等閒置才重啟的腳本用）：有任何一串在忙就算忙', hz)
    st, r = req('/api/agents/cv/interrupt', {'conversation': 'main'})
    mark(st == 200 and conv(bid).get('status') == 'working', '對 A 按停止不會停到 B')
    release('b')
    mark(wait(lambda: conv(bid).get('status') == 'idle') and meta()['status'] == 'idle', 'B 放行後做完，分頁狀態回 idle')
    _iso.until(lambda: all('"done:' in _iso.read(f'{T}/data/{n}.history.json') for n in ('cv', f'cv.conversation-{bid}'))); time.sleep(.3)
    fa = json.load(open(f'{T}/data/cv.history.json')); fb = json.load(open(f'{T}/data/cv.conversation-{bid}.history.json'))
    ja, jb = json.dumps(fa, ensure_ascii=False), json.dumps(fb, ensure_ascii=False)
    mark('第一件事' in ja and 'B 也卡住' not in ja and 'B 也卡住' in jb and '第一件事' not in jb, '寫到磁碟的歷史檔也各歸各的')
    ids = [it['id'] for it in fa + fb]
    mark(len(ids) == len(set(ids)), '兩串的訊息編號沒有撞號', len(ids) - len(set(ids)))
    sta = json.load(open(f'{T}/data/cv.state.json')); stb = json.load(open(f'{T}/data/cv.conversation-{bid}.state.json'))
    mark(sta.get('sessionId') and stb.get('sessionId') and sta['sessionId'] != stb['sessionId'], '兩串各存自己的 sessionId')
    mark(all('B 的問題' not in e and 'B 也卡住' not in e for e in [sA.seen()]) and '第一件事' not in sB.seen(), '整段下來 SSE 都沒有串錯')
    # ── 閒置回收：主要對話以外、沒人看、閒著的串，程序會被收掉；再送話用同一個 session 接回來 ──
    st, r = req('/api/agents/cv/conversations', {'action': 'create', 'title': 'D 串'}); did = r.get('id')
    req('/api/agents/cv/send', {'text': 'D 第一句', 'conversation': did})
    mark(wait(lambda: conv(did).get('status') == 'idle'), 'D 串做完一輪、閒置')
    dsp = [x for x in spawns() if x['sid'] not in (sta['sessionId'], stb['sessionId'])][-1]
    mark(wait(lambda: conv(did).get('status') == 'stopped', 15), '沒人看的 D 閒置一陣子後程序被收掉（狀態 stopped）', conv(did))
    def alive(pid):
        try: os.kill(pid, 0); return True
        except OSError: return False
    mark(wait(lambda: not alive(dsp['pid']), 5), 'D 的程序真的結束了')
    mark(alive([x for x in spawns() if x['sid'] == sta['sessionId']][-1]['pid']) and conv('main').get('status') == 'idle', '主要對話的程序不收')
    mark(alive([x for x in spawns() if x['sid'] == stb['sessionId']][-1]['pid']), '有人開著畫面的 B 不收（sB 還訂閱著）')
    td = hist(did)['items']
    mark(not any(it.get('t') == 'notice' for it in td) and not any(it.get('t') == 'turn' and it.get('ok') is False for it in td), '回收不留「程序結束」通知、不算失敗', td)
    req('/api/agents/cv/send', {'text': 'D 第二句', 'conversation': did})
    mark(wait(lambda: any('D 第二句' in t and t.startswith('done:') for t in texts(did))), 'D 再送話：拿到回覆')
    d2 = [x for x in spawns() if x['sid'] == dsp['sid']]
    mark(len(d2) == 2 and d2[1]['resume'] is True and any('D 第一句' in t for t in texts(did)), '是用同一個 session --resume 接回來的，歷史還在', d2)
    # ── 工單 ↔ 對話：一張工單一串，找得到就回同一串，沒有才開；不動預設那一串 ──
    before = meta().get('conversationId')
    st, r = req('/api/agents/cv/conversations', {'action': 'ticket', 'ticket': {'id': 'tk-0001', 'title': '測試工單', 'url': 'https://example.test/backlog/#tk-0001'}})
    tid = r.get('id')
    mark(st == 200 and tid and r.get('created') is True, '工單沒有對話：開一串新的', (st, r))
    c = conv(tid)
    mark(c.get('ticket', {}).get('id') == 'tk-0001' and '測試工單' in c.get('title', ''), '對話記著工單編號，名稱帶工單標題', c)
    mark(meta().get('conversationId') == before and r.get('current') == before, '開工單對話不改預設那一串', (before, meta().get('conversationId')))
    st, r = req('/api/agents/cv/conversations', {'action': 'ticket', 'ticket': {'id': 'tk-0001', 'title': '測試工單（改過標題）'}})
    mark(st == 200 and r.get('id') == tid and r.get('created') is False, '同一張工單再要一次：回同一串、不重開', (st, r.get('id'), r.get('created')))
    mark(conv(tid).get('ticket', {}).get('title') == '測試工單（改過標題）' and conv(tid).get('ticket', {}).get('url', '').endswith('#tk-0001'), '工單標題跟著更新、沒給的欄位不洗掉', conv(tid))
    st, r = req('/api/agents/cv/conversations', {'action': 'ticket', 'ticket': 'tk-0002'}); tid2 = r.get('id')
    mark(st == 200 and tid2 and tid2 != tid and r.get('created') is True, '另一張工單：另一串（只給編號也可以）', (st, r.get('id')))
    for bad in ({}, {'id': ''}, {'id': '../etc'}, {'id': 'a b'}):
        st, r = req('/api/agents/cv/conversations', {'action': 'ticket', 'ticket': bad})
        if st != 400: break
    mark(st == 400, '工單編號沒給或格式不對 → 400、不開對話', (bad, st, r))
    mark(sum(1 for x in meta().get('conversations', []) if x.get('ticket')) == 2, '壞請求沒有留下對話')
    st, r = req('/api/agents/cv/send', {'text': '工單串的事', 'conversation': tid})
    mark(st == 200 and wait(lambda: any('工單串的事' in t and t.startswith('done:') for t in texts(tid))), '工單對話照一般對話收發', (st, r))
    mark(not any('工單串的事' in t for t in texts('main')), '工單對話的內容不進主要對話')
    reg = json.load(open(f'{T}/data/cv.conversations.json'))
    mark(any(x.get('ticket', {}).get('id') == 'tk-0001' for x in reg['conversations']), '工單對應有寫進檔案', reg)
    # 重啟伺服器：工單對應要還在
    for n in 'abc': release(n)
    srv.terminate(); srv.wait(10)
    srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
    mark(wait(lambda: meta().get('id') == 'cv', 20), '伺服器重啟回來')
    mark(conv(tid).get('ticket', {}).get('id') == 'tk-0001', '重啟後對話還記著工單', conv(tid))
    st, r = req('/api/agents/cv/conversations', {'action': 'ticket', 'ticket': 'tk-0001'})
    mark(st == 200 and r.get('id') == tid and r.get('created') is False, '重啟後同一張工單仍回同一串、不重開', (st, r.get('id'), r.get('created')))
finally:
    for n in 'abc': release(n)
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）')
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
