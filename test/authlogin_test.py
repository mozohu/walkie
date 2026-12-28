"""官方 `claude auth login` 與 `codex login --device-auth` 流程的隔離測試。

為什麼要測：這段是用 pty 驅動互動式 CLI、靠比對畫面文字判斷成功（「Login successful.」），
CLI 改字就會壞；而且它會動憑證，壞掉等於所有人登不進來。
這裡用假 claude 演完整流程，不碰真的憑證、不碰正式服務。
用法：cd ~ && NODE=<node 20+ 路徑> python3 -I ~/agent-web/test/authlogin_test.py
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, shutil, subprocess, tempfile, time, urllib.error, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = os.environ.get('NODE', 'node'); PORT = 3969; B = f'http://127.0.0.1:{PORT}'
T = tempfile.mkdtemp(prefix='aw-auth-')
SECRET = 'x' * 40; EMAIL = 'a@example.com'
FAKE = os.path.join(T, 'fake-claude.sh')
open(FAKE, 'w').write('''#!/bin/sh
VERIFY_LOG=__T__/verified.log
# 1) 測試憑證：agent-web 會用 -p ... --output-format json 實際跑一次
case " $* " in *" -p "*)
  echo verified >> "$VERIFY_LOG"
  echo '{"type":"result","is_error":false,"result":"OK"}'
  exit 0 ;;
esac
# 2) 官方登入：印授權網址 → 等貼碼 → good#code 才算成功
if [ "$1" = auth ] && [ "$2" = login ]; then
  echo "Browser didn't open? Use the url below to sign in"
  echo "https://claude.ai/oauth/authorize?code=true&client_id=fake"
  printf 'Paste code here if prompted > '
  read -r code
  if [ "$code" = "good#code" ]; then mkdir -p "$HOME/.claude"; echo '{}' > "$HOME/.claude/.credentials.json"; echo "Login successful."; else echo "Login failed: That code wasn't accepted. It may be incomplete, expired, already used, or from an earlier sign-in attempt."; fi
  exit 0
fi
sleep 1
'''.replace('__T__', T))
os.chmod(FAKE, 0o755)
# 假 codex：login status 看 ~/.codex/auth.json；login --device-auth 印網址＋一次性代碼後等 cdx-approve（成功、寫 auth.json）或 cdx-deny（失敗）
FAKE_CDX = os.path.join(T, 'fake-codex.sh')
open(FAKE_CDX, 'w').write('''#!/bin/sh
if [ "$1" = login ] && [ "$2" = status ]; then
  echo "WARNING: proceeding, even though we could not create PATH aliases"
  if [ -s "$HOME/.codex/auth.json" ]; then echo "Logged in using ChatGPT"; exit 0; else echo "Not logged in"; exit 1; fi
fi
if [ "$1" = login ] && [ "$2" = --device-auth ]; then
  echo "Welcome to Codex [v0.0.0-fake]"
  echo "Follow these steps to sign in with ChatGPT using device code authorization:"
  echo "1. Open this link in your browser and sign in to your account"
  echo "   https://auth.openai.com/codex/device"
  echo "2. Enter this one-time code (expires in 15 minutes)"
  echo "   FAKE-CODE1"
  i=0; while [ $i -lt 120 ]; do
    if [ -e __T__/cdx-approve ]; then mkdir -p "$HOME/.codex"; echo '{"tokens":{"fake":1}}' > "$HOME/.codex/auth.json"; echo "Successfully logged in"; exit 0; fi
    if [ -e __T__/cdx-deny ]; then echo "Error: device code was denied"; exit 1; fi
    sleep 0.5; i=$((i+1))
  done
  echo "Error: timed out"; exit 1
fi
sleep 1
'''.replace('__T__', T))
os.chmod(FAKE_CDX, 0o755)
users = [{'email': EMAIL, 'home': T, 'agents': [{'id': 'au-claude', 'name': '假 Claude', 'provider': 'claude', 'bin': FAKE},
                                               {'id': 'au-codex', 'name': '假 Codex', 'provider': 'codex', 'bin': FAKE_CDX}]}]
json.dump(users, open(os.path.join(T, 'users.json'), 'w'), ensure_ascii=False)
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]
shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
# 舊的 setup-token 覆蓋值：登入成功後應該被清掉
os.makedirs(f'{T}/.config/agent-web', exist_ok=True)
open(f'{T}/.config/agent-web/claude-oauth-token', 'w').write('sk-ant-oat01-STALE')
env = {k: v for k, v in os.environ.items() if k not in ('ALLOWED_EMAILS', 'AGENTS_FILE')}
env.update(PORT=str(PORT), HOST='127.0.0.1', DATA_DIR=f'{T}/data', SPEAK_MODEL='off', USERS_FILE='users.json', TOKEN_TEST_COOLDOWN_MS='0',
           GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET=SECRET, HOME=T)
srv = subprocess.Popen([NODE, 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
res = []
def mark(ok, msg, extra=''): res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)
def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 3600}).encode()).rstrip(b'=').decode()
    s = base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p.encode(), hashlib.sha256).digest()).rstrip(b'=').decode()
    return f'agentweb={p}.{s}'
def req(path, body=None, timeout=100):
    r = urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None,
                               {'Content-Type': 'application/json', 'Cookie': cookie(EMAIL), 'X-Agent-Web': '1'})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f: return f.status, json.load(f)
    except urllib.error.HTTPError as e:
        try: return e.code, json.load(e)
        except Exception: return e.code, {}
try:
    for _ in range(600):
        try: urllib.request.urlopen(f'{B}/healthz', timeout=1); break
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)

    # 1) 取得授權連結
    st, r = req('/api/me/token/auth/start', {})
    mark(st == 200 and 'oauth/authorize' in (r.get('url') or ''), '拿得到官方授權連結', f'{st} {r}')

    # 2) 貼錯的授權碼：要回錯誤、而且不能動到既有憑證
    st, r = req('/api/me/token/auth/code', {'code': 'bad#code'})
    mark(st >= 400 and 'accepted' in str(r.get('error', '')), '授權碼錯誤有照實回報（新版字串 Login failed: …）', f'{st} {r}')
    mark(os.path.isfile(f'{T}/.config/agent-web/claude-oauth-token'), '失敗時不動既有的覆蓋 token')

    # 3) 重新開始，貼對的授權碼
    st, r = req('/api/me/token/auth/start', {})
    mark(st == 200 and r.get('url'), '可以重來一次', f'{st} {r}')
    st, r = req('/api/me/token/auth/code', {'code': 'good#code'})
    mark(st == 200 and not r.get('error'), '授權碼正確就完成登入', f'{st} {r}')
    mark(os.path.isfile(f'{T}/verified.log'), '完成後有實際跑一次驗證（假 claude 被 -p 叫到）',
         '沒有 verified.log：' + str(r))
    tok = f'{T}/.config/agent-web/claude-oauth-token'
    mark(not os.path.isfile(tok) or not open(tok).read().strip(), '成功後清掉舊的 setup-token 覆蓋值',
         (open(tok).read() if os.path.isfile(tok) else '(檔案已刪)'))

    # ── Codex（ChatGPT）：依 provider 分流，裝置碼登入 ──
    st, r = req('/api/me/token')
    pv = r.get('providers') or {}
    mark(st == 200 and pv.get('claude', {}).get('login') is True and pv.get('codex', {}).get('agents') == ['au-codex'] and pv['codex'].get('login') is False,
         'token 狀態分 provider：Claude 已登入、Codex 未登入', f'{st} {r}')
    mark(r.get('needs') == ['codex'] and r.get('needsToken') is False, '有一個 provider 能用時頂端不提示，needs 只列 codex', str(r))
    st, r = req('/api/me/token/test', {'provider': 'codex'})
    mark(st == 200 and r.get('ok') is False and 'Not logged in' in str(r.get('error')), '未登入時測 Codex 回「Not logged in」', f'{st} {r}')
    st, r = req('/api/me/token/auth/start', {'provider': 'codex'})
    mark(st == 200 and '/codex/device' in (r.get('url') or '') and r.get('code') == 'FAKE-CODE1', '拿得到 ChatGPT 裝置登入連結與一次性代碼', f'{st} {r}')
    st, r = req('/api/me/token/auth/code', {'code': 'good#code'})
    mark(st == 409, 'Codex 登入進行中貼 Claude 授權碼回 409', f'{st} {r}')
    st, r = req('/api/me/token/auth/wait', {'timeoutMs': 800})
    mark(st == 200 and r.get('done') is False and r.get('code') == 'FAKE-CODE1', '還沒在網頁完成前，等待回「未完成」', f'{st} {r}')
    open(f'{T}/cdx-deny', 'w').close()
    st, r = req('/api/me/token/auth/wait', {'timeoutMs': 10000})
    mark(st == 200 and r.get('done') is True and r.get('ok') is False and 'denied' in str(r.get('error')), '網頁拒絕時照實回報錯誤', f'{st} {r}')
    mark(not os.path.exists(f'{T}/.codex/auth.json'), '失敗時沒有寫入 Codex 憑證')
    os.remove(f'{T}/cdx-deny')
    st, r = req('/api/me/token/auth/wait', {'timeoutMs': 500})
    mark(st == 409, '失敗後流程已收掉，再等回 409', f'{st} {r}')
    st, r = req('/api/me/token/auth/start', {'provider': 'codex'})
    mark(st == 200 and r.get('code') == 'FAKE-CODE1', '可以重來一次（Codex）', f'{st} {r}')
    open(f'{T}/cdx-approve', 'w').close()
    st, r = req('/api/me/token/auth/wait', {'timeoutMs': 15000})
    mark(st == 200 and r.get('done') is True and r.get('ok') is True and (r.get('status') or {}).get('providers', {}).get('codex', {}).get('login') is True,
         '網頁同意後登入完成、狀態變已登入、驗證過', f'{st} {r}')
    mark(os.path.isfile(f'{T}/.codex/auth.json'), 'Codex 憑證寫在使用者家目錄 ~/.codex/auth.json')
    mark((r.get('verified') or {}).get('reply') == 'Logged in using ChatGPT', '完成後實際跑 codex login status 驗證（WARNING 行過濾掉）', str(r.get('verified')))
    st, r = req('/api/me/token/test', {'provider': 'codex'})
    mark(st == 200 and r.get('ok') is True and r.get('reply') == 'Logged in using ChatGPT', '測試 Codex 走 login status，不花額度', f'{st} {r}')
    st, r = req('/api/me/token')
    mark(st == 200 and r.get('needs') == [] and r.get('needsToken') is False, '兩個 provider 都登入後 needs 空', str(r))
    st, r = req('/api/me/token/test', {'provider': 'gemini'})
    mark(st == 400, '不認得的 provider 回 400', f'{st} {r}')
finally:
    srv.terminate()
    try: srv.wait(10)
    except Exception: srv.kill()
    if not os.environ.get('KEEP'): shutil.rmtree(T, ignore_errors=True)
    else: print('暫存目錄保留：', T)
print(f'\n{sum(res)} 過 / {len(res) - sum(res)} 不過')
raise SystemExit(0 if all(res) else 1)
