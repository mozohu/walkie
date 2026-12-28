// 自己畫的下拉選單
//
// 只把 <select> 的外框換掉是不夠的：**點開之後那張選項清單是作業系統畫的**，
// CSS 碰不到，Android 和桌機長得完全不一樣。所以這裡把每個 select 換成
// 「一顆按鈕＋我們自己的清單」，原本的 select 留著但隱藏，值與 change 事件照舊，
// 其他程式（取值、設值、addEventListener('change')）完全不用改。
//
// 用法：enhanceSelects(root)；之後動態產生的 select 再呼叫一次就好。
// 鍵盤：Enter／空白／上下鍵開啟，上下移動，Enter 選取，Esc 關閉。
(function () {
  const CSS = '\n.dd { position: relative; display: inline-flex; min-width: 0; }\n.dd > select { position: absolute; inset: 0; opacity: 0; pointer-events: none; }\n.dd-btn { display: inline-flex; align-items: center; gap: 8px; width: 100%; min-width: 0;\n  font: inherit; color: var(--ink); background: var(--bg); border: 1px solid var(--line); border-radius: 8px;\n  padding: 8px 10px; cursor: pointer; text-align: left; }\n.dd-btn .dd-lab { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }\n.dd-btn .dd-ar { flex: none; width: 12px; height: 8px; opacity: .65; }\n.dd-btn:focus-visible { outline: 2px solid color-mix(in srgb, var(--accent) 50%, transparent); outline-offset: 1px; }\n.dd.open .dd-btn { border-color: var(--accent); }\n.dd[disabled] .dd-btn { opacity: .55; cursor: default; }\n.dd-list { position: absolute; z-index: 60; left: 0; min-width: 100%; max-height: 50vh; overflow: auto;\n  background: var(--panel); color: var(--ink); border: 1px solid var(--line); border-radius: 10px;\n  box-shadow: 0 10px 30px rgba(0,0,0,.22); padding: 6px; margin: 4px 0 0; }\n.dd-list button { display: block; width: 100%; text-align: left; font: inherit; color: inherit;\n  background: transparent; border: 0; border-radius: 6px; padding: 8px 10px; cursor: pointer; white-space: nowrap; }\n.dd-list button:hover, .dd-list button.cur { background: var(--tool-bg); }\n.dd-list button[aria-selected=true] { font-weight: 600; color: var(--accent); }\n/* chip 版（管理介面那幾顆）：圓角到底、字小一點 */\n.dd.chip .dd-btn { border-radius: 999px; padding: 3px 12px; font-size: 13px; background: transparent; }\n';
  let styled = false;
  const ARROW = '<svg class="dd-ar" viewBox="0 0 12 8" aria-hidden="true"><path d="M1 1l5 5 5-5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function addStyle() {
    if (styled) return; styled = true;
    const st = document.createElement('style'); st.textContent = CSS; document.head.append(st);
  }

  function build(sel) {
    if (sel.dataset.dd) return;
    sel.dataset.dd = '1';
    addStyle();
    const wrap = document.createElement('span');
    wrap.className = 'dd' + (sel.classList.contains('chip') ? ' chip' : '');
    if (sel.style.cssText) wrap.style.cssText = sel.style.cssText;      // 版面用的 flex／寬度跟著搬過去
    sel.parentNode.insertBefore(wrap, sel);
    wrap.append(sel);

    const btn = document.createElement('button');
    btn.type = 'button'; btn.className = 'dd-btn';
    btn.setAttribute('aria-haspopup', 'listbox'); btn.setAttribute('aria-expanded', 'false');
    if (sel.getAttribute('aria-label')) btn.setAttribute('aria-label', sel.getAttribute('aria-label'));
    btn.innerHTML = '<span class="dd-lab"></span>' + ARROW;
    wrap.append(btn);
    const lab = btn.querySelector('.dd-lab');

    let list = null, idx = -1;
    const opts = () => [...sel.options];
    const paint = () => {
      const o = sel.selectedOptions[0];
      lab.textContent = o ? o.textContent : '';
      btn.disabled = sel.disabled;
      wrap.toggleAttribute('disabled', sel.disabled);
    };
    const close = () => {
      if (!list) return;
      list.remove(); list = null; wrap.classList.remove('open'); btn.setAttribute('aria-expanded', 'false');
    };
    const pick = (i) => {
      const o = opts()[i]; if (!o || o.disabled) return;
      if (sel.selectedIndex !== i) {
        sel.selectedIndex = i;
        sel.dispatchEvent(new Event('input', { bubbles: true }));
        sel.dispatchEvent(new Event('change', { bubbles: true }));
      }
      paint(); close(); btn.focus();
    };
    const open = () => {
      if (list || sel.disabled) return;
      list = document.createElement('div');
      list.className = 'dd-list'; list.setAttribute('role', 'listbox');
      opts().forEach((o, i) => {
        const b = document.createElement('button');
        b.type = 'button'; b.textContent = o.textContent; b.setAttribute('role', 'option');
        b.setAttribute('aria-selected', String(i === sel.selectedIndex));
        if (o.disabled) b.disabled = true;
        b.onclick = (e) => { e.stopPropagation(); pick(i); };
        list.append(b);
      });
      wrap.append(list); wrap.classList.add('open'); btn.setAttribute('aria-expanded', 'true');
      idx = sel.selectedIndex;
      // 往上開：下面放不下的時候
      const r = list.getBoundingClientRect();
      if (r.bottom > innerHeight - 8) { list.style.top = 'auto'; list.style.bottom = '100%'; list.style.margin = '0 0 4px'; }
      list.children[idx]?.scrollIntoView({ block: 'nearest' });
    };
    const move = (d) => {
      const n = opts().length; if (!n) return;
      for (let k = 1; k <= n; k++) {
        const i = (idx + d * k + n * k) % n;
        if (!opts()[i].disabled) { idx = i; break; }
      }
      [...(list?.children || [])].forEach((b, i) => b.classList.toggle('cur', i === idx));
      list?.children[idx]?.scrollIntoView({ block: 'nearest' });
    };

    btn.onclick = (e) => { e.stopPropagation(); list ? close() : open(); };
    btn.onkeydown = (e) => {
      if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(e.key)) {
        e.preventDefault();
        if (!list) return open();
        if (e.key === 'Enter' || e.key === ' ') return pick(idx);
        move(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Escape') { close(); }
    };
    document.addEventListener('click', (e) => { if (!wrap.contains(e.target)) close(); });
    sel.addEventListener('change', paint);          // 程式改值時外觀跟著走
    new MutationObserver(paint).observe(sel, { childList: true, attributes: true, attributeFilter: ['disabled'] });
    paint();
  }

  window.enhanceSelects = function enhanceSelects(root) {
    for (const sel of (root || document).querySelectorAll('select:not([data-dd])')) build(sel);
  };
  addEventListener('DOMContentLoaded', () => window.enhanceSelects());
})();
