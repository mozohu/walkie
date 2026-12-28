// agent-web ↔ 筆電連接器（connector/connector.mjs）的連線。
// socket 由筆電 ssh -R 帶過來，放在只有服務帳號進得去的目錄（700）；永遠保持一條連線，斷了就重連。
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';

export const REMOTE_DIR = process.env.AGENT_WEB_REMOTE_DIR || path.join(os.homedir(), '.config', 'agent-web', 'remote');
const PING_MS = Number(process.env.REMOTE_PING_MS || 20000), DEAD_MS = PING_MS * 2.2;
const RETRY_MIN = 2000, RETRY_MAX = 15000;

export class RemoteLink {
  constructor(name, on) {
    this.file = path.join(REMOTE_DIR, `${name}.sock`);
    this.on = on;                 // { up(hello), down(), event(seq, ev), gap() }
    this.sock = null; this.up = false; this.closed = false;
    this.rid = 0; this.waits = new Map(); this.retry = RETRY_MIN;
    this.connect();
  }
  connect() {
    if (this.closed) return;
    const st = (() => { try { return fs.statSync(REMOTE_DIR); } catch { return null; } })();
    if (!st || !fs.existsSync(this.file)) return this.again();
    if ((st.mode & 0o077) || st.uid !== process.getuid()) { console.error(`${REMOTE_DIR} 權限不是 700 或不是自己的，拒絕連線`); return this.again(); }
    const s = net.connect(this.file);
    this.sock = s; s.setEncoding('utf8');
    let acc = ''; this.last = Date.now();
    const hb = setInterval(() => {
      if (Date.now() - this.last > DEAD_MS) return s.destroy();
      if (this.up) this.write({ op: 'ping' });
    }, PING_MS / 2);
    // 舊通道殘留時連得上但沒人回：10 秒沒 hello 就斷
    s.on('connect', () => this.call('hello', {}, 10000)
      .then(async h => { this.retry = RETRY_MIN; this.up = true; await this.on.up(h); })
      .catch(e => { console.error('remote hello', e.message); s.destroy(); }));
    s.on('data', d => {
      this.last = Date.now(); acc += d;
      const lines = acc.split('\n'); acc = lines.pop();
      for (const l of lines) { let m; try { m = JSON.parse(l); } catch { continue; } try { this.onMsg(m); } catch (e) { console.error('remote event', e.stack); } }
    });
    s.on('error', () => {});
    s.on('close', () => {
      clearInterval(hb);
      if (this.sock !== s) return;
      const was = this.up; this.sock = null; this.up = false;
      for (const w of this.waits.values()) w.rej(new Error('筆電連線中斷'));
      this.waits.clear();
      if (was && !this.closed) this.on.down();
      this.again();
    });
  }
  again() { if (this.closed) return; setTimeout(() => this.connect(), this.retry).unref(); this.retry = Math.min(this.retry * 1.5, RETRY_MAX); }
  onMsg(m) {
    if (m.r === 'ev') return this.on.event(m.seq, m.ev);
    if (m.r === 'gap' && !m.rid) return this.on.gap();
    const w = m.rid && this.waits.get(m.rid);
    if (!w) return;
    this.waits.delete(m.rid); clearTimeout(w.t);
    if (m.r === 'err') w.rej(Object.assign(new Error(m.error), { code: m.code })); else w.res(m);
  }
  write(o) { if (this.sock && !this.sock.destroyed) this.sock.write(JSON.stringify(o) + '\n'); }
  call(op, args = {}, ms = 20000) {
    if (!this.sock || this.sock.destroyed) return Promise.reject(new Error('筆電上的 agent 不在線（筆電關機、睡眠或斷網）'));
    const rid = ++this.rid;
    return new Promise((res, rej) => {
      const t = setTimeout(() => { this.waits.delete(rid); rej(new Error('筆電沒有回應')); }, ms);
      this.waits.set(rid, { res, rej, t });
      this.write({ op, rid, ...args });
    });
  }
  close() { this.closed = true; this.sock?.destroy(); }
}
