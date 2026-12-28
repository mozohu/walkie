# 安全說明

[English](SECURITY.md) ・ 繁體中文

## 先知道這件事

Walkie 把「在主機上執行 AI agent」交給一個網頁。**能登入的人，就能讓 agent 以那個家目錄的 Linux 帳號
讀寫檔案、執行指令。** 請把 Walkie 當成一個 SSH 入口來看待。

## 預設就有的保護

- **只有 Google 登入、只放行名單裡的帳號**。cookie 用 HMAC 簽章（14 天、HttpOnly、Secure、SameSite=Strict）。
- **服務只聽 127.0.0.1**，由反向代理對外。
- **執行權限預設 `ask`**：agent 每次要改檔、跑指令都要你在網頁上按同意。整台改成全開（`full`）只有管理員能做；
  單一 agent 切全開，一般使用者只能對**用他自己 Linux 帳號執行**的 agent 做（只影響他自己的家目錄），
  跑在服務帳號底下的 agent 只有管理員能切。
- **本機 Bearer token（`WEB_TOKEN`）只收本機直連**：連線必須來自 127.0.0.1／::1，而且沒有代理標頭。
  所以反向代理**一定要帶 `X-Real-IP`**（見 `deploy/nginx.example.conf`）。
- **AI 服務的憑證不經過 Walkie**：訂閱登入存在各人家目錄（`~/.claude/`、`~/.codex/`），Walkie 只是啟動官方 CLI。
- 金鑰中心只存金鑰的 sha256；明文只在發行時顯示一次。擁有者被移出帳號清單，他的金鑰立即失效。
- 不用登入就能用的只有：頁面本身、圖示、manifest、service worker、`/api/version`（版本雜湊）、`/api/config`（Google 用戶端 ID，
  前端本來就要知道）、`POST /share`（分享失敗時的說明頁）、`/healthz`（經代理只回 `{"ok":true}`）。
  `/api/inject` 要金鑰中心發的金鑰，或授權中心的身分權杖（`INJECT_REQUIRE_CERT=1` 只收後者）。`/api/notify`、`/keys/*`、帶 Bearer 的請求只收本機直連。
- **OAuth 連線（`OAUTH_REDIRECTS`，預設關閉）**：開了之後 `/oauth/register`、`/oauth/token`、`/oauth/revoke`、兩份 `/.well-known/` 文件不用登入。
  任何人都能註冊 App，擋冒名的是回呼網址清單（整串比對）、PKCE 和同意頁；所以清單只放你信任的 App，
  而且**不是自己剛按的連線不要同意**。同意後對方只能對勾選的 agent 送訊息；回覆要另外勾選才讀得到，而且只限它自己送的那則。
  勾了就等於把回覆內容交給對方公司。agent 記得同一個對話裡的其他事，提醒它不要寫出來只是指示、不是硬性隔離，介意的話給外部 App 一個專用的 agent。`data/oauth.json` 只存權杖的 sha256。
  外部 App 可能被它讀到的內容誤導而代送指令，全開權限的 agent 要不要勾請自己衡量。
  筆電上的 agent 只有唯讀連接器（`readOnly`）能開放，由筆電端限制工具與目錄，主機端改不了；`addDirs` 裡的內容等於可以傳給對方公司，只放你願意給的。`/api/inject` 一律不收筆電上的 agent。
- **速率限制**（只在記憶體，重啟歸零；超過回 429）：

  | 對象 | 上限 |
  |---|---|
  | Google 登入失敗 | 同一個 IP 10 分鐘 10 次 |
  | 注入 API：沒帶或不放行的金鑰 | 同一個 IP 10 分鐘 30 次 |
  | 注入 API：有效的金鑰 | 每把每分鐘 `INJECT_PER_MIN` 次（預設 120） |
  | OAuth 外部 App | 每條連線 10 分鐘 `OAUTH_SENDS_PER_10MIN` 則（預設 20） |

