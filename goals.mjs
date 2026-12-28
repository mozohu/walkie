// 長期目標：一張工單一份，寫明目標、完成條件、可以自己做的、一定要先問的、上限。
// agent 只能提草稿和回報進度；要主人登入後在畫面上按「核准」才生效。內容改一個字，雜湊就對不上，要重新核准。
// 這裡只放資料與規則；誰能呼叫哪一個由 server.mjs 判斷。資料：data/goals.json、data/goals.jsonl（紀錄）
import fs from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { width } from './askcard.mjs';

const DAY = 86400000, one = (s, n) => String(s ?? '').replace(/\s+/g, ' ').trim().slice(0, n);
const num = (v, d, lo, hi) => { const n = Math.round(Number(v ?? d)); return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : d; };
const lines = (v, max, min, what) => {
  const out = (Array.isArray(v) ? v : []).map(x => one(x, 300)).filter(Boolean);
  if (out.length < min) throw new Error(`${what}至少要寫 ${min} 條`);
  if (out.length > max) throw new Error(`${what}最多 ${max} 條`);
  return out;
};
// lim＝系統的上限：草稿可以寫得更小，不能更大
export function normalize(d, lim) {
  const goal = one(d?.goal, 300); if (goal.length < 6) throw new Error('要寫明目標');
  const l = d.limits || {}, title = one(d.title, 60), scope = one(d.scope, 60);
  // 清單上只看得到這兩句，所以太長要退回（lim.card＝這台要求一定要寫）
  if (title ? width(title) > 10 : lim.card) throw new Error('要寫 title：清單上的標題，10 個字內');
  if (scope ? width(scope) > 14 : lim.card) throw new Error('要寫 scope：核准的範圍一句話，14 個字內');
  return { ...(title ? { title } : {}), ...(scope ? { scope } : {}), goal, done: lines(d.done, 12, 1, '完成條件'), may: lines(d.may, 12, 1, '可以自己做的'), ask: lines(d.ask, 12, 1, '要先問的'),
    limits: { run: num(l.run, lim.run, 1, lim.run), day: num(l.day, lim.day, 1, lim.day), usage: num(l.usage, lim.five, 10, lim.five), days: num(l.days, 3, 1, 14) } };
}
export const hashOf = x => createHash('sha256').update(JSON.stringify([x.goal, x.done, x.may, x.ask, x.limits.run, x.limits.day, x.limits.usage, x.limits.days, ...(x.title || x.scope ? [x.title || '', x.scope || ''] : [])])).digest('hex').slice(0, 16);

