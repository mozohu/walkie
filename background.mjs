// 背景分流：agent 之間的訊息不進「人的對話」，改到背景對話，狀態列在狀態板。
// 這裡放不依賴 server 狀態的部分：每個帳號的開關、排隊檔、從歷史判斷一件背景工作的狀態。
//   data/background.json：{ prefs: { "<email>": { on, since } }, queue: [ … ] }
import fs from 'node:fs';
import path from 'node:path';

export const QUEUE_MAX = 200;

export class BackgroundStore {
  constructor(dataDir, { defaultOn = false, log = () => {} } = {}) {
    this.file = path.join(dataDir, 'background.json');
    this.defaultOn = defaultOn; this.log = log;
    this.prefs = {}; this.queue = [];
    this.doneFrom = 0;            // 這個時間以後才結案的工單，做完先留在清單上（以前的照舊自動收起）
    let raw = null;
    try { raw = fs.readFileSync(this.file, 'utf8'); } catch {}
    if (raw != null) {
      try {
        const d = JSON.parse(raw);
        if (d.prefs && typeof d.prefs === 'object') this.prefs = d.prefs;
        this.doneFrom = Number(d.doneFrom) || 0;
        if (Array.isArray(d.queue)) this.queue = d.queue.filter(q => q && q.itemId && q.agent && q.conversation);
      } catch (e) {
        // 檔案壞了不能當成空的蓋過去：裡面可能有還沒送出的訊息
        const bad = `${this.file}.bad-${Date.now()}`;
        try { fs.renameSync(this.file, bad); } catch {}
        log('background.json 讀不懂，已改名保留', bad, e.message);
      }
    }
    if (!this.doneFrom) { this.doneFrom = Date.now(); this.save(); }
  }
  save() {
    const tmp = `${this.file}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify({ doneFrom: this.doneFrom, prefs: this.prefs, queue: this.queue }, null, 1), { mode: 0o600 });
    fs.renameSync(tmp, this.file);
  }
  on(email) { const p = this.prefs[String(email || '').toLowerCase()]; return p ? p.on === true : this.defaultOn; }
  since(email) { return this.prefs[String(email || '').toLowerCase()]?.since || 0; }
  set(email, on, t = Date.now()) {
    const k = String(email || '').toLowerCase();
    if (this.on(k) === !!on && this.prefs[k]) return;
    this.prefs[k] = { ...this.prefs[k], on: !!on, since: t }; this.save();
  }
  // 自動分派（決策模型路由）：背景分流開著才有意義，另外一個開關，預設關
  routeOn(email) { const k = String(email || '').toLowerCase(); return this.on(k) && this.prefs[k]?.route === true; }
  setRoute(email, route) { const k = String(email || '').toLowerCase(); this.prefs[k] = { on: this.on(k), since: 0, ...this.prefs[k], route: !!route }; this.save(); }
  // 背景看門：背景分流開著才有意義，預設關。lead＝哪個 agent 的主對話負責跟主人說；since＝開啟以後發生的才處理
  tendOn(email) { const k = String(email || '').toLowerCase(); return this.on(k) && this.prefs[k]?.tend?.on === true; }
  tendLead(email) { return this.prefs[String(email || '').toLowerCase()]?.tend?.lead || null; }
  tendSince(email) { return this.prefs[String(email || '').toLowerCase()]?.tend?.since || 0; }
  setTend(email, on, lead, t = Date.now()) {
    const k = String(email || '').toLowerCase(), old = this.prefs[k]?.tend;
    this.prefs[k] = { on: this.on(k), since: 0, ...this.prefs[k], tend: { on: !!on, lead: lead || old?.lead || null, since: on && old?.on ? old.since : t } }; this.save();
  }
  push(entry) { this.queue.push(entry); this.save(); }
  remove(itemId) { this.queue = this.queue.filter(q => q.itemId !== itemId); this.save(); }
  queued(agent, conversation) { return this.queue.filter(q => q.agent === agent && q.conversation === conversation).length; }
}

// 用量滿的原文裡有長網址，不先拿掉的話，寫在最後的恢復時間會被截掉
const errLine = s => line(/usage limit|hit your .{0,20}limit/i.test(s) ? String(s).replace(/\s*\(?https?:\/\/[^\s),]+\)?/g, '') : s, 160);
const line = (s, n) => { const t = String(s || '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n - 1) + '…' : t; };

// 一串對話做到哪：只看最後一輪。run＝new（還沒開始）｜ok｜failed｜interrupted
export function lastRun(items, cid = '') {
  let turn = -1, user = -1, last = '', at = 0;
  for (let i = items.length - 1; i >= 0; i--) {
    const it = items[i];
    if (turn < 0 && it.t === 'turn') turn = i;
    // 自動分派轉走的那則只是留底，不是這一串的工作
    if (user < 0 && it.t === 'user' && !(it.routed && cid && it.routed.to !== cid && it.routed.moved !== cid)) user = i;
    if (!last && it.t === 'text' && String(it.text || '').trim()) last = line(it.text, 240);
    if (turn >= 0 && user >= 0 && last) break;
  }
  if (items.length) at = Number(items[items.length - 1].ts) || 0;
  if (turn < 0 && user < 0) return { run: 'new', last, at };
  // 做到一半程序沒了、而且還有題目沒回：寫出是哪一題，主人才知道少答了什麼
  const lost = () => {
    const q = items.slice(Math.max(user, 0)).findLast(it => it.t === 'question' && (!it.answer || ['程序已結束', '服務重啟，提問已失效'].includes(it.answer.note)));
    return q ? { error: line(`提問已失效：${q.questions?.[0]?.question || q.approval?.tool || ''}`, 160) } : {};
  };
  const of = items[user]?.id;      // 這一輪是哪一則訊息開始的：之後多寫幾筆通知也不會變成另一件
  if (user > turn) return { run: 'interrupted', last, at, of, ...lost() };       // 送出去了卻沒有結束：程序當掉或服務重啟
  const t = items[turn];
  return { ...(t.interrupted ? { byUser: true } : {}), run: t.interrupted ? 'interrupted' : t.ok ? 'ok' : 'failed', last, at, ...(of ? { of } : {}), ...(t.error ? { error: errLine(t.error), ...(t.error === '程序中途結束' ? lost() : {}) } : {}) };
}

// 狀態板上的狀態：
//   decision 要主人決定或回答｜running 進行中｜queued 排隊中｜failed 失敗或中斷｜peer 等別的 agent｜done 這件做完了｜idle 等下一步｜closed 已結案
// 執行中只看程序現在的狀態（status），不看歷史：程序收掉了就不會是 running。
// 工單對話一輪做完不等於工單做完，所以是 idle；工單庫說完成時由畫面改標 done。
export function workState({ status, run, queued = 0, kind, closedAt, peer = false }) {
  if (status === 'waiting') return 'decision';
  if (status === 'working' || status === 'starting') return 'running';
  if (queued) return 'queued';
  if (closedAt) return 'closed';
  if (run === 'failed' || run === 'interrupted') return 'failed';
  if (peer) return 'peer';
  if (run === 'ok') return kind === 'background' ? 'done' : 'idle';
  return 'idle';
}

export const oneLine = line;
