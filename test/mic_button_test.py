"""麥克風鈕一顆兩用：點一下＝切換語音／文字模式、按著不放＝對講機。

在這台另起測試實例（不碰正式服務），用假的 SpeechRecognition 驅動，所以不需要真麥克風，
headless 也能跑。檢查四件事：
  1. 開頁是文字模式，說明寫「點一下開語音模式」
  2. 點一下 → 進語音模式（按鈕亮起、aria-pressed=true）；再點一下 → 回文字模式
  3. 文字模式按著說話 → 字進輸入框、照一般送出（不走語音回覆）
  4. 語音模式按著說話 → 走語音路徑（送出時帶 voice 旗標）
  5. 語音模式開著時，回覆一律朗讀（不再要求這一輪是按通話鍵送的）
  6. 點一下切模式之後馬上按住說話，不會跳「麥克風還沒放開」（辨識器要等它真的 end 再開）
用法：python3 test/mic_button_test.py [截圖目錄]
"""
import os, sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import _iso   # 隔離環境變數與埠，要在最前面
import base64, hashlib, hmac, json, os, secrets, subprocess, sys, time
from playwright.sync_api import sync_playwright

SHOTS = sys.argv[1] if len(sys.argv) > 1 else None
PORT = int(os.environ.get('MIC_PORT', 3963)); B = f'http://127.0.0.1:{PORT}/'; SECRET = secrets.token_hex(24)
SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
res = []
def mark(ok, msg, extra=''):
    res.append(bool(ok)); print('過  ' if ok else '不過', msg, '' if ok else extra, flush=True)

def cookie(email):
    p = base64.urlsafe_b64encode(json.dumps({'e': email, 'x': int(time.time()) + 7200}).encode()).rstrip(b'=')
    return (p + b'.' + base64.urlsafe_b64encode(hmac.new(SECRET.encode(), p, hashlib.sha256).digest()).rstrip(b'=')).decode()

# 假的語音辨識：按下去開始、放開（stop）就吐一句最終結果
FAKE_SR = """
window.__spoken = null;
class FakeSR {
  constructor() { this.lang = ''; this.continuous = false; this.interimResults = false; this.maxAlternatives = 1; this.running = false;
    this.n = window.__srMade = (window.__srMade || 0) + 1; }
  // __wedge：模擬「卡死的辨識器」——start 永遠丟錯、abort 也不送 onend。
  // 真機上遇過這種狀態，程式如果只會重試同一個物件就永遠開不起來。
  start() {
    if (window.__wedge && this.n === window.__wedge) throw new Error('InvalidStateError');
    if (this.running) throw new Error('InvalidStateError');
    this.running = true; window.__srStarted = (window.__srStarted || 0) + 1; }
  stop() {
    if (!this.running) return; this.running = false;
    const t = window.__spoken || '測試語音輸入';
    this.onresult && this.onresult({ results: [Object.assign([{ transcript: t }], { isFinal: true })] });
    this.onend && this.onend();
  }
  abort() { window.__srAborted = (window.__srAborted || 0) + 1;
    if (window.__wedge && this.n === window.__wedge) return;          // 卡死的：連 onend 都不送
    if (!this.running) return; this.running = false; this.onend && this.onend(); }
}
window.SpeechRecognition = FakeSR; window.webkitSpeechRecognition = FakeSR;
window.speechSynthesis = { speak(u) { setTimeout(() => u.onend && u.onend(), 5); }, cancel() {}, getVoices: () => [] };
window.SpeechSynthesisUtterance = function (t) { this.text = t; };
"""

