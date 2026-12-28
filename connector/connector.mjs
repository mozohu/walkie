// agent-web 筆電連接器——跑在你自己的電腦，讓主機上的 agent-web 經 ssh 反向通道驅動這台電腦上的官方 claude。
//
// 為什麼不是 Remote Control：官方只讓 claude.ai/code 與手機 App 接 Remote Control，沒有給其他網頁用的介面；
// 自己拿訂閱憑證打 claude.ai 的內部端點不符合條款。這支只在本機跑未修改的官方 claude，憑證不離開筆電。
//
// 每台遠端主機一個 unix socket（<RUN>/<host>.sock，ssh -R 反向帶到那台的 ~/.config/agent-web/remote/）和一個獨立的 claude 程序。
// ★信任邊界：遠端只能「送話、回答核准、中斷、開新／接續對話、放附檔」。執行檔、授權模式、工作目錄由這台的設定檔決定；
//   核准只能照原本的 input 放行（遠端改不了要執行的內容），也不能送 set_permission_mode 之類的控制請求。
// 協定：一行一個 JSON；遠端 → {op, rid?, …}；這裡 → {r, rid?, …} 或 {r:'ev', seq, ev}。
// 斷線時 claude 照跑、事件留在緩衝，重連用 {op:'attach', epoch, after} 補送。

import fs from 'node:fs';
import os from 'node:os';
import net from 'node:net';
import path from 'node:path';
import crypto from 'node:crypto';
import readline from 'node:readline';
import { spawn } from 'node:child_process';

const HOME = os.homedir();
const CONF = process.env.AWC_CONFIG || path.join(HOME, '.config', 'agent-web-connector', 'config.json');
const RUN = process.env.AWC_RUN || path.join(process.env.XDG_RUNTIME_DIR || '/tmp', 'agent-web-connector');
const cfg = JSON.parse(fs.readFileSync(CONF, 'utf8'));
const BIN = cfg.bin || path.join(HOME, '.local/bin/claude');
const CWD = fs.realpathSync(cfg.cwd || HOME);
const MODES = ['auto', 'default', 'acceptEdits', 'plan'];      // 不接受 bypassPermissions／dontAsk
// readOnly：給外部 App 用的唯讀 agent。claude 只拿得到讀檔工具（沒有指令、寫檔、連網、MCP、技能），讀檔鎖在 cwd 與 addDirs，
// 不載入這台的 settings（裡面可能有放行規則），要求核准的一律直接拒絕——主機那端按允許也沒有用。
const READ_ONLY = cfg.readOnly === true;
if (cfg.readOnly !== undefined && typeof cfg.readOnly !== 'boolean') { console.error('readOnly 只能是 true／false'); process.exit(1); }
const SECRET_FILES = ['.env*', '*.env', 'secrets*', '*secret*.json', 'credentials*', '*.pem', '*.key', '*.p12', '*.jks', '*.keystore', 'id_rsa*', 'id_ed25519*', '.netrc', '.npmrc', '.git-credentials'];
const RO_ARGS = ['--restricted', '--strict-mcp-config', '--disable-slash-commands', '--tools', 'Read,Grep,Glob',
  '--settings', JSON.stringify({ permissions: { deny: [...SECRET_FILES.map(f => `Read(//**/${f})`), 'Read(//**/.git/**)', ...(cfg.denyRead || []).map(p => `Read(${p})`)] } })];
const MODE = READ_ONLY ? 'dontAsk' : cfg.permissionMode || 'auto';
if (!READ_ONLY && !MODES.includes(MODE)) { console.error(`permissionMode 只能是 ${MODES.join('／')}`); process.exit(1); }
const CLAUDE_DIR = process.env.CLAUDE_CONFIG_DIR || path.join(HOME, '.claude');
const PROJ = path.join(CLAUDE_DIR, 'projects', CWD.replace(/[^A-Za-z0-9]/g, '-'));
const UPLOADS = path.resolve(HOME, cfg.uploads || 'agent-web-uploads');
const BUF_MAX = 32 * 1024 * 1024;
const LINE_MAX = 64 * 1024 * 1024;
const IDLE_STOP_MS = (cfg.idleStopMin ?? 60) * 60000;         // 遠端斷線且閒著這麼久就收掉 claude（對話還在，下次 --resume）
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const log = (...a) => console.log(new Date().toISOString(), ...a);

