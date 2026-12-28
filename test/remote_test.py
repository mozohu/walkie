"""筆電上的 agent：connector＋remote.mjs＋RemoteClaudeAgent 的隔離測試。
假 claude、真連接器、真 server（埠 3964、暫存目錄），不碰正式服務也不叫真 claude。
中間夾一個可以切斷的 unix socket 轉接，模擬 ssh 反向通道斷線。
用法：cd ~ && NODE=<node 20+> python3 -I ~/agent-web/test/remote_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, http.server, json, os, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3964; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='awr-', dir='/tmp'); SECRET = 'x' * 40; TOKEN = 't' * 24
ME, OTHER = 'a@example.com', 'b@example.com'
for d in ('home', 'home/work', 'rem', 'run', 'cc/sessions', 'data', 'home-b'): os.makedirs(f'{T}/{d}', mode=0o700, exist_ok=True)
os.chmod(f'{T}/rem', 0o700)
CWD = os.path.realpath(f'{T}/home/work'); PROJ = f'{T}/cc/projects/' + ''.join(c if c.isalnum() and c.isascii() else '-' for c in CWD)
os.makedirs(PROJ)
# 假 claude：記下參數與 stdin；「核准」→ 要求核准；「慢」→ 分段吐字；「問」→ AskUserQuestion
open(f'{T}/fake.cjs', 'w').write('''#!/usr/bin/env node
const fs=require('fs'),rl=require('readline');const T=%s;const out=o=>console.log(JSON.stringify(o));
fs.appendFileSync(T+'/args.log',JSON.stringify(process.argv.slice(2))+'\\n');
const sid=process.argv[process.argv.indexOf(process.argv.includes('--resume')?'--resume':'--session-id')+1];
let n=0;const left=new Set();const say=t=>out({type:'assistant',message:{id:'m'+process.pid+(n++),content:[{type:'text',text:t}]}});
const done=()=>out({type:'result',is_error:false,duration_ms:1,num_turns:1,total_cost_usd:0,usage:{}});
rl.createInterface({input:process.stdin}).on('line',l=>{fs.appendFileSync(T+'/stdin.log',l+'\\n');const m=JSON.parse(l);
 if(m.type==='user'){out({type:'system',subtype:'init',session_id:sid,apiKeySource:'none'});
  const c=m.message.content,t=typeof c==='string'?c:c.filter(b=>b.type==='text').map(b=>b.text).join('');
  if(t.includes('文字請示')){say('查過了。\\n**要你決定**：\\n1. 全做\\n2. 先不做');done();return;}
  if(t.includes('核准')){out({type:'control_request',request_id:'rq'+process.pid+(n++),request:{subtype:'can_use_tool',tool_name:'Bash',input:{command:'rm -rf /x',description:'刪'}}});return;}
  if(t.includes('並行三題')){for(const k of '一二三'){const id='rq'+process.pid+(n++);left.add(id);out({type:'control_request',request_id:id,request:{subtype:'can_use_tool',tool_name:'AskUserQuestion',input:{questions:[{question:'第'+k+'題選哪個',header:'h',options:[{label:'甲'},{label:'乙'}]}]}}});}return;}
  if(t.includes('問')){out({type:'control_request',request_id:'rq'+process.pid+(n++),request:{subtype:'can_use_tool',tool_name:'AskUserQuestion',input:{questions:[{question:'選哪個',header:'h',options:[{label:'甲'},{label:'乙'}]}]}}});return;}
  if(t.includes('慢')){let i=0;const id='s'+process.pid+(n++);out({type:'stream_event',event:{type:'message_start',message:{id}}});out({type:'stream_event',event:{type:'content_block_start',index:0,content_block:{type:'text',text:''}}});
   const k=setInterval(()=>{out({type:'stream_event',event:{type:'content_block_delta',index:0,delta:{type:'text_delta',text:'['+(i++)+']'}}});if(i===20){clearInterval(k);out({type:'stream_event',event:{type:'content_block_stop',index:0}});out({type:'assistant',message:{id,content:[{type:'text',text:'x'}]}});done();}},150);return;}
  say('收到：'+t);done();}
 if(m.type==='control_response'){const r=m.response.response;if(left.delete(m.response.request_id)){fs.appendFileSync(T+'/three.log',r.behavior+'\\n');if(left.size)return;}say('結果 '+r.behavior+' '+JSON.stringify(r.updatedInput||r.message));done();}
 if(m.type==='control_request'&&m.request.subtype==='interrupt'){out({type:'result',is_error:true,subtype:'error_during_execution',usage:{}});}
});process.on('SIGTERM',()=>setTimeout(()=>process.exit(143),600));
''' % json.dumps(T)); os.chmod(f'{T}/fake.cjs', 0o755)
json.dump({'bin': f'{T}/fake.cjs', 'cwd': CWD, 'permissionMode': 'auto', 'hosts': ['h1'], 'uploads': f'{T}/up'}, open(f'{T}/conf.json', 'w'))
users = [{'email': ME, 'home': f'{T}/home', 'agents': [{'id': 'laptop', 'name': '筆電 Claude Code', 'provider': 'claude', 'remote': 'laptop'}]},
         {'email': OTHER, 'home': f'{T}/home-b', 'agents': [{'id': 'b-claude', 'name': 'B', 'provider': 'claude', 'bin': f'{T}/fake.cjs'}], 'shared': ['laptop']}]
json.dump(users, open(f'{T}/users.json', 'w'))
OLD, LIVE = '11111111-1111-4111-8111-111111111111', '22222222-2222-4222-8222-222222222222'
for sid, title in ((OLD, '舊對話'), (LIVE, '開著的')):
    open(f'{PROJ}/{sid}.jsonl', 'w').write('\n'.join(json.dumps(x) for x in [
        {'type': 'user', 'message': {'content': '以前問的'}, 'timestamp': '2026-11-01T00:00:00Z'},
        {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': '以前答的'}]}, 'timestamp': '2026-11-01T00:00:01Z'},
        {'type': 'ai-title', 'aiTitle': title}]) + '\n')
json.dump({'pid': os.getpid(), 'sessionId': LIVE}, open(f'{T}/cc/sessions/{os.getpid()}.json', 'w'))
def wrapped(cmd, env, name): return subprocess.Popen(cmd, env=env, stdout=open(f'{T}/{name}.log', 'a'), stderr=subprocess.STDOUT, cwd=T)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]; shutil.copytree(f'{SRC}/public', f'{T}/public')
# 正式服務的設定不可以漏進來（測試常在 agent-web 開的 agent 裡跑，會繼承 secrets.env）
base = {k: v for k, v in os.environ.items() if not k.startswith(('CERT_', 'AGENT_SUBJECT', 'INJECT')) and k not in ('ALLOWED_EMAILS', 'AGENTS_FILE', 'ADMIN_EMAILS', 'KEY_SERVICES')}
def connector(): return wrapped([NODE, f'{SRC}/connector/connector.mjs'], {**base, 'AWC_CONFIG': f'{T}/conf.json', 'AWC_RUN': f'{T}/run', 'CLAUDE_CONFIG_DIR': f'{T}/cc', 'HOME': f'{T}/home'}, 'conn')
PUB, CB = 'https://walkie.example.com', 'https://app.example.com/cb'
# 憑證注入（INJECT_REMOTE_CALLERS）：假的憑證客戶端；helper 在白名單、stranger 不在
open(f'{T}/cert-auth.mjs', 'w').write('''const b = o => Buffer.from(JSON.stringify(o)).toString('base64url');
export const identity = ({ subject }) => ({ token: aud => [b({ alg: 'ES256', x5c: ['x'] }), b({ sub: subject, aud }), 'x'].join('.') });
export const createPep = () => ({ authorize: async tok => { const c = JSON.parse(Buffer.from(tok.split('.')[1], 'base64url')); return { decision: c.aud === 'service:walkie', subject: c.sub, reason: '' }; } });
''')
CERT = {'CERT_SERVICE': 'service:walkie', 'INJECT_CERT_OWNER': ME,
        'INJECT_REMOTE_CALLERS': 'agent:helper=laptop', 'INJECT_REMOTE_NOTE': '本部署補充：甲主機的事只找主人。'}
def tok(subject):
    js = f"import {{identity}} from '{T}/cert-auth.mjs'; process.stdout.write(identity({{subject:'{subject}'}}).token('service:walkie'))"
    return subprocess.run([NODE, '--input-type=module', '-e', js], env={**base, **CERT}, check=True, capture_output=True, text=True).stdout
def inj(path, body=None, token=''): return req(path, body, hdr={'Authorization': 'Bearer ' + token})
def server(): return wrapped([NODE, 'server.mjs'], {**base, 'PORT': str(PORT), 'HOST': '127.0.0.1', 'DATA_DIR': f'{T}/data', 'SPEAK_MODEL': 'off', 'USERS_FILE': 'users.json', 'ADMIN_EMAILS': ME,
    'PUBLIC_URL': PUB + '/', 'OAUTH_REDIRECTS': CB,
    'GOOGLE_CLIENT_ID': 'x', 'SESSION_SECRET': SECRET, 'WEB_TOKEN': TOKEN, 'AGENT_WEB_REMOTE_DIR': f'{T}/rem', 'REMOTE_PING_MS': '2000', **CERT}, 'srv')
class Tunnel:      # 可切斷的轉接
    def __init__(s): s.l = None; s.cs = []
    def up(s):
        p = f'{T}/rem/laptop.sock'
        if os.path.exists(p): os.unlink(p)
        s.l = socket.socket(socket.AF_UNIX); s.l.bind(p); s.l.listen(5); l = s.l
        def acc():
            while True:
                try: c, _ = l.accept()
                except OSError: return
                r = socket.socket(socket.AF_UNIX)
                try: r.connect(f'{T}/run/h1.sock')
                except OSError: c.close(); continue
                s.cs += [c, r]
                for a, b in ((c, r), (r, c)): threading.Thread(target=s.pipe, args=(a, b), daemon=True).start()
        threading.Thread(target=acc, daemon=True).start()
    def pipe(s, a, b):
        try:
            while True:
                d = a.recv(65536)
                if not d: break
                b.sendall(d)
        except OSError: pass
        for x in (a, b):
            try: x.shutdown(2)
            except OSError: pass
    def down(s):
        s.l.close(); os.unlink(f'{T}/rem/laptop.sock')
        for x in s.cs:
            try: x.shutdown(2)
            except OSError: pass
        s.cs = []
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    return f'agentweb={p}.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
def req(path, body=None, who=ME, hdr=None):
    h = {'Content-Type': 'application/json', 'X-Agent-Web': '1', **(hdr or {'Cookie': cookie(who)})}
    try:
        with urllib.request.urlopen(urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None, h), timeout=30) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {}
A = '/api/agents/laptop/'
def meta(): return next(a for a in req('/api/agents')[1]['agents'] if a['id'] == 'laptop')
def items():
    r = urllib.request.urlopen(urllib.request.Request(f'{B}/api/events?agent=laptop', headers={'Cookie': cookie(ME)}), timeout=10)
    while True:
        l = r.readline().decode()
        if l.startswith('data: '):
            e = json.loads(l[6:])
            if e['type'] == 'snapshot': r.close(); return e['items']
def until(f, s=12):
    t = time.time()
    while time.time() - t < s * 4:      # 等到就走；機器忙時多等
        try:
            v = f()
            if v: return v
        except Exception: pass
        time.sleep(0.15)
    return None
def openq(): return next((i for i in items() if i['t'] == 'question' and not i['answer']), None)
def texts(): return [i['text'] for i in items() if i['t'] == 'text']
def argv(): return [json.loads(l) for l in open(f'{T}/args.log')]
def idle():
    ok = until(lambda: meta()['status'] == 'idle')
    if not ok: mark(False, '沒有回到閒置', meta())
    return ok
def shots(d):      # SHOT=<目錄>：核准卡片與對話清單的桌機／手機截圖（要 playwright，不能加 -I）
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for n, w, h in (('pc', 1100, 760), ('phone', 390, 760)):
            c = b.new_context(viewport={'width': w, 'height': h}, locale='zh-TW', extra_http_headers={'Cookie': cookie(ME)}); g = c.new_page(); errs = []
            g.on('pageerror', lambda e: errs.append(str(e))); g.goto(B + '/'); g.wait_for_selector('.q-card', timeout=10000); g.wait_for_timeout(500)
            g.screenshot(path=f'{d}/{n}-approve.png'); g.click('#menuBtn'); g.click('#sessBtn'); g.wait_for_selector('#sessList button'); g.screenshot(path=f'{d}/{n}-sess.png')
            mark(not errs and g.evaluate('document.documentElement.scrollWidth<=innerWidth'), f'{n} 畫面沒有錯誤、沒有橫向捲動', errs); c.close()
        b.close()
tun = Tunnel(); conn = srv = None
try:
    srv = server(); until(lambda: req('/healthz')[0] == 200)
    mark(meta()['online'] is False, '筆電沒連上：顯示不在線')
    req(A + 'send', {'text': '在嗎'}); mark(any('不在線' in i.get('text', '') for i in items()), '不在線時送出：明講不在線')
    conn = connector(); until(lambda: os.path.exists(f'{T}/run/h1.sock')); tun.up()
    mark(until(lambda: meta()['online'], 25), '連上後變在線')
    mark(os.stat(f'{T}/run/h1.sock').st_mode & 0o077 == 0, '筆電端 socket 只有本人能連')
    req(A + 'send', {'text': '哈囉'}); idle()
    mark('收到：哈囉' in texts(), '送話、收到回覆', texts())
    a = argv()[-1]; mark('bypassPermissions' not in a and a[a.index('--permission-mode') + 1] == 'auto', '授權模式 auto，不是略過')
    # 權限
    mark(req(A + 'send', {'text': 'x'}, hdr={'Authorization': f'Bearer {TOKEN}'})[0] == 403, '本機 Bearer 不能送話給筆電上的 agent')
    mark(req(A + 'sessions', hdr={'Authorization': f'Bearer {TOKEN}', 'X-Agent-Web-As': ME})[0] == 403, 'Bearer 扮成本人也不行')
    mark(req(A + 'send', {'text': 'x'}, who=OTHER)[0] == 404, '別的帳號（就算設定 shared）看不到')
    mark('laptop' not in [x['id'] for x in req('/api/agents', who=OTHER)[1]['agents']], '別人的清單沒有筆電上的 agent')
    mark(req(A + 'interrupt', {}, who=OTHER)[0] == 404, '別人不能中斷')
    # 核准
    req(A + 'send', {'text': '核准測試'}); q = until(openq)
    mark(q and q['approval']['body'] == 'rm -rf /x' and meta()['status'] == 'waiting', '要同意的動作出核准卡片、內容完整', q)
    if os.environ.get('SHOT'): shots(os.environ['SHOT'])
    mark(req(A + 'answer', {'qid': q['qid'], 'answers': {'approve': '允許'}}, hdr={'Authorization': f'Bearer {TOKEN}'})[0] == 403, 'Bearer 不能按核准')
    req(A + 'answer', {'qid': q['qid'], 'answers': {'approve': '允許', 'command': 'evil'}}); idle()
    mark('結果 allow {"command":"rm -rf /x","description":"刪"}' in texts(), '允許：照原本內容執行，網頁改不了', texts()[-2:])
    req(A + 'send', {'text': '核准測試'}); q = until(openq); req(A + 'answer', {'qid': q['qid'], 'answers': {'approve': '好像可以'}}); idle()
    mark('結果 deny' in texts()[-1], '不是明確「允許」一律拒絕', texts()[-1])
    req(A + 'send', {'text': '核准測試'}); q = until(openq); req(A + 'answer', {'qid': q['qid'], 'skip': True}); idle()
    mark('結果 deny' in texts()[-1], '略過＝拒絕')
    mark(req(A + 'answer', {'qid': q['qid'], 'answers': {'approve': '允許'}})[0] == 400, '同一張核准不能按第二次')
    req(A + 'send', {'text': '問我'}); q = until(openq); req(A + 'answer', {'qid': q['qid'], 'answers': {'選哪個': '乙'}}); idle()
    mark('"answers":{"選哪個":"乙"}' in texts()[-1], '一般提問照常回答', texts()[-1])
    # 連接器不收的操作
    s = socket.socket(socket.AF_UNIX); s.connect(f'{T}/run/h1.sock'); f = s.makefile('rw')
    before = open(f'{T}/stdin.log').read()
    for o in ({'op': 'control', 'rid': 1, 'request': {'subtype': 'set_permission_mode', 'mode': 'bypassPermissions'}}, {'op': 'start', 'rid': 2, 'sessionId': '../x'}, {'op': 'transcript', 'rid': 3, 'sessionId': '../../etc/passwd'}, {'op': 'put', 'rid': 4, 'name': '../../.bashrc', 'data': 'eA=='}):
        f.write(json.dumps(o) + '\n')
    f.flush(); rs = [json.loads(f.readline()) for _ in range(4)]; s.close()
    mark([r['r'] for r in rs[:3]] == ['err'] * 3 and before == open(f'{T}/stdin.log').read(), '連接器拒絕改授權模式、奇怪的 session id 與路徑', rs)
    mark(os.path.dirname(rs[3].get('path', '')) == f'{T}/up', '附檔只落在上傳目錄', rs[3])
    until(lambda: not meta()['online'], 3); until(lambda: meta()['online'], 15)
    # 斷線補送
    req(A + 'send', {'text': '慢慢講'}); until(lambda: '[3]' in (texts()[-1] if texts() else '')); tun.down()
    mark(until(lambda: not meta()['online'], 8) and meta()['status'] == 'working', '跑到一半斷線：顯示不在線、仍算工作中')
    time.sleep(2.5); tun.up(); idle()
    mark(until(lambda: texts()[-1] == ''.join(f'[{i}]' for i in range(20)), 20), '回線後內容補齊、不重複不漏', texts()[-1])
    # 服務重啟時等著核准
    req(A + 'send', {'text': '核准測試'}); q = until(openq); n = len(argv()); pid = q['qid']
    srv.terminate(); srv.wait(10); srv = server(); until(lambda: req('/healthz')[0] == 200); q2 = until(openq, 15)
    mark(q2 and q2['qid'] == pid and len(argv()) == n, 'agent-web 重啟：筆電的 claude 沒被砍、核准卡片回來', q2)
    req(A + 'answer', {'qid': q2['qid'], 'answers': {'approve': '允許'}}); idle(); mark('結果 allow' in texts()[-1], '重啟後仍能核准', texts()[-1])
    # 連接器重啟
    sid = meta()['sessionId']; conn.terminate(); conn.wait(10); until(lambda: not meta()['online'], 8); conn = connector()
    mark(until(lambda: meta()['online'], 25), '連接器重啟後自動連回')
    open(f'{PROJ}/{sid}.jsonl', 'w').write('{}\n'); req(A + 'send', {'text': '又來'}); idle()
    mark('--resume' in argv()[-1] and sid in argv()[-1] and '收到：又來' in texts(), '用 --resume 接回同一個對話', argv()[-1])
    # 附檔
    r = req(A + 'upload', {'name': '報告.pdf', 'mediaType': 'application/pdf', 'data': base64.b64encode(b'%PDF').decode()})[1]
    req(A + 'send', {'text': '看這份', 'files': [{'file': r['file'], 'name': '報告.pdf', 'bytes': 4}]}); idle()
    mark(f'{T}/up/h1-{r["file"]}' in texts()[-1] and open(f'{T}/up/h1-{r["file"]}', 'rb').read() == b'%PDF', '附檔傳到筆電、給的是筆電路徑', texts()[-1])
    # 對話清單與接續
    ss = {x['id']: x for x in req(A + 'sessions')[1]['sessions']}
    mark(ss[OLD]['title'] == '舊對話' and ss[LIVE]['live'] and not ss[OLD]['live'], '對話清單有標題、標出開著的', ss)
    mark(req(A + 'resume', {'sessionId': LIVE})[0] == 400, '開著的對話不給接')
    mark(req(A + 'resume', {'sessionId': OLD})[0] == 200 and texts()[:1] == ['以前答的'], '接續舊對話、帶出前情', texts())
    req(A + 'send', {'text': '接著'}); idle(); mark(argv()[-1][-2:] == ['--resume', OLD], '下一則用 --resume 舊對話', argv()[-1])
    mark(req(A + 'new', {})[0] == 200 and items() == [], '開新對話清空')
    req(A + 'send', {'text': '新的'}); idle(); mark(argv()[-1][-2] == '--session-id' and argv()[-1][-1] not in (OLD, sid), '開新對話用新的 session')
    # 同一輪並行問三題：各自可答；打字一次了結剩下的，每一題筆電那邊都收得到結果
    three = lambda: open(f'{T}/three.log').read().split() if os.path.exists(f'{T}/three.log') else []; opens = lambda: [i for i in items() if i['t'] == 'question' and not i['answer']]
    req(A + 'send', {'text': '並行三題'}); q3 = until(lambda: len(opens()) == 3 and opens()) or []
    r = [req(A + 'answer', {'qid': i['qid'], 'answers': {i['questions'][0]['id']: '甲'}})[0] for i in q3[:1]]; mark(r == [200] and len(opens()) == 2 and meta()['status'] == 'waiting', '並行三題：先答第一題，另外兩題照樣等', (r, opens()))
    req(A + 'send', {'text': '其他都選乙'}); mark(until(lambda: len(three()) == 3) and three() == ['allow', 'deny', 'deny'] and not opens() and idle(), '並行三題：打字了結剩下的，三題都有結果', (three(), opens()))
    req(A + 'send', {'text': '核准測試'}); until(openq); req(A + 'interrupt', {}); mark(idle() and not openq(), '停止：等著的核准變拒絕、回到閒置')
    open(f"{PROJ}/{meta()['sessionId']}.jsonl", 'w').write('{}\n')
    mark(req(A + 'restart', {})[0] == 200 and idle(), '重新啟動程序')
    # 外部 App 經 OAuth：一般的筆電 agent 看不到；連接器設成唯讀才看得到，而且要自己勾
    def form(path, data, hdr):
        r = urllib.request.Request(B + path, data, hdr)
        try:
            with urllib.request.urlopen(r, timeout=40) as x: return json.load(x)
        except urllib.error.HTTPError as e: return json.load(e)
    J = {'Content-Type': 'application/json'}; V = 'v' * 43
    cid = form('/oauth/register', json.dumps({'client_name': 'Acme', 'redirect_uris': [CB]}).encode(), J)['client_id']
    P = {'response_type': 'code', 'client_id': cid, 'redirect_uri': CB, 'code_challenge_method': 'S256', 'code_challenge': base64.urlsafe_b64encode(hashlib.sha256(V.encode()).digest()).rstrip(b'=').decode()}
    ask = lambda: req('/api/oauth/request?' + urllib.parse.urlencode(P))[1]['agents']
    def approve(): return req('/api/oauth/approve', {'params': P, 'agents': ['laptop'], 'replies': True})
    def connect():
        code = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(approve()[1]['redirect']).query))['code']
        return form('/oauth/token', urllib.parse.urlencode({'grant_type': 'authorization_code', 'code': code, 'client_id': cid, 'redirect_uri': CB, 'code_verifier': V}).encode(), {'Content-Type': 'application/x-www-form-urlencoded'})['access_token']
    def tool(name, args={}):
        r = form('/mcp', json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}).encode(), {**J, 'Authorization': 'Bearer ' + tk})['result']
        t = r['content'][0]['text']
        return bool(r.get('isError')), json.loads(t) if t.startswith('{') else t
    def readonly(v):
        global conn
        c = json.load(open(f'{T}/conf.json')); c['readOnly'] = v; json.dump(c, open(f'{T}/conf.json', 'w'))
        conn.terminate(); conn.wait(10); until(lambda: not meta()['online'], 8); conn = connector(); until(lambda: meta()['online'], 25)
    mark(ask() == [] and approve()[0] == 400, '能改檔的筆電 agent：同意頁沒有，硬送也不收', ask())
    readonly(True); mark(ask() == [{'id': 'laptop', 'name': '筆電 Claude Code', 'remote': True}], '連接器設成唯讀後出現在同意頁，標明在筆電上', ask())
    if os.environ.get('SHOT'):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(); g = b.new_context(viewport={'width': 390, 'height': 760}, locale='zh-TW', extra_http_headers={'Cookie': cookie(ME)}).new_page()
            g.goto(B + '/oauth/authorize?' + urllib.parse.urlencode(P)); g.wait_for_selector('#askAgents input')
            mark('在你的筆電上執行' in g.inner_text('#askAgents') and g.locator('#askAgents input:checked').count() == 0 and g.locator('#ok').is_disabled(), '同意頁：筆電的預設不勾')
            g.screenshot(path=os.environ['SHOT'] + '/oauth-laptop.png'); b.close()
    tk = connect(); mark([x['id'] for x in tool('list_agents')[1]['agents']] == ['laptop'], '對方看得到筆電上的 agent')
    e, r = tool('send_message', {'agent': 'laptop', 'text': '外部報到'}); e2, r2 = tool('get_reply', {'agent': 'laptop', 'message_id': r['message_id']})
    mark(not e and r2['status'] == 'done' and r2['reply'].endswith('外部報到') and '只能請你做唯讀查詢' in r2['reply'] and '外部 App「Acme」' in r2['reply'], '送話、讀回覆；訊息註明只能唯讀查詢', (r, r2))
    e, r = tool('send_message', {'agent': 'laptop', 'text': '核准測試'}); q = until(openq); e2, r2 = tool('get_reply', {'agent': 'laptop', 'message_id': r['message_id']})
    mark(r2['status'] == 'waiting_for_owner', '要核准的動作等主人按，對方只知道在等', r2)
    tool('send_message', {'agent': 'laptop', 'text': '允許'}); mark(bool(openq()), '對方說「允許」不算核准')
    req(A + 'answer', {'qid': q['qid'], 'answers': {'approve': '允許'}}); idle(); mark('結果 deny' in texts()[-1] or any('結果 deny' in x for x in texts()[-2:]) and not any('結果 allow' in x for x in texts()[-2:]), '唯讀的連主人按允許都不放行', texts()[-2:])
    a = argv()[-1]; mark(all(x in a for x in ('--restricted', '--strict-mcp-config', '--disable-slash-commands')) and a[a.index('--tools') + 1] == 'Read,Grep,Glob' and a[a.index('--permission-mode') + 1] == 'dontAsk' and '//**/.env*' in a[a.index('--settings') + 1], '唯讀：claude 只拿到讀檔工具、不載入本機設定', a)
    mark(req('/api/inject/sessions', hdr={'Authorization': 'Bearer mk_x'})[0] == 401 and req(A + 'send', {'text': 'x'}, hdr={'Authorization': f'Bearer {tk}'})[0] in (401, 403), '這把權杖只能用在 /mcp')
    conn.terminate(); conn.wait(10); until(lambda: not meta()['online'], 8); e, r = tool('send_message', {'agent': 'laptop', 'text': '在嗎'})
    mark(e and '不在線' in str(r), '筆電不在線：對方收到錯誤，不會以為送到了', r); conn = connector(); until(lambda: meta()['online'], 25)
    readonly(False); mark(tool('list_agents')[1] == {'agents': []} and tool('send_message', {'agent': 'laptop', 'text': 'x'})[0], '改回可寫：舊連線立即叫不到')
    # ── 憑證白名單注入筆電 agent（INJECT_REMOTE_CALLERS；預設全擋）──
    FB, ST = tok('agent:helper'), tok('agent:stranger')
    s, d = inj('/api/inject/sessions', token=FB); lp = next((x for x in d.get('sessions', []) if x['session'] == 'laptop'), None)
    mark(s == 200 and lp and lp.get('remote') is True and lp.get('online') is True, '白名單憑證：列得到筆電 agent，標明 remote／在線', (s, d))
    s, d = inj('/api/inject/sessions', token=ST); mark(s == 200 and not any(x['session'] == 'laptop' for x in d['sessions']), '不在白名單的憑證：列不到筆電 agent', (s, d))
    s, d = inj('/api/inject', {'session': 'laptop', 'text': '陌生人'}, ST); mark(s == 404, '不在白名單的憑證注入筆電 → 404', (s, d))
    key = 'mk_laptop_' + os.urandom(16).hex()
    s, d = inj('/keys/import', {'keys': [{'token': key, 'agentId': 'laptop', 'name': '舊金鑰', 'owner': ME, 'role': 'agent', 'services': ['agent-inject'], 'enabled': True}], 'by': 'test'}, TOKEN)
    s1, d1 = inj('/api/inject/sessions', token=key); s2, d2 = inj('/api/inject', {'session': 'laptop', 'text': '靜態金鑰'}, key)
    mark(s1 == 200 and not any(x['session'] == 'laptop' for x in d1['sessions']) and s2 == 404, '有效的靜態金鑰：仍然碰不到筆電 agent', (s, d, s1, d1, s2, d2))
    s, d = inj('/api/inject', {'session': 'laptop', 'text': 'x', 'ticket': 'tk-1'}, FB); mark(s == 400, '筆電 agent 不收 ticket／conversation', (s, d))
    n0 = len(items())
    s, d = inj('/api/inject', {'session': 'laptop', 'text': '白名單報到', 'from': 'owner'}, FB)
    # 說明文字裡有「問」字，假 claude 會跳出提問卡；收到的原文改看筆電端的 stdin，再中斷掉這一輪
    def got():
        for l in reversed(open(f'{T}/stdin.log', encoding='utf-8').read().splitlines()):
            m = json.loads(l)
            if m.get('type') == 'user':
                c = m['message']['content']; return c if isinstance(c, str) else ''.join(b.get('text', '') for b in c)
        return ''
    until(lambda: '白名單報到' in got()); last = got(); req(A + 'interrupt', {}); until(lambda: meta()['status'] not in ('working', 'waiting'))
    it = next((i for i in items() if i['t'] == 'user' and '白名單報到' in i.get('text', '')), {})
    mark(s == 200 and d.get('ok') and 'message_id' not in d, '白名單憑證注入筆電 → 200（不給讀回覆用的 message_id）', (s, d))
    mark(it.get('sourceAgent') == 'helper', '來源標示取自憑證主體（不信 from）', it)
    mark(last.startswith('［這則訊息由 agent「helper」經注入 API 送來') and f'不是 {ME} 本人輸入' in last and '先向主人本人確認再做' in last and '甲主機的事只找主人' in last and last.endswith('白名單報到'),
         '筆電 agent 收到的訊息前面有來源與「動手前先問主人」的說明', last)
    mid = next((i['id'] for i in items() if i is it), None) or it.get('id')
    s, d = inj(f'/api/inject/reply?session=laptop&message_id={mid}', token=FB); mark(s in (403, 404), '筆電 agent 的回覆不能經注入 API 讀', (s, d))
    mark(not any('陌生人' in i.get('text', '') or '靜態金鑰' in i.get('text', '') for i in items()), '被擋的兩則都沒有進對話')
    # 沒有跳出提問卡片、只用文字問主人的，也要算「等你」
    ask = lambda: meta()['conversations'][0].get('ask'); idle = lambda: until(lambda: meta()['status'] not in ('working', 'waiting', 'starting'))
    inj('/api/inject', {'session': 'laptop', 'text': '文字請示一'}, FB); time.sleep(.5); idle(); time.sleep(.5); mark(not ask(), '背景分流關著：不標，和以前一樣', ask())
    req('/api/me/background', {'on': True}); inj('/api/inject', {'session': 'laptop', 'text': '文字請示二'}, FB)
    k = until(ask); head = next(i['id'] for i in items() if i['t'] == 'user' and '文字請示二' in i['text'])
    mark(k and '要你決定' in k['why'] and '先不做' in k['why'] and k.get('item') == head, 'agent 來訊那一輪用文字問主人 → 標成等主人，寫明在問什麼、是哪一輪', k)
    req(A + 'send', {'text': '全做'}); mark(until(lambda: not ask()), '主人接著說了 → 不再算'); idle()
    req(A + 'send', {'text': '文字請示三'}); time.sleep(.5); idle(); time.sleep(.5); mark(not ask(), '主人自己開頭的一輪不標：他就在看', ask())
    inj('/api/inject', {'session': 'laptop', 'text': '文字請示四'}, FB); until(ask); c = meta()['conversations'][0]['id']
    mark(req(A + 'conversations', {'action': 'answered', 'id': c})[0] == 200 and not ask(), '按「已處理」就不再算')
    req('/api/me/background', {'on': False})
    conn.terminate(); conn.wait(10); until(lambda: not meta()['online'], 8); n1 = len(items())
    s, d = inj('/api/inject', {'session': 'laptop', 'text': '離線時送'}, FB)
    mark(s == 503 and d.get('ok') is False and d.get('status') == 'offline' and '不在線' in d.get('error', '') and len(items()) == n1, '筆電不在線 → 503 說明原因，對話裡不留東西', (s, d))
    conn = connector(); until(lambda: meta()['online'], 25)
    r = subprocess.run([NODE, 'server.mjs'], cwd=T, env={**base, 'PORT': '3977', 'DATA_DIR': f'{T}/data2', 'USERS_FILE': 'users.json', 'GOOGLE_CLIENT_ID': 'x', 'SESSION_SECRET': SECRET, 'INJECT_REMOTE_CALLERS': 'service:x=laptop'}, capture_output=True, timeout=20)
    mark(r.returncode != 0 and 'INJECT_REMOTE_CALLERS' in r.stderr.decode(), '白名單寫錯（不是 agent 主體）→ 不啟動', r.stderr.decode()[-300:])
    mark(srv.poll() is None and conn.poll() is None, '全程 server、連接器都沒崩')
except Exception as e:
    mark(False, f'測試中斷：{type(e).__name__} {e}'); import traceback; traceback.print_exc()
finally:
    for p in (srv, conn):
        if p: p.terminate()
    for p in (srv, conn):
        if p: p.wait(10)
    if not all(res): print('--- srv\n' + open(f'{T}/srv.log').read()[-2500:], '\n--- conn\n' + (open(f'{T}/conn.log').read()[-1500:] if os.path.exists(f'{T}/conn.log') else ''))
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過'); sys.exit(0 if all(res) else 1)
