/* Presentation-only enhancements; reuse the business modules' event handlers. */
(() => {
  'use strict';
  const key = 'retail-link-density-v1';
  let density = 'standard', queued = false;
  try { density = localStorage.getItem(key) === 'compact' ? 'compact' : 'standard'; } catch {}
  document.body.dataset.density = density;

  function enhance(page) {
    const head = page.querySelector('.price-head');
    if (head && !head.querySelector('.wb-page-actions')) {
      const actions = document.createElement('div'); actions.className = 'wb-page-actions';
      [...head.children].slice(1).forEach(node => actions.append(node)); head.append(actions);
      page.querySelectorAll('.price-toolbar [data-price="new"],.price-toolbar [data-price="store-new"],.price-toolbar [data-price="region-new"],.price-toolbar [data-price="export"],.price-toolbar [data-price="refresh-all"],.price-toolbar [data-price="need-login"]').forEach(button => actions.append(button));
    }
    const toolbar = page.querySelector('.price-toolbar');
    if (toolbar && !toolbar.dataset.wbEnhanced) {
      toolbar.dataset.wbEnhanced = '1';
      const secondary = [...toolbar.querySelectorAll('[data-price-filter="group"],[data-price-filter="platform"],[data-price-sort]')];
      if (secondary.length) {
        const details = document.createElement('details'); details.className = 'wb-secondary-filters';
        const summary = document.createElement('summary'); summary.textContent = '更多筛选';
        const fields = document.createElement('div'); fields.className = 'wb-filter-fields';
        secondary.forEach(node => { if (node.value && !['all', 'updated_desc'].includes(node.value)) details.open = true; fields.append(node); });
        details.append(summary, fields); toolbar.append(details);
      }
    }
    page.querySelectorAll('.row-actions').forEach(cell => {
      if (cell.querySelector('.wb-row-more')) return;
      const less = [...cell.querySelectorAll('[data-price="purge"],[data-price="pause"],[data-price="enable"],[data-price="store-delete"]')];
      if (!less.length) return;
      const more = document.createElement('details'); more.className = 'wb-row-more';
      const summary = document.createElement('summary'); summary.textContent = '更多';
      const actions = document.createElement('div'); actions.className = 'wb-more-actions';
      less.forEach(button => actions.append(button)); more.append(summary, actions); cell.append(more);
    });
    page.querySelectorAll('.table-wrap').forEach(wrap => {
      wrap.setAttribute('role', 'region');
      if (!wrap.hasAttribute('aria-label')) wrap.setAttribute('aria-label', (page.querySelector('h2,h1')?.textContent || '数据') + '表格');
    });
    page.querySelectorAll('.tt-bar').forEach(bar => {
      if (bar.querySelector('[data-wb-density]')) return;
      const label = document.createElement('label'); label.className = 'wb-density';
      label.innerHTML = '密度 <select data-wb-density aria-label="表格密度"><option value="standard">标准</option><option value="compact">紧凑</option></select>';
      const select = label.querySelector('select'); select.value = density;
      select.addEventListener('change', () => {
        density = select.value; document.body.dataset.density = density;
        document.querySelectorAll('[data-wb-density]').forEach(node => { node.value = density; });
        try { localStorage.setItem(key, density); } catch {}
      });
      bar.prepend(label);
    });
    page.querySelectorAll('input[placeholder],select').forEach(field => {
      if (field.hasAttribute('aria-label') || field.closest('label')) return;
      field.setAttribute('aria-label', field.getAttribute('placeholder') || field.options?.[0]?.textContent || '筛选条件');
    });
  }

  function scan() {
    document.querySelectorAll('.workspace-page,#app').forEach(enhance);
  }
  function schedule() {
    if (queued) return; queued = true;
    requestAnimationFrame(() => { queued = false; scan(); });
  }
  function boot() {
    scan();
    const host = document.getElementById('workspace-pages');
    const observer = new MutationObserver(schedule);
    if (host) observer.observe(host, {childList: true, subtree: true});
    const dashboard = document.getElementById('app');
    if (dashboard) observer.observe(dashboard, {childList: true, subtree: true});
    const context = document.createElement('div'); context.className = 'wb-price-context'; context.hidden = true;
    context.setAttribute('aria-live', 'polite'); document.querySelector('.topbar-right')?.prepend(context);
    let priceState = {present: false, scope: '全部地区'};
    const update = () => {
      context.hidden = !String(window.RetailLinkWorkspace?.activeKey || '').startsWith('price-');
      context.dataset.present = String(priceState.present);
      context.replaceChildren();
      const scope = document.createElement('span'); scope.textContent = priceState.scope || '全部地区';
      const account = document.createElement('strong'); account.textContent = priceState.present ? '账号已登录' : '账号未登录';
      context.append(scope, account);
    };
    document.addEventListener('retail-price-context', event => { priceState = event.detail; update(); });
    document.addEventListener('retail-workspace-change', () => { update(); schedule(); });
    update();
    window.RetailLinkWorkbench = {scan};
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
