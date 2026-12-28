#!/bin/sh
# 等所有 agent 都沒在工作、也沒在等使用者回答，才重啟 agent-web（重啟會砍掉正在跑的子程序）。
# 直接 systemctl restart 會砍掉 agent 正在做的工作（例如做到一半的語音任務），所以更新一律用這支。
#   deploy/restart-when-idle.sh [最多等幾秒，預設 1800] [-- 換檔指令…]
#
# ★換檔指令：等到閒置那一刻才換檔、換完馬上重啟，前端和後端同時上新版。
#   以前是「先換檔、再等閒置」：index.html 每次請求都讀磁碟，等待期間打開的頁面是新前端配舊後端，
#   新路由一律 404（標頭 logo 破圖就是這樣發生的）。換檔指令失敗就不重啟。
#   git 主機：  deploy/restart-when-idle.sh 1800 -- git pull --ff-only
#   靜態部署：  先 rsync 到 ~/agent-web-stage/，再 deploy/restart-when-idle.sh 1800 -- rsync -a ~/agent-web-stage/ ~/agent-web/
# 換檔可能換掉這支腳本本身，所以先複製一份到暫存檔再跑。
if [ -z "$RWI_COPY" ]; then
  tmp=$(mktemp "${TMPDIR:-/tmp}/restart-when-idle.XXXXXX") && cp "$0" "$tmp" || exit 1
  cd "$(dirname "$0")/.." || exit 1
  RWI_COPY="$tmp" exec sh "$tmp" "$@"
fi
trap 'rm -f "$RWI_COPY"' EXIT
MAX=1800
case "$1" in ''|--) ;; *) MAX=$1; shift ;; esac
[ "$1" = "--" ] && shift
# 埠：環境變數 PORT ＞ 程式目錄 secrets.env 的 PORT ＞ 3960（現在的目錄就是程式目錄，見上面的 cd）
[ -n "${PORT:-}" ] || PORT=$(sed -n 's/^PORT=\([0-9][0-9]*\)[[:space:]]*$/\1/p' secrets.env 2>/dev/null | tail -1)
PORT=${PORT:-3960}; waited=0; told=""; seen=""
# 等待時講明是哪一串在忙、哪一串在等主人回答（後者沒人回就會一直等）；名單變了就再印一次。
# 設 RWI_NOTIFY=<指令> 的話，每次名單裡「等回答」的那幾串變了，就用第一個參數帶著名單呼叫它（例如推播或通知主人）。
while :; do
  busy=$(curl -s -m 5 http://127.0.0.1:$PORT/healthz | python3 -I -c 'import json,sys
try: d=json.load(sys.stdin)
except Exception: print("down"); raise SystemExit
W={"working":"執行中","starting":"啟動中","waiting":"等主人回答"}; out=[]
for a in d["agents"]:
    rows=[(a["id"]+"/"+x["conversation"],x["status"],x.get("unread",0)) for x in a.get("busy",[])] or [(a["id"],a["status"],0)]
    out+=[(s!="waiting",n+" "+W.get(s,"忙")+("（%d 則還沒讀）"%u if u else "")) for n,s,u in rows if s in W or a.get("busy")]
print("、".join(t for _,t in sorted(out)))')
  [ -z "$busy" ] || [ "$busy" = "down" ] && break
  ask=$(printf '%s' "$busy" | sed 's/、/\n/g' | grep '等主人回答' | tr '\n' ' ')
  [ $waited -ge $MAX ] && { echo "等了 ${MAX} 秒還沒閒下來（$busy），不換檔、不重啟"; [ -z "$ask" ] || echo "卡在等主人回答的：$ask"; exit 1; }
  if [ "$busy" != "$seen" ]; then echo "$(date +%T) 還不能重啟，等：$busy"; seen=$busy; fi
  if [ "$ask" != "$told" ]; then told=$ask; if [ -n "$ask" ] && [ -n "$RWI_NOTIFY" ]; then $RWI_NOTIFY "$ask" || echo "通知沒送出去"; fi; fi
  sleep 10; waited=$((waited + 10))
done
if [ $# -gt 0 ]; then
  echo "閒置了，換檔：$*"
  "$@" || { echo "換檔失敗，不重啟"; exit 1; }
fi
systemctl --user restart agent-web && sleep 1.5 && systemctl --user is-active agent-web
