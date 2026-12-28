# Walkie 對外 API

[English](API.md) ・ 繁體中文

給其他程式用的兩組 API：**對話注入**（把訊息送進某個 agent）與**通知**（推播到使用者的手機）。
網頁本身用的 `/api/*` 是內部介面，可能隨版本改變，不在這裡列。

## 對話注入（`/api/inject`）

不用 Google 登入，用金鑰中心發的金鑰把一段話送進指定的 agent session。送進去之後和在網頁上按送出完全一樣：
agent 正在工作就直接插進目前這一輪，閒著就開新的一輪。可以從別台主機呼叫（經你的 HTTPS 網址）。

**取得金鑰**：管理員在「管理介面 → 金鑰」發行，勾「對話注入」（`agent-inject`）服務、擁有者選一個帳號。
明文只顯示一次。

**改用憑證認證（選用）**：接了授權中心的主機可以讓每個 agent 用自己的憑證簽 5 分鐘的身分權杖（ES256＋x5c 的 JWT），
一樣放在 `Authorization: Bearer`。需要你自己憑證中心的客戶端 `cert-auth.mjs`（沒有就只收靜態金鑰）。設定見 `secrets.env` 的 `CERT_SERVICE`、`INJECT_CERT_OWNER`；再加 `INJECT_REQUIRE_CERT=1`
就只收憑證，靜態金鑰一律 `401 certificate required`，授權中心連不上也不退回金鑰。憑證沒有綁 agent，`session` 一定要給。

**限定某張憑證的範圍（選用）**：`INJECT_CERT_SCOPES=agent:bot=<agent id>`（多個 agent 用 `+`，多張憑證用逗號）。列在這裡的憑證只看得到、
也只送得到指定的 agent（其他一律 `404`），並且可以讀「自己送的那則」的回覆。沒列的照舊：範圍是 `INJECT_CERT_OWNER` 的全部 agent、不能讀回覆。格式寫錯服務不會啟動。

**受限跨帳號注入（選用）**：預設憑證只能碰 `INJECT_CERT_OWNER` 的 agent。若某個已授權的 agent 必須聯絡另一個 Walkie 帳號，使用
`INJECT_CERT_OWNER_SCOPES=agent:caller=other@example.com`，並且**必須**為同一個主體在 `INJECT_CERT_SCOPES` 指定可用 session；缺少白名單時服務會拒絕啟動。這樣該憑證只能看到、注入白名單內的 session，不會取得該帳號其他 agent 的存取權。

**筆電上的 agent（選用，預設全擋）**：筆電上的 agent 能改檔、能執行指令，預設任何注入都碰不到（404）。
`INJECT_REMOTE_CALLERS=agent:<呼叫端>=<筆電 agent id>`（多個用 `+`、多張憑證用逗號）列出的憑證才送得進去；只認憑證身分，靜態金鑰與 OAuth 不適用，寫錯不啟動。
送進去的訊息前面會加一段說明（來源是哪個 agent、不是本人輸入、要動手的事先問主人；`INJECT_REMOTE_NOTE` 可再補一句）。筆電不在線回 503（`status: "offline"`）；
不能指定 `conversation`／`ticket`，也不能經 `/api/inject/reply` 讀它的回覆。`/api/inject/sessions` 裡這類 session 會帶 `remote: true` 與 `online`。

| 方法 | 路徑 | 內容 |
|---|---|---|
| `GET` | `/api/inject/sessions` | 這把金鑰能注入哪些 session（id、名稱、provider、狀態）與預設 session |
| `POST` | `/api/inject` | body `{ "session"?: "<agent id>", "text": "…", "from"?: "<來源標示>" }`；`session` 不給就用發行時填的代號。選填 `"conversation": "<對話編號>"` 指定送進哪一串對話；不給＝那個 agent 的預設對話（主人最後選的那一串），對話不存在回 404 |
| `GET` | `/api/inject/waiting` | 「等你」的每一件和原因（和畫面上的數字同一套算法）：`count`、`items[]`（`no`、`title`、`why`、`conversations[]`：`session`、`conversation`、`kind`＝`question` 提問卡片／`approval` 核准卡片／`goal` 核准目標／`text` 用文字問或停放／`stopped` 停下來了／`ticket` 工單狀態、`why`、`text` 在等的題目）、`notes`（讀不到的工單庫；有寫就不能說「沒有」）。只給主人自己、這台的 agent；別台主機的與限定範圍的憑證回 `403` |
| `GET` | `/api/inject/reply?session=&message_id=` | 只給限定範圍的憑證用。`message_id` 是送出時回傳的；`status`＝`working`、`done`（附 `reply`）、`waiting_for_owner`、`failed`、`mixed`（和別人的訊息混在同一輪，不給內容；`ended` 說那一輪結束沒） |

