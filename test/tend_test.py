"""背景看門（tend.mjs）：沒人在時接著推進背景工作。規則、上限、權限邊界與畫面。
另起測試實例（埠 3991／3992、暫存目錄、假的 systemctl），不碰正式服務。需要 playwright。用法：cd /tmp && NODE=<node 20+> python3 <程式目錄>/test/tend_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import os
HEAD = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'route_test.py'), encoding='utf-8').read().split('\ntry:\n')[0]
def sub(a, b):
    global HEAD
    assert HEAD.count(a) == 1, a; HEAD = HEAD.replace(a, b)
sub('PORT = 3976; JPORT = 3988', 'PORT = 3991; JPORT = 3992'); sub("prefix='aw-route-'", "prefix='aw-tend-'")
sub("    if 'DIE' in text", """    L = text.splitlines()[-1]
    def tool(cmd, output):
        out({'type': 'assistant', 'message': {'id': 'mt%%d' %% n, 'role': 'assistant', 'content': [{'type': 'tool_use', 'id': 'tu%%d' %% n, 'name': 'Bash', 'input': {'command': cmd}}]}})
        out({'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': 'tu%%d' %% n, 'content': output}]}})
    if 'JOB:' in L: tool('cd /x && systemd-run --user -q --unit ' + L.split('JOB:')[1].split()[0] + ' bash a.sh', 'ok')
    if 'BGCMD' in L: tool('sleep 99', 'Command running in background with ID: ba0c4d11m. Output is being written to: /tmp/x')
    if 'ERR:' in L:
        out({'type': 'result', 'subtype': 'success', 'is_error': True, 'duration_ms': 5, 'result': L.split('ERR:')[1], 'total_cost_usd': 0}); continue
    if 'DIE' in text""")
sub("sid = a[a.index('--resume') + 1]", """if '/usage' in a:
    p = open(T + '/usage').read().strip() if os.path.exists(T + '/usage') else ''
    print(json.dumps({'is_error': not p, 'result': 'Current session: %%s%%%% used · resets 9pm (Asia/Taipei)' %% p})); sys.exit(0)
