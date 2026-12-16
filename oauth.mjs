// 讓外部 AI App（例如 Meta Muse）用 OAuth 連進來叫醒 agent：OAuth 2.1 授權伺服器＋MCP 端點（選用，預設關閉）。
//
// Walkie 自己當授權伺服器，「是誰」用既有的 Google 登入／單一登入判斷，Google 的用戶端密鑰不用給對方：
//   對方 App → POST /oauth/register（動態註冊）→ 使用者瀏覽器開 /oauth/authorize → 登入、勾 agent、按同意
//   → 帶一次性 code 回對方 → POST /oauth/token 換權杖 → 用權杖呼叫 POST /mcp
//
// 安全上的取捨：
//   - 回呼網址只收 OAUTH_REDIRECTS 列的（整串比對）。動態註冊人人可打，這份清單才是擋冒名 App 的關卡。
//   - 只收公開用戶端＋PKCE S256；code 2 分鐘、一次性，重用就連同已發的權杖一起撤銷。
//   - 權杖是亂數，磁碟上只存 sha256；access 1 小時、refresh 90 天且每次換新，舊的再出現＝外洩，整條連線撤銷。
//   - 每條連線只能叫醒同意時勾的 agent。回覆預設不給；同意時另外勾了才能讀，而且只有「它自己送的那則」的最後回覆。
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

const MIN = 60e3, HOUR = 60 * MIN, DAY = 24 * HOUR;
const CODE_TTL = 2 * MIN, ACCESS_TTL = HOUR, REFRESH_TTL = 90 * DAY;
const REUSE_GRACE = MIN;            // 對方沒收到回應而重試同一把 refresh，不當外洩
const MAX_CLIENTS = 500, UNUSED_CLIENT_TTL = 30 * DAY, MAX_GRANTS = 100;
const MCP_VERSIONS = ['2025-11-25', '2025-06-18', '2025-03-26', '2024-11-05'];
const SCOPE = 'mcp', MAX_REPLY = 20000;

const sha = s => crypto.createHash('sha256').update(String(s)).digest('hex');
const rnd = prefix => prefix + crypto.randomBytes(32).toString('base64url');
const clean = (s, n) => String(s ?? '').replace(/[\p{C}\p{Zl}\p{Zp}]+/gu, ' ').trim().slice(0, n);
export class OAuthError extends Error {
  constructor(code, desc, status = 400) { super(desc); this.code = code; this.status = status; }
}

