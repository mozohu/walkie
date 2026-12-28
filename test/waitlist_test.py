"""「等你」清單：1) 用文字問的、停放等主人的，主人在別處答過就能轉告，轉告後從「等你」拿掉；
2) GET /api/inject/waiting 列出每一件和原因，件數和畫面上的一樣。準備段沿用 next_test.py（埠 3995／3996、假工單庫 3994）。
用法：cd /tmp && NODE=<node 20+> python3 -I <程式目錄>/test/waitlist_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import os
_here = os.path.dirname(os.path.abspath(__file__))
_s = open(os.path.join(_here, 'next_test.py'), encoding='utf-8').read().split('\nUNIT = ')[0]
for a, b in (("PORT = 3941; JPORT = 3942", "PORT = 3995; JPORT = 3996"), ("aw-next-", "aw-wait-"), ("3943", "3994"), ("env.update(TODO_GRAPHQL=", "env.update(ADMIN_EMAILS=EMAIL, TEND_SKIP_TITLES='^(#[^ ]+ )?驗收', TODO_CACHE_SEC='0.5', TEND_SCOPE_FILE=f'{T}/scope.md', TODO_GRAPHQL=")):
    assert a in _s, a; _s = _s.replace(a, b)
exec(_s)
res.clear()
for d_, _, fs_ in os.walk(T):      # 假 agent 的提問可以帶 metadata.source（SRC:<來源>）
    for f_ in fs_:
        p_ = os.path.join(d_, f_)
        if os.path.islink(p_) or 'node_modules' in d_ or f_.endswith(('.mjs', '.html')): continue
        s_ = open(p_, errors='ignore').read()
        if "'AskUserQuestion'" in s_: open(p_, 'w').write(s_.replace("'multiSelect': False}]}", "'multiSelect': False}], **({'metadata': {'source': text.split('SRC:')[1].split()[0]}} if 'SRC:' in text else {})}"))
CLOSED = ('done', 'cancelled', 'deleted'); DOWN = set(); stamp = lambda days=0: time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - days * 86400))
def rows(K): return [{'id': i, 'no': n + 1, 'title': f'單{i[0]}', 'status': s if isinstance(s, str) else s[0], 'needsOwnerAction': False, 'updatedAt': stamp(0 if isinstance(s, str) else s[1]), 'priority': 'medium', 'assignees': []} for n, (i, s) in enumerate(K.items())]
def answer(self):
    q = json.loads(self.rfile.read(int(self.headers['Content-Length']))); i = q.get('variables', {}).get('id'); K = XK if 'extra' in self.path else TK
    all_ = rows(K); one_ = next((x for x in all_ if x['id'] == i), None)
    b = json.dumps({'data': {'backlogItem': one_, 'backlogItems': [x for x in all_ if x['status'] not in CLOSED]}}).encode()
    self.send_response(500 if ('extra' if K is XK else 'main') in DOWN else 200); down = ('extra' if K is XK else 'main') in DOWN; b = b'x' if down else b; self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
Lib.do_POST = answer
def waiting(tok):
    r = urllib.request.Request(B + '/api/inject/waiting', headers={'Authorization': f'Bearer {tok}'})
    try:
        with urllib.request.urlopen(r, timeout=20) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e: return e.code, json.load(e)
def park(c, tok, **k): return inject(tok, 'x', session='cv', park={'conversation': c, **k})
def of(d, c): return next(((x, y) for x in d['items'] for y in x['conversations'] if y['conversation'] == c), (None, None))
def relay(c, **k): return inject(mine, 'x', session='cv', conversation=c, answer=k)
def parked(ch, title, what, st='in_progress'):
    c = ticket(ch, title); TK[ch * 24] = st; inject(one, 'HOLD:' + ch, conversation=c); wait(lambda: state(c) == 'running'); r = park(c, mine, who='owner', what=what); release(ch); assert r[0] == 200 and wait(lambda: state(c) == 'decision'), (r, conv(c)); return c
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    one = issue('one'); mine = issue('cv'); req('/api/me/background', {'on': True})
    d = waiting(mine); mark(d[0] == 200 and d[1]['count'] == 0 and d[1]['items'] == [] and d[1]['notes'] == [], '什麼都沒有 → 0 件', d)
    mark(waiting(one)[0] == 403, '不是主人自己的 agent（例如別台主機的）查不到', waiting(one))
    # ── 停放等主人 → 轉告 ──
    A = parked('a', '要發版嗎', '這版要不要發到機台？我建議先不發')
    r = relay(A, quote='等修好一起發'); mark(r[0] == 422 and state(A) == 'decision', '主人沒說過的 → 退回，還留著', r)
    say('main', '那個等修好一起發，不急'); wait(lambda: got('那個等修好一起發，不急')); n = len(stdin())
    r = relay(A, quote='等修好一起發', question='這是完全不相干的題目'); mark(r[0] == 422 and '要不要發到機台' in r[1]['error'], '引錯題 → 退回並列出現在在等什麼', r)
    r = relay(A, quote='等修好一起發', question='要不要發到機台'); mark(r[0] == 200 and wait(lambda: conv(A)['status'] == 'idle' and state(A) != 'decision') and not conv(A).get('ask'), '主人答過、轉告 → 從「等你」拿掉', (r, conv(A)))
    h = [x['text'] for x in stdin()[n:]]; mark(any('那個等修好一起發，不急' in t and '要不要發到機台' in t and '由 agent「cv」轉達' in t for t in h), '那一串收到整則原話、在等的題目，並標明是轉達', h)
    mark(relay(A, quote='等修好一起發')[0] == 409, '沒在等的不能轉告')
    # ── 別的 agent、過時、目標 ──
    C = parked('c', '過時的', '請決定甲案或乙案'); r = inject(one, 'x', session='cv', conversation=C, answer={'quote': '等修好一起發'}); mark(r[0] == 404 and state(C) == 'decision', '別的 agent 不能轉告', r)
    mark(relay(C, stale=True, question='請決定甲案或乙案')[0] == 409 and state(C) == 'decision', '工單沒結案 → 不能當過時收掉'); TK['c' * 24] = 'done'
    r = relay(C, stale=True, question='請決定甲案或乙案'); mark(r[0] == 200 and wait(lambda: state(C) != 'decision'), '工單結案了 → 可以收', r)
    G = ticket('0', '長期目標'); TK['0' * 24] = 'in_progress'; inject(one, '先做', conversation=G); wait(lambda: state(G) == 'idle')
    r = inject(mine, 'x', session='cv', goal={'conversation': G, 'draft': {'goal': '測試都穩定地通過', 'done': ['連續三次全部通過'], 'may': ['改測試'], 'ask': ['改正式程式'], 'limits': {'run': 3, 'day': 5, 'usage': 60, 'days': 3}}}); assert r[0] == 200, r
    say('main', '可以核准沒問題'); r = relay(G, quote='可以核准沒問題'); mark(r[0] == 403 and state(G) == 'decision', '等核准目標 → 轉告不算，只有主人能按', r)
    # ── 清單 ──
    P = parked('d', '停放的', '請決定丙案或丁案'); Q = act('ticket', ticket={'id': 'e' * 24, 'no': '15', 'title': '問卡片的'})[1]['id']; TK['e' * 24] = 'in_progress'; inject(one, 'ASK', conversation=Q); wait(lambda: conv(Q)['status'] == 'waiting')
    TK.update({'1' * 24: 'awaiting_decision', '2' * 24: 'in_progress', '3' * 24: ('awaiting_decision', 30)}); XK['4' * 24] = 'pending'
    W = ticket('5', '被按停的'); TK['5' * 24] = 'in_progress'; say(W, 'HOLD:w'); wait(lambda: state(W) == 'running'); req('/api/agents/cv/interrupt', {'conversation': W}); release('w')
    park(A, mine, who='other', what='等隊友一起發版', minutes=60); req('/api/me/background', {'tend': True, 'lead': 'cv2'}); mark(wait(lambda: (conv(W)['work'].get('board') or {}).get('g') == 'you', 20), '主人按停的，算等你', conv(W))
    wait(lambda: not any(c['status'] == 'working' for c in meta()['conversations']), 20); time.sleep(.6); s, d = waiting(mine)
    kinds = {c: (of(d, c)[1] or {}).get('kind') for c in (A, C, G, P, Q, W)}
    mark(kinds[G] == 'goal' and kinds[P] == 'text' and kinds[Q] == 'question' and kinds[W] == 'stopped' and kinds[C] is None and kinds[A] is None and of(d, W)[1]['why'] == '你按了停止', '每一種原因都列得出來；收掉的不在裡面', (kinds, d))
    mark('丙案' in of(d, P)[1]['text'] and of(d, P)[1]['why'] == '停放，等主人' and '要哪個' in of(d, Q)[1]['text'], '附上在等的題目', d['items'])
    t = {x['title']: x for x in d['items'] if not x['conversations']}; mark('單1' in t and '單4' in t and t['單4']['no'].startswith('別台#') and '單2' not in t and '單3' not in t and d['stale'] == 1, '沒有對話的工單也列；沒在等的、太久沒動的不列', d)
    # ── 和畫面一致 ──
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch(); cx = br.new_context(viewport={'width': 390, 'height': 844}, service_workers='block', locale='zh-TW', bypass_csp=True); cx.add_cookies([{'name': 'agentweb', 'value': cookie(EMAIL).split('=', 1)[1], 'url': B}])
        def lib_(route): route.fulfill(status=200, headers={'Access-Control-Allow-Origin': B, 'Access-Control-Allow-Credentials': 'true', 'Access-Control-Allow-Headers': 'content-type, x-requested-with'}, content_type='application/json', body=json.dumps({'data': {'open': [x for x in rows(TK) if x['status'] not in CLOSED], 'backlogItems': rows(TK)}}))
        cx.route('http://127.0.0.1:3994/graphql', lib_)
        g = cx.new_page(); g.goto(B + '/#cv'); g.wait_for_selector('#workStrip .n[data-k=decision]', state='attached'); g.wait_for_timeout(4000)
        s, d = waiting(mine); title = g.get_attribute('#workStrip', 'title'); mark(g.inner_text('#workStrip .n[data-k=decision]').split()[-1] == str(d['count']) and '讀不到' not in title and '讀取中' not in title, '件數和畫面上的一樣', (title, d['count'], [x['title'] for x in d['items']])); br.close()
    # ── 主對話轉問：答一次兩邊一起收；沒寫來源、寫錯的不動別題──
    def card(): return next((x for x in reversed(hist('main')['items']) if x['t'] == 'question' and not x.get('answer')), None)
    def pick(v): q = card(); return req('/api/agents/cv/answer', {'qid': q['qid'], 'answers': {'要哪個': v}, 'conversation': 'main'})
    say('main', 'ASK'); wait(card); mark(not conv(P).get('via') and of(waiting(mine)[1], P)[1], '沒寫來源 → 兩題都在'); pick('甲'); wait(lambda: conv('main')['status'] == 'idle'); time.sleep(.5); mark(state(P) == 'decision' and state(Q) == 'decision', '沒寫來源的答案 → 別題不動')
    say('main', f'ASK SRC:{P},c-00000000,{G}'); wait(card); d = waiting(mine)[1]; mark(conv(P).get('via') and of(d, P)[1] is None and of(d, G)[1] and of(d, Q)[1], '轉問期間只留一題；等核准目標、沒提到的不受影響', d['items'])
    r = pick('乙'); mark(r[0] == 200 and wait(lambda: state(P) != 'decision' and not conv(P).get('ask')) and wait(lambda: any('答：乙' in t['text'] and '丙案' in t['text'] for t in stdin())) and state(Q) == 'decision' and state(G) == 'decision', '答一次 → 來源收到題目和答案，那一題收掉；別題還在', conv(P)); wait(lambda: conv('main')['status'] == 'idle')
    say('main', f'ASK SRC:{Q}'); wait(card); req('/api/agents/cv/answer', {'qid': card()['qid'], 'skip': True, 'conversation': 'main'}); time.sleep(.8); mark(conv(Q)['status'] == 'waiting' and not conv(Q).get('via'), '主對話那題略過 → 來源的卡片回到清單'); wait(lambda: conv('main')['status'] == 'idle')
    say('main', f'ASK SRC:{Q}'); wait(card); pick('甲'); mark(wait(lambda: conv(Q)['status'] == 'idle'), '來源是提問卡片也一樣收掉', conv(Q))
    # ── 等現場 ──
    wait(lambda: conv(P)['status'] == 'idle'); r = park(P, mine, who='site', what='下次有人去補零錢時試投鈔後取消'); wait(lambda: state(P) == 'peer'); d = waiting(mine)[1]; mark(r[0] == 200 and of(d, P)[1] is None and [x['conversation'] for x in d['onsite']] == [P], '等現場的另列，不算等主人', (r, d))
    # ── 短名與驗收串──
    nb = inject(two := issue('two'), '[甲 → 乙] 請把發票補開的流程整理一下', short='補開發票'); c = nb[1]['conversation']; mark(nb[1].get('short') == '補開發票' and conv(c)['short'] == '補開發票', '開新串時給短名', nb)
    r = inject(issue('three'), '沒給短名的一件事'); mark(r[0] == 200 and '10 個字' in r[1].get('need_short', ''), '沒給 → 訊息照送，回覆裡要求補', r); c3 = r[1]['conversation']
    r = [inject(mine, 'x', session='cv', short={'conversation': c3, 'name': n})[0] for n in ('這個名字實在是太長了超過十個字', '看 c-1234abcd', '查庫存差異')]; mark(r == [422, 422, 200] and conv(c3)['short'] == '查庫存差異', '自己補短名；太長、寫編號的退回', r)
    mark(inject(one, 'x', session='cv', short={'conversation': c3, 'name': '別人改的'})[0] == 404, '別的 agent 不能改'); act('rename', id=c3, title='主人取的名字比較長一點喔'); mark('short' not in conv(c3), '主人改名後用他的')
    V = ticket('6', '驗收：發票'); TK['6' * 24] = 'awaiting_decision'; say(V, 'HOLD:v'); wait(lambda: state(V) == 'running'); req('/api/agents/cv/interrupt', {'conversation': V}); release('v'); time.sleep(1); s, d = waiting(mine); V2 = ticket('8', '驗收工具漏檔案'); mark('review' not in conv(V2) and conv(V).get('review') is True and of(d, V)[1] is None, '驗收串停下來 → 不算等主人；「驗收工具…」是正式工作，照列', d['items'])
    DOWN.add('extra'); time.sleep(.6); s, d = waiting(mine); mark(any('別台讀不到' in x for x in d['notes']), '工單庫讀不到 → 寫明，不能當成沒有', d['notes'])
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    lib.shutdown()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）'); print(''.join(l for l in open(f'{T}/server.log') if 'rror' in l)[-1500:])
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
