// 子程序 PATH 測試：agent 要找得到家目錄 ~/bin、~/.local/bin 的指令
//   node test/child_path_test.mjs
// 從 server.mjs 抽出 childEnv() 單獨跑，不啟動服務。
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const src = fs.readFileSync(path.join(ROOT, 'server.mjs'), 'utf8');
const m = src.match(/function childEnv\(home\) \{[\s\S]*?\n\}\n/);
const lb = src.match(/\/\/ ── login-env begin[\s\S]*?\/\/ ── login-env end/);
if (!m || !lb) { console.log('FAIL 找不到 childEnv／login-env 區塊'); process.exit(1); }

let pass = 0, fail = 0;
const ok = (c, name) => { if (c) { pass++; console.log('ok  ', name); } else { fail++; console.log('FAIL', name); } };
const run = (envIn, home, homedir = '/nonexist-homedir') => {
  const ctx = { fs, path, spawnSync, os: { homedir: () => homedir }, process: { env: envIn } };
  vm.runInNewContext(lb[0] + '\n' + m[0] + '\nresult = childEnv(home);', Object.assign(ctx, { home }));
  return ctx.result;
};

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'aw-path-'));
const hA = path.join(tmp, 'a'); fs.mkdirSync(path.join(hA, 'bin'), { recursive: true }); fs.mkdirSync(path.join(hA, '.local', 'bin'), { recursive: true });
const hB = path.join(tmp, 'b'); fs.mkdirSync(hB);
const base = '/usr/local/bin:/usr/bin:/bin';

let e = run({ PATH: base, HOME: '/nonexist' }, hA);
ok(e.PATH === `${hA}/bin:${hA}/.local/bin:${base}`, '綁定家目錄的 bin、.local/bin 放最前面');
ok(e.HOME === hA, 'HOME 換成綁定家目錄');

e = run({ PATH: `${hA}/.local/bin:${base}`, HOME: hA }, null);
ok(e.PATH === `${hA}/bin:${hA}/.local/bin:${base}`, '沒指定家目錄用服務 HOME；已在 PATH 的不重複加');

e = run({ PATH: base, HOME: hA }, hB);
ok(e.PATH === base, '家目錄沒有 bin 目錄就不加（也不帶服務帳號的）');

e = run({ PATH: base, HOME: hA, WEB_TOKEN: 'x', TMUX: 'y' }, hA);
ok(!('WEB_TOKEN' in e) && !('TMUX' in e), '原本要拿掉的變數照樣拿掉');

// ── AGENT_LOGIN_ENV：假的登入 shell（印 marker 後 env -0），模擬 ~/.profile 設的變數
const fakeSh = path.join(tmp, 'fake-login-sh');
fs.writeFileSync(fakeSh, `#!/bin/sh
echo "MOTD 歡迎"
export PATH=/opt/login/bin:/run/user/1000/fnm_multishells/123_456/bin:/usr/bin
export AWS_REGION=login-region PERL5LIB=/opt/perl WEB_TOKEN=leak SHLVL=9 KEEP=login
eval "$2"
`, { mode: 0o755 });
const lenv = { PATH: base, SHELL: fakeSh, AGENT_LOGIN_ENV: '1', KEEP: 'service' };
e = run({ ...lenv }, hA, hA);
ok(e.AWS_REGION === 'login-region' && e.PERL5LIB === '/opt/perl', '開 AGENT_LOGIN_ENV：帶上登入 shell 的變數');
ok(e.KEEP === 'service', '服務本身已有的變數不被登入 shell 蓋掉');
ok(!('WEB_TOKEN' in e) && e.SHLVL === undefined, '機密與 shell 雜項不帶');
ok(e.PATH === `${hA}/bin:${hA}/.local/bin:/opt/login/bin:/usr/bin:/usr/local/bin:/bin`, '登入 PATH 在前、服務 PATH 補後面、fnm 暫時目錄拿掉、~/bin 補最前');
e = run({ ...lenv }, hB, hA);
ok(e.AWS_REGION === undefined, '家目錄不是服務帳號的 agent 不帶服務帳號的登入環境');
e = run({ ...lenv, AGENT_LOGIN_ENV: '' }, hA, hA);
ok(e.AWS_REGION === undefined, '沒開 AGENT_LOGIN_ENV 就不帶');

fs.rmSync(tmp, { recursive: true, force: true });
console.log(`${pass} 過／${fail} 不過`);
process.exit(fail ? 1 : 0);
