// agent-web service worker
// - /api/ 一律不碰（SSE 即時串流、登入、送訊息都要直接走網路）
// - 頁面（navigation）：網路優先，離線時退回快取的畫面殼
// - 圖示、manifest、pwa-install.js：先給快取、背景更新
// ★ 這支檔本身由伺服器送 no-cache，改版才會生效
// 語言：index.html 註冊時帶 ?lang=（sw.js?lang=en），這裡只有三句話，直接內建
const LANG = (() => { try { return new URL(self.location.href).searchParams.get('lang') || 'zh-Hant'; } catch { return 'zh-Hant'; } })();
const SW_I18N = {
  en: { '離線中，管理介面需要連線': 'Offline: the admin page needs a connection', '分享檔案': 'Shared file', '通知': 'Notification' },
  'zh-Hans': { '離線中，管理介面需要連線': '离线中，管理界面需要连线', '分享檔案': '分享文件', '通知': '通知' },
  ja: { '離線中，管理介面需要連線': 'オフラインです。管理画面には接続が必要です', '分享檔案': '共有ファイル', '通知': '通知' },
  ko: { '離線中，管理介面需要連線': '오프라인 상태입니다. 관리 화면은 연결이 필요합니다', '分享檔案': '공유 파일', '通知': '알림' },
};
const t = s => (SW_I18N[LANG] || {})[s] || s;
const CACHE = 'agent-web-v7';   // v7：多國語系（i18n.js／dropdown.js 改帶 ?v= 版本，舊快取整批清掉）；v2：圖示改成每台主機不同；v3：管理介面（admin）不寫進主畫面快取；v4：推播通知；v5：分享進來的東西；v6：語音辨識器卡死的修正
const SHELL = ['./', 'manifest.webmanifest', 'pwa-install.js'];
// 從別的 App（LINE、Chrome、相簿…）分享進來的東西先寄放在這個快取，頁面開起來再取走。
// ★ 一定要和畫面殼分開，activate 清舊快取時才不會把還沒取走的分享清掉。
const SHARE = 'agent-web-share';

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE && k !== SHARE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
// ── 分享進來──
// 已安裝的 PWA 會出現在 Android 的系統分享選單裡；LINE 訊息長按 → 分享 → 這個 App（主機的 APP_NAME），
// 系統就 POST 到 ./share。★在 service worker 裡接、不送到伺服器：
//   1. 這是外部發起的跨站導向，SameSite=Strict 的登入 cookie 不一定會送出去，送到伺服器會變成登入頁、東西就掉了；
//   2. 在這裡接就完全不碰網路，沒登入也先存著，登入後照樣取得到。
// 存好之後 303 轉回主畫面，頁面端 consumeShare() 把文字放進輸入框、檔案放進附件列。
async function stashShare(req, scope) {
  try {
    const fd = await req.formData();
    const files = fd.getAll('files').filter(f => f && typeof f === 'object' && f.size);
    const c = await caches.open(SHARE);
    await Promise.all(files.map((f, i) => c.put(new URL('./share-file-' + i, scope).href,
      new Response(f, { headers: { 'Content-Type': f.type || 'application/octet-stream', 'X-Share-Name': encodeURIComponent(f.name || (t('分享檔案') + (i + 1))) } }))));
    await c.put(new URL('./share-payload', scope).href, new Response(JSON.stringify({
      title: String(fd.get('title') || ''), text: String(fd.get('text') || ''),
      url: String(fd.get('url') || ''), files: files.length, at: Date.now(),
    }), { headers: { 'Content-Type': 'application/json' } }));
  } catch (err) { /* 收不到就算了，至少還是把人帶回主畫面 */ }
  return Response.redirect(new URL('./?share=1', scope).href, 303);
}

self.addEventListener('fetch', e => {
  const req = e.request;
  const scope0 = new URL(self.registration.scope);
  if (req.method === 'POST' && new URL(req.url).pathname === scope0.pathname + 'share') {
    e.respondWith(stashShare(req, scope0));
    return;
  }
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  const scope = new URL(self.registration.scope);
  if (url.origin !== scope.origin || !url.pathname.startsWith(scope.pathname)) return;   // Google 登入等外部資源不管
  const rel = url.pathname.slice(scope.pathname.length);
  if (rel.startsWith('api/') || rel === 'healthz' || rel === 'sw.js') return;

  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then(res => {
      // 只有主畫面才存成離線版（管理介面 admin 不能蓋掉它）
      if (res.ok && (rel === '' || rel === 'index.html')) { const copy = res.clone(); caches.open(CACHE).then(c => c.put('./', copy)); }
      return res;
    }).catch(() => rel === 'admin' ? new Response(t('離線中，管理介面需要連線'), { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } }) : caches.match('./')));
    return;
  }
  e.respondWith(caches.match(req).then(hit => {
    const net = fetch(req).then(res => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then(c => c.put(req, copy)); }
      return res;
    });
    if (hit) { net.catch(() => {}); return hit; }   // 離線時背景更新失敗不要變成未處理的錯誤
    return net;
  }));
});

// ── 推播通知（伺服器 push.mjs 送來的，內容已解密成 JSON）──
// 一律要 showNotification：Chrome 規定收到 push 一定要顯示通知，否則會被當成濫用而取消訂閱
self.addEventListener('push', e => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch { d = { body: e.data ? e.data.text() : '' }; }
  e.waitUntil(self.registration.showNotification(d.title || t('通知'), {
    body: d.body || '', tag: d.tag || d.id || undefined, renotify: Boolean(d.tag),
    icon: 'icons/icon-192.png', badge: 'icons/icon-192.png', data: { id: d.id || null, ts: d.ts || 0, url: d.url || null },
  }));
});
// 點通知：已經開著的 agent-web 就切過去並打開通知清單；沒開就開新的
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const { id, url } = e.notification.data || {};
  const target = url || new URL('./#notes' + (id ? '=' + id : ''), self.registration.scope).href;
  e.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
    const scope = self.registration.scope;
    const mine = wins.find(w => w.url.startsWith(scope));
    if (mine && url && /^\.\/#/.test(url)) { mine.postMessage({ type: 'open-link', url }); return mine.focus(); }      // 站內的那一串：用開著的視窗切過去
    if (mine && !url) { mine.postMessage({ type: 'open-notes', id }); return mine.focus(); }
    return self.clients.openWindow(new URL(target, scope).href);
  })());
});
