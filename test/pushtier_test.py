"""推播分級（pushtier.mjs、PUSH_TIERS=1）：只推要主人決定的與失敗、安靜時段不推、過後合併一則。
另起測試實例（埠 3989／3990、暫存目錄），不碰正式服務。需要 playwright。用法：cd /tmp && NODE=<node 20+> python3 <程式目錄>/test/pushtier_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import os, re
# 測試實例、假 agent、假判斷模型沿用 route_test.py 的準備段（到 try: 之前）
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'route_test.py'), encoding='utf-8').read().split('\ntry:\n')[0].replace('PORT = 3976; JPORT = 3988', 'PORT = 3989; JPORT = 3990').replace("'request_id': 'q%%d' %% n", "'request_id': 'q%%d-%%d' %% (os.getpid(), n)").replace("prefix='aw-route-'", "prefix='aw-tier-'").replace("SPEAK_MODEL='off'", "SPEAK_MODEL='off', PUSH_ENDPOINT_HOSTS='127.0.0.1'", 1))
res.clear()
def notes(): return [n for n in req('/api/notifications')[1]['notes'] if n.get('source') == 'agent-web']
def ext(**k): return local('/api/notify', {'to': EMAIL, 'title': 'x', **k})[1]
def boot(**e):
    global srv
    srv.terminate(); srv.wait(10); env.update(e); srv = start(); wait(lambda: req('/api/agents')[0] == 200, 15)
UNIT = """
import { Tiers, parseQuiet, inQuiet, sameAsk } from './pushtier.mjs'; import fs from 'node:fs';
const ok = (c, m) => console.log((c ? '過  ' : '不過'), m), d = fs.mkdtempSync('./unit-'); let h = 12; const q = parseQuiet('23-7');
ok(q[0] === 23 && [23, 0, 6].every(x => inQuiet(x, q)) && [7, 12, 22].every(x => !inQuiet(x, q)) && !parseQuiet('') && !parseQuiet('25-3') && inQuiet(13, parseQuiet('12-14')), '安靜時段：跨午夜、起訖邊界、寫錯不啟用');
const it = (k, kind = 'ask', x = {}) => ({ key: k, kind, title: k, text: '', ...x }), t = new Tiers(d, { delay: 20, quiet: q, hour: () => h });
ok(!t.due('a', [it('old')], 0).length && !t.due('a', [it('old')], 1000).length, '剛啟用：原本就在的不補推');
ok(!t.due('a', [it('k')], 2000).length && !t.due('a', [], 2010).length && !t.due('a', [it('k')], 2030).length, '沒開滿時間就解決：不推，再出現重新算');
ok(t.due('a', [it('k')], 2060).length === 1 && !t.due('a', [it('k')], 9000).length, '開滿時間推一次，不重複');
const v = { viewing: true }; ok(!t.due('a', [it('v', 'ask', v)], 9100).length && !t.due('a', [it('v', 'ask', v)], 9200).length && t.due('a', [it('v')], 9300).length === 1, '正在看那一串：不推；離開還沒回才推');
h = 23; const all = [it('n1', 'fail'), it('n2'), it('n3')]; t.due('a', all, 10000); t.hold('a', { level: 'fail', title: '外部', body: '備份失敗' }); ok(!t.due('a', all, 20000).length, '安靜時段不推');
h = 7; const m = t.due('a', all.slice(0, 2), 30000); ok(m.map(x => x.title).join() === 'n2,n1,外部' && !t.due('a', all.slice(0, 2), 40000).length, '早上合併成一次：只剩還沒解決的，要決定的排前面');
h = 23; t.hold('a', { level: 'ask', title: '外二', body: '' }); h = 8; const r = new Tiers(d, { delay: 20, quiet: q, hour: () => h }); ok(r.due('a', all.slice(0, 2), 50000).map(x => x.title).join() === '外二', '重啟後：推過的不重推，留著的還在');
const s = (k, x = {}) => it(k, 'fail', { same: 's1', ...x }), z = new Tiers(d + '/', { delay: 0, hour: () => 12 }); z.data = { a: { told: {}, held: [] } }; const H = 3600000;
ok(z.due('a', [s('f1')], H).length === 1 && !z.due('a', [s('f2')], 2 * H).length && z.due('a', [s('f3', { same: 's2' })], 2 * H).length === 1 && z.due('a', [s('f4')], 8 * H).length === 1, '同一個錯誤六小時內只推一次；換別的錯誤、過了時間照推');
const Q = '備份跑完了。 還在等主人決定：每天 04:00 的異地備份要不要先停？', Q2 = Q.replace('。 還', '。\\n\\n 還') + ' ';
ok(sameAsk(Q, Q) && sameAsk(Q, Q2), '同一件事：全文一樣，只有空白、換行不同也算');
const diff = [['要我刪掉 demo-app 的這 6 個 git 鎖檔嗎？', '要我刪掉 demo-app 的這 4 個 git 鎖檔嗎？'], ['要不要把 r100 發到 web01 和 web02？', '要不要把 r100 發到 web01？'], ['要不要把 r100 發到 web01？', '要不要把 r100 發到 web01 和 web02？'],
  ['r100 已經打包完成並放到 pkg 目錄。', 'r100 已經打包完成並放到 pkg 目錄。但 list.txt 指向的檔案不存在，需要你處理。'], ['1.0.7 測完了。要發嗎？', '1.0.7 測壞了。要發嗎？'], ['1.0.7 測完了。要發嗎？', '1.0.8 測完了。要發嗎？'], ['溫度設 -5 度可以嗎？', '溫度設 5 度可以嗎？'],
  ['請看 https://x.tw/a 可以嗎？', '請看 https://x.tw/b 可以嗎？'], [Q, Q + ' 另外，要不要重啟 docker？'], ['備份成功。每天 04:00 的異地備份要不要先停？', '備份失敗。每天 04:00 的異地備份要不要先停？'], ['', Q], [Q, ''], ['', '']].filter(([x, y]) => sameAsk(x, y));