`POST /api/inject` 的其他選填欄位：
- `"reply_to": { "session", "conversation" }`：這則是從自己的哪一串送出的（agent 的子程序裡有環境變數 `AGENT_WEB_SESSION`、`AGENT_WEB_CONVERSATION`）。對方在做的時候，那一串的狀態是「等別的 agent」。再加 `"wait": true`＝要等對方回話，對方那一輪結束了也繼續等，直到對方送訊息來；對方失敗就標失敗。只認金鑰自己的 agent，不對就忽略。
- `"answer": { "quote": "<主人的原話>" , "note"? }`（要帶 `conversation`，不帶 `text`）：那一串在等主人回答、而主人在別串已經說了。伺服器到主人登入後自己說的話、選的答案裡找，題目出現之後說過才算，送進去的是**整則原文**，並標明由誰轉達；找不到回 `422`。一題有好幾句就給陣列。那一串同時開著好幾題時，另外要給 `"question": "<題目裡的一段，至少 6 個字>"` 指定是哪一題，沒給回 `422`。
- 沒有跳出卡片、用文字問的或停放等主人的那一串，`answer` 也收：原話要在它開始等之後說的，送進去之後就從「等你」拿掉；`question` 選填，對不上回 `422`。等核准目標的回 `403`。`stale` 只有工單已結案才收，否則直接送訊息說明新的情況。
- `"answer": { "stale": true, "question": "<題目裡的一段，至少 6 個字>", "note"? }`：題目過時了，收掉；會講明主人沒有回答、不代表同意。主人登入後看過那一串（`seenAt`）、或工單確定已結案才收得掉，否則回 `409`。`question` 對不上現在開著的任何一題、或不只一題符合，回 `422`，並列出現在開著的題目（防止收錯）。
- 主對話替別串轉問：用 Claude 的提問工具時，`metadata.source` 寫來源的對話編號（`c-xxxxxxxx`，別的 agent 用 `<session>/c-xxxxxxxx`，好幾串用逗號）。轉問期間清單只留這一題；主人答一次，題目和答案就原樣送給來源、把那一題收掉。只認人的對話、一張卡片一題、主人登入後在卡片上選的；略過就把來源放回清單。核准卡片、目標草稿、同時開著好幾題的來源不連。**拿不準是不是同一題就不要寫。**
- `"short": "<短名>"`：這則訊息新開一串背景對話時，清單上顯示的短名：10 字內（英數算半個），寫在做什麼，不要寫編號、路徑、網址。沒給或不合格不擋訊息，回覆會帶 `need_short` 說明原因，之後用
  `"short": { "conversation", "name" }`（不帶 `text`）補上；只能改自己 agent 的背景工作，不合格回 422。
- `"model": "<模型>"`（例 `fable`、`opus`）：這一串對話用這個模型，存在那一串、之後每次啟動都用它；沒指定的串用 agent 的預設。要配 `ticket` 或 `conversation`（不改主對話），只認自己的 agent 送的。
  改既有的串不送訊息：`"model": { "conversation", "value" }`（`value` 空字串＝改回預設）。那一串正在做就等這一輪做完才換，不中斷。
