"""測試隔離。每支測試的第一個 import：
1. 環境變數只留下面列的。在 Walkie 的 agent 裡跑時，正式站的開關（PUSH_TIERS、TODO_GRAPHQL、INJECT_*…）會被繼承，帶進測試實例就會假失敗。
2. 搬進自己的網路空間再重新執行自己：埠寫死也不會和別份測試搶，也連不到正式服務（埠 3960）與外網。
   不能開網路空間的地方（macOS、鎖住 user namespace 的容器）改成排隊：同一台一次只跑一支。
要給測試新的開關：名字用 AW_ 開頭，或加進 KEEP。AW_ISO=lock 強制用排隊（測這條路用）。"""
import contextlib, os, subprocess, sys, time
KEEP = {'PATH', 'HOME', 'USER', 'LOGNAME', 'SHELL', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TERM', 'TZ', 'TMPDIR', 'NODE', 'KEEP', 'SHOT', 'SHOTS', 'DISPLAY',
        'PLAYWRIGHT_BROWSERS_PATH', 'PYTHONPATH', 'PYTHONUNBUFFERED', 'STATUS_PORT', 'JUDGE_PORT', 'MIC_PORT', 'SHARE_PORT', 'HINT_PORT', 'PUNCT_PORT', 'KEEP_PORT'}
NEED_HOST = {'runas_test.py', 'runas_upload_test.py', 'sshkey_test.py',      # 要 sudo／本機 sshd，進了網路空間就不能用
             'admin_test.py', 'users_test.py'}      # 驗「家目錄屬於 root」：裡面 root 會顯示成 nobody。這幾支的埠用 port() 挑空的
# 假網卡：只有 lo 的話瀏覽器會認定斷線（navigator.onLine＝false）。沒有對外的路由，還是連不出去
UP = 'ip link set lo up && ip link add aw0 type dummy && ip addr add 192.0.2.1/32 dev aw0 && ip link set aw0 up && exec unshare -U --map-user=%d --map-group=%d -- "$@"' % (os.getuid(), os.getgid())   # 第二層把身分換回自己（不然會變 root，chromium 不肯開）
def clean(env):
    out = {k: v for k, v in env.items() if k in KEEP or (k.startswith('AW_') and not k.startswith('AW_HANDOFF'))}      # AW_HANDOFF 是正式站的開關，不是給測試的
    out.setdefault('LANG', 'C.UTF-8')
    if not out.get('NODE'):
        from _prod import node_bin
        out['NODE'] = node_bin()
    return out
def wrap(argv): return ['unshare', '-Urn', '--', 'sh', '-c', UP, 'sh', *argv]
def can_wrap():
    try: return subprocess.run(wrap(['true']), stdin=subprocess.DEVNULL, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired): return False
def port():
    """挑一個空的埠：給 NEED_HOST 那幾支用（它們和別人共用這台的網路）"""
    import socket
    with socket.socket() as s: s.bind(('127.0.0.1', 0)); return s.getsockname()[1]
def until(fn, secs=40):
    """等到 fn() 成立就回它的值；到期回最後一次的值（由後面的檢查判不過）。取代「固定睡幾秒再看」：機器忙時固定的秒數不夠。
    只用在「應該會發生」的事；要驗「不該發生」的，照舊睡固定時間再看。"""
    end = time.time() + secs; v = None
    while time.time() < end:
        try:
            v = fn()
            if v: return v
        except Exception: pass
        time.sleep(0.1)
    return v
@contextlib.contextmanager
def quick(pg):
    """「點一下」要在 280 毫秒內放開才算；機器忙時按下與放開會隔更久，變成按住說話。這段期間把頁面的時鐘停住，滑鼠事件照樣是真的。"""
    pg.evaluate('() => { const real = Date.now, t = real.call(Date); window.__clock = () => { Date.now = real; }; Date.now = () => t; }')
    try: yield
    finally: pg.evaluate('() => window.__clock()')
def tap(loc):
    with quick(loc.page): loc.click()
def read(path):
    try: return open(path, encoding='utf-8').read()
    except OSError: return ''
def enter():
    mode = os.environ.get('AW_ISO', '')
    if mode in ('net', 'held'): return      # 已經在裡面（自己重新執行的，或測試再叫起來的 run_instance.py）
    env = clean(os.environ); os.environ.clear(); os.environ.update(env)
    if mode != 'lock' and os.path.basename(sys.argv[0]) not in NEED_HOST and can_wrap():
        os.environ['AW_ISO'] = 'net'; a = wrap([sys.executable, *sys.orig_argv[1:]])
        sys.stdout.flush(); os.execvp(a[0], a)
    import fcntl, tempfile
    global _lock                            # 開著就占著，程序結束（含被砍）自動放
    _lock = open(os.path.join(tempfile.gettempdir(), 'aw-test-%d.lock' % os.getuid()), 'a')
    fcntl.flock(_lock, fcntl.LOCK_EX); os.environ['AW_ISO'] = 'held'
enter()
