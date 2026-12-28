# 安裝 Walkie

[English](INSTALL.md) ・ 繁體中文

從一台空白的 Linux 主機裝到能用手機登入、和 agent 對話。照順序做；標「選用」的可以跳過。

```
手機／電腦瀏覽器 ──HTTPS──▶ nginx（你的網域）──▶ Walkie（127.0.0.1:3960，Node）
                                                    │  每個 agent 一個子程序
                                                    ├─▶ claude（Claude Code CLI，用你的 Claude 訂閱）
                                                    └─▶ codex （Codex CLI，用你的 ChatGPT 訂閱）
```

> ⚠️ **先讀 [SECURITY.zh-TW.md](SECURITY.zh-TW.md)。** Walkie 讓登入網頁的人指揮主機上的 agent 讀寫檔案、執行指令。
> 能登入的人＝能用服務帳號（或他自己的 Linux 帳號）在這台主機上做事。

---

## 1. 需求

| 項目 | 說明 |
|---|---|
| 作業系統 | Linux，有 systemd（在 Ubuntu 22.04、24.04 上跑） |
| Node.js | **20.6 以上**（建議 22）。不需要 `npm install`，沒有外部套件 |
| 其他指令 | `git`、`python3`、`curl`、`openssl` |
| AI CLI | 至少一個：[Claude Code](https://docs.claude.com/en/docs/claude-code)、[Codex CLI](https://github.com/openai/codex) |
| 訂閱 | Claude Pro／Max，或 ChatGPT Plus／Pro。**一個訂閱只給一個人用**（見 SECURITY.zh-TW.md） |
| 網域 | 一個指到這台主機的網域，和 HTTPS 憑證（Let's Encrypt 即可） |
| Google 帳號 | 用來在 Google Cloud 建登入用的 OAuth 用戶端（免費） |

介面有繁體中文、English、简体中文、日本語、한국어，照瀏覽器語言自動選，右上角選單可切換；文案字典在 `i18n/`，加語言＝加一個 `<lang>.json`。

## 2. 建服務帳號、安裝並登入 CLI

Walkie 用一個一般 Linux 帳號執行（下面叫 `walkie`；用你自己的帳號也可以）。**不要用 root。**

```bash
sudo adduser walkie
sudo -iu walkie
# Claude Code（官方安裝方式）
curl -fsSL https://claude.ai/install.sh | bash
claude auth login            # 照畫面在瀏覽器登入你的 Claude 訂閱
claude -p "只回 OK"          # 驗證：要印出 OK
# Codex（選用）：照官方說明安裝後
codex login --device-auth
codex login status           # 驗證：Logged in using ChatGPT
```

訂閱登入存在這個帳號的家目錄（`~/.claude/`、`~/.codex/`），Walkie 本身不保存任何 AI 服務的憑證。
登入也可以之後在網頁上做（右上角選單「訂閱登入」）。

## 3. 取得程式

```bash
git clone https://github.com/mozohu/walkie.git ~/agent-web
cd ~/agent-web
node --version               # v20.6 以上
```

## 4. 建 Google 登入用的 OAuth 用戶端

Walkie 只接受 Google 登入，而且只放行帳號清單裡的人。

1. 開 [Google Cloud Console](https://console.cloud.google.com/) → 選或建一個專案。
2. 「API 和服務」→「OAuth 同意畫面」：第一次要設定（使用者類型選「外部」；只有自己和同事用的話，
   把要登入的 Gmail 加進「測試使用者」就好，不用送審）。
3. 「憑證」→「建立憑證」→「OAuth 用戶端 ID」→ 應用程式類型「**網頁應用程式**」。
4. 「已授權的 JavaScript 來源」填你的網址的**來源**（只有 `https://網域`，不含路徑），例如 `https://walkie.example.com`。
   不用填「重新導向 URI」。
5. 建好後複製「用戶端 ID」（`xxxx.apps.googleusercontent.com`）。

## 5. 設定

```bash
cd ~/agent-web
cp examples/secrets.example.zh-TW.env secrets.env && chmod 600 secrets.env
cp examples/users.example.json users.json
```

**`secrets.env`**（每一項的說明都在檔案裡）——至少填：

```ini
GOOGLE_CLIENT_ID=xxxx.apps.googleusercontent.com
SESSION_SECRET=<openssl rand -hex 32 的結果>
USERS_FILE=users.json
PUBLIC_URL=https://walkie.example.com/
```

**`users.json`**——誰能登入、各自的家目錄與 agent（範例裡的人要刪掉）：

```json
[
  { "email": "you@example.com", "home": "/home/walkie",
    "agents": [ { "id": "claude", "name": "Claude Code", "provider": "claude", "bin": "/home/walkie/.local/bin/claude" } ] }
]
```

- `email`：Google 帳號。**清單第一個人是管理員**（或在 secrets.env 設 `ADMIN_EMAILS`）。
- `home`：這個帳號的 agent 用哪個家目錄（訂閱登入、記憶、預設工作目錄都在這裡）。
  單人使用就填服務帳號的家目錄；要讓同事用**他自己的 Linux 帳號**跑，見第 9 步。
- `agents[]` 每個 agent 的欄位：

  | 欄位 | 說明 |
  |---|---|
  | `id` | 必填。英數、`-`、`_`，全機唯一（資料檔用它命名） |
  | `name` | 必填。畫面上的名字 |
  | `provider` | 必填。`claude` 或 `codex` |
  | `bin` | 執行檔完整路徑（`command -v claude` 查）；不填就從 PATH 找 `claude`／`codex` |
  | `cwd` | 工作目錄，相對家目錄（預設＝家目錄） |
  | `model` | 模型；不填＝訂閱的預設 |
  | `permission` | `ask` 或 `full`，覆蓋整台的設定（`full` 只有管理員能設給跑在服務帳號底下的 agent） |
  | `memory`、`memoryDir` | Codex 開對話時會帶入家目錄的 Claude 記憶索引與 `CLAUDE.md`；`memory: false` 關掉，`memoryDir` 換目錄 |
  | `features` | Codex 的 `--enable` 功能清單（預設 `["default_mode_request_user_input"]`，拿掉的話 Codex 不能用提問卡片） |
  | `extraArgs` | 額外加給 CLI 的參數陣列 |
  | `remote` | 筆電上的 agent（第 10 步），填了就不用 `bin`、`cwd` |
- 帳號的選填欄位：`role: "viewer"`（只能看管理介面、不能改）、`groups`（第 9 步）。

> **改帳號設定的兩條路**：改 `users.json` 要**重啟**才生效（第 11 步的指令）。
> 在網頁「管理介面 → 帳號」改則立即生效，而且會存成 `data/users.json`——**之後一律以它為準**，再改 `users.json` 不會有作用
> （使用者自己在選單改 agent 名稱、權限、新增 agent 也會產生這個檔）。第一次用管理介面存檔之後，就都在網頁上改。

**執行權限**：預設 `ask`——agent 每次要改檔、跑指令都會跳卡片問你。
確定只有自己用、要讓它直接做事，可以在畫面右上角選單把「執行權限」切成全開（或 `secrets.env` 設 `AGENT_PERMISSION=full`）。
整台的預設只有管理員能改；各 agent 自己的設定，一般使用者只能在「每次問我」與「跟著整台」之間切——
除非他的 agent 是用**他自己的 Linux 帳號**執行（第 9 步），那他可以自己決定要不要全開。

**名稱與圖示**（選用）：主畫面名稱 `APP_NAME`；自己的圖示：

```bash
sudo apt install python3-pil fonts-dejavu-core
python3 tools/mkicons.py myhost '#0e2a47' '#14b8a6' '#ffffff' M    # 名稱 底色 氣泡色 字色 字母
# secrets.env 加 ICON_SET=myhost
```

已經有人把 App 裝到手機主畫面之後才換圖示，要把 `server.mjs` 的 `ICON_V` 加一，已安裝的 App 才會換新圖。

## 6. 先手動跑一次，再交給 systemd

```bash
cd ~/agent-web
node --env-file=secrets.env server.mjs
# 另一個終端機：
curl -s http://127.0.0.1:3960/healthz      # {"ok":true,"agents":[{"id":"claude","status":"stopped"}]}
```

（用 `node --env-file` 讀設定，跟 systemd 的讀法一樣；**不要**用 shell 的 `. ./secrets.env`，含空白或 JSON 的值會被弄壞。）

啟動時拒絕的訊息與原因：

| 訊息 | 原因 |
|---|---|
| `GOOGLE_CLIENT_ID／SESSION_SECRET（至少 32 字元）未設定，拒絕啟動` | secrets.env 沒填或沒讀到 |
| `WEB_TOKEN 太短（至少 16 字元），拒絕啟動` | 有設 WEB_TOKEN 但太短（不需要就留空） |
| `<路徑> 有錯：帳號清單是空的或讀不到` | `USERS_FILE` 路徑錯、JSON 格式錯，或清單是空的 |
| `跳過 <email>：家目錄 … 不存在`＋`沒有可用的帳號，拒絕啟動` | 每個帳號都被跳過；前面那幾行寫了各自的原因 |

沒問題就 Ctrl-C，改用 systemd：

```bash
mkdir -p ~/.config/systemd/user
cp deploy/agent-web.service.example ~/.config/systemd/user/agent-web.service
command -v node                             # 不在 /usr/local/bin 或 /usr/bin 的話，把它的目錄加進 unit 的 PATH
nano ~/.config/systemd/user/agent-web.service
systemctl --user daemon-reload
systemctl --user enable --now agent-web
sudo loginctl enable-linger walkie          # 沒人登入時也要一直跑
systemctl --user status agent-web
journalctl --user -u agent-web -f           # 看 log
```

## 7. nginx 與 HTTPS

照 [`deploy/nginx.example.conf`](deploy/nginx.example.conf) 加一個 server（整個網域）或 location（子路徑）。
**一定要帶 `X-Real-IP`**、關掉 buffering、上傳上限 48m。憑證用 certbot：

```bash
sudo apt install nginx certbot python3-certbot-nginx
sudo certbot --nginx -d walkie.example.com
sudo nginx -t && sudo systemctl reload nginx
curl -s https://walkie.example.com/healthz  # 經代理只會回 {"ok":true}
```

掛在子路徑（`https://example.com/walkie/`）時，`PUBLIC_URL` 要寫到子路徑，nginx 要帶 `X-Forwarded-Prefix`。
**建議還是給 Walkie 一個獨立子網域**：同一個網域上其他服務的任何 XSS，都能用登入者的身分呼叫 Walkie 的 API（cookie 的 Path 擋不住同源腳本）。

## 8. 第一次登入與驗收

用手機或電腦開 `PUBLIC_URL`：

- [ ] 用 Google 登入（清單裡的帳號）。**不要在 LINE 等 App 內建瀏覽器登入**，Google 會擋——用 Chrome／Safari 開。
- [ ] 上方頁籤看得到你的 agent；送一句「你好」，agent 有回覆。
- [ ] 右上角選單：「5 小時／本週」用量查得到（訂閱登入正常的話）。
- [ ] 管理員：選單「管理介面」打得開。
- [ ] 選單「安裝到主畫面」可以裝成 App；「通知」可以開推播並送測試。
- [ ] 不在清單的 Google 帳號登不進來。

## 9. 多使用者：同事用自己的 Linux 帳號（選用）

讓每位同事的 agent 用**他自己的 Linux 帳號與訂閱**執行（看不到服務帳號的檔案）。需要 root 跑一次：

```bash
cd ~walkie/agent-web
sudo AGENT_WEB_USER=walkie sh deploy/run-as-setup.sh alice bob
```

它會：建 `agentweb-users` 群組與帳號（鎖密碼、家目錄 750）、安裝 `/usr/local/lib/agent-web/{launch,groups,ssh-log}`
與只准這三支的 sudoers、裝全系統共用的 `/usr/local/bin/claude` 和 `codex`。可以重跑；`AW_UPGRADE=1` 更新 CLI。
可調的位置：`AGENT_WEB_GROUPS_DIR`（群組資料夾，預設 `/srv/agent-web/groups`）、`AGENT_WEB_TEAM_DIR`
（團隊共用 `CLAUDE.md`，預設 `/srv/agent-web`）、`AGENT_WEB_KEY_FILE`（要和 `KEY_HOME_FILE` 一樣）。

然後在管理介面「帳號」頁（或還沒用過管理介面的話，改 users.json 再重啟）加同事：`"home": "/home/alice"`，agent 的 `bin` 用 `/usr/local/bin/claude`。
同事登入後在右上角選單「訂閱登入」綁他自己的訂閱；要 SSH 進來的話在「SSH 金鑰」貼自己的公鑰。

> 服務帳號的家目錄建議設成 750，同事讀不到。

## 10. 筆電上的 agent（選用）

讓 Walkie 驅動**你自己電腦上**的 Claude Code（不是主機上的）：電腦主動用 ssh 反向通道連到主機，訂閱憑證不離開電腦。

1. 電腦上要能 `ssh <主機>` 免密碼登入服務帳號；把這個 repo 也 clone 到電腦的 `~/agent-web`。
2. 建 `~/.config/agent-web-connector/config.json`：

   ```json
   { "bin": "/home/me/.local/bin/claude", "cwd": "/home/me/projects", "permissionMode": "auto",
     "hosts": ["walkie-host"], "remoteName": "laptop" }
   ```

   | 欄位 | 說明 |
   |---|---|
   | `bin`、`cwd` | 電腦上的 claude 執行檔、工作目錄 |
   | `hosts` | 要連的主機（`~/.ssh/config` 的 Host 名稱），每台一條通道、一個獨立的 claude |
   | `remoteName` | 主機上 socket 的名字（預設 `laptop`），要和主機上 agent 設定的 `remote` 一樣 |
   | `permissionMode` | `auto`（預設）、`default`、`acceptEdits`、`plan`；不接受 `bypassPermissions`——要同意的動作變成網頁上的核准卡片 |
   | `model`、`addDirs` | 選填：模型、額外允許存取的目錄（陣列） |
   | `uploads` | 網頁傳來的附檔放哪（相對家目錄，預設 `agent-web-uploads`） |
   | `readOnly` | 選填：`true`＝唯讀，claude 只有讀檔與搜尋，範圍限 `cwd`、`addDirs`，讀不到 `.env`、金鑰、`.git`。要開給外部 App（OAuth）的話一定要設 |
   | `appendSystemPrompt`、`denyRead` | 選填：附加說明；唯讀時另外不准讀的路徑（陣列，權限規則寫法，如 `//home/me/x/**`） |
   | `idleStopMin` | 斷線且閒置多久收掉 claude（分鐘，預設 60；對話會保留） |

   設定檔位置可以用環境變數 `AWC_CONFIG` 換；主機端的 socket 固定在服務帳號的 `~/.config/agent-web/remote/`
   （主機的 `secrets.env` 不要改 `AGENT_WEB_REMOTE_DIR`，否則通道對不上）。
   要同時跑第二個（例如一個平常用、一個唯讀）：複製那兩個 service，用 `AWC_CONFIG` 指另一份設定、`AWC_RUN` 指另一個 socket 目錄，`remoteName` 取不同名字。
3. `cp connector/*.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now agent-web-connector agent-web-tunnel@walkie-host`
   （node 不在 `/usr/local/bin`、`/usr/bin` 的話，把它的目錄加進 `agent-web-connector.service` 的 PATH）
4. 主機上，在**管理員自己的帳號**加一個 agent（管理介面「帳號」頁）：`{ "id": "laptop", "name": "我的筆電", "provider": "claude", "remote": "laptop" }`。
   只有本人用 Google 登入才能操作它（本機 Bearer、注入金鑰、其他帳號都不行）。

## 11. 更新

```bash
cd ~/agent-web
deploy/restart-when-idle.sh 1800 -- git pull --ff-only
```

等所有 agent 閒置那一刻才換檔、換完馬上重啟（不會砍掉正在做的工作）。**不要先 `git pull` 再重啟**：
等待期間打開的頁面會拿到新前端配舊後端。

要重啟時不中斷正在做的工作：設 `AW_HANDOFF=1`，並把 unit 的 `KillMode` 改成 `process`。

## 12. 備份與資料

`data/` 是全部的執行資料（不進版本庫）：

| 檔案 | 內容 |
|---|---|
| `users.json` | 在管理介面存過帳號設定後的正本（優先於 `USERS_FILE`）；`users.json.bak`、`users-history/` 是改之前的版本 |
| `settings.json` | 執行權限、語音判斷模型設定（含金鑰，600） |
| `<agent>.state.json`／`.history.json` | 每個 agent 的 session id 與畫面紀錄 |
| `keys.json`、`key-audit.jsonl` | 金鑰中心（只存雜湊）與稽核 |
| `vapid.json`、`push-subs.json`、`notifications.jsonl` | 推播金鑰（刪掉＝所有裝置要重開推播）、訂閱、通知 |
| `usage.jsonl` | 用量紀錄（不含對話內容） |
| `uploads/` | 網頁上傳給 agent 的附檔 |
| `tokens.json`、`sshkeys.json` | 訂閱 token 與 SSH 公鑰的末四碼、時間等紀錄（不存 token 本身） |
| `groups-known.json`、`auth-debug/`、`speak/` | 群組同步紀錄、訂閱登入失敗時的畫面（遮過）、語音改寫程序的工作目錄 |
| `voice-terms.txt` | （選用）語音辨識常見誤聽與團隊用詞，一段文字 |

備份 `secrets.env`、`users.json`、`data/` 即可。

## 13. 疑難排解

| 症狀 | 原因與處理 |
|---|---|
| Google 登入按了沒反應／一片白 | JavaScript 來源沒加這個網域；或在 LINE 等 App 內建瀏覽器裡開 |
| 登入後說不在名單 | users.json 沒這個 email；或他的家目錄有問題被跳過（看 `journalctl --user -u agent-web`） |
| agent 回「沒辦法回覆」 | 這個家目錄沒有登入訂閱：右上角「訂閱登入」 |
| 回「額度用完了」 | 訂閱的 5 小時／每週額度到了，畫面會寫幾點恢復 |
| 每一步都跳卡片問 | 執行權限是 `ask`（預設）；確定要全開再切 |
| 用量「查不到」 | 用的是 API key 不是訂閱，或筆電上的 agent（不支援） |
| 畫面怪怪的、按鈕不見 | 更新後舊頁面還開著：選單「重新整理畫面」 |
| 測試 | 見 README「測試」 |
