"""自動接下一步（tend.mjs／TEND_SCOPE_FILE）：工單一輪做完、沒寫在等什麼，就叫醒它自己選下一步；停放、上限、空轉。
準備段沿用 tend_test.py（埠 3941／3942、假工單庫 3943）。用法：cd /tmp && NODE=<node 20+> python3 <程式目錄>/test/next_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import os
_me = os.path.dirname(os.path.abspath(__file__))
P0 = open(os.path.join(_me, 'tend_test.py'), encoding='utf-8').read().split('\ntry:\n')[0].replace("'PORT = 3991; JPORT = 3992'", "'PORT = 3941; JPORT = 3942'").replace("aw-tend-", "aw-next-")
P0 = P0.replace("    if 'JOB:' in L:", """    if '接著做下一步' in text:
        f = T + '/act/' + os.environ['AGENT_WEB_CONVERSATION']; k = open(f).read() if os.path.exists(f) else ''
        if k == 'work': tool('cd /x && git commit -qm next', 'ok')
        if k == 'note': tool('python3 log.py note 看過了', 'ok')
    if 'JOB:' in L:""", 1)
P0 = P0.replace("srv = start()\"\"\")\nexec(HEAD)", """os.makedirs(f'{T}/act'); open(f'{T}/scope.md', 'w').write('範圍原文：測試過的可以自己做；發版要先問。')
open(f'{T}/cert-auth.mjs', 'w').write("export const identity = ({ subject }) => ({ token: aud => `${subject}|${aud}` });\\\\nexport const createPep = () => null;\\\\n")
TK, XK = {}, {}
class Lib(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        i = json.loads(self.rfile.read(int(self.headers['Content-Length']))).get('variables', {}).get('id'); K = XK if 'extra' in self.path else TK
        b = json.dumps({'data': {'backlogItem': {'id': i, 'status': K[i]} if i in K else None, 'backlogItems': []}}).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
lib = http.server.ThreadingHTTPServer(('127.0.0.1', 3943), Lib); threading.Thread(target=lib.serve_forever, daemon=True).start()
env.update(TODO_GRAPHQL='http://127.0.0.1:3943/graphql', TODO_AUD='service:lib', TODO_SUBJECT='agent:me', MAX_ACTIVE_TOTAL='20', TEND_NEXT_RUN='3', TEND_NEXT_DAY='5', TEND_NEXT_HOUR='50',
           TODO_EXTRA=json.dumps([{'name': '別台', 'url': 'http://127.0.0.1:3943/extra', 'aud': 'service:x', 'subject': 'agent:me'}]))
srv = start()\"\"\")\nexec(HEAD)""", 1)
assert 'scope.md' in P0 and "'work'" in P0
exec(P0)
UNIT = """
import * as M from './tend.mjs'; import fs from 'node:fs';
const ok = (c, m, x) => console.log((c ? '過  ' : '不過'), m, c ? '' : JSON.stringify(x));
const tool = (name, cmd) => ({ t: 'tool', name, input: JSON.stringify({ command: cmd }) }), P = (...a) => M.madeProgress(a);
ok(P(tool('Edit', '')) && P(tool('Bash', 'cd x && git -C a commit -m b')) && P(tool('Bash', 'systemd-run --user --unit=a b')) && P(tool('Shell', 'git push origin main')), '改檔、提交、推送、長工作算做出東西');
ok(!P(tool('Bash', 'python3 log.py note 進度')) && !P(tool('Bash', 'git status; git log')) && !P(tool('Read', 'a')) && !P(tool('Bash', 'send.sh x y')) && !P({ ...tool('Edit', ''), isError: true }), '只寫進度、查資料、傳話、改檔失敗不算');
const N = M.nextText('甲', 1, 8, '範圍'), u = (text, sourceAgent) => ({ t: 'user', text, sourceAgent }), e = { t: 'turn', ok: true };
ok(M.idleRounds([u('做'), e, u(N, '看門'), e, u(N, '看門'), e], '看門') === 2 && M.idleRounds([u(N, '看門'), e, u(N, '看門'), tool('Write', ''), e], '看門') === 0 && M.idleRounds([u(N, '看門'), e, u('有新消息', 'x'), e], '看門') === 0 && M.idleRounds([], '看門') === 0, '連續空轉的算法；別人說話就重算');
const d = fs.mkdtempSync('./n-'), T = new M.Tend(d), L = { run: 2, day: 3, hour: 4 }, H = 3600000; let t = Date.now(); const g = (c, h = 0) => T.nextGate('a', c, h, L, t);
T.nexted('a', 'x', t); T.nexted('a', 'x', t); ok(/2 輪/.test(g('x')) && g('x', t + 1) === '', '主人沒說話前的輪數；說話後重算'); T.nexted('a', 'x', t); ok(/一天/.test(g('x', t + 1)), '一天的輪數'); T.nexted('a', 'y', t); ok(g('z') === 'wait' && T.nextGate('b', 'z', 0, L, t) === '', '整個帳號一小時的輪數，不影響別人');
t += H + 1; ok(g('z') === '', '過一小時就放行'); T.save(); ok(new M.Tend(d).data.next['x'].length === 3, '重啟後記得'); ok(N.includes('不是主人說的話') && N.includes('範圍') && !/--park/.test(N), '訊息附上範圍原文');
"""
def uitems_of(agent, cid): return [i for i in json.load(open(f'{T}/data/{agent}.history.json' if cid == 'main' else f'{T}/data/{agent}.conversation-{cid}.history.json')) if i['t'] == 'user'] if os.path.exists(f'{T}/data/{agent}.history.json') else []
def nexts(c): return [i for i in tuser(c) if '接著做下一步' in i['text']]
def does(c, k): open(f'{T}/act/{c}', 'w').write(k)
def park(c, tok, **k): return inject(tok, 'x', session='cv', park={'conversation': c, **k})
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    open(f'{T}/unit3.mjs', 'w').write(UNIT); out = subprocess.run([NODE, 'unit3.mjs'], cwd=T, capture_output=True, text=True); print(out.stdout, out.stderr[-600:]); res.extend(l.startswith('過') for l in out.stdout.splitlines()); mark(len(out.stdout.splitlines()) == 9, '單元檢查跑完')
    one = issue('one'); mine = issue('cv'); req('/api/me/background', {'on': True})
    A, Bk, C, D, E, F = [ticket(x, n) for x, n in zip('abcdef', ['會做事的', '空轉的', '別台的', '已結案的', '等批准的', '驗收：別動'])]
    TK.update({'a' * 24: 'in_progress', 'b' * 24: 'in_progress', 'd' * 24: 'done', 'e' * 24: 'pending_review', 'f' * 24: 'in_progress'}); XK['c' * 24] = 'in_progress'
    does(A, 'work'); does(Bk, 'note')
    for c in (A, Bk, C, D, E, F): inject(one, '先做一段', conversation=c)
    wait(lambda: all(state(c) == 'idle' for c in (A, Bk, C, D, E, F)))
    req('/api/me/background', {'tend': True, 'lead': 'cv2'}); time.sleep(6); mark(not any(nexts(c) for c in (A, Bk)), '沒設自主範圍：照舊停著，什麼都不送')
    srv.terminate(); srv.wait(10); env['TEND_SCOPE_FILE'] = f'{T}/scope.md'; srv = start(); wait(lambda: req('/api/agents')[0] == 200, 15)
    mark(wait(lambda: nexts(A), 15) and '發版要先問' in nexts(A)[0]['text'] and '不是主人說的話' in nexts(A)[0]['text'], '開啟前就停著的工單：叫醒選下一步，附範圍原文', tendlog()[:3])
    mark(wait(lambda: len(nexts(A)) == 3, 30), '有做出東西就一直往前', len(nexts(A))); time.sleep(6)
    mark(len(nexts(A)) == 3 and wait(lambda: any('已經自己接了 3 輪' in i['text'] for i in uitems_of('cv2', 'main')), 15), '到上限就停，交給主對話', (len(nexts(A)), tendlog()[:4]))
    mark(len(nexts(Bk)) == 2 and any('連續 2 輪沒有做出東西' in i['text'] for i in uitems_of('cv2', 'main')), '連續兩輪空轉：停下來交給主對話', (len(nexts(Bk)), tendlog()[:4]))
    mark(not any(nexts(c) for c in (C, D, E, F)), '別台主機的、已結案的、等主人驗收的、另有流程在催的：不推')
    # ── 停放 ──
    G = ticket('0', '停放的'); TK['0' * 24] = 'in_progress'; does(G, 'work')
    mark(park(G, one, who='owner', what='請決定甲案或乙案')[0] == 404 and park(G, mine, who='owner', what='短')[0] == 422 and park('main', mine, who='owner', what='請決定甲案或乙案')[0] == 422 and park(G, mine, who='other', what='等隊友回覆結果')[0] == 422, '別的 agent 不能停放；理由太短、人的對話、沒寫多久都退回')
    inject(one, 'HOLD:g', conversation=G); wait(lambda: state(G) == 'running'); r = park(G, mine, who='owner', what='請決定甲案或乙案，我建議甲案'); release('g')
    mark(r[0] == 200 and wait(lambda: state(G) == 'decision') and '甲案' in conv(G)['ask']['why'], '停放等主人 → 算「等你」，寫明題目', (r, conv(G))); time.sleep(6); mark(not nexts(G), '等主人的不會被叫去接下一步')
    inject(one, 'HOLD:h', conversation=G); wait(lambda: state(G) == 'running'); r = park(G, mine, who='other', what='等隊友回覆結果', minutes=0.6); release('h')
    mark(r[0] == 200 and wait(lambda: state(G) == 'peer') and '等隊友' in conv(G)['work']['peer'], '停放等別人 → 寫明等什麼', (r, conv(G))); time.sleep(6); mark(not nexts(G) and not did(G), '還沒到時間不叫')
    mark(wait(lambda: did(G), 45) and '時間到了' in tuser(G)[-1]['text'], '到時間 → 叫回來看', (tendlog()[:2], conv(G)))
    # ── 完成只報一次 ──
    req('/api/agents/cv2/send', {'text': '我在', 'conversation': 'main'}); time.sleep(3); K = ticket('9', '做完的'); TK['9' * 24] = 'done'; inject(one, '先做一段', conversation=K); mark(wait(lambda: did(K, 'report'), 20), '工單完成 → 回報主對話', tendlog()[:3]); time.sleep(10); mark(len(did(K, 'report')) == 1, '同一件完成只報一次', did(K, 'report'))
    # ── 主人停得住 ──
    k = len(nexts(G)); req('/api/me/background', {'tend': False}); n = len(tendlog()); inject(one, '再做一段', conversation=G); wait(lambda: state(G) == 'idle'); time.sleep(5); mark(len(tendlog()) == n and len(nexts(G)) <= k + 1, '主人關掉看門：不再接下一步')
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    judge_srv.shutdown(); lib.shutdown()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）')
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