// ── 對話清單 ────────────────────────────────────────────
// 這個 session 現在有沒有被別的程序開著（VS Code、終端機、另一台主機的連接器）。兩邊同時寫同一份對話會漏訊息，所以開著的不給接。
function liveSessions() {
  const live = new Map();
  let files = []; try { files = fs.readdirSync(path.join(CLAUDE_DIR, 'sessions')).filter(f => f.endsWith('.json')); } catch {}
  for (const f of files) {
    try {
      const s = JSON.parse(fs.readFileSync(path.join(CLAUDE_DIR, 'sessions', f), 'utf8'));
      process.kill(s.pid, 0);
      live.set(s.sessionId, s.pid);
    } catch {}
  }
  for (const s of slots.values()) if (s.proc && s.sessionId) live.set(s.sessionId, s.proc.pid);
  return live;
}
function readSlice(file, start, len) {
  const fd = fs.openSync(file, 'r');
  try { const b = Buffer.alloc(len); const n = fs.readSync(fd, b, 0, len, start); return b.subarray(0, n).toString('utf8'); } finally { fs.closeSync(fd); }
}
const jsonLines = txt => txt.split('\n').map(l => { try { return JSON.parse(l); } catch { return null; } }).filter(Boolean);
function userText(e) {
  if (e?.type !== 'user' || e.isMeta || e.isSidechain) return '';
  const c = e.message?.content;
  const t = typeof c === 'string' ? c : Array.isArray(c) ? c.filter(b => b.type === 'text').map(b => b.text).join('\n') : '';
  return /^\s*<(command-|local-command|system-reminder|task-notification)/.test(t) ? '' : t.trim();
}
function listSessions(limit = 30) {
  let fl = [];
  try { fl = fs.readdirSync(PROJ).filter(f => UUID.test(f.replace(/\.jsonl$/, '')) && f.endsWith('.jsonl')); } catch { return []; }
  const live = liveSessions();
  return fl.map(f => { try { const st = fs.statSync(path.join(PROJ, f)); return { id: f.slice(0, -6), mtime: st.mtimeMs, size: st.size }; } catch { return null; } })
    .filter(Boolean).sort((a, b) => b.mtime - a.mtime).slice(0, limit).map(s => {
      const file = path.join(PROJ, s.id + '.jsonl');
      let title = '';
      try {
        const tail = jsonLines(readSlice(file, Math.max(0, s.size - 128 * 1024), 128 * 1024));
        title = tail.findLast(e => e.type === 'custom-title')?.customTitle || tail.findLast(e => e.type === 'ai-title')?.aiTitle || '';
        if (!title) title = jsonLines(readSlice(file, 0, 128 * 1024)).map(userText).find(Boolean) || '';
      } catch {}
      return { id: s.id, mtime: s.mtime, title: title.replace(/\s+/g, ' ').slice(0, 80), live: live.has(s.id) };
    });
}
// 最近的對話內容（給畫面看前情），只取主線的使用者與回覆文字
function transcript(id, max = 40) {
  const file = path.join(PROJ, id + '.jsonl');
  const size = fs.statSync(file).size, len = Math.min(size, 4 * 1024 * 1024);
  const out = [];
  for (const e of jsonLines(readSlice(file, size - len, len))) {
    if (e.isSidechain) continue;
    const ts = Date.parse(e.timestamp) || Date.now();
    const u = userText(e);
    if (u) out.push({ t: 'user', text: u.slice(0, 4000), ts });
    else if (e.type === 'assistant') {
      const t = (e.message?.content || []).filter(b => b.type === 'text').map(b => b.text).join('\n').trim();
      if (t) out.push({ t: 'text', text: t.slice(0, 8000), ts });
    }
  }
  return out.slice(-max);
}

// ── 一台主機一個 slot ─────────────────────────────────────
class Slot {
  constructor(host) { this.host = host; this.proc = null; this.sock = null; this.sessionId = null; this.live = false; this.reset(); this.detachedAt = Date.now(); }
  reset() { this.epoch = crypto.randomUUID(); this.seq = 0; this.buf = []; this.bufBytes = 0; this.busy = false; this.pending = new Map(); this.interrupted = false; }

  send(o) { if (this.sock && !this.sock.destroyed) this.sock.write(JSON.stringify(o) + '\n'); }
  emit(ev) {
    const rec = { r: 'ev', seq: ++this.seq, ev };
    const n = JSON.stringify(rec).length;
    this.buf.push([rec, n]); this.bufBytes += n;
    while (this.bufBytes > BUF_MAX && this.buf.length > 1) this.bufBytes -= this.buf.shift()[1];
    if (this.live) this.send(rec);          // 重連後要等 attach 補完才送即時的，順序才不會亂
  }
  hello(rid) {
    this.send({ r: 'hello', rid, host: this.host, cwd: CWD, mode: MODE, readOnly: READ_ONLY, running: Boolean(this.proc), epoch: this.epoch, seq: this.seq,
      sessionId: this.sessionId, busy: this.busy, pending: [...this.pending.values()] });
  }