- **服務帳號碰同事家目錄時不跟 symlink**：上傳檔、附件下載、讀他的 `CLAUDE.md`／`MEMORY.md` 都用 `O_NOFOLLOW` 開檔，
  再用 `/proc/self/fd` 驗實際路徑在他家目錄底下、不在服務帳號的家目錄或 `data/`。root 跑的 `agent-web-groups`、`run-as-setup.sh`
  同樣不跟 symlink（家目錄裡的動作以該使用者身分執行）。
- 推播訂閱網址只收瀏覽器廠商的推播服務（Google／Mozilla／Apple／Microsoft；自架的用 `PUSH_ENDPOINT_HOSTS` 加），
  伺服器不會被拿來對內網發請求。回覆裡的**站外圖片不自動載入**，點了才顯示。
- 能對 agent 注入訊息的金鑰（`agent-inject`），非超級管理員只能掛在自己名下。`data/` 目錄 700。

## 你要自己做的

1. **一個訂閱只給一個人用。** 每位使用者綁他自己的 Claude／ChatGPT 訂閱（右上角「訂閱登入」）。
   把服務帳號的訂閱開給整個團隊共用，違反兩家的訂閱條款。
2. **全開權限只給自己用的主機。** `full` 等於「網頁上的人可以不經確認在主機上做任何事」。
3. **多使用者時用各自的 Linux 帳號**（INSTALL.zh-TW.md 第 9 步），服務帳號家目錄設 750；不要讓同事的 agent 跑在服務帳號底下。
4. **`secrets.env` 權限 600**，`data/` 不要放進版本庫或公開位置（裡面有推播金鑰、設定、對話紀錄）。
5. Google OAuth 用戶端的「已授權的 JavaScript 來源」只填你自己的網域。

## 已知限制

- **ask 模式對「agent 跑在服務帳號底下」的使用者不是安全邊界**：核准的是他自己。這類使用者等同服務帳號本身，
  所以多使用者請一律用各自的 Linux 帳號（第 9 步）。
- **登入後的一般操作沒有速率限制**：登入的人可以讓主機一直忙。在意的話在 nginx 加 `limit_req`。
- **「本機直連」包含同一台主機上的所有 Linux 帳號**：多使用者模式下，同事在主機上開 shell 就能連 127.0.0.1——
  看得到 `/healthz` 的完整 agent 清單、呼叫 `/keys/verify` 查驗金鑰（猜不到金鑰，但可以試）。
  `WEB_TOKEN` 只要不外洩，Bearer 仍然用不了。不希望這樣的話，同事不要給 shell（只用網頁）。
- **語音快速判斷器會把語音短句送到第三方**：設了 `JUDGE_API_KEY` 才會啟用，預設端點是 Vercel AI Gateway。
  不想外送就不要設（會退回規則判斷）。
  開了「自動分派」時，同一個服務也會收到訊息內容；認得出來的憑證會先遮掉，但只能盡量，不保證。
- 前端的 CSP 允許 inline script（`'unsafe-inline'`）。
- 「筆電上的 agent」：主機上的服務帳號若被入侵，入侵者能對筆電上的 claude 送話並按核准。連接器預設 `permissionMode: auto`
  （不用再按一次核准）；在意的話在連接器設定改成 `default`。
- 外站可以用表單 POST 到 `/share` 把文字預填進輸入框（不會自動送出）；送出前看一眼。
- 登出只清瀏覽器的 cookie；cookie 無狀態、14 天有效，無法撤銷單一裝置的 session。換 `SESSION_SECRET` 會讓所有人重新登入。
- `/api/inject` 的金鑰綁定 agentId 只是標示，實際能打的是金鑰擁有者看得到的所有 agent（設計如此，見 API.zh-TW.md）。
- agent 可能被它讀到的內容誤導（prompt injection）。核准與各自的 Linux 帳號只能限制損害，擋不住這件事本身。

## 回報漏洞

請**不要**開公開 issue。到 GitHub repo 的 **Security → Report a vulnerability**（私下回報，只有專案負責人看得到），
附上重現步驟；確認後會回覆處理時程。
