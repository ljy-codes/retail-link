/* 库存：概览 / 库存明细 / 补货排期，共用看盘解析结果 */
(() => {
  'use strict';

  const state = { days: 30, warehouse: '', risk: '', notice: '', error: false, arrivalDays: null, arrivalMap: {}, schedule: null, scheduleFor: null };
  let overviewRoot, detailRoot, scheduleRoot, navButtons = {};

  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = (v, digits = 0) => (typeof v === 'number' && Number.isFinite(v))
    ? v.toLocaleString('zh-CN', {minimumFractionDigits: digits, maximumFractionDigits: digits}) : '—';
  const current = () => window.RetailLinkAppState?.result || null;
  const inventory = () => {
    const result = current();
    if (!result) return null;
    if (state.schedule && state.scheduleFor === result.id) return state.schedule;
    const base = result.inventory || null;
    if (base && state.arrivalDays == null) state.arrivalDays = base.arrivalDays || base.transitDays || 5;
    return base;
  };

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

  function head(title, caption, actions = '') {
    return '<header class="inv-head"><div><span class="eyebrow">INVENTORY / 库存</span><h2>' + esc(title) + '</h2>' +
      '<p>' + esc(caption) + '</p></div><div class="inv-actions">' + actions + '</div></header>';
  }

  function notice() {
    return state.notice ? '<div class="inv-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '';
  }

  function summaryCards(data) {
    const s = data.summary || {};
    const asOf = data.asOf || '—';
    return '<div class="inv-kpis">' + [
      ['会断货', s.stockout || 0, 'bad', 'stockout', '可售 < 5 天'],
      ['库存偏低', s.lowStock || 0, 'warn', 'low_stock', '低于安全线'],
      ['库存积压', s.overstock || 0, 'info', 'overstock', '可售 > 60 天'],
      ['在途超期', s.transitOverdue || 0, 'warn', 'transit_overdue', '在途超过 5 天'],
      ['缺期初', s.missingOpening || 0, 'mute', 'abnormal', '缺期初，周转未计算'],
      ['资料不足', s.uncomputable || 0, 'mute', 'abnormal', '缺箱规/价格/销量'],
    ].map(([label, value, tone, risk, rule]) => '<button type="button" class="inv-kpi ' + tone + '" data-inv-kpi-risk="' + risk + '"><span>' + label + '</span><strong>' + value + '</strong><small>口径：' + rule + ' · 截至 ' + esc(asOf) + '</small><em>查看明细 →</em></button>').join('') + '</div>';
  }

  function caliberNote(items) {
    if (!items || !items.length) return '';
    const rows = items.map(item => '<div class="caliber-item" title="' + esc(item.impact || '') + '"><span class="k">' + esc(item.title) + '</span><span>' + esc(item.assumed) + '</span></div>').join('');
    return '<div class="caliber-row"><details class="caliber"><summary title="查看本页计算口径"><svg class="icon"><use href="#i-info"/></svg><span>口径说明</span><small>' + items.length + ' 项</small><svg class="icon chev"><use href="#i-chevron"/></svg></summary><div class="caliber-body">' + rows + '</div></details></div>';
  }

  function riskTable(items) {
    const rows = items.filter(item => item.risk && item.risk.length).slice(0, 8).map(item => '<tr>' +
      '<td><strong>' + esc(item.name) + '</strong><small>' + esc(item.warehouse || '') + '</small></td>' +
      '<td><span class="risk ' + riskClass(item) + '">' + esc(item.riskLabel) + '</span></td>' +
      '<td>' + (item.coverageDays == null ? '未计算' : num(item.coverageDays, 1) + ' 天') + '</td>' +
      '<td>' + esc(item.stockoutDate || '—') + '</td>' +
      '<td>' + esc(item.suggestedOrderDate || '—') + '</td>' +
      '<td>' + num(item.suggestedQty, 2) + '</td></tr>').join('');
    return '<div class="table-wrap"><table class="inv-table"><thead><tr><th>商品</th><th>风险</th><th>可售天数</th><th>预计断货日</th><th>建议下单日</th><th>建议补货量</th></tr></thead><tbody>' +
      (rows || '<tr><td colspan="6"><div class="empty">当前没有库存风险。</div></td></tr>') + '</tbody></table></div>';
  }

  function heatmapView(data) {
    const products = current()?.products || [];
    const warehouses = [];
    for (const product of products) {
      for (const stock of product.warehouseStocks || []) {
        const key = stock.warehouseId || stock.warehouse;
        if (key && !warehouses.some(item => item.key === key)) {
          warehouses.push({key, label: stock.warehouse || stock.warehouseId || '未标注仓'});
        }
      }
    }
    const columns = warehouses.length ? warehouses : [{key: 'all', label: '全部仓库'}];
    const rows = products.map(product => {
      const cells = columns.map(column => {
        const stock = (product.warehouseStocks || []).find(item => (item.warehouseId || item.warehouse) === column.key);
        const days = stock ? stock.coverageDays : (columns.length === 1 ? product.coverageDays : null);
        const tone = days == null ? 'mute' : days < 5 ? 'bad' : days < 14 ? 'warn' : days > 60 ? 'info' : 'ok';
        return '<td class="heat-' + tone + '" title="' + esc(days == null ? '未计算' : days.toFixed(1) + ' 天') + '">' + (days == null ? '—' : num(days, 1)) + '</td>';
      }).join('');
      return '<tr><td class="sticky"><strong>' + esc(product.name) + '</strong><small>' + esc(product.code || product.id) + '</small></td>' + cells + '</tr>';
    }).join('');
    return '<div class="inv-heatmap"><div class="inv-section-head"><h3 class="inv-section">仓库 × 商品可售天数</h3><span class="hint">红 &lt;5 天 · 琥珀 &lt;14 天 · 蓝 &gt;60 天 · 灰未计算</span></div>' +
      '<div class="table-wrap"><table class="inv-table heat-table"><thead><tr><th class="sticky">商品</th>' + columns.map(column => '<th>' + esc(column.label) + '</th>').join('') + '</tr></thead><tbody>' + (rows || '<tr><td colspan="' + (columns.length + 1) + '"><div class="empty">没有可分仓展示的商品。</div></td></tr>') + '</tbody></table></div></div>';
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
      '<td><input class="inv-arrival-input" type="number" min="1" max="90" step="1" list="arrival-options" data-inv-row-arrival="' + esc(item.id) + '" value="' + esc(item.arrivalDays || 5) + '"></td>' +
      '<td><span class="risk ' + riskClass(item) + '">' + esc(item.riskLabel) + '</span></td></tr>').join('');
    return '<div class="table-wrap"><table class="inv-table" data-col-config="inventory-detail"><thead><tr>' +
      '<th>商品</th><th>仓库</th><th>现货</th><th>在途</th><th>日均销量</th><th>可售天数</th>' +
      '<th>周转率</th><th>周转天数</th><th>预计断货日</th><th>建议下单日</th><th>建议补货量</th><th>到达天数</th><th>风险</th>' +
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

  function emptyView(title, caption) {
    return '<section class="inv-page">' + head(title, caption) +
      '<div class="inv-empty card"><h3>还没有库存数据</h3><p>先导入含库存表、在途库存表、销售/出库明细和汇总的工作簿，再回到这里看预警和排期。</p>' +
      '<button class="btn btn-primary" data-inv="go-import">去导入数据</button></div></section>';
  }

  function overviewView() {
    const result = current(), data = inventory();
    if (!result || !data) return emptyView('库存概览', '库存监控复用“数据导入 → 生意看板”的工作簿。');
    const items = filtered();
    return '<section class="inv-page">' +
      head('库存概览', '统计截止 ' + data.asOf + ' · 先看风险，再看明细和补货排期。',
        '<button class="btn btn-small" data-inv="go-detail">查看库存明细</button><button class="btn btn-small" data-inv="go-schedule">查看补货排期</button><button class="btn btn-small" data-inv="export">导出排期表</button>') + notice() +
      summaryCards(data) + caliberNote(data.assumptions) + heatmapView(data) +
      '</section>';
  }

  function detailView() {
    const result = current(), data = inventory();
    if (!result || !data) return emptyView('库存明细', '先导入库存与销量工作簿。');
    const items = filtered();
    const warehouses = [...new Set((data.items || []).map(item => item.warehouse).filter(Boolean))];
    return '<section class="inv-page">' +
      head('库存明细', '现货、在途、日均销量、可售天数与周转。', '<button class="btn btn-small" data-inv="go-overview">返回概览</button><button class="btn btn-small" data-inv="export">导出排期表</button>') + notice() +
      '<div class="inv-toolbar"><select data-inv-filter="warehouse"><option value="">全部仓库</option>' + warehouses.map(w => '<option value="' + esc(w) + '"' + (state.warehouse === w ? ' selected' : '') + '>' + esc(w) + '</option>').join('') + '</select>' +
      '<select data-inv-filter="risk"><option value="">全部风险</option><option value="abnormal"' + (state.risk === 'abnormal' ? ' selected' : '') + '>只看异常</option>' +
      [['stockout','会断货'],['low_stock','库存偏低'],['overstock','库存积压'],['transit_overdue','在途超期']].map(([key, label]) => '<option value="' + key + '"' + (state.risk === key ? ' selected' : '') + '>' + label + '</option>').join('') + '</select>' +
      '<span class="spacer"></span><span class="hint">共 ' + items.length + ' 个商品/仓库</span></div>' +
      stockTable(items) + '</section>';
  }

  function scheduleView() {
    const result = current(), data = inventory();
    if (!result || !data) return emptyView('补货排期', '先导入库存与销量工作簿。');
    const items = filtered();
    return '<section class="inv-page">' +
      head('补货排期', '余额 = 当日到货后的现货 − 当日销量；空白表示缺销量或库存。', '<button class="btn btn-small" data-inv="go-overview">返回概览</button><button class="btn btn-small" data-inv="export">导出排期表</button>') + notice() +
      '<div class="inv-toolbar"><label class="inv-arrival">预计到达：下单 + <input type="number" min="1" max="90" step="1" list="arrival-options" data-inv-arrival value="' + esc(state.arrivalDays || data.arrivalDays || data.transitDays || 5) + '"> 天' +
      '<datalist id="arrival-options"><option value="3"></option><option value="4"></option><option value="5"></option></datalist>' +
      '<small>可选 3 / 4 / 5 天，也可按工厂排期输入</small></label></div>' +
      '<div class="inv-section-head"><h3 class="inv-section">逐日库存排期</h3><div class="segmented inv-days">' +
      [14, 30, 60].map(n => '<button class="' + (state.days === n ? 'active' : '') + '" data-inv-days="' + n + '">' + n + ' 天</button>').join('') + '</div></div>' +
      scheduleTable(items, data) +
      '</section>';
  }

  function render() {
    if (overviewRoot) overviewRoot.innerHTML = overviewView();
    if (detailRoot) detailRoot.innerHTML = detailView();
    if (scheduleRoot) scheduleRoot.innerHTML = scheduleView();
  }

  async function loadSchedule() {
    const result = current();
    if (!result?.id) return;
    try {
      const response = await fetch('/api/inventory/schedule', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({snapshotId: result.id, arrivalDays: state.arrivalDays || 5, arrivalDaysByProduct: state.arrivalMap, days: state.days})});
      const data = await response.json();
      if (!response.ok || data.error) throw new Error(data.error || '排期更新失败');
      state.schedule = data;
      state.scheduleFor = result.id;
      state.arrivalDays = data.arrivalDays;
      state.notice = '已按“下单 + ' + data.arrivalDays + ' 天”重新计算排期。';
      state.error = false;
    } catch (error) { state.notice = error.message; state.error = true; }
    render();
  }

  async function exportTable() {
    const result = current();
    if (!result?.id) { state.notice = '先生成看盘结果再导出。'; state.error = true; render(); return; }
    try {
      const response = await fetch('/api/inventory/export', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({snapshotId: result.id, arrivalDays: state.arrivalDays || 5, arrivalDaysByProduct: state.arrivalMap})});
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

  function bind(root) {
    root.addEventListener('click', event => {
      const kpi = event.target.closest('[data-inv-kpi-risk]');
      if (kpi) {
        state.risk = kpi.dataset.invKpiRisk;
        window.RetailLinkWorkspace?.activate('inventory-detail');
        return;
      }
      const button = event.target.closest('[data-inv]');
      if (button) {
        const act = button.dataset.inv;
        if (act === 'export') exportTable();
        else if (act === 'go-overview') window.RetailLinkWorkspace?.activate('inventory-overview');
        else if (act === 'go-detail') window.RetailLinkWorkspace?.activate('inventory-detail');
        else if (act === 'go-schedule') window.RetailLinkWorkspace?.activate('inventory-schedule');
        else if (act === 'go-import') {
          window.RetailLinkWorkspace?.activate('dashboard');
          setTimeout(() => document.querySelector('[data-action="open-import"]')?.click(), 50);
        }
        return;
      }
      const days = event.target.closest('[data-inv-days]');
      if (days) { state.days = Number(days.dataset.invDays); loadSchedule(); }
    });
    root.addEventListener('change', event => {
      if (event.target.hasAttribute && event.target.hasAttribute('data-inv-arrival')) {
        const value = Math.max(1, Math.min(90, Number(event.target.value) || 5));
        state.arrivalDays = value;
        state.arrivalMap = {};
        loadSchedule();
        return;
      }
      if (event.target.hasAttribute && event.target.hasAttribute('data-inv-row-arrival')) {
        const id = event.target.getAttribute('data-inv-row-arrival');
        const value = Math.max(1, Math.min(90, Number(event.target.value) || 5));
        state.arrivalMap[id] = value;
        loadSchedule();
        return;
      }
      const key = event.target.getAttribute && event.target.getAttribute('data-inv-filter');
      if (!key) return;
      state[key] = event.target.value;
      render();
    });
    window.addEventListener('retail-result-change', () => {
      const id = current()?.id;
      if (state.scheduleFor && state.scheduleFor !== id) {
        state.schedule = null;
        state.scheduleFor = null;
        state.arrivalDays = null;
        state.arrivalMap = {};
      }
      // 切快照后若原仓库已不存在，回到全部仓库（不跨快照合计）
      const available = new Set((inventory()?.items || []).map(item => item.warehouse).filter(Boolean));
      if (state.warehouse && !available.has(state.warehouse)) state.warehouse = '';
      if (String(window.RetailLinkWorkspace?.activeKey || '').startsWith('inventory')) render();
    });
    // 全局仓库选择器：只缩小当前快照的查看范围
    window.addEventListener('retail-warehouse-change', event => {
      state.warehouse = (event.detail && event.detail.warehouse) || '';
      if (String(window.RetailLinkWorkspace?.activeKey || '').startsWith('inventory')) render();
    });
  }

  function addNav() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav || nav.querySelector('[data-inv-nav]')) return;
    const make = (key, text) => {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'nav-item'; button.setAttribute('aria-label', text);
      button.setAttribute('data-inv-nav', key);
      button.innerHTML = '<span>' + text + '</span>';
      button.addEventListener('click', () => window.RetailLinkWorkspace?.activate(key));
      nav.append(button); navButtons[key] = button;
    };
    make('inventory-overview', '库存概览');
    make('inventory-detail', '库存明细');
    make('inventory-schedule', '补货排期');
  }

  function boot() {
    if (!document.getElementById('app')) return;
    addNav();
    overviewRoot = document.createElement('section'); overviewRoot.id = 'inventory-overview-root'; overviewRoot.hidden = true;
    detailRoot = document.createElement('section'); detailRoot.id = 'inventory-detail-root'; detailRoot.hidden = true;
    scheduleRoot = document.createElement('section'); scheduleRoot.id = 'inventory-schedule-root'; scheduleRoot.hidden = true;
    [overviewRoot, detailRoot, scheduleRoot].forEach(bind);
    const register = (key, root, title) => window.RetailLinkWorkspace?.register(key, {
      root, title, nav: navButtons[key], open: render, onActivate: render,
    });
    register('inventory-overview', overviewRoot, '库存概览');
    register('inventory-detail', detailRoot, '库存明细');
    register('inventory-schedule', scheduleRoot, '补货排期');
    render();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