srv = subprocess.Popen([sys.executable, '-I', os.path.join(SRC, 'test/run_instance.py'), str(PORT), SECRET],
                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    for line in srv.stdout:
        print(line.rstrip(), flush=True)
        if line.startswith('READY'):
            break
    else:
        raise SystemExit('測試實例起不來')
    with sync_playwright() as pw:
        br = pw.chromium.launch(args=['--use-gl=angle', '--use-angle=swiftshader'])
        ctx = br.new_context(viewport={'width': 390, 'height': 844}, locale='zh-TW')
        ctx.add_cookies([{'name': 'agentweb', 'value': cookie('admin@example.com'), 'domain': '127.0.0.1', 'path': '/'}])
        ctx.add_init_script(FAKE_SR)
        pg = ctx.new_page()
        sent = []
        pg.route('**/api/agents/*/send', lambda r: (sent.append(json.loads(r.request.post_data or '{}')),
                                                    r.fulfill(status=200, content_type='application/json', body='{"ok":true}')))
        pg.goto(B)
        pg.wait_for_selector('#hdr:not([hidden])', timeout=30000)      # 登入與 agent 清單載完才會露出輸入區
        pg.wait_for_selector('#voiceBtn:visible', timeout=30000)
        mic = pg.locator('#voiceBtn')

        t = mic.get_attribute('title') or ''
        mark('文字模式' in t and '點一下' in t, '開頁是文字模式，說明講清楚兩種用法', t)

        def tap():
            box = mic.bounding_box()
            pg.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
            was = pg.evaluate('V.on')
            with _iso.quick(pg): pg.mouse.down(); pg.wait_for_timeout(60); pg.mouse.up()
            for _ in range(100):
                if pg.evaluate('V.on') != was: break
                pg.wait_for_timeout(100)
            pg.wait_for_timeout(400)

        def hold(text, ms=700):
            pg.evaluate('t => window.__spoken = t', text)
            box = mic.bounding_box()
            pg.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
            pg.mouse.down(); pg.wait_for_timeout(ms); pg.mouse.up(); pg.wait_for_timeout(900)
            for _ in range(100):
                if sent: break
                pg.wait_for_timeout(100)      # 機器忙時多等

        tap()
        mark(pg.evaluate('document.querySelector("#voiceBtn").classList.contains("on")')
             and mic.get_attribute('aria-pressed') == 'true', '點一下 → 進語音模式')
        mark((pg.evaluate('window.__srAborted || 0') or 0) >= 1, '點一下不會把那一下的收音當成話送出')
        tap()
        mark(not pg.evaluate('document.querySelector("#voiceBtn").classList.contains("on")'), '再點一下 → 回文字模式')

        sent.clear(); hold('文字模式測試一句')
        mark(len(sent) == 1 and sent[0].get('text') == '文字模式測試一句' and not sent[0].get('voice'),
             '文字模式按著說話＝語音輸入，照一般送出（不帶 voice）', json.dumps(sent, ensure_ascii=False))

        tap(); sent.clear(); hold('語音模式測試一句')
        mark(len(sent) == 1 and sent[0].get('text') == '語音模式測試一句' and sent[0].get('voice') is True,
             '語音模式按著說話＝對講機，帶 voice 旗標', json.dumps(sent, ensure_ascii=False))

        # 點一下（會 abort 收音）之後**馬上**按住說話：以前辨識器還在釋放，start() 丟錯就跳
        # 「麥克風還沒放開」。現在 startRec 會等 onend 再開，所以照樣送得出去。
        sent.clear()
        tap()                                     # 進語音模式（這一下會 abort 掉那一小段收音）
        hold('點完馬上按住說的話', ms=600)
        err = pg.evaluate("() => document.querySelector('#input').classList.contains('voice-error')")
        mark(len(sent) == 1 and sent[0].get('text') == '點完馬上按住說的話' and not err,
             '點一下之後馬上按住說話，不會卡在「麥克風還沒放開」', json.dumps(sent, ensure_ascii=False) + ' err=' + str(err))
        tap()                                     # 切回文字模式，不影響後面的檢查

        # 辨識器卡死（start 永遠丟錯、abort 不送 onend）時要換一個新的，不能一直重試同一個
        # 
        sent.clear()
        pg.evaluate("window.__wedge = (window.__srMade || 1)")       # 讓目前這個辨識器卡死
        hold('辨識器卡死也要救得回來', ms=900)
        made = pg.evaluate("() => window.__srMade || 0")
        mark(len(sent) == 1 and sent[0].get('text') == '辨識器卡死也要救得回來',
             '辨識器卡死時自動換一個新的，話照樣送得出去', json.dumps(sent, ensure_ascii=False) + ' 建過 ' + str(made) + ' 個')
        pg.evaluate("window.__wedge = 0")

        # 語音模式只要開著，回覆就要念出來
        src = open(os.path.join(SRC, 'public/index.html'), encoding='utf-8').read()
        mark('if (!V.on || !V.lastInputVoice) return;' not in src and 'function voiceOnItem(it) {' in src,
             '語音模式下不再因為「不是按通話鍵送的」就不念回覆')

        if SHOTS:   # 三種底色各拍一張（黑＝文字、綠＝語音、紅＝收音中）
            os.makedirs(SHOTS, exist_ok=True)
            def shot(name):
                pg.wait_for_timeout(300)        # 底色有 .15s 轉場，太早拍會拍到過渡色
                b = mic.bounding_box()
                pg.screenshot(path=os.path.join(SHOTS, name), clip={'x': b['x'] - 6, 'y': b['y'] - 6,
                                                                    'width': b['width'] + 12, 'height': b['height'] + 12})
            pg.evaluate('document.querySelector("#voiceBtn").className = "voice-push"'); shot('mic-text.png')
            pg.evaluate('document.querySelector("#voiceBtn").className = "voice-push on"'); shot('mic-voice.png')
            pg.evaluate('document.querySelector("#voiceBtn").className = "voice-push on talking"'); shot('mic-talking.png')
            pg.screenshot(path=os.path.join(SHOTS, 'mic.png'))
        br.close()
finally:
    try: srv.stdin.close()
    except Exception: pass
    srv.wait(timeout=30)
print(f'\n{sum(res)}/{len(res)} 過')
sys.exit(0 if all(res) else 1)
