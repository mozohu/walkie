"""測試共用：讀這台正式的 agent 設定（跟 server.mjs 同順序：data/users.json > USERS_FILE > AGENTS_FILE），
回傳 agent 清單（cwd 預設＝家目錄）。測試只拿它來知道 bin／model，一律另起測試實例，絕不打正式服務（埠 3960）。"""
import json, os
ISO = os.environ.get('AW_ISO') in ('net', 'held')      # 經過 _iso.py 的測試：就算程式目錄裡有正式設定也不讀
FAKE = lambda src: [{'id': 'fake-claude', 'name': '假 Claude', 'provider': 'claude', 'bin': os.path.join(src, 'test', 'fake-agent.sh')}]
def load_env(src):
    env = dict(os.environ)
    f = os.path.join(src, 'secrets.env')
    if ISO or not os.path.exists(f):
        # 沒有正式設定（開發機、剛 clone 下來）：用測試值，agent 用假的（見 prod_agents）
        env.update(GOOGLE_CLIENT_ID='test.apps.googleusercontent.com', SESSION_SECRET='t' * 40, WEB_TOKEN='w' * 24)
        return env
    for line in open(f):
        line = line.strip()
        if line and not line.startswith('#') and '=' in line: k, v = line.split('=', 1); env[k] = v
    return env
def prod_agents(src, env):
    if ISO: return FAKE(src)
    saved = os.path.join(env.get('DATA_DIR') or os.path.join(src, 'data'), 'users.json')
    users = None
    if os.path.exists(saved): users = json.load(open(saved))
    elif env.get('USERS_FILE'): users = json.load(open(os.path.join(src, env['USERS_FILE'])))
    if users is not None:
        return [{**a, 'cwd': os.path.join(u['home'], a['cwd']) if a.get('cwd') else u['home'], '_owner': u['email']} for u in users for a in u.get('agents', [])]
    f = os.path.join(src, env.get('AGENTS_FILE', 'agents.json'))
    if os.path.exists(f): return json.load(open(f))
    # 沒有正式設定：一個假的 Claude agent（test/fake-agent.sh），測試不會真的叫模型
    return FAKE(src)
def test_env(src, port, data_dir):
    """測試實例的環境：拿掉正式的帳號設定，改用測試目錄的 agents.json"""
    env = load_env(src)
    for k in ('USERS_FILE', 'ALLOWED_EMAILS'): env.pop(k, None)
    env.update(PORT=str(port), HOST='127.0.0.1', DATA_DIR=data_dir, SPEAK_MODEL='off', AGENTS_FILE='agents.json')
    return env
def node_bin():
    """Node 20+：NODE 環境變數 > 各台慣用位置（~/.local/opt、fnm）> PATH 的 node"""
    import glob
    if os.environ.get('NODE'): return os.environ['NODE']
    home = os.path.expanduser('~')
    for pat in (f'{home}/.local/opt/node-v2*/bin/node', f'{home}/.local/share/fnm/node-versions/v2*/installation/bin/node'):
        hits = sorted(glob.glob(pat))
        if hits: return hits[-1]
    return 'node'
