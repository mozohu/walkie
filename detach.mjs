// 獨立於網頁服務的 agent 程序。
// 以前 agent 是 server.mjs 的子程序、用 pipe 收發，服務一重啟就全斷。這裡改成：
//   輸入＝FIFO（程序自己也開著讀寫兩端，所以服務不在時不會讀到 EOF）
//   輸出＝直接寫檔（服務只是讀檔的人，記著讀到第幾個位元組 offset；只算讀完整行的）
// 服務關機時把 info()（pid、啟動時間、檔名、offset）連同那一串的狀態存起來、不殺程序；
// 起來後 claim() 核對 pid 與啟動時間，從 offset 接著讀——不漏、不重複。
// 沒有常駐的中間程序；檔案都在 <DATA_DIR>/run（0700／0600），不開 socket、不開埠。
// 用法與介面刻意貼近 ChildProcess：pid、kill()、stdin.write()、on('exit')；另有 on('line')。
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { EventEmitter } from 'node:events';
import { spawn, execFile, execFileSync } from 'node:child_process';

export const VERSION = 1;
const CHUNK = 256 * 1024, PUNCH_EVERY = 8 * 1024 * 1024;

// 程序的啟動時間（/proc/<pid>/stat 第 22 欄）：pid 會被重用，要兩個都對才是同一個程序。不在或已是殭屍＝null
export function startTime(pid) {
  try {
    const s = fs.readFileSync(`/proc/${pid}/stat`, 'utf8'), f = s.slice(s.lastIndexOf(')') + 2).split(' ');
    return f[0] === 'Z' ? null : f[19];
  } catch { return null; }
}
const readJson = f => { try { return JSON.parse(fs.readFileSync(f, 'utf8')); } catch { return null; } };
const writeJson = (f, o) => { const t = `${f}.tmp`; fs.writeFileSync(t, JSON.stringify(o), { mode: 0o600 }); fs.renameSync(t, f); };
const rm = f => { try { fs.unlinkSync(f); } catch {} };

export class Detached extends EventEmitter {
  constructor(base, files, offset = 0) {
    super();
    this.base = base; this.files = files; this.offset = offset; this.punched = offset;
    this.buf = Buffer.alloc(0); this.done = false; this.reading = false; this.killSig = null;
    this.outFd = fs.openSync(files.out, 'r');
    // 寫端也用讀寫模式開：不會卡在 open，程序不在了寫入也不會收到 EPIPE（結束另外偵測）
    this.sock = new net.Socket({ fd: fs.openSync(files.in, fs.constants.O_RDWR | fs.constants.O_NONBLOCK), readable: false, writable: true });
    this.sock.on('error', () => {});
    this.stdin = { write: s => this.sock.write(s), on() {} };
  }
  get pending() { return this.sock.writableLength; }      // 還沒寫進 FIFO 的位元組數
  info() { return { v: VERSION, pid: this.pid, start: this.start, files: this.files, offset: this.offset }; }

  // 開始讀輸出。接回來的（adopt）要等呼叫端把狀態還原好才叫
  begin() {
    if (this.watcher || this.done) return this;
    try { this.watcher = fs.watch(this.files.out, () => this.read()); this.watcher.on('error', () => {}); } catch {}
    this.timer = setInterval(() => { this.read(); if (!this.child && startTime(this.pid) !== this.start) this.finish(null, this.killSig); }, this.child ? 250 : 500);
    this.timer.unref();
    this.read();
    return this;
  }
  read() {
    if (this.reading || this.paused || this.outFd == null) return;
    this.reading = true;
    try {
      for (;;) {
        const b = Buffer.allocUnsafe(CHUNK), n = fs.readSync(this.outFd, b, 0, CHUNK, this.offset + this.buf.length);
        if (n <= 0) break;
        this.buf = this.buf.length ? Buffer.concat([this.buf, b.subarray(0, n)]) : b.subarray(0, n);
        let i;
        while (!this.paused && (i = this.buf.indexOf(10)) >= 0) {
          const line = this.buf.toString('utf8', 0, i);
          this.buf = this.buf.subarray(i + 1); this.offset += i + 1;
          try { this.emit('line', line); } catch (e) { this.emit('fault', e); }
        }
        if (this.paused) break;
      }
    } catch (e) { this.emit('fault', e); }
    finally { this.reading = false; }
  }
  // 讀過的部分把磁碟空間還回去（檔案長度與位置都不變）。主要對話的程序會活很多天，不這樣檔案只增不減
  punch() {
    if (this.offset - this.punched < PUNCH_EVERY) return;
    const len = this.offset - (this.offset % 4096); this.punched = this.offset;
    execFile('fallocate', ['-p', '-o', '0', '-l', String(len), this.files.out], () => {});
  }
  errTail(n = 2000) {
    try { const s = fs.statSync(this.files.err).size, fd = fs.openSync(this.files.err, 'r'), b = Buffer.alloc(Math.min(n, s)); fs.readSync(fd, b, 0, b.length, Math.max(0, s - n)); fs.closeSync(fd); return b.toString('utf8'); }
    catch { return ''; }
  }
  kill(sig = 'SIGTERM') {
    if (this.done) return false;
    this.killSig = sig;
    try { return this.child ? this.child.kill(sig) : process.kill(this.pid, sig); } catch { return false; }
  }
  finish(code, signal) {
    if (this.done) return;
    this.read();      // 結束前寫的最後幾行
    const err = this.errTail();
    this.done = true; this.close();
    for (const f of Object.values(this.files)) rm(f);
    if (readJson(`${this.base}.pid.json`)?.pid === this.pid) rm(`${this.base}.pid.json`);      // 同一串已經開了新的程序就不要動它的登記
    this.emit('exit', code, signal, err);
  }
  // 服務要關了：不再讀、不再寫，程序留著。回傳接回來需要的資料
  release() { this.paused = true; const i = this.info(); this.close(); return i; }
  close() {
    this.paused = true;
    clearInterval(this.timer); try { this.watcher?.close(); } catch {}
    try { if (this.outFd != null) fs.closeSync(this.outFd); } catch {} this.outFd = null;
    try { this.sock.destroy(); } catch {}
  }
}

