# Walkie 對外 API

給其他程式用的兩組 API：**對話注入**（把訊息送進某個 agent）與**通知**（推播到使用者的手機）。
網頁本身用的 `/api/*` 是內部介面，可能隨版本改變，不在這裡列。

## 對話注入（`/api/inject`）

不用 Google 登入，用金鑰中心發的金鑰把一段話送進指定的 agent session。送進去之後和在網頁上按送出完全一樣：
agent 正在工作就直接插進目前這一輪，閒著就開新的一輪。可以從別台主機呼叫（經你的 HTTPS 網址）。

**取得金鑰**：管理員在「管理介面 → 金鑰」發行，勾「對話注入」（`agent-inject`）服務、擁有者選一個帳號。
明文只顯示一次。

**改用憑證認證（選用）**：接了授權中心的主機可以讓每個 agent 用自己的憑證簽 5 分鐘的身分權杖（ES256＋x5c 的 JWT），
一樣放在 `Authorization: Bearer`。設定見 `secrets.env` 的 `METAIOT_SERVICE`、`INJECT_CERT_OWNER`；再加 `INJECT_REQUIRE_CERT=1`
就只收憑證，靜態金鑰一律 `401 certificate required`，授權中心連不上也不退回金鑰。憑證沒有綁 agent，`session` 一定要給。

**限定某張憑證的範圍（選用）**：`INJECT_CERT_SCOPES=agent:bot=<agent id>`（多個 agent 用 `+`，多張憑證用逗號）。列在這裡的憑證只看得到、
也只送得到指定的 agent（其他一律 `404`），並且可以讀「自己送的那則」的回覆。沒列的照舊：範圍是 `INJECT_CERT_OWNER` 的全部 agent、不能讀回覆。格式寫錯服務不會啟動。

| 方法 | 路徑 | 內容 |
|---|---|---|
| `GET` | `/api/inject/sessions` | 這把金鑰能注入哪些 session（id、名稱、provider、狀態）與預設 session |
| `POST` | `/api/inject` | body `{ "session"?: "<agent id>", "text": "…", "from"?: "<來源標示>" }`；`session` 不給就用發行時填的代號 |
| `GET` | `/api/inject/reply?session=&message_id=` | 只給限定範圍的憑證用。`message_id` 是送出時回傳的；`status`＝`working`、`done`（附 `reply`）、`waiting_for_owner`、`failed`、`mixed`（和別人的訊息混在同一輪，不給內容；`ended` 說那一輪結束沒） |

```bash
curl -X POST https://walkie.example.com/api/inject \
  -H "Authorization: Bearer $WALKIE_KEY" -H 'Content-Type: application/json' \
  -d '{"session":"claude","text":"幫我看一下今天的部署紀錄","from":"cron"}'
# → {"ok":true,"session":"claude","name":"Claude Code","status":"working","injected":true}
```

- **能注入誰**：金鑰擁有者在網頁上看得到的 agent；別人的一律 `404`。擁有者被移出帳號清單，金鑰立即失效。
- **錯誤**：`401`（沒帶／不認得的金鑰、`revoked`、`expired`、`wrong_service`、`owner_disabled`）、
  `404`（看不到這個 session）、`413`（超過 `INJECT_MAX_CHARS`，預設 8000 字）、
  `429`（要另外啟動一個 agent 但同時執行數已滿；已在工作的 session 不受限制）、
  `503`（agent 起不來或寫入失敗，訊息**沒有送達**，`error` 是原因；正在啟動的會等它起來才回應，逾時請設 60 秒）。
- **沒有防重複**：逾時不等於沒送到，先查紀錄再決定要不要重送。
- 畫面上這則訊息標的來源是**已驗證的身分**（金鑰綁定的代號；憑證認證則是憑證主體），不是 `from`；`from` 由呼叫端自填，只進紀錄。要讓對方看得到說明就寫進 `text`。每次呼叫記在用量紀錄（不存內容）與金鑰稽核。

## 外部 App 用 OAuth 連線（`/mcp`，選用）

給不能放金鑰、只支援 OAuth 的 AI App（例如 Meta Muse）叫醒 agent 用。對 App 來說 Walkie 是一個遠端 MCP server
（Streamable HTTP），網址是 `<PUBLIC_URL>mcp`；授權伺服器也是 Walkie 自己，App 不用先拿用戶端代號（動態註冊）。

