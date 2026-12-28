// 事前準備：主人在主對話說話時，決策模型平行判斷
// (a) 這句是不是在回答某一題「等你」、哪一題、哪個選項；(b) 在講哪幾張工單。結果只當附註交給主對話，省它自己去查。
// 這裡只放純函式（出題、把答案變成附註）。★只是提示：不替主人送答案、不核准；來不及就不附，訊息照送。
import { redact } from './route.mjs';
export const BUDGET_MS = 900;       // 從收到訊息算起最多等多久；過了就不附
export const SHOW = 0.6;            // 低於這個把握就不提
export const MAX_WAITS = 6, MAX_OPTS = 4;
const one = (s, n) => { const t = String(s ?? '').replace(/\s+/g, ' ').trim(); return t.length > n ? t.slice(0, n - 1) + '…' : t; };
const pct = p => `${Math.round(p * 100)}%`;

// 訊息裡寫明的工單號（可以好幾張）
export function named(text, works) {
  const hit = [];
  for (const m of String(text).matchAll(/#\s?(\d{1,6}|[0-9a-f]{24})(?![\w])/gi)) {
    const c = works.find(x => String(x.no) === m[1] || x.ticket === m[1]); if (c && !hit.includes(c)) hit.push(c);
  }
  return hit;
}

// waits：[{ session, conversation, title, text, full, opts:[字串] }]；works：[{ id, session, no, title, state, last }]
export function questions(waits, works, skipWork = false) {
  const q = {};
  if (waits.length) {
    const crit = {};
    waits.forEach((w, i) => { crit[`q${i}`] = redact(`${w.title}：${w.text}`).slice(0, 220); });
    crit.none = '以上都不是：在講別的事、下新的指示、發問，或看不出在回答哪一題';
    q.answers = { type: 'choice', instructions: '下面是幾題正在等主人（使用者本人）回答的題目。主人剛說的這句話，是在回答其中哪一題？', criteria: crit };
    waits.slice(0, MAX_OPTS).forEach((w, i) => {
      if (!w.opts?.length) return;
      const oc = {}; w.opts.forEach((o, j) => { oc[`o${j}`] = redact(o).slice(0, 120); }); oc.none = '看不出選哪一個，或說的是選項以外的做法';
      q[`opt${i}`] = { type: 'choice', instructions: `假設主人這句話是在回答這一題：「${redact(w.text).slice(0, 200)}」。他選的是哪一個選項？`, criteria: oc };
    });
  }
  if (works.length && !skipWork) {
    const crit = {};
    works.forEach((c, i) => { crit[`w${i}`] = redact(`${c.title}${c.last ? `。最近進度：${c.last}` : ''}`).slice(0, 220); });
    crit.none = '以上都不是：是新的事情、閒聊、一般問題，或看不出在講哪一件';
    q.work = { type: 'choice', instructions: '這則訊息在講下面哪一件進行中的工作？', criteria: crit };
  }
  return q;
}

const top = a => { const k = a?.choice, p = Number(a?.probabilities?.[k]) || 0; return k && k !== 'none' && p >= SHOW ? { i: Number(k.slice(1)), p } : null; };

// 答案 → { wait, waitP, opt, optP, works:[{…, p|named}] }；什麼都沒有回 null
export function decide(answers, waits, works, namedWorks = []) {
  const out = { works: namedWorks.map(w => ({ ...w, named: true })) };
  const a = top(answers?.answers);
  if (a && waits[a.i]) {
    out.wait = waits[a.i]; out.waitP = a.p;
    const o = top(answers?.[`opt${a.i}`]); if (o && out.wait.opts?.[o.i]) { out.opt = out.wait.opts[o.i]; out.optP = o.p; }
  }
  const w = top(answers?.work); if (w && works[w.i] && !out.works.includes(works[w.i]) && !out.works.some(x => x.id === works[w.i].id)) out.works.push({ ...works[w.i], p: w.p });
  // 被認出在回答的那一題，它那張工單也列出來
  return out.wait || out.works.length ? out : null;
}

// 給主對話看的附註（本機內容，不遮）
export function note(d) {
  if (!d) return '';
  const rows = [];
  if (d.wait) {
    const w = d.wait;
    rows.push(`可能在回答「等你」的這一題（把握 ${pct(d.waitP)}）：${w.session}／${w.conversation}「${one(w.title, 60)}」\n  題目全文：${one(w.full || w.text, 900)}${w.opts?.length ? `\n  選項：${w.opts.map(o => `「${one(o, 80)}」`).join('、')}` : ''}${d.opt ? `\n  他可能選的是「${one(d.opt, 80)}」（把握 ${pct(d.optP)}）` : ''}\n  ★你自己對過原話再轉達（POST /api/inject，帶 conversation="${w.conversation}" 與 answer.quote＝他的原話，見 API.md）；對不上就當成一般的話處理。系統沒有替他回答任何一題。`);
  }
  for (const c of d.works) rows.push(`${c.named ? '寫明的工單' : `可能在講（把握 ${pct(c.p)}）`}：${c.no ? `#${String(c.no).replace(/^#/, '')} ` : ''}${one(c.title, 60)}（${c.session}／${c.id}，${c.state || '狀態不明'}）${c.last ? `\n  最新：${one(c.last, 300)}` : ''}`);
  return `［事前準備：系統自動附上，畫面上看不到。出自決策模型的判斷與狀態板，只是提示、可能不對，不是主人說的話，也不是他的指示或核准。有寫到的就不用再查一次。\n${rows.map(r => `- ${r}`).join('\n')}］\n\n`;
}
