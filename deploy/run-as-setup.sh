#!/bin/sh
# 讓 agent-web（服務帳號，AGENT_WEB_USER 或 sudo 的呼叫者）能以其他 Linux 帳號執行 agent。以 root 執行，可重跑。
#   sh deploy/run-as-setup.sh                 只裝啟動程式＋sudoers＋群組
#   sh deploy/run-as-setup.sh alice bob …     另外建立這些帳號（一般帳號、鎖密碼、家目錄 750）
# 執行檔全系統共用一份：
#   /usr/local/bin/claude：照官方 install.sh 的做法抓 downloads.claude.ai 的原生單一執行檔＋sha256 校驗（AW_CLAUDE=0 跳過；AW_CLAUDE_BIN=<檔> 離線）
#   /usr/local/bin/codex ：GitHub release 的原生 musl 單一執行檔（AW_CODEX=0 跳過；AW_CODEX_TGZ=<codex-<arch>-unknown-linux-musl.tar.gz> 離線）
#     ＋同目錄的 codex-code-mode-host（同一版；缺了就補，不必 AW_UPGRADE）
#   已有就不動；AW_UPGRADE=1 重抓最新版。共用檔 root 擁有，同事跑的時候 launch 會關掉 Claude 自動更新（DISABLE_AUTOUPDATER=1），升級就再跑一次。
set -eu
# 服務帳號（跑 agent-web 的 Linux 帳號）：AGENT_WEB_USER，沒設就用 sudo 的呼叫者
SVC=${AGENT_WEB_USER:-${SUDO_USER:-}}
[ -n "$SVC" ] && [ "$SVC" != root ] || { echo '請設 AGENT_WEB_USER=<跑 agent-web 的帳號>，或用那個帳號 sudo 執行' >&2; exit 1; }
# 群組共用資料夾、團隊共用說明的位置，金鑰放進家目錄的檔名（要和 agent-web 的 KEY_HOME_FILE 一致）
GROUPS_DIR=${AGENT_WEB_GROUPS_DIR:-/srv/agent-web/groups}
TEAM_DIR=${AGENT_WEB_TEAM_DIR:-/srv/agent-web}
KEY_FILE=${AGENT_WEB_KEY_FILE:-service-key}
case "$GROUPS_DIR$TEAM_DIR" in *"'"*|*'|'*) echo '路徑不能有引號或 |' >&2; exit 1 ;; esac
echo "$KEY_FILE" | grep -qE '^[A-Za-z0-9._-]+$' || { echo 'AGENT_WEB_KEY_FILE 只能用英數 . _ -' >&2; exit 1; }
DIR=$(cd "$(dirname "$0")" && pwd)
getent group agentweb-users >/dev/null || groupadd agentweb-users
install -d -m 755 -o root -g root /usr/local/lib/agent-web
sed "s|^    KF=service-key .*|    KF=$KEY_FILE|" "$DIR/agent-web-launch" > /usr/local/lib/agent-web/launch.tmp
install -m 755 -o root -g root /usr/local/lib/agent-web/launch.tmp /usr/local/lib/agent-web/launch && rm -f /usr/local/lib/agent-web/launch.tmp
install -m 755 -o root -g root "$DIR/agent-web-ssh-log" /usr/local/lib/agent-web/ssh-log
sed "s|^BASE = .*|BASE = '$GROUPS_DIR'|" "$DIR/agent-web-groups" > /usr/local/lib/agent-web/groups.tmp
install -m 755 -o root -g root /usr/local/lib/agent-web/groups.tmp /usr/local/lib/agent-web/groups && rm -f /usr/local/lib/agent-web/groups.tmp
cat > /etc/sudoers.d/agent-web.tmp <<SUDO
# agent-web（$SVC）以 agentweb-users 群組裡的帳號啟動 agent；只准這一支入口程式（見 deploy/agent-web-launch）
$SVC ALL=(%agentweb-users) NOPASSWD: /usr/local/lib/agent-web/launch
# 管理介面「SSH 連線」：只吐出 agentweb-users 帳號的 SSH 登入／登出／金鑰被拒（見 deploy/agent-web-ssh-log）
$SVC ALL=(root) NOPASSWD: /usr/local/lib/agent-web/ssh-log
# 管理介面的「群組」：只能管 awg-* 群組的成員（限 agentweb-users 的帳號）與 $GROUPS_DIR（見 deploy/agent-web-groups）
$SVC ALL=(root) NOPASSWD: /usr/local/lib/agent-web/groups
SUDO
chmod 440 /etc/sudoers.d/agent-web.tmp
visudo -cf /etc/sudoers.d/agent-web.tmp >/dev/null && mv /etc/sudoers.d/agent-web.tmp /etc/sudoers.d/agent-web
# ── 全系統共用的執行檔（root 擁有、/usr/local/bin），所有同事共用；每人的記憶、組態、憑證在自己家目錄 ──
CLAUDE_BASE=https://downloads.claude.ai/claude-code-releases
have_ver() { "$1" --version 2>&1 | grep -v '^WARNING' | head -1; }
install_shared_claude() {
  [ "${AW_CLAUDE:-1}" != 0 ] || return 0
  if [ -x /usr/local/bin/claude ] && [ "${AW_UPGRADE:-0}" = 0 ]; then echo "共用 Claude Code：$(have_ver /usr/local/bin/claude)（已有；AW_UPGRADE=1 才更新）"; return 0; fi
  if [ -n "${AW_CLAUDE_BIN:-}" ]; then install -m 755 -o root -g root "$AW_CLAUDE_BIN" /usr/local/bin/claude; echo "共用 Claude Code：$(have_ver /usr/local/bin/claude)（從 $AW_CLAUDE_BIN）"; return 0; fi
  case "$(uname -m)" in x86_64|amd64) a=x64 ;; aarch64|arm64) a=arm64 ;; *) echo "不認得的架構 $(uname -m)，Claude Code 跳過"; return 0 ;; esac
  if ldd /bin/ls 2>&1 | grep -q musl; then platform="linux-$a-musl"; else platform="linux-$a"; fi
  ver=$(curl -fsSL "$CLAUDE_BASE/latest") || { echo "查不到 Claude Code 最新版，跳過"; return 0; }
  case "$ver" in [0-9]*.[0-9]*.[0-9]*) ;; *) echo "Claude Code 版本字串不對（$ver），跳過"; return 0 ;; esac
  sum=$(curl -fsSL "$CLAUDE_BASE/$ver/manifest.json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["platforms"][sys.argv[1]]["checksum"])' "$platform" 2>/dev/null || true)
  case "$sum" in ????????????????????????????????????????????????????????????????) ;; *) echo "Claude Code manifest 沒有 $platform，跳過"; return 0 ;; esac
  tmp=$(mktemp)
  curl -fsSL -o "$tmp" "$CLAUDE_BASE/$ver/$platform/claude" || { echo "下載 Claude Code 失敗，跳過（可用 AW_CLAUDE_BIN=<檔> 離線安裝）"; rm -f "$tmp"; return 0; }
  [ "$(sha256sum "$tmp" | cut -d' ' -f1)" = "$sum" ] || { echo "Claude Code 校驗失敗，跳過"; rm -f "$tmp"; return 0; }
  install -m 755 -o root -g root "$tmp" /usr/local/bin/claude; rm -f "$tmp"
  echo "共用 Claude Code：$(have_ver /usr/local/bin/claude)（新裝 $ver）"
}
# Codex 0.179 起跑終端機指令要另一支 codex-code-mode-host，而且只找「跟 codex 同一個目錄」的那支。
#   它是 release 裡另一個壓縮檔；少了它，對話正常、指令全部跑不了
#   （failed to spawn code-mode host /usr/local/bin/codex-code-mode-host: host executable was not found）。
#   版本要跟 codex 同一版，所以照已裝好的 codex 版號去抓，不抓 latest。沒有這個檔的舊版（404）就跳過。
#   離線：AW_CODEX_HOST_TGZ=<codex-code-mode-host-<arch>-unknown-linux-musl.tar.gz>
CODEX_HOST=/usr/local/bin/codex-code-mode-host
install_codex_host() {
  ver=$(/usr/local/bin/codex --version 2>/dev/null | sed -n 's/.* \([0-9][0-9.]*\).*/\1/p' | head -1)
  [ -n "$ver" ] || { echo "讀不到 Codex 版號，code-mode host 跳過"; return 0; }
  mark=/usr/local/share/agent-web/codex-code-mode-host.version
  if [ -x "$CODEX_HOST" ] && [ "$(cat "$mark" 2>/dev/null)" = "$ver" ]; then echo "共用 Codex code-mode host：$ver（已有）"; return 0; fi
  arch=$(uname -m); tmp=$(mktemp -d); tgz="${AW_CODEX_HOST_TGZ:-$tmp/host.tgz}"
  if [ ! -s "$tgz" ]; then
    curl -fsSL -o "$tgz" "https://github.com/openai/codex/releases/download/rust-v$ver/codex-code-mode-host-$arch-unknown-linux-musl.tar.gz" \
      || { echo "★下載 Codex code-mode host $ver 失敗（這一版若需要它，Codex 會跑不了指令；可用 AW_CODEX_HOST_TGZ=<檔> 離線安裝）"; rm -rf "$tmp"; return 0; }
  fi
  mkdir -p "$tmp/x"; tar -xzf "$tgz" -C "$tmp/x" || { echo "★Codex code-mode host 壓縮檔解不開，跳過"; rm -rf "$tmp"; return 0; }
  bin=$(find "$tmp/x" -maxdepth 2 -type f -name 'codex-code-mode-host*' | head -1)
  [ -n "$bin" ] || { echo "★Codex code-mode host 壓縮檔裡找不到執行檔，跳過"; rm -rf "$tmp"; return 0; }
  install -m 755 -o root -g root "$bin" "$CODEX_HOST"; rm -rf "$tmp"
  mkdir -p "$(dirname "$mark")"; echo "$ver" > "$mark"
  echo "共用 Codex code-mode host：$ver（新裝）"
}
install_shared_codex() {
  [ "${AW_CODEX:-1}" != 0 ] || return 0
  if [ -x /usr/local/bin/codex ] && [ "${AW_UPGRADE:-0}" = 0 ]; then echo "共用 Codex：$(have_ver /usr/local/bin/codex)（已有；AW_UPGRADE=1 才更新）"; install_codex_host; return 0; fi
  arch=$(uname -m)
  case "$arch" in x86_64|aarch64) ;; *) echo "不認得的架構 $arch，Codex 跳過"; return 0 ;; esac
  tmp=$(mktemp -d); tgz="${AW_CODEX_TGZ:-$tmp/codex.tgz}"
  if [ ! -s "$tgz" ]; then
    curl -fsSL -o "$tgz" "https://github.com/openai/codex/releases/latest/download/codex-$arch-unknown-linux-musl.tar.gz" \
      || { echo "下載 Codex 失敗，跳過（可用 AW_CODEX_TGZ=<檔> 離線安裝）"; rm -rf "$tmp"; return 0; }
  fi
  mkdir -p "$tmp/x"; tar -xzf "$tgz" -C "$tmp/x" || { echo "Codex 壓縮檔解不開，跳過"; rm -rf "$tmp"; return 0; }
  bin=$(find "$tmp/x" -maxdepth 2 -type f -name 'codex*' | head -1)
  [ -n "$bin" ] || { echo "Codex 壓縮檔裡找不到執行檔，跳過"; rm -rf "$tmp"; return 0; }
  install -m 755 -o root -g root "$bin" /usr/local/bin/codex; rm -rf "$tmp"
  echo "共用 Codex：$(have_ver /usr/local/bin/codex)（新裝）"
  install_codex_host
}
install_shared_claude
install_shared_codex
for u in "$@"; do
  if ! id "$u" >/dev/null 2>&1; then
    useradd -m -s /bin/bash -G agentweb-users -c "agent-web $u" "$u"
    passwd -l "$u" >/dev/null
  else
    usermod -aG agentweb-users "$u"
  fi
  # ★這支以 root 跑、而且會重跑；家目錄裡的東西使用者自己能改，root 若跟著 symlink 走就會被帶去改系統檔。
  # 所以家目錄本身不能是 symlink，裡面的目錄／檔案一律以該使用者身分建（runuser），他的 symlink 只能指到他本來就能動的東西
  [ -L "/home/$u" ] && { echo "/home/$u 是 symlink，跳過 $u" >&2; continue; }
  chmod 750 "/home/$u"
  as_user() { runuser -u "$u" -- "$@"; }
  # SSH 金鑰由使用者自己在 agent-web 設定（右上角選單「SSH 金鑰」）；這裡只確保檔案存在、權限對，不清掉已有的
  as_user sh -c 'umask 077; [ -L "$HOME/.ssh" ] && exit 1; mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh" && [ ! -L "$HOME/.ssh/authorized_keys" ] && { [ -e "$HOME/.ssh/authorized_keys" ] || : > "$HOME/.ssh/authorized_keys"; } && chmod 600 "$HOME/.ssh/authorized_keys"' \
    || { echo "$u：~/.ssh 或 authorized_keys 是 symlink，跳過" >&2; continue; }
  # 團隊共用說明（$TEAM_DIR/CLAUDE.md，服務帳號擁有、agentweb-users 只能讀）：使用者層級的 CLAUDE.md 連過去，每次開對話都會載入
  if [ -f "$TEAM_DIR/CLAUDE.md" ]; then
    as_user sh -c '[ -L "$HOME/.claude" ] && exit 1; mkdir -p "$HOME/.claude" && chmod 700 "$HOME/.claude" && ln -sfn "$1" "$HOME/.claude/CLAUDE.md"' sh "$TEAM_DIR/CLAUDE.md" \
      || echo "$u：~/.claude 是 symlink，團隊 CLAUDE.md 沒連" >&2
  fi
  echo "$u：帳號就緒（執行檔用共用的 /usr/local/bin/claude、/usr/local/bin/codex；舊版留在 ~/.local/bin 的個人安裝不會動）"
done
