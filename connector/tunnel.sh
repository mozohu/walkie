#!/bin/sh
# 筆電 → 主機的反向通道（systemd agent-web-tunnel@<host>）：把筆電的 <RUN>/<host>.sock 帶到那台的
# ~/.config/agent-web/remote/<remoteName>.sock。remoteName 寫在連接器設定檔（預設 laptop），
# 要和主機上 agent 設定的 "remote" 一樣。
# 用 unix socket 不用 TCP 埠：目錄 700，同台的其他 Linux 帳號連不到。
set -eu
CONF=${AWC_CONFIG:-$HOME/.config/agent-web-connector/config.json}
N=$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("remoteName","laptop"))' "$CONF" 2>/dev/null || echo laptop)
echo "$N" | grep -qE '^[a-z0-9-]{1,32}$' || { echo "remoteName 只能是小寫英數與 -：$N" >&2; exit 1; }
H=$1; L="${AWC_RUN:-${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/agent-web-connector}/$H.sock"
O="-o BatchMode=yes -o ControlMaster=no -o ControlPath=none -o ConnectTimeout=15 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -o LogLevel=ERROR"
# 伺服器端預設不會清掉上次留下的 socket 檔（StreamLocalBindUnlink no），先刪再綁
R=$(ssh $O -- "$H" 'umask 077; d=$HOME/.config/agent-web/remote; mkdir -p "$d" && chmod 700 "$d" && rm -f "$d/'"$N"'.sock" && echo "$d/'"$N"'.sock"' | tail -1)
[ -n "$R" ]
exec ssh -N -T $O -o ExitOnForwardFailure=yes -o ClearAllForwardings=no -o ForwardAgent=no -R "$R:$L" -- "$H"
