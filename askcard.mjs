// 「等你」清單的卡片：agent 要主人決定一件事時填的固定欄位。畫面收合只有一行（標題＋按鈕），展開只有「建議」「後果」各一行，
// 所以字數在這裡就要擋下來，太長的退回去重寫，不在畫面上截斷。
// 這裡只放格式與判斷；誰能送、誰能按由 server.mjs 判斷。
import { createHash } from 'node:crypto';

const one = s => String(s ?? '').replace(/\s+/g, ' ').trim();
// 字數：中文一個字算 1，英數半形算 0.5
export const width = s => [...String(s)].reduce((n, ch) => n + (ch.codePointAt(0) < 0x2000 ? 0.5 : 1), 0);
export const RISKS = ['none', 'delete', 'secret', 'money', 'release', 'access'], URGENT = ['deadline', 'service', 'money'];
// 寫 none 也不全信：內容看起來會刪資料、動帳密、動錢、發版的，一樣要按兩次
const SENSITIVE = /刪|清掉|清除|清空|移除|覆蓋|還原|退回舊|帳密|密碼|金鑰|憑證|權杖|權限|授權|付款|退款|扣款|收款|匯款|轉帳|花錢|購買|訂閱|金流|發票|發版|發佈|發布|上線|部署|對外|公開|重啟|\brm\b|delete|remove|drop|token|secret|password|credential|deploy|release|publish|refund|payment/i;
export const sensitive = (...s) => SENSITIVE.test(s.join(' ').normalize('NFKC'));
const BANNED = [[/\bc-[0-9a-f]{8}\b/, '對話編號'], [/\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b/, '提交編號'], [/(^|\s)~?\/[\w.-]+/, '路徑'], [/https?:/, '網址'], [/等主人|等待主人|停下來了|已停放/, '系統用語']];
function field(d, k, name, max, { min = 2, optional = false } = {}) {
  const s = one(d[k]);
  if (!s && optional) return '';
  if (width(s) < min) throw new Error(`card.${k}（${name}）要寫`);
  if (width(s) > max) throw new Error(`card.${k}（${name}）最多 ${max} 個字，現在 ${Math.ceil(width(s))} 個：${s}`);
  for (const [re, what] of BANNED) if (re.test(s)) throw new Error(`card.${k}（${name}）不要寫${what}，主人看不懂`);
  return s;
}
export const FORMAT = 'card＝{"title":"要他做什麼，10 字內","effect":"不做會怎樣，18 字內","advice":"你的建議，18 字內；真的沒有就寫 none","risk":"none｜delete 刪資料｜secret 帳密｜money 金流｜release 發版或重啟｜access 權限","scope":"同意的範圍，14 字內；risk 不是 none 就要寫","options":["兩個到四個選項，各 6 字內；只是同意或不同意就不用給"],"urgent":"選填：deadline 有期限｜service 服務受影響｜money 金流受影響","link":"選填：要他去別的地方按時的 https 網址"}';
// hosts＝連結可以去的主機；why＝停放時寫的完整說明（一起判斷是不是敏感的事）
export function normalize(d, { hosts = [], why = '' } = {}) {
  if (!d || typeof d !== 'object' || Array.isArray(d)) throw new Error('card 要是物件');
  const c = { title: field(d, 'title', '要他做什麼', 10), effect: field(d, 'effect', '不做會怎樣', 18), advice: field(d, 'advice', '建議', 18) };
  if (/^(none|無|沒有)$/i.test(c.advice)) c.advice = '';
  const risk = one(d.risk); if (!RISKS.includes(risk)) throw new Error(`card.risk 要寫 ${RISKS.join('、')} 其中一個`);
  c.risk = risk;
  if (d.urgent) { if (!URGENT.includes(d.urgent)) throw new Error(`card.urgent 只能是 ${URGENT.join('、')}；其他的不算急`); c.urgent = d.urgent; }
  if (d.link) {
    let u; try { u = new URL(String(d.link)); } catch { throw new Error('card.link 不是網址'); }
    if (u.protocol !== 'https:' || u.username || u.password || !hosts.includes(u.hostname)) throw new Error('card.link 只能是這台設定允許的 https 網址');
    c.link = u.href;
  }
  if (d.options?.length) {
    if (c.link) throw new Error('有 card.link 就不要給 card.options：他是去那邊選');
    const o = [].concat(d.options).map(one);
    if (o.length < 2 || o.length > 4) throw new Error('card.options 要兩個到四個');
    if (new Set(o).size !== o.length) throw new Error('card.options 有重複');
    for (const x of o) if (!x || width(x) > 6) throw new Error(`card.options 每個最多 6 個字：${x}`);
    c.options = o;
  }
  const scope = field(d, 'scope', '同意的範圍', 14, { optional: true });
  if (scope) c.scope = scope;
  if (!scope && twice(c, why)) throw new Error('這件看起來會刪資料、動帳密、動錢、發版或改權限：card.scope（同意的範圍）要寫，他按第一次時會先看到');
  return c;
}
export const twice = (c, why = '') => c.risk !== 'none' || sensitive(c.title, c.scope || '', c.advice, ...(c.options || []), why);
// 背景工作在清單上的短名：不合格回空字串
export const shortName = s => { const n = typeof s === 'string' ? one(s) : ''; return n && width(n) >= 2 && width(n) <= 10 && !BANNED.some(([re]) => re.test(n)) && !/^#?\d+$/.test(n) ? n : ''; };
// 工單編號後面的 10 字內簡述。和網頁的 shorten() 同一套，兩邊一起改
export function brief(text, max = 10) {
  let s = String(text || '').replace(/^\s*[^\s（(：:]{0,6}#\w+\s+/, '').replace(/^驗收[：:]\s*/, '').replace(/^[\w.-]{1,24}\s*[｜|]\s*/, '').replace(/^[[【［][^\]】］]*[\]】］]\s*/, '').replace(/^\d+[).、]\s*/, '').trim();
  const pre = s.match(/^([^：:]{1,14})[：:]\s*(.{3,})$/s); if (pre && (width(pre[1]) < 6 || /^補做/.test(pre[1]))) s = pre[2].replace(/^\d+[).、]\s*/, '').trim();
  const head = s.split(/[：:，,。；;（(、｜|→\n]/)[0].trim(); if (width(head) >= 3) s = head;
  if (width(s) <= max) return s;
  let o = '', n = 0; for (const ch of s) { n += width(ch); if (n > max) break; o += ch; }
  const cut = /[A-Za-z0-9]$/.test(o) && /^[A-Za-z0-9]/.test(s.slice(o.length)) ? o.replace(/\s*[A-Za-z0-9_.-]+$/, '') : o; return (width(cut) >= 3 ? cut : o).trim();
}
// 主人在畫面上看到的那一份；內容改過就對不上，要重新看過再按
export const hashOf = a => createHash('sha256').update(JSON.stringify([a.at, a.why, a.card])).digest('hex').slice(0, 16);
// 提問卡片能不能直接在清單上選：單題單選、不是敏感的事。選項長短不限，清單上會換行
export function quickPick(qs) {
  if (qs?.length !== 1 || qs[0].multiSelect) return null;
  const q = qs[0], o = (q.options || []).map(x => ({ label: String(x.label || ''), text: one(String(x.label || '').replace(/[（(](recommended|建議|推薦)[）)]/ig, '')) }));
  if (o.length < 2 || o.length > 4 || o.some(x => !x.text)) return null;
  return sensitive(q.question, q.header || '', ...(q.options || []).map(x => `${x.label} ${x.description || ''}`)) ? null : { id: q.id, options: o };
}
// 不能直接選的（敏感、好幾題、多選）也要看得到有哪些選項；好幾題只列第一題的
export const quickOpts = qs => { const o = (qs?.[0]?.options || []).map(x => one(String(x.label || '')).slice(0, 60)).filter(Boolean).slice(0, 6); return o.length ? o : null; };
export const quickTitle = qs => { const h = one(qs?.[0]?.header); return h && width(h) <= 10 ? h : ''; };
