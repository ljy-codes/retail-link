/* 利润分析：复用经营核对导入的商家货款/售后 + 看盘成本映射 */
(() => {
  'use strict';

  const state = {
    run: null, runs: [], start: '', end: '', feeBasis: 'sales_amount', afterSaleBasis: 'occurrence',
    notice: '', error: false, busy: false,
  };
  let root, navButton;

  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = (v, digits = 2) => (typeof v === 'number' && Number.isFinite(v)) ? v.toLocaleString('zh-CN', {minimumFractionDigits: digits, maximumFractionDigits: digits}) : '—';
  const money = v => (typeof v === 'number' && Number.isFinite(v)) ? '¥' + num(v) : '—';
  const percent = v => (typeof v === 'number' && Number.isFinite(v)) ? num(v * 100, 2) + '%' : '—';
  const result = () => window.RetailLinkAppState?.result || null;

  async function api(path, body) {
    const response = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    const data = await response.json().catch(() => ({}));
    if (!response.ok || data.error) throw new Error(data.error || '请求失败');
    return data;
  }

  function defaults() {
    const current = result();
    const period = current?.config?.period || current?.period || '';
    state.start = state.start || (period ? period + '-01' : '');
    state.end = state.end || (current?.asOf || '');
  }

  async function loadRuns() {
    try {
      const response = await fetch('/api/profit/runs');
      const data = await response.json();
      state.runs = data.items || [];
    } catch { state.runs = []; }
  }

  function assumptionRow(run) {
    return (run?.assumptions || []).map(item => '<span class="assume" title="' + esc(item.impact || '') + '">假设 ' + esc(item.id) + '：' + esc(item.title) + ' = ' + esc(item.assumed) + '</span>').join('');
  }

  function summaryCards(run) {
    const s = run?.summary || {};
    return '<div class="profit-kpis">' + [
      ['销售额', money(s.salesAmount), ''], ['到岸成本', money(s.costAmount), ''],
      ['售后货款', money(s.afterSalesAmount), 'warn'], ['两项服务费', money((s.basicFee || 0) + (s.categoryFee || 0)), ''],
      ['利润', money(s.profit), s.profit != null && s.profit < 0 ? 'bad' : 'ok'], ['利润率', percent(s.margin), ''],
    ].map(([label, value, tone]) => '<article class="profit-kpi ' + tone + '"><span>' + label + '</span><strong>' + value + '</strong></article>').join('') + '</div>';
  }

  function lineTable(run) {
    const rows = (run?.lines || []).map(line => '<tr>' +
      '<td><strong>' + esc(line.name) + '</strong><small>' + esc(line.product) + '</small></td>' +
      '<td>' + num(line.quantity) + '</td><td>' + money(line.supplierPrice) + '<small>' + esc(line.supplierSource || '') + '</small></td>' +
      '<td>' + money(line.salesAmount) + '</td><td>' + money(line.landedPrice) + '</td><td>' + money(line.costAmount) + '</td>' +
      '<td>' + money(line.afterSalesAmount) + (line.afterSalesMissing ? '<small>未提供售后</small>' : '') + '</td>' +
      '<td>' + money(line.basicFee) + '</td><td>' + money(line.categoryFee) + '</td>' +
      '<td class="' + (line.profit != null && line.profit < 0 ? 'bad' : '') + '"><strong>' + money(line.profit) + '</strong></td>' +
      '<td>' + percent(line.margin) + '</td>' +
      '<td>' + ((line.flags || []).length ? '<span class="risk warn">' + esc(line.flags.join('；')) + '</span>' : '<span class="risk ok">正常</span>') + '</td></tr>').join('');
    return '<div class="table-wrap"><table class="profit-table"><thead><tr>' +
      '<th>商品</th><th>数量</th><th>供价</th><th>销售额</th><th>到岸价</th><th>到岸成本</th><th>售后</th>' +
      '<th>基础服务费</th><th>类目服务费</th><th>利润</th><th>利润率</th><th>备注</th></tr></thead><tbody>' +
      (rows || '<tr><td colspan="12"><div class="empty">还没有利润结果。</div></td></tr>') + '</tbody></table></div>';
  }

  function runOptions() {
    return (state.runs || []).slice(0, 20).map(run => '<option value="' + esc(run.id) + '"' + (state.run?.id === run.id ? ' selected' : '') + '>' +
      esc((run.periodStart || '') + ' 至 ' + (run.periodEnd || '')) + ' · 利润 ' + money(run.summary?.profit) + '</option>').join('');
  }

  function view() {
    defaults();
    const run = state.run;
    return '<section class="profit-page"><header class="profit-head"><div><span class="eyebrow">PROFIT / 利润</span><h2>利润分析</h2>' +
      '<p>数据来自「经营核对」导入的商家货款和售后，成本取看盘商品的小单位到岸价。</p></div>' +
      '<div class="profit-actions"><button class="btn btn-small" data-profit="import">导入原数据</button>' +
      '<button class="btn btn-small" data-profit="export"' + (run ? '' : ' disabled') + '>导出利润核算表</button></div></header>' +
      (state.notice ? '<div class="profit-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '') +
      '<div class="profit-form card">' +
      '<label class="field"><span>开始日期</span><input type="date" data-profit-field="start" value="' + esc(state.start) + '"></label>' +
      '<label class="field"><span>结束日期</span><input type="date" data-profit-field="end" value="' + esc(state.end) + '"></label>' +
      '<label class="field"><span>服务费基数</span><select data-profit-field="feeBasis">' +
      '<option value="sales_amount"' + (state.feeBasis === 'sales_amount' ? ' selected' : '') + '>销售额（默认假设）</option>' +
      '<option value="sales_quantity"' + (state.feeBasis === 'sales_quantity' ? ' selected' : '') + '>销售数量（原文写法）</option></select></label>' +
      '<label class="field"><span>售后归期</span><select data-profit-field="afterSaleBasis">' +
      '<option value="occurrence"' + (state.afterSaleBasis === 'occurrence' ? ' selected' : '') + '>按售后发生日期</option>' +
      '<option value="original_sale" disabled title="需要售后明细日期，当前售后汇总表未提供">按原销售日期（暂未启用）</option></select></label>' +
      '<button class="btn btn-primary" data-profit="compute"' + (state.busy ? ' disabled' : '') + '>' + (state.busy ? '计算中…' : '开始计算') + '</button></div>' +
      (state.runs.length ? '<div class="profit-history"><label>历史核算 <select data-profit-run>' + runOptions() + '</select></label></div>' : '') +
      (run ? assumptionRow(run) + summaryCards(run) + lineTable(run) +
        '<p class="profit-footnote">利润 = 销售额 − 到岸成本 − 售后货款 − 基础技术服务费 − 类目技术服务费。缺成本或资料时保留为空，不按 0 计算；缺售后时按 0 展示并标注。</p>'
        : '<div class="profit-empty card"><h3>还没有核算结果</h3><p>先在「经营核对」导入商家货款与售后管理，再回到这里选择期间计算。</p>' +
          '<button class="btn btn-primary" data-profit="import">去导入原数据</button></div>') +
      '</section>';
  }

  function render() { if (root) root.innerHTML = view(); }

  async function compute() {
    const current = result();
    if (!current?.id) { state.notice = '请先导入并生成一份看盘结果，利润要取商品到岸价和箱规。'; state.error = true; render(); return; }
    state.busy = true; state.notice = ''; render();
    try {
      const run = await api('/api/profit/compute', {
        snapshotId: current.id, periodStart: state.start, periodEnd: state.end,
        options: {feeBasis: state.feeBasis, afterSaleBasis: state.afterSaleBasis},
      });
      state.run = run;
      await loadRuns();
      state.notice = '核算完成：' + (run.summary?.lineCount || 0) + ' 个商品。';
      state.error = false;
    } catch (error) { state.notice = error.message; state.error = true; }
    state.busy = false; render();
  }

  async function exportRun() {
    if (!state.run?.id) return;
    try {
      const data = await api('/api/profit/export', {runId: state.run.id});
      const binary = atob(data.dataBase64);
      const bytes = Uint8Array.from(binary, c => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], {type: data.contentType}));
      const link = document.createElement('a'); link.href = url; link.download = data.filename;
      document.body.append(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      state.notice = '已导出：' + data.filename; state.error = false; render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  function bind() {
    root.addEventListener('click', event => {
      const button = event.target.closest('[data-profit]');
      if (!button) return;
      const act = button.dataset.profit;
      if (act === 'compute') compute();
      else if (act === 'export') exportRun();
      else if (act === 'import') {
        if (window.RetailLinkOperations?.open) window.RetailLinkOperations.open();
        else window.RetailLinkWorkspace?.activate('operations');
      }
    });
    root.addEventListener('input', event => {
      const key = event.target.getAttribute && event.target.getAttribute('data-profit-field');
      if (key) state[key] = event.target.value;
    });
    root.addEventListener('change', async event => {
      const key = event.target.getAttribute && event.target.getAttribute('data-profit-field');
      if (key) state[key] = event.target.value;
      if (event.target.hasAttribute('data-profit-run')) {
        try { state.run = await (await fetch('/api/profit/run/' + encodeURIComponent(event.target.value))).json(); render(); } catch {}
      }
    });
    window.addEventListener('retail-result-change', () => { if (window.RetailLinkWorkspace?.activeKey === 'profit') render(); });
  }

  function addNav() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav || nav.querySelector('[data-profit-nav]')) return;
    navButton = document.createElement('button');
    navButton.type = 'button'; navButton.className = 'nav-item';
    navButton.setAttribute('aria-label', '利润'); navButton.setAttribute('data-profit-nav', '1');
    navButton.innerHTML = '<svg class="icon"><use href="#i-chart"/></svg><span>利润</span>';
    navButton.addEventListener('click', () => window.RetailLinkWorkspace?.activate('profit'));
    const anchor = nav.querySelector('[data-action="open-import"]');
    if (anchor) nav.insertBefore(navButton, anchor.nextSibling); else nav.append(navButton);
  }

  function boot() {
    if (!document.getElementById('app')) return;
    addNav();
    root = document.createElement('section');
    root.id = 'profit-root'; root.hidden = true;
    bind();
    window.RetailLinkWorkspace?.register('profit', {
      root, title: '利润', nav: navButton,
      open: async () => { await loadRuns(); defaults(); render(); },
      onActivate: async () => { await loadRuns(); render(); },
    });
    render();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
