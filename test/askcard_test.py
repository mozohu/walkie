"""「等你」清單第 2 版：一件一行、按鈕直接回答。
1) agent 停放等主人、提目標草稿要附短欄位，缺欄或太長退回；2) 只有主人本人能按，內容改過要重看，敏感的一定要按兩次（伺服器擋，不靠畫面）；
3) 舊的、沒附卡片的先請它補，補不成原題不會不見；4) 開關沒開時和以前一樣；5) 手機畫面。
準備段沿用 next_test.py（埠 3981／3982、假工單庫 3983）。用法：cd /tmp && NODE=<node 20+> [SHOTS=<目錄>] python3 -I <程式目錄>/test/askcard_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import os
_here = os.path.dirname(os.path.abspath(__file__))
_s = open(os.path.join(_here, 'waitlist_test.py'), encoding='utf-8').read().split('\ntry:\n')[0]
for a, b in (('PORT = 3995; JPORT = 3996', 'PORT = 3981; JPORT = 3982'), ('aw-wait-', 'aw-card-'), ('"3994"', '"3983"'), ("ADMIN_EMAILS=EMAIL,", "ADMIN_EMAILS=EMAIL, ASK_CARD='1', ASK_LINK_HOSTS='other.example.com', TEND_GRACE_MIN='0.05',"), ('__file__', '_wl')):
    assert a in _s, a; _s = _s.replace(a, b)
_wl = os.path.join(_here, 'waitlist_test.py')
exec(_s)
CARD = {'title': '留下舊備份嗎', 'effect': '會再占二十 G 空間', 'advice': '留到月底', 'risk': 'none'}
def card(ch, title, k, what='這件事要請主人看一下再決定'):
    c = ticket(ch, title); TK[ch * 24] = 'in_progress'; inject(one, 'HOLD:' + ch, conversation=c); wait(lambda: state(c) == 'running'); r = park(c, mine, who='owner', what=what, card=k); release(ch); assert r[0] == 200, r; wait(lambda: state(c) == 'decision' and conv(c)['status'] == 'idle'); return c
def press(c, pick, h=None, **k): return req('/api/agents/cv/conversations', {'action': 'ask-answer', 'id': c, 'hash': h or conv(c)['ask']['hash'], 'pick': pick, **k})
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    one = issue('one'); mine = issue('cv'); req('/api/me/background', {'on': True})
    # ── 欄位 ──
    A = ticket('a', '欄位'); TK['a' * 24] = 'in_progress'; inject(one, '先做', conversation=A); wait(lambda: state(A) == 'idle')
    bad = lambda **k: park(A, mine, who='owner', what='這件事要請主人看一下再決定', card={**CARD, **k})
    r = park(A, mine, who='owner', what='這件事要請主人看一下再決定'); mark(r[0] >= 400 and 'title' in r[1]['error'] and state(A) == 'idle', '沒附卡片 → 退回並附格式', r)
    for k, why in (({'title': '這個標題寫得實在太長了吧'}, '標題太長'), ({'effect': ''}, '沒寫後果'), ({'advice': '長' * 19}, '建議太長'), ({'risk': '普通'}, '風險亂寫'), ({'title': '看 c-0a1b2c3d'}, '寫了對話編號'), ({'effect': '1a2b3c4 沒上線'}, '寫了提交編號'),
                   ({'risk': 'money'}, '金流沒寫範圍'), ({'title': '刪掉舊備份'}, '自稱不敏感其實是刪資料、沒寫範圍'), ({'options': ['好']}, '只有一個選項'), ({'options': ['這個選項太長了', '乙']}, '選項太長'), ({'link': 'https://evil.example.net/'}, '連到別處'), ({'link': 'http://other.example.com/'}, '不是 https'), ({'urgent': '很急'}, '自己喊急')):
        r = bad(**k); mark(r[0] >= 400 and 'card' in r[1]['error'], f'{why} → 退回', r)
    mark(state(A) == 'idle' and not conv(A).get('ask'), '退回的不會進清單', conv(A))
    G = {'goal': '測試都穩定地通過', 'done': ['連續三次全部通過'], 'may': ['改測試'], 'ask': ['改正式程式'], 'limits': {'run': 3, 'day': 5, 'usage': 60, 'days': 3}}
    prop = lambda **k: inject(mine, 'x', session='cv', goal={'conversation': A, 'draft': {**G, **k}})
    mark(prop()[0] >= 400 and prop(title='測試都穩定', scope='範' * 15)[0] >= 400, '目標草稿沒寫標題、範圍太長 → 退回')
    r = prop(title='測試都穩定', scope='只改測試，不改正式程式'); mark(r[0] == 200 and conv(A)['goal']['title'] == '測試都穩定', '目標草稿寫好 → 收下', r)
    # ── 按 ──
    B1 = card('b', '備份', CARD); q = conv(B1)['ask']; mark(q['card']['title'] == CARD['title'] and q['twice'] is False and q['hash'], '卡片送到畫面', q)
    s = req('/api/agents/cv/conversations', {'action': 'ask-answer', 'id': B1, 'hash': q['hash'], 'pick': 'yes'}, mail='other@x.test') if 'mail' in req.__code__.co_varnames else inject(mine, 'x', session='cv', conversation=B1, answer={'quote': '同意'})
    mark(s[0] in (401, 403, 404, 422) and state(B1) == 'decision', '不是主人按的不算', s)
    mark(press(B1, 'yes', 'x' * 16)[0] == 409 and press(B1, '5')[0] == 400 and press(B1, 'done')[0] == 400, '內容對不上、沒有的選項 → 擋')
    n = len(stdin()); r = press(B1, 'yes'); mark(r[0] == 200 and wait(lambda: any('同意：留下舊備份嗎' in x['text'] and '是他本人的回答' in x['text'] for x in stdin()[n:])), '按 ✓ → 那一串收到他本人的回答', (r, stdin()[n:]))
    t = next(x['text'] for x in stdin()[n:] if '同意：留下舊備份嗎' in x['text']); mark('］\n\n同意' in t and '\\n' not in t, '說明和回答分開兩段', t); mark(wait(lambda: state(B1) != 'decision'), '按完就從清單拿掉', conv(B1)); mark(press(B1, 'yes', q['hash'])[0] == 409, '同一題不能再按')
    C = card('c', '還原', {'title': '還原舊版資料', 'effect': '帳目會一直對不上', 'advice': '先還原昨天的', 'risk': 'delete', 'scope': '只還原昨天那份'}); n = len(stdin())
    mark(press(C, 'yes')[0] == 428 and state(C) == 'decision' and len(stdin()) == n, '敏感的只按一次 → 伺服器擋下，沒有送出')
    r = press(C, 'yes', confirmed=True); mark(r[0] == 200 and wait(lambda: any('範圍：只還原昨天那份' in x['text'] for x in stdin()[n:])), '看過範圍再按 → 送出，附上範圍', r)
    r = None
    try: card('d', '備份二', CARD, what='請主人決定要不要把正式資料庫的密碼換掉')
    except AssertionError as e: r = str(e)
    mark(r and 'card.scope' in r, '欄位說不敏感、說明裡看得出來 → 要補範圍', r)
    D = card('9', '備份三', CARD)
    n = len(stdin()); mark(press(D, 'no')[0] == 200 and wait(lambda: any('先不要：留下舊備份嗎' in x['text'] for x in stdin()[n:])), '✕ 一次就送：先不要')
    E = card('e', '選一個', {**CARD, 'title': '封面用哪張', 'options': ['藍色', '橘色', '都不要']}); n = len(stdin()); mark(press(E, 'yes')[0] == 400 and press(E, 1)[0] == 200 and wait(lambda: any('選「橘色」' in x['text'] for x in stdin()[n:])), '三選一 → 送出選的那個')
    LK = {'title': '到那邊換金鑰', 'effect': '明天起刷卡會失敗', 'advice': '今天就換', 'risk': 'secret', 'link': 'https://other.example.com/x'}
    r = None
    try: card('8', '外連沒範圍', LK)
    except AssertionError as e: r = str(e)
    mark(r and 'card.scope' in r, '敏感的外連卡片也要寫範圍', r)
    L = card('7', '外連', {**LK, 'scope': '只換刷卡那一把'}); n = len(stdin())
    mark(conv(L)['ask']['twice'] is True and press(L, 'done')[0] == 428 and state(L) == 'decision' and len(stdin()) == n, '敏感的外連按一次「做好了」→ 伺服器擋下，沒有送出')
    r = press(L, 'done', confirmed=True); mark(r[0] == 200 and wait(lambda: any('做好了：到那邊換金鑰' in x['text'] for x in stdin()[n:])), '確認後才送出「做好了」', r)
    L2 = card('6', '外連二', {**LK, 'title': '到那邊看說明', 'effect': '少看一頁說明', 'advice': '有空再看', 'risk': 'none'}); mark(press(L2, 'done')[0] == 200, '不敏感的外連按一次就好')
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
try:
    # ── 沒附卡片的文字題：請它補一次，補不成原題還在 ──
    F = ticket('f', '用文字問'); TK['f' * 24] = 'in_progress'; inject(one, '要你決定：甲案或乙案', conversation=F); ok = wait(lambda: (conv(F).get('ask') or {}).get('why'), 15); mark(ok, '用文字問的也算等你', conv(F))
    req('/api/me/background', {'tend': True, 'lead': 'cv2'}); n = len(stdin())
    mark(wait(lambda: any('補' in x['text'] or '附上 card' in x['text'] for x in stdin()[n:]), 60) and wait(lambda: (conv(F).get('ask') or {}).get('filled') and '甲案' in conv(F)['ask']['why'], 20), '請它補卡片；沒補成 → 原題放回清單', conv(F))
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
