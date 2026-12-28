# Walkie API

English ・ [繁體中文](API.zh-TW.md)

For other programs: **injection** (send a message into an agent) and **notifications** (push to a user's phone).
The `/api/*` routes the page itself uses are internal and may change with any version.

## Injection (`/api/inject`)

Sends text into an agent's session with a key from the key centre instead of a Google sign-in. The effect is the same as pressing Send on the page:
a working agent gets it in the current turn, an idle one starts a new turn. It can be called from other machines through your HTTPS address.

**Getting a key**: admin page → Keys → issue one with the service "conversation injection" (`agent-inject`) and an owner. The plain text is shown once.

```bash
curl -X POST https://walkie.example.com/api/inject \
  -H "Authorization: Bearer $WALKIE_KEY" -H 'Content-Type: application/json' \
  -d '{"session":"claude","text":"Please look at today'"'"'s deployment log","from":"cron"}'
# → {"ok":true,"session":"claude","name":"Claude Code","status":"working","injected":true}
```

| Method | Path | |
|---|---|---|
| `GET` | `/api/inject/sessions` | Sessions this key can reach (id, name, provider, status) and the default one |
| `POST` | `/api/inject` | `{ "session"?, "text", "from"?, "conversation"? }`. Without `session`: the one set when the key was issued. Without `conversation`: the agent's current main conversation; an unknown one gives 404 |
| `GET` | `/api/inject/waiting` | Everything that needs the owner, with reasons; same calculation as the page. `count`, `items[]` (`no`, `title`, `why`, `conversations[]` with `session`, `conversation`, `kind`, `why`, `text`) and `notes` (ticket services that couldn't be read; if present, don't report "nothing"). `kind` is `question`, `approval`, `goal`, `text`, `stopped` or `ticket`. Own, local agents only |
| `GET` | `/api/inject/reply?session=&message_id=` | Scoped certificates only. `status`: `working`, `done` (with `reply`), `waiting_for_owner`, `failed`, or `mixed` (shared a turn with someone else's message; no content) |

- **Who can be reached**: agents the key's owner can see; anything else is `404`. Removing the owner from the allow-list disables the key.
- **Errors**: `401` (missing or unknown key, `revoked`, `expired`, `wrong_service`, `owner_disabled`), `404` (session not visible), `413` (longer than `INJECT_MAX_CHARS`, default 8000),
  `429` (too many agents running, or the rate limit, which adds `Retry-After`: `INJECT_PER_MIN` per key and minute, default 120; rejected keys 30 per IP in 10 minutes),
  `503` (the agent couldn't be started or written to; the message was **not** delivered). Allow 60 seconds before timing out.
- **No de-duplication.** A timeout doesn't mean the message was lost; check before sending again.
- **The source shown on the page is the verified identity** of the key or certificate. `from` is filled in by the caller and only logged; put explanations into `text`.
- Calls are recorded in the usage log (without content) and the key audit.
- **Background routing (per account, off by default)**: messages without a conversation go to a background conversation of that source instead of the main one. The response adds
  `"background": true`, `"conversation"` and possibly `conversation_created`. When all slots are busy the message is queued (`{"ok":true,"queued":true,"status":"queued"}`; don't resend) until 200 are waiting, then `429`.
  With "automatic routing" on as well, a message may go to the ticket it is about; pass `ticket` to be certain.

### Optional fields for agents working together

An agent's child process knows itself through `AGENT_WEB_SESSION` and `AGENT_WEB_CONVERSATION`. These only work for agents of the key's own account.

| Field | Effect |
|---|---|
| `"reply_to": { "session", "conversation" }` | Which conversation this was sent from; it shows "waiting for another agent" meanwhile. With `"wait": true` it keeps waiting until the other side sends a message |
| `"short": "name"` | Short name for a newly opened background conversation (up to 10 full-width or 20 half-width characters; no ids, paths or URLs). Later: `"short": { "conversation", "name" }` without `text` |
| `"model": "opus"` | Model for that conversation, with `ticket` or `conversation`. To change it later: `"model": { "conversation", "value" }`; an empty value resets it. Applied after the current turn |
| `"park": { "conversation", "who", "what", "minutes"?, "card"? }` | Park own background work with a reason (6–400 characters). `who`: `owner`, `other` (`minutes` required, up to 3 days, then woken) or `site` (somebody has to be there in person) |
| `"answer": { "quote", "note"?, "question"? }` | With `conversation`, without `text`: the owner already answered elsewhere. The server looks the quote up in what the owner actually typed after the question appeared and passes on the whole original. Not found: `422`. With several open questions, `question` must quote at least 6 characters of the right one |
| `"answer": { "stale": true, "question", "note"? }` | Withdraw an outdated question, stating that the owner did not answer. Only after the owner has seen that conversation, or when its ticket is closed; otherwise `409` |
| `"goal": { "conversation", "draft": { "goal", "done", "may", "ask", "limits"? } }` | Propose a long-term goal. Takes effect only when the owner approves it on the page |
| `"goal": { "conversation", "report": { "n", "proof", "ok"? } }` | Report completion condition *n* as met, with evidence |
| `"report": [{ "conversation", "quote", "successor"? }]` | Main conversation only: mark finished background work as reported. `quote` must be in a reply the owner can see, so put it in the last reply of the turn. Failed work needs a `successor` |
| `"close": ["<conversation>"]` | Main conversation only: tidy away reported work after the owner has replied. Refused for anything running, queued, waiting or changed since. Ticket conversations need a closed ticket (`TODO_AUD`, `TODO_SUBJECT`). Nothing is deleted |

**`card`** (required for `who: "owner"` when `ASK_CARD=1`): the owner sees one line, so missing or overlong fields give `422` instead of being cut.
`title` what to do (10), `effect` what happens otherwise (18), `advice` your recommendation or `none` (18), `risk` (`none`, `delete`, `secret`, `money`, `release`, `access`),
`scope` what is being agreed to (14; required for sensitive things). Optional: `options` (2–4, 6 each), `urgent` (`deadline`, `service`, `money`), `link` (https, allowed hosts only).
Numbers are maximum widths: full-width characters count 1, half-width 0.5. Sensitive items need two taps.

**Approval cards can never be answered through the API** (`403`). Only the owner, on the page, can do that.

When the main conversation relays another conversation's question with Claude's question tool, set `metadata.source` to that conversation's id (`c-xxxxxxxx`, or `<session>/c-xxxxxxxx`, comma-separated).
The owner answers once and the answer goes to the source too. If you aren't sure it is the same question, leave it out.

### Certificates (optional)

If you run your own certificate authority, provide a `cert-auth.mjs` client (exporting `identity` and `createPep`; see `server.mjs`). Agents can then sign short-lived identity tokens and send them as `Authorization: Bearer`.
`session` is required, because a certificate isn't bound to an agent.

| Setting | Meaning |
|---|---|
| `CERT_SERVICE`, `INJECT_CERT_OWNER` | This service's identity; whose agents certificates can reach |
| `INJECT_REQUIRE_CERT=1` | Certificates only: static keys get `401`, even while the authority is unreachable |
| `INJECT_CERT_SCOPES=agent:bot=<agent id>` | Limit a certificate to certain agents (`+` between agents, commas between certificates). It may then read replies to its own messages |
| `INJECT_CERT_OWNER_SCOPES=agent:caller=other@example.com` | Reach into another account; must also be listed in `INJECT_CERT_SCOPES` |
| `INJECT_REMOTE_CALLERS=agent:caller=<laptop agent id>` | Agents on laptops accept no injection unless listed here. Offline: `503` |

A malformed value stops the server from starting.

## External apps over OAuth (`/mcp`, optional)

For AI apps that only support OAuth. To them Walkie is a remote MCP server (Streamable HTTP) at `<PUBLIC_URL>mcp`, and its own authorization server with dynamic registration.

**Enable**: set `PUBLIC_URL` and `OAUTH_REDIRECTS` (allowed callback URLs, comma-separated, exact match). On a sub-path the proxy must also forward two `/.well-known/` paths at the domain root
(see `deploy/nginx.example.conf`). Otherwise all these paths are 404.

**Connect**: add the MCP address in the app → sign in with Google → tick the agents → approve. Only administrators can approve. Disconnect under "connected apps" in the menu.

| Tool | |
|---|---|
| `list_agents` | The agents ticked (id, name, status) |
| `send_message` | `{agent, text}`; returns a `message_id` if reading replies was allowed |
| `get_reply` | `{agent, message_id}`; only if "read replies to these messages" was ticked (off by default) |

- Messages are marked as coming from an external app, not from the owner. At most `OAUTH_SENDS_PER_10MIN` per connection in 10 minutes (default 20).
- Replies: `done` (up to 20,000 characters), `working` (waits up to 20 seconds; ask again, don't resend), `waiting_for_owner`, `failed`, `mixed`, `not_found`.
- Agents on laptops are excluded unless their connector is `"readOnly": true`.
- If an app asks for a client id, register once at `/oauth/register` (`client_name`, `redirect_uris`) and paste the `client_id`; it isn't a secret.
- Public clients with PKCE S256 only. Access tokens last 1 hour; refresh tokens 90 days, rotated on use, and reuse of an old one revokes the connection.

## Notifications (`/api/notify`)

**Direct local connections only**, with the `WEB_TOKEN` from `secrets.env`.

```bash
curl -X POST http://127.0.0.1:3960/api/notify \
  -H "Authorization: Bearer $WEB_TOKEN" -H 'X-Agent-Web: 1' -H 'Content-Type: application/json' \
  -d '{"title":"Backup finished","body":"3.2 GB in 4 minutes","to":"you@example.com","tag":"backup","source":"backup-script"}'
# → {"id":"…","devices":2,"sent":2,"failed":0,"removed":0}
```

| Field | |
|---|---|
| `title`, `body` | The push carries the first 400 characters; the full text stays in the notification list |
| `to` | Address or array of addresses; default: all administrators |
| `url` | Opened when tapped |
| `tag` | A newer notification with the same tag replaces the older one on the phone |
| `source` | Shown in the list |
| `level` | With `PUSH_TIERS=1`: `ask` and `fail` are pushed, `requested` is always pushed, `info` (default) is only listed. The response then adds `listed` and `held` (kept for after the quiet hours) |

Signed-in users can clear their own: `POST /api/notifications/clear` (`{"before": ms}`) returns an `undo` value, valid for 20 seconds at `POST /api/notifications/restore`.

## Checking keys (`/keys/verify`)

Other services on the same host can use Walkie's key centre. **Direct local connections only**; no token.

```bash
curl -X POST http://127.0.0.1:3960/keys/verify -H 'Content-Type: application/json' -d '{"token":"mk_alice_…","service":"kb"}'
# → {"known":true,"ok":true,"keyId":"…","agentId":"alice","owner":"alice@example.com","role":"agent","services":["kb"]}
# known but refused: {"known":true,"ok":false,"reason":"revoked|expired|wrong_service|owner_disabled"}; unknown: {"known":false}
```

Register service names in `KEY_SERVICES` first, so they can be ticked when issuing a key.
