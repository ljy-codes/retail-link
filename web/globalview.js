/* 全局快照 / 仓库选择器：只改变查看范围 */
(() => {
  'use strict';
  let snapSelect, whSelect, wrap, snapshots = [], busy = false;

  const result = () => window.RetailLinkAppState?.result || null;
  const warehouses = () => {
    const items = result()?.inventory?.items || [];
    const seen = new Set();
    for (const item of items) {
      const value = item.warehouse || item.warehouseId;
      if (value) seen.add(value);
    }
    return [...seen];
  };

  function option(value, label, selected) {
    return '<option value="' + String(value).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])) + '"' + (selected ? ' selected' : '') + '>' + String(label).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])) + '</option>';
  }

  function renderSnapshots() {
    if (!snapSelect) return;
    const current = result();
    const list = snapshots.slice();
    if (current && !list.some(s => String(s.id) === String(current.id))) {
      list.unshift({id: current.id, filename: current.filename || '当前快照', asOf: current.asOf});
    }
    snapSelect.innerHTML = list.length
      ? list.map(s => option(s.id, (s.filename || '未命名') + (s.asOf ? ' · ' + s.asOf : ''), current && String(s.id) === String(current.id))).join('')
      : '<option value="">暂无快照</option>';
    snapSelect.disabled = list.length === 0;
  }

  function renderWarehouses(keep) {
    if (!whSelect) return;
    const list = warehouses();
    const selected = keep != null ? String(keep) : whSelect.value;
    whSelect.innerHTML = option('', '全部仓库', selected === '') +
      list.map(w => option(w, w, selected === String(w))).join('');
    const usable = list.length > 0;
    whSelect.disabled = !usable;
    whSelect.title = usable ? '仓库筛选只作用于当前快照的库存/补货视图，不会跨仓库合计' : '当前快照没有分仓数据';
  }

  async function loadSnapshots() {
    try {
      const data = await window.RetailLinkView.listSnapshots();
      snapshots = data.items || [];
    } catch { snapshots = []; }
    renderSnapshots();
  }

  function build() {
    if (document.getElementById('global-view')) return true;
    const host = document.querySelector('.topbar-right');
    if (!host) return false;
    wrap = document.createElement('div');
    wrap.id = 'global-view';
    wrap.className = 'global-view';
    wrap.innerHTML =
      '<label class="gv-field" title="快照：只切换查看哪一次分析结果，不合并不同快照"><span>快照</span><select data-global-snapshot aria-label="选择分析快照"></select></label>' +
      '<label class="gv-field" title="仓库：只在当前快照内缩小范围，不跨仓库合计"><span>仓库</span><select data-global-warehouse aria-label="选择仓库"></select></label>';
    host.prepend(wrap);
    snapSelect = wrap.querySelector('[data-global-snapshot]');
    whSelect = wrap.querySelector('[data-global-warehouse]');
    snapSelect.addEventListener('change', async () => {
      if (busy || !snapSelect.value) return;
      busy = true; snapSelect.disabled = true;
      try { await window.RetailLinkView.openSnapshot(snapSelect.value); }
      catch (error) { wrap.dataset.error = error.message || '打开快照失败'; }
      finally { busy = false; snapSelect.disabled = false; renderSnapshots(); }
    });
    whSelect.addEventListener('change', () => {
      window.dispatchEvent(new CustomEvent('retail-warehouse-change', {detail: {warehouse: whSelect.value}}));
    });
    window.addEventListener('retail-result-change', () => {
      renderSnapshots(); renderWarehouses('');
    });
    renderSnapshots(); renderWarehouses('');
    loadSnapshots();
    return true;
  }

  function boot() { if (!build()) setTimeout(boot, 200); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