  start({ sessionId, resume }) {
    if (this.proc) throw new Error('已經在跑');
    if (!UUID.test(sessionId || '')) throw new Error('session id 格式不對');
    if (resume) {
      if (!fs.existsSync(path.join(PROJ, sessionId + '.jsonl'))) throw Object.assign(new Error('筆電上找不到這個對話'), { code: 'nosession' });
      if (liveSessions().has(sessionId)) throw new Error('這個對話正在別的視窗開著（VS Code 或終端機），關掉那邊才能接續');
    }
    this.reset();
    const args = ['-p', '--input-format', 'stream-json', '--output-format', 'stream-json', '--include-partial-messages', '--verbose',
      '--permission-mode', MODE, '--thinking-display', 'summarized', '--permission-prompt-tool', 'stdio'];
    if (READ_ONLY) args.push(...RO_ARGS);
    if (cfg.appendSystemPrompt) args.push('--append-system-prompt', String(cfg.appendSystemPrompt));
    if (cfg.model) args.push('--model', cfg.model);
    for (const d of cfg.addDirs || []) args.push('--add-dir', d);
    args.push(resume ? '--resume' : '--session-id', sessionId);
    const env = { ...process.env };
    for (const k of Object.keys(env)) if (/^(CLAUDECODE|CLAUDE_CODE_|ANTHROPIC_API_KEY|TMUX)/.test(k)) delete env[k];
    env.TERM ||= 'xterm-256color';
    const proc = spawn(BIN, args, { cwd: CWD, env, stdio: ['pipe', 'pipe', 'pipe'] });
    this.proc = proc; this.sessionId = sessionId;
    log(this.host, 'spawn claude', resume ? 'resume' : 'new', sessionId, 'pid', proc.pid);
    let stderr = '';
    proc.stderr.on('data', d => { stderr = (stderr + d).slice(-2000); });
    proc.stdin.on('error', () => {});
    proc.on('error', e => { stderr += e.message; if (!proc.pid) this.exited(proc, -1, null, stderr); });
    proc.on('exit', (code, signal) => this.exited(proc, code, signal, stderr.trim().slice(-800)));
    readline.createInterface({ input: proc.stdout }).on('line', l => {
      let ev; try { ev = JSON.parse(l); } catch { return; }
      if (this.proc === proc) this.onEvent(ev);
    });
  }
  exited(proc, code, signal, stderr) {
    if (this.proc !== proc) return;
    this.proc = null; this.busy = false; this.pending.clear();
    log(this.host, 'claude 結束', code, signal || '', stderr);
    this.emit({ type: '__exit', code, signal, stderr });
  }
  onEvent(ev) {
    if (ev.type === 'control_request') {
      const q = ev.request || {};
      if (q.subtype === 'can_use_tool') this.pending.set(ev.request_id, ev);
      else { this.write({ type: 'control_response', response: { subtype: 'success', request_id: ev.request_id, response: {} } }); return; }
    } else if (ev.type === 'control_cancel_request') this.pending.delete(ev.request_id);
    else if (ev.type === 'control_response') return;
    else if (ev.type === 'result') this.busy = false;
    else if (ev.type === 'system' && ev.subtype === 'init' && UUID.test(ev.session_id || '')) this.sessionId = ev.session_id;
    this.emit(ev);
  }
  write(o) { if (!this.proc) throw new Error('claude 沒在跑'); this.proc.stdin.write(JSON.stringify(o) + '\n'); }

  perm({ id, allow, answers, message }) {
    const ev = this.pending.get(id);
    if (!ev) throw new Error('這個核准已經失效');
    this.pending.delete(id);
    const input = ev.request.input || {};      // ★一律用 claude 原本的 input，遠端只能同意或拒絕
    const updatedInput = ev.request.tool_name === 'AskUserQuestion' && answers && typeof answers === 'object'
      ? { ...input, answers: Object.fromEntries(Object.entries(answers).map(([k, v]) => [String(k), String(v)])) } : input;
    const response = allow === true && !READ_ONLY ? { behavior: 'allow', updatedInput }
      : { behavior: 'deny', message: String(message || '使用者拒絕了這個動作。').slice(0, 4000) };
    if (ev.request.tool_name !== 'AskUserQuestion') log(this.host, allow === true && !READ_ONLY ? '核准' : '拒絕', ev.request.tool_name, JSON.stringify(input).slice(0, 300));
    this.write({ type: 'control_response', response: { subtype: 'success', request_id: id, response } });
  }