- `"park": { "conversation", "who": "owner"｜"other"｜"site", "what", "minutes"? }`：agent 把自己的背景工作停放，寫明在等什麼（6～400 字）。`owner`＝等主人回答一題或做一個動作；`other`＝等別人，`minutes` 必填（最多 3 天），到時間會被叫回來看；`site`＝要有人到現場才能做，不算「等你」、不會被叫醒，在清單另列「等現場」。只認自己的 agent；格式不對回 `422`。
  - `"card"`（`owner` 用；這台設了 `ASK_CARD=1` 就必填）：主人的「等你」清單一件只有一行，只看得到這幾欄，所以缺欄或太長回 `422` 請你重寫，不會截斷。`title` 要他做什麼（10 字內）、`effect` 不做會怎樣（18 字內）、`advice` 你的建議（18 字內，沒有就寫 `none`）、`risk`＝`none`／`delete` 刪資料／`secret` 帳密／`money` 金流／`release` 發版或重啟／`access` 權限、`scope` 同意的範圍（14 字內；敏感的必填）；選填 `options`（2～4 個，各 6 字內）、`urgent`＝`deadline`／`service`／`money`、`link`（要去別處按時的 https 網址，只收這台允許的主機）。中文一字算 1、英數算 0.5；不要寫對話編號、提交編號、路徑、網址。敏感的（或內容看得出來敏感的）主人要按兩次才算同意。
  - 目標草稿在 `ASK_CARD=1` 時也要有 `title`（10 字內）和 `scope`（14 字內）。
- `"goal": { "conversation", "draft": { "goal", "done": [], "may": [], "ask": [], "limits": { "run", "day", "usage", "days" }? } }`：agent 替自己的工單對話提長期目標的草稿，主人在畫面上按核准才生效。`"goal": { "conversation", "report": { "n", "proof", "ok"? } }`：回報第 n 條完成條件達到了，要附證據；`ok: false` 收回。
- `"report": [{ "conversation", "quote", "successor"? }, …]`：主對話把做完的背景工作寫進給主人看的回覆之後，標成「已回報」。`quote`＝回覆裡講那一件的那一句，伺服器到主對話的紀錄核對。失敗的要給 `successor`（接手的對話編號）。
- `close` 回傳的 `board` 寫明畫面上哪一格少幾件、哪幾件本來就沒算進去；跟主人說「收了幾件」時照這句講。
- ★`report` 要引用主人看得到的那段話：同一輪裡先寫、後面又接著執行指令的文字，上游常只留下摘要，主人看不到，會被退回。做法：寫在那一輪最後的回覆，主人下次說話時，同一輪先 `report` 再 `close`。
- 工單對話的編號只有後幾碼時，會和同一個 agent 底下完整編號的那串當成同一張。同一張工單還有另一串開著時，重複的那串可以先收；最後一串一定要工單結案才收得掉，查不到狀態就不收。
- `"close": ["<對話編號>", …]`：主人在回報之後回了話，才收得掉。只收「完成」或「失敗但有人接手」；進行中、排隊、等主人、等別的 agent、有訊息沒讀到、回報後又有新進展的一律拒絕。工單對話要工單庫已經結案（伺服器自己查，要設 `TODO_AUD`、`TODO_SUBJECT`）。逐件回 `results`；全部不行回 `409`。
- `report`／`close` 只有同一個 agent 的**主對話**（人的對話）能用：伺服器看哪一串正在執行這條指令，所以要直接寫出對話編號，不要包在腳本或變數裡；背景對話、別的 agent 回 `403`／`404`。收掉不刪歷史，清單「已結案」裡可以重新打開。
- `answer` 只有同一個 agent 的金鑰能用（別人 `404`）；那一串沒有題目回 `409`；**核准卡片不行**（`403`），那個只有主人在畫面上按才算。

```bash
curl -X POST https://walkie.example.com/api/inject \
  -H "Authorization: Bearer $WALKIE_KEY" -H 'Content-Type: application/json' \
  -d '{"session":"claude","text":"幫我看一下今天的部署紀錄","from":"cron"}'
# → {"ok":true,"session":"claude","name":"Claude Code","status":"working","injected":true}
```

