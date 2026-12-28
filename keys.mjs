// 金鑰中心
// - 金鑰 <PREFIX>_<agentId>_<32 hex>，只存 sha256，明文只在發行時回傳一次。
// - 每把金鑰綁可用服務與角色（agent／readonly／admin）、擁有者（agent-web 帳號 email）、到期日。
// - 擁有者不在帳號清單（被管理介面拿掉）→ 一律不放行：停用成員一次關掉他所有金鑰。
// - 查驗：verify(token, service) → { known, ok, reason, keyId, agentId, name, owner, role, services }。
//   known:false＝中心不認得；known:true, ok:false＝認得但不放行（撤銷／過期／服務不符／擁有者停用），呼叫端一律拒絕。
// - 稽核：data/key-audit.jsonl（保留 90 天）。只有管理員本人（Google 登入）能發行／撤銷／修改，任何金鑰都不能管金鑰。
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { terr } from './i18n.mjs';

// 預設沒有外部服務（對話注入 agent-inject 由 server.mjs 固定併進來）；
// 本機有其他服務要用金鑰查驗時，用環境變數 KEY_SERVICES（JSON：[{"name":"kb","label":"知識庫：查詢"}, …]）登記
export const DEFAULT_SERVICES = [];
export const ROLES = ['agent', 'readonly', 'admin'];
const RESERVED = new Set(['system', 'admin', 'root', (() => { try { return os.userInfo().username; } catch { return 'root'; } })()]);   // 服務帳號名也保留
export const sha256 = s => crypto.createHash('sha256').update(String(s)).digest('hex');

