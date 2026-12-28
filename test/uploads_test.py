"""輸入附件（圖片與**文件**：上傳、取檔、權限、跟著訊息送出）的測試。另起測試用 agent-web（埠 3968、暫存目錄），
不碰正式服務，也不叫真的 claude／codex（agent 的 bin 換成假程式，只把收到的 stdin 寫成檔案）。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I ~/agent-web/test/uploads_test.py"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, struct, subprocess, tempfile, time, urllib.error, urllib.request, zlib
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3968; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-uploads-')
HOME_A = os.path.join(T, 'home-a'); HOME_B = os.path.join(T, 'home-b')
for h in (HOME_A, HOME_B): os.makedirs(h)
FAKE = os.path.join(T, 'fake-agent.sh')
open(FAKE, 'w').write('#!/bin/sh\ncat >> "' + T + '/stdin.txt"\n'); os.chmod(FAKE, 0o755)
SECRET = 'x' * 40; TOKEN = 't' * 24
users = [
  {'email': 'a@example.com', 'home': HOME_A, 'agents': [{'id': 'up-a', 'name': 'A 的 claude', 'provider': 'claude', 'bin': FAKE}]},
  {'email': 'b@example.com', 'home': HOME_B, 'agents': [{'id': 'up-b', 'name': 'B 的 claude', 'provider': 'claude', 'bin': FAKE}]},
]
json.dump(users, open(os.path.join(T, 'users.json'), 'w'), ensure_ascii=False)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json',
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, WEB_TOKEN=TOKEN)
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg): res.append(bool(ok)); print('過  ' if ok else '不過', msg, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def req(path, who=None, body=None, timeout=10):
    h = {'X-Agent-Web': '1', 'Content-Type': 'application/json'}
    if who: h['Cookie'] = cookie(who)
    r = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(), headers=h, method='GET' if body is None else 'POST')
    try:
        with urllib.request.urlopen(r, timeout=timeout) as x: return x.status, x.read()
    except urllib.error.HTTPError as e: return e.code, e.read()
    except (ConnectionResetError, urllib.error.URLError) as e: return 0, str(e).encode()   # 超量時伺服器直接砍連線

def png(w=3, h=2, rgb=(200, 30, 40)):
    """最小的真 PNG（每列前面一個 filter byte）"""
    raw = b''.join(b'\0' + bytes(rgb) * w for _ in range(h))
    def chunk(tag, data):
        c = tag + data
        return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))

try:
    for _ in range(600):
        try: urllib.request.urlopen(B + '/healthz', timeout=1); break
        except Exception: time.sleep(0.1)
    if srv.poll() is not None: raise SystemExit('測試用 agent-web 沒起來：\n' + open(f'{T}/server.log').read()[-1500:])

    blob = png()
    data = base64.b64encode(blob).decode()
    st, body = req('/api/agents/up-a/upload', 'a@example.com', {'name': '螢幕截圖 1.png', 'mediaType': 'image/png', 'data': data})
    up = json.loads(body) if st == 200 else {}
    mark(st == 200 and up.get('file', '').endswith('.png'), f'上傳 PNG 回檔名（{st} {up.get("file") or body[:80]}）')
    mark('/' not in up.get('file', '/') and ' ' not in up.get('file', ' '), '檔名不含路徑或空白（中文檔名被清掉）')

    saved = os.path.join(HOME_A, 'agent-web-uploads', up.get('file', 'x'))
    mark(os.path.isfile(saved) and open(saved, 'rb').read() == blob, '存在 agent 工作目錄的 agent-web-uploads/，內容一樣')

    st, got = req(f'/api/agents/up-a/file?f={up.get("file")}', 'a@example.com')
    mark(st == 200 and got == blob, f'本人取得圖片（{st}）')
    st, _ = req(f'/api/agents/up-a/file?f={up.get("file")}', 'b@example.com')
    mark(st == 404, f'別的帳號拿不到（{st}）')
    st, _ = req('/api/agents/up-a/file?f=../../.bashrc', 'a@example.com')
    mark(st == 404, f'路徑跳脫拿不到（{st}）')
    st, _ = req('/api/agents/up-a/file?f=' + up.get('file', 'x'))
    mark(st == 401, f'沒登入拿不到（{st}）')

    st, body = req('/api/agents/up-a/upload', 'a@example.com', {'name': 'x.svg', 'mediaType': 'image/svg+xml', 'data': data})
    mark(st == 400, f'不收的格式擋下來（{st}）')
    st, body = req('/api/agents/up-a/upload', 'a@example.com', {'name': 'big.png', 'mediaType': 'image/png', 'data': base64.b64encode(b'x' * (9 * 1024 * 1024)).decode()})
    mark(st in (400, 413, 0), f'超過 8MB 擋下來（{st}）')
    # 曾經有使用者傳 1.2MB 被 nginx 1m 擋：文件上限是 32MB，幾 MB 的文件一定要收得下
    st, body = req('/api/agents/up-a/upload', 'a@example.com', {'name': '規格書.pdf', 'mediaType': 'application/pdf', 'data': base64.b64encode(b'%PDF' + b'x' * (5 * 1024 * 1024)).decode()})
    mark(st == 200 and json.loads(body).get('kind') == 'file', f'5MB 文件收得下（{st}）')
    # 超量：伺服器看 Content-Length 就先回 413（不讀內文），所以只送標頭，看回應
    import socket
    sk = socket.create_connection(('127.0.0.1', PORT), timeout=10)
    sk.sendall((f'POST /api/agents/up-a/upload HTTP/1.1\r\nHost: x\r\nX-Agent-Web: 1\r\nContent-Type: application/json\r\n'
                f'Cookie: {cookie("a@example.com")}\r\nContent-Length: {50 * 1024 * 1024}\r\nConnection: close\r\n\r\n').encode())
    resp = b''
    try:
        while (c := sk.recv(65536)): resp += c
    except OSError: pass
    sk.close()
    txt = resp.decode('utf-8', 'replace')
    mark(' 413 ' in txt.split('\r\n', 1)[0] and '文件上限 32MB' in txt, f'超過上限回 413＋正確上限說明（{txt[:40]!r}）')
    st, _ = req('/api/agents/up-b/upload', 'a@example.com', {'name': 'x.png', 'mediaType': 'image/png', 'data': data})
    mark(st == 404, f'傳到別人的 agent＝404（{st}）')

    # 跟著訊息送出：對話紀錄要留檔名，不留 base64；送給 agent 的 stdin 要有 image block
    st, _ = req('/api/agents/up-a/send', 'a@example.com', {'text': '看這張', 'images': [{'file': up.get('file'), 'name': up.get('name'), 'mediaType': 'image/png'}]})
    mark(st == 200, f'送出帶附圖（{st}）')
    _iso.until(lambda: '看這張' in _iso.read(f'{T}/stdin.txt') and '看這張' in _iso.read(f'{T}/data/up-a.history.json'))
    hist = json.load(open(f'{T}/data/up-a.history.json'))
    items = hist if isinstance(hist, list) else hist.get('items', [])
    user = [i for i in items if i.get('t') == 'user']
    ok = user and user[-1].get('images') and user[-1]['images'][0]['file'] == up.get('file')
    mark(ok, '對話紀錄留下附圖檔名')
    mark(data[:50] not in json.dumps(hist), '對話紀錄沒有塞 base64')
    sent = open(f'{T}/stdin.txt').read() if os.path.exists(f'{T}/stdin.txt') else ''
    mark('"type":"image"' in sent.replace(' ', '') and data[:40] in sent, 'agent 收到的是 image block（含 base64）')
    mark('看這張' in sent and up.get('file', 'zz') in sent, '文字和檔案路徑也一起給了 agent')

    st, _ = req('/api/agents/up-a/send', 'a@example.com', {'text': '', 'images': [{'file': up.get('file'), 'mediaType': 'image/png'}]})
    mark(st == 200, f'只有圖、沒有文字也能送（{st}）')

    # ── 文件──
    # 文件和圖片的差別：內容**不**進訊息，只把絕對路徑給 agent，它自己用讀檔工具開。
    pdf = b'%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n' + b'x' * 2048
    st, body = req('/api/agents/up-a/upload', 'a@example.com',
                   {'name': '規格書 v1.pdf', 'mediaType': 'application/pdf', 'data': base64.b64encode(pdf).decode()})
    doc = json.loads(body) if st == 200 else {}
    mark(st == 200 and doc.get('kind') == 'file' and doc.get('file', '').endswith('.pdf'), f'上傳 PDF（{st} {doc.get("file") or body[:80]}）')
    mark(doc.get('name') == '規格書 v1.pdf', '顯示用的名字保留原檔名（含中文與空白）')
    mark('/' not in doc.get('file', '/') and ' ' not in doc.get('file', ' '), '實體檔名是純 ASCII、不含路徑')
    saved_doc = os.path.join(HOME_A, 'agent-web-uploads', doc.get('file', 'x'))
    mark(os.path.isfile(saved_doc) and open(saved_doc, 'rb').read() == pdf, '檔案落在 agent 工作目錄，內容一樣')

    st, got = req(f'/api/agents/up-a/file?f={doc.get("file")}', 'a@example.com')
    mark(st == 200 and got == pdf, f'本人下載得到（{st}）')
    st, _ = req(f'/api/agents/up-a/file?f={doc.get("file")}', 'b@example.com')
    mark(st == 404, f'別的帳號拿不到（{st}）')

    # 其他常見格式與擋下來的格式
    txt = base64.b64encode('一二三\n'.encode()).decode()
    st, b2 = req('/api/agents/up-a/upload', 'a@example.com', {'name': 'notes.md', 'mediaType': 'text/markdown', 'data': txt})
    mark(st == 200 and json.loads(b2).get('file', '').endswith('.md'), f'Markdown 也收（{st}）')
    st, _ = req('/api/agents/up-a/upload', 'a@example.com', {'name': 'run.exe', 'mediaType': 'application/octet-stream', 'data': txt})
    mark(st == 400, f'不在白名單的副檔名擋下來（{st}）')
    st, _ = req('/api/agents/up-a/upload', 'a@example.com', {'name': 'noext', 'mediaType': '', 'data': txt})
    mark(st == 400, f'沒有副檔名也擋下來（{st}）')

    # 送出：紀錄留檔名、agent 收到的是「路徑」而不是內容
    before = len(open(f'{T}/stdin.txt').read()) if os.path.exists(f'{T}/stdin.txt') else 0
    st, _ = req('/api/agents/up-a/send', 'a@example.com',
                {'text': '看這份規格', 'files': [{'file': doc.get('file'), 'name': doc.get('name'), 'bytes': doc.get('bytes')}]})
    mark(st == 200, f'送出帶附檔（{st}）')
    _iso.until(lambda: saved_doc in _iso.read(f'{T}/stdin.txt')[before:] and '看這份規格' in _iso.read(f'{T}/data/up-a.history.json'))
    sent2 = open(f'{T}/stdin.txt').read()[before:] if os.path.exists(f'{T}/stdin.txt') else ''
    mark(saved_doc in sent2, 'agent 收到檔案的絕對路徑')
    mark('規格書 v1.pdf' in sent2 and '附檔' in sent2, '也告訴 agent 原始檔名')
    mark(base64.b64encode(pdf).decode()[:40] not in sent2, '★檔案內容沒有塞進訊息（只給路徑）')
    hist2 = json.load(open(f'{T}/data/up-a.history.json'))
    items2 = hist2 if isinstance(hist2, list) else hist2.get('items', [])
    u2 = [i for i in items2 if i.get('t') == 'user'][-1]
    mark(u2.get('files') and u2['files'][0]['file'] == doc.get('file'), '對話紀錄留下附檔檔名')

    st, _ = req('/api/agents/up-a/send', 'a@example.com', {'text': '', 'files': [{'file': doc.get('file'), 'name': doc.get('name')}]})
    mark(st == 200, f'只有附檔、沒有文字也能送（{st}）')
finally:
    srv.terminate()
    try: srv.wait(timeout=5)
    except Exception: srv.kill()
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{sum(res)} 過／{len(res) - sum(res)} 不過')
raise SystemExit(0 if all(res) else 1)