**開啟**：`secrets.env` 設 `PUBLIC_URL` 與 `OAUTH_REDIRECTS`（允許的回呼網址，逗號分隔、整串比對）。掛在子路徑時，
反向代理還要把網域根目錄的兩個 `/.well-known/` 路徑轉過來（見 `deploy/nginx.example.conf`）。沒設就整組路徑都是 404。

**連線**：在 App 裡新增這個 MCP 網址 → 瀏覽器跳到 Walkie → 用 Google 登入 → 勾要開放的 agent → 同意。只有管理員能同意。
要中斷：右上選單「已連線的 App」。

| 工具 | 內容 |
|---|---|
| `list_agents` | 同意時勾的 agent（id、名稱、狀態） |
| `send_message` | `{agent, text}`，把訊息送進去。有開放讀回覆時回傳 `message_id` |
| `get_reply` | `{agent, message_id}`，讀那一則的最後回覆。**同意時另外勾「讀取這些訊息的回覆」才有**，預設不勾 |

- 訊息前面會自動加一行「由外部 App 送來，不是本人輸入」；字數上限、同時執行上限和 `/api/inject` 相同，每條連線 10 分鐘最多 20 則（`OAUTH_SENDS_PER_10MIN`）。
- **讀回覆**：`status` 是 `done`（附 `reply`，最多 2 萬字）、`working`（最多等 20 秒，還沒好就晚點再問，不要重送）、`waiting_for_owner`、`failed`、`mixed`、`not_found`。
  只讀得到這條連線自己送的訊息、那一輪的最後一段文字；同一輪混到別人的訊息（例如你插了話，或它插進你正在做的工作）一律回 `mixed`、不給內容。
  有開放時，送給 agent 的來源標示會提醒「回覆會傳給對方，不要寫密碼、金鑰、客戶資料」。
- **筆電上的 agent**（經連接器）不開放，除非那個連接器設成唯讀（設定檔 `"readOnly": true`）。唯讀的會出現在同意頁、預設不勾。
  它只有讀檔與搜尋的工具，範圍限 `cwd` 與 `addDirs`，不能改檔、執行指令、連網；`.env`、金鑰、`.git` 讀不到。已經建立的連線要重新連線、重新勾選才會加進去。
- 有些 App 要你自己填用戶端編號：對 `/oauth/register` 送一次註冊（`client_name`、`redirect_uris`），把回傳的 `client_id` 貼過去。它不是密碼。
- 只收公開用戶端＋PKCE S256。access token 1 小時；refresh token 90 天、每次換新，舊的事後又出現就整條連線撤銷。
- 這把權杖只能用在 `/mcp`。和 `INJECT_REQUIRE_CERT` 互不影響：那個管 `/api/inject`，這個要管理員逐一同意。

## 通知（`/api/notify`）

**只收本機直連**（同一台主機上的服務；經反向代理來的一律拒絕），用 `secrets.env` 的 `WEB_TOKEN`。

```bash
curl -X POST http://127.0.0.1:3960/api/notify \
  -H "Authorization: Bearer $WEB_TOKEN" -H 'X-Agent-Web: 1' -H 'Content-Type: application/json' \
  -d '{"title":"備份完成","body":"今天的備份 3.2 GB，花了 4 分鐘","to":"you@example.com","tag":"backup","source":"backup-script"}'
# → {"id":"…","devices":2,"sent":2,"failed":0,"removed":0}
```

| 欄位 | 說明 |
|---|---|
| `title`、`body` | 標題與內文。推播只帶前 400 字，全文留在網頁「通知」清單 |
| `to` | 帳號 email 或陣列；不給＝所有管理員 |
| `url` | 點通知要開的網址（選用） |
| `tag` | 同一個 tag 的新通知蓋掉舊的（選用） |
| `source` | 來源標示，顯示在清單上（選用） |

使用者要先在網頁右上角「通知」開啟這台裝置的推播（iPhone 要先加入主畫面、從主畫面打開）。

## 金鑰查驗（`/keys/verify`，本機）

同台的其他服務可以拿 Walkie 的金鑰中心當自己的認證：**只收本機直連**，不用 token。

```bash
curl -X POST http://127.0.0.1:3960/keys/verify -H 'Content-Type: application/json' \
  -d '{"token":"mk_alice_…","service":"kb"}'
# → {"known":true,"ok":true,"keyId":"…","agentId":"alice","owner":"alice@example.com","role":"agent","services":["kb"]}
# 認得但不放行：{"known":true,"ok":false,"reason":"revoked|expired|wrong_service|owner_disabled"}；不認得：{"known":false}
```

服務名稱先在 `secrets.env` 的 `KEY_SERVICES` 登記，發行金鑰時才勾得到。