ok(!diff.length, '內容有任何不同就不是同一件：對象多少、數量、正負號、連結、前後文、多一句 ' + JSON.stringify(diff));
const g = new Tiers(d + '/', { delay: 0, hour: () => 12 }), M = 60000, w = (k, text, conv = 'c1', x = {}) => ({ key: k, kind: 'ask', title: k, text, conv, ...x }), go = (x, at) => g.due('a', [x], at).map(y => y.again ? '靜' : '響').join(); g.data = { a: { told: {}, held: [] } };
ok([go(w('a:1', Q), 1 * M), go(w('a:2', Q2), 5 * M), go(w('a:3', Q, 'c2'), 6 * M), go(w('a:4', '要不要重啟 docker，讓打包恢復？'), 7 * M), go(w('a:5', Q), 32 * M)].join() === '響,靜,響,響,響', '30 分鐘內同一件不響；別串、新題目、過了 30 分鐘照響');
ok(go(w('a:6', Q), 40 * M) === '靜' && (g.heard('a', 'c1'), go(w('a:7', Q), 41 * M)) === '響' && go(w('q:8', Q), 42 * M) === '響', '主人回過話之後再問同一句：響；提問卡片每張都響');
ok(go(w('a:11', '…要發嗎？', 'c4', { sum: 'x1' }), 42 * M) === '響' && go(w('a:12', '…要發嗎？', 'c4', { sum: 'x2' }), 42 * M) === '響' && go(w('a:13', '…要發嗎？', 'c4', { sum: 'x2' }), 42 * M) === '靜', '顯示的那一段一樣、全文不同：照響');
const g2 = new Tiers(d + '/', { delay: 0, hour: () => 12 }); ok(g2.due('a', [w('a:9', Q), w('a:10', '要不要換掉知識庫的舊金鑰？', 'c3')], 43 * M).map(y => y.key + (y.again ? '靜' : '響')).join() === 'a:9靜,a:10響', '重啟後還記得；同時好幾件時只收掉重複的那件');
"""
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    open(f'{T}/unit2.mjs', 'w').write(UNIT); out = subprocess.run([NODE, 'unit2.mjs'], cwd=T, capture_output=True, text=True); print(out.stdout, out.stderr[-600:])
    res.extend(l.startswith('過') for l in out.stdout.splitlines()); mark(out.returncode == 0 and len(out.stdout.splitlines()) == 15, '單元檢查跑完')
    one, two = issue('one'), issue('two'); req('/api/me/background', {'on': True})
    from cryptography.hazmat.primitives.asymmetric import ec; from cryptography.hazmat.primitives import serialization as se
    pt = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(se.Encoding.X962, se.PublicFormat.UncompressedPoint)      # 訂閱要是真的曲線點
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b'=').decode()
    mark(req('/api/push/subscribe', {'subscription': {'endpoint': 'https://127.0.0.1:9/x', 'keys': {'p256dh': b64(pt), 'auth': b64(os.urandom(16))}}})[1].get('devices') == 1, '有一台裝置')
    mark(ext()['devices'] == 1, '預設關：外部通知照推，和以前一樣')
    # ── 啟用 ──
    boot(PUSH_TIERS='1', PUSH_DELAY_SEC='2', PUSH_QUIET=''); time.sleep(3)
    r = ext(); mark(r['devices'] == 0 and r.get('listed') == 1, '一般通知只進清單、不推', r)
    mark(all(ext(level=l)['devices'] == 1 for l in ('ask', 'fail', 'requested')), '要決定、失敗、主人剛要的：推')
    inject(one, '做好了'); time.sleep(4); mark(not notes(), '做完了不推', notes())
    a = inject(two, 'ASK 選一個')[1]['conversation']; mark(wait(lambda: len(notes()) == 1), '提問 → 推一則'); n = notes()[0]
    mark(n['level'] == 'ask' and '要你決定' in n['title'] and '要哪個' in n['body'] and n['url'] == f'./#cv/{a}', '寫明哪一件、問什麼，連到那一串', n)
    mark(re.search('要你決定：.*要哪個', n['title']) and 'two｜' not in n['title'], '來源的背景對話：標題是這次問的事，不是第一則來訊', n['title'])
    b = inject(one, 'DIE')[1]['conversation']; mark(wait(lambda: len(notes()) == 2, 25) and notes()[0]['level'] == 'fail' and '失敗' in notes()[0]['title'], '失敗 → 推一則', notes()[:1]); time.sleep(4); mark(len(notes()) == 2, '同一件不重複推', notes())
    # ── 畫面 ──
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch(); cx = br.new_context(viewport={'width': 390, 'height': 800}, service_workers='block', locale='zh-TW'); cx.add_cookies([{'name': 'agentweb', 'value': cookie(EMAIL).split('=', 1)[1], 'url': B}])
        g = cx.new_page(); g.set_default_timeout(8000); errs = []; g.on('pageerror', lambda e: errs.append(str(e))); on = lambda p=None: (p or g).locator('#log', has_text='要哪個')
        g.goto(B + f'/#cv/{a}'); on().wait_for(); mark(True, '從推播開新視窗：直接到那一題')
        g.evaluate("openLink('./#cv/main')"); on().wait_for(state='hidden'); g.evaluate(f"openLink('./#cv/{a}')"); on().wait_for(); mark(True, '已經開著的視窗：切過去')
        p2 = cx.new_page(); p2.on('pageerror', lambda e: errs.append(str(e))); p2.goto(B + '/#wait'); p2.locator('#workPanel:not([hidden])').wait_for(timeout=8000); mark(p2.locator('#workPanel .wq:not(.grp)').count() >= 1, '合併的那則：打開「等你」清單')
        mark(not errs, '沒有 JS 錯誤', errs); br.close()
    # ── 同一串又有事：推新的，清單只留最新一則 ──
    old = notes(); was = [x for x in old if x['url'] == f'./#cv/{a}']; q = [i for i in json.load(open(f'{T}/data/cv.conversation-{a}.history.json')) if i['t'] == 'question'][-1]; req('/api/agents/cv/answer', {'qid': q['qid'], 'conversation': a, 'answers': {'要哪個': '甲'}})
    wait(lambda: state(a) not in ('decision', 'running', 'queued')); r = req('/api/agents/cv/send', {'text': 'ASK 又一題', 'conversation': a})
    same = lambda: [x for x in notes() if x['url'] == f'./#cv/{a}']; mark(len(was) == 1 and wait(lambda: same() and same()[0]['id'] != was[0]['id'], 15) and len(same()) == 1 and len(notes()) == len(old), '同一串又問一題：推新的，清單裡蓋掉舊的那則', [r, same()])
    # ── 同一件事 30 分鐘內不重複響（用文字問的）──
    logs = lambda: open(f'{T}/server.log').read(); quiet = lambda: logs().count('30 分鐘內不再響'); rang = lambda: len(re.findall('推播分級 .* 件 ', logs())); X = '每天 04:00 的異地備份要不要先停？請回「停」'
    three = issue('three'); r0 = rang(); k3 = inject(three, X)[1]['conversation']; mark(wait(lambda: rang() == r0 + 1, 15), '用文字問的：響一次'); mine = lambda: [x for x in notes() if x['url'] == f'./#cv/{k3}']; i0 = mine()[0]['id']
    inject(three, X, conversation=k3); mark(wait(lambda: quiet() == 1, 15) and rang() == r0 + 1 and len(mine()) == 1 and mine()[0]['id'] != i0, '同一件事又問：不響，清單換成最新的一則', [quiet(), rang(), r0])
    inject(three, '知識庫的舊金鑰要不要換掉？請回「換」', conversation=k3); mark(wait(lambda: rang() == r0 + 2, 15), '同一串問了新題目：照響')
    req('/api/agents/cv/send', {'text': '先不要', 'conversation': k3}); time.sleep(1.5); inject(three, X, conversation=k3); mark(wait(lambda: rang() == r0 + 3, 15) and quiet() == 1, '主人回過話，再問同一句：照響', [quiet(), rang(), r0])
    r1, q1 = rang(), quiet(); L = '說明' * 200 + X; inject(three, '備份成功。' + L, conversation=k3); mark(wait(lambda: rang() == r1 + 1, 15), '長訊息：響'); b1 = mine()[0]['body']
    inject(three, '備份失敗。' + L, conversation=k3); mark(wait(lambda: rang() == r1 + 2, 15) and quiet() == q1 and mine()[0]['body'] == b1, '清單上顯示的一樣，但前面被截掉的地方不同：照響', [quiet(), q1, rang(), r1])
    act('close', id=k3)
    # ── 安靜時段 ──
    hr = time.localtime().tm_hour; k = len(notes()); boot(PUSH_QUIET=f'{hr}-{(hr + 2) % 24}')
    q = [i for i in json.load(open(f'{T}/data/cv.conversation-{a}.history.json')) if i['t'] == 'question'][-1]; r = req('/api/agents/cv/answer', {'qid': q['qid'], 'conversation': a, 'answers': {'要哪個': '甲'}})      # 重啟前那題還留著：先答掉，下一則才讀得到
    mark(r[0] == 200 and wait(lambda: state(a) not in ('decision', 'running', 'queued')), '重啟前沒答的題，重啟後在原來的地方答得掉', [r, state(a)])
    c1 = inject(two, 'ASK 夜裡')[1]['conversation']; c2 = inject(one, 'DIE')[1]['conversation']; r = ext(level='fail', title='備份失敗'); mark(r['devices'] == 0 and r.get('held') == 1, '安靜時段：外部的失敗先留著', r)
    wait(lambda: state(c2) == 'failed' and state(c1) == 'decision', 25); time.sleep(4); mark(len(notes()) == k, '安靜時段不推', notes()[:2])
    boot(PUSH_QUIET=f'{(hr + 3) % 24}-{(hr + 4) % 24}'); mark(wait(lambda: len(notes()) > k, 15), '過後推'); time.sleep(4); n = notes()[0]
    mark(len(notes()) == k + 1 and '1 件要你決定' in n['title'] and '1 件失敗' in n['title'] and '備份失敗' in n['body'] and '要哪個' in n['body'] and n['url'] == './#wait', '合併成一則：含留著的外部通知（重啟時沒答的題還在等，照樣算要決定；重複的同一個錯誤不再算）', notes()[:2])
    boot(PUSH_QUIET=f'{hr}-{(hr + 2) % 24}'); ext(level='fail', title='只有這一件', url='https://example.com/log'); k = len(notes()); boot(PUSH_QUIET=f'{(hr + 3) % 24}-{(hr + 4) % 24}'); mark(wait(lambda: len(notes()) > k, 15) and '只有這一件' in notes()[0]['title'] and notes()[0]['url'] == 'https://example.com/log', '只留了一件外部通知：過後單獨推、連結還在', notes()[:1])
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    judge_srv.shutdown()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）')
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
