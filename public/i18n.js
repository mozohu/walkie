// 前端多國語系：server 把該語言的字典嵌在 window.__I18N__（見 i18n.mjs），這裡提供
//   t(原文[, 參數])   翻譯；找不到就回原文。參數用 {0}、{name} 佔位
//   I18N.apply(root)  把靜態 HTML 裡「整段剛好等於某個 key」的文字節點與 title／placeholder／alt／aria-label 換掉
//   I18N.lang／I18N.set(lang)  目前語言／切換（寫 cookie 讓 server 下次嵌對字典，然後重新整理）
(function () {
  const inj = window.__I18N__ || {};
  const d = inj.d || {};
  const I18N = { lang: inj.lang || 'zh-Hant', names: inj.names || { 'zh-Hant': '繁體中文' }, supported: inj.supported || ['zh-Hant'], d };
  // 參數值本身若也是字典裡的原文（例：'5 小時額度'），一併翻
  function fill(s, p) { return p == null ? s : String(s).replace(/\{(\w+)\}/g, (m, k) => { if (!(k in p)) return m; const v = p[k]; return typeof v === 'string' && d[v] != null ? d[v] : String(v); }); }
  function t(s, p) { if (s == null) return s; const r = d[s]; return fill(r == null ? s : r, p); }
  const ATTRS = ['title', 'placeholder', 'alt', 'aria-label', 'data-i18n-value'];
  function apply(root) {
    root = root || document.body; if (!root) return;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    for (let n = w.currentNode; n; n = w.nextNode()) {
      if (n.nodeType === 3) {
        const p = n.parentNode; if (!p || p.tagName === 'SCRIPT' || p.tagName === 'STYLE') continue;
        const v = n.nodeValue, k = v.trim(); if (!k) continue;
        const r = d[k]; if (r != null && r !== k) n.nodeValue = v.replace(k, r);
      } else {
        for (const a of ATTRS) { const v = n.getAttribute && n.getAttribute(a); if (v) { const r = d[v]; if (r != null) n.setAttribute(a, r); } }
        if (n.tagName === 'INPUT' && (n.type === 'button' || n.type === 'submit') && d[n.value] != null) n.value = d[n.value];
        if (n.tagName === 'OPTION' && d[n.textContent] != null) n.textContent = d[n.textContent];
      }
    }
  }
  function set(lang) {
    if (!I18N.supported.includes(lang)) return;
    document.cookie = `aw_lang=${lang}; path=/; max-age=31536000; samesite=lax`;
    try { localStorage.setItem('aw-lang', lang); } catch {}
    location.reload();
  }
  I18N.t = t; I18N.apply = apply; I18N.set = set; I18N.fill = fill;
  window.I18N = I18N; window.tt = t;   // 全域叫 tt：t 太常被當區域變數
  document.documentElement.lang = I18N.lang;
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => apply(document.body));
  else apply(document.body);
})();
