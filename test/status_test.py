"""狀態燈與每一串對話的狀態。
逐一狀態驗 API、燈（顏色、形狀、有沒有在動）與文字，含重整、程序被收掉、當掉、服務重啟；提問的各種了結方式；restart-when-idle 說得出在等哪一串。
另起測試實例（埠 3994、暫存目錄），不碰正式服務，agent 是假程式。需要 playwright，不要加 -I。
用法：cd /tmp && NODE=<node 20+ 路徑> python3 <程式目錄>/test/status_test.py；SHOTS=<目錄> 會存截圖
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, signal, subprocess, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = int(os.environ.get('STATUS_PORT', 3994)); B = f'http://127.0.0.1:{PORT}'; SHOT = os.environ.get('SHOTS', '')
T = tempfile.mkdtemp(prefix='aw-status-')
SECRET = 'x' * 40; TOKEN = 't' * 24; EMAIL = 'a@example.com'
FAKE = f'{T}/fake.py'
open(FAKE, 'w').write('''#!/usr/bin/env python3
import json, os, sys, time
T = %r
a = sys.argv[1:]; sid = a[a.index('--resume') + 1] if '--resume' in a else a[a.index('--session-id') + 1]
where = os.environ.get('AGENT_WEB_SESSION', '') + '/' + os.environ.get('AGENT_WEB_CONVERSATION', '')
open(T + '/spawn.log', 'a').write(json.dumps({'pid': os.getpid(), 'where': where}) + '\\n')
def out(o): sys.stdout.write(json.dumps(o, ensure_ascii=False) + '\\n'); sys.stdout.flush()
def rec(o): open(T + '/got.log', 'a').write(json.dumps({'where': where, **o}, ensure_ascii=False) + '\\n')
n = 0
def text(t):
    global n; n += 1
    out({'type': 'assistant', 'message': {'id': 'm%%d-%%d' %% (os.getpid(), n), 'role': 'assistant', 'content': [{'type': 'text', 'text': t}]}})
def end(ok=True): out({'type': 'result', 'subtype': 'success' if ok else 'error', 'is_error': not ok, 'duration_ms': 5, 'result': 'ok' if ok else '額度用完', 'total_cost_usd': 0})
def ask(q): out({'type': 'control_request', 'request_id': 'q%%d-%%d' %% (os.getpid(), n), 'request': {'subtype': 'can_use_tool', 'tool_name': 'AskUserQuestion', 'input': {'questions': [{'question': q, 'header': '選', 'options': [{'label': '甲案'}, {'label': '乙案'}], 'multiSelect': False}]}}})
out({'type': 'system', 'subtype': 'init', 'session_id': sid}); asked = False
for line in sys.stdin:
    m = json.loads(line)
    if m.get('type') == 'control_response':
        r = m['response']['response']; rec({'answer': r}); asked = False
        if os.path.exists(T + '/slow'): time.sleep(1.5)
        text('收到'); end(); continue
    if m.get('type') != 'user': continue
    c = m['message']['content']; s = c if isinstance(c, str) else ' '.join(x.get('text', '') for x in c); last = s.splitlines()[-1]; rec({'user': s}); n += 1
    if asked: continue                              # 真的 CLI 卡在提問時，後面的訊息也不會讀
    if m.get('uuid'): out({'type': 'user', 'uuid': m['uuid'], 'isReplay': True, 'message': m['message']})      # 讀到了
    if 'DIE' in last: sys.exit(3)
    if 'BAD' in last: end(False); continue
    if 'DROP' in last: ask('這題會被收回'); time.sleep(.6); out({'type': 'control_cancel_request', 'request_id': 'q%%d-%%d' %% (os.getpid(), n)}); time.sleep(.6); text('不問了'); end(); continue
    if 'LEFT' in last: ask('沒等回答就結束'); time.sleep(.3); end(); continue
    if 'NOISE' in last:                             # 等回答時串流又送來東西（子 agent、同時跑的工具）
        ask('有雜訊的題目'); asked = True; time.sleep(.2)
        out({'type': 'stream_event', 'event': {'type': 'message_start', 'message': {'id': 'x'}}}); out({'type': 'stream_event', 'event': {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'tool_use', 'id': 't1', 'name': 'Bash'}}}); continue
    if 'ASK' in last: ask(last.split('ASK ')[-1]); asked = True; continue
    if 'WAKE' in last:                              # 這一輪結束後自己又醒來做事；子 agent 的片段不算
        text('先這樣'); end(); time.sleep(.5); ev = {'type': 'stream_event', 'event': {'type': 'message_start', 'message': {'id': 'w'}}}
        out({**ev, 'parent_tool_use_id': 'sub'}); time.sleep(.5); open(T + '/woke-sub', 'w'); 
        while not os.path.exists(T + '/release-wake'): time.sleep(.05)
        out(ev); time.sleep(1); text('醒來做完'); end(); continue
    if 'LATER' in last:                             # 做到一半才提問，由測試決定什麼時候問
        while not os.path.exists(T + '/release-later'): time.sleep(.02)
        os.remove(T + '/release-later'); ask('等補標點時冒出來的題目'); asked = True; continue
    if 'HOLD:' in last:
        k = last.split('HOLD:')[1].split()[0]
        while not os.path.exists(T + '/release-' + k): time.sleep(.05)
    text('done'); end()
''' % T); os.chmod(FAKE, 0o755)
ag = lambda i, n: {'id': i, 'name': n, 'provider': 'claude', 'bin': FAKE}
json.dump([{'email': EMAIL, 'home': T, 'agents': [ag('one', '甲機'), ag('two', '乙機')]}, {'email': 'b@example.com', 'home': T, 'agents': [ag('oth', '別人的')]}], open(f'{T}/users.json', 'w'), ensure_ascii=False)
for f in os.listdir(SRC):
    if f.endswith('.mjs') and not f.startswith('cert-auth'): shutil.copy(f'{SRC}/{f}', T)
for d in ('public', 'i18n', 'deploy'): shutil.copytree(f'{SRC}/{d}', f'{T}/{d}')
env = {k: v for k, v in os.environ.items() if k in ('PATH', 'HOME', 'LANG')}
env.update(TEND_SKIP_TITLES='^驗收', PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', PUNCT_MODEL='off', USERS_FILE='users.json', GOOGLE_CLIENT_ID='t.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN,
           MAX_ACTIVE_PER_USER='12', MAX_ACTIVE_TOTAL='20', IDLE_RUNNER_MIN='0.05')
def start(): return subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'a'), stderr=subprocess.STDOUT)
# 假辨識器：window.__spoken＝這次聽到的話（同 voice_punct_test.py）
FAKE_SR = """
window.__spoken = null;
class FakeSR {
  constructor() { this.lang=''; this.continuous=false; this.interimResults=false; this.maxAlternatives=1; this.running=false; }
  start() { if (this.running) throw new Error('InvalidStateError'); this.running = true; }
  stop() {
    if (!this.running) return;
    const end = () => { this.running = false; const t = window.__spoken;
      if (t) this.onresult && this.onresult({ results: [Object.assign([{ transcript: t }], { isFinal: true })] });
      this.onend && this.onend(); };
    window.__lag ? setTimeout(end, window.__lag) : end();
  }
  abort() { if (!this.running) return; this.running = false; this.onend && this.onend(); }
}
window.SpeechRecognition = FakeSR; window.webkitSpeechRecognition = FakeSR;
Object.defineProperty(window, 'speechSynthesis', { value: { speak(u){ setTimeout(()=>u.onend&&u.onend(), 5) }, cancel(){}, getVoices: () => [] } });
window.SpeechSynthesisUtterance = function (t) { this.text = t; };
"""
srv = start(); res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(e=EMAIL):
    p = base64.urlsafe_b64encode(json.dumps({'e': e, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    return p + '.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
def see(cid, agent='one'):      # 主人登入後打開這一串看了一眼
    with urllib.request.urlopen(urllib.request.Request(f'{B}/api/events?agent={agent}&conversation={cid}', headers={'Cookie': 'agentweb=' + cookie()}), timeout=10) as f:
        while b'snapshot' not in f.readline(): pass
def call(path, body=None, auth=None):
    h = {'Content-Type': 'application/json', 'X-Agent-Web': '1', **({'Authorization': 'Bearer ' + auth} if auth else {'Cookie': 'agentweb=' + cookie()})}
    try:
        with urllib.request.urlopen(urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None, h), timeout=20) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {}
def meta(a='one'): return next(x for x in call('/api/agents')[1]['agents'] if x['id'] == a)
def conv(c, a='one'): return next((x for x in meta(a)['conversations'] if x['id'] == c), {})
def state(c, a='one'): return conv(c, a).get('state')
def act(a='one', **k): return call(f'/api/agents/{a}/conversations', k)
def new(title, a='one'): return act(a, action='create', title=title)[1]['id']
def ticket(i, a='one'): return act(a, action='ticket', ticket={'id': i, 'title': i})[1]['id']
def say(c, t, a='one', auth=None): return call(f'/api/agents/{a}/send', {'text': t, 'conversation': c}, auth)
def items(c, a='one'):
    r = urllib.request.Request(f'{B}/api/events?agent={a}&conversation={c}', None, {'Cookie': 'agentweb=' + cookie()})
    with urllib.request.urlopen(r, timeout=10) as f:
        for raw in f:
            if raw.startswith(b'data: ') and (ev := json.loads(raw[6:])).get('type') == 'snapshot': return ev['items']
def question(c, a='one'): return next((x for x in reversed(items(c, a)) if x['t'] == 'question'), None)
def got(c, a='one'): return [x for x in map(json.loads, open(f'{T}/got.log', encoding='utf-8')) if x['where'] == f'{a}/{c}']
def wait(fn, secs=10):
    end = time.time() + secs * 4      # 等到就走；機器忙時多等
    while time.time() < end:
        try:
            v = fn()
            if v: return v
        except Exception: pass
        time.sleep(.1)
def release(k): open(f'{T}/release-{k}', 'w').close()
def key(agent):
    tok = f'mk_{agent}_' + os.urandom(16).hex()
    call('/keys/import', {'keys': [{'token': tok, 'agentId': agent, 'name': agent, 'owner': EMAIL, 'role': 'agent', 'services': ['agent-inject'], 'enabled': True, 'expiresAt': None}], 'by': 't'}, TOKEN); return tok
def inject(tok, **k): return call('/api/inject', k, tok)
from playwright.sync_api import sync_playwright
# 燈長什麼樣：閃＝有動畫；形狀用「圓／菱／方／空心」
LOOK = '''e => { const s = getComputedStyle(e); return [s.animationName !== 'none', s.transform !== 'none' ? '菱' : parseFloat(s.borderTopWidth) > 0 ? '空心' : s.borderRadius === '50%' ? '圓' : '方', s.backgroundColor, s.borderTopColor] }'''
try:
    mark(wait(lambda: call('/api/agents')[0] == 200, 15), '測試實例起來了')
    k1, k2 = key('one'), key('two')
    # ── 每一種狀態（背景分流關著也要對）──
    human, run, ask, bad, die, peer = new('人的對話'), ticket('T-run'), ticket('T-ask'), ticket('T-bad'), ticket('T-die'), ticket('T-peer')
    say(human, '你好'); wait(lambda: conv(human)['status'] == 'idle')
    say(run, 'HOLD:r'); say(ask, 'ASK 要用哪個版面'); say(bad, 'BAD'); say(die, 'DIE')
    mark(wait(lambda: state(run) == 'running'), '執行中', conv(run))
    mark(wait(lambda: state(ask) == 'decision') and conv(ask)['asking']['text'] == '要用哪個版面', '等主人回答，帶著題目', conv(ask))
    mark(wait(lambda: state(bad) == 'failed') and wait(lambda: state(die) == 'failed'), '這一輪失敗、程序中途結束 → 失敗')
    mark(state(human) == 'idle' and 'work' not in conv(ask), '人的對話做完 → 閒置；沒開分流不帶狀態板欄位', conv(human))
    s, d = inject(k1, session='two', text='HOLD:p 幫我驗', reply_to={'session': 'one', 'conversation': peer}, conversation='main')
    mark(s == 200 and wait(lambda: state(peer) == 'peer'), '交給別的 agent、對方在做 → 等別的 agent', (d, conv(peer)))
    # ── 瀏覽器：燈與文字 ──
    with sync_playwright() as pw:
        br = pw.chromium.launch(); errs = []
        def page(width=390, theme='light', scale=1):
            cx = br.new_context(viewport={'width': width, 'height': 844}, device_scale_factor=scale, service_workers='block', locale='zh-TW', color_scheme=theme)
            cx.add_cookies([{'name': 'agentweb', 'value': cookie(), 'url': B}]); g = cx.new_page(); g.set_default_timeout(6000); g.on('pageerror', lambda e: errs.append(str(e)))
            g.goto(f'{B}/#one'); g.locator('#tabs .tab').first.wait_for(); return g
        g = page()
        tab = lambda a, g=g: [e.evaluate(LOOK)[:2] for e in g.locator(f'.tab[data-id={a}] .dot').all()]
        def tabis(a, want, secs=6): return wait(lambda: tab(a) == want, secs)
        RUN, ASK, IDLE = [True, '圓'], [False, '菱'], [False, '圓']
        mark(tabis('one', [RUN, ASK]), '分頁：執行中會閃、等你是不動的菱形，兩顆都在', tab('one'))
        mark('1 串執行中、1 串等你' in g.get_attribute('.tab[data-id=one]', 'aria-label'), '分頁說明寫出幾串', g.get_attribute('.tab[data-id=one]', 'aria-label'))
        def rows():
            if g.locator('#conversationMenu').is_hidden(): (g.click('#menuBtn'), g.click('#conversationToggle'))
            return {r.locator('.ctitle').inner_text().split()[-1]: (r.locator('.dot').evaluate(LOOK), r.locator('.cmeta').inner_text()) for r in g.locator('#conversationMenu .conversation-row').all()}
        def check(tag):
            r = rows(); short = {k: v[0][:2] + [v[1].split(' · ')[-1]] for k, v in r.items()}
            want = {'T-run': RUN + ['思考中'], 'T-ask': ASK + ['等你回答'], 'T-bad': [False, '方', '失敗或中斷'], 'T-die': [False, '方', '失敗或中斷'], 'T-peer': [False, '空心', '等別的 agent']}
            mark(all(short.get(k) == v for k, v in want.items()) and short['人的對話'][0] is False, f'{tag}：每一串的燈與文字', short)
            return r
        r = check('對話清單')
        hue = lambda k: r[k][0][2]
        mark(len({hue('T-run'), hue('T-ask'), hue('T-bad')}) == 3 and hue('T-run') == 'rgb(37, 99, 235)' and hue('T-ask') == 'rgb(234, 179, 8)', '執行中藍、等你黃、失敗紅', [hue(k) for k in ('T-run', 'T-ask', 'T-bad')])
        mark(len({tuple(v[0]) for k, v in r.items() if k in ('T-run', 'T-ask', 'T-bad', 'T-peer')}) == 4, '四種狀態的燈看起來都不同')
        if SHOT: h = page(scale=3); h.click('#menuBtn'); h.click('#conversationToggle'); h.screenshot(path=f'{SHOT}/status-light.png'); h = page(theme='dark', scale=3); h.click('#menuBtn'); h.click('#conversationToggle'); h.screenshot(path=f'{SHOT}/status-dark.png')
        g.reload(); g.locator('#tabs .tab').first.wait_for(); tabis('one', [RUN, ASK]); check('重新整理後')
        # 執行中結束、只剩等你：不能再閃
        release('r'); mark(wait(lambda: state(run) == 'idle') and tabis('one', [ASK]), '沒有人在執行、只有等你 → 分頁不閃', tab('one'))
        mark(wait(lambda: rows()['T-run'][1].endswith('等下一步')), '做完一輪的工單 → 等下一步', rows())
        release('p'); mark(wait(lambda: state(peer) == 'idle'), '對方做完、沒說要等回覆 → 等下一步', conv(peer))
        # 程序收掉：不能還是進行中
        mark(wait(lambda: conv(run)['status'] == 'stopped', 12) and state(run) == 'idle' and state(ask) == 'decision', '閒置的程序收掉 → 等下一步；在等你的那串不會被收掉', (conv(run), conv(ask)))
        mark(wait(lambda: conv(human)['status'] == 'stopped') and rows()['人的對話'][0][:2] == [False, '空心'], '程序沒開 → 空心灰圈', rows())
        kill = ticket('T-kill'); say(kill, 'HOLD:k'); wait(lambda: state(kill) == 'running')
        os.kill([json.loads(x)['pid'] for x in open(f'{T}/spawn.log') if json.loads(x)['where'] == f'one/{kill}'][-1], signal.SIGKILL)
        mark(wait(lambda: state(kill) == 'failed') and tabis('one', [ASK]), '執行中被殺掉 → 馬上變失敗，分頁停止閃', (conv(kill), tab('one')))
        # ── 等你處理：數字、清單、點了到那一題 ──
        meter = g.locator('#workStrip .n[data-k=decision]'); g.keyboard.press('Escape')
        mark(meter.is_visible() and (meter.inner_text().split() or [''])[-1] == '1', '「等你」的數字算進提問', meter.inner_text())
        meter.click(); box = g.locator('#workPanel'); mark(box.locator('.wq').count() == 1, '清單列出這一題', box.inner_text())
        box.locator('.wq .t').click(); box.is_visible() and box.locator('.wq .bare').click(); card = g.locator('.q-card:not(.answered)'); card.wait_for()
        g.wait_for_timeout(300); bb = card.bounding_box(); mark('要用哪個版面' in card.inner_text() and 0 <= bb['y'] < 844, '點了直接到那一題', bb)
        # 別的 agent 上的題目也到得了，要捲得到（題目在很長的對話中間）
        far = new('長對話', 'two'); say(far, 'ASK 遠方的題目', 'two'); wait(lambda: conv(far, 'two')['status'] == 'waiting')
        for i in range(12): inject(k1, session='two', conversation=far, text=f'補充 {i}\n' + '很長的內容\n' * 12)
        wait(lambda: (meter.inner_text().split() or [''])[-1] == '2'); meter.click(); box.locator('.wq .t').last.click(); box.is_visible() and box.locator('.wq .bare').last.click()
        c2 = g.locator('.q-card', has_text='遠方的題目'); c2.wait_for(); g.wait_for_timeout(500); bb = c2.bounding_box()
        mark(0 <= bb['y'] < 700 and g.locator('.tab.active').get_attribute('data-id') == 'two', '題目在別的 agent、又被後面的訊息推遠：一樣直接到', bb)
        # ── 了結提問：直接打字 ──
        open(f'{T}/slow', 'w').close(); say(far, '我選乙，但是先不要上線', 'two')
        mark(wait(lambda: got(far, 'two')[-1].get('answer', {}).get('behavior') == 'deny' and '先不要上線' in got(far, 'two')[-1]['answer']['message']), '等選答案時直接打字 → 題目了結，話送到了', got(far, 'two')[-1])
        mark(wait(lambda: tabis('two', [RUN], 1), 3), '回答後變回執行中', tab('two')); os.remove(f'{T}/slow')
        mark('先不要上線' in g.locator('.q-card.answered').first.inner_text() and wait(lambda: state(far, 'two') == 'idle'), '卡片寫出你的回覆，做完不再等你', conv(far, 'two'))
        # 說完話之後才冒出來的題目，不算回答了它
        say(far, 'ASK 剛冒出來的題目', 'two'); wait(lambda: conv(far, 'two')['status'] == 'waiting')
        call('/api/agents/two/send', {'text': '早就說完的話', 'conversation': far, 'age': 30000}); time.sleep(.4); mark(conv(far, 'two')['status'] == 'waiting', '題目比說話晚出現 → 不會被當成已回答', conv(far, 'two'))
        call('/api/agents/two/send', {'text': '看到題目才說的', 'conversation': far, 'age': 1}); mark(wait(lambda: conv(far, 'two')['status'] == 'idle'), '看到題目才說的 → 照常了結', conv(far, 'two'))
        # 本機 Bearer 打字不算主人回答
        say(ask, '我是本機腳本，選甲案', auth=TOKEN); time.sleep(.5); mark(state(ask) == 'decision', '本機 Bearer 送的字不會替主人了結題目', conv(ask))
        # ── 在主對話答了，由同一個 agent 送進去 ──
        a = lambda tok=k1, **x: inject(tok, session='one', conversation=ask, answer=x)
        mark(a(quote='甲案')[0] == 422 and state(ask) == 'decision', '主人沒說過的（只有本機腳本說過）→ 退回', a(quote='甲案'))
        inject(k2, session='one', conversation='main', text='主人說 可以用丙案'); time.sleep(.3); mark(a(quote='可以用丙案')[0] == 422, '別的 agent 說的不算主人的話')
        say('main', '版面不可以，先改字級'); wait(lambda: conv('main')['status'] == 'idle')
        mark(a(k2, quote='可以')[0] == 404, '別的 agent 不能替這個 agent 了結')
        s, d = a(quote='可以', note='他在主對話回的'); m = wait(lambda: got(ask)[-1].get('answer')) or {}
        mark(s == 200 and '版面不可以，先改字級' in m.get('message', '') and m.get('behavior') == 'deny' and '不是主人說的' in m['message'], '轉達送的是整則原文，不是片段；沒有替他選答案', (d, m))
        mark(wait(lambda: state(ask) == 'idle') and a(quote='可以')[0] == 409, '解除等待；再送一次說沒有題目', conv(ask))
        mark(question(ask)['answer']['via'] == 'relay' and question(ask)['answer']['by'] == 'one', '卡片記下是誰轉達的', question(ask))
        # 主人在主對話的卡片上選的，也算他說過
        say(ask, 'ASK 第二題'); say('main', 'ASK 主對話重問第二題'); wait(lambda: state(ask) == 'decision' and conv('main')['status'] == 'waiting'); q = question('main')
        call('/api/agents/one/answer', {'qid': q['qid'], 'answers': {'主對話重問第二題': '乙案'}, 'conversation': 'main'}); wait(lambda: conv('main')['status'] == 'idle')
        s, d = a(quote='乙案'); wait(lambda: got(ask) and 'answer' in got(ask)[-1]); mark(s == 200 and '主對話重問第二題 → 乙案' in got(ask)[-1]['answer']['message'], '主對話卡片選的答案也能轉', (d, got(ask)[-1]))
        wait(lambda: state(ask) == 'idle'); say(ask, 'ASK 第三題'); wait(lambda: state(ask) == 'decision')
        mark(a(quote='乙案')[0] == 422, '題目出現之前說的話不算這一題的答案')
        s, d = a(stale=True, note='已改做法'); mark(s == 422 and '第三題' in d['error'] and state(ask) == 'decision' and a(stale=True, question='別的題目啊啊')[0] == 422, '收題沒引對題目 → 退回並說現在是哪一題，題目還在', d)
        s, d = a(stale=True, note='已改做法', question='第三題'); mark(s == 409 and '還沒看過' in d['error'] and state(ask) == 'decision', '主人還沒看到的題目，agent 不能收掉', d)
        see(ask); s, d = a(stale=True, note='已改做法', question='第三題'); wait(lambda: 'answer' in got(ask)[-1]); mark(s == 200 and '不代表他同意' in got(ask)[-1]['answer']['message'] and wait(lambda: state(ask) == 'idle'), 'agent 可以把過時的題目收掉，並講明不代表同意', d)
        # 主人按「不用回答了」（狀態板）
        call('/api/me/background', {'on': True}); say(ask, 'ASK 第四題'); wait(lambda: state(ask) == 'decision')
        g = page(); tab = lambda a, g=g: [e.evaluate(LOOK)[:2] for e in g.locator(f'.tab[data-id={a}] .dot').all()]
        (g.is_visible('#conversationBack') and g.click('#conversationBack'), g.click('#workStrip')); w = g.locator(f'[data-work="{ask}"]'); w.locator('.t').click(); mark(w.count() == 1 and '第四題' in w.inner_text(), '狀態板點開寫出題目', w.inner_text())
        act(action='answered', id=ask)
        mark(wait(lambda: state(ask) == 'idle') and question(ask)['answer'] == {'via': 'stale'}, '按「不用回答了」→ 題目收掉、不再等', question(ask))
        say(ask, 'ASK 第五題'); wait(lambda: state(ask) == 'decision'); w.locator('.k.no').click(); mark(wait(lambda: state(ask) == 'idle'), '狀態板上的按鈕有作用')
        mark(call('/api/agents/one/conversations', {'action': 'answered', 'id': ask}, TOKEN)[0] == 403, '本機 Bearer 不能按')
        # ── 題目自己沒了：不能留著「等你」──
        for word, name in (('LEFT', '沒等回答就結束這一輪'), ('DROP', 'CLI 收回提問')):
            say(ask, word); wait(lambda: state(ask) == 'decision', 3); mark(wait(lambda: state(ask) == 'idle') and question(ask)['answer'].get('skipped') and 'asking' not in conv(ask), f'{name} → 不再等你', conv(ask))
        say(ask, 'NOISE'); wait(lambda: state(ask) == 'decision'); time.sleep(.6); mark(conv(ask)['status'] == 'waiting', '等回答時又有串流事件 → 還是等你，不會變成執行中', conv(ask)); act(action='answered', id=ask); wait(lambda: state(ask) == 'idle')
        say(ask, 'WAKE'); wait(lambda: os.path.exists(f'{T}/woke-sub')); mark(conv(ask)['status'] == 'idle', '子 agent 的片段不會讓燈亮著', conv(ask))
        release('wake'); mark(wait(lambda: conv(ask)['status'] == 'working', 3) and wait(lambda: state(ask) == 'idle'), 'agent 自己醒來做事 → 執行中，做完熄掉', conv(ask))
        # ── 說完話之後才冒出來的題目，從瀏覽器走到底：按住說話 → 放開後等補標點 → agent 這時才提問 → 那句話送到
        for voice in (False, True):
            tag, vc = '語音模式' if voice else '文字模式', new('語音' + str(voice), 'two')
            cx = br.new_context(viewport={'width': 390, 'height': 844}); cx.add_cookies([{'name': 'agentweb', 'value': cookie(), 'url': B}]); cx.add_init_script(FAKE_SR)
            v = cx.new_page(); v.set_default_timeout(6000); v.on('pageerror', lambda e: errs.append(str(e))); v.goto(B); v.wait_for_selector('#voiceBtn:visible')
            v.evaluate('c => openWork("two", c)', vc); v.wait_for_function('c => current === "two" && viewConv() === c', arg=vc)
            v.evaluate("() => { punctuate = async t => { await new Promise(r => setTimeout(r, 1500)); return t + '。'; }; }")
            mic = v.locator('#voiceBtn')
            if voice: _iso.tap(mic); v.wait_for_function('V.on')
            def hold(t):
                v.evaluate('t => window.__spoken = t', t); bb = mic.bounding_box(); v.mouse.move(bb['x'] + bb['width'] / 2, bb['y'] + bb['height'] / 2)
                v.mouse.down(); v.wait_for_timeout(400); v.mouse.up()
            say(vc, 'LATER', 'two'); wait(lambda: conv(vc, 'two')['status'] == 'working')
            hold('我在講前一件事情先不要動那個檔案'); v.wait_for_timeout(300); open(f'{T}/release-later', 'w').close()
            mark(wait(lambda: conv(vc, 'two')['status'] == 'waiting', 1), f'{tag}：等補標點時 agent 提問了', conv(vc, 'two'))
            v.wait_for_timeout(2000); said = v.evaluate("items.filter(x => x.t === 'user').map(x => x.text)")
            mark('我在講前一件事情先不要動那個檔案。' in said, f'{tag}：那句話有送到', said)
            mark(conv(vc, 'two')['status'] == 'waiting', f'{tag}：沒看過的題目不會被那句話了結', conv(vc, 'two'))
            hold('甲案' if voice else '看到題目了我選甲案'); mark(wait(lambda: conv(vc, 'two')['status'] == 'idle', 6), f'{tag}：看到題目再說 → 照常了結', conv(vc, 'two'))
            # 放開後、辨識還沒定稿就冒出來的題目：也是沒看過
            v.evaluate("window.__lag = 700; window.__n = items.filter(x => x.t === 'user').length"); say(vc, 'LATER', 'two'); wait(lambda: conv(vc, 'two')['status'] == 'working')
            hold('第二個'); open(f'{T}/release-later', 'w').close(); wait(lambda: conv(vc, 'two')['status'] == 'waiting', 1); mark(v.evaluate("!V.said || items.some(x => x.t === 'question' && !x.answer)"), f'{tag}：定稿前提問已到畫面')
            v.wait_for_timeout(2800); said = v.evaluate("items.filter(x => x.t === 'user').slice(__n).map(x => x.text)")
            mark(conv(vc, 'two')['status'] == 'waiting' and '第二個。' in said, f'{tag}：定稿前冒出的題目不會被那句回答掉，話照送', (conv(vc, 'two')['status'], said))
            # server：帶 seen 就認題目，不靠時間猜（網路慢時 age 會算短）
            call('/api/agents/two/send', {'text': '沒看到題目說的', 'conversation': vc, 'seen': [], 'age': 0}); time.sleep(.4); mark(conv(vc, 'two')['status'] == 'waiting', f'{tag}：seen 沒有這一題 → 不了結')
            call('/api/agents/two/send', {'text': '看到題目說的', 'conversation': vc, 'seen': [v.evaluate("items.findLast(x => x.t === 'question').id")], 'age': 5000}); mark(wait(lambda: conv(vc, 'two')['status'] == 'idle', 6), f'{tag}：seen 有這一題 → 了結'); cx.close()
        # ── 等別的 agent：說好要等回覆的 ──
        body = dict(session='two', conversation=far, wait=True, reply_to={'session': 'one', 'conversation': peer})
        inject(k1, text='幫我驗', **body); wait(lambda: conv(far, 'two')['status'] == 'idle'); mark(state(peer) == 'peer' and conv(peer)['work']['peer'] == '乙機', '要等回覆：對方那一輪結束了、還沒回話 → 還在等', conv(peer))
        g.locator('#workPanel').is_hidden() and (g.is_visible('#conversationBack') and g.click('#conversationBack'), g.click('#workStrip')); row = f'#workPanel li.peer[data-work="{peer}"]'
        wait(lambda: g.locator('#workPanel li[data-tree="r:?"]').count()); g.locator(row).count() or g.click('#workPanel li[data-tree="r:?"] > .tr .tg'); mark(wait(lambda: g.locator(row).count() >= 1), '工作樹上那一件標著「等別的 agent」', g.inner_html('#workPanel')[:1500])
        inject(k2, session='one', conversation=peer, text='驗過了'); mark(wait(lambda: state(peer) == 'idle'), '對方回話 → 不再等', conv(peer))
        inject(k1, text='BAD', **body); mark(wait(lambda: state(peer) == 'failed') and '乙機那邊沒做完' in conv(peer)['work']['error'], '對方失敗 → 標失敗並寫出原因', conv(peer))
        chk = act('two', action='ticket', ticket={'id': 'T-chk', 'title': '驗收甲'})[1]['id']; inject(k1, text='BAD', **{**body, 'conversation': chk}); wait(lambda: conv(chk, 'two')['state'] == 'failed'); mark(state(peer) == 'peer', '驗收的那一串沒做完：會自己換人，委託的這件還是在等，不算失敗', conv(peer))
        inject(k1, text='BAD', **body); wait(lambda: state(peer) == 'failed')
        inject(k2, session='two', conversation=far, text='x', reply_to={'session': 'one', 'conversation': run}, wait=True); mark(state(run) == 'idle', '不能把別的 agent 的對話標成在等', conv(run))
        # ── 重啟腳本：說得出在等哪一串 ──
        inject(k1, text='等一下重啟', **body); wait(lambda: state(peer) == 'peer'); say(ask, 'ASK 重啟前沒回答'); say(run, 'HOLD:z'); wait(lambda: state(run) == 'running' and state(ask) == 'decision')
        note = f'{T}/note.sh'; open(note, 'w').write(f'#!/bin/sh\nprintf "%s\\n" "$1" >> {T}/note.log\n'); os.chmod(note, 0o755)
        p = subprocess.run(['sh', f'{T}/deploy/restart-when-idle.sh', '10', '--', 'touch', f'{T}/swapped'], env={**env, 'RWI_NOTIFY': note}, capture_output=True, text=True, timeout=60)
        mark(p.returncode == 1 and f'one/{run} 執行中' in p.stdout and f'卡在等主人回答的：one/{ask} 等主人回答' in p.stdout and not os.path.exists(f'{T}/swapped'), '等不到空檔時講明是哪一串，不換檔', p.stdout + p.stderr)
        mark(open(f'{T}/note.log').read().split() == [f'one/{ask}', '等主人回答'], '等回答的那串有通知，只通知一次', open(f'{T}/note.log').read())
        # ── 服務重啟 ──
        srv.terminate(); srv.wait(10); release('z'); srv = start(); wait(lambda: call('/api/agents')[0] == 200, 15)
        c = conv(ask); mark(c['state'] == 'decision' and c['asking']['survives'] and c['asking']['text'] == '重啟前沒回答' and 'error' not in c['work'], '重啟後：沒回答的題目還在等，寫出是哪一題，不標失效', c)
        mark(state(run) == 'failed' and state(peer) == 'peer' and state(human) == 'idle' and state(bad) == 'failed', '重啟後：做到一半的是中斷，等別人的還在等，其他不變', [state(x) for x in (run, peer, human, bad)])
        g.goto(f'{B}/#one'); g.locator('#tabs .tab').first.wait_for(); mark(tabis('one', [[False, '菱']]), '重啟後沒有任何一顆在閃；還有題目沒回答，所以是「要你決定」', tab('one'))
        mark(not errs, '沒有 JS 錯誤', errs)
        br.close()
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    for n in 'rpkz': release(n)
    release('wake'); srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    if res and all(res): shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）')
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過'); raise SystemExit(0 if res and all(res) else 1)