  op(m) {
    switch (m.op) {
      case 'hello': return this.hello(m.rid);
      case 'ping': return this.send({ r: 'pong' });
      case 'attach': {
        // after 之後的事件補送；緩衝已經丟掉一部分就老實說有缺
        if (m.epoch !== this.epoch) throw new Error('程序已經換了');
        this.live = true;
        const after = Number(m.after) || 0, first = this.buf[0]?.[0].seq ?? this.seq + 1;
        if (after + 1 < first) this.send({ r: 'gap' });
        for (const [rec] of this.buf) if (rec.seq > after) this.send(rec);
        return this.send({ r: 'ok', rid: m.rid });
      }
      case 'start': this.start(m); this.live = true; return this.send({ r: 'ok', rid: m.rid, epoch: this.epoch });
      case 'user': this.write({ type: 'user', message: { role: 'user', content: m.content } }); this.busy = true; return this.send({ r: 'ok', rid: m.rid });
      case 'perm': this.perm(m); return this.send({ r: 'ok', rid: m.rid });
      case 'interrupt': this.write({ type: 'control_request', request_id: crypto.randomUUID(), request: { subtype: 'interrupt' } }); return this.send({ r: 'ok', rid: m.rid });
      case 'stop': {      // 等真的結束才回，接著 start 才不會撞到還沒退的程序
        const proc = this.proc;
        if (!proc) return this.send({ r: 'ok', rid: m.rid });
        const t = setTimeout(() => proc.kill('SIGKILL'), 8000);
        proc.once('exit', () => { clearTimeout(t); this.send({ r: 'ok', rid: m.rid }); });
        proc.kill('SIGTERM'); return;
      }
      case 'sessions': return this.send({ r: 'ok', rid: m.rid, sessions: listSessions() });
      case 'transcript': if (!UUID.test(m.sessionId || '')) throw new Error('session id 格式不對'); return this.send({ r: 'ok', rid: m.rid, items: transcript(m.sessionId) });
      case 'put': {
        const name = path.basename(String(m.name || '')).replace(/[^A-Za-z0-9._-]/g, '').replace(/^\.+/, '');
        if (!name) throw new Error('檔名不對');
        fs.mkdirSync(UPLOADS, { recursive: true, mode: 0o700 });
        const full = path.join(UPLOADS, `${this.host}-${name}`);
        fs.writeFileSync(full, Buffer.from(String(m.data || ''), 'base64'), { mode: 0o600 });
        return this.send({ r: 'ok', rid: m.rid, path: full });
      }
      default: throw new Error(`不認得的操作 ${m.op}`);
    }
  }

  accept(sock) {
    this.sock?.destroy();          // 新連線取代舊的（筆電睡醒後舊通道可能還半開著）
    this.sock = sock; this.live = false; this.detachedAt = null;
    log(this.host, '連線');
    sock.setEncoding('utf8');
    let acc = '';
    sock.on('data', d => {
      acc += d;
      if (acc.length > LINE_MAX) { log(this.host, '單行太長，斷線'); return sock.destroy(); }
      let i;
      while ((i = acc.indexOf('\n')) >= 0) {
        const line = acc.slice(0, i); acc = acc.slice(i + 1);
        let m; try { m = JSON.parse(line); } catch { continue; }
        if (this.sock !== sock) return;
        try { this.op(m); } catch (e) { this.send({ r: 'err', rid: m.rid, error: e.message, code: e.code }); }
      }
    });
    sock.on('error', () => {});
    sock.on('close', () => { if (this.sock === sock) { this.sock = null; this.detachedAt = Date.now(); log(this.host, '斷線', this.proc ? '（claude 照跑）' : ''); } });
  }
}

const slots = new Map();
fs.mkdirSync(RUN, { recursive: true, mode: 0o700 });
fs.chmodSync(RUN, 0o700);
process.umask(0o077);
for (const host of cfg.hosts || []) {
  if (!/^[A-Za-z0-9_-]+$/.test(host)) { console.error('主機代號不對', host); process.exit(1); }
  const slot = new Slot(host); slots.set(host, slot);
  const p = path.join(RUN, `${host}.sock`);
  fs.rmSync(p, { force: true });
  net.createServer(s => slot.accept(s)).listen(p, () => log('listening', p));
}
setInterval(() => {
  for (const s of slots.values()) if (s.proc && !s.sock && !s.busy && !s.pending.size && s.detachedAt && Date.now() - s.detachedAt > IDLE_STOP_MS) { log(s.host, '閒置收掉 claude'); s.proc.kill('SIGTERM'); }
}, 60000).unref();
function bye() { for (const s of slots.values()) s.proc?.kill('SIGTERM'); setTimeout(() => process.exit(0), 800); }
process.on('SIGTERM', bye); process.on('SIGINT', bye);