export function createKeyStore({ dataDir, prefix = 'mk', services = DEFAULT_SERVICES, isActiveOwner = () => true, log = () => {} }) {
  const SERVICE_NAMES = services.map(s => s.name);
  const file = path.join(dataDir, 'keys.json');
  const auditFile = path.join(dataDir, 'key-audit.jsonl');
  let keys = [];
  try { keys = JSON.parse(fs.readFileSync(file, 'utf8')); } catch {}
  const byHash = () => new Map(keys.map(k => [k.hash, k]));
  let index = byHash();
  let dirtyUse = false;
  const save = () => { const tmp = `${file}.tmp-${process.pid}`; fs.writeFileSync(tmp, JSON.stringify(keys, null, 1), { mode: 0o600 }); fs.renameSync(tmp, file); index = byHash(); };
  let lastUnknownAudit = 0;
  const audit = ev => { try { fs.appendFileSync(auditFile, JSON.stringify({ ts: Date.now(), ...ev }) + '\n', { mode: 0o600 }); } catch (e) { log('key audit 寫入失敗', e.message); } };
  // 90 天以前的稽核清掉（啟動時與每天一次）
  const prune = () => {
    try {
      const cut = Date.now() - 90 * 86400000;
      const lines = fs.readFileSync(auditFile, 'utf8').split('\n').filter(l => { try { return JSON.parse(l).ts >= cut; } catch { return false; } });
      fs.writeFileSync(auditFile, lines.length ? lines.join('\n') + '\n' : '', { mode: 0o600 });
    } catch {}
  };
  prune(); setInterval(prune, 86400000).unref();
  // 使用次數／最後使用時間：每 30 秒寫一次檔，不在每次查驗都寫
  setInterval(() => { if (dirtyUse) { dirtyUse = false; try { save(); } catch {} } }, 30000).unref();

  const view = k => ({ id: k.id, prefix: k.prefix, agentId: k.agentId, name: k.name, owner: k.owner, purpose: k.purpose, services: k.services,
    role: k.role, enabled: k.enabled, source: k.source || 'issued', expiresAt: k.expiresAt, createdAt: k.createdAt, createdBy: k.createdBy, revokedAt: k.revokedAt,
    revokedBy: k.revokedBy, lastUsedAt: k.lastUsedAt, lastUsedService: k.lastUsedService, useCount: k.useCount || 0,
    ownerActive: !k.owner || isActiveOwner(k.owner) });
  const check = ({ agentId, services, role }) => {
    if (!/^[a-z0-9-]{1,24}$/.test(agentId || '')) throw new Error('agentId 只能用小寫英數與 -（最多 24 字）');
    if (RESERVED.has(agentId)) throw terr('agentId「{0}」是保留字', [agentId]);
    if (!services?.length) throw new Error('至少要選一個服務');
    const bad = services.filter(s => !SERVICE_NAMES.includes(s));
    if (bad.length) throw terr('沒有這個服務：{0}', [bad.join(', ')]);
    if (!ROLES.includes(role)) throw terr('角色只能是 {0}', [ROLES.join('／')]);
  };
  return {
    services,
    list: () => keys.map(view).sort((a, b) => (b.enabled - a.enabled) || (b.createdAt - a.createdAt)),
    audit: ({ keyId, limit = 200 } = {}) => {
      let lines = []; try { lines = fs.readFileSync(auditFile, 'utf8').split('\n').filter(Boolean); } catch {}
      const out = [];
      for (let i = lines.length - 1; i >= 0 && out.length < Math.min(limit, 1000); i--) {
        try { const e = JSON.parse(lines[i]); if (!keyId || e.keyId === keyId) out.push(e); } catch {}
      }
      return out;
    },
    issue({ agentId, name = '', owner = '', purpose = '', services, role = 'agent', expiresAt = null }, by) {
      agentId = String(agentId || '').toLowerCase();
      check({ agentId, services, role });
      if (owner && !isActiveOwner(owner)) throw terr('擁有者 {0} 不在帳號清單', [owner]);
      const key = `${prefix}_${agentId}_${crypto.randomBytes(16).toString('hex')}`;
      const k = { id: crypto.randomUUID(), hash: sha256(key), prefix: key.slice(0, prefix.length + agentId.length + 6), agentId, name, owner: String(owner || '').toLowerCase(),
        purpose, services: [...new Set(services)], role, enabled: true, expiresAt: expiresAt ? Number(expiresAt) : null,
        createdAt: Date.now(), createdBy: by, revokedAt: null, revokedBy: '', lastUsedAt: null, lastUsedService: '', useCount: 0 };
      keys.push(k); save();
      audit({ keyId: k.id, agentId, result: 'admin:issue', caller: by, note: k.services.join(',') });
      return { key, apiKey: view(k) };
    },
    // 匯入既有的金鑰（例如從別的金鑰管理系統搬過來的明文金鑰）：只存雜湊；同一把已經在就不重複建（冪等）
    importToken({ token, agentId, name = '', owner = '', purpose = '', services, role = 'agent', expiresAt = null, enabled = true, source = 'import', createdAt = null }, by) {
      if (!token || String(token).length < 16) throw new Error('金鑰太短');
      agentId = String(agentId || '').toLowerCase();
      check({ agentId, services, role });
      const hash = sha256(token);
      const ex = keys.find(k => k.hash === hash);
      if (ex) return { apiKey: view(ex), created: false };
      const k = { id: crypto.randomUUID(), hash, prefix: String(token).slice(0, 12), agentId, name, owner: String(owner || '').toLowerCase(), purpose,
        services: [...new Set(services)], role, enabled: Boolean(enabled), expiresAt: expiresAt ? Number(expiresAt) : null, source,
        createdAt: createdAt ? Number(createdAt) : Date.now(), createdBy: by, revokedAt: enabled ? null : Date.now(), revokedBy: enabled ? '' : 'import',
        lastUsedAt: null, lastUsedService: '', useCount: 0 };
      keys.push(k); save();
      audit({ keyId: k.id, agentId, result: 'admin:import', caller: by, note: source });
      return { apiKey: view(k), created: true };
    },
    setEnabled(id, enabled, by) {
      const k = keys.find(x => x.id === id); if (!k) throw new Error('找不到這把金鑰');
      Object.assign(k, enabled ? { enabled: true, revokedAt: null, revokedBy: '' } : { enabled: false, revokedAt: Date.now(), revokedBy: by });
      save(); audit({ keyId: k.id, agentId: k.agentId, result: enabled ? 'admin:enable' : 'admin:revoke', caller: by });
      return view(k);
    },
    update(id, patch, by) {
      const k = keys.find(x => x.id === id); if (!k) throw new Error('找不到這把金鑰');
      const next = { ...k };
      for (const f of ['name', 'purpose']) if (patch[f] != null) next[f] = String(patch[f]);
      if (patch.role != null) next.role = patch.role;
      if (patch.owner != null) {   // 改擁有者：只能是帳號清單裡的人，或空的（不綁）
        const o = String(patch.owner).trim().toLowerCase();
        if (o && !isActiveOwner(o)) throw terr('擁有者 {0} 不在帳號清單', [o]);
        next.owner = o;
      }
      if (patch.services) next.services = [...new Set(patch.services)];
      if (patch.expiresAt !== undefined) next.expiresAt = patch.expiresAt ? Number(patch.expiresAt) : null;
      check(next);
      Object.assign(k, next); save();
      audit({ keyId: k.id, agentId: k.agentId, result: 'admin:update', caller: by, note: Object.keys(patch).join(',') });
      return view(k);
    },
    // 查驗（給本機其他服務：知識庫等）
    verify(token, service, caller = '') {
      if (!token) return { known: false };
      const k = index.get(sha256(token));
      if (!k) {
        if (String(token).startsWith(prefix + '_') && Date.now() - lastUnknownAudit > 10000) { lastUnknownAudit = Date.now(); audit({ service, result: 'unknown', caller, note: String(token).slice(0, prefix.length + 8) }); }   //未登入也能觸發，限速
        return { known: false };
      }
      let reason = null;
      if (!k.enabled) reason = 'revoked';
      else if (k.expiresAt && k.expiresAt < Date.now()) reason = 'expired';
      else if (k.owner && !isActiveOwner(k.owner)) reason = 'owner_disabled';
      else if (service && !k.services.includes(service)) reason = 'wrong_service';
      audit({ keyId: k.id, agentId: k.agentId, service, result: reason || 'ok', caller });
      if (reason) return { known: true, ok: false, reason, agentId: k.agentId };
      k.lastUsedAt = Date.now(); k.lastUsedService = service || ''; k.useCount = (k.useCount || 0) + 1; dirtyUse = true;
      return { known: true, ok: true, keyId: k.id, agentId: k.agentId, name: k.name || k.agentId, owner: k.owner, role: k.role, services: k.services };
    },
  };
}
