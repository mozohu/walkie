// 文字模式「圈選 → 朗讀」的邏輯測試（主機上沒有瀏覽器，用假 DOM 跑真的前端程式）
//   node test/selection-read.test.mjs
// 驗：圈選偵測、浮鈕出現、摘要朗讀走 api/voice/speech 串流、長文自動接著念、停止鈕、斷網顯示。
process.env.TZ = 'Asia/Taipei';      // 日期線的預期值照這個時區寫
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const html = fs.readFileSync(path.join(ROOT, 'public', 'index.html'), 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]).join('\n');

// boot() 在假 DOM 下會半路失敗（不影響要測的部分）；但測試本身的錯誤要印出來，不要變成卡住
process.on('unhandledRejection', e => {
  const m = String(e && e.stack || e);
  if (/at boot|at async boot/.test(m)) return;
  console.log('FAIL 測試過程出錯\n' + m);
  process.exit(1);
});

let fails = 0;
const ok = (cond, name, extra = '') => { console.log(`${cond ? 'PASS' : 'FAIL'} ${name}${cond ? '' : '  ' + extra}`); if (!cond) fails++; };

// ── 假 DOM ──────────────────────────────────────────────────────────────────
const spoken = [];            // 念出去的每一段
const fetched = [];           // 送出去的請求
let selection = null;         // 目前的圈選

class El {
  constructor(id = '') {
    this.id = id; this.children = []; this.style = {}; this.hidden = false;
    this._text = ''; this._cls = ''; this.dataset = {}; this.handlers = {};
  }
  get textContent() { return this._text; }
  set textContent(v) { this._text = String(v ?? ''); }
  get className() { return this._cls; }
  set className(v) { this._cls = String(v ?? ''); }
  get classList() {
    const self = this;
    return {
      add: c => { if (!self._cls.split(' ').includes(c)) self._cls = (self._cls + ' ' + c).trim(); },
      remove: c => { self._cls = self._cls.split(' ').filter(x => x && x !== c).join(' '); },
      contains: c => self._cls.split(' ').includes(c),
      toggle: (c, on) => on ? self.classList.add(c) : self.classList.remove(c),
    };
  }
  set innerHTML(v) { this._html = v; }
  get innerHTML() { return this._html || ''; }
  append(...k) { this.children.push(...k); }
  appendChild(k) { this.children.push(k); return k; }
  prepend(...k) { this.children.unshift(...k); }
  remove() {}
  setAttribute() {}
  getAttribute() { return null; }
  addEventListener(t, f) { (this.handlers[t] ||= []).push(f); }
  removeEventListener() {}
  closest(sel) { return sel === '#log' ? els['#log'] : null; }
  getBoundingClientRect() { return { top: 100, bottom: 130, left: 40, right: 180, width: 140, height: 30 }; }
  scrollTo() {} focus() {} blur() {} querySelector() { return null; } querySelectorAll() { return []; }
  showModal() { this.open = true; }
  close() { this.open = false; const f = this.onclose; if (f) f(); }
  fire(t, ev = {}) { (this.handlers[t] || []).forEach(f => f({ preventDefault() {}, stopPropagation() {}, ...ev })); }
}
const els = {};
const $ = sel => (els[sel] ||= new El(sel));
for (const id of ['#log', '#selSpeak', '#pickSpeak', '#ftr', '#pickbar', '#pickCount', '#askDlg', '#askTitle', '#askMsg', '#askYes', '#askNo', '#vReply', '#vHeard', '#vState', '#vOrb', '#conn', '#hdr', '#sDot', '#sText', '#stopBtn', '#qChip', '#qPop', '#menuInfo', '#updBtn', '#menuBtn', '#voice', '#vHintSwitch', '#toolsBtn', '#input']) $(id);

