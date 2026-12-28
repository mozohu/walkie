"""給要另起測試實例的瀏覽器測試用（judge_settings、mic_button、share_target 等）：在這台另起一個測試實例，不碰正式服務。
帳號：admin@example.com（管理員，家目錄＝本機 HOME，agents＝正式設定各種類型各一個的複本，id 前綴 br-）
      other@example.com（一般帳號，暫存家目錄，一個 claude agent，用來測權限）
印出 READY 後一直跑，stdin 關掉（ssh 斷線）就收掉並刪暫存目錄。
用法：python3 -I ~/agent-web/test/run_instance.py <port> <SESSION_SECRET>"""
import json, os, shutil, subprocess, tempfile, sys, time, urllib.request
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SRC, 'test')); from _prod import load_env, prod_agents, test_env, node_bin
port, secret = int(sys.argv[1]), sys.argv[2]
if port == 3960 or len(secret) < 32: raise SystemExit('埠不能是 3960、SESSION_SECRET 至少 32 字')
T = tempfile.mkdtemp(prefix=f'aw-browsertest-{port}-'); HOME = os.path.expanduser('~')
os.makedirs(f'{T}/home-other')
[shutil.copy(os.path.join(SRC, f), T) for f in os.listdir(SRC) if f.endswith('.mjs')]; shutil.copytree(os.path.join(SRC, 'public'), os.path.join(T, 'public'))
seen, mine = set(), []
for a in prod_agents(SRC, load_env(SRC)):
    if a['provider'] in seen: continue
    seen.add(a['provider'])
    mine.append({k: v for k, v in a.items() if k not in ('cwd',)} | {'id': 'br-' + a['provider'], 'name': '測試' + a['name']})
claude = next(a for a in mine if a['provider'] == 'claude')
# 一般帳號：有 awtest 測試帳號（runas_test.py 的前置）就用它＋假 agent，測「以別的 Linux 帳號執行」與訂閱 token 畫面
RUNAS = os.path.isdir('/home/awtest') and os.access('/usr/local/bin/aw-fake-agent', os.X_OK)
other = ({'email': 'other@example.com', 'home': '/home/awtest', 'agents': [{'id': 'br-other', 'name': '別人 Claude Code', 'provider': 'claude', 'bin': '/usr/local/bin/aw-fake-agent'}]}
         if RUNAS else {'email': 'other@example.com', 'home': f'{T}/home-other', 'agents': [{**claude, 'id': 'br-other', 'name': '別人 Claude Code'}]})
users = [{'email': 'admin@example.com', 'home': HOME, 'agents': mine}, other]
json.dump(users, open(f'{T}/users.json', 'w'), ensure_ascii=False)
env = test_env(SRC, port, f'{T}/data'); env.pop('AGENTS_FILE', None)
env.update(USERS_FILE='users.json', SESSION_SECRET=secret, ADMIN_EMAILS='admin@example.com', PUBLIC_URL='')
srv = subprocess.Popen([node_bin(), 'server.mjs'], cwd=T, env=env, stdout=open(f'{T}/server.log', 'w'), stderr=subprocess.STDOUT)
try:
    for _ in range(600):
        try: urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz', timeout=1); break
        except Exception:
            if srv.poll() is not None: raise SystemExit('測試實例沒起來：\n' + open(f'{T}/server.log').read()[-1500:])
            time.sleep(0.1)
    print('READY', json.dumps({'agents': [a['id'] for a in mine], 'names': {a['id']: a['name'] for a in mine}, 'home_other': f'{T}/home-other', 'runas': RUNAS}, ensure_ascii=False), flush=True)
    sys.stdin.read()
finally:
    if RUNAS:   # 測試留下的 token 一定清掉
        subprocess.run(['sudo', '-n', '-u', 'awtest', '-H', '/usr/local/lib/agent-web/launch', 'set-token'], input='', text=True)
        subprocess.run(['sudo', '-n', '-u', 'awtest', '-H', '/usr/local/lib/agent-web/launch', 'exec', '/home/awtest', '/usr/local/bin/aw-fake-agent', 'auth', 'logout'], capture_output=True)
    srv.terminate()
    try: srv.wait(10)
    except Exception: srv.kill()
    shutil.rmtree(T, ignore_errors=True)
