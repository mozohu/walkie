// pwa-install.js —— 可安裝 PWA 的判定與動作（原生 JS，無框架）。
//
// 用法：
//   import { pwaInstall } from './pwa-install.js';
//   const pwa = pwaInstall({ onChange: () => render() });
//   pwa.mode()      // 'none' | 'prompt' | 'chrome' | 'ios'
//   pwa.install()   // mode==='prompt' 時叫安裝視窗，回傳是否真的裝了
//   pwa.chromeIntentUrl()   // mode==='chrome' 時給 <a href>
//
// ★ 這個檔要在頁面很早期就被 import：beforeinstallprompt 發得很早，
//   等到元件掛載才監聽就接不到了。

const FLAG = 'pwa.installed';
const readFlag = () => { try { return localStorage.getItem(FLAG) === '1'; } catch { return false; } };
const setFlag = (v) => {
  try { v ? localStorage.setItem(FLAG, '1') : localStorage.removeItem(FLAG); }
  catch { /* 無痕模式等，忽略 */ }
};

export const isStandalone = () => {
  try {
    return window.matchMedia('(display-mode: standalone)').matches
      || window.navigator.standalone === true;
  } catch { return false; }
};

/** App 內建瀏覽器（WebView）偵測；不是的話回 null。 */
export const inAppBrowser = () => {
  const ua = navigator.userAgent || '';
  if (/\bLine\//i.test(ua)) return 'LINE';
  if (/FBAN|FBAV|FB_IAB/i.test(ua)) return 'Facebook';
  if (/Instagram/i.test(ua)) return 'Instagram';
  if (/MicroMessenger/i.test(ua)) return tt('微信');
  if (/; wv\)/i.test(ua)) return tt('App 內建瀏覽器');
  return null;
};

const isIos = () =>
  (/iPad|iPhone|iPod/.test(navigator.userAgent) && !window.MSStream)
  // iPadOS 13+ 的 UA 偽裝成 Mac，要靠觸控點數分辨
  || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);

/** Android WebView 跳不出去時的逃生門；必須放在真的 <a href>，JS 導頁會被擋。 */
export const chromeIntentUrl = () => {
  const u = new URL(location.href);
  return `intent://${u.host}${u.pathname}#Intent;scheme=https;package=com.android.chrome;end`;
};

let deferred = null;
let installed = isStandalone() || readFlag();
let notify = () => {};
if (isStandalone()) setFlag(true);

if (typeof window !== 'undefined') {
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();           // 不擋的話 Chrome 自己跳迷你橫幅，時機就不受控
    deferred = e;
    // 會發這個事件＝現在沒裝。裝過又移除的，記號要跟著清掉，按鈕才回得來。
    installed = false; setFlag(false);
    notify();
  });
  window.addEventListener('appinstalled', () => {
    installed = true; deferred = null; setFlag(true); notify('installed');
  });
  // 權威查詢（Chrome Android）：非 standalone 時校正記號，解除安裝才不會卡在「已安裝」
  const g = navigator.getInstalledRelatedApps;
  if (typeof g === 'function' && !isStandalone()) {
    g.call(navigator).then((apps) => {
      const has = Array.isArray(apps) && apps.length > 0;
      installed = has; setFlag(has); notify();
    }).catch(() => { /* 不支援或被拒就維持現有判斷 */ });
  }
}

export function pwaInstall({ onChange } = {}) {
  if (onChange) notify = onChange;

  /** 'none' 不顯示｜'prompt' 可直接叫安裝視窗｜'chrome' 要先跳外部瀏覽器｜'ios' 教分享選單 */
  function mode() {
    if (installed || isStandalone()) return 'none';
    if (inAppBrowser()) return 'chrome';
    if (deferred) return 'prompt';
    if (isIos()) return 'ios';
    // 桌機已裝過、或瀏覽器判定不可安裝 → 不要放一顆按了沒反應的按鈕
    return 'none';
  }

  async function install() {
    const e = deferred;
    if (!e) return false;
    deferred = null;              // 事件只能用一次，先清掉避免重複呼叫報錯
    try {
      await e.prompt();
      const { outcome } = await e.userChoice;
      if (outcome === 'accepted') { installed = true; setFlag(true); notify('installed'); return true; }
    } catch (err) {
      // 使用者關掉視窗不是錯誤；但程式錯誤被一起吞掉就很難查，要印出來
      if (err instanceof ReferenceError || err instanceof TypeError) console.error('[pwa] install 失敗', err);
    }
    notify();
    return false;
  }

  return { mode, install, chromeIntentUrl, inAppBrowser, isStandalone };
}
