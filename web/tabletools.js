/* 全站统一表格工具栏：列显示/隐藏，按表记忆 */
(() => {
  'use strict';
  const KEY = 'retail-link-table-columns-v1';
  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

  function load() { try { const v = JSON.parse(localStorage.getItem(KEY) || '{}'); return v && typeof v === 'object' ? v : {}; } catch { return {}; } }
  function store(all) { try { localStorage.setItem(KEY, JSON.stringify(all)); } catch {} }
  function headers(table) { return [...table.querySelectorAll('thead tr:first-child th')]; }
  function keyOf(table) { return table.getAttribute('data-col-config'); }

  function apply(table) {
    const key = keyOf(table); if (!key) return;
    const hidden = new Set((load()[key] || []).map(String));
    headers(table).forEach((th, i) => {
      const off = hidden.has(String(i));
      th.hidden = off;
      th.style.display = off ? 'none' : '';
    });
    table.querySelectorAll('tbody tr').forEach(tr => {
      [...tr.children].forEach((cell, i) => {
        const off = hidden.has(String(i));
        cell.hidden = off;
        cell.style.display = off ? 'none' : '';
      });
    });
  }

  function wrapOf(table) { return table.closest('.table-wrap') || table; }

  function buildBar(table) {
    const key = keyOf(table); if (!key) return;
    const wrap = wrapOf(table);
    const parent = wrap.parentElement; if (!parent) return;
    if (wrap.previousElementSibling && wrap.previousElementSibling.classList.contains('tt-bar')) return;
    const ths = headers(table);
    if (!ths.length) return;
    const hidden = new Set((load()[key] || []).map(String));
    const bar = document.createElement('div');
    bar.className = 'tt-bar';
    bar.innerHTML = '<details class="tt-details"><summary title="选择要显示的列">列配置</summary><div class="tt-menu">' +
      ths.map((th, i) => {
        const label = (th.textContent || '').trim() || (th.querySelector('input[type=checkbox]') ? '选择' : ('第 ' + (i + 1) + ' 列'));
        return '<label><input type="checkbox" data-tt-col="' + i + '"' + (hidden.has(String(i)) ? '' : ' checked') + '><span>' + esc(label) + '</span></label>';
      }).join('') +
      '<button type="button" class="tt-reset" data-tt-reset>恢复默认列</button></div></details>';
    bar.addEventListener('change', event => {
      const box = event.target.closest('[data-tt-col]'); if (!box) return;
      const all = load(); const set = new Set((all[key] || []).map(String));
      if (box.checked) set.delete(box.dataset.ttCol); else set.add(box.dataset.ttCol);
      all[key] = [...set]; store(all); apply(table);
    });
    bar.addEventListener('click', event => {
      if (!event.target.closest('[data-tt-reset]')) return;
      const all = load(); delete all[key]; store(all);
      bar.querySelectorAll('[data-tt-col]').forEach(box => { box.checked = true; });
      apply(table);
    });
    parent.insertBefore(bar, wrap);
  }

  function scan() {
    document.querySelectorAll('table[data-col-config]').forEach(table => {
      buildBar(table);
      apply(table);
    });
  }

  let scheduled = false;
  function schedule() {
    if (scheduled) return;
    scheduled = true;
    const run = () => { scheduled = false; scan(); };
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run); else setTimeout(run, 30);
  }

  function boot() {
    scan();
    const host = document.getElementById('workspace-pages') || document.body;
    const observer = new MutationObserver(schedule);
    observer.observe(host, { childList: true, subtree: true });
  }

  window.RetailLinkTableTools = { scan, applyAll: scan };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
