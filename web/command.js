/* 全局命令面板：⌘K / Ctrl+K。只做跳转与打开，不直接执行有副作用的动作。 */
(() => {
  'use strict';
  const RECENT_KEY = 'retail-link-command-recent-v1';
  let overlay = null, input = null, listEl = null, active = 0, items = [], lastFocus = null;

  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const app = () => window.RetailLinkAppState || {};
  const actions = () => window.RetailLinkActions || {};

  const PAGES = [
    {key: 'dashboard', label: '生意看板', group: '页面', go: () => document.querySelector('button.nav-item')?.click()},
    {key: 'inventory-overview', label: '库存概览', group: '页面', go: () => window.RetailLinkWorkspace?.activate('inventory-overview')},
    {key: 'inventory-detail', label: '库存明细', group: '页面', go: () => window.RetailLinkWorkspace?.activate('inventory-detail')},
    {key: 'inventory-schedule', label: '补货排期', group: '页面', go: () => window.RetailLinkWorkspace?.activate('inventory-schedule')},
    {key: 'profit-overview', label: '利润概览', group: '页面', go: () => window.RetailLinkWorkspace?.activate('profit-overview')},
    {key: 'profit-calc', label: '利润核算', group: '页面', go: () => window.RetailLinkWorkspace?.activate('profit-calc')},
    {key: 'profit-history', label: '核算记录', group: '页面', go: () => window.RetailLinkWorkspace?.activate('profit-history')},
    {key: 'price-overview', label: '比价概览', group: '页面', go: () => window.RetailLinkWorkspace?.activate('price-overview')},
    {key: 'price-products', label: '商品价格', group: '页面', go: () => window.RetailLinkWorkspace?.activate('price-products')},
    {key: 'price-records', label: '价格记录', group: '页面', go: () => window.RetailLinkWorkspace?.activate('price-records')},
    {key: 'price-matrix', label: '同品多地区', group: '页面', go: () => window.RetailLinkWorkspace?.activate('price-matrix')},
    {key: 'price-schedule', label: '定时任务', group: '页面', go: () => window.RetailLinkWorkspace?.activate('price-schedule')},
    {key: 'import', label: '数据导入', group: '页面', go: () => window.RetailLinkWorkspace?.activate('import')},
    {key: 'daily', label: '每日价格与销量', group: '页面', go: () => window.RetailLinkWorkspace?.activate('daily')},
    {key: 'operations', label: '经营核对', group: '页面', go: () => window.RetailLinkWorkspace?.activate('operations')},
    {key: 'config', label: '分析配置', group: '页面', go: () => window.RetailLinkWorkspace?.activate('config')},
    {key: 'data', label: '本地数据与记录', group: '页面', go: () => window.RetailLinkWorkspace?.activate('data')},
    {key: 'history', label: '历史记录', group: '页面', go: () => window.RetailLinkWorkspace?.activate('history')},
  ];
  const ACTION_ITEMS = [
    {key: 'act-import', label: '导入新文件', group: '动作', hint: '打开导入向导', go: () => actions().importWorkbook?.()},
    {key: 'act-brief', label: '导出今日经营简报', group: '动作', hint: 'HTML，可打印 PDF', go: () => actions().exportBrief?.()},
    {key: 'act-workbook', label: '导出看盘表', group: '动作', hint: '按当前筛选导出', go: () => actions().exportWorkbook?.()},
    {key: 'act-config', label: '分析配置', group: '动作', hint: '统计期间、字段与主题', go: () => actions().config?.()},
    {key: 'act-history', label: '历史快照', group: '动作', hint: '查看/恢复保存过的结果', go: () => actions().history?.()},
  ];

  function loadRecent() {
    try { const v = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]'); return Array.isArray(v) ? v : []; } catch { return []; }
  }
  function saveRecent(key) {
    try {
      const list = [key, ...loadRecent().filter(k => k !== key)].slice(0, 8);
      localStorage.setItem(RECENT_KEY, JSON.stringify(list));
    } catch {}
  }
  function allItems() {
    const products = (app().result?.products || []).map(p => ({
      key: 'product:' + p.id,
      label: p.name || p.id,
      group: '商品',
      hint: [p.code, p.id].filter(Boolean).join(' · '),
      go: () => actions().openProduct?.(p.id),
    }));
    const recentKeys = loadRecent();
    const recent = recentKeys.map(k => [...PAGES, ...ACTION_ITEMS, ...products].find(i => i.key === k)).filter(Boolean)
      .map(i => ({...i, group: '最近使用'}));
    return {pages: PAGES, actions: ACTION_ITEMS, products, recent};
  }

  function score(item, q) {
    const text = (item.label + ' ' + (item.hint || '') + ' ' + item.group).toLowerCase();
    if (!q) return 1;
    if (text.includes(q)) return 2;
    return 0;
  }

  function buildResults() {
    const q = (input.value || '').trim().toLowerCase();
    const data = allItems();
    if (!q) {
      const list = [...data.recent.slice(0, 6), ...data.pages.slice(0, 6)];
      items = dedupe(list);
      return items;
    }
    const pool = [...data.pages, ...data.actions, ...data.products]
      .map(item => ({item, s: score(item, q)}))
      .filter(x => x.s > 0)
      .sort((a, b) => b.s - a.s || a.item.label.localeCompare(b.item.label, 'zh-CN'))
      .slice(0, 20)
      .map(x => x.item);
    items = dedupe(pool);
    return items;
  }
  function dedupe(list) {
    const seen = new Set();
    return list.filter(i => i && !seen.has(i.key) && seen.add(i.key));
  }

  function render() {
    buildResults();
    if (active >= items.length) active = Math.max(0, items.length - 1);
    if (!items.length) {
      listEl.innerHTML = '<div class="cmd-empty">没有匹配的页面、动作或商品。<br><small>商品只搜索当前快照；历史快照请在顶栏“快照”中切换。</small></div>';
      return;
    }
    let group = '';
    listEl.innerHTML = items.map((item, index) => {
      let head = '';
      if (item.group !== group) { group = item.group; head = '<div class="cmd-group">' + esc(group) + '</div>'; }
      const hint = item.hint ? '<small>' + esc(item.hint) + '</small>' : '';
      return head + '<button type="button" class="cmd-item' + (index === active ? ' active' : '') + '" data-cmd-index="' + index + '" role="option" aria-selected="' + (index === active) + '"><span>' + esc(item.label) + '</span>' + hint + '</button>';
    }).join('');
  }

  function choose(index) {
    const item = items[index];
    if (!item) return;
    saveRecent(item.key);
    close();
    try { item.go?.(); } catch {}
  }
  function move(delta) {
    if (!items.length) return;
    active = (active + delta + items.length) % items.length;
    render();
    listEl.querySelector('.cmd-item.active')?.scrollIntoView({block: 'nearest'});
  }

  function open() {
    if (overlay) return;
    lastFocus = document.activeElement;
    overlay = document.createElement('div');
    overlay.className = 'cmd-overlay';
    overlay.innerHTML = '<section class="cmd-panel" role="dialog" aria-modal="true" aria-label="命令面板"><div class="cmd-search"><span>⌘K</span><input class="cmd-input" placeholder="搜索页面、动作或商品…" aria-label="搜索页面、动作或商品" autocomplete="off"><button type="button" class="cmd-close" aria-label="关闭">Esc</button></div><div class="cmd-list" role="listbox"></div><div class="cmd-foot"><span>↑↓ 选择 · Enter 打开 · Esc 关闭</span><span>商品仅当前快照</span></div></section>';
    document.body.append(overlay);
    input = overlay.querySelector('.cmd-input');
    listEl = overlay.querySelector('.cmd-list');
    active = 0;
    input.addEventListener('input', render);
    input.addEventListener('keydown', event => {
      if (event.key === 'ArrowDown') { event.preventDefault(); move(1); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1); }
      else if (event.key === 'Enter') { event.preventDefault(); choose(active); }
      else if (event.key === 'Escape') { event.preventDefault(); close(); }
    });
    overlay.addEventListener('click', event => {
      if (event.target === overlay) return close();
      const item = event.target.closest('[data-cmd-index]');
      if (item) choose(Number(item.dataset.cmdIndex));
    });
    overlay.addEventListener('keydown', event => { if (event.key === 'Escape') close(); });
    render();
    input.focus();
  }
  function close() {
    if (!overlay) return;
    overlay.remove();
    overlay = null; input = null; listEl = null;
    lastFocus?.isConnected && lastFocus.focus();
  }

  function boot() {
    document.addEventListener('keydown', event => {
      if ((event.metaKey || event.ctrlKey) && String(event.key).toLowerCase() === 'k') {
        event.preventDefault();
        overlay ? close() : open();
      }
    });
    window.RetailLinkCommand = {open, close};
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
