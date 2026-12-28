# Security

English ・ [繁體中文](SECURITY.zh-TW.md)

## Know this first

Walkie hands "run an AI agent on this server" to a web page. **Anyone who can sign in can have an agent read and write files and run commands
as the Linux account that agent uses.** Treat Walkie as an SSH entry point.

## Protected by default

- **Google sign-in only, allow-listed accounts only.** Session cookies are HMAC-signed (14 days, HttpOnly, Secure, SameSite=Strict).
- **Listens on 127.0.0.1 only**; a reverse proxy makes it public. Without a sign-in configuration the server refuses to start.
- **The execution permission defaults to `ask`**: every file change and command waits for your approval on the page. Only an administrator can switch the whole host to `full`.
  Ordinary users can only do that for agents that run under **their own Linux account**.
- **The local Bearer token (`WEB_TOKEN`) works for direct local connections only**: the peer must be 127.0.0.1 or ::1, with no proxy headers.
  That is why your reverse proxy **must send `X-Real-IP`** (see `deploy/nginx.example.conf`).
- **AI credentials don't pass through your sign-in to Walkie.** Subscription logins live in each home directory (`~/.claude/`, `~/.codex/`); Walkie starts the official CLIs.
- The key centre stores only the SHA-256 of a key; the plain text is shown once. Removing an owner from the allow-list disables their keys immediately.
- **Rate limits** (in memory, reset by a restart):

  | What | Limit |
  |---|---|
  | Failed Google sign-ins | 10 per IP in 10 minutes |
  | Injection API with a missing or rejected key | 30 per IP in 10 minutes |
  | Injection API, accepted key | `INJECT_PER_MIN` per key and minute (default 120) |
  | External apps over OAuth | `OAUTH_SENDS_PER_10MIN` per connection in 10 minutes (default 20) |

- Reachable without signing in: the page itself, icons, manifest, service worker, `/api/version`, `/api/config` (Google client ID),
  `POST /share` (an explanation page) and `/healthz` (only `{"ok":true}` through a proxy). `/api/inject` needs a key.
  `/api/notify`, `/keys/*` and Bearer requests are accepted from direct local connections only.
- **OAuth connections (`OAUTH_REDIRECTS`, off by default).** Once enabled, `/oauth/register`, `/oauth/token`, `/oauth/revoke` and two `/.well-known/` documents need no sign-in.
  Anyone can register an app; impersonation is stopped by the callback allow-list (exact match), PKCE and the consent page. List only apps you trust and
  **never approve a connection you didn't just start yourself**. An approved app can only message the agents you ticked, and reads replies only if you ticked that too,
  which means handing that text to another company. An external app can be misled by what it reads, so think twice before giving it an agent with full permissions.
- **The service account doesn't follow symlinks in other people's home directories.** Files are opened with `O_NOFOLLOW` and the real path is checked. The root helpers behave the same way.
- Push subscription URLs are limited to browser vendors' push services (add your own with `PUSH_ENDPOINT_HOSTS`), so the server can't be used to reach your internal network.
  **Off-site images** in replies don't load until tapped.

## Up to you

1. **One subscription per person.** Sharing the service account's subscription with a team breaks both vendors' terms.
2. **Use `full` only on a machine that is yours alone.** It means "whoever is on the page can do anything on this host without asking".
3. **Give every user their own Linux account** (INSTALL.md, step 9) and set the service account's home directory to 750.
4. **`secrets.env` must be mode 600**, and `data/` belongs in no repository or public place: it holds push keys, settings and conversations.
5. List only your own domain as an authorised JavaScript origin of the Google OAuth client.
6. Prefer a dedicated subdomain. XSS in another service on the same origin could call Walkie's API as the signed-in user.

## Known limitations

- **`ask` is not a security boundary for users whose agent runs as the service account**: they approve their own requests. Such a user is equivalent to the service account.
- **"Direct local connection" includes every Linux account on the host.** A colleague with a shell can read the full `/healthz` and call `/keys/verify`.
- **There is no rate limit on ordinary signed-in requests.** A signed-in user can keep the machine busy. Add `limit_req` in nginx if that matters to you.
- **The optional voice judge sends short pieces of text to a third party.** It is on only if you set `JUDGE_API_KEY`; the default endpoint is Vercel AI Gateway.
  With background routing turned on, the same service also receives messages with recognisable secrets masked; masking is best effort.
- The content security policy still allows inline scripts (`'unsafe-inline'`).
- **Agent on your laptop**: if the service account on the server is compromised, the attacker can talk to the Claude on your laptop and press "approve".
  The connector defaults to `permissionMode: auto`; set it to `default` if that worries you.
- Another site can pre-fill the input box through `/share`. Nothing is sent automatically; look before you send.
- Sessions are stateless. Signing out clears the cookie in that browser, but one device can't be revoked remotely. Changing `SESSION_SECRET` signs everybody out.
- An injection key's `agentId` is a label. The key reaches every agent its owner can see, by design (see [API.md](API.md)).
- An agent can be misled by content it reads (prompt injection). Approval prompts and separate Linux accounts limit the damage; they don't prevent it.

## Reporting a vulnerability

Please **don't** open a public issue. Use **Security → Report a vulnerability** on the GitHub repository (private) and include steps to reproduce.
