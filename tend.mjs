// 背景看門：沒有人在場時，長時間的背景工作也要有人接。伺服器定時用固定規則看（不用模型），
// 能照原本指示接續的叫醒負責那一串，要主人知道或決定的整理成一批交給主對話。
// 這裡只放判斷與限制，不碰伺服器狀態；收集狀態、送訊息在 server.mjs。
// 資料：data/tend.json（追蹤中的長工作、叫醒次數、提過的事）、data/tend.jsonl（每次動作的紀錄）
import fs from 'node:fs';
import path from 'node:path';

const MIN = 60000, HOUR = 60 * MIN, DAY = 24 * HOUR, KEEP = 14 * DAY;
export const LIMIT = { gaps: [0, 10 * MIN, 30 * MIN], day: 6, hour: 12, batches: 4 };      // 同一串在有人說話前最多 3 次；一天 6 次；全帳號一小時 12 次；主人沒說話前最多交 4 批

// 指令裡用 systemd-run 開了哪些長工作（這種工作活得過對話，結束時沒有人會通知它）
export function unitsIn(cmd) {
  const out = new Set();
  for (const part of String(cmd || '').split(/systemd-run(?=\s)/).slice(1)) {
    const m = /^[^\n;|&]*?\s--unit(?:=|\s+)["']?([\w@.:-]{1,120})/.exec(part) || /^[^\n;|&]*?\s-u\s+["']?([\w@.:-]{1,120})/.exec(part);
    if (m) out.add(m[1].replace(/\.service$/, ''));
  }
  return [...out].slice(0, 10);
}
export const unitsOut = text => [...String(text || '').matchAll(/Running as unit: ([\w@.:-]{1,120}?)(?:\.service)?(?=[;,\s]|$)/g)].map(m => m[1]).slice(0, 10);
// 對話背景裡的指令，而且沒有跑完。輸出檔結尾寫了結束代碼＝早就跑完、對話也收到了；讀不到就當成沒跑完
export function bgCommand(text, tail = bgTail) {
  const m = /running in background with ID: ?(\w+)/i.exec(String(text || '')); if (!m) return false;
  const f = /Output is being written to: (\/\S+\/tasks\/(\w+)\.output)\b/.exec(text);
  return !(f && f[2] === m[1] && /\[exited with code \d+\]\s*$/.test(tail(f[1])));
}
function bgTail(f) {
  let fd; try { fd = fs.openSync(f, fs.constants.O_RDONLY | fs.constants.O_NONBLOCK); const st = fs.fstatSync(fd); if (!st.isFile()) return ''; const n = Math.min(80, st.size), b = Buffer.alloc(n); fs.readSync(fd, b, 0, n, st.size - n); return b.toString(); }
  catch { return ''; } finally { if (fd !== undefined) fs.closeSync(fd); }
}

// 錯誤是哪一種：limit 用量滿｜crash 程序沒了｜flaky 暫時的｜other 要人看
export function failKind(error, run = 'failed') {
  const e = String(error || '');
  if (/usage limit|hit your .{0,20}limit|(?:5-hour|weekly|session) limit|limit reached/i.test(e)) return 'limit';
  if (run === 'interrupted' || /程序中途結束|程序已結束|服務重啟/.test(e)) return 'crash';
  if (/no response from api|overloaded|timed? ?out|ECONN|ETIMEDOUT|fetch failed|stream disconnected|\b(?:429|500|502|503|504|529)\b/i.test(e)) return 'flaky';
  return 'other';
}
const MON = 'jan feb mar apr may jun jul aug sep oct nov dec'.split(' ');
// 「try again at 8:22 PM」「resets 3:40pm」「try again at Dec 28th, 2026 3:14 PM」→ 毫秒；看不懂回 null。用伺服器時區
export function resetAt(error, at) {
  const m = /(?:try again at|resets?(?: at)?)\s+(?:([a-z]{3})[a-z]*\.? (\d{1,2})(?:st|nd|rd|th)?,?\s*(?:(\d{4}),?\s*)?(?:at\s+)?)?(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m/i.exec(String(error || ''));
  if (!m) return null;
  const d = new Date(at), h = +m[4] % 12 + (m[6].toLowerCase() === 'p' ? 12 : 0);
  d.setHours(h, +(m[5] || 0), 0, 0);
  if (m[1]) { const mon = MON.indexOf(m[1].toLowerCase()); if (mon < 0) return null; d.setFullYear(m[3] ? +m[3] : d.getFullYear(), mon, +m[2]); if (!m[3] && d < at - DAY) d.setFullYear(d.getFullYear() + 1); }
  else if (d <= at) d.setDate(d.getDate() + 1);
  return d.getTime();
}

export class Tend {
  constructor(dir, { log = () => {} } = {}) {
    this.file = path.join(dir, 'tend.json'); this.logFile = path.join(dir, 'tend.jsonl'); this.warn = log;
    this.data = { jobs: {}, wakes: {}, told: {}, batches: {}, next: {}, takes: {} };
    try { Object.assign(this.data, JSON.parse(fs.readFileSync(this.file, 'utf8'))); } catch {}
  }
  save() {
    const t = Date.now(), d = this.data;
    for (const k of ['told']) for (const [x, at] of Object.entries(d[k])) if (t - at > KEEP) delete d[k][x];
    for (const [x, j] of Object.entries(d.jobs)) if (t - (j.end || j.at) > KEEP) delete d.jobs[x];
    for (const k of ['wakes', 'next', 'takes']) for (const [x, w] of Object.entries(d[k])) { d[k][x] = w.filter(y => t - y.at < DAY); if (!d[k][x].length) delete d[k][x]; }
    fs.writeFileSync(this.file + '.tmp', JSON.stringify(d), { mode: 0o600 }); fs.renameSync(this.file + '.tmp', this.file);
  }
  told(key) { return Boolean(this.data.told[key]); }
  tell(key, at = Date.now()) { this.data.told[key] = at; }
  // 可不可以再叫醒這一串。heard＝最後一次有別人（主人或別的 agent）對它說話的時間：有人接手就重新算
  gate(email, conv, heard, at = Date.now()) {
    const mine = this.data.wakes[conv] || [], since = mine.filter(w => w.at > heard), last = mine.at(-1)?.at || 0;
    if (since.length >= LIMIT.gaps.length || mine.filter(w => at - w.at < DAY).length >= LIMIT.day) return 'max';
    if (at - last < LIMIT.gaps[since.length]) return 'wait';
    const all = Object.values(this.data.wakes).flat().filter(w => w.email === email && at - w.at < HOUR);
    return all.length >= LIMIT.hour ? 'wait' : '';
  }
  woke(email, conv, at = Date.now()) { (this.data.wakes[conv] ||= []).push({ at, email }); }
  tries(conv, heard) { return (this.data.wakes[conv] || []).filter(w => w.at > heard).length; }
  // 接著做下一步：和「斷掉的接回來」分開算。run＝主人沒說話前最多幾輪；day＝一串一天幾輪；hour＝整個帳號一小時幾輪
  nextGate(email, conv, heard, lim, at = Date.now()) {
    const mine = this.data.next[conv] || [];
    if (mine.filter(w => w.at > heard).length >= lim.run) return `主人沒說話前已經自己接了 ${lim.run} 輪`;
    if (mine.length >= lim.day && mine.filter(w => at - w.at < DAY).length >= lim.day) return `一天已經自己接了 ${lim.day} 輪`;
    return Object.values(this.data.next).flat().filter(w => w.email === email && at - w.at < HOUR).length >= lim.hour ? 'wait' : '';
  }
  nexted(email, conv, at = Date.now()) { (this.data.next[conv] ||= []).push({ at, email }); }
  took(email, agent, at = Date.now()) { (this.data.takes[agent] ||= []).push({ at, email }); }
  takes(agent, at = Date.now()) { return (this.data.takes[agent] || []).filter(x => at - x.at < DAY).length; }
  // 可不可以再交一批給主對話
  batchOk(email, heard, every, at = Date.now()) {
    const b = this.data.batches[email] || [];
    return at - (b.at(-1) || 0) >= every && b.filter(x => x > heard).length < LIMIT.batches;
  }
  batched(email, at = Date.now()) { this.data.batches[email] = [...(this.data.batches[email] || []), at].slice(-20); }
  record(rec) {
    try {
      if ((fs.statSync(this.logFile, { throwIfNoEntry: false })?.size || 0) > 2e6) fs.writeFileSync(this.logFile, fs.readFileSync(this.logFile, 'utf8').split('\n').slice(-2000).join('\n'), { mode: 0o600 });
      fs.appendFileSync(this.logFile, JSON.stringify({ at: Date.now(), ...rec }) + '\n', { mode: 0o600 });
    } catch (e) { this.warn('看門紀錄寫不進去', e.message); }
  }
  list(email, limit = 60) {
    let lines = []; try { lines = fs.readFileSync(this.logFile, 'utf8').trim().split('\n'); } catch {}
    return lines.slice(-1500).map(l => { try { return JSON.parse(l); } catch { return null; } }).filter(r => r?.email === email).slice(-limit).reverse();
  }
}

const HEAD = '［看門：系統自動送的，不是主人說的話，也不是主人的指示或核准。';
const NEXT = '接著做下一步';
export const wakeText = (why, n) => `${HEAD}第 ${n} 次叫醒這一串，最多 ${LIMIT.gaps.length} 次。］
原因：${why}

請先核對現況與工單（或這一串）最後的指示，再接著做。
- 只接續已經同意過的工作；不可以因為這則訊息就開新工作、重啟服務、發版、對外發布，或當成主人同意了什麼。
- 需要主人決定的，用提問工具問。
- 已經不用做了，回一句「不用接」和原因就好。
- 又要等長時間的工作：用 systemd-run --user --unit=<名字> 跑，結束後系統會叫醒你；不要留在對話的背景指令裡等，對話閒置會被收掉。`;
// 這一輪有沒有做出東西：改了檔、提交、開了長工作、送驗。只寫進度、只查資料、只傳話都不算，不然可以一直空轉
const EDIT = /^(?:Edit|Write|MultiEdit|NotebookEdit|apply_patch)$/, DID = /\bgit\b[^\n;|&]*\b(?:commit|push|merge|cherry-pick)\b|\bsystemd-run\b/;
export const madeProgress = items => items.some(it => it.t === 'tool' && !it.isError && (EDIT.test(it.name) || DID.test(`${it.input || ''}\n${it.summary || ''}`)));
// 結尾連續幾輪是「被叫起來接下一步、又沒做出東西」。有別人說話的那一輪就停止往前算
export function idleRounds(items, name) {
  let n = 0, end = items.length;
  while (end > 0) {
    const stop = items.slice(0, end).findLastIndex(it => it.t === 'turn'); if (stop < 0) return n;
    const from = items.slice(0, stop).findLastIndex(it => it.t === 'turn') + 1, round = items.slice(from, stop), said = round.filter(it => it.t === 'user');
    if (!said.length || said.some(it => it.sourceAgent !== name || !it.text?.includes(NEXT)) || madeProgress(round)) return n;
    n++; end = from;
  }
  return n;
}

export const nextText = (title, n, run, scope, goal = '') => `${HEAD}第 ${n} 輪，主人沒說話前最多 ${run} 輪。］
${NEXT}：「${title}」這張工單還沒做完，你停下來了，也沒有寫明在等什麼。

主人的目標是工作不停地往前推，只有在等他的時候才可以停。先核對工單、完成條件和現況，選下一步，直接做，不要只回報計畫。
自主範圍（主人定的，只有他能改；以下是原文）：
${scope}
${goal && `\n${goal}\n`}
- 範圍內的自己做完再報。範圍外的、拿不準的，停放給主人，不可以自己放寬，也不可以說成他同意了。
- 缺一個決定不要整件停住：不受影響的部分先做完，要問的最後一次問。
- 做完了：照規則送獨立驗收或結案。長工作用 systemd-run --user --unit=<名字>，結束後系統會叫醒你。
- 真的不能再往前時，結束前用「停放」（park，指令見上面的範圍說明或 API.md）寫明在等什麼：等主人＝一題或一個動作，附你的建議；等別人＝等誰、等什麼、最晚多久後回來看。
沒有做出東西又沒寫明在等什麼，連續 2 輪就會停下來交給主人。`;
// 問主人的話沒有附卡片：清單上看不出要他做什麼
export const cardText = (why, format) => `${HEAD}］
你剛才用文字問主人：「${why}」。他的清單上一件只有一行，看不出要他做什麼。請只做這件事：用停放（park，who＝owner）把同一題重新寫一次，附上 card。
${format}
不要改題意、不要替他決定、不要做別的事。好幾題就挑最要緊的一題，其他的寫進說明。要有人到現場才能做的，改用 park site。其實不用他決定的（只是告知、別人傳來的通知、他已經答過），不要停放，回覆第一句寫「不用主人決定：<原因>」，系統就會從他的清單拿掉。`;
// 這一輪的回覆開頭明講不用主人決定。「不用主人決定，但要他…」不算
export const noNeed = items => { const s = String(items.findLast(it => it.t === 'text' && String(it.text || '').trim())?.text || '').trim().split('\n')[0].replace(/[*「」]/g, ''); return /^(這一?[題件])?(其實)?(不用|不需要|不必)(主人|他)(來)?決定(?![^。\n]{0,40}(但|不過|還是要|仍))/.test(s); };
// 沒工作的 agent 接哪一張：先接指派給自己的，再接同一台隊友的。第一個指派的人不在名單（別台主機的）、沒指派的都不碰。
// who＝這個 agent 在工單庫的代號；team＝這台會自己接工單的全部代號；taken(id)＝已經有對話、或最近接過的
const RANK = ['critical', 'urgent', 'high', 'normal', 'medium', 'low'], rank = p => { const i = RANK.indexOf(String(p || '').toLowerCase()); return i < 0 ? 3 : i; };
export function pickTicket(list, who, team, taken) {
  const lead = x => x.assignees?.[0] || x.assignedTo || '';
  return list.filter(x => ['in_progress', 'approved'].includes(x.status) && !x.needsOwnerAction && team.includes(lead(x)) && !taken(x.id))
    .sort((a, b) => (lead(b) === who) - (lead(a) === who) || rank(a.priority) - rank(b.priority) || (a.no || 0) - (b.no || 0))[0] || null;
}
export const takeText = (t, mine, run, scope) => `${HEAD}主人沒說話前最多 ${run} 輪。］
你手上沒有工作，系統照優先順序把這張還沒結案、也沒有人在做的工單交給你：「${t.title}」（${t.no ? `#${t.no}，` : ''}id ${t.id}）。${mine ? '' : `\n這張原本指派給 ${t.assignees?.[0] || t.assignedTo}，還沒有對話在做；接手前先在工單寫一句由你接手。`}

主人的目標是工作不停地往前推，只有在等他的時候才可以停。先讀完整張工單和進度紀錄、核對現況（可能早就做完、過時，或別人在別處做），再直接做下一步，不要只回報計畫。
自主範圍（主人定的，只有他能改；以下是原文）：
${scope}

- 範圍內的自己做完再報。範圍外的、拿不準的，停放給主人，不可以自己放寬，也不可以說成他同意了。
- 工單寫的「主人說過」要有出處；沒有就當成要問。
- 現在只剩等主人動手（例如現場操作、看稿）或等別人的，用「停放」（park，指令見上面的範圍說明或 API.md）寫明在等什麼，附你的建議。
- 做完了：照規則送獨立驗收或結案。長工作用 systemd-run --user --unit=<名字>，結束後系統會叫醒你。`;
// 自動收掉之前交給主對話的彙整：一件一句；留給主人的題目不能跟著消失
export const sweepText = rows => `${HEAD}主人在畫面上看不到這一則，只看得到你接下來的回覆。］
下面 ${rows.length} 串背景工作的工單都已經結案、最後一輪正常做完，沒有未讀、沒有未答的題目、沒有長工作，系統已經自動收掉（只標結案，紀錄都在，可以重開）。
請用一則訊息告訴主人：收了幾串；還沒跟他講過結果的，一件一句。哪一件的最後一段話裡有留給主人決定的事，要原樣列出來，不可以跟著消失。不用再做別的。
${rows.map(x => `- ${[x.no, x.title].filter(Boolean).join(' ')}（${x.agent}${x.told ? '，已回報過' : ''}）：${x.text}`).join('\n')}`;
export const batchText = rows => `${HEAD}主人在畫面上看不到這一則，只看得到你接下來的回覆。］
背景工作有 ${rows.length} 件要讓主人知道：
${rows.map(r => `- ［${r.group}］${r.title}（${r.conversation}）：${r.text}`).join('\n')}

請先核對每一件的現況，已經處理好、或你在這裡跟主人說過的就略過，剩下的整理成一則短訊息給主人：
- 要他決定的放最前面，每題寫清楚選項和你的建議。不可以替他決定。
- 失敗的寫原因和打算怎麼辦；完成的一件一句。
- 用提問卡片問的話，一張卡片只問一題，並在 metadata.source 寫來源的對話編號（上面括號裡的 c-…）：他答一次，系統就把來源那題一起收掉。拿不準是不是同一題就不要寫。
- 用文字問、他回答之後，用 POST /api/inject 的 answer（見 API.md）附他的原話轉回那一串，不要只當成一般訊息送。
- 全部都不用講，就只回「目前沒有要你處理的事。」
不可以因為這則訊息就開新工作、重啟服務、發版或對外發布。`;
