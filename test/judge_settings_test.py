"""右上角「設定」的 API：agent 執行權限＋語音快速判斷器。

在這台另起測試實例（不碰正式服務），用管理員與一般帳號各打一次 /api/admin/judge：
看得到目前設定、改得動模型與啟用狀態、端點只收 https、金鑰可清掉、**金鑰永遠不會被回傳**、非管理員擋掉。
用法：python3 test/judge_settings_test.py
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, secrets, subprocess, sys, time, urllib.error, urllib.request

PORT = int(os.environ.get('JUDGE_PORT', 3967)); B = f'http://127.0.0.1:{PORT}/'; SECRET = secrets.token_hex(24)
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET_KEY = 'test-key-' + secrets.token_hex(6)      # 拿來驗證它不會從 API 流出去
res = []
def mark(ok, msg, extra=''):
    res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)

def cookie(e):
    p = base64.urlsafe_b64encode(json.dumps({'e': e, 'x': int(time.time()) + 7200}).encode()).rstrip(b'=')
    return (p + b'.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p, hashlib.sha256).digest()).rstrip(b'=')).decode()

def call(path, body=None, email='admin@example.com'):
    req = urllib.request.Request(B + path, data=json.dumps(body).encode() if body else None,
                                 headers={'Cookie': 'agentweb=' + cookie(email), 'Content-Type': 'application/json',
                                          'X-Agent-Web': '1'}, method='POST' if body else 'GET')
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.getcode(), json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')

srv = subprocess.Popen([sys.executable, '-I', os.path.join(SRC, 'test/run_instance.py'), str(PORT), SECRET],
                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    for line in srv.stdout:
        print(line.rstrip(), flush=True)
        if line.startswith('READY'):
            info = json.loads(line.split(' ', 1)[1])
            break
    else:
        raise SystemExit('測試實例起不來')

    code, st = call('api/admin/judge')
    mark(code == 200 and {'on', 'enabled', 'url', 'model', 'hasKey'} <= set(st),
         '管理員看得到目前設定（啟用狀態、端點、模型、有沒有金鑰）', json.dumps(st, ensure_ascii=False))

    code, st = call('api/admin/judge', {'model': 'acme/fast', 'key': SECRET_KEY})
    mark(code == 200 and st['model'] == 'acme/fast' and st['hasKey'], '改得動模型、貼得上金鑰', json.dumps(st, ensure_ascii=False))

    code, st = call('api/admin/judge', {'enabled': False})
    mark(code == 200 and st['enabled'] is False and st['on'] is False, '停用之後 on 變成 false（呼叫端會退回規則判斷）')
    code, st = call('api/admin/judge', {'enabled': True})
    mark(code == 200 and st['on'] is True, '再啟用就回來了')

    code, err = call('api/admin/judge', {'url': 'http://not-https'})
    mark(code == 400 and 'https' in json.dumps(err, ensure_ascii=False), '端點只收 https', json.dumps(err, ensure_ascii=False))

    code, st = call('api/admin/judge')
    mark(SECRET_KEY not in json.dumps(st, ensure_ascii=False), '★金鑰明文不會被 API 回傳')
    hint = st.get('keyHint') or ''
    mark(hint.startswith(SECRET_KEY[:4]) and hint.endswith(SECRET_KEY[-4:]) and '••••' in hint
         and len(hint) == 16, '有設金鑰時回遮過的樣子（頭 4 尾 4，長度也不洩漏）', hint)

    code, st = call('api/admin/judge', {'key': ' '})
    mark(code == 200 and st['hasKey'], '金鑰欄留空＝不動')
    code, st = call('api/admin/judge', {'key': '-'})
    mark(code == 200 and st['hasKey'] is False and st['on'] is False, '輸入 - 就清掉金鑰，功能跟著關閉')

    code, err = call('api/admin/judge', None, 'other@example.com')
    mark(code == 403, '非管理員打不開', str(code))

    # agent 執行權限
    code, st = call('api/admin/settings')
    mark(code == 200 and st.get('permission') in ('ask', 'full') and 'judge' in st,
         '設定頁一次回執行權限與判斷模型', json.dumps(st, ensure_ascii=False)[:120])
    mark(st.get('permission') == 'ask', '★預設是「每次問我」——別人裝起來不會一開始就全開', st.get('permission'))
    code, st = call('api/admin/settings', {'permission': 'full'})
    mark(code == 200 and st['permission'] == 'full', '改得成全開')
    code, st = call('api/admin/settings', {'permission': 'nonsense'})
    mark(code == 200 and st['permission'] == 'full', '亂給的值不理它，維持原樣', st.get('permission'))
    code, st = call('api/admin/settings', {'permission': 'ask'})
    mark(code == 200 and st['permission'] == 'ask', '改得回每次問我')
    code, err = call('api/admin/settings', None, 'other@example.com')
    mark(code == 403, '整台的預設只有管理員改得動', str(code))

    # 每個 agent 各自的執行權限
    code, me = call('api/agents')
    aid = (me.get('agents') or [{}])[0].get('id')
    mark(bool(aid) and (me['agents'][0].get('permission') == 'inherit'),
         'agent 預設是 inherit（跟著整台設定）', json.dumps(me.get('agents', [])[:1], ensure_ascii=False)[:120])
    code, d = call('api/me/agents/permission', {'id': aid, 'permission': 'full'})
    got = next((a for a in d.get('agents', []) if a['id'] == aid), {})
    mark(code == 200 and got.get('permission') == 'full' and got.get('effectivePermission') == 'full',
         '單一 agent 可以自己設成全開', json.dumps(got, ensure_ascii=False)[:120])
    code, st = call('api/admin/settings')
    mark(any(x['id'] == aid for x in st.get('perAgent', [])), '整台那一頁看得到哪些 agent 自己設過')
    code, d = call('api/me/agents/permission', {'id': aid, 'permission': 'inherit'})
    got = next((a for a in d.get('agents', []) if a['id'] == aid), {})
    mark(code == 200 and got.get('permission') == 'inherit', '改回 inherit 就跟著整台走')
    code, err = call('api/me/agents/permission', {'id': aid, 'permission': '亂打'})
    mark(code == 400, '亂給的值擋下來', str(code))
    # 一般帳號、agent 跑在服務帳號底下：不能自己切全開（只能 ask／inherit）
    if not info.get('runas'):
        code, err = call('api/me/agents/permission', {'id': 'br-other', 'permission': 'full'}, 'other@example.com')
        mark(code == 403, '一般帳號不能把跑在服務帳號底下的 agent 切成全開', f'{code} {err}')
        code, d = call('api/me/agents/permission', {'id': 'br-other', 'permission': 'ask'}, 'other@example.com')
        mark(code == 200, '一般帳號可以切成每次問我', str(code))
    html = urllib.request.urlopen(f'http://127.0.0.1:{PORT}/').read().decode()
    mark("canFull ? ['ask', 'full', 'inherit'] : ['ask', 'inherit']" in html, '選單的切換順序：不能全開的人跳過全開')
finally:
    try: srv.stdin.close()
    except Exception: pass
    srv.wait(timeout=30)
print(f'\n{sum(res)}/{len(res)} 過')
sys.exit(0 if all(res) else 1)
