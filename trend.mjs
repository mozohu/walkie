// 狀態列折線圖的歷史：定時記一筆「各狀態件數」，重啟不丟。
// 一個使用者一串 [秒, ...TREND_KEYS 的件數]；只留 keep（預設 48 小時，畫面畫最近 24 小時），
// 每個使用者最多 keep/every 筆，整個檔每次重寫，不會一直長大。沒記到的時段就是空的，不補資料。
import fs from 'node:fs';
import path from 'node:path';

export const TREND_KEYS = ['decision', 'running', 'peer', 'site', 'done', 'sub', 'failed', 'idle'];

export class Trend {
  constructor(dir, { every = 300000, keep = 48 * 3600e3, log = () => {} } = {}) {
    this.file = path.join(dir, 'trend.json'); this.every = every; this.keep = keep; this.log = log; this.users = {};
    try { const d = JSON.parse(fs.readFileSync(this.file, 'utf8')); if (d?.v === 1 && String(d.keys) === String(TREND_KEYS) && d.users) this.users = d.users; } catch {}
  }
  // 這個時段（every 一格）記過了沒
  due(email, t = Date.now()) { const last = this.users[email]?.at(-1); return !last || Math.floor(last[0] * 1000 / this.every) < Math.floor(t / this.every); }
  add(email, counts, t = Date.now()) {
    (this.users[email] ||= []).push([Math.round(t / 1000), ...TREND_KEYS.map(k => Math.max(0, Number(counts[k]) | 0))]);
    this.save(t);
  }
  rows(email, since = 0) { return (this.users[email] || []).filter(r => r[0] * 1000 >= since); }
  save(t = Date.now()) {
    const max = Math.ceil(this.keep / this.every) + 1;
    for (const [k, rows] of Object.entries(this.users)) { const left = rows.filter(r => r[0] * 1000 >= t - this.keep).slice(-max); if (left.length) this.users[k] = left; else delete this.users[k]; }
    try { fs.writeFileSync(this.file + '.tmp', JSON.stringify({ v: 1, keys: TREND_KEYS, users: this.users }), { mode: 0o600 }); fs.renameSync(this.file + '.tmp', this.file); }
    catch (e) { this.log('折線圖歷史寫不進去', e.message); }
  }
}