- **能注入誰**：金鑰擁有者在網頁上看得到的 agent；別人的一律 `404`。擁有者被移出帳號清單，金鑰立即失效。
- **錯誤**：`401`（沒帶／不認得的金鑰、`revoked`、`expired`、`wrong_service`、`owner_disabled`）、
  `404`（看不到這個 session）、`413`（超過 `INJECT_MAX_CHARS`，預設 8000 字）、
  `429`（要另外啟動一個 agent 但同時執行數已滿，已在工作的 session 不受限制；或超過速率限制，這時會帶 `Retry-After`：
  每把金鑰每分鐘 `INJECT_PER_MIN` 次，預設 120；不放行的金鑰同一個 IP 10 分鐘 30 次）、
  `503`（agent 起不來或寫入失敗，訊息**沒有送達**，`error` 是原因；正在啟動的會等它起來才回應，逾時請設 60 秒）。
- **背景分流（帳號自己開，預設關）**：帳號在選單開了「agent 訊息移到背景」後，沒有指定工單對話的訊息不進人的對話，改進這個來源的背景對話。
  回應多了 `"background": true` 與 `"conversation"`；`conversation_created` 表示是不是新開的。同時執行數滿了不回 `429`，改存起來排隊：`{"ok":true,"queued":true,"status":"queued"}`，
  有空位就依序送出，不要重送；排隊滿 200 則才回 `429`。限定範圍的憑證照樣用 `message_id` 讀回覆，排隊中是 `working`。
  帳號再開「自動分派」時，沒指定對話的訊息可能改進它在講的那張工單的對話（看 `conversation`）；要確定送進哪張工單就帶 `ticket`。
- **沒有防重複**：逾時不等於沒送到，先查紀錄再決定要不要重送。
- 畫面上這則訊息標的來源是**已驗證的身分**（金鑰綁定的代號；憑證認證則是憑證主體），不是 `from`；`from` 由呼叫端自填，只進紀錄。要讓對方看得到說明就寫進 `text`。每次呼叫記在用量紀錄（不存內容）與金鑰稽核。

## 外部 App 用 OAuth 連線（`/mcp`，選用）

給不能放金鑰、只支援 OAuth 的 AI App叫醒 agent 用。對 App 來說 Walkie 是一個遠端 MCP server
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
| `tag` | 手機通知列上，同一個 tag 的新通知蓋掉舊的（選用）；網頁「通知」清單仍留每一則 |
| `source` | 來源標示，顯示在清單上（選用） |
| `level` | 有開推播分級（`PUSH_TIERS=1`）才有作用：`ask` 要主人決定、`fail` 失敗 → 推；`requested` 主人剛要的 → 隨時推；不寫＝`info`，只進清單 |

推播分級開著時，回應多兩個數字：`listed`＝只進清單的帳號數、`held`＝安靜時段先留著、過後合併成一則再推的帳號數。

使用者要先在網頁右上角「通知」開啟這台裝置的推播（iPhone 要先加入主畫面、從主畫面打開）。

### 清除（網頁登入後用，只動自己帳號的）

| 端點 | 內容 | 回應 |
|---|---|---|
| `POST /api/notifications/clear` | `{"before": 毫秒}`：清掉這個時間（含）以前的；不給＝到現在 | `{"ok", "removed", "undo", "before"}`；沒東西可清時 `undo` 是 `null` |
| `POST /api/notifications/restore` | `{"undo": "…"}` | `{"ok", "restored"}`；過期、用過、不是自己的回 410 |

`undo` 在伺服器留 20 秒（只在記憶體，重啟就沒了），畫面上的「復原」顯示 5 秒。發給好幾個人的通知，清除只拿掉自己那一份。

## 金鑰查驗（`/keys/verify`，本機）

同台的其他服務可以拿 Walkie 的金鑰中心當自己的認證：**只收本機直連**，不用 token。

```bash
curl -X POST http://127.0.0.1:3960/keys/verify -H 'Content-Type: application/json' \
  -d '{"token":"mk_alice_…","service":"kb"}'
# → {"known":true,"ok":true,"keyId":"…","agentId":"alice","owner":"alice@example.com","role":"agent","services":["kb"]}
# 認得但不放行：{"known":true,"ok":false,"reason":"revoked|expired|wrong_service|owner_disabled"}；不認得：{"known":false}
```

服務名稱先在 `secrets.env` 的 `KEY_SERVICES` 登記，發行金鑰時才勾得到。
