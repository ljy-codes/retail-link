/* 接地气菜单：统一命名并把技术入口收进「数据」分组 */
(() => {
  'use strict';

  function textOf(button) {
    return (button.textContent || '').replace(/\s+/g, '');
  }

  function reorder() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav || nav.dataset.navReady === '1') return;
    const buttons = [...nav.querySelectorAll('button.nav-item')];
    const find = (names) => buttons.find(button => names.some(name => textOf(button) === name));
    const dashboard = find(['电商看盘', '生意看板']);
    const inventory = find(['库存']);
    const profit = find(['利润']);
    const importButton = find(['数据导入']);
    const history = find(['历史记录']);
    const local = find(['本地数据与记录']);
    const config = find(['分析配置']);
    const daily = find(['每日价格与销量']);
    const merged = find(['合并导入']);
    const operations = find(['经营核对']);
    const priceCaption = [...nav.querySelectorAll('.nav-caption')].find(node => (node.textContent || '').includes('价格'));
    const priceProducts = find(['商品管理', '商品价格']);
    const priceRecords = find(['价格记录']);

    if (dashboard) dashboard.querySelector('span:not(.nav-dot)').textContent = '生意看板';
    if (priceCaption) priceCaption.textContent = '比价';
    if (priceProducts) { priceProducts.querySelector('span').textContent = '商品价格'; priceProducts.setAttribute('aria-label', '商品价格'); }

    const dataCaption = document.createElement('div');
    dataCaption.className = 'nav-caption';
    dataCaption.textContent = '数据';

    const order = [dashboard, inventory, profit, priceCaption, priceProducts, priceRecords, dataCaption,
      importButton, history, local, config, daily, merged, operations].filter(Boolean);
    for (const node of order) nav.append(node);

    const label = document.querySelector('.workspace-label');
    if (label) {
      const badge = label.querySelector('span');
      label.textContent = '零售通工作台';
      if (badge) {
        badge.textContent = '本机版';
        label.append(badge);
      }
    }
    nav.dataset.navReady = '1';
  }

  function start() { setTimeout(reorder, 0); setTimeout(reorder, 300); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
