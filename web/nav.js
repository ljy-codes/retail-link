/* 5 个一级入口；一级可折叠，数据支持三级菜单 */
(() => {
  'use strict';

  const textOf = node => (node.textContent || '').replace(/\s+/g, '');

  function parentButton(label, iconId, cls, extra = '') {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = cls;
    button.setAttribute('aria-expanded', 'false');
    button.innerHTML = '<svg class="icon"><use href="#i-' + iconId + '"/></svg><span>' + label + '</span><span class="nav-chev">›</span>' + extra;
    return button;
  }

  function listOf(items) {
    const list = document.createElement('div');
    list.className = 'nav-sub-list';
    for (const item of items) {
      if (item.classList.contains('nav-item')) item.classList.add('nav-sub');
      list.append(item);
    }
    return list;
  }

  function group(label, iconId, items, overviewKey = '') {
    const box = document.createElement('div');
    box.className = 'nav-group';
    box.dataset.navGroup = label;
    box.dataset.overviewKey = overviewKey;
    const button = parentButton(label, iconId, 'nav-item nav-parent');
    button.setAttribute('aria-label', label);
    const list = listOf(items);
    box.append(button, list);
    button.addEventListener('click', () => {
      const overviewActive = overviewKey && window.RetailLinkWorkspace?.activeKey === overviewKey;
      if (overviewKey && !overviewActive) {
        for (const other of document.querySelectorAll('nav[aria-label="主导航"] .nav-group')) {
          if (other !== box) {
            other.classList.remove('expanded');
            other.querySelector('.nav-parent')?.setAttribute('aria-expanded', 'false');
          }
        }
        box.classList.add('expanded');
        button.setAttribute('aria-expanded', 'true');
        window.RetailLinkWorkspace?.activate(overviewKey);
        return;
      }
      const expanded = !box.classList.contains('expanded');
      box.classList.toggle('expanded', expanded);
      button.setAttribute('aria-expanded', String(expanded));
    });
    return box;
  }

  function subgroup(label, items) {
    const box = document.createElement('div');
    box.className = 'nav-subgroup';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'nav-subgroup-title';
    button.setAttribute('aria-expanded', 'false');
    button.innerHTML = '<span>' + label + '</span><span class="nav-chev">›</span>';
    const list = document.createElement('div');
    list.className = 'nav-subgroup-list';
    for (const item of items) {
      if (item.classList.contains('nav-item')) item.classList.add('nav-sub');
      list.append(item);
    }
    box.append(button, list);
    button.addEventListener('click', () => {
      const expanded = !box.classList.contains('expanded');
      box.classList.toggle('expanded', expanded);
      button.setAttribute('aria-expanded', String(expanded));
    });
    return box;
  }

  function syncActiveGroup() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav) return;
    const active = nav.querySelector('button.nav-item.active');
    for (const box of nav.querySelectorAll('.nav-group, .nav-subgroup')) {
      const hasActive = Boolean(active && box.contains(active));
      box.classList.toggle('has-active', hasActive);
      if (hasActive) {
        box.classList.add('expanded');
        box.querySelector('.nav-parent, .nav-subgroup-title')?.setAttribute('aria-expanded', 'true');
      }
    }
  }

  function reorder() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav || nav.dataset.navReady === '1') return;
    const buttons = [...nav.querySelectorAll('button.nav-item')];
    const find = names => buttons.find(button => names.some(name => textOf(button) === name));
    const dashboard = find(['电商看盘', '生意看板']);
    const inventory = ['库存概览', '库存明细', '补货排期'].map(name => find([name])).filter(Boolean);
    const profit = ['利润概览', '利润核算', '核算记录'].map(name => find([name])).filter(Boolean);
    const price = ['比价概览', '商品价格', '价格记录', '同品多地区', '定时任务'].map(name => find([name])).filter(Boolean);
    const dataImport = find(['数据导入']);
    const merged = find(['合并导入']);
    const history = find(['历史记录']);
    const local = find(['本地数据与记录']);
    const daily = find(['每日价格与销量']);
    const operations = find(['经营核对']);
    const config = find(['分析配置']);
    if (dashboard) dashboard.querySelector('span:not(.nav-dot)').textContent = '生意看板';
    if (!dashboard || inventory.length !== 3 || profit.length !== 3 || price.length !== 5) return;

    const importGroup = subgroup('导入与记录', [dataImport, merged, history, local].filter(Boolean));
    const dailyGroup = subgroup('日常业务', [daily, operations].filter(Boolean));
    const configGroup = subgroup('设置', [config].filter(Boolean));
    const dataItems = [importGroup, dailyGroup, configGroup];

    nav.replaceChildren(
      dashboard,
      group('库存', 'box', inventory, 'inventory-overview'),
      group('利润', 'chart', profit, 'profit-overview'),
      group('比价', 'table', price, 'price-overview'),
      group('数据', 'grid', dataItems),
    );
    const label = document.querySelector('.workspace-label');
    if (label) {
      const badge = label.querySelector('span');
      label.textContent = '零售通工作台';
      if (badge) { badge.textContent = '本机版'; label.append(badge); }
    }
    nav.dataset.navReady = '1';
    syncActiveGroup();
  }

  function start() {
    setTimeout(reorder, 0);
    setTimeout(reorder, 300);
    document.addEventListener('retail-workspace-change', () => setTimeout(syncActiveGroup, 0));
    window.RetailLinkWorkspace?.onDocument?.(() => setTimeout(syncActiveGroup, 0));
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