// 開一個獨立的程序。base＝<DATA_DIR>/run/<agent>[.conversation-<id>]
export function start(base, cmd, args, { cwd, env }) {
  fs.mkdirSync(path.dirname(base), { recursive: true, mode: 0o700 });
  try { fs.chmodSync(path.dirname(base), 0o700); } catch {}      // 目錄早就在的話 mkdir 不會改它的權限
  reap(base);
  const tag = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const files = { in: `${base}.${tag}.in`, out: `${base}.${tag}.out`, err: `${base}.${tag}.err` };
  execFileSync('mkfifo', ['-m', '600', files.in]);
  const fds = [fs.openSync(files.in, fs.constants.O_RDWR), fs.openSync(files.out, 'a', 0o600), fs.openSync(files.err, 'a', 0o600)];
  const d = new Detached(base, files);
  // detached＝自己的 session：服務收到的訊號不會順便送到它
  const child = spawn(cmd, args, { cwd, env, stdio: fds, detached: true });
  for (const fd of fds) fs.closeSync(fd);
  d.child = child; d.pid = child.pid ?? null;
  child.on('error', e => { if (child.pid == null) { try { fs.appendFileSync(files.err, e.message); } catch {} d.finish(127, null); } });
  child.on('exit', (code, signal) => d.finish(code, signal));
  if (d.pid != null) { d.start = startTime(d.pid); writeJson(`${base}.pid.json`, { v: VERSION, pid: d.pid, start: d.start, files }); }
  return d.begin();
}

// 服務關機時存快照（state＝那一串自己要還原的東西）
export function handOff(d, state) { const i = d.release(); writeJson(`${d.base}.live.json`, { ...i, state }); }

// 開機：這個 base 有沒有還活著、而且留了快照的程序。有＝{ d, state }（還沒開始讀，還原完再 d.begin()）；
// 沒有（沒快照、版本不合、程序不在了）＝把登記的舊程序收掉、檔案清掉，回 null，呼叫端照「服務重啟過」處理
export function claim(base) {
  const live = readJson(`${base}.live.json`); rm(`${base}.live.json`);      // 快照只用一次：之後服務被直接殺掉，不能拿舊的位置再接一次
  if (live?.v === VERSION && live.pid && live.start && startTime(live.pid) === live.start && readJson(`${base}.pid.json`)?.pid === live.pid) {
    try {
      const d = new Detached(base, live.files, live.offset);
      d.pid = live.pid; d.start = live.start;
      return { d, state: live.state };
    } catch {}
  }
  reap(base);
  return null;
}
// 收掉這個 base 登記的程序與檔案
export function reap(base) {
  const p = readJson(`${base}.pid.json`);
  if (p?.pid && p.start && startTime(p.pid) === p.start) {
    try { process.kill(p.pid, 'SIGTERM'); } catch {}
    setTimeout(() => { if (startTime(p.pid) === p.start) try { process.kill(p.pid, 'SIGKILL'); } catch {} }, 2000).unref();
  }
  for (const f of [...Object.values(p?.files || {}), `${base}.pid.json`, `${base}.live.json`]) rm(f);
}
// 開機收尾：run 目錄裡沒有人認領的（agent 或對話已經不在）一律收掉。claimed＝還在用的 base
export function sweep(dir, claimed) {
  let names = []; try { names = fs.readdirSync(dir); } catch { return 0; }
  let n = 0;
  for (const f of names) if (f.endsWith('.pid.json')) { const base = path.join(dir, f.slice(0, -9)); if (!claimed.has(base)) { reap(base); n++; } }
  return n;
}
