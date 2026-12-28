"""從別的 App 分享進來。

在這台另起測試實例（不碰正式服務），用真的瀏覽器：等 service worker 裝好之後，
從頁面 POST 一份 multipart 到 ./share（和 Android 系統分享送出來的一模一樣），
再重新載入，檢查文字有沒有進輸入框、檔案有沒有進附件列。
用法：python3 test/share_target_test.py [截圖目錄]
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, secrets, subprocess, sys, time
from playwright.sync_api import sync_playwright

SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
PORT = int(os.environ.get('SHARE_PORT', 3966)); B = f'http://127.0.0.1:{PORT}/'; SECRET = secrets.token_hex(24)
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = []
def mark(ok, msg, extra=''):
    res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)

def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 7200}).encode()).rstrip(b'=')
    return (p + b'.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p, hashlib.sha256).digest()).rstrip(b'=')).decode()

# 1×1 的 PNG，當成分享過來的圖片
PNG_B64 = ('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==')

srv = subprocess.Popen([sys.executable, '-I', os.path.join(SRC, 'test/run_instance.py'), str(PORT), SECRET],
                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    for line in srv.stdout:
        print(line.rstrip(), flush=True)
        if line.startswith('READY'):
            break
    else:
        raise SystemExit('測試實例起不來')

    # manifest 要宣告 share_target，Android 才會把這個 App 放進分享選單
    import urllib.request
    mf = json.loads(urllib.request.urlopen(B + 'manifest.webmanifest').read())
    st = mf.get('share_target') or {}
    mark(st.get('action') == './share' and st.get('method') == 'POST'
         and st.get('enctype') == 'multipart/form-data'
         and (st.get('params') or {}).get('text') == 'text'
         and ((st.get('params') or {}).get('files') or [{}])[0].get('name') == 'files',
         'manifest 宣告了 share_target（POST multipart，收 text 與 files）', json.dumps(st, ensure_ascii=False))

    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context(viewport={'width': 390, 'height': 844}, locale='zh-TW')
        ctx.add_cookies([{'name': 'agentweb', 'value': cookie('admin@example.com'), 'domain': '127.0.0.1', 'path': '/'}])
        pg = ctx.new_page()
        pg.goto(B); pg.wait_for_selector('#hdr:not([hidden])', timeout=30000)
        pg.wait_for_function("() => navigator.serviceWorker.controller !== null", timeout=30000)
        mark(True, 'service worker 裝好並接管了頁面')

        # 模擬 Android 分享：文字（LINE 多半把網址塞在 text 裡）＋一個檔案
        got = pg.evaluate("""async (png) => {
          const fd = new FormData();
          fd.append('title', '分享的標題');
          fd.append('text', '這是 LINE 分享過來的字 https://example.com/abc');
          fd.append('url', '');
          const bin = Uint8Array.from(atob(png), c => c.charCodeAt(0));
          fd.append('files', new File([bin], '照片.png', { type: 'image/png' }));
          const r = await fetch('./share', { method: 'POST', body: fd });
          return { ok: r.ok, url: r.url };
        }""", PNG_B64)
        mark(got['ok'] and 'share=1' in got['url'], 'POST ./share 被 service worker 接走並轉回主畫面', json.dumps(got))

        pg.goto(B + '?share=1'); pg.wait_for_selector('#hdr:not([hidden])', timeout=30000)
        pg.wait_for_function("() => document.querySelector('#input').value.length > 0", timeout=20000)
        val = pg.input_value('#input')
        mark('LINE 分享過來的字' in val and 'https://example.com/abc' in val, '分享的文字進了輸入框', val)
        mark(val.count('分享的標題') <= 1, '標題和內文重複時不會貼兩次', val)
        pg.wait_for_function("() => !document.querySelector('#shelf').hidden", timeout=20000)
        chips = pg.locator('#shelf .chip').count()
        mark(chips == 1, '分享的檔案進了附件列', str(chips))
        mark(pg.evaluate("() => new URLSearchParams(location.search).has('share')") is False, '網址上的 ?share 用完清掉')
        sent = pg.evaluate("() => window.__sentForTest || null")
        mark(sent is None, '不會自動送出（讓他先挑 agent、補一句話）')

        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True); pg.screenshot(path=os.path.join(SHOTS, 'share.png'))

        # 取走之後快取要清空（輸入框裡還有字是草稿功能，不是又進來一次）
        pg.goto(B); pg.wait_for_selector('#hdr:not([hidden])', timeout=30000); pg.wait_for_timeout(1500)
        left = pg.evaluate("""async () => {
          const c = await caches.open('agent-web-share');
          const ks = await c.keys();
          return ks.map(r => new URL(r.url).pathname);
        }""")
        mark(left == [], '取走之後分享快取清空（同一份不會再進來一次）', json.dumps(left, ensure_ascii=False))
        br.close()
finally:
    try: srv.stdin.close()
    except Exception: pass
    srv.wait(timeout=30)
print(f'\n{sum(res)}/{len(res)} 過')
sys.exit(0 if all(res) else 1)
