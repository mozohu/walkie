# Walkie

**One console on your phone, a whole team of coding agents on your server.**

> ⚠️ **Anyone who can sign in to Walkie can run commands on your server.**
> Walkie puts Claude Code and Codex behind a web page: whoever is signed in can have an agent read and write files and run
> programs as that Linux account. Treat it like an SSH login. Read [SECURITY.md](SECURITY.md) before you expose it to the internet.

English ・ [繁體中文](README.zh-TW.md)

<p align="center">
  <img src="docs/img/console-en.png" width="260" alt="Main conversation with the status bar (demo data)">
  <img src="docs/img/needs-you-en.png" width="260" alt="The list of everything waiting for you (demo data)">
  <img src="docs/img/question-en.png" width="260" alt="An agent asking a question as a card (demo data)">
</p>

Walkie is a self-hosted web app (installable as a PWA) for running long-lived **Claude Code** and **Codex** agents on your own machine:

- **One main conversation gives the orders.** Each job runs in its own background conversation; the main one hands out work and collects results.
- **It asks only when it needs you.** Questions, approvals and decisions from every conversation land in a single "needs you" list, one line each.
  Everything else keeps moving without you.
- **Phone first.** Type, or hold to talk like a walkie-talkie; replies are rewritten into spoken language and read aloud. Push notifications bring you back only when it matters.

It drives the official CLIs with **your own subscription** (Claude Pro/Max, ChatGPT Plus/Pro). No API key required, no private endpoints, no
terminal scraping: everything comes from the CLIs' structured events (Claude Code `stream-json`, Codex `app-server` JSON-RPC).
Plain Node.js 20.6+, **zero npm dependencies**, and a front end without a build step.

## Features

| | |
|---|---|
| **Resident agents** | Every agent keeps a persistent session. Idle ones cost nothing and resume the same conversation on your next message |
| **Background conversations** | Several conversations per agent run in parallel, shown as one status bar and a tree of jobs |
| **Interrupt and steer** | Send another message while it works and it goes into the current turn, not into a queue |
| **Question and approval cards** | Tap an answer, or say it out loud |
| **Nothing silently stalls** | Optional watchdog: stopped or rate-limited jobs are resumed, or turned into a question for you |
| **Voice mode** | Hold to talk, release to send. Built for driving: it doesn't read out code, URLs or paths |
| **Usage** | How much of the 5-hour and weekly quota is left, and when it resets |
| **PWA and push** | Install to the home screen; local services can push notifications; share content into Walkie from other apps |
| **Multi-user** | Google sign-in with an allow-list; each person can run under their own Linux account and subscription |
| **Permissions** | **Asks before every action by default**; can be opened up for the whole host or per agent |
| **Injection API** | Other programs and other agents can send messages into a conversation. See [API.md](API.md) |
| **Agent on your laptop** | Drive Claude Code on your own computer through a reverse SSH tunnel; credentials never leave it |

The interface comes in English, 繁體中文, 简体中文, 日本語 and 한국어. Source comments and test output are in Traditional Chinese.

## Install

Follow **[INSTALL.md](INSTALL.md)**: service account → sign in to the CLI → Google OAuth client → `secrets.env` and `users.json` → systemd → nginx with HTTPS.
Commented configuration templates are in [`examples/`](examples/).

There is no "try it without sign-in" mode: without a Google client ID and an allow-list the server refuses to start. It listens on `127.0.0.1` only, unless you change `HOST`.

**One subscription per person.** Don't set Walkie up so that several people share one person's subscription; that breaks the subscription terms.

## What's in the box

Internally the program is called `agent-web` (service name, cookie, `/usr/local/lib/agent-web`, the `agentweb-users` group). It all means Walkie.

| Path | Contents |
|---|---|
| `server.mjs` | Back end: accounts, agent processes, server-sent events, APIs |
| `background` `route` `tend` `goals` `prep` `askcard` `quick` `trend` `.mjs` | Background jobs, message routing, watchdog, long-term goals, question cards, quick replies, status history |
| `keys` `oauth` `push` `pushtier` `remote` `detach` `i18n` `punct` `.mjs` | Key centre, OAuth/MCP, Web Push, laptop connector, restart without interruption, translations, dictation punctuation |
| `public/` | Front end |
| `connector/` | Laptop connector and reverse SSH tunnel (optional) |
| `deploy/` | systemd and nginx examples, update-when-idle script, helpers for multi-user mode |
| `examples/` | Configuration templates |
| `test/` | Tests. They start their own instances with fake agents and never touch a running Walkie |

Two integrations need something you provide yourself: the **to-do panel** expects a GraphQL ticket service, and **certificate-based injection**
expects a `cert-auth.mjs` client for your own certificate authority. Both stay off when not configured.

## Tests

Python 3.10+, Node 20.6+, and [Playwright](https://playwright.dev/python/) for the browser tests (`pip install playwright && playwright install chromium`).

```bash
python3 test/run_all.py              # everything, one by one
python3 test/run_all.py --jobs 3     # three at a time (about 300 MB each)
python3 test/run_all.py inject push  # only files whose name matches
```

No subscription is needed; the tests use fake `claude` and `codex` programs.

## License

[Apache License 2.0](LICENSE). Claude and Claude Code are trademarks of Anthropic; Codex and ChatGPT are trademarks of OpenAI.
Walkie is an independent project and is not affiliated with either company.
