"""同一輪並行問好幾題：
每一題各自可答、每一題 CLI 都收得到結果；打字／略過／中斷／過時／這一輪結束都不能留下沒人回的題目；重啟後全部留著，答完一起送。
另起測試實例（埠 3985／3986、暫存目錄），不碰正式服務。用法：cd /tmp && NODE=<node 20+> python3 -I <程式目錄>/test/multiask_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import os, signal
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'route_test.py'), encoding='utf-8').read().split('\ntry:\n')[0]
def sub(a, b):
    global src
    assert src.count(a) == 1, a; src = src.replace(a, b)
sub('PORT = 3976; JPORT = 3988', 'PORT = 3985; JPORT = 3986'); sub("prefix='aw-route-'", "prefix='aw-multi-'")
# 假 claude：最後一行有 ASK3 就一次送三題，三題都收到回覆才接著做（和真的 CLI 一樣）；CANCEL2 會自己取消第二題
sub("n = 0\nfor line in sys.stdin:", """n = 0; left = set(); later = []
def lines():
    for x in sys.stdin:
        yield x
        while later and not left: yield later.pop(0)
for line in lines():""")
sub("    if m.get('type') != 'user': continue\n", "    if m.get('type') != 'user': continue\n    if left: later.append(line); continue\n")
sub("    if m.get('type') == 'control_response':\n", """    if m.get('type') == 'control_response':
        r = m['response']; left.discard(r['request_id'])
        open(T + '/reply.log', 'a').write(json.dumps({'sid': sid, 'id': r['request_id'], **r['response']}, ensure_ascii=False) + '\\\\n')
        if left: continue
""")
sub("    if 'ASK' in text.splitlines()[-1]:\n", """    if 'ASK3' in text.splitlines()[-1]:
        for k in '一二三':
            i = 'q%%d-%%s' %% (n, k); left.add(i)
            out({'type': 'control_request', 'request_id': i, 'request': {'subtype': 'can_use_tool', 'tool_name': 'AskUserQuestion', 'input': {'questions': [{'question': '第' + k + '題要選哪一個', 'header': k, 'options': [{'label': '甲'}, {'label': '乙'}], 'multiSelect': False}]}}})
        if 'CANCEL2' in text: left.discard('q%%d-二' %% n); out({'type': 'control_cancel_request', 'request_id': 'q%%d-二' %% n})
        if 'ENDTURN' in text: out({'type': 'result', 'subtype': 'success', 'is_error': False, 'duration_ms': 5, 'result': 'ok', 'total_cost_usd': 0})
        continue
    if 'ASK' in text.splitlines()[-1]:
""")
CODEX = r'''#!/usr/bin/env node
const fs = require('fs'), rl = require('readline').createInterface({ input: process.stdin }); let n = 0; const left = new Set();
const out = o => console.log(JSON.stringify({ jsonrpc: '2.0', ...o }));
rl.on('line', line => { const m = JSON.parse(line);
  if (m.method === 'initialize') return out({ id: m.id, result: {} });
  if (/^thread\/(start|resume)$/.test(m.method)) return out({ id: m.id, result: { thread: { id: 'thread-a' } } });
  if (m.method === 'turn/start') { n++; out({ id: m.id, result: { turn: { id: 'turn-' + n } } }); out({ method: 'turn/started', params: { turn: { id: 'turn-' + n } } });
    for (const k of [1, 2, 3]) { left.add(900 + k); out({ id: 900 + k, method: 'item/tool/requestUserInput', params: { threadId: 'thread-a', turnId: 'turn-' + n, itemId: 'i' + k, questions: [{ id: 'x', header: '', question: '第' + k + '題', options: [{ label: '甲' }, { label: '乙' }] }] } }); }
    return; }
  if (m.id >= 900 && !m.method) { left.delete(m.id); fs.appendFileSync('@T@/codex.log', JSON.stringify([m.id, m.result.answers.x.answers]) + '\n'); if (!left.size) out({ method: 'turn/completed', params: { turn: { id: 'turn-' + n, status: 'completed' } } }); return; }
  if (m.id && m.method) out({ id: m.id, result: {} });
});
'''
sub("users = [{'email'", "CX = f'{T}/codex.cjs'; open(CX, 'w').write(CODEX.replace('@T@', T)); os.chmod(CX, 0o755)\nusers = [{'email'")
sub("{'id': 'cv2', 'name': '另一支', 'provider': 'claude', 'bin': FAKE}", "{'id': 'cx', 'name': '假 Codex', 'provider': 'codex', 'bin': CX}")
exec(src)
res.clear()
def items(c, agent='cv'): return hist(c, agent)['items']
def qs(c, agent='cv'): return [i for i in items(c, agent) if i['t'] == 'question']
def sid(c): return json.load(open(f'{T}/data/cv.conversation-{c}.state.json')).get('sessionId')
def heard(c): return [x['text'] for x in stdin() if x['sid'] == sid(c)]
def replies(c): return [r for r in map(json.loads, open(f'{T}/reply.log', encoding='utf-8')) if r['sid'] == sid(c)] if os.path.exists(f'{T}/reply.log') else []
def done(c): return any(i.get('text') == '收到決定' for i in items(c)) and state(c) != 'decision'
def reboot(sig=signal.SIGTERM):
    global srv
    srv.send_signal(sig); srv.wait(10); srv = start(); assert wait(lambda: req('/api/agents')[0] == 200, 15)
def ask(ch, t='ASK3'):
    c = act('ticket', ticket={'id': ch * 24, 'no': '', 'title': '工單' + ch})[1]['id']; inject(one, t, conversation=c)
    assert wait(lambda: len(qs(c)) == 3), qs(c); return c
def ans(c, i, v=None, agent='cv', **k): return req(f'/api/agents/{agent}/answer', {'qid': qs(c, agent)[i]['qid'], 'conversation': c, 'answers': v and {qs(c, agent)[i]['questions'][0]['id']: v}, **k})
def picks(c): return [(q['answer'] or {}).get(q['questions'][0]['id']) for q in qs(c)]
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了'); one, mine = issue('one'), issue('cv'); req('/api/me/background', {'on': True})
    A = ask('a'); mark([q['answer'] for q in qs(A)] == [None] * 3 and state(A) == 'decision', '三題同時開著', qs(A))
    r = [ans(A, 0, '甲')]; mark(r[0][0] == 200 and state(A) == 'decision' and conv(A)['status'] == 'waiting', '先答第一題 → 收下，還有兩題就還是等你', r)
    mark('第二題' in conv(A)['asking']['text'], '「等你」清單顯示還沒答的最前面那一題', conv(A)['asking'])
    r += [ans(A, 2, '乙')]; r += [ans(A, 1, '乙')]
    mark([x[0] for x in r] == [200] * 3 and wait(lambda: done(A)) and picks(A) == ['甲', '乙', '乙'], '不照順序答也可以，全部答完 agent 接著做', (r, picks(A)))
    mark(sorted((x['id'][-1], x['behavior'], *x['updatedInput']['answers'].values()) for x in replies(A)) == sorted([('一', 'allow', '甲'), ('二', 'allow', '乙'), ('三', 'allow', '乙')]), 'CLI 每一題各收到自己的答案', replies(A))
    mark(ans(A, 0, '乙')[0] == 400, '答過的不能再答')
    C = ask('c'); ans(C, 0, '甲'); say(C, '其他的都選乙'); mark(wait(lambda: len(replies(C)) == 3) and [x['behavior'] for x in replies(C)] == ['allow', 'deny', 'deny'] and all('其他的都選乙' in x['message'] for x in replies(C)[1:]) and wait(lambda: got('其他的都選乙')), '主人直接打字 → 剩下的題目一次了結，不會卡住', replies(C))
    D = ask('d'); ans(D, 1, skip=True); mark(state(D) == 'decision' and len(replies(D)) == 1, '略過一題只略過那一題', replies(D))
    req('/api/agents/cv/interrupt', {'conversation': D}); mark(wait(lambda: len(replies(D)) == 3) and all(q['answer'] for q in qs(D)), '按中斷 → 每一題 CLI 都收到結果', (replies(D), qs(D)))
    E = ask('e', 'CANCEL2 ASK3'); mark(wait(lambda: (qs(E)[1]['answer'] or {}).get('skipped')) and state(E) == 'decision' and ans(E, 0, '甲')[0] == 200 and ans(E, 2, '甲')[0] == 200 and wait(lambda: done(E)), 'CLI 自己取消其中一題，其他題照答', qs(E))
    F = ask('f', 'ENDTURN ASK3'); mark(wait(lambda: all((q['answer'] or {}).get('skipped') for q in qs(F))) and wait(lambda: state(F) != 'decision'), '這一輪結束 → 沒答的全部收掉', qs(F))
    G = ask('1'); H1 = hist(G); send = lambda seen, t: req('/api/agents/cv/send', {'text': t, 'conversation': G, 'voice': True, 'age': 500, 'seen': seen}); q = qs(G)
    send([q[0]['id']], '只看到第一題時說的'); mark(wait(lambda: len(replies(G)) == 1) and [bool(x['answer']) for x in qs(G)] == [True, False, False], '說話時只看到第一題 → 只了結第一題', qs(G))
    stale = lambda t: inject(mine, 'x', session='cv', conversation=G, answer={'stale': True, 'question': t, 'note': '過時'})
    r = stale('第三題要選哪一個'); mark(r[0] == 200 and [bool(x['answer']) for x in qs(G)] == [True, False, True], '過時：依引的那一段收掉對的那一題', (r, qs(G)))
    r = stale('第一題要選哪一個'); mark(r[0] == 422 and not qs(G)[1]['answer'], '引到已經了結的題目 → 不會收錯', r)
    r = act('answered', id=G); mark(r[0] == 200 and wait(lambda: len(replies(G)) == 3), '「不用回答了」→ 剩下的都收掉', (r, qs(G)))
    # 重啟
    K, L, M, N = [ask(x) for x in '2345']; ans(K, 0, '甲'); reboot(); time.sleep(1); n0 = len(stdin())
    mark([[bool(q['answer']) for q in qs(c)] for c in (K, L, M, N)] == [[True, False, False]] + [[False] * 3] * 3 and all(state(c) == 'decision' for c in (K, L, M, N)), '重啟後沒答的每一題都還在', [picks(c) for c in (K, L, M, N)])
    r = ans(K, 2, '乙'); time.sleep(.5); mark(r[0] == 200 and len(stdin()) == n0 and state(K) == 'decision', '重啟後先答一題：收下，等其他題', r)
    reboot(signal.SIGKILL); r = ans(K, 1, '乙'); mark(r[0] == 200 and wait(lambda: len(heard(K)) == 2) and all(f'第{k}題要選哪一個\n→ {v}' in heard(K)[1] for k, v in zip('一二三', '甲乙乙')) and wait(lambda: state(K) == 'idle'), '全部答完一起送給 agent（含重啟前答的、又重啟過一次）', (r, heard(K)))
    ans(L, 0, '甲'); say(L, '剩下的都選乙'); mark(wait(lambda: got('剩下的都選乙')) and all(q['answer'] for q in qs(L)) and '→ 甲' in heard(L)[-1] and '第二題要選哪一個' in heard(L)[-1] and '第三題要選哪一個' in heard(L)[-1] and len(heard(L)) == 2, '重啟後直接打字 → 全部了結，附上原題與先答好的', heard(L))
    for i in range(3): ans(M, i, skip=True)
    mark(wait(lambda: len(heard(M)) == 2) and heard(M)[1].count('第') >= 3 and '略過' in heard(M)[1], '重啟後全部略過 → agent 知道', heard(M))
    req('/api/agents/cv/interrupt', {'conversation': N}); mark(wait(lambda: state(N) != 'decision') and all(q['answer'] for q in qs(N)) and len(heard(N)) == 1, '重啟後按中斷 → 全部收掉，不叫起 agent', qs(N))
    P = ask('6'); reboot(); ans(P, 0, '甲'); r = act('answered', id=P); mark(r[0] == 200 and wait(lambda: len(heard(P)) == 2) and '→ 甲' in heard(P)[1] and all(q['answer'] for q in qs(P)), '重啟後答一題、其他按「不用回答了」→ 答案沒有不見', heard(P))
    # Codex
    log = lambda: [json.loads(l) for l in open(f'{T}/codex.log')] if os.path.exists(f'{T}/codex.log') else []
    X = 'main'; req('/api/agents/cx/send', {'text': '開始'}); wait(lambda: len(qs(X, 'cx')) == 3)
    r = [ans(X, i, v, 'cx') for i, v in ((1, '乙'), (0, '甲'), (2, '甲'))]
    mark([x[0] for x in r] == [200] * 3 and wait(lambda: len(log()) == 3) and log() == [[902, ['乙']], [901, ['甲']], [903, ['甲']]] and wait(lambda: meta('cx')['status'] == 'idle'), 'Codex 三題各自可答', (r, log()))
    req('/api/agents/cx/send', {'text': '再來'}); wait(lambda: len(qs(X, 'cx')) == 6); req('/api/agents/cx/interrupt', {}); mark(wait(lambda: len(log()) == 6) and all(q['answer'] for q in qs(X, 'cx')), 'Codex 按中斷 → 三題都收到結果', log())
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    judge_srv.shutdown()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）'); print(''.join(l for l in open(f'{T}/server.log') if 'rror' in l)[-1500:])
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
