# Walkie

**手機上一個總控台，指揮主機上的一隊 AI agent。**

> ⚠️ **能登入 Walkie 的人，等於能在你的主機上執行指令。**
> Walkie 把 Claude Code 與 Codex 放到網頁後面：登入的人可以叫 agent 用那個 Linux 帳號讀寫檔案、執行程式。
> 請把它當成 SSH 入口看待；對外開放前先讀 [SECURITY.zh-TW.md](SECURITY.zh-TW.md)。

[English](README.md) ・ 繁體中文

<p align="center">
  <img src="docs/img/console-zh.png" width="260" alt="主對話與狀態列（示範資料）">
  <img src="docs/img/needs-you-zh.png" width="260" alt="等你處理的清單（示範資料）">
  <img src="docs/img/question-zh.png" width="260" alt="agent 用卡片提問（示範資料）">
</p>

Walkie 是自己架的網頁（可裝成 App），讓常駐在你主機上的 **Claude Code** 與 **Codex** 替你做事：

- **一個主對話發號施令。** 每件工作在自己的背景對話裡跑，主對話負責派工、收結果。
- **只在需要你的時候才問。** 每一串的提問、核准、要決定的事，都集中到一份「等你」清單，一件一行；其他的自己往下做。
- **手機為主。** 打字，或像對講機一樣按住說話；回覆會改寫成口語念出來。要緊的事才推播叫你。

它用**你自己的訂閱**（Claude Pro／Max、ChatGPT Plus／Pro）驅動官方 CLI：不需要 API key，不碰內部端點，也不解析終端機畫面，
全部來自 CLI 的結構化事件（Claude Code `stream-json`、Codex `app-server` JSON-RPC）。
純 Node.js 20.6 以上，**沒有任何 npm 套件**，前端不用建置。

## 功能

| | |
|---|---|
| **常駐 agent** | 每個 agent 的對話一直留著；閒置不佔資源，下一則訊息接回原本的對話 |
| **背景對話** | 一個 agent 可以同時跑好幾串，用一條狀態列和工作樹看全部 |
| **跑到一半能補充** | 工作中再送一句話，直接插進目前這一輪，不排隊 |
| **提問與核准卡片** | 點一下回答，也能用講的 |
| **不會默默停住** | 選用的看門功能：中斷或用量滿的工作會自動接回，不然就變成一題問你 |
| **語音模式** | 按住說話、放開送出。為開車設計：不念程式碼、網址、路徑 |
| **訂閱用量** | 5 小時／每週額度剩多少、幾點重設 |
| **PWA 與推播** | 裝到主畫面；同台的服務可以推通知；其他 App 可以分享內容進來 |
| **多使用者** | Google 登入＋帳號白名單；每人可以用各自的 Linux 帳號與訂閱 |
| **執行權限** | **預設每次動手前先問**；可以整台或單一 agent 放寬 |
| **對話注入 API** | 其他程式、其他 agent 可以把訊息送進對話，見 [API.zh-TW.md](API.zh-TW.md) |
| **筆電上的 agent** | 經 ssh 反向通道驅動你自己電腦上的 Claude Code，憑證不離開電腦 |

介面有繁體中文、English、简体中文、日本語、한국어。程式註解與測試輸出是繁體中文。

## 安裝

照 **[INSTALL.zh-TW.md](INSTALL.zh-TW.md)** 做：服務帳號 → 登入 CLI → Google OAuth 用戶端 → `secrets.env` 與 `users.json` → systemd → nginx＋HTTPS。
設定範例在 [`examples/`](examples/)，每一項都有說明。

沒有「免登入試用」：沒設 Google 用戶端 ID 和帳號清單，服務會拒絕啟動；除非你改 `HOST`，否則只聽 `127.0.0.1`。

**一個訂閱只給一個人用。** 不要架成大家共用一個人的訂閱，那違反訂閱條款。

## 檔案

程式內部的名字是 `agent-web`（服務名、cookie、`/usr/local/lib/agent-web`、`agentweb-users` 群組），指的都是 Walkie。

| 路徑 | 內容 |
|---|---|
| `server.mjs` | 後端：帳號、agent 程序、SSE、API |
| `background` `route` `tend` `goals` `prep` `askcard` `quick` `trend` `.mjs` | 背景工作、訊息分派、看門、長期目標、提問卡片、快速回應、狀態歷史 |
| `keys` `oauth` `push` `pushtier` `remote` `detach` `i18n` `punct` `.mjs` | 金鑰中心、OAuth／MCP、Web Push、筆電連接器、重啟不中斷、翻譯、語音補標點 |
| `public/` | 前端 |
| `connector/` | 筆電連接器與 ssh 反向通道（選用） |
| `deploy/` | systemd、nginx 範例，閒置時更新的腳本，多使用者用的小程式 |
| `examples/` | 設定範例 |
| `test/` | 測試；另起自己的實例、用假的 agent，不碰正在跑的服務 |

有兩項整合要你自己準備另一端：**待辦面板**需要一個 GraphQL 工單服務；**憑證注入**需要你自己憑證中心的客戶端 `cert-auth.mjs`。沒設定就是關閉。

## 測試

Python 3.10 以上、Node 20.6 以上；瀏覽器測試要 [Playwright](https://playwright.dev/python/)（`pip install playwright && playwright install chromium`）。

```bash
python3 test/run_all.py              # 全部，一支一支跑
python3 test/run_all.py --jobs 3     # 同時跑三支（每支約 300 MB）
python3 test/run_all.py inject push  # 只跑檔名符合的
```

不需要訂閱，測試用的是假的 `claude`、`codex`。

## 授權

[Apache License 2.0](LICENSE)。Claude、Claude Code 是 Anthropic 的商標；Codex、ChatGPT 是 OpenAI 的商標。
Walkie 是獨立專案，與兩家公司沒有關係。
