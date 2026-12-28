#!/bin/sh
# 測試用的假 agent（不叫真的模型）：只把「我是誰、HOME、工作目錄、有沒有拿到 token（長度）」印到 stderr 就結束。
# root 安裝：install -m 755 <程式目錄>/test/fake-agent.sh /usr/local/bin/aw-fake-agent
# 語音口語改寫（只有它帶 --system-prompt）：每收到一則就回一個 stream-json result，內容是「我是誰、有沒有 token、有沒有關思考」
case " $* " in *" --system-prompt "*)
  while read -r _line; do
    printf '{"type":"result","is_error":false,"result":"SPEAK user=%s token=%s think=%s"}\n' "$(id -un)" "${CLAUDE_CODE_OAUTH_TOKEN:+set}" "${MAX_THINKING_TOKENS:-}"
  done; exit 0 ;;
esac
# auth login：模擬官方 `claude auth login`（印授權網址、讀授權碼；good#code 才成功，寫 ~/.claude/.credentials.json）；auth logout：測試收尾用，刪掉假憑證
if [ "${1:-}" = auth ] && [ "${2:-}" = login ]; then
  echo "Browser didn't open? Use the url below to sign in"
  echo "https://claude.com/cai/oauth/authorize?code=true&client_id=fake&state=$(id -un)"
  printf 'Paste code here if prompted > '
  read -r code
  if [ "$code" = "good#code" ]; then mkdir -p "$HOME/.claude"; echo '{"claudeAiOauth":{"fake":true}}' > "$HOME/.claude/.credentials.json"; echo "Login successful."; else echo "Login failed: That code wasn't accepted. It may be incomplete, expired, already used, or from an earlier sign-in attempt."; fi
  sleep 1; exit 0
fi
if [ "${1:-}" = auth ] && [ "${2:-}" = logout ]; then rm -f "$HOME/.claude/.credentials.json"; echo "Logged out"; exit 0; fi
# -p（登入後的實際驗證／「測試」鈕）：回一筆 JSON result，內容是「我是誰、HOME、工作目錄、有沒有拿到 token」
case " $* " in *" --output-format json "*)
  printf '{"type":"result","is_error":false,"result":"FAKE user=%s home=%s pwd=%s token=%s"}\n' "$(id -un)" "$HOME" "$(pwd)" "${CLAUDE_CODE_OAUTH_TOKEN:+set:${#CLAUDE_CODE_OAUTH_TOKEN}}"
  exit 0 ;;
esac
# setup-token：模擬 claude setup-token 的授權流程（印授權網址、讀授權碼；good#code 才給 token）
if [ "${1:-}" = setup-token ]; then
  echo "Browser didn't open? Use the url below to sign in"
  echo "https://claude.com/cai/oauth/authorize?code=true&client_id=fake&state=$(id -un)"
  printf 'Paste code here if prompted > '
  read -r code
  if [ "$code" = "good#code" ]; then echo "Your OAuth token (valid for 1 year): sk-ant-oat01-FAKE$(id -un)AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA-abcd"; else echo "OAuth error: That code wasn't accepted."; fi
  sleep 1; exit 0
fi
echo "FAKE user=$(id -un) home=$HOME pwd=$(pwd) token=${CLAUDE_CODE_OAUTH_TOKEN:+set:${#CLAUDE_CODE_OAUTH_TOKEN}}" >&2
sleep 1