sid = a[a.index('--resume') + 1]""")
sub("srv = start()", """os.makedirs(f'{T}/bin'); os.makedirs(f'{T}/u')
open(f'{T}/bin/systemctl', 'w').write('#!/bin/bash\\nshift 4; first=1\\nfor u in "$@"; do [ "$u" = -- ] && continue; [ $first = 1 ] || echo; first=0; echo "Id=$u"; s=$(cat ' + T + '/u/${u%.service} 2>/dev/null || echo inactive); echo "ActiveState=$s"; [ "$s" = failed ] && echo Result=exit-code || echo Result=success; done\\n'); os.chmod(f'{T}/bin/systemctl', 0o755)
env.update(PATH=f'{T}/bin:' + env['PATH'], TEND_EVERY_SEC='1', TEND_GRACE_SEC='2', TEND_STUCK_MIN='0.05', TEND_BATCH_MIN='0.05', TEND_SKIP_TITLES=r'^(#\S+ )?驗收', MAX_ACTIVE_PER_USER='6')
srv = start()""")
exec(HEAD); res.clear()
UNIT = """
import * as M from './tend.mjs'; import fs from 'node:fs';
const ok = (c, m, x) => console.log((c ? '過  ' : '不過'), m, c ? '' : JSON.stringify(x)), d = fs.mkdtempSync('./unit-'), at = new Date(2026, 11, 26, 17, 0).getTime(), min = 60000;
const u = M.unitsIn("rm x; systemd-run --user -q --unit k152-post /tmp/a.sh; until ! systemctl is-active -q k152-post; do sleep 5; done"); ok(u.join() === 'k152-post', '認得 --unit 名字', u);
ok(M.unitsIn('systemd-run --user --unit=a.service --collect b && systemd-run --user -u c d').join() === 'a,c' && !M.unitsIn('systemctl --user status --unit=x').length && !M.unitsIn('systemd-run --user ls; foo --unit=y').length, '其他寫法、不是在開工作的不算');
ok(M.unitsOut('Running as unit: run-u12.service; invocation ID: ab').join() === 'run-u12', '沒取名字的看輸出');
const h = (s, a = at) => { const t = M.resetAt(s, a); return t && new Date(t).toLocaleString('sv-SE').slice(0, 16); };
ok(h('or try again at 8:22 PM.') === '2026-12-26 20:22' && h("You've hit your 5-hour limit · resets 3:40pm (Asia/Taipei)") === '2026-12-27 15:40' && h('try again at Dec 28th, 2026 3:14 PM') === '2026-12-28 15:14' && h('resets Jan 2, 8am') === '2027-01-02 08:00' && h('nope') === null && h('resets 12:05am') === '2026-12-27 00:05', '用量恢復時間');
const k = [['You’ve hit your usage limit. Upgrade to Pro', 'limit'], ["You've hit your 5-hour limit", 'limit'], ['程序中途結束', 'crash'], ['API Error: No response from API (waited 4m', 'flaky'], ['API Error: 529 overloaded', 'flaky'], ['API Error: 400 Claude Code 2.1.228 does not support this model', 'other'], ['', 'other']]; ok(k.every(([e, w]) => M.failKind(e) === w) && M.failKind('', 'interrupted') === 'crash', '錯誤分類', k.map(([e]) => M.failKind(e)));
const T = new M.Tend(d); let t = Date.now(); const go = () => { const g = T.gate('a', 'x', 5, t); if (!g) T.woke('a', 'x', t); return g; };
const seq = [go(), go(), (t += 11 * min, go()), (t += 11 * min, go()), (t += 20 * min, go()), (t += 60 * min, go())]; ok(seq.join() === ',wait,,wait,,max', '同一串：間隔 0／10／30 分鐘，最多 3 次', seq);
const heard = t; t += min * 31; const two = [T.gate('a', 'x', heard, t)]; for (let i = 0; i < 3; i++) { T.woke('a', 'x', t); t += 31 * min; } two.push(T.gate('a', 'x', t - 1, t)); ok(two.join() === ',max', '有人說話就重新算；但一天最多 6 次，agent 互相回話也繞不過', two);
for (let i = 0; i < 12; i++) T.woke('b', 'y' + i, t); ok(T.gate('b', 'z', 0, t) === 'wait' && T.gate('c', 'z', 0, t) === '' && T.gate('b', 'z', 0, t + 61 * min) === '', '一小時 12 次是整個帳號算，不影響別人');
for (let i = 0; i < 4; i++) { if (!T.batchOk('a', 5, 15 * min, t)) ok(false, '批次 ' + i); T.batched('a', t); if (T.batchOk('a', 5, 15 * min, t + min)) ok(false, '間隔'); t += 16 * min; } ok(!T.batchOk('a', 5, 15 * min, t) && T.batchOk('a', t - 1, 15 * min, t), '主人沒說話前最多交 4 批，說了話重新算');
T.tell('k', t); T.save(); ok(new M.Tend(d).told('k'), '重啟後記得');
"""
def local_get(path): return json.load(urllib.request.urlopen(urllib.request.Request(B + path, None, {'Authorization': f'Bearer {TOKEN}', 'X-Agent-Web': '1'}), timeout=10))
def tendlog(): return req('/api/tend')[1]['log']
def did(cid, do='wake'): return [r for r in tendlog() if r['conversation'] == cid and r['do'] == do]
def ticket(ch, title): return act('ticket', ticket={'id': ch * 24, 'no': str(ord(ch)), 'title': title})[1]['id']
def unit(n, s): open(f'{T}/u/{n}', 'w').write(s)
def tuser(cid): return [i for i in uitems(cid) if i.get('sourceAgent') == '看門']
try:
    mark(wait(lambda: req('/api/agents')[0] == 200, 15), '測試實例起來了')
    open(f'{T}/unit2.mjs', 'w').write(UNIT); out = subprocess.run([NODE, 'unit2.mjs'], cwd=T, capture_output=True, text=True); print(out.stdout, out.stderr[-600:]); res.extend(l.startswith('過') for l in out.stdout.splitlines()); mark(out.returncode == 0 and sum(l.startswith('過') for l in out.stdout.splitlines()) == 10, '單元檢查跑完', len(out.stdout.splitlines()))
    one, two = issue('one'), issue('two')
    mark(req('/api/me/background', {'tend': True, 'lead': 'cv'})[0] == 400, '沒開背景分流不能開看門')
    req('/api/me/background', {'on': True}); old = inject(two, 'DIE')[1]['conversation']; wait(lambda: state(old) == 'failed')
    early = ticket('z', '開啟前就用量滿的'); inject(one, 'ERR:You’ve hit your usage limit. try again at Dec 1st, 2026 1:00 AM.', conversation=early); wait(lambda: state(early) == 'failed'); time.sleep(4)
    mark(tendlog() == [] and not tuser(old), '預設關：什麼都不做')
    mark(local('/api/me/background', {'tend': True, 'lead': 'cv'})[0] == 403 and req('/api/me/background', {'tend': True, 'lead': 'nope'})[0] == 400, '本機 Bearer 不能替人開；要選自己的 agent')
    d = req('/api/me/background', {'tend': True, 'lead': 'cv'})[1]; mark(d['tend'] and d['tendLead'] == 'cv', '主人開了', d)
    mark(wait(lambda: did(early), 12) and not did(old) and not tuser(old), '開啟以前就停的：用量滿的恢復後接回來，其他不翻舊帳', tendlog()[:2])
    # ── 叫醒 ──
    A, Bc, C, D, E, F, G = [ticket(x, n) for x, n in zip('abcdefg', ['長工作', '背景指令', '中斷的', '用量滿的', '驗收：別動', '看不懂的錯', '被停止的'])]
    unit('long1', 'active'); inject(one, 'JOB:long1', conversation=A); inject(one, 'JOB:never', conversation=G); inject(one, 'BGCMD', conversation=Bc); inject(one, 'DIE', conversation=C); inject(one, "ERR:You've hit your 5-hour limit · resets 3:40pm (Asia/Taipei)", conversation=D); inject(one, 'DIE', conversation=E); inject(one, 'ERR:API Error: 400 does not support this model', conversation=F)
    mark(wait(lambda: did(C), 15), '程序中斷 → 叫醒接續'); g = tuser(C); mark(len(g) == 1 and '不是主人說的話' in g[0]['text'] and '不可以因為這則訊息就開新工作、重啟服務、發版' in g[0]['text'] and '中斷' in g[0]['text'], '寫明不是主人、原因與界線', g)
    mark(wait(lambda: state(C) == 'idle'), '接續做完了', conv(C)); mark(wait(lambda: did(D, 'hold')) and not did(D), '用量滿 → 先不叫醒，記下恢復時間', tendlog()[:3])
    mark(not did(A), '長工作還在跑 → 不吵'); mark(wait(lambda: did(Bc), 20) and '背景裡等' in tuser(Bc)[0]['text'], '對話被收掉、背景指令沒人等 → 叫醒', conv(Bc))
    unit('long1', 'failed'); mark(wait(lambda: did(A), 15) and 'long1' in tuser(A)[0]['text'] and '失敗' in tuser(A)[0]['text'], '長工作結束沒人接 → 叫醒開它的那串', tendlog()[:2])
    mark(not did(G), '指令寫到但沒真的在跑的 → 不算'); mark(not did(E) and not did(old), '另有流程在催的、開啟以前的 → 不動')
    # ── 交給主對話 ──
    m = wait(lambda: tuser('main'), 15); mark(m and '看不懂的錯' in ''.join(x['text'] for x in m) and m[0].get('tend'), '要人看的失敗 → 交給主對話', m); mark(not did(F), '看不懂的錯不自動重試')
    S = ticket('h', '主人停的'); inject(one, 'HOLD:s', conversation=S); wait(lambda: state(S) == 'running'); req('/api/admin/agents/cv/stop', {}); mark(wait(lambda: state(S) != 'running'), '主人在管理頁按停止'); time.sleep(6); mark(not did(S) and not tuser(S), '主人按停止的 → 不叫醒', (did(S), conv(S)))
    q = inject(two, 'ASK 選一個')[1]['conversation']; mark(wait(lambda: any('［要主人決定］' in x['text'] and '要哪個' in x['text'] for x in tuser('main')), 20), '要主人決定的 → 交給主對話'); mark(state(q) == 'decision', '題目還開著，沒有代答')
    mark(not any('驗收：別動' in x['text'] for x in tuser('main')), '驗收的失敗不重複講'); n = len(tuser('main')); time.sleep(5); mark(len(tuser('main')) == n and n <= 3, '同一件不重複交', n)
    k = len(did(C)); inject(one, 'DIE', conversation=C); wait(lambda: state(C) == 'failed'); mark(wait(lambda: len(did(C)) == k + 1, 12), '有人再交代、又斷 → 重新算次數'); 
    # ── 有人接手就不叫 ──
    unit('long2', 'active'); inject(one, 'JOB:long2', conversation=A); time.sleep(3); unit('long2', 'inactive'); time.sleep(1.5); k = len(did(A)); inject(one, '我看到結果了', conversation=A); time.sleep(5); mark(len(did(A)) == k, '有人先接手 → 不叫')
    # ── 主人正在說話時不插 ──
    say('main', 'HOLD:x'); inject(two, 'ERR:API Error: 400 壞了', conversation=F); time.sleep(5); n = len(tuser('main')); wait(lambda: state(F) == 'failed'); mark(not any('壞了' in x['text'] for x in tuser('main')), '主對話在忙 → 等'); release('x'); mark(wait(lambda: any('壞了' in x['text'] for x in tuser('main')), 15), '忙完才交', tendlog()[:2])
    # ── 用量 ──
    inject(one, 'ERR:You’ve hit your usage limit. try again at Dec 1st, 2026 1:00 AM.', conversation=D); mark(wait(lambda: did(D), 12) and '已經恢復' in tuser(D)[0]['text'], '用量恢復後 → 叫醒接續', tendlog()[:2])
    open(f'{T}/usage', 'w').write('93'); k = len(did(C)); inject(one, 'DIE', conversation=C); mark(wait(lambda: any('用量 93%' in r['why'] for r in did(C, 'hold')), 12), '用量快滿 → 停下，留紀錄', tendlog()[:2]); time.sleep(2); mark(len(did(C)) == k, '用量快滿 → 不叫醒')
    # ── 畫面 ──
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        br = pw.chromium.launch(); cx = br.new_context(viewport={'width': 390, 'height': 800}, service_workers='block', locale='zh-TW'); cx.add_cookies([{'name': 'agentweb', 'value': cookie(EMAIL).split('=', 1)[1], 'url': B}])
        g = cx.new_page(); g.set_default_timeout(8000); errs = []; g.on('pageerror', lambda e: errs.append(str(e))); g.goto(B + '/#cv/main'); g.locator('#log .msg-user').first.wait_for()
        t = g.inner_text('#log'); mark('要讓主人知道' not in t.split('done:')[0] and g.locator('#log .msg-agent').count() == 0 and g.locator('#log .msg-user').count() == 1, '主對話看不到看門那則', t[:300]); mark(g.locator('#log', has_text='done:').count() == 1, '看得到主對話的回覆')
        g.click('#workStrip'); g.locator('#workPanel summary', has_text='看門記錄').click(); row = g.locator('#workPanel .rt'); row.first.wait_for(); mark('叫醒' in g.inner_text('#workPanel') and '交給主對話' in g.inner_text('#workPanel'), '看門記錄看得到'); os.environ.get('SHOT') and g.screenshot(path=os.environ['SHOT'])
        g.keyboard.press('Escape'); g.reload(); g.locator('#log .msg-user').first.wait_for(); g.click('#menuBtn'); mark(g.inner_text('#tendVal') == '開', '選單顯示開'); g.click('#tendBtn'); mark(wait(lambda: req('/api/me/background')[1]['tend'] is False), '按一下就關')
        mark(not errs, '沒有 JS 錯誤', errs); br.close()
    k = len(tendlog()); inject(one, 'DIE', conversation=G); time.sleep(5); mark(len(tendlog()) == k, '關掉以後什麼都不做')
    mark(not local_get('/api/tend').get('log'), '紀錄只給主人看')
except Exception as e:
    mark(False, '測試中斷', repr(e)[:600]); import traceback; traceback.print_exc()
finally:
    srv.terminate()
    try: srv.wait(5)
    except Exception: srv.kill()
    judge_srv.shutdown()
    if all(res) and res: shutil.rmtree(T, ignore_errors=True)
    else: print('（保留現場：', T, '）'); print(''.join(l for l in open(f'{T}/server.log') if '看門' in l or 'rror' in l)[-1800:])
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if res and all(res) else 1)
