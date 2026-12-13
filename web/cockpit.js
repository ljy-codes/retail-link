/* 今日经营驾驶舱首屏：指标卡契约、可探索趋势、统一行动区 */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const S = () => window.RetailLinkAppState || {};
  const result = () => S().result || null;
  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = (v, d = 0) => (typeof v === 'number' && Number.isFinite(v)) ? v.toLocaleString('zh-CN', {minimumFractionDigits: d, maximumFractionDigits: d}) : '—';
  const pct = v => (typeof v === 'number' && Number.isFinite(v)) ? num(v * 100, 1) + '%' : '—';
  const clamp = v => Math.max(0, Math.min(1, v));
  const mean = arr => arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : null;

  let marginRun = null, marginFor = null, range = 7, selectedDate = null;

  function trendDays(trend, limit = 14) {
    const rows = (Array.isArray(trend) ? trend : []).filter(r => r && /^\d{4}-\d{2}-\d{2}$/.test(String(r.date)))
      .map(r => ({date: String(r.date), sales: (typeof r.sales === 'number' && Number.isFinite(r.sales)) ? r.sales : null}))
      .sort((a, b) => a.date.localeCompare(b.date));
    if (!rows.length) return [];
    return rows.slice(-Math.max(2, Number(limit) || 14));
  }
  const allDays = r => trendDays(r.trend, 10000);

  function healthScore(r, health) {
    const parts = [];
    const metrics = (health && health.metrics) || [];
    if (metrics.length) {
      const val = metrics.reduce((sum, m) => sum + (m.status === 'ready' ? 1 : m.status === 'partial' ? 0.6 : 0.3), 0) / metrics.length;
      parts.push({key: '数据完整', weight: 30, value: val});
    }
    const products = r.products || [];
    if (r.summary && r.summary.assessmentVersion === 1 && products.length) {
      const met = products.filter(p => p.assessmentStatus === 'met').length;
      const unknown = products.filter(p => p.assessmentStatus === 'unknown').length;
      parts.push({key: '目标达成', weight: 25, value: clamp((met + unknown * 0.5) / products.length)});
    }
    const inv = r.inventory && r.inventory.summary;
    if (inv) {
      const total = Math.max(1, (r.inventory.items || []).length);
      const bad = Number(inv.stockout || 0), low = Number(inv.lowStock || 0);
      parts.push({key: '库存健康', weight: 25, value: clamp(1 - (bad + low * 0.5) / total)});
    }
    if (marginRun && marginRun.summary && typeof marginRun.summary.margin === 'number') {
      parts.push({key: '利润质量', weight: 10, value: clamp(0.45 + marginRun.summary.margin)});
    }
    const weightSum = parts.reduce((a, p) => a + p.weight, 0);
    const score = weightSum ? Math.round(parts.reduce((a, p) => a + p.value * p.weight, 0) / weightSum * 100) : null;
    return {score, parts};
  }

  function taskList(r) {
    const list = [];
    const inv = r.inventory && r.inventory.summary;
    if (inv && Number(inv.stockout) > 0) list.push({tone: 'red', title: Number(inv.stockout) + ' 款商品预计断货', sub: '库存 → 断货前到货', go: 'inventory-schedule'});
    if (inv && Number(inv.lowStock) > 0) list.push({tone: 'amber', title: Number(inv.lowStock) + ' 款库存偏低', sub: '库存 → 查看预警', go: 'inventory-overview'});
    const issues = (r.issues || []).filter(i => i.severity && i.severity !== 'info');
    if (issues.length) list.push({tone: 'amber', title: issues.length + ' 项数据待核对', sub: '看板 → 数据校验', go: 'issues'});
    if (inv && Number(inv.missingOpening) > 0) list.push({tone: 'mute', title: Number(inv.missingOpening) + ' 款缺期初', sub: '资料不完整，周转未计算', go: 'inventory-overview'});
    if (inv && Number(inv.uncomputable) > 0) list.push({tone: 'mute', title: Number(inv.uncomputable) + ' 款资料不足', sub: '补齐库存或销量后计算', go: 'inventory-overview'});
    return list;
  }

  function heatmap(r) {
    const products = r.products || [];
    const columns = [];
    for (const p of products) for (const s of (p.warehouseStocks || [])) {
      const key = s.warehouse || s.warehouseId;
      if (key && !columns.some(c => c.key === key)) columns.push({key, label: s.warehouse || s.warehouseId});
    }
    const cols = columns.length ? columns : [{key: 'all', label: '全部仓库'}];
    const rows = products.map(p => {
      const cells = cols.map(c => {
        const stock = (p.warehouseStocks || []).find(s => (s.warehouse || s.warehouseId) === c.key);
        const days = stock ? stock.coverageDays : (cols.length === 1 ? p.coverageDays : null);
        if (typeof days !== 'number' || !Number.isFinite(days)) return '<span class="ck-cell mute" title="' + esc(p.name || p.id) + ' · ' + esc(c.label) + '：未计算">—</span>';
        const tone = days < 5 ? 'red' : days < 14 ? 'amber' : days > 60 ? 'blue' : 'teal';
        return '<span class="ck-cell ' + tone + '" title="' + esc(p.name || p.id) + ' · ' + esc(c.label) + '：' + num(days, 1) + ' 天">' + Math.round(days) + 'd</span>';
      }).join('');
      return '<div class="ck-heat-row"><span class="ck-heat-name">' + esc((p.name || p.id || '').slice(0, 8)) + '</span>' + cells + '</div>';
    }).join('');
    return '<div class="ck-heat"><div class="ck-heat-row head"><span class="ck-heat-name"></span>' + cols.map(c => '<span>' + esc(c.label) + '</span>').join('') + '</div>' + (rows || '<div class="ck-empty">暂无分仓库存</div>') + '</div>';
  }

  function trendView(r) {
    const available = allDays(r);
    const days = trendDays(r.trend, range);
    const known = days.filter(d => typeof d.sales === 'number');
    const selected = known.find(d => d.date === selectedDate) || known.at(-1) || null;
    const W = 720, H = 210, L = 44, R = 12, T = 16, B = 30;
    const max = Math.max(1, ...known.map(d => d.sales));
    const x = i => L + (W - L - R) * (days.length === 1 ? 0.5 : i / (days.length - 1));
    const y = v => T + (H - T - B) * (1 - v / max);
    const pts = days.map((d, i) => typeof d.sales === 'number' ? {x: x(i), y: y(d.sales), ...d} : null).filter(Boolean);
    const line = pts.map(p => p.x.toFixed(1) + ',' + p.y.toFixed(1)).join(' ');
    const area = L + ',' + (H - B) + ' ' + line + ' ' + (W - R) + ',' + (H - B);
    const avg = days.map((d, i) => {
      const window = days.slice(Math.max(0, i - 6), i + 1).map(x => x.sales).filter(v => typeof v === 'number');
      return window.length ? {x: x(i), y: y(mean(window))} : null;
    }).filter(Boolean);
    const avgLine = avg.map(p => p.x.toFixed(1) + ',' + p.y.toFixed(1)).join(' ');
    const grid = [0, 1, 2, 3].map(i => { const gy = T + (H - T - B) * i / 3; return '<line x1="' + L + '" y1="' + gy.toFixed(1) + '" x2="' + (W - R) + '" y2="' + gy.toFixed(1) + '" class="ck-gridline"/>'; }).join('');
    const labels = [0, Math.floor((days.length - 1) / 2), days.length - 1].map(i => '<text x="' + x(i).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" class="ck-axis">' + esc(days[i].date.slice(5)) + '</text>').join('');
    const selPoint = selected ? pts.find(p => p.date === selected.date) : null;
    const guide = selPoint ? '<line x1="' + selPoint.x.toFixed(1) + '" y1="' + T + '" x2="' + selPoint.x.toFixed(1) + '" y2="' + (H - B) + '" class="ck-guide"/>' : '';
    const dots = pts.map(p => {
      const on = selected && p.date === selected.date;
      return '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="' + (on ? 5 : 3.2) + '" class="ck-point' + (on ? ' on' : '') + '"><title>' + esc(p.date + '：' + num(p.sales) + ' 小单位') + '</title></circle>' +
        '<rect x="' + (p.x - 9).toFixed(1) + '" y="' + T + '" width="18" height="' + (H - T - B) + '" class="ck-hit" data-ck-point="' + esc(p.date) + '"><title>' + esc(p.date + '：' + num(p.sales) + ' 小单位') + '</title></rect>';
    }).join('');
    const rangeButtons = [7, 30, 60].map(n => {
      const disabled = n > available.length && n !== 7;
      return '<button type="button" class="ck-range-btn' + (range === n ? ' active' : '') + '" data-ck-range="' + n + '"' + (disabled ? ' disabled title="仅有 ' + available.length + ' 天数据"' : '') + '>' + n + ' 天</button>';
    }).join('');
    let summary = '暂无足够日销量';
    if (known.length >= 2) {
      const peak = known.reduce((a, b) => b.sales > a.sales ? b : a);
      const low = known.reduce((a, b) => b.sales < a.sales ? b : a);
      const change = known[0].sales > 0 ? (known.at(-1).sales - known[0].sales) / known[0].sales : null;
      summary = '峰值 ' + num(peak.sales) + '（' + peak.date.slice(5) + '） · 低点 ' + num(low.sales) + '（' + low.date.slice(5) + '）' + (change == null ? '' : ' · 较首日 ' + (change >= 0 ? '+' : '') + num(change * 100, 1) + '%');
    }
    const detail = selected ? '选中 ' + selected.date + '：' + num(selected.sales) + ' 小单位' + (selectedDate ? '' : '（最新）') : '点击折线查看某一天';
    const svg = known.length < 2
      ? '<div class="ck-chart-empty">暂无足够日销量，导入带日期的销量后可绘制趋势。</div>'
      : '<svg class="ck-trend" viewBox="0 0 ' + W + ' ' + H + '" role="img" tabindex="0" aria-label="近 ' + range + ' 日销量走势。' + esc(summary) + '">' + grid +
        '<polygon points="' + area + '" class="ck-area"/><polyline points="' + line + '" class="ck-line"/>' +
        (avg.length > 1 ? '<polyline points="' + avgLine + '" class="ck-avg"/>' : '') + guide + dots + labels + '</svg>';
    return '<article class="ck-card ck-trend-card"><div class="ck-card-head"><div><span class="ck-eyebrow">BUSINESS TREND</span><h4>销量走势与 7 日均线</h4><p>同一时间轴看经营节奏；缺失日期保留断点</p></div>' +
      '<div class="ck-trend-tools"><div class="ck-range" role="group" aria-label="时间范围">' + rangeButtons + '</div>' +
      '<div class="ck-legend"><span class="teal">日销量</span><span class="amber">7 日均线</span></div></div></div>' +
      '<div class="ck-trend-wrap" tabindex="0">' + svg + '</div>' +
      '<div class="ck-trend-foot"><span class="ck-trend-detail">' + esc(detail) + '</span><span class="ck-trend-summary">' + esc(summary) + '</span></div>' +
      (available.length < 30 ? '<div class="ck-trend-note">当前数据仅覆盖 ' + available.length + ' 天；30/60 天在有更多数据后可用。</div>' : '') +
      '</article>';
  }

  function metricCard(opts) {
    return '<button type="button" class="ck-kpi ck-metric" data-cockpit-go="' + opts.go + '">' +
      '<span class="ck-kpi-label">' + esc(opts.label) + '</span>' +
      '<strong class="ck-kpi-value">' + opts.value + '</strong>' +
      '<span class="ck-kpi-sub">' + opts.sub + '</span>' +
      (opts.bar || '') +
      '<span class="ck-kpi-foot">' + esc(opts.foot) + '</span>' +
      '<span class="ck-kpi-go">查看明细 →</span></button>';
  }

  function nextCards(tasks) {
    const cards = tasks.slice(0, 2).map(t => ({tone: t.tone, title: t.title, sub: t.sub, go: t.go, cta: '去处理 →'}));
    if (!cards.length) cards.push({tone: 'teal', title: '今天没有待处理风险', sub: '可导出简报，或检查数据质量', go: 'issues', cta: '查看数据 →'});
    cards.push({tone: 'teal', title: '导出今日经营简报', sub: '包含口径、来源、风险和待处理项', go: 'brief', cta: '导出 →'});
    return cards.slice(0, 3).map(c => '<button type="button" class="ck-task-card" data-cockpit-go="' + c.go + '"><i class="' + c.tone + '"></i><div><strong>' + esc(c.title) + '</strong><small>' + esc(c.sub) + '</small></div><span>' + esc(c.cta) + '</span></button>').join('');
  }

  function html(r) {
    const health = S().health || null;
    const hs = healthScore(r, health);
    const tasks = taskList(r);
    const totalTasks = tasks.reduce((sum, t) => sum + (parseInt(t.title, 10) || 1), 0);
    const days = allDays(r);
    const known = days.filter(d => typeof d.sales === 'number');
    const last7 = known.slice(-7).reduce((a, d) => a + d.sales, 0);
    const prev7 = known.slice(-14, -7).reduce((a, d) => a + d.sales, 0);
    const delta = prev7 > 0 ? (last7 - prev7) / prev7 : null;
    const items = (r.inventory && r.inventory.items) || [];
    const cover = items.map(i => i.coverageDays).filter(v => typeof v === 'number' && Number.isFinite(v));
    const avgCover = mean(cover);
    const lowCount = items.filter(i => typeof i.coverageDays === 'number' && i.coverageDays < 5).length;
    const margin = marginRun && marginRun.summary ? marginRun.summary.margin : null;
    const pending = (r.issues || []).filter(i => i.severity !== 'info').length;
    const asOf = r.asOf || '—';
    const dateText = new Date().toLocaleDateString('zh-CN', {weekday: 'long', year: 'numeric', month: 'long', day: 'numeric'});
    const progress = p => '<div class="ck-progress"><span style="width:' + Math.round(clamp(p) * 100) + '%"></span></div>';
    const spark = (() => {
      const pts = trendDays(r.trend, 7).filter(d => typeof d.sales === 'number');
      if (pts.length < 2) return '';
      const W = 150, H = 40, max = Math.max(1, ...pts.map(p => p.sales));
      const line = pts.map((p, i) => (W - 4) * (i / (pts.length - 1)) + 2 + ',' + (H - 6 - (H - 12) * (p.sales / max)).toFixed(1)).join(' ');
      return '<svg class="ck-spark" viewBox="0 0 ' + W + ' ' + H + '" aria-hidden="true"><polyline points="' + line + '"/></svg>';
    })();

    return '' +
      '<section class="cockpit" aria-label="今日经营驾驶舱">' +
        '<header class="ck-head"><div><span class="ck-eyebrow">RETAIL LINK / 今日经营驾驶舱</span><h2>' + esc(dateText) + '</h2></div>' +
          '<div class="ck-head-right"><span class="ck-pill">全部仓库</span><span class="ck-pill">最新快照 · ' + esc(asOf.slice(5)) + '</span>' +
          '<button type="button" class="ck-ghost" data-cockpit-go="history">历史</button><button type="button" class="ck-ghost" data-cockpit-go="export-wb">导出看盘表</button><button type="button" class="ck-ghost" data-cockpit-go="config">配置</button>' +
          '<span class="ck-health-pill">● 数据健康 ' + (hs.score == null ? '—' : hs.score) + '</span></div></header>' +
        '<div class="ck-title"><div><span class="ck-eyebrow">OPERATING PULSE</span><h3>今天先处理这 ' + totalTasks + ' 件事</h3>' +
          '<p>把“看数据”直接连到“做动作”，每个数字都带时间、来源和可信度。</p></div>' +
          '<button type="button" class="ck-primary" data-cockpit-go="import">＋ 导入新文件</button></div>' +
        '<div class="ck-grid">' +
          '<article class="ck-score"><span class="ck-kpi-label">经营健康分</span>' +
            '<div class="ck-donut">' + donut(hs.score) + '<div class="ck-donut-num"><strong>' + (hs.score == null ? '—' : hs.score) + '</strong><small>/ 100</small></div></div>' +
            '<span class="ck-score-note">估算 · 已计入 ' + hs.parts.length + ' 类' + (hs.parts.length ? '（' + hs.parts.map(p => p.key).join('、') + '）' : '') + '</span>' +
            '<span class="ck-kpi-foot">口径：按可用指标加权 · 截至 ' + esc(asOf) + '</span></article>' +
          metricCard({go: 'trend', label: '近 7 日销量', value: known.length ? num(last7) : '—', sub: delta == null ? '缺少上周对比' : '较上周 ' + (delta >= 0 ? '+' : '') + num(delta * 100, 1) + '%', bar: spark, foot: '口径：映射销量（小单位） · 截至 ' + asOf}) +
          metricCard({go: 'inventory-detail', label: '现货可售', value: avgCover == null ? '—' : num(avgCover, 1) + ' 天', sub: lowCount ? '低于安全线 ' + lowCount + ' 款' : '均高于安全线', bar: progress(avgCover == null ? 0 : clamp(avgCover / 20)), foot: '口径：现货 ÷ 日均销量 · 截至 ' + asOf}) +
          metricCard({go: 'profit-calc', label: '毛利率 / 已核算', value: margin == null ? '—' : pct(margin), sub: margin == null ? '待核算利润' : '待确认口径 ' + pending + ' 项', bar: progress(margin == null ? 0 : clamp(margin * 3)), foot: '口径：最近一次核算 · 截至 ' + asOf}) +
        '</div>' +
        '<div class="ck-charts">' + trendView(r) +
          '<article class="ck-card"><div class="ck-card-head"><div><span class="ck-eyebrow">INVENTORY HEATMAP</span><h4>仓库 × 商品可售天数</h4><p>颜色代表压力，点格子进入补货排期</p></div></div>' +
            '<div data-cockpit-go="inventory-schedule" class="ck-heat-wrap">' + heatmap(r) + '</div>' +
            '<div class="ck-heat-legend"><span class="red">&lt;5 天</span><span class="amber">&lt;14 天</span><span class="teal">14–60 天</span><span class="blue">&gt;60 天</span></div></article>' +
        '</div>' +
        '<section class="ck-tasks"><div class="ck-tasks-head"><div><span class="ck-eyebrow">TODAY’S PLAN</span><h4>今天先做这几件</h4><p>按风险优先级排序；点击直达处理页</p></div>' +
          '<button type="button" class="ck-link" data-cockpit-go="issues">查看全部 →</button></div>' +
          '<div class="ck-task-grid">' + nextCards(tasks) + '</div></section>' +
      '</section>';
  }

  function donut(score) {
    const r = 52, c = 2 * Math.PI * r, val = score == null ? 0 : clamp(score / 100);
    return '<svg viewBox="0 0 132 132" class="ck-donut-svg" role="img" aria-label="经营健康分 ' + (score == null ? '未计算' : score) + '"><circle cx="66" cy="66" r="' + r + '" class="ck-donut-track"/><circle cx="66" cy="66" r="' + r + '" class="ck-donut-value" stroke-dasharray="' + (c * val).toFixed(1) + ' ' + c.toFixed(1) + '" transform="rotate(-90 66 66)"/></svg>';
  }

  function render(force) {
    const host = $('cockpit-host');
    if (!host) return;
    const r = result();
    const id = r ? String(r.id || '') : '';
    if (!force && host.dataset.ready === id && host.innerHTML) return;
    host.innerHTML = r ? html(r) : '';
    host.dataset.ready = id;
  }

  async function loadMargin() {
    const r = result();
    if (!r) return;
    if (marginFor === String(r.id || '')) return;
    marginFor = String(r.id || '');
    try {
      const data = await fetch('/api/profit/runs').then(res => res.json());
      marginRun = (data.items || [])[0] || null;
    } catch { marginRun = null; }
    render(true);
  }

  function moveTrend(delta) {
    const days = trendDays(result()?.trend, range).filter(d => typeof d.sales === 'number');
    if (!days.length) return;
    let index = days.findIndex(d => d.date === selectedDate);
    if (index < 0) index = days.length - 1;
    index = Math.max(0, Math.min(days.length - 1, index + delta));
    selectedDate = days[index].date;
    render(true);
    document.querySelector('.ck-trend')?.focus();
  }

  function bind() {
    document.addEventListener('click', event => {
      const rangeBtn = event.target.closest('[data-ck-range]');
      if (rangeBtn && !rangeBtn.disabled) { range = Number(rangeBtn.dataset.ckRange); selectedDate = null; render(true); return; }
      const point = event.target.closest('[data-ck-point]');
      if (point) { selectedDate = point.dataset.ckPoint; render(true); return; }
      const el = event.target.closest('[data-cockpit-go]');
      if (!el) return;
      const go = el.dataset.cockpitGo;
      const actions = window.RetailLinkActions || {};
      if (go === 'import') { actions.importWorkbook?.(); return; }
      if (go === 'brief') { actions.exportBrief?.(); return; }
      if (go === 'history') { actions.history?.(); return; }
      if (go === 'export-wb') { actions.exportWorkbook?.(); return; }
      if (go === 'config') { actions.config?.(); return; }
      if (go === 'issues') { actions.showTab?.('issues'); return; }
      if (go === 'trend') { document.querySelector('.ck-trend-wrap')?.scrollIntoView({behavior: 'smooth', block: 'center'}); document.querySelector('.ck-trend')?.focus(); return; }
      if (go) window.RetailLinkWorkspace?.activate(go);
    });
    document.addEventListener('keydown', event => {
      const trend = event.target.closest?.('.ck-trend');
      if (!trend) return;
      if (event.key === 'ArrowLeft') { event.preventDefault(); moveTrend(-1); }
      else if (event.key === 'ArrowRight') { event.preventDefault(); moveTrend(1); }
    });
    window.addEventListener('retail-result-change', () => { selectedDate = null; loadMargin(); render(); });
    window.addEventListener('retail-workspace-change', () => render());
  }

  function boot() {
    bind();
    render();
    loadMargin();
    const app = document.getElementById('app');
    if (app) {
      let scheduled = false;
      new MutationObserver(() => {
        if (scheduled) return; scheduled = true;
        requestAnimationFrame(() => { scheduled = false; render(); });
      }).observe(app, {childList: true, subtree: true});
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
