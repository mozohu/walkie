// 推播分級（PUSH_TIERS=1 才啟用，只對開了背景分流的帳號）：只推「要主人決定」和「失敗」，其他只進通知清單。
// 不在事情發生的當下推，而是定時看「現在還開著的」：開著超過一會兒、沒推過的才推。
// 所以馬上就解決的不吵；安靜時段什麼都不推，時段過了把還沒解決的合併成一則，半夜已經解決的自然不會出現。
// 資料：data/push-told.json { "<email>": { told: { "<鍵>": 推過的時間 }, held: [安靜時段收到、等早上一起推的外部通知] } }
import fs from 'node:fs';
import { createHash } from 'node:crypto';
import path from 'node:path';

export function parseQuiet(s) {
  const m = /^(\d{1,2})-(\d{1,2})$/.exec(String(s || '').trim()); if (!m) return null;
  const [a, b] = [+m[1], +m[2]]; return a > 23 || b > 23 || a === b ? null : [a, b];
}
export const inQuiet = (hour, q) => Boolean(q) && (q[0] < q[1] ? hour >= q[0] && hour < q[1] : hour >= q[0] || hour < q[1]);

const KEEP = 14 * 86400000, SAME = 6 * 3600000;      // SAME：同一串、同一個錯誤（x.same），這段時間內只推一次
// 同一件事 30 分鐘內只響一次。寧可多響、不可吃掉新題目：
// 全文一樣才算同一件，只忽略空白與換行。不比相似度、不只比問句：「測完了，要發嗎？」和「測壞了，要發嗎？」只差一個字，卻是兩件事。
// 要拿截短之前的全文來算（sumOf），不要拿清單上顯示的那一段：差別可能在被截掉的地方。
export const AGAIN = 30 * 60000;
export const sumOf = (...parts) => createHash('sha256').update(JSON.stringify(parts.map(x => (typeof x === 'string' ? x : JSON.stringify(x ?? '')).replace(/\s+/g, ' ').trim()))).digest('hex').slice(0, 24);
export const sameAsk = (was, text) => Boolean(String(was || '').trim()) && sumOf(String(was)) === sumOf(String(text || ''));
export class Tiers {
  constructor(dir, { delay = 20000, quiet = null, hour = () => new Date().getHours() } = {}) {
    this.file = path.join(dir, 'push-told.json'); this.delay = delay; this.quietHours = quiet; this.hour = hour; this.seen = new Map();
    try { this.data = JSON.parse(fs.readFileSync(this.file, 'utf8')); } catch { this.data = {}; }
  }
  save() { fs.writeFileSync(this.file + '.tmp', JSON.stringify(this.data), { mode: 0o600 }); fs.renameSync(this.file + '.tmp', this.file); }
  quiet() { return inQuiet(this.hour(), this.quietHours); }
  hold(email, note) { const u = this.data[email] ||= { told: {}, held: [] }; u.held = [...u.held, { key: 'x:' + note.id, kind: note.level, url: note.url, title: note.title, text: note.body.slice(0, 160) }].slice(-20); this.save(); }
  // 主人在這一串說話或答題了：之前響過的不算數，agent 再問同一句也要響（可能是沒聽懂、沒收到）
  heard(email, conv) { const u = this.data[email]; if (u?.rang?.[conv]) { delete u.rang[conv]; this.save(); } }
  // open：[{ key, kind: 'ask'｜'fail', title, text, sum, url, viewing }]，sum＝題目全文的 sumOf（沒給就用 text 算）。回要推的那幾件（空的＝不用推）；回傳的就算推過了；帶 again 的＝同一件事剛響過，只更新清單、不響
  due(email, open, now = Date.now()) {
    if (!this.data[email]) { this.data[email] = { told: Object.fromEntries(open.map(x => [x.key, now])), held: [] }; this.save(); return []; }      // 剛啟用：本來就在的不補推
    const u = this.data[email], keys = new Set(open.map(x => email + x.key));
    for (const k of this.seen.keys()) if (k.startsWith(email) && !keys.has(k)) this.seen.delete(k);      // 解決了
    const fresh = open.filter(x => !u.told[x.key] && !(x.same && now - (u.told[x.same] ?? -Infinity) < SAME));
    for (const x of fresh) if (!this.seen.has(email + x.key)) this.seen.set(email + x.key, now);
    if (this.quiet()) return [];
    const out = fresh.filter(x => !x.viewing && now - this.seen.get(email + x.key) >= this.delay), held = u.held;
    if (!out.length && (!held.length || fresh.some(x => !x.viewing))) return [];      // 還有剛出現、沒開滿時間的：留著的等它一起，不分兩則
    // 提問卡片（q:）每張都響：agent 停下來等著。用文字問的（a:）才比對
    const rang = u.rang = Object.fromEntries(Object.entries(u.rang || {}).map(([k, l]) => [k, l.filter(r => now - r.at < AGAIN)]).filter(([, l]) => l.length));
    const sum = x => x.sum || sumOf(String(x.text || ''));
    const send = out.map(x => x.key.startsWith('a:') && x.conv && rang[x.conv]?.some(r => r.sum === sum(x)) ? { ...x, again: true } : x);
    for (const x of send) if (x.kind === 'ask' && x.conv && !x.again) (rang[x.conv] ||= []).push({ at: now, sum: sum(x) });
    for (const x of out) { u.told[x.key] = now; if (x.same) u.told[x.same] = now; }
    for (const [k, t] of Object.entries(u.told)) if (now - t > KEEP) delete u.told[k];
    u.held = []; this.save();
    return [...send, ...held].sort((a, b) => (a.kind === 'fail') - (b.kind === 'fail'));
  }
}