const listeners = {};
const document = {
  documentElement: { style: { setProperty() {} }, classList: new El().classList },
  body: new El('body'),
  hidden: false, visibilityState: 'visible', hasFocus: () => true,      // 朗讀只在前景播
  querySelector: $,
  querySelectorAll: () => [],
  getElementById: id => $('#' + id),
  createElement: () => new El(),
  createTextNode: t => ({ nodeType: 3, textContent: t }),
  addEventListener: (t, f) => { (listeners[t] ||= []).push(f); },
  removeEventListener() {},
  fire: (t, ev = {}) => (listeners[t] || []).forEach(f => f({ preventDefault() {}, ...ev })),
};

class Utterance {
  constructor(text) { this.text = text; }
}
let synthDelay = 1;          // 每段念多久（測守門計時器時調大）
const speechSynthesis = {
  speaking: false, pending: false, _n: 0,
  getVoices: () => [{ lang: 'zh-TW', name: 'fake' }],
  cancel() { this._n = 0; this.speaking = false; this.pending = false; this._timers?.forEach(clearTimeout); this._timers = []; },
  speak(u) {
    spoken.push(u.text);
    this._n++; this.speaking = true;
    (this._timers ||= []).push(setTimeout(() => {
      this._n = Math.max(0, this._n - 1); this.speaking = this._n > 0;
      u.onend?.();
    }, synthDelay));
  },
};

// api/voice/speech 的 NDJSON 串流（和伺服器格式一樣）
function ndjsonRes(lines) {
  const enc = new TextEncoder();
  let i = 0;
  return {
    ok: true,
    headers: { get: () => 'application/x-ndjson; charset=utf-8' },
    body: { getReader: () => ({ read: async () => i < lines.length ? { value: enc.encode(JSON.stringify(lines[i++]) + '\n'), done: false } : { value: undefined, done: true } }) },
    json: async () => ({}),
  };
}
let speechReply = [{ t: 'delta', text: '重點是兩件事。' }, { t: 'delta', text: '第一是密碼，第二是斷網。' }, { t: 'done', speech: '重點是兩件事。第一是密碼，第二是斷網。' }];

class FakeRec {
  constructor() { this.lang = ''; this._on = false; FakeRec.last = this; }
  start() { if (this._on) { const e = new Error('already started'); e.name = 'InvalidStateError'; throw e; } this._on = true; }
  stop() { this._on = false; this.onend?.(); }
  abort() { this._on = false; this.onend?.(); }
}

const sandbox = { performance,
  // 多國語系：正式頁面由 i18n.js 提供，沙箱裡給一個「原文照回」的版本
  tt: (k, p) => p == null ? k : String(k).replace(/\{(\w+)\}/g, (m, i) => (i in p ? String(p[i]) : m)),
  I18N: { lang: 'zh-Hant', names: { 'zh-Hant': '繁體中文' }, supported: ['zh-Hant'], d: {}, set() {}, apply() {} },
  console, setTimeout, clearTimeout, setInterval, clearInterval, Promise, JSON, Math, Date, Error, URL, TextDecoder, TextEncoder, AbortController, RegExp, performance,
  document, speechSynthesis, SpeechSynthesisUtterance: Utterance, SpeechRecognition: FakeRec,
  navigator: { onLine: true, userAgent: 'Mozilla/5.0 (Linux; Android 13) Chrome/131', serviceWorker: { getRegistration: async () => null, register: async () => null, addEventListener() {}, ready: Promise.resolve({ active: null }) }, wakeLock: { request: async () => null } },
  location: { href: 'http://x/', reload() {} },
  innerWidth: 400, innerHeight: 800,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  ResizeObserver: class { observe() {} },
  EventSource: class { constructor() { this.close = () => {}; } },
  AudioContext: class { constructor() { this.currentTime = 0; this.destination = {}; } createOscillator() { return { frequency: {}, connect: () => ({ connect() {} }), start() {}, stop() {} }; } createGain() { return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect: () => ({ connect() {} }) }; } resume() {} },
  fetch: async (url, opt) => {
    fetched.push({ url, body: opt?.body });
    if (String(url).includes('voice/speech')) return ndjsonRes(speechReply);
    const data = String(url).includes('api/agents')
      ? { agents: [{ id: 'you-claude', name: '助理', provider: 'claude', cwd: '/home/you', status: 'idle' }], user: { email: 'you@example.com' } }
      : { ok: true, version: 'test' };
    return { ok: true, status: 200, json: async () => data, text: async () => JSON.stringify(data), headers: { get: () => 'application/json' } };
  },
  getSelection: () => selection,
};
sandbox.window = sandbox;
sandbox.window.addEventListener = (t, f) => { (listeners['win:' + t] ||= []).push(f); };
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
try { vm.runInContext(script, sandbox, { filename: 'index.html' }); } catch (e) { ok(false, '前端程式載入', e.message); }
ok(typeof sandbox.startTextRead === 'function', '前端程式載入並定義了圈選朗讀');

