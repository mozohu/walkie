// 補標點模組：核對「不改字」、逾時、程序死掉、輪替。用假模型，不連網。用法：node test/punct.test.mjs
import assert from 'node:assert/strict';
import { EventEmitter } from 'node:events';
import { PassThrough } from 'node:stream';
import { checked, Punctuator } from '../punct.mjs';

const same = [['好你先測試', '好，你先測試。'], ['要3.5版還是open AI的', '要3.5版，還是open AI的？'], ['改 log 檔 好嗎', '改 log 檔，好嗎？'], ['今天 天氣好', '今天，天氣好。'], ['選a-b那個', '選a-b那個。']];
for (const [raw, out] of same) assert.equal(checked(raw, out), out, raw);
const bad = [['段具弄對', '斷句弄對。'], ['紅色藍色', '紅色。'], ['那個那個好', '那個好。'], ['你好', '你好嗎？'], ['A卷', 'a卷。'], ['open AI好', 'openAI好。'], ['版本3.5', '版本35。'],
  ['好', '好'], ['好', ''], ['好', null], ['好', '好。\n說明'], ['說好', '「說好」。'], ['一二', '二一。'], ['8月', '八月。']];
for (const [raw, out] of bad) assert.equal(checked(raw, out), null, `${raw} → ${out}`);

let spawned = 0;
function fake(reply) {
  return () => {
    spawned++;
    const p = new EventEmitter(); p.stdin = new PassThrough(); p.stdout = new PassThrough(); p.stderr = new PassThrough();
    p.kill = () => p.emit('exit'); let buf = '';
    p.stdin.on('data', d => { buf += d; let i; while ((i = buf.indexOf('\n')) >= 0) { const m = JSON.parse(buf.slice(0, i)); buf = buf.slice(i + 1); reply(m.message.content[0].text.replace(/<\/?語音>/g, ''), r => p.stdout.write(JSON.stringify({ type: 'result', ...r }) + '\n'), p); } });
    return p;
  };
}
const ok = (t, say) => say({ result: t + '。' });
let P = new Punctuator(fake(ok), { maxTurns: 6 });
for (let i = 0; i < 20; i++) assert.equal(await P.run('第' + i + '句話', 500), '第' + i + '句話。');
assert.ok(spawned > 2, '到上限會換新的程序'); P.close();
P = new Punctuator(fake(ok));
assert.deepEqual(await Promise.all(['一句話', '二句話', '三句話'].map(t => P.run(t, 500))), ['一句話。', '二句話。', '三句話。'], '同時來不會對錯句'); P.close();
// 逾時：準時放棄；晚到的輸出不會算到下一句頭上；連續三次就暫停、立刻回
P = new Punctuator(fake((t, say) => { if (t === '好了嗎') ok(t, say); else setTimeout(() => ok(t, say), t === '慢慢的話' ? 300 : 0); }));
let t0 = Date.now(); assert.equal(await P.run('慢慢的話', 100), null); assert.ok(Date.now() - t0 < 200); assert.equal(P.lastFail, 'timeout');
assert.equal(await P.run('下一句話', 1000), '下一句話。');
for (let i = 0; i < 3; i++) await P.run('慢慢的話', 60);
t0 = Date.now(); assert.equal(await P.run('下一句話', 1000), null); assert.ok(Date.now() - t0 < 20); assert.equal(P.lastFail, 'paused'); P.close();
// 開機慢：開機中的逾時不算失敗、不暫停，同一個程序好了就能用；一直開不起來才換掉
spawned = 0; P = new Punctuator(fake((t, say) => setTimeout(() => ok(t, say), t === '好了嗎' ? 400 : 0)));
for (let i = 0; i < 4; i++) { assert.equal(await P.run('一句話', 60), null); assert.equal(P.lastFail, 'booting'); }
await new Promise(r => setTimeout(r, 300)); assert.equal(await P.run('一句話', 500), '一句話。'); assert.equal(spawned, 1); P.close();
spawned = 0; P = new Punctuator(fake(() => {}), { bootMs: 50 }); assert.equal(await P.run('一句話', 80), null); assert.equal(P.lastFail, 'boot'); await P.run('一句話', 80); assert.equal(spawned, 2); P.close();
// 模型回錯、程序死掉、開不起來：都回 null，不丟例外
P = new Punctuator(fake((t, say) => say({ is_error: true, result: '額度用完' }))); assert.equal(await P.run('一句話', 300), null); P.close();
P = new Punctuator(fake((t, say, p) => { if (t === '好了嗎') ok(t, say); else p.emit('exit'); })); assert.equal(await P.run('一句話', 300), null); assert.equal(await P.run('一句話', 300), null); P.close();
P = new Punctuator(() => { throw new Error('ENOENT'); }); assert.equal(await P.run('一句話', 300), null);
console.log('✅ punct.test 全過'); process.exit(0);
