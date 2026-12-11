# Walkie

**用手機指揮你主機上的 Claude Code 與 Codex。** 一個自己架的網頁（可裝成 App），讓你在路上、開車時，
用打字或對講機式的語音，跟常駐在主機上的 AI agent 對話、看它做事、回答它的提問。

- 用你**自己的訂閱**（Claude Pro／Max、ChatGPT Plus／Pro）驅動官方 CLI，不用 API key，也不碰任何內部端點。
- 不解析終端機畫面：逐字回覆、思考摘要、工具呼叫、提問全部來自 CLI 的結構化事件
  （Claude Code `stream-json`、Codex `app-server` JSON-RPC）。
- 純 Node.js（20.6 以上），**沒有任何外部套件**；前端是單一 HTML。

## 功能

| | |
|---|---|
| **多個常駐 agent** | 每個 agent 一個固定 session，分頁切換；閒置不佔資源，下一則訊息自動接回原本的對話 |
| **跑到一半還能補充** | 工作中直接再送一句話，插進目前這一輪（Claude 寫 stdin、Codex 用 `turn/steer`），不排隊 |
| **提問與核准卡片** | agent 問問題、要動手前的核准，都變成可點的卡片；也能用講的回答 |
| **語音對講機模式** | 按住說話、放開送出；回覆自動改寫成口語念出來（為開車設計：不念程式碼、網址、路徑） |
| **訂閱用量** | 選單直接看目前 agent 的 5 小時／本週額度用了多少、幾點重設；額度用完時講清楚幾點恢復 |
| **PWA＋推播** | 裝到手機主畫面；同台的服務可以經 API 推通知到你的手機（全文留在「通知」清單）。其他 App（LINE、相簿…）可以分享內容進來 |
| **多使用者** | Google 登入、帳號白名單；每人綁自己的家目錄與 agent，可用各自的 Linux 帳號與訂閱執行 |
| **管理介面** | 主機狀態、各 agent 用量與花費估算、帳號與 agent 線上編輯（不用重啟）、登入與操作紀錄 |
| **執行權限** | 預設每次動手前先問；可以整台或單一 agent 切成全開 |
| **對話注入 API** | 同台或其他服務用金鑰把訊息送進指定 agent 的 session（agent 之間互相傳話），見 [API.md](API.md) |
| **筆電上的 agent** | 經 ssh 反向通道驅動你自己電腦上的 Claude Code，憑證不離開電腦 |

介面有**繁體中文、English、简体中文、日本語、한국어**五種：照瀏覽器語言自動選，右上角選單「語言」下拉選擇。程式內部的名字是 `agent-web`（服務名、cookie、`/usr/local/lib/agent-web`、`agentweb-users` 群組），
指的都是 Walkie。

## 安裝

照 **[INSTALL.md](INSTALL.md)** 做：服務帳號 → 登入 CLI → Google OAuth 用戶端 → `secrets.env`／`users.json` →
systemd → nginx＋HTTPS → 驗收。設定範例在 [`examples/`](examples/)，每一項都有說明。

> ⚠️ **先讀 [SECURITY.md](SECURITY.md)。** 能登入 Walkie 的人，就能透過 agent 在主機上讀寫檔案、執行指令。
> 一個訂閱只給一個人用——不要把它架成「大家共用一個人的訂閱」，那違反訂閱條款。

## 檔案

| 路徑 | 內容 |
|---|---|
| `server.mjs` | 後端：帳號、agent 子程序、SSE、管理 API |
| `keys.mjs`、`push.mjs`、`remote.mjs` | 金鑰中心、Web Push（VAPID＋RFC 8291，自己實作）、筆電連接器的連線 |
| `public/` | 前端（`index.html` 主畫面、`admin.html` 管理介面、service worker、圖示） |
| `connector/` | 筆電連接器與 ssh 反向通道（選用） |
| `deploy/` | systemd、nginx 範例；`restart-when-idle.sh`（閒置時更新）；多使用者用的 root 小程式與 `run-as-setup.sh` |
| `tools/mkicons.py` | 產生自己的 App 圖示組 |
| `examples/` | `secrets.example.env`、`users.example.json`、`agents.example.json` |
| `API.md` | 給其他程式用的 API：對話注入、通知、金鑰查驗 |
| `test/` | 測試（全部另起測試實例、用假的 agent，不碰正在跑的服務） |

## 測試

需要 Node 20.6+ 與 Python 3；瀏覽器測試另外要 [Playwright](https://playwright.dev/python/)（`pip install playwright && playwright install chromium`）。

```bash
export NODE=$(command -v node)
for t in features users admin admin_default authlogin inject inject_api approval uploads push update logo usage remote \
         judge_settings mic_button share_target sso; do python3 test/${t}_test.py | tail -1; done
node test/selection-read.test.mjs
```

每支都另起一個實例（埠 3953–3969，不用 3960）、用假的 claude／codex，不需要真的訂閱，也不會打到正在跑的 Walkie。
有幾支共用同一個埠，**一支一支跑**（上面的迴圈就是依序跑），不要平行。

## 授權

[Apache License 2.0](LICENSE)。Claude、Claude Code 是 Anthropic 的商標；Codex、ChatGPT 是 OpenAI 的商標。
Walkie 是獨立專案，與兩家公司沒有關係。