// ── 假的圈選 ───────────────────────────────────────────────────────────────
function select(text, inLog = true) {
  const node = inLog ? els['#log'] : new El('#composer');
  selection = {
    rangeCount: 1, isCollapsed: false, toString: () => text,
    getRangeAt: () => ({
      commonAncestorContainer: { nodeType: 1, closest: sel => (inLog && sel === '#log' ? els['#log'] : null) },
      getClientRects: () => [{ top: 200, bottom: 230, left: 50, right: 300, width: 250, height: 30 }],
      getBoundingClientRect: () => ({ top: 200, bottom: 230, left: 50, right: 300, width: 250, height: 30 }),
    }),
  };
  sandbox.paintSelSpeak();
}
const btn = els['#selSpeak'];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const ctx = expr => vm.runInContext(expr, sandbox);   // 前端的 const V 只能這樣讀寫

async function run() {
  // 1. 圈選對話區的字 → 浮鈕出現
  select('維運畫面加了網路頁，可以搜尋無線網路並連線。');
  ok(!btn.hidden && btn.textContent.includes('朗讀'), '圈選對話區的字會浮出朗讀鈕', JSON.stringify(btn.textContent));
  ok(btn.style.bottom && btn.style.left === '12px' && !btn.style.top, '朗讀鈕固定在輸入區上方（不貼著選取範圍，免得被手機原生選單蓋住）', JSON.stringify(btn.style));

  // 2. 圈選輸入框等對話區以外的字 → 不出現
  select('這段不在對話區', false);
  ok(btn.hidden, '對話區以外的圈選不浮出按鈕');

  // 3. 圈選太短 → 不出現
  select('好');
  ok(btn.hidden, '只圈一個字不浮出按鈕');

  // 4. 點一下 → 走摘要朗讀（api/voice/speech），念出改寫後的內容
  spoken.length = 0; fetched.length = 0;
  select('維運畫面「網路」頁已經做好，ops.net.wifi.connect 會等到拿到 IP 才算成功，密碼不會寫進 audit.ndjson。');
  btn.fire('pointerdown');
  await sleep(120);
  const used = fetched.find(f => String(f.url).includes('api/voice/speech'));
  ok(!!used, '點朗讀會呼叫摘要端點 api/voice/speech');
  ok(spoken.join('').includes('重點是兩件事'), '念出來的是摘要後的內容', JSON.stringify(spoken));
  ok(JSON.parse(used.body).text.includes('ops.net.wifi.connect'), '原文整段送去改寫');

  // 5. 念完按鈕要收起來
  await sleep(600);
  ok(btn.hidden, '念完朗讀鈕自動收起來');

  // 6. 短而單純的句子不送去改寫，直接念
  spoken.length = 0; fetched.length = 0;
  select('已經推上去了，現在是最新版，你重新載入就看得到。');
  btn.fire('pointerdown');
  await sleep(120);
  ok(!fetched.some(f => String(f.url).includes('voice/speech')), '單純的句子不浪費一次改寫');
  ok(spoken.join('').includes('已經推上去'), '單純的句子直接念原文', JSON.stringify(spoken));
  console.log('— 進到長文分段測試');
  await sleep(600);

  // 7. 長摘要會分段，而且文字模式要自己接著念（不會叫人「說繼續」）
  spoken.length = 0;
  speechReply = [{ t: 'done', speech: '這是一段很長的說明。'.repeat(40) }];
  select('很長的那段內容，含 ops.net.status 這種字所以會送去改寫。');
  btn.fire('pointerdown');
  await sleep(500);
  ok(spoken.length >= 2, '長摘要會分段念', '段數 ' + spoken.length);
  ok(!spoken.join('').includes('請說繼續'), '文字模式不會叫人說「繼續」');
  sandbox.stopTextRead();
  console.log('— 進到停止鈕測試');

  // 8. 停止鈕
  spoken.length = 0;
  speechReply = [{ t: 'delta', text: '前半段' }, { t: 'done', speech: '前半段後半段' }];
  select('要中途停掉的那段文字內容，夠長以免被當成純文字。ops.net.status 回傳 interfaces。');
  btn.fire('pointerdown');
  await sleep(20);
  ok(btn.className.includes('stop'), '朗讀中按鈕變成停止鈕', btn.className + ' / ' + btn.textContent);
  btn.fire('pointerdown');
  ok(!ctx('V.textRead') && !ctx('V.textSpeaking') && btn.hidden, '按停止就收掉');

  console.log('— 進到斷網顯示測試');
  // 9. 斷網顯示
  sandbox.navigator.onLine = false;
  (listeners['win:offline'] || []).forEach(f => f({}));
  ok(els['#conn'].textContent.includes('網路斷線') && els['#conn'].classList.contains('off'), '斷網時標頭顯示紅字「網路斷線」', els['#conn'].textContent);
  ctx('V.on = true'); sandbox.paintVoice();
  ok(!els['#voiceBtn'].className.includes('offline') && els['#input'].placeholder.includes('網路斷線') && els['#input'].classList.contains('voice-error'),
     '斷網時按鈕維持中性，錯誤顯示在輸入框提示字', els['#input'].placeholder);
  sandbox.navigator.onLine = true;
  (listeners['win:online'] || []).forEach(f => f({}));
  ok(!els['#conn'].classList.contains('off'), '回線後標頭的斷線字樣收掉');

  // 10. 辨識錯誤要講出原因（以前被吃掉）
  ctx('V.on = true');
  const rec = sandbox.ensureRec();
  rec.onerror({ error: 'network' });
  ok(els['#input'].placeholder.includes('網路'), 'network 錯誤會顯示原因', els['#input'].placeholder);
  ok(els['#input'].classList.contains('voice-error'), '錯誤訊息標紅');
  rec.onerror({ error: 'audio-capture' });
  ok(els['#input'].placeholder.includes('麥克風'), 'audio-capture 錯誤會顯示原因', els['#input'].placeholder);
  rec.onerror({ error: 'something-new' });
  ok(els['#input'].placeholder.includes('something-new'), '沒見過的錯誤碼也照實顯示', els['#input'].placeholder);

  // 11. 重複按住不會靜默卡死（以前 start() 的 InvalidStateError 被 catch 吃掉＝完全沒反應）
  ctx('V.ptt = false; V.permDenied = false');
  els['#input'].value = '';
  sandbox.pttDown({});
  ok(ctx('V.listening') === true, '按住就開始收音');
  sandbox.pttUp();
  ctx('V.rec._on = true');                 // 模擬上一段辨識還沒收乾淨
  sandbox.pttDown({});
  await sleep(400);
  ok(ctx('V.listening') === true || els['#input'].placeholder.includes('麥克風還沒放開'),
    '重複按住會自動重試，不會靜默沒反應', 'listening=' + ctx('V.listening') + ' 訊息=' + els['#input'].placeholder);
  ok(ctx('V.aborted') === false, '重試後 aborted 旗標要收乾淨（不然下一段辨識結果會被丟掉）');

  // 11b. 圈選訊息區塊（橘框）→ pickbar 的「朗讀」鈕
  console.log('— 進到圈選訊息朗讀測試');
  ctx('V.ptt = false');            // 上一組測試還「按著麥克風」，按著時是故意不出聲的
  spoken.length = 0; fetched.length = 0;
  speechReply = [{ t: 'delta', text: '你問了 Wi-Fi，' }, { t: 'done', speech: '你問了 Wi-Fi，我說已經做好了。' }];
  ctx(`items = [
    { id: 'a', t: 'user', ts: Date.now(), text: '印表機要加 Wi-Fi 設定，ops.net.wifi.connect 做好了嗎' },
    { id: 'b', t: 'text', ts: Date.now(), text: '做好了，ops.net.* 五個操作加上維運畫面的網路頁都在 0a1b2c3。' },
    { id: 'c', t: 'tool', ts: Date.now(), name: 'Bash', summary: 'go test ./...' },
  ]`);
  ctx("picked.clear(); picked.add('a'); picked.add('b')");
  ok(ctx('pickedForSpeech()').includes('我說：') && ctx('pickedForSpeech()').includes('做好了'), '框起來的訊息會整理成要念的文字', ctx('pickedForSpeech()').slice(0, 40));
  ok(!ctx('pickedForSpeech()').includes('Bash'), '沒框起來的那則不會被念到');
  els['#pickSpeak'].onclick?.();
  await sleep(400);
  ok(fetched.some(f => String(f.url).includes('voice/speech')), 'pickbar 的朗讀走同一條摘要管線');
  ok(spoken.join('').includes('你問了'), '念出摘要', JSON.stringify(spoken));
  ok(els['#selSpeak'].hidden === true, '從 pickbar 來的朗讀不另外浮出圈選鈕');
  ctx('stopTextRead()');
  //pickbar 的鈕是圖示：狀態看 title 與 busy 類別，不看文字
  ok(els['#pickSpeak'].title === '朗讀' && !String(els['#pickSpeak'].className || '').includes('busy'),
     '停止後 pickbar 的鈕回到「朗讀」圖示', els['#pickSpeak'].title + ' / ' + els['#pickSpeak'].className);
  ctx("picked.clear()");

  // 11d. 對話時間：跨日有日期線，而且每一個回合結束線都帶月／日和時間。
  console.log('— 進到對話時間戳測試');
  els['#log'].children.length = 0;
  ctx(`items = [
    { id: 'stamp-user', t: 'user', ts: Date.parse('2026-12-22T03:00:00Z'), text: '今天的第一則' },
    { id: 'stamp-turn-1', t: 'turn', ts: Date.parse('2026-12-22T03:05:00Z'), ok: true, durationMs: 65000 },
    { id: 'stamp-next-day', t: 'turn', ts: Date.parse('2026-12-23T00:02:00Z'), ok: true, durationMs: 2000 },
  ]; renderItem(items[0], false); renderItem(items[1], false); renderItem(items[2], false);`);
  const stampNodes = els['#log'].children;
  const dayLines = stampNodes.filter(n => n.className === 'day-divider');
  const turnLines = stampNodes.filter(n => String(n.className).startsWith('turn'));
  ok(dayLines.length === 2 && dayLines[0].textContent.includes('2026年12月22日') && dayLines[1].textContent.includes('2026年12月23日'),
     '日期變更時插入日期分隔線', dayLines.map(n => n.textContent).join(' / '));
  ok(turnLines.length === 2 && turnLines[0].textContent.includes('完成 · 1m 5s · 12/22 11:05') && turnLines[1].textContent.includes('12/23 08:02'),
     '每一條回合分隔線都顯示月／日與裝置時間', turnLines.map(n => n.textContent).join(' / '));

  // 11e. 其他 agent 注入的訊息要和人類自己輸入的泡泡區隔。
  els['#log'].children.length = 0;
  ctx(`items = [
    { id: 'agent-injected', t: 'user', text: '來自其他 agent 的訊息', sourceAgent: 'helper' },
    { id: 'human-entered', t: 'user', text: '人直接在 Walkie 輸入的訊息' },
  ]; renderItem(items[0], false); renderItem(items[1], false);`);
  const agentBubble = els['#log'].children.find(n => n.dataset.id === 'agent-injected');
  const humanBubble = els['#log'].children.find(n => n.dataset.id === 'human-entered');
  ok(agentBubble?.className.includes('msg-agent') && !humanBubble?.className.includes('msg-agent'),
     'agent 注入訊息有灰底識別類別，人類輸入維持原本泡泡', `${agentBubble?.className} / ${humanBubble?.className}`);

  // 11c. 念到一半不可以把停止鈕收掉
  console.log('— 進到「念到一半」測試');
  synthDelay = 1200;                      // 這段要念 1.2 秒
  spoken.length = 0;
  speechReply = [{ t: 'delta', text: '這是摘要的第一句。' }, { t: 'done', speech: '這是摘要的第一句。' }];
  select('念到一半的測試內容，含 ops.net.status 所以會送去改寫。');
  btn.fire('pointerdown');
  await sleep(150);
  ok(spoken.length === 1 && speechSynthesis.speaking, '開始念了');
  ctx('V.speaking = false');              // 模擬守門計時器提早把旗標清掉
  await sleep(400);
  ok(!btn.hidden && btn.className.includes('stop'), '旗標被提早清掉時，停止鈕仍然留著', 'hidden=' + btn.hidden);
  ctx('stopTextRead()');
  ok(speechSynthesis.speaking === false, '按停止真的會停（旗標已清也要 cancel）');
  ok(btn.hidden, '停止後按鈕收起來');
  synthDelay = 1;

  // 12. 對話框一律走網頁形式（不用瀏覽器的 alert／confirm）
  console.log('— 進到對話框測試');
  const dlg = els['#askDlg'];
  ctx("say('送出失敗：連不上伺服器')");   // say／ask 是 const，要從 context 裡叫
  ok(dlg.open === true && els['#askMsg'].textContent.includes('連不上'), 'say 會開網頁對話框', els['#askMsg'].textContent);
  ok(els['#askNo'].hidden === true && els['#askYes'].textContent === '知道了', 'say 只有一顆「知道了」');
  els['#askYes'].onclick();
  ok(dlg.open === false, '按知道了就關掉');

  let got = null;
  ctx("ask('要刪掉嗎？', { yes: '刪除', danger: true })").then(v => { got = v; });
  ok(dlg.open === true && els['#askNo'].hidden === false, 'ask 會多一顆取消');
  ok(els['#askYes'].className.includes('danger'), '危險動作的主鈕標紅');
  els['#askNo'].onclick();
  await sleep(5);
  ok(got === false, '按取消回 false');

  ctx("ask('要重啟嗎？')").then(v => { got = v; });
  els['#askYes'].onclick();
  await sleep(5);
  ok(got === true, '按確定回 true');

  ctx("ask('Esc 會取消嗎？')").then(v => { got = v; });
  dlg.close();                                  // 等於按 Esc／點外面
  await sleep(5);
  ok(got === false, 'Esc／點外面當成取消');

  for (const f of ['public/index.html', 'public/admin.html']) {
    const src = fs.readFileSync(path.join(ROOT, f), 'utf8');
    ok(!/\b(?:alert|confirm)\(/.test(src), f + ' 裡沒有瀏覽器原生 alert／confirm');
  }

  console.log(fails ? `\n${fails} 項不過` : '\n全部通過');
  process.exit(fails ? 1 : 0);
}
run();
