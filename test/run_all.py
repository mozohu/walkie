"""一條指令跑完整測試，最後印總表。任何一支不過，結束碼就不是 0。
用法：python3 test/run_all.py [名稱片段 …]        只跑檔名含這些字的；不給＝全部
      --env-file <檔>   先把這份設定（例如正式站的 secrets.env）放進環境再跑，驗證不會漏進測試（內容不會印出來）
      --times N         整套連續跑 N 次，全過才算過
      --copies N        N 份同時跑，全過才算過
      --jobs N          每一份裡面同時跑幾支（預設 1；每支要約 300MB 記憶體，4 核的機器建議 3）
      --logs <目錄>     每支的完整輸出放哪裡（預設開一個暫存目錄，不會自動刪）
不重試：第一次不過就是不過。結束碼 0 但有「不過」、或一項檢查都沒印的，也算不過。
需要 Node 20.6+、Python 3.10+、playwright＋chromium。每支都自己隔離（見 _iso.py），可以和別人的測試同時跑。"""
import argparse, glob, os, re, signal, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
MANUAL = {      # 不在完整測試裡：要對正式網址
    'pwatest.py': '對正式網址'}
HELPER = {'_prod.py', '_iso.py', 'run_instance.py', 'run_all.py'}
NEED = {n: (lambda: os.path.isdir('/home/awtest') and os.access('/usr/local/bin/aw-fake-agent', os.X_OK), '這台沒有測試帳號 awtest') for n in ('runas_test.py', 'runas_upload_test.py', 'sshkey_test.py')}
LIMIT = 1800
def listing():
    have = {os.path.basename(f) for p in ('*.py', '*.mjs') for f in glob.glob(os.path.join(HERE, p))}
    tests = sorted(n for n in have if re.search(r'(_test|_browser)\.py$|[._]test\.mjs$', n))
    lost = have - set(tests) - set(MANUAL) - HELPER
    if lost: raise SystemExit('這些檔不知道該不該跑，請照 *_test.py／*_browser.py 命名，或在 run_all.py 登記：' + '、'.join(sorted(lost)))
    bare = [n for n in tests if n.endswith('.py') and n != 'tmpdir_test.py' and 'import _iso' not in open(os.path.join(HERE, n), encoding='utf-8').read()]
    if bare: raise SystemExit('這些測試沒有隔離，會搶埠、吃到正式站的開關。照別支在最前面加 import _iso 那一行：' + '、'.join(bare))
    return tests
def one(name, log, env):
    argv = [env['NODE'] if name.endswith('.mjs') else sys.executable, os.path.join(HERE, name)]; t = time.time()
    with open(log, 'w') as f:
        p = subprocess.Popen(argv, cwd=tempfile.gettempdir(), env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        try: rc = p.wait(LIMIT)
        except subprocess.TimeoutExpired: rc = '逾時'
        finally:
            try: os.killpg(p.pid, signal.SIGKILL)      # 測試中途當掉時留下的測試實例
            except ProcessLookupError: pass
    out = open(log, errors='replace').read()
    good = len(re.findall(r'^(?:過 |ok |✓|✅|PASS)', out, re.M)); bad = re.findall(r'^(?:不過|FAIL|✗|not ok).*', out, re.M)
    return {'name': name, 'ok': rc == 0 and not bad and good > 0, 'rc': rc, 'good': good, 'bad': bad, 'sec': time.time() - t, 'tail': out.strip().splitlines()[-1:]}
def suite(tag, tests, logs, env, jobs):
    os.makedirs(logs, exist_ok=True)
    def run(n):
        if n in NEED and not NEED[n][0](): return {'name': n, 'ok': None, 'why': NEED[n][1]}
        r = one(n, os.path.join(logs, n + '.log'), env)
        print(f"{tag}{'過  ' if r['ok'] else '不過'} {n}  {r['good']} 項  {r['sec']:.0f} 秒", flush=True)
        return r
    with ThreadPoolExecutor(jobs) as ex: return list(ex.map(run, tests))
def table(tag, rows, logs):
    ran = [r for r in rows if r['ok'] is not None]; bad = [r for r in ran if not r['ok']]
    print(f"\n── {tag}總表 ──")
    for r in rows:
        if r['ok'] is None: print(f"略過  {r['name']:<28} {r['why']}"); continue
        print(f"{'過    ' if r['ok'] else '不過  '}{r['name']:<28} {r['good']:>4} 項  {r['sec']:>4.0f} 秒")
        if not r['ok']:
            for b in r['bad'][:8]: print('        ' + b[:300])
            if not r['bad']: print(f"        結束碼 {r['rc']}：{(r['tail'] or ['沒有輸出'])[0][:300]}")
    print(f"{len(ran) - len(bad)} 支過／{len(bad)} 支不過／{len(rows) - len(ran)} 支略過，共 {sum(r['good'] for r in ran)} 項檢查。紀錄：{logs}", flush=True)
    return bool(ran) and not bad
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('only', nargs='*'); ap.add_argument('--env-file'); ap.add_argument('--times', type=int, default=1); ap.add_argument('--copies', type=int, default=1); ap.add_argument('--jobs', type=int, default=1); ap.add_argument('--logs')
    a = ap.parse_args(); tests = [n for n in listing() if not a.only or any(k in n for k in a.only)]
    if not tests: raise SystemExit('沒有符合的測試')
    if min(a.times, a.copies, a.jobs) < 1: raise SystemExit('--times、--copies、--jobs 至少 1')
    from _prod import node_bin
    env = dict(os.environ); env.setdefault('NODE', node_bin()); env['PYTHONUNBUFFERED'] = '1'
    if a.env_file:
        ks = [l.strip().split('=', 1) for l in open(a.env_file) if '=' in l and not l.strip().startswith('#')]; env.update((k, v.strip('\'"')) for k, v in ks)
        print(f'帶著 {a.env_file} 的 {len(ks)} 個開關跑')
    logs = os.path.abspath(a.logs or tempfile.mkdtemp(prefix='aw-runall-')); good = []
    for t in range(a.times):
        got = {}
        def go(c):
            tag = (f'第 {t + 1} 次 ' if a.times > 1 else '') + (f'第 {c + 1} 份 ' if a.copies > 1 else ''); d = os.path.join(logs, f'{t + 1}-{c + 1}'); got[c] = (tag, suite(tag, tests, d, env, a.jobs), d)
        th = [threading.Thread(target=go, args=(c,)) for c in range(a.copies)]; [x.start() for x in th]; [x.join() for x in th]
        for c in range(a.copies): good.append(c in got and table(*got[c]))
    if len(good) > 1: print(f'\n合計 {sum(good)}/{len(good)} 份完整測試全過')
    return 0 if all(good) else 1
if __name__ == '__main__': sys.exit(main())
