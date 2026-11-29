/* 库存监控：复用看盘解析结果，展示预警、周转和逐日补货排期 */
(() => {
  'use strict';

  const state = { days: 30, warehouse: '', risk: '', notice: '', error: false };
  let root, navButton;

  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = (v, digits = 0) => (typeof v === 'number' && Number.isFinite(v))
    ? v.toLocaleString('zh-CN', {minimumFractionDigits: digits, maximumFractionDigits: digits}) : '—';
  const money = v => (typeof v === 'number' && Number.isFinite(v)) ? '¥' + v.toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
  const current = () => window.RetailLinkAppState?.result || null;
  const inventory = () => current()?.inventory || null;

  function riskClass(item) {
    if (!item.risk || !item.risk.length) return 'ok';
    if (item.risk.includes('stockout') || item.risk.includes('stockout_before_arrival')) return 'bad';
    if (item.risk.includes('low_stock') || item.risk.includes('transit_overdue')) return 'warn';
    if (item.risk.includes('overstock')) return 'info';
    return 'mute';
  }

  function filtered() {
    const data = inventory();
    if (!data) return [];
    return (data.items || []).filter(item => {
      if (state.warehouse && !String(item.warehouse || '').includes(state.warehouse)) return false;
      if (state.risk === 'abnormal' && (!item.risk || !item.risk.length)) return false;
      if (state.risk && state.risk !== 'abnormal' && !(item.risk || []).includes(state.risk)) return false;
      return true;
    });
  }

  function summaryCards(data) {
    const s = data.summary || {};
    return '<div class="inv-kpis">' + [
      ['会断货', s.stockout || 0, 'bad'], ['库存偏低', s.lowStock || 0, 'warn'],
      ['库存积压', s.overstock || 0, 'info'], ['在途超期', s.transitOverdue || 0, 'warn'],
      ['缺期初', s.missingOpening || 0, 'mute'], ['资料不足', s.uncomputable || 0, 'mute'],
    ].map(([label, value, tone]) => '<article class="inv-kpi ' + tone + '"><span>' + label + '</span><strong>' + value + '</strong></article>').join('') + '</div>';
  }

  function assumptions(data) {
    return (data.assumptions || []).map(item => '<span class="assume" title="' + esc(item.impact || '') + '">假设：' + esc(item.title) + ' = ' + esc(item.assumed) + '</span>').join('');
  }

  function stockTable(items) {
    const rows = items.map(item => '<tr>' +
      '<td><strong>' + esc(item.name) + '</strong>' + (item.warehouseCount > 1 ? '<small>多仓合计</small>' : '') + '</td>' +
      '<td>' + esc(item.warehouse || '未标注') + '</td>' +
      '<td>' + num(item.stockSmall, 2) + '</td>' +
      '<td>' + num(item.pipelineSmall != null ? item.pipelineSmall : item.transitSmall, 2) + '</td>' +
      '<td>' + num(item.averageSales, 2) + '</td>' +
      '<td>' + (item.coverageDays == null ? '未计算' : num(item.coverageDays, 1) + ' 天') + '</td>' +
      '<td>' + (item.turnoverRate == null ? '未计算' : num(item.turnoverRate, 2)) + '</td>' +
      '<td>' + (item.turnoverDays == null ? '未计算' : num(item.turnoverDays, 1) + ' 天') + '</td>' +
      '<td>' + esc(item.stockoutDate || '—') + '</td>' +
      '<td>' + esc(item.suggestedOrderDate || '—') + '</td>' +
      '<td>' + num(item.suggestedQty, 2) + '</td>' +
      '<td><span class="risk ' + riskClass(item) + '">' + esc(item.riskLabel) + '</span></td></tr>').join('');
    return '<div class="table-wrap"><table class="inv-table"><thead><tr>' +
      '<th>商品</th><th>仓库</th><th>现货</th><th>在途</th><th>日均销量</th><th>可售天数</th>' +
      '<th>周转率</th><th>周转天数</th><th>预计断货日</th><th>建议下单日</th><th>建议补货量</th><th>风险</th>' +
      '</tr></thead><tbody>' + (rows || '<tr><td colspan="12"><div class="empty">当前筛选下没有商品。</div></td></tr>') + '</tbody></table></div>';
  }

  function scheduleTable(items, data) {
    const days = Math.min(state.days, data.days || 30);
    const calendar = (data.calendar || []).slice(0, days + 1);
    const head = '<tr><th class="sticky">商品</th>' + calendar.map(day => '<th>' + day.slice(5) + '</th>').join('') + '</tr>';
    const rows = items.map(item => '<tr><td class="sticky"><strong>' + esc(item.name) + '</strong><small>' + esc(item.warehouse || '') + '</small></td>' +
      (item.curve || []).slice(0, days + 1).map(point => {
        const balance = point.balance;
        const tone = balance == null ? 'mute' : balance < 0 ? 'bad' : point.arrival > 0 ? 'ok' : '';
        return '<td class="' + tone + '">' + (balance == null ? '—' : num(balance, 0)) +
          (point.arrival > 0 ? '<small>+' + num(point.arrival, 0) + '</small>' : '') + '</td>';
      }).join('') + '</tr>').join('');
    return '<div class="table-wrap inv-schedule"><table class="inv-table"><thead>' + head + '</thead><tbody>' +
      (rows || '<tr><td colspan="' + (days + 1) + '"><div class="empty">没有可排期的商品。</div></td></tr>') + '</tbody></table></div>';
  }

  function view() {
    const result = current(), data = inventory();
    if (!result || !data) {
      return '<section class="inv-page"><header class="inv-head"><div><span class="eyebrow">INVENTORY / 库存</span><h2>库存监控</h2>' +
        '<p>先说清楚：库存监控不单独导入，直接复用“数据导入 → 看盘”的工作簿。</p></div></header>' +
        '<div class="inv-empty card"><h3>还没有库存数据</h3><p>先导入含库存表、在途库存表、销售/出库明细和汇总的工作簿，再回到这里看预警和排期。</p>' +
        '<button class="btn btn-primary" data-inv="go-import">去导入数据</button></div></section>';
    }
    const items = filtered();
    const warehouses = [...new Set((data.items || []).map(item => item.warehouse).filter(Boolean))];
    return '<section class="inv-page">' +
      '<header class="inv-head"><div><span class="eyebrow">INVENTORY / 库存</span><h2>库存监控</h2>' +
      '<p>统计截止 ' + esc(data.asOf) + ' · 预警基于现货、在途和近期日均销量；缺资料不按 0 计算。</p></div>' +
      '<div class="inv-actions"><button class="btn btn-small" data-inv="export">导出库存排期表</button>' +
      '<button class="btn btn-small" data-inv="refresh">刷新</button></div></header>' +
      (state.notice ? '<div class="inv-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '') +
      summaryCards(data) +
      '<div class="assume-row">' + assumptions(data) + '</div>' +
      '<div class="inv-toolbar">' +
      '<select data-inv-filter="warehouse"><option value="">全部仓库</option>' + warehouses.map(w => '<option value="' + esc(w) + '"' + (state.warehouse === w ? ' selected' : '') + '>' + esc(w) + '</option>').join('') + '</select>' +
      '<select data-inv-filter="risk"><option value="">全部风险</option><option value="abnormal"' + (state.risk === 'abnormal' ? ' selected' : '') + '>只看异常</option>' +
      [['stockout','会断货'],['low_stock','库存偏低'],['overstock','库存积压'],['transit_overdue','在途超期']].map(([key, label]) => '<option value="' + key + '"' + (state.risk === key ? ' selected' : '') + '>' + label + '</option>').join('') + '</select>' +
      '<span class="spacer"></span><span class="hint">共 ' + items.length + ' 个商品/仓库</span></div>' +
      '<h3 class="inv-section">商品库存与周转</h3>' + stockTable(items) +
      '<div class="inv-section-head"><h3 class="inv-section">逐日库存排期</h3>' +
      '<div class="segmented inv-days">' + [14, 30, 60].map(n => '<button class="' + (state.days === n ? 'active' : '') + '" data-inv-days="' + n + '">' + n + ' 天</button>').join('') + '</div></div>' +
      scheduleTable(items, data) +
      '<p class="inv-footnote">余额 = 当日到货后的现货 − 当日销量；空白表示缺销量或库存，不用 0 代替。预计到达日按“下单日 + ' + (data.transitDays || 5) + ' 天”估算。</p>' +
      '</section>';
  }

  function render() {
    if (!root) return;
    root.innerHTML = view();
  }

  async function exportTable() {
    const result = current();
    if (!result?.id) { state.notice = '先生成看盘结果再导出。'; state.error = true; render(); return; }
    try {
      const response = await fetch('/api/inventory/export', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({snapshotId: result.id})});
      const data = await response.json();
      if (!response.ok || data.error) throw new Error(data.error || '导出失败');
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
      const button = event.target.closest('[data-inv]');
      if (button) {
        const act = button.dataset.inv;
        if (act === 'export') exportTable();
        else if (act === 'refresh') render();
        else if (act === 'go-import') {
          window.RetailLinkWorkspace?.activate('dashboard');
          setTimeout(() => document.querySelector('[data-action="open-import"]')?.click(), 50);
        }
        return;
      }
      const days = event.target.closest('[data-inv-days]');
      if (days) { state.days = Number(days.dataset.invDays); render(); }
    });
    root.addEventListener('change', event => {
      const key = event.target.getAttribute && event.target.getAttribute('data-inv-filter');
      if (!key) return;
      state[key] = event.target.value;
      render();
    });
    window.addEventListener('retail-result-change', () => { if (window.RetailLinkWorkspace?.activeKey === 'inventory') render(); });
  }

  function addNav() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav || nav.querySelector('[data-inv-nav]')) return;
    navButton = document.createElement('button');
    navButton.type = 'button';
    navButton.className = 'nav-item';
    navButton.setAttribute('aria-label', '库存');
    navButton.setAttribute('data-inv-nav', '1');
    navButton.innerHTML = '<svg class="icon"><use href="#i-box"/></svg><span>库存</span>';
    navButton.addEventListener('click', () => window.RetailLinkWorkspace?.activate('inventory'));
    const anchor = nav.querySelector('[data-action="open-import"]');
    if (anchor) nav.insertBefore(navButton, anchor); else nav.append(navButton);
  }

  function boot() {
    if (!document.getElementById('app')) return;
    addNav();
    root = document.createElement('section');
    root.id = 'inventory-root';
    root.hidden = true;
    bind();
    window.RetailLinkWorkspace?.register('inventory', {
      root, title: '库存', nav: navButton,
      open: render, onActivate: render,
    });
    render();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