export class Goals {
  constructor(dir, { log = () => {} } = {}) {
    this.file = path.join(dir, 'goals.json'); this.logFile = path.join(dir, 'goals.jsonl'); this.warn = log; this.data = {};
    let raw = null; try { raw = fs.readFileSync(this.file, 'utf8'); } catch {}
    if (raw != null) try { this.data = JSON.parse(raw) || {}; } catch (e) { const bad = `${this.file}.bad-${Date.now()}`; try { fs.renameSync(this.file, bad); } catch {} log('goals.json 讀不懂，已改名保留', bad, e.message); }
  }
  save(rec) {
    fs.writeFileSync(this.file + '.tmp', JSON.stringify(this.data, null, 1), { mode: 0o600 }); fs.renameSync(this.file + '.tmp', this.file);
    try { fs.appendFileSync(this.logFile, JSON.stringify({ at: Date.now(), ...rec }) + '\n', { mode: 0o600 }); } catch (e) { this.warn('目標紀錄寫不進去', e.message); }
  }
  // 綁負責的那一串：別串、別的 agent 不能改也不能回報
  of(agent, conversation) { return Object.values(this.data).find(g => g.agent === agent && g.conversation === conversation) || null; }
  propose(ticket, agent, conversation, body, lim, at = Date.now()) {
    const d = normalize(body, lim), hash = hashOf(d), old = this.data[ticket];
    if (old && (old.agent !== agent || old.conversation !== conversation) && !old.stopped) throw new Error('這張工單的目標由另一串負責');
    if (old?.approved?.hash === hash && !old.stopped && hashOf(old.approved) === hash && at < old.approved.until) throw new Error('和已核准的內容一樣，不用再提');
    this.data[ticket] = { ...(old && !old.stopped ? old : {}), ticket, agent, conversation, draft: { ...d, hash, at } };
    this.save({ do: 'draft', ticket, agent, conversation, hash }); return this.data[ticket];
  }
  // hash＝主人在畫面上看到的那一份。期間又被改過就不算，要重看
  approve(ticket, hash, email, at = Date.now()) {
    const g = this.data[ticket]; if (!g?.draft) throw new Error('沒有等核准的目標');
    if (g.draft.hash !== hash || hashOf(g.draft) !== hash) throw new Error('內容剛剛改過，請重新看過再按');
    const same = !g.stopped && g.approved?.hash === hash;      // 到期後原樣延長：已經達到的條件留著
    g.approved = { ...g.draft, at, by: email, until: at + g.draft.limits.days * DAY }; if (!same) g.status = {}; delete g.draft; delete g.stopped;
    this.save({ do: 'approve', ticket, hash, by: email }); return g;
  }
  reject(ticket, email, at = Date.now()) {
    const g = this.data[ticket]; if (!g?.draft) throw new Error('沒有等核准的目標');
    delete g.draft; if (!g.approved) g.stopped = { at, by: email, why: '沒有核准' }; this.save({ do: 'reject', ticket, by: email }); return g;
  }
  stop(ticket, email, at = Date.now()) {
    const g = this.data[ticket]; if (!g?.approved || g.stopped) throw new Error('沒有進行中的目標');
    g.stopped = { at, by: email, why: '主人停止' }; delete g.draft; this.save({ do: 'stop', ticket, by: email }); return g;
  }
  report(agent, conversation, n, ok, proof, at = Date.now()) {
    const g = this.of(agent, conversation), i = Number(n);
    if (!g?.approved || g.stopped) throw new Error('這一串沒有核准過、進行中的目標');
    if (!Number.isInteger(i) || i < 1 || i > g.approved.done.length) throw new Error(`條件編號是 1～${g.approved.done.length}`);
    proof = one(proof, 400); if (ok && proof.length < 6) throw new Error('要附證據（指令和結果，或看得到的地方）');
    if (ok) (g.status ||= {})[i] = { at, proof }; else delete g.status?.[i];
    this.save({ do: 'report', ticket: g.ticket, n: i, ok: Boolean(ok), proof }); return g;
  }
  // 現在該怎麼辦：null 沒有目標｜draft 等主人核准｜on 推進中｜late 過期｜stopped 主人停了｜bad 內容和核准時不同
  state(g, at = Date.now()) {
    if (!g) return null;
    if (g.stopped) return 'stopped';
    if (g.draft) return 'draft';
    if (!g.approved) return null;
    if (hashOf(g.approved) !== g.approved.hash) return 'bad';
    return at >= g.approved.until ? 'late' : 'on';
  }
  view(g) {
    const st = this.state(g); if (!st) return null;
    const { hash, goal, title, scope, done, may, ask, limits, until } = g.draft || g.approved || {};
    if (!goal) return null;
    return { state: st, hash, goal, ...(title ? { title } : {}), ...(scope ? { scope } : {}), done, may, ask, limits, ...(g.approved && !g.draft ? { until, ok: done.map((_, i) => g.status?.[i + 1]?.proof || '') } : {}), ...(g.draft && g.approved ? { again: true } : {}) };
  }
}
export const goalText = g => {
  const a = g.approved;
  return `主人核准過的目標（只有他能改；以下是核准的原文，和上面的範圍不同時以比較嚴的為準）：
目標：${a.goal}
完成條件：
${a.done.map((x, i) => `${i + 1}. ${g.status?.[i + 1] ? '［已達到］' : '［還沒］'}${x}`).join('\n')}
可以自己做：${a.may.join('；')}
一定要先問：${a.ask.join('；')}
每達到一條就回報（inject 的 goal.report：條件編號＋證據）。${a.done.every((_, i) => g.status?.[i + 1]) ? '每一條都回報達到了：現在照規則送獨立驗收，通過才算完成。' : ''}`;
};
