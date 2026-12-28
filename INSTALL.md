# Installing Walkie

English ・ [繁體中文](INSTALL.zh-TW.md)

From an empty Linux server to signing in on your phone and talking to an agent. Follow the steps in order; skip what is marked optional.

```
phone / browser ──HTTPS──▶ nginx (your domain) ──▶ Walkie (127.0.0.1:3960, Node)
                                                     │  one child process per agent
                                                     ├─▶ claude (Claude Code CLI, your Claude subscription)
                                                     └─▶ codex  (Codex CLI, your ChatGPT subscription)
```

> ⚠️ **Read [SECURITY.md](SECURITY.md) first.** Whoever can sign in can run commands on this server, as the service account or as their own Linux account.

## 1. Requirements

| | |
|---|---|
| OS | Linux with systemd (runs on Ubuntu 22.04 and 24.04) |
| Node.js | **20.6 or newer** (22 recommended). No `npm install`; there are no dependencies |
| Tools | `git`, `python3`, `curl`, `openssl` |
| AI CLI | At least one of [Claude Code](https://docs.claude.com/en/docs/claude-code) and [Codex CLI](https://github.com/openai/codex) |
| Subscription | Claude Pro/Max or ChatGPT Plus/Pro. **One subscription per person** |
| Domain | Pointing at this server, with an HTTPS certificate (Let's Encrypt is fine) |
| Google account | To create the OAuth client used for signing in (free) |

## 2. Service account and CLI login

Walkie runs as an ordinary Linux account, called `walkie` below; your own account works too. **Don't use root.**

```bash
sudo adduser walkie
sudo -iu walkie
curl -fsSL https://claude.ai/install.sh | bash     # Claude Code, official installer
claude auth login                                  # sign in to your subscription in a browser
claude -p "Reply with OK only"                     # check: prints OK
# Codex (optional), after installing it as its documentation describes
codex login --device-auth
codex login status
```

Logins are stored in this account's home directory (`~/.claude/`, `~/.codex/`). You can also sign in later on the page: menu at the top right → subscription login.

## 3. Get the code

```bash
git clone https://github.com/mozohu/walkie.git ~/agent-web
cd ~/agent-web
node --version               # v20.6 or newer
```

The examples use `~/agent-web`, the program's internal name.

## 4. Google OAuth client

Walkie accepts Google sign-in only, and only for accounts on your list.

1. Open the [Google Cloud Console](https://console.cloud.google.com/) and pick or create a project.
2. Configure the OAuth consent screen (user type "External"). If only a few people will use it, add their addresses as test users; no review needed.
3. Credentials → Create credentials → OAuth client ID → application type **Web application**.
4. Under "Authorised JavaScript origins" enter the **origin** of your address (`https://walkie.example.com`, no path). No redirect URI is needed.
5. Copy the client ID (`xxxx.apps.googleusercontent.com`).

## 5. Configuration

```bash
cd ~/agent-web
cp examples/secrets.example.env secrets.env && chmod 600 secrets.env
cp examples/users.example.json users.json
```

**`secrets.env`**: every setting is explained in the file. The minimum:

```ini
GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com
SESSION_SECRET=<output of: openssl rand -hex 32>
USERS_FILE=users.json
PUBLIC_URL=https://walkie.example.com/
```

**`users.json`**: who may sign in, with which home directory and agents. Remove the example people.

```json
[
  { "email": "you@example.com", "home": "/home/walkie",
    "agents": [ { "id": "claude", "name": "Claude Code", "provider": "claude", "bin": "/home/walkie/.local/bin/claude" } ] }
]
```

- `email`: a Google account. **The first person on the list is the administrator** (or set `ADMIN_EMAILS`).
- `home`: the home directory this person's agents use. On your own, that is the service account's. To let colleagues use **their own Linux accounts**, see step 9.
- Optional: `role: "viewer"` (may look at the admin pages but not change anything), `groups` (step 9).
- Fields of an agent:

  | Field | Meaning |
  |---|---|
  | `id` | Required. Letters, digits, `-`, `_`; unique on this host |
  | `name` | Required. Shown on the page |
  | `provider` | Required. `claude` or `codex` |
  | `bin` | Full path of the CLI (`command -v claude`); otherwise looked up on the PATH |
  | `cwd` | Working directory, relative to the home directory (default: the home directory) |
  | `model` | Defaults to what the subscription uses |
  | `permission` | `ask` or `full`, overrides the host setting. Only an administrator may set `full` for agents running as the service account |
  | `memory`, `memoryDir` | New Codex conversations load Claude's memory index and `CLAUDE.md` from the home directory. `memory: false` turns that off; `memoryDir` picks another directory |
  | `features` | Codex `--enable` list (default `["default_mode_request_user_input"]`; without it Codex can't show question cards) |
  | `extraArgs` | Array of extra CLI arguments |
  | `remote` | Agent on a laptop (step 10); `bin` and `cwd` are not needed then |

> **Two ways to change accounts.** Edits to `users.json` take effect after a restart. Changes on the page (admin → accounts) apply at once and are saved to `data/users.json`,
> **which wins from then on**: later edits to `users.json` are ignored. The file also appears when a user renames an agent, changes its permission or adds one.

**Permissions** default to `ask`: every file change and command shows a card. If the host is yours alone, you can switch it to full from the menu, or with `AGENT_PERMISSION=full`.

**Name and icon** (optional): `APP_NAME`, and your own icon set:

```bash
sudo apt install python3-pil fonts-dejavu-core
python3 tools/mkicons.py myhost '#0e2a47' '#14b8a6' '#ffffff' M    # name, background, bubble, letter colour, letter
# then ICON_SET=myhost in secrets.env
```

If the app is already installed on phones when you change the icon, raise `ICON_V` in `server.mjs` by one.

## 6. Run it once, then hand it to systemd

```bash
cd ~/agent-web
node --env-file=secrets.env server.mjs
# in another terminal:
curl -s http://127.0.0.1:3960/healthz      # {"ok":true,"agents":[{"id":"claude","status":"stopped"}]}
```

Don't load the file with `. ./secrets.env`: the shell mangles values with spaces or JSON.

If it refuses to start (messages are in Chinese):

| Message contains | Cause |
|---|---|
| `GOOGLE_CLIENT_ID／SESSION_SECRET … 拒絕啟動` | `secrets.env` not filled in or not read; the secret needs at least 32 characters |
| `WEB_TOKEN 太短` | `WEB_TOKEN` needs at least 16 characters; leave it empty if unused |
| `帳號清單是空的或讀不到` | Wrong `USERS_FILE` path, invalid JSON, or an empty list |
| `跳過 <email>：家目錄 … 不存在` | That home directory doesn't exist, so the account was skipped |

Then stop it with Ctrl-C and install the service:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/agent-web.service.example ~/.config/systemd/user/agent-web.service
command -v node                             # not in /usr/local/bin or /usr/bin? add its directory to PATH in the unit
nano ~/.config/systemd/user/agent-web.service
systemctl --user daemon-reload
systemctl --user enable --now agent-web
sudo loginctl enable-linger walkie          # keep running when nobody is logged in
journalctl --user -u agent-web -f
```

## 7. nginx and HTTPS

Use [`deploy/nginx.example.conf`](deploy/nginx.example.conf), either as a whole server or as a sub-path.
**`X-Real-IP` is mandatory**, buffering must be off, and the upload limit should be 48m.

```bash
sudo apt install nginx certbot python3-certbot-nginx
sudo certbot --nginx -d walkie.example.com
sudo nginx -t && sudo systemctl reload nginx
curl -s https://walkie.example.com/healthz  # through the proxy: only {"ok":true}
```

For a sub-path, include it in `PUBLIC_URL` and send `X-Forwarded-Prefix`. A dedicated subdomain is safer (see SECURITY.md).

## 8. First sign-in

- [ ] Sign in with a listed Google account, in Chrome or Safari. Google blocks sign-in inside in-app browsers (LINE, Facebook, …).
- [ ] Your agent has a tab. Say hello and get an answer.
- [ ] The menu shows your 5-hour and weekly usage.
- [ ] The admin pages open.
- [ ] Install to the home screen, turn on notifications and send a test. On an iPhone, install first.
- [ ] A Google account that isn't on the list is turned away.

## 9. Several users, each with their own Linux account (optional)

Each person's agents run as **their own Linux account with their own subscription** and can't read the service account's files. Run once as root:

```bash
cd ~walkie/agent-web
sudo AGENT_WEB_USER=walkie sh deploy/run-as-setup.sh alice bob
```

This creates the group `agentweb-users` and the accounts (locked password, home 750), installs `/usr/local/lib/agent-web/{launch,groups,ssh-log}` with a sudoers rule
limited to those programs, and installs shared `/usr/local/bin/claude` and `codex`. It can be run again; `AW_UPGRADE=1` updates the CLIs.
Locations can be changed with `AGENT_WEB_GROUPS_DIR` (default `/srv/agent-web/groups`), `AGENT_WEB_TEAM_DIR` (shared `CLAUDE.md`, default `/srv/agent-web`)
and `AGENT_WEB_KEY_FILE` (must match `KEY_HOME_FILE`).

Then add the person on the admin page: `"home": "/home/alice"`, agent `bin` `/usr/local/bin/claude`. They connect their own subscription from the menu,
and can add an SSH public key there too.

## 10. An agent on your laptop (optional)

Walkie can drive Claude Code **on your own computer**. The computer opens a reverse SSH tunnel to the server, so credentials never leave it.

1. The computer must reach the service account with `ssh <host>` and no password. Clone this repository to `~/agent-web` there too.
2. Create `~/.config/agent-web-connector/config.json`:

   ```json
   { "bin": "/home/me/.local/bin/claude", "cwd": "/home/me/projects", "permissionMode": "auto",
     "hosts": ["walkie-host"], "remoteName": "laptop" }
   ```

   | Field | Meaning |
   |---|---|
   | `bin`, `cwd` | The `claude` program and working directory on the computer |
   | `hosts` | Hosts from `~/.ssh/config`; one tunnel and one separate Claude each |
   | `remoteName` | Socket name on the server (default `laptop`); must match the agent's `remote` |
   | `permissionMode` | `auto` (default), `default`, `acceptEdits` or `plan`. `bypassPermissions` is refused |
   | `model`, `addDirs` | Optional: model, further directories it may access |
   | `uploads` | Where attachments go (default `agent-web-uploads` in the home directory) |
   | `readOnly` | `true`: only read and search tools, limited to `cwd` and `addDirs`, no access to `.env`, keys or `.git`. Required before exposing it to an external app |
   | `appendSystemPrompt`, `denyRead` | Optional: extra instructions; more paths that must not be read |
   | `idleStopMin` | Stop Claude after this many idle, disconnected minutes (default 60); the conversation is kept |

3. `cp connector/*.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now agent-web-connector agent-web-tunnel@walkie-host`
4. On the server, add an agent to **the administrator's own account**: `{ "id": "laptop", "name": "My laptop", "provider": "claude", "remote": "laptop" }`.
   Only that person, signed in with Google, can use it.

To run a second connector, copy both services and set `AWC_CONFIG` (another configuration) and `AWC_RUN` (another socket directory), with a different `remoteName`.

## 11. Updating

```bash
cd ~/agent-web
deploy/restart-when-idle.sh 1800 -- git pull --ff-only
```

This waits until every agent is idle, then swaps the files and restarts. **Don't pull first and restart later**: pages opened in between get a new front end with an old back end.

To restart without interrupting work in progress, set `AW_HANDOFF=1` and `KillMode=process` in the unit.

## 12. Data and backup

Back up `secrets.env`, `users.json` and `data/`. In `data/`:

| File | Contents |
|---|---|
| `users.json`, `users.json.bak`, `users-history/` | Accounts once saved from the page (wins over `USERS_FILE`), and earlier versions |
| `settings.json` | Permission and voice judge settings, including its key (mode 600) |
| `<agent>.state.json`, `<agent>.history.json` | Session ids and what the page shows |
| `keys.json`, `key-audit.jsonl` | Key centre (hashes only) and its audit log |
| `vapid.json`, `push-subs.json`, `notifications.jsonl` | Push keys, subscriptions, notifications |
| `usage.jsonl` | Usage records, without conversation content |
| `uploads/` | Files sent to agents |
| `voice-terms.txt` | Optional: your own vocabulary, to correct dictation |

## 13. Troubleshooting

| Symptom | Cause |
|---|---|
| Google sign-in does nothing or shows a white page | The domain is missing from the authorised JavaScript origins, or you are in an in-app browser |
| "Not on the list" after signing in | The address isn't in `users.json`, or the account was skipped; see `journalctl --user -u agent-web` |
| The agent says it can't answer | No subscription login in that home directory: menu → subscription login |
| Every step asks for approval | That is the default (`ask`) |
| Usage can't be read | An API key is in use instead of a subscription, or the agent is on a laptop |
| Missing buttons after an update | An old page is still open; reload it |
