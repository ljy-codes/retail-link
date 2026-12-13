/* 利润：概览 / 利润核算 / 核算记录 */
(() => {
  'use strict';

  const state = {
    run: null, runs: [], start: '', end: '', feeBasis: 'received_amount', afterSaleBasis: 'occurrence',
    notice: '', error: false, busy: false,
  };
  let overviewRoot, calcRoot, historyRoot, navButtons = {};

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
      if (!state.run && state.runs.length) state.run = await (await fetch('/api/profit/run/' + encodeURIComponent(state.runs[0].id))).json();
    } catch { state.runs = []; }
  }

  function head(title, caption, actions = '') {
    return '<header class="profit-head"><div><span class="eyebrow">PROFIT / 利润</span><h2>' + esc(title) + '</h2><p>' + esc(caption) + '</p></div><div class="profit-actions">' + actions + '</div></header>';
  }

  function caliberNote(items) {
    if (!items || !items.length) return '';
    const line = item => '<div class="caliber-item" title="' + esc(item.impact || '') + '"><span class="k">' + (item.id ? esc(item.id) + ' · ' : '') + esc(item.title) + '</span><span>' + esc(item.assumed) + '</span></div>';
    const confirmed = items.filter(item => item.confirmed);
    const pending = items.filter(item => !item.confirmed);
    let body = '';
    if (confirmed.length) body += '<p class="caliber-group-title">已确认口径</p>' + confirmed.map(line).join('');
    if (pending.length) body += '<p class="caliber-group-title">待确认</p>' + pending.map(line).join('');
    const count = confirmed.length ? '已确认 ' + confirmed.length : '';
    const extra = pending.length ? (count ? ' · ' : '') + '待确认 ' + pending.length : '';
    return '<div class="caliber-row"><details class="caliber"><summary title="查看本页计算口径"><svg class="icon"><use href="#i-info"/></svg><span>口径说明</span><small>' + count + extra + '</small><svg class="icon chev"><use href="#i-chevron"/></svg></summary><div class="caliber-body">' + body + '</div></details></div>';
  }

  function waterfall(run) {
    const s = run?.summary || {};
    const values = [s.salesAmount, s.costAmount, s.afterSalesAmount, s.basicFee, s.categoryFee, s.profit];
    if (values.some(value => typeof value !== 'number' || !Number.isFinite(value))) return '';
    let cumulative = 0;
    const steps = [
      ['销售额', s.salesAmount, false, 'up'],
      ['到岸成本', -s.costAmount, false, 'down'],
      ['售后', -s.afterSalesAmount, false, 'down'],
      ['基础服务费', -s.basicFee, false, 'down'],
      ['类目服务费', -s.categoryFee, false, 'down'],
      ['利润', s.profit, true, s.profit >= 0 ? 'up' : 'down'],
    ].map(([label, value, total, tone]) => {
      if (total) return {label, value, total, tone, start: 0, end: value};
      const start = cumulative;
      cumulative += value;
      return {label, value, total, tone, start, end: cumulative};
    });
    const min = Math.min(0, ...steps.flatMap(step => [step.start, step.end]));
    const max = Math.max(0, ...steps.flatMap(step => [step.start, step.end]));
    const W = 680, H = 210, L = 60, R = 20, T = 24, B = 46;
    const span = Math.max(1, max - min);
    const y = value => T + (H - T - B) * (1 - (value - min) / span);
    const baseline = y(0);
    const slot = (W - L - R) / steps.length;
    const barWidth = slot * 0.52;
    const bars = steps.map((step, index) => {
      const x = L + slot * index + (slot - barWidth) / 2;
      const top = y(Math.max(step.start, step.end));
      const bottom = y(Math.min(step.start, step.end));
      const height = Math.max(2, bottom - top);
      const cls = step.tone === 'up' ? 'wf-up' : 'wf-down';
      return '<rect x="' + x.toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + barWidth.toFixed(1) + '" height="' + height.toFixed(1) + '" class="' + cls + '"></rect>' +
        '<text x="' + (x + barWidth / 2).toFixed(1) + '" y="' + (top - 5).toFixed(1) + '" text-anchor="middle" class="wf-value">' + esc(money(step.value)) + '</text>' +
        '<text x="' + (x + barWidth / 2).toFixed(1) + '" y="' + (H - 20) + '" text-anchor="middle" class="wf-label">' + esc(step.label) + '</text>';
    }).join('');
    return '<div class="profit-waterfall"><div class="wf-title">利润形成</div><svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="利润瀑布图">' +
      '<line x1="' + L + '" x2="' + (W - R) + '" y1="' + baseline.toFixed(1) + '" y2="' + baseline.toFixed(1) + '" class="wf-base"></line>' + bars + '</svg></div>';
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
      '<td>' + money(line.salesAmount) + '</td><td>' + money(line.receivedAmount) + '</td><td>' + money(line.landedPrice) + '</td><td>' + money(line.costAmount) + '</td>' +
      '<td>' + money(line.afterSalesAmount) + (line.afterSalesMissing ? '<small>未提供售后</small>' : '') + '</td>' +
      '<td>' + money(line.basicFee) + '</td><td>' + money(line.categoryFee) + '</td>' +
      '<td class="' + (line.profit != null && line.profit < 0 ? 'bad' : '') + '"><strong>' + money(line.profit) + '</strong></td>' +
      '<td>' + percent(line.margin) + '</td>' +
      '<td>' + ((line.flags || []).length ? '<span class="risk warn">' + esc(line.flags.join('；')) + '</span>' : '<span class="risk ok">正常</span>') + '</td></tr>').join('');
    return '<div class="table-wrap"><table class="profit-table" data-col-config="profit-lines"><thead><tr>' +
      '<th>商品</th><th>数量</th><th>供价</th><th>销售额</th><th>实收金额</th><th>到岸价</th><th>到岸成本</th><th>售后</th>' +
      '<th>基础服务费</th><th>类目服务费</th><th>利润</th><th>利润率</th><th>备注</th></tr></thead><tbody>' +
      (rows || '<tr><td colspan="13"><div class="empty">还没有利润结果。</div></td></tr>') + '</tbody></table></div>';
  }

  function overviewView() {
    const run = state.run;
    return '<section class="profit-page">' +
      head('利润概览', '最近一次核算的汇总；这里只显示总额，明细进入利润核算。', '<button class="btn btn-small" data-profit="go-calc">去核算</button><button class="btn btn-small" data-profit="go-history">核算记录</button>') +
      (state.notice ? '<div class="profit-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '') +
      (run ? caliberNote(run.assumptions) + summaryCards(run) + waterfall(run) +
        '<p class="profit-footnote">本期共 ' + esc(run.summary?.lineCount || 0) + ' 个商品；缺成本 ' + esc(run.summary?.missingCost || 0) + ' 个、缺售后 ' + esc(run.summary?.missingAfterSales || 0) + ' 个。明细请进入“利润核算”。</p>'
        : '<div class="profit-empty card"><h3>暂无利润汇总</h3><p>这里只展示最近一次核算的汇总；需要计算请进入“利润核算”。</p></div>') +
      '</section>';
  }

  function calcView() {
    defaults();
    const run = state.run;
    return '<section class="profit-page">' +
      head('利润核算', '选择期间和口径，按用户公式逐商品计算。', '<button class="btn btn-small" data-profit="import">导入原数据</button><button class="btn btn-small" data-profit="export"' + (run ? '' : ' disabled') + '>导出利润核算表</button>') +
      (state.notice ? '<div class="profit-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '') +
      '<div class="profit-form card">' +
      '<label class="field"><span>开始日期</span><input type="date" data-profit-field="start" value="' + esc(state.start) + '"></label>' +
      '<label class="field"><span>结束日期</span><input type="date" data-profit-field="end" value="' + esc(state.end) + '"></label>' +
      '<label class="field"><span>服务费基数</span><select data-profit-field="feeBasis">' +
      '<option value="received_amount"' + (state.feeBasis === 'received_amount' ? ' selected' : '') + '>实收金额（已到账商家货款）</option>' +
      '<option value="sales_amount"' + (state.feeBasis === 'sales_amount' ? ' selected' : '') + '>销售额（数量×供价）</option>' +
      '<option value="sales_quantity"' + (state.feeBasis === 'sales_quantity' ? ' selected' : '') + '>销售数量</option></select></label>' +
      '<label class="field"><span>售后归期</span><select data-profit-field="afterSaleBasis">' +
      '<option value="occurrence"' + (state.afterSaleBasis === 'occurrence' ? ' selected' : '') + '>按售后发生日期</option>' +
      '<option value="original_sale" disabled title="已确认按售后发生当期计算">按原销售日期（不采用）</option></select></label>' +
      '<button class="btn btn-primary" data-profit="compute"' + (state.busy ? ' disabled' : '') + '>' + (state.busy ? '计算中…' : '开始计算') + '</button></div>' +
      (state.runs.length ? '<div class="profit-history"><label>历史核算 <select data-profit-run>' + runOptions() + '</select></label></div>' : '') +
      (run ? summaryCards(run) + waterfall(run) + lineTable(run) : '<div class="profit-empty card"><h3>还没有核算结果</h3><p>选择期间后点击“开始计算”。</p></div>') +
      '</section>';
  }

  function historyView() {
    const rows = (state.runs || []).map(run => '<tr><td>' + esc(run.periodStart || '') + ' 至 ' + esc(run.periodEnd || '') + '</td>' +
      '<td>' + money(run.summary?.salesAmount) + '</td><td>' + money(run.summary?.profit) + '</td><td>' + esc(run.createdAt || '') + '</td>' +
      '<td><button class="btn btn-small" data-profit-load="' + esc(run.id) + '">查看</button></td></tr>').join('');
    return '<section class="profit-page">' + head('核算记录', '每次核算保存独立快照，不覆盖旧结果。', '<button class="btn btn-small" data-profit="go-calc">去核算</button>') +
      '<div class="table-wrap"><table class="profit-table"><thead><tr><th>期间</th><th>销售额</th><th>利润</th><th>生成时间</th><th>操作</th></tr></thead><tbody>' +
      (rows || '<tr><td colspan="5"><div class="empty">还没有核算记录。</div></td></tr>') + '</tbody></table></div></section>';
  }

  function runOptions() {
    return (state.runs || []).slice(0, 20).map(run => '<option value="' + esc(run.id) + '"' + (state.run?.id === run.id ? ' selected' : '') + '>' +
      esc((run.periodStart || '') + ' 至 ' + (run.periodEnd || '')) + ' · 利润 ' + money(run.summary?.profit) + '</option>').join('');
  }

  function render() {
    if (overviewRoot) overviewRoot.innerHTML = overviewView();
    if (calcRoot) calcRoot.innerHTML = calcView();
    if (historyRoot) historyRoot.innerHTML = historyView();
  }

  async function compute() {
    const current = result();
    if (!current?.id) { state.notice = '请先导入并生成一份看盘结果，利润要取商品到岸价和箱规。'; state.error = true; render(); return; }
    state.busy = true; state.notice = ''; render();
    try {
      const run = await api('/api/profit/compute', {
        snapshotId: current.id, periodStart: state.start, periodEnd: state.end,
        options: {feeBasis: state.feeBasis, afterSaleBasis: state.afterSaleBasis},
      });
      state.run = run; await loadRuns();
      state.notice = '核算完成：' + (run.summary?.lineCount || 0) + ' 个商品。'; state.error = false;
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

  function bind(root) {
    root.addEventListener('click', async event => {
      const load = event.target.closest('[data-profit-load]');
      if (load) {
        try { state.run = await (await fetch('/api/profit/run/' + encodeURIComponent(load.dataset.profitLoad))).json(); window.RetailLinkWorkspace?.activate('profit-overview'); render(); } catch {}
        return;
      }
      const button = event.target.closest('[data-profit]');
      if (!button) return;
      const act = button.dataset.profit;
      if (act === 'compute') compute();
      else if (act === 'export') exportRun();
      else if (act === 'go-calc') window.RetailLinkWorkspace?.activate('profit-calc');
      else if (act === 'go-history') window.RetailLinkWorkspace?.activate('profit-history');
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
    window.addEventListener('retail-result-change', () => {
      if (String(window.RetailLinkWorkspace?.activeKey || '').startsWith('profit')) render();
    });
  }

  function addNav() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav || nav.querySelector('[data-profit-nav]')) return;
    const make = (key, text) => {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'nav-item'; button.setAttribute('aria-label', text);
      button.setAttribute('data-profit-nav', key);
      button.innerHTML = '<span>' + text + '</span>';
      button.addEventListener('click', () => window.RetailLinkWorkspace?.activate(key));
      nav.append(button); navButtons[key] = button;
    };
    make('profit-overview', '利润概览');
    make('profit-calc', '利润核算');
    make('profit-history', '核算记录');
  }

  function boot() {
    if (!document.getElementById('app')) return;
    addNav();
    overviewRoot = document.createElement('section'); overviewRoot.id = 'profit-overview-root'; overviewRoot.hidden = true;
    calcRoot = document.createElement('section'); calcRoot.id = 'profit-calc-root'; calcRoot.hidden = true;
    historyRoot = document.createElement('section'); historyRoot.id = 'profit-history-root'; historyRoot.hidden = true;
    [overviewRoot, calcRoot, historyRoot].forEach(bind);
    const register = (key, root, title) => window.RetailLinkWorkspace?.register(key, {root, title, nav: navButtons[key],
      open: async () => { await loadRuns(); defaults(); render(); }, onActivate: async () => { await loadRuns(); render(); }});
    register('profit-overview', overviewRoot, '利润概览');
    register('profit-calc', calcRoot, '利润核算');
    register('profit-history', historyRoot, '核算记录');
    render();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