export function createOAuth({ dataDir, publicUrl, redirects, log, isOwner, serverName = 'Walkie', now = Date.now,
  sendsPer10Min = 20, listAgents, sendMessage, readReply, replyWaitMs = 20e3, onEvent = () => {} }) {
  const issuer = String(publicUrl || '').replace(/\/+$/, '');
  if (!/^https?:\/\//.test(issuer)) throw new Error('OAuth 需要 PUBLIC_URL');
  const { origin, pathname } = new URL(issuer);
  const base = pathname === '/' ? '' : pathname;          // 例：/agent-web
  const resource = issuer + '/mcp';
  const allowed = new Set(redirects);
  if (!allowed.size) throw new Error('OAuth 需要 OAUTH_REDIRECTS');

  // ── 儲存（data/oauth.json，600）──
  const file = path.join(dataDir, 'oauth.json');
  let db = { clients: {}, grants: {} };
  if (fs.existsSync(file)) {
    const d = JSON.parse(fs.readFileSync(file, 'utf8'));      // 壞掉就讓啟動失敗，不要默默清空再覆寫
    db = { clients: d.clients || {}, grants: d.grants || {} };
  }
  function save() {
    const tmp = file + '.tmp';
    fs.writeFileSync(tmp, JSON.stringify(db, null, 1), { mode: 0o600 });
    fs.renameSync(tmp, file);
  }
  const codes = new Map();          // sha(code) → { …, exp, usedBy? }；只放記憶體，重啟就失效
  const hits = new Map();           // 呼叫次數（註冊用 ip、送訊息用連線 id）
  function overLimit(key, max, win = 10 * MIN) {
    const t = now();
    for (const [k, v] of hits) if (!v.some(x => t - x < 10 * MIN)) hits.delete(k);
    const v = (hits.get(key) || []).filter(x => t - x < win);
    if (v.length >= max) { hits.set(key, v); return true; }
    hits.set(key, [...v, t]);
    return false;
  }
  function prune() {
    const t = now(), used = new Set();
    for (const [id, g] of Object.entries(db.grants)) {
      g.access = g.access.filter(a => a.x > t);
      g.refresh = g.refresh.filter(r => r.x > t).slice(-50);
      if (!g.refresh.some(r => !r.used) && !g.access.length) delete db.grants[id]; else used.add(g.clientId);
    }
    for (const [id, c] of Object.entries(db.clients)) if (!used.has(id) && t - c.at > UNUSED_CLIENT_TTL) delete db.clients[id];
    for (const [k, c] of codes) if (c.exp <= t) codes.delete(k);
  }
  function dropGrant(id, why) {
    const g = db.grants[id];
    if (!g) return false;
    delete db.grants[id]; save();
    log('oauth 撤銷連線', id, JSON.stringify(g.name), why);
    onEvent({ act: 'revoke', email: g.email, app: g.name, why });
    return true;
  }

  // ── 探索文件 ──
  const asMeta = () => ({
    issuer, authorization_endpoint: issuer + '/oauth/authorize', token_endpoint: issuer + '/oauth/token',
    registration_endpoint: issuer + '/oauth/register', revocation_endpoint: issuer + '/oauth/revoke',
    response_types_supported: ['code'], response_modes_supported: ['query'],
    grant_types_supported: ['authorization_code', 'refresh_token'],
    code_challenge_methods_supported: ['S256'], token_endpoint_auth_methods_supported: ['none'],
    revocation_endpoint_auth_methods_supported: ['none'],
    scopes_supported: [SCOPE, 'offline_access'], authorization_response_iss_parameter_supported: true,
  });
  const prMeta = () => ({ resource, authorization_servers: [issuer], scopes_supported: [SCOPE], bearer_methods_supported: ['header'], resource_name: serverName });
  const prUrl = `${origin}/.well-known/oauth-protected-resource${base}/mcp`;
  const AS_PATHS = new Set(['/.well-known/oauth-authorization-server', '/.well-known/oauth-authorization-server' + base]);
  const PR_PATHS = new Set(['/.well-known/oauth-protected-resource', '/.well-known/oauth-protected-resource/mcp', `/.well-known/oauth-protected-resource${base}/mcp`]);

  // ── 動態註冊 ──
  function register(b, ip) {
    if (overLimit('reg:' + ip, 20) || overLimit('reg:*', 100)) throw new OAuthError('temporarily_unavailable', 'too many registrations', 429);
    const uris = Array.isArray(b?.redirect_uris) ? b.redirect_uris.map(String) : [];
    const name = clean(String(b?.client_name ?? '').replace(/[「」［］\[\]<>]/g, ''), 48) || 'App';   // 名稱會寫進給 agent 的來源標示，不讓它跳出引號
    const bad = uris.find(u => !allowed.has(u));
    if (!uris.length || uris.length > 10 || bad) {
      log('oauth 註冊拒絕', ip, JSON.stringify(name), '回呼網址不在清單', JSON.stringify(String(bad || '').slice(0, 300)));
      throw new OAuthError('invalid_redirect_uri', 'redirect_uri is not allowed on this server');
    }
    prune();
    const ids = Object.keys(db.clients);
    if (ids.length >= MAX_CLIENTS) {
      const used = new Set(Object.values(db.grants).map(g => g.clientId));
      const old = ids.filter(i => !used.has(i)).sort((x, y) => db.clients[x].at - db.clients[y].at)[0];
      if (!old) throw new OAuthError('temporarily_unavailable', 'too many clients', 503);
      delete db.clients[old];
    }
    const id = rnd('wc_');
    db.clients[id] = { name, redirects: [...new Set(uris)], at: now() };
    save();
    log('oauth 註冊', ip, JSON.stringify(name), id.slice(0, 10));
    return { client_id: id, client_id_issued_at: Math.floor(now() / 1000), client_name: name, redirect_uris: db.clients[id].redirects,
      grant_types: ['authorization_code', 'refresh_token'], response_types: ['code'], token_endpoint_auth_method: 'none', scope: SCOPE };
  }

  // ── 授權請求（同意頁顯示前、按同意時各驗一次；任何一項不對都只顯示錯誤，不導回對方）──
  const okResource = r => !r || [resource, issuer].includes(String(r).replace(/\/+$/, ''));
  function checkRequest(q) {
    const c = Object.hasOwn(db.clients, String(q.client_id)) ? db.clients[q.client_id] : null;
    if (!c) throw new OAuthError('invalid_client', '這個 App 沒有註冊，請回 App 重新連線');
    const uri = String(q.redirect_uri || '');
    if (!c.redirects.includes(uri) || !allowed.has(uri)) throw new OAuthError('invalid_redirect_uri', '回呼網址不對');
    if (q.response_type !== 'code') throw new OAuthError('unsupported_response_type', '連線參數不對');
    if (q.code_challenge_method !== 'S256' || !/^[A-Za-z0-9_-]{43}$/.test(q.code_challenge || '')) throw new OAuthError('invalid_request', '連線參數不對');
    if (!okResource(q.resource)) { log('oauth resource 不對', JSON.stringify(String(q.resource).slice(0, 300))); throw new OAuthError('invalid_target', '連線參數不對'); }
    return { client: c, uri };
  }
  const back = (uri, params) => { const u = new URL(uri); for (const [k, v] of Object.entries(params)) if (v != null && v !== '') u.searchParams.set(k, v); return u.href; };
  function describe(q) { const { client, uri } = checkRequest(q); return { app: client.name, host: new URL(uri).host }; }
  function approve(q, email, agentIds, replies = false) {
    const { client, uri } = checkRequest(q);
    if (!isOwner(email)) throw new OAuthError('access_denied', '只有管理員能用', 403);
    if (!agentIds.length) throw new OAuthError('invalid_request', '至少選一個 agent');
    prune();
    if (Object.keys(db.grants).length >= MAX_GRANTS) throw new OAuthError('temporarily_unavailable', '連線太多，請先中斷不用的', 503);
    const code = rnd('wcode_');
    codes.set(sha(code), { clientId: q.client_id, name: client.name, uri, challenge: q.code_challenge, email, agents: agentIds, replies, exp: now() + CODE_TTL });
    log('oauth 同意', email, JSON.stringify(client.name), agentIds.join(','), replies ? '可讀回覆' : '');
    onEvent({ act: 'approve', email, app: client.name, agents: agentIds, replies });
    return back(uri, { code, state: q.state, iss: issuer });
  }
  function deny(q) { const { uri } = checkRequest(q); return back(uri, { error: 'access_denied', state: q.state, iss: issuer }); }

  // ── 權杖 ──
  function issue(id) {
    const g = db.grants[id], t = now();
    const at = rnd('wat_'), rt = rnd('wrt_');
    g.access = [...g.access.filter(a => a.x > t), { h: sha(at), x: t + ACCESS_TTL }].slice(-20);
    g.refresh.push({ h: sha(rt), x: t + REFRESH_TTL });
    g.last = t;
    prune(); save();
    return { access_token: at, token_type: 'Bearer', expires_in: ACCESS_TTL / 1000, refresh_token: rt, scope: SCOPE };
  }
  function token(f) {
    if (!okResource(f.resource)) { log('oauth resource 不對', JSON.stringify(String(f.resource).slice(0, 300))); throw new OAuthError('invalid_target', 'unknown resource'); }
    if (f.grant_type === 'authorization_code') {
      const k = sha(f.code || ''), c = codes.get(k);
      if (!c || c.exp <= now()) throw new OAuthError('invalid_grant', 'code is invalid or expired');
      if (c.usedBy) { if (c.usedBy !== '-') dropGrant(c.usedBy, '授權碼重複使用'); throw new OAuthError('invalid_grant', 'code already used'); }
      c.usedBy = '-';                                         // 不管成不成功，一個 code 只能試一次
      const v = String(f.code_verifier || '');
      const good = c.clientId === f.client_id && (f.redirect_uri == null || f.redirect_uri === c.uri) && /^[A-Za-z0-9._~-]{43,128}$/.test(v)
        && crypto.createHash('sha256').update(v).digest('base64url') === c.challenge;
      if (!good) throw new OAuthError('invalid_grant', 'client_id, redirect_uri or code_verifier does not match');
      if (!isOwner(c.email)) throw new OAuthError('invalid_grant', 'account is no longer allowed');
      for (const [id, g] of Object.entries(db.grants)) if (g.clientId === c.clientId && g.email === c.email) dropGrant(id, '同一個 App 重新連線');
      const id = crypto.randomBytes(8).toString('hex');
      db.grants[id] = { clientId: c.clientId, name: c.name, host: new URL(c.uri).host, email: c.email, agents: c.agents, replies: c.replies, at: now(), last: now(), access: [], refresh: [] };
      c.usedBy = id;
      log('oauth 連線建立', id, c.email, JSON.stringify(c.name));
      return issue(id);
    }
    if (f.grant_type === 'refresh_token') {
      const h = sha(f.refresh_token || ''), t = now();
      for (const [id, g] of Object.entries(db.grants)) {
        const r = g.refresh.find(x => x.h === h);
        if (!r) continue;
        if (r.x <= t || (f.client_id && f.client_id !== g.clientId)) break;
        if (!isOwner(g.email)) { dropGrant(id, '帳號已沒有權限'); break; }
        if (r.used && t - r.used > REUSE_GRACE) { dropGrant(id, 'refresh token 重複使用'); break; }
        r.used ||= t;
        return issue(id);
      }
      throw new OAuthError('invalid_grant', 'refresh token is invalid, expired or revoked');
    }
    throw new OAuthError('unsupported_grant_type', 'unsupported grant_type');
  }
  function verify(tok) {
    const h = sha(tok), t = now();
    for (const [id, g] of Object.entries(db.grants)) {
      if (!g.access.some(a => a.h === h && a.x > t)) continue;
      if (!isOwner(g.email)) { dropGrant(id, '帳號已沒有權限'); return null; }
      if (t - g.last > MIN) { g.last = t; save(); }
      return { id, name: g.name, email: g.email, agents: g.agents, replies: g.replies === true };
    }
    return null;
  }
  function revokeToken(tok) {
    const h = sha(tok || '');
    for (const [id, g] of Object.entries(db.grants)) if (g.access.some(a => a.h === h) || g.refresh.some(r => r.h === h)) return dropGrant(id, '對方 App 中斷');
    return false;
  }
  const grants = email => { prune(); return Object.entries(db.grants).filter(([, g]) => g.email === email)
    .map(([id, g]) => ({ id, app: g.name, host: g.host, agents: g.agents, replies: g.replies === true, at: g.at, last: g.last })).sort((a, b) => b.at - a.at); };
  const revokeGrant = (id, email) => Object.hasOwn(db.grants, id) && db.grants[id].email === email && dropGrant(id, '使用者中斷');

  // ── MCP（streamable HTTP，無狀態，一問一答回 JSON）──
  const str = description => ({ type: 'string', description });
  const tools = g => [
    { name: 'list_agents', title: 'List agents', description: 'List the AI agents this connection may wake up, with id, display name and current status.',
      inputSchema: { type: 'object', properties: {}, additionalProperties: false }, annotations: { readOnlyHint: true, openWorldHint: false } },
    { name: 'send_message', title: 'Send a message to an agent',
      description: 'Wake up one agent by sending it a text message. It starts working (or takes the message into its current task). Do not resend if a call times out. ' + (g.replies
        ? 'Returns a message_id right away; call get_reply with it to read the answer.'
        : 'Delivery only: the agent\'s reply is NOT available here, the owner reads it in ' + serverName + '.'),
      inputSchema: { type: 'object', required: ['agent', 'text'], additionalProperties: false, properties: { agent: str('Agent id from list_agents'), text: str('The message, in plain text') } },
      annotations: { readOnlyHint: false, destructiveHint: true, idempotentHint: false, openWorldHint: false } },
    ...(g.replies ? [{ name: 'get_reply', title: 'Get the reply to a message',
      description: 'Read the agent\'s final answer to a message you sent with send_message. Waits up to about 20 seconds. If status is "working", the agent is still busy (tasks can take minutes): call again later instead of resending the message.',
      inputSchema: { type: 'object', required: ['agent', 'message_id'], additionalProperties: false, properties: { agent: str('Agent id the message was sent to'), message_id: str('message_id returned by send_message') } },
      annotations: { readOnlyHint: true, openWorldHint: false } }] : []),
  ];
  const REPLY_HINT = {
    working: 'The agent is still working. Call get_reply again later.',
    waiting_for_owner: `The agent is waiting for the owner to answer or approve something in ${serverName}.`,
    mixed: `The agent handled this together with other messages, so the reply can only be read in ${serverName}.`,
    failed: `The agent did not finish this task. The owner can see details in ${serverName}.`,
    not_found: 'No such message on this connection.',
  };
  const text = (s, isError = false) => ({ content: [{ type: 'text', text: typeof s === 'string' ? s : JSON.stringify(s) }], ...(isError ? { isError } : {}) });
  async function callTool(g, name, a = {}) {
    if (name === 'list_agents') return text({ agents: listAgents(g) });
    if (name === 'get_reply' && g.replies) {
      if (typeof a.agent !== 'string' || typeof a.message_id !== 'string' || !listAgents(g).some(x => x.id === a.agent)) return text(REPLY_HINT.not_found, true);
      if (overLimit('read:' + g.id, 120)) return text('too many requests, try again in 10 minutes', true);
      let r;
      for (const until = now() + replyWaitMs; ; await new Promise(ok => setTimeout(ok, 500))) {
        r = readReply(g, a.agent, a.message_id);
        if (r.status !== 'working' || now() >= until) break;
      }
      if (r.status === 'done') {
        const full = r.reply, cut = full.length > MAX_REPLY;
        log('oauth 讀回覆', g.id, a.agent, `${full.length} 字`);
        onEvent({ act: 'read', email: g.email, app: g.name, agent: a.agent, chars: full.length });
        return text({ status: 'done', reply: cut ? full.slice(0, MAX_REPLY) : full, ...(cut ? { truncated: true } : {}) });
      }
      return text({ status: r.status, hint: REPLY_HINT[r.status] }, r.status === 'not_found');
    }
    if (name !== 'send_message') return null;
    const msg = typeof a.text === 'string' ? a.text.trim() : '';
    if (typeof a.agent !== 'string' || !msg) return text('agent and text are required', true);
    if (!listAgents(g).some(x => x.id === a.agent)) return text('no such agent; call list_agents', true);
    if (overLimit('send:' + g.id, sendsPer10Min)) return text('too many messages, try again in 10 minutes', true);
    const r = await sendMessage(g, a.agent, msg);
    return text(r.body, r.status !== 200);
  }
  async function mcp(g, m) {
    const ok = result => ({ jsonrpc: '2.0', id: m.id, result });
    const err = (code, message) => ({ jsonrpc: '2.0', id: m?.id ?? null, error: { code, message } });
    if (!m || typeof m !== 'object' || Array.isArray(m) || m.jsonrpc !== '2.0' || typeof m.method !== 'string') return err(-32600, 'invalid request');
    if (m.id === undefined || m.id === null) return null;         // 通知：不回內容
    switch (m.method) {
      case 'initialize': return ok({ protocolVersion: MCP_VERSIONS.includes(m.params?.protocolVersion) ? m.params.protocolVersion : MCP_VERSIONS[0],
        capabilities: { tools: {} }, serverInfo: { name: serverName, version: '1.0.0' },
        instructions: 'Use list_agents to see which agents you may contact, then send_message to wake one up. ' + (g.replies ? 'Then use get_reply to read its answer.' : 'Replies are not returned.') });
      case 'ping': return ok({});
      case 'tools/list': return ok({ tools: tools(g) });
      case 'tools/call': { const r = await callTool(g, m.params?.name, m.params?.arguments || {}); return r ? ok(r) : err(-32602, 'unknown tool'); }
      default: return err(-32601, 'method not found');
    }
  }

  // ── HTTP ──
  const reply = (res, code, obj, head = {}) => { res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store', ...head }); res.end(obj == null ? undefined : JSON.stringify(obj)); };
  const raw = (req, max) => new Promise((ok, no) => {
    let n = 0; const b = [];
    req.on('data', c => { n += c.length; if (n > max) { no(new OAuthError('invalid_request', 'body too large', 413)); req.resume(); } else b.push(c); });
    req.on('end', () => ok(Buffer.concat(b).toString('utf8'))); req.on('error', no);
  });
  const json = s => { try { return JSON.parse(s); } catch { throw new OAuthError('invalid_request', 'body is not valid JSON'); } };
  const form = (req, s) => /application\/json/i.test(req.headers['content-type'] || '') ? (json(s) || {}) : Object.fromEntries(new URLSearchParams(s));
  // 處理了回 true；不是這個模組的路徑回 false（/oauth/authorize 是網頁，由 server.mjs 送）
  async function handle(req, res, p, ip) {
    const get = req.method === 'GET' || req.method === 'HEAD';
    if (get && AS_PATHS.has(p)) { reply(res, 200, asMeta()); return true; }
    if (get && PR_PATHS.has(p)) { reply(res, 200, prMeta()); return true; }
    if (p === '/mcp') {
      const h = req.headers.authorization || '';
      const g = /^Bearer /i.test(h) ? verify(h.slice(7).trim()) : null;
      if (!g) { req.resume(); reply(res, 401, { error: h ? 'invalid_token' : 'unauthorized' }, { 'WWW-Authenticate': `Bearer ${h ? 'error="invalid_token", ' : ''}resource_metadata="${prUrl}", scope="${SCOPE}"` }); return true; }
      if (req.method !== 'POST') { req.resume(); reply(res, 405, { error: 'method not allowed' }, { Allow: 'POST' }); return true; }
      let m;
      try { m = JSON.parse(await raw(req, 64 * 1024)); }
      catch (e) { reply(res, e.status || 400, { jsonrpc: '2.0', id: null, error: { code: -32700, message: e.status ? e.message : 'parse error' } }); return true; }
      const r = await mcp(g, m);
      if (r) reply(res, r.error?.code === -32600 ? 400 : 200, r); else { res.writeHead(202); res.end(); }
      return true;
    }
    if (!['/oauth/register', '/oauth/token', '/oauth/revoke'].includes(p)) return false;
    if (req.method !== 'POST') { req.resume(); reply(res, 405, { error: 'invalid_request' }, { Allow: 'POST' }); return true; }
    try {
      const s = await raw(req, 16 * 1024);
      if (p === '/oauth/register') reply(res, 201, register(json(s), ip));
      else if (p === '/oauth/token') reply(res, 200, token(form(req, s)), { Pragma: 'no-cache' });
      else { revokeToken(form(req, s).token); reply(res, 200, {}); }
    } catch (e) {
      if (!(e instanceof OAuthError)) throw e;
      if (p === '/oauth/token') log('oauth 換權杖失敗', ip, e.code, e.message);
      reply(res, e.status, { error: e.code, error_description: e.message });
    }
    return true;
  }
  return { handle, describe, approve, deny, grants, revokeGrant, issuer, resource };
}
