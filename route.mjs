// 決策模型路由：一則訊息該去哪裡。這裡只放純函式（去憑證、出題、把答案變成去向），不碰伺服器狀態。
// 分工：來源與權限由程式先判；模型只回答語意問題（在講哪一件、要不要主人決定、是不是純通知）；
// 逾時、出錯、信心不足一律走預設路徑（人→主對話，agent→該來源的背景對話），訊息不會因為模型而遺失。
export const MAX_CHARS = 1500;      // 送給模型的上限
export const MAX_CANDIDATES = 12;
// 門檻用真實訊息校準：在講哪件工作，信心 0.9 以上才夠準；0.7 誤判明顯變多。
// 要不要主人決定，單看模型會誤報，所以同時要有「要／請／等…決定、核准、同意」的字樣。
// 「純通知就不叫醒 agent」試過不採用：驗收通過這類通知其實要接著做下一步，不叫醒會停在那裡。
export const TH = { work: 0.9, human: 0.95, owner: 0.6 };
const ASKS = /(要|請|等|需要?|待).{0,8}(決定|核准|同意|裁示|點頭|拍板)|\b(?:need|await|request)\w*\b.{0,24}\b(?:decision|approval)/i;

// 送到外面之前先去掉憑證與聯絡資料。寧可多蓋，不可漏蓋：蓋掉的只影響判斷，不影響真正送給 agent 的內容
const WORD = String.raw`(?:(?:api|access|private|secret|client|encryption|signing)[\s_-]?key|pass[\s_-]?(?:word|wd|phrase|code)|pass|pwd|secret|credentials?|token|authorization|cookie|(?<![a-z])pin|密碼|密鑰|金鑰|權杖|驗證碼|授權碼|通行碼|口令|帳密)s?`;
const SECRETS = [
  [/[!-~]{300,}/g, '〔長字串〕'],       // 放第一條：後面的樣式遇到很長的連續字串會變得很慢
  [/-----BEGIN [^-]+-----[\s\S]*?(?:-----END [^-]+-----|$)/g, '〔金鑰〕'],
  [/\beyJ[\w-]{8,}\.[\w-]+(?:\.[\w-]*)?/g, '〔權杖〕'],
  [/\b(Bearer|Basic)\s+[\w.~+/=-]{8,}/gi, '$1 〔權杖〕'],
  // 指令寫法：-u 帳:密、mysql -p密碼、sshpass -p 密碼、redis-cli -a 密碼
  [/((?:^|\s)(?:-u|--user|--proxy-user|-U)[\s=]*["']?[^\s:"']+:)[^\s"']+/g, '$1〔略〕'],
  [/((?:^|\s)-p)(?=["']?[^\s"'-])["']?[^\s"']{3,}/g, '$1〔略〕'],
  [/(\b(?:sshpass|redis-cli|mysql\w*|mariadb\w*|mongo\w*|psql|smbclient|ldap\w*|expect)\b[^\n|;]{0,120}?\s-(?:p|a|w|P)\s+["']?)[^\s"']{3,}/g, '$1〔略〕'],
  [/([a-z][a-z0-9+.-]*:\/\/)[^\s/@:]+:[^\s/@]+@/gi, '$1〔帳密〕@'],
  // 關鍵字後面接的值：不管中間是空白、換行、引號、冒號、表格線還是「是／改成」都蓋；
  // 連續幾個英數詞整段蓋（secret key …、password for admin is …、好幾個字的通關語）
  [new RegExp(String.raw`(${WORD}(?:[\s"'\x60*_|<>（(\[「『:=：＝→-]|是|為|改成|改為|設成|設為|換成|用|\bis\b|\bwas\b)+)(?:[!-~][^\s"'\x60|<>，。；;、）)」』\]〔〕]*[ \t]+){0,4}[!-~][^\s"'\x60|<>，。；;、）)」』\]〔〕]{2,}`, 'gi'), '$1〔略〕'],
  // 中間還隔了幾個字（password for admin is …）：後面第一個英數混雜的字串也蓋
  [new RegExp(String.raw`(${WORD}[^\n〔]{0,30}?)(?<![\w-])(?=[!-~]*\d)(?=[!-~]*[A-Za-z])[\w!@#$%^&*+=./~-]{6,}`, 'gi'), '$1〔略〕'],
  [/((?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|authorization|cookie|pin|密碼|金鑰|權杖|驗證碼|授權碼)["'\s]*(?:[:=：]|是|為)\s*["']?)[^\s"',，。；;）)]{3,}/gi, '$1〔略〕'],
  [/\b(?:sk|pk|rk|ghp|gho|ghs|glpat|xox[abpr]|mk|agt|AKIA|AIza)[-_]?[\w-]{12,}/g, '〔金鑰〕'],
  [/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, '〔信箱〕'],
  [/(?<![\w.])(?:\+?886[-\s]?|0)9\d{2}[-\s]?\d{3}[-\s]?\d{3}(?!\d)/g, '〔電話〕'],
  [/(?<!\d)\d{12,19}(?!\d)/g, '〔長號碼〕'],
  [/\b[A-Za-z0-9]{24,}\b/g, '〔長字串〕'],
  [/\b(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-Za-z0-9]{16,}\b/g, '〔長字串〕'],     // 沒寫關鍵字也蓋：英數混雜 16 字以上多半是金鑰
  [/\b(?=[\w+/=-]*\d)(?=[\w+/=-]*[A-Za-z])[\w+/=-]{28,}/g, '〔長字串〕'],
];
// 一個字一個字隔開寫的關鍵字（t o k e n、密 碼）先接回來；沒有關鍵字的照原樣
const SPACED = /(?<![A-Za-z0-9])(?:[A-Za-z0-9][ \t._*|/-]{1,3}){3,}[A-Za-z0-9](?![A-Za-z0-9])/g, KEYWORD = new RegExp(WORD, 'gi');
const ZH_SPACED = /密[ \t]*碼|密[ \t]*鑰|金[ \t]*鑰|權[ \t]*杖|驗[ \t]*證[ \t]*碼|授[ \t]*權[ \t]*碼|通[ \t]*行[ \t]*碼|口[ \t]*令|帳[ \t]*密/g;
const unspace = t => t.replace(ZH_SPACED, m => m.replace(/[ \t]/g, '')).replace(SPACED, m => { const j = m.replace(/[^A-Za-z0-9]/g, ''), k = j.replace(KEYWORD, '$& '); return k === j ? m : k; });
export function redact(text) {
  // 看不見的字元與全形英數會讓下面的樣式對不上，先正規化
  // 先截再比對：幾萬字的訊息會讓樣式比對卡住整個服務。截斷處可能切到半個憑證，所以丟掉最後那一截
  const all = String(text || ''), head = all.length > MAX_CHARS * 3 ? all.slice(0, MAX_CHARS * 3).replace(/\S{1,400}$/, '') : all;
  let t = head.replace(/[\u00ad\u200b-\u200f\u2060\ufeff]/g, '').replace(/[０-９Ａ-Ｚａ-ｚ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xfee0));
  return mask(t).slice(0, MAX_CHARS);
}
function mask(t) { t = unspace(t); for (const [re, to] of SECRETS) t = t.replace(re, to); return t; }

// 訊息裡寫明了哪一張工單就不必問模型。只有一張對得上才算；寫了兩張以上看不出是哪張
export function mentioned(text, candidates) {
  const hit = new Set();
  for (const m of String(text).matchAll(/#\s?(\d{1,6}|[0-9a-f]{24})(?![\w])/gi)) {
    const c = candidates.find(x => x.no === m[1] || x.ticket === m[1]); if (c) hit.add(c.id);
  }
  return hit.size === 1 ? [...hit][0] : null;
}

export function questions(candidates, human) {
  const crit = {};
  candidates.forEach((c, i) => { crit[`w${i}`] = redact(`${c.title}${c.last ? `。最近進度：${c.last}` : ''}`).slice(0, 220); });
  crit.none = '以上都不是：是新的事情、閒聊、一般問題，或看不出在講哪一件';
  const q = {};
  if (candidates.length) q.work = { type: 'choice', instructions: '這則訊息在講下面哪一件進行中的工作？', criteria: crit };
  if (!human) {
    q.owner = { type: 'boolean', instructions: '這則訊息是不是在請主人（使用者本人）做決定、選方案或給予核准？' };
  }
  return q;
}

// 一輪的結尾是不是停下來在等主人回答（沒有跳出提問卡片、只用文字問的）。先用字樣篩，沒有就不必問模型；
// 字樣很寬（光是「等某某決定」就常出現在只是報告進度的回覆裡），所以由模型判斷；模型沒回應時只認寫得很明白的。
// 門檻用真實結尾校準：真的在問的多半在 0.65 以上，只是提到日後要決定的多半在 0.6 以下。
const TAIL = 700, MAYBE = /[?？]|(決定|核准|同意|點頭|確認|拍板|裁示|請回|請選|哪一個|你(說|選|回))|\b(?:let me know|which|approve|approval|confirm|decide|decision)\b/i;
// ★模型沒開或沒回應時就靠這條，寧可漏、不可多：「沒有其他要你決定的事」「你選了 X，我已轉達」「只推『要你決定』」都只是在描述，不算。
const SURE = /(?<!(?:沒有?|用|必|需要?|無須|已經?|剛才?)[^，。；：\n]{0,8})(要|請|等)你(來)?(決定|選|回覆?|確認|點頭|同意|核准)(?!答?[」』”"的])|請回[「：:]|你(同意|選|說)[^，。；\n]{0,16}(的話|(之?後|，)我(就|再|會|才))|(可以|同意|好)嗎[?？]\s*$|\blet me know (?:which|if|whether)\b/i;
export const TURN_ASK = 0.65;
// 取結尾：先遮再截。先截的話，「密碼是」和後面的值剛好被切開時，值就認不出來。多取一段來遮，開頭可能切壞的那截丟掉
export function turnTail(text) {
  const all = String(text || '').trim(), cut = all.length > TAIL * 4, t = mask((cut ? all.slice(-TAIL * 4) : all).replace(/[\u00ad\u200b-\u200f\u2060\ufeff]/g, '').replace(/[０-９Ａ-Ｚａ-ｚ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0xfee0)));
  return (cut ? t.slice(200) : t).slice(-TAIL);
}
// 給主人看的那一段：最後 200 字左右，從句子開頭切，不從半句開始
export function turnLead(text) {
  const t = String(text || '').trim().replace(/[*`]+/g, ''); if (t.length <= 200) return t;
  const cut = t.slice(-200), i = /[。！？!?\n]\s*(?=\S)/.exec(cut); return i && i.index < 140 ? cut.slice(i.index + i[0].length) : cut;
}
export const mayAsk = text => MAYBE.test(String(text || '').slice(-TAIL));
export const turnQuestion = { waits: { type: 'boolean', instructions: '這是 AI agent 回覆的結尾。它是不是停在這裡，等主人（使用者本人）回答、選方案或同意，才能往下做？只是提到某件事日後由主人決定、已經沒有要等的、只是告知或回報結果給他知道、要有人到現場才能做的、或是在等別的 agent，都不算。' } };
export function turnAsks(answers, text) {
  const p = answers?.waits?.probability;
  return typeof p === 'number' ? p >= TURN_ASK : SURE.test(String(text || '').slice(-TAIL));
}

// 答案 → { pick, confidence, conversation, owner }；沒有答案（null）就全部是預設
export function decide(answers, candidates, human, text = '') {
  const w = answers?.work, i = /^w(\d+)$/.exec(w?.choice || '')?.[1], confidence = Number(w?.probabilities?.[w?.choice]) || 0;
  const pick = i != null ? candidates[i]?.id || null : null, ownerP = Number(answers?.owner?.probability) || 0;
  return { pick, confidence, conversation: pick && confidence >= (human ? TH.human : TH.work) ? pick : null, owner: ownerP >= TH.owner && ASKS.test(text), ownerP };
}
