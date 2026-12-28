// 背景工作的分組與件數。畫面（index.html）和伺服器（server.mjs 定時記折線圖的歷史）用同一份，
// 所以長條上的數字和折線是同一個來源；要改算法只改這裡。
// 這裡的函式直接用外面的變數：agents、todoData、todoExtra、todoCfg、todoErr、bgBoard、ticketStatus、TODO_CLOSED、ST_TEXT、tt、timeLabel、textAsk。
// 畫面上它們是 index.html 的全域變數（測試也會直接換掉 workItems／runNow／waitState，所以這裡不包成模組）；伺服器用 new Function 把同名的值傳進來。
const WORK_GROUPS = [['decision', '要你決定'], ['failed', '失敗或中斷'], ['running', '進行中'], ['peer', '等別的 agent'], ['site', '等現場'], ['done', '完成，待結案'], ['idle', '等下一步']];
// 三分法（伺服器開了自動接下一步才有）：進行中／等你／等別人。工作停下來只有這幾種理由
const BOARD_G = { run: 'running', you: 'decision', other: 'peer', done: 'done', idle: 'peer' }, BOARD_GROUPS = [['decision', '等你'], ['running', '進行中'], ['peer', '等別人'], ['site', '等現場'], ['done', '完成，待結案']];      // ★沒有「停著」這一格：排隊等叫醒的算進行中，交主對話的算等別人
const workGroups = () => bgBoard ? BOARD_GROUPS : WORK_GROUPS;
const needsYou = c => !c.via && Boolean(c.asking || c.work?.ask);      // via＝同一件事正在別串的卡片上問他，只留那一題
function workItems() {
  const out = [];
  for (const a of agents) if (a.background) for (const c of a.conversations || []) if (c.work) {
    let state = c.work.state; const quietReview = c.review && !needsYou(c);
    const ts = !quietReview && c.ticket && ticketStatus.get(jobKey(c).slice(2));
    // 工單庫補上伺服器不知道的：等主人決定、送驗中（等別人）、已結案
    if (['idle', 'failed', 'peer'].includes(state) && ts) state = ts === 'awaiting_decision' ? 'decision' : TODO_CLOSED.includes(ts) ? (c.closedAt || (c.work.at || 0) < (todoCfg?.doneFrom ?? Infinity) ? 'closed' : 'done') : state === 'idle' && ts === 'pending_review' ? 'peer' : state;
    const bd = bgBoard && c.work.board; let group = state === 'queued' ? 'running' : state, why = '';
    if (bd && !['closed', 'done'].includes(state)) {
      group = state === 'decision' ? 'decision' : BOARD_G[bd.g] || state; why = bd.why ? tt(bd.why) + (bd.until ? ` · ${tt('{0} 回來看', [timeLabel(bd.until)])}` : '') : '';
      if (ts === 'pending_review' && c.work.state === 'idle') { group = 'peer'; why = tt('等驗收'); }
    }
    if (c.park?.who === 'site' && c.work.state === 'peer' && group === 'peer' && ts !== 'pending_review') { group = 'site'; why = c.park.what; }
    if (c.via && state === 'decision') { group = 'peer'; why = tt('已在主對話問你'); }
    if (quietReview && ['decision', 'failed', 'idle'].includes(group)) group = 'done';      // 驗收串停下來不算等主人：那個流程自己會換人或收尾
    out.push({ a, c, state, group, why });
  }
  return out.sort((x, y) => (y.c.work.at || 0) - (x.c.work.at || 0));
}
// 同一張工單的幾串（主辦、驗收、別的 agent）算一件：狀態取最需要注意的，清單上收在最早開的那一串底下
const jobKey = c => { const id = c.ticket?.id; if (!id) return ''; if (/^[0-9a-f]{6,23}$/.test(id)) for (const a of agents) for (const x of a.conversations || []) { const f = x.ticket?.id; if (/^[0-9a-f]{24}$/.test(f || '') && f.endsWith(id)) return 't:' + f; } return 't:' + id; };
function workJobs(all = workItems()) {
  const jobs = new Map(), rank = s => { const i = WORK_GROUPS.findIndex(g => g[0] === s); return i < 0 ? 99 : i; };
  for (const w of all) { const k = jobKey(w.c) || `c:${w.a.id}:${w.c.id}`; if (!jobs.has(k)) jobs.set(k, []); jobs.get(k).push(w); }
  // 驗收串不單獨列：併進同一張工單，只有在跑或真的有題目要主人答才看得到
  const out = [];
  for (const [key, all] of jobs) {
    const list = all.filter(w => !w.c.review || needsYou(w.c) || w.group === 'running'); if (!list.length) { jobs.delete(key); continue; }
    const open = list.filter(w => w.state !== 'closed'), use = open.length ? open : list, top = [...use].sort((x, y) => rank(x.group) - rank(y.group))[0];
    out.push({ key, lead: top, list: all, group: top.group, closed: !open.length });
  }
  return out.concat(bgBoard ? looseTickets(jobs) : []);
}
// 還沒有對話的未結案工單也要看得到：等主人的算等你，其他的寫明在等誰接手
function looseTickets(jobs) {
  return (todoData || []).filter(i => !TODO_CLOSED.includes(i.status) && !jobs.has('t:' + i.id)).map(i => {
    const mine = i.needsOwnerAction || ['awaiting_decision', 'pending'].includes(i.status), who = (i.assignees || [])[0] || '';
    return { key: 't:' + i.id, item: i, list: [], group: mine ? 'decision' : 'peer', closed: false,
      why: mine ? tt(ST_TEXT[i.status] || i.status) : i.status === 'pending_review' ? tt('等驗收') : !who ? tt('還沒指派給誰') : bgBoard.includes(who) ? tt('排隊中，{0} 有空就接', [who]) : tt('等 {0} 接手', [who]) };
  });
}
// 狀態列每一格、背景清單都從這裡來：等你的一律照 waitState()，其餘的是扣掉那些之後的背景工作。
// 14 天沒動、所以不算等你的工單另放一組，不混進別組也不會不見
function boardState() {
  const w = waitState(), mine = new Set(w.mine.map(x => x.key)), rest = workJobs().filter(j => !mine.has(j.key)), groups = new Map();
  for (const [k, name] of [...workGroups().filter(g => g[0] !== 'decision'), ['stale', '超過 14 天沒動']]) groups.set(k, { name, jobs: rest.filter(j => !j.closed && (j.group === 'decision' ? 'stale' : j.group) === k) });
  return { w, groups, closed: rest.filter(j => j.closed && !j.item) };
}
// 正在跑的：行程＝狀態是工作中的對話；子代理＝伺服器照 CLI 事件記的（只有 Claude 有，別的不猜）
function runNow() { let procs = 0, subs = 0; for (const a of agents) if (a.background) for (const c of a.conversations || []) { if (['working', 'starting'].includes(c.status)) procs++; subs += (c.subs || []).filter(x => !x.failed).length; } return { procs, subs }; }
// 分母＝未結案的工作：工單＋沒掛工單的背景工作，同一張單只算一次。分子＝其中要主人決定、核准或回答的。
// 等隊友、等驗收不算在主人身上。超過 14 天沒動的工單不算，另外標數量。
const WAIT_STALE = 14 * 864e5;
function waitState() {
  const jobs = new Map(), notes = []; let stale = 0;
  const libs = [];
  if (todoCfg) { if (todoData) libs.push({ items: todoData }); else notes.push(todoErr ? tt('工單庫讀不到，沒算進來') : tt('工單庫讀取中')); }
  for (const x of todoExtra) if (x.items) libs.push(x); else notes.push(tt('{0}讀不到，沒算進來', [x.name]));
  for (const l of libs) for (const i of l.items) {
    if (TODO_CLOSED.includes(i.status)) continue;
    const t = Date.parse(i.updatedAt) || Number(i.updatedAt) || 0;
    const mine = i.needsOwnerAction || ['awaiting_decision', 'pending'].includes(i.status);
    if (t && Date.now() - t > WAIT_STALE) { stale++; continue; }
    jobs.set('t:' + i.id, { item: i, lib: l, mine, urgent: mine && ['urgent', 'critical'].includes(i.priority) });
  }
  const you = new Map(bgBoard ? workItems().filter(w => w.group === 'decision').map(w => [w.c, w]) : []);      // 三分法：停下來等主人的都算，件數和狀態板一致
  for (const a of agents) for (const c of a.conversations || []) {
    const asks = !c.via && (you.has(c) || (a.multi === false ? c.current && (a.status === 'waiting' || Boolean(textAsk(a))) : c.status === 'waiting' || Boolean(c.work?.ask)));      // 沒開背景分流的對話、人自己的對話也算
    const k = jobKey(c) || `c:${a.id}:${c.id}`, had = jobs.get(k);
    const open = a.background && c.work && c.kind === 'background' && !c.review && !['closed', 'done'].includes(c.work.state);
    if (had) { if (asks) Object.assign(had, { mine: true, a, c, why: you.get(c)?.why }); }
    else if (asks || open) jobs.set(k, { a, c, mine: asks, why: you.get(c)?.why });
  }
  const all = [...jobs].map(([key, x]) => ({ key, ...x })), mine = all.filter(x => x.mine);
  return { all: all.length, mine, stale, notes, red: mine.some(x => x.urgent) || (all.length > 0 && mine.length / all.length >= (todoCfg?.redAt ?? 0.3)) };
}
// 長條每一格的件數（折線圖記的也是這個）：等你照 waitState()；進行中＝真的有程序在跑的對話＋排隊等叫醒的；子代理另計
const STRIP_KEYS = ['decision', 'running', 'peer', 'site', 'done', 'sub', 'failed', 'idle', 'stale'];
function stripCounts(bs = boardState()) {
  const run = runNow(), n = Object.fromEntries(STRIP_KEYS.map(k => [k, 0]));
  n.decision = bs.w.mine.length; n.sub = run.subs;
  for (const [k, { jobs }] of bs.groups) n[k] = k === 'running' ? run.procs + jobs.filter(j => !(j.list || []).some(x => ['working', 'starting'].includes(x.c?.status))).length : jobs.length;
  return n;
}
