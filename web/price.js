/* 价格监控：商品管理 + 价格记录 */
(() => {
  'use strict';

  const STATUS = {
    pending: ['待采集', 'mute'], normal: ['正常', 'ok'], sold_out: ['补货中', 'warn'],
    delisted: ['已下架', 'bad'], invalid_url: ['链接无效', 'bad'], login_required: ['需登录', 'warn'],
    captcha: ['需验证', 'warn'], browser_error: ['采集失败', 'bad'], parse_failed: ['解析失败', 'bad'],
    rate_limited: ['被限流', 'bad'], blocked: ['需在App查看', 'warn'],
    unsupported_channel: ['暂不支持', 'mute'],
  };
  const PLATFORM = {main: '拼多多', mall: '多多买菜'};
  const TYPE = {first_item: '首件价', coupon_after: '券后价', promotion: '大促价', coupon_before: '券前价', single_buy: '单买价', plain: '标价', store_price: '门店价'};

  const state = {
    groups: [], session: {present: false}, job: null, overview: null, matrix: null, schedule: null,
    list: {items: [], total: 0, page: 1, size: 20, sort: 'updated_desc'},
    filters: {q: '', platform: '', region: '', status: '', group: 'all', tag: ''},
    selection: new Set(), notice: '', error: false, busy: false,
    detail: null, editing: null, cooldown: 0, regions: [], regionDraft: [],
  };
  let overviewRoot, productsRoot, recordsRoot, matrixRoot, scheduleRoot, navButtons = {}, pollTimer = null, searchTimer = null, scheduleTimer = null;

  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const yuan = (v) => (v == null ? '—' : '¥' + Number(v).toFixed(2));
  const api = async (path, options = {}) => {
    const res = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || '请求失败');
    return data;
  };
  const tone = (st) => (STATUS[st] || [st, 'mute'])[1];
  const regionLabel = (value) => (value && state.regions.includes(value)) ? value : '未知';
  const label = (st) => (STATUS[st] || [st || '未知'])[0];

  function ago(iso) {
    if (!iso) return '—';
    const diff = (Date.now() - new Date(iso).getTime()) / 60000;
    if (Number.isNaN(diff)) return '—';
    if (diff < 1) return '刚刚';
    if (diff < 60) return Math.floor(diff) + ' 分钟前';
    if (diff < 1440) return Math.floor(diff / 60) + ' 小时前';
    return Math.floor(diff / 1440) + ' 天前';
  }
  function priceCell(item) {
    const parts = [];
    if (item.price == null) parts.push('<span class="pr-none">—</span>');
    else parts.push('<strong>' + yuan(item.price) + '</strong>');
    if (item.range_min != null && item.range_max != null && item.range_max !== item.range_min) {
      parts.push('<small class="pr-range">' + yuan(item.range_min) + ' ~ ' + yuan(item.range_max) + '</small>');
    }
    if (item.price != null && item.freshness === 'stale') {
      parts.push('<span class="pr-stale" title="最近一次更新未成功，价格可能过期">可能过期</span>');
    }
    if (item.price_type) parts.push('<small class="pr-type">' + esc(TYPE[item.price_type] || item.price_type) + '</small>');
    return parts.join(' ');
  }
  function fmtPoint(iso) {
    try { const d = new Date(iso); return (d.getMonth() + 1) + '-' + d.getDate() + ' ' +
      String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0'); }
    catch { return String(iso || ''); }
  }
  function priceChart(records) {
    const points = (records || []).filter(r => typeof r.price === 'number');
    if (!points.length) return '';
    const asc = points.slice().sort((a, b) => new Date(a.captured_at) - new Date(b.captured_at));
    const byDay = new Map();
    for (const point of asc) {
      const day = String(point.captured_at).slice(0, 10);
      const previous = byDay.get(day);
      if (!previous || point.price < previous.price) byDay.set(day, point);
    }
    const daily = byDay.size > 1;
    const series = daily
      ? [...byDay.values()].sort((a, b) => new Date(a.captured_at) - new Date(b.captured_at))
      : asc;
    const W = 600, H = 150, L = 12, R = 12, T = 18, B = 26;
    const prices = series.map(p => Number(p.price));
    let min = Math.min(...prices), max = Math.max(...prices);
    if (min === max) { min -= 1; max += 1; }
    const first = new Date(series[0].captured_at).getTime();
    const last = new Date(series[series.length - 1].captured_at).getTime();
    const span = Math.max(1, last - first);
    const px = p => series.length === 1 ? (L + W - R) / 2 : L + (W - L - R) * ((new Date(p.captured_at).getTime() - first) / span);
    const py = v => T + (H - T - B) * (1 - (v - min) / (max - min));
    const coords = series.map(p => [px(p), py(Number(p.price))]);
    const line = coords.map(c => c[0].toFixed(1) + ',' + c[1].toFixed(1)).join(' ');
    const area = L + ',' + (H - B) + ' ' + line + ' ' + (W - R) + ',' + (H - B);
    const dots = series.map((p, i) =>
      '<circle cx="' + coords[i][0].toFixed(1) + '" cy="' + coords[i][1].toFixed(1) + '" r="3">' +
      '<title>' + esc(fmtPoint(p.captured_at) + ' · ' + yuan(p.price)) + '</title></circle>').join('');
    return '<div class="price-chart">' +
      '<div class="chart-meta"><span>最高 ' + yuan(max) + '</span><span>' +
      (daily ? '按天最低价 · ' : '') + series.length + ' 个点</span><span>最低 ' + yuan(min) + '</span></div>' +
      '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="历史价格折线图">' +
      '<polygon points="' + area + '" class="chart-area"></polygon>' +
      '<polyline points="' + line + '" class="chart-line"></polyline>' + dots + '</svg>' +
      '<div class="chart-axis"><span>' + esc(fmtPoint(series[0].captured_at)) + '</span><span>' +
      esc(fmtPoint(series[series.length - 1].captured_at)) + '</span></div></div>';
  }

  function badge(item) {
    const meta = STATUS[item.status] || [item.status || '未知', 'mute'];
    let html = '<span class="pill ' + meta[1] + '">' + esc(meta[0]) + '</span>';
    if (item.status_reason) {
      html += ' <button class="status-help" type="button" data-price="status-detail" data-id="' + item.id + '" aria-label="查看状态说明" title="查看状态说明">?</button>';
    }
    if (item.enabled === 0) html += ' <span class="pill mute" title="连续失败已自动暂停，可用「强制更新」或「恢复更新」">已暂停</span>';
    return html;
  }

  async function showStatusDetail(item) {
    if (!item) return;
    const product = item;
    const reason = product.status_reason || '没有额外说明。';
    showModal('<h3>状态说明</h3>' +
      '<p><span class="pill ' + tone(product.status) + '">' + label(product.status) + '</span></p>' +
      '<p class="muted">' + esc(reason) + '</p>' +
      '<p class="muted">最近尝试：' + ago(product.last_checked_at) + ' · 上次成功：' + ago(product.last_success_at) + '</p>' +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">关闭</button></div>');
  }

  function accountCard() {
    const ok = state.session.present;
    return '<div class="acct-card ' + (ok ? 'ok' : 'warn') + '">' +
      '<span class="dot"></span><div><strong>' + (ok ? '已登录' : '未登录') + '</strong>' +
      '<small>' + (ok ? '上次活动 ' + ago(state.session.lastActivityAt) : '更新价格前需要登录拼多多账号') + '</small></div>' +
      '<div class="acct-actions">' +
      (ok
        ? '<button class="btn btn-small" disabled>登录</button><button class="btn btn-small" data-price="clear-session">清除账号信息</button>'
        : '<button class="btn btn-small btn-login" data-price="login">登录</button>') +
      '</div></div>';
  }

  function refreshButton(item, label) {
    const text = label || (item.enabled === 0 ? '强制更新' : '更新价格');
    if (!state.session.present) {
      return '<button class="btn btn-small btn-login" data-price="need-login" data-id="' + item.id + '">' + text + '</button>';
    }
    if (item.platform === 'main' && state.cooldown > 0) {
      return '<button class="btn btn-small btn-warn" data-price="cooldown-info" data-id="' + item.id + '" title="主站冷却中">冷却中</button>';
    }
    return '<button class="btn btn-small' + (item.enabled === 0 ? ' btn-warn' : '') + '" data-price="refresh-one" data-id="' + item.id + '">' + text + '</button>';
  }

  function showNeedLogin() {
    showModal('<h3>还没有登录</h3><p class="muted">请先到「比价概览」登录拼多多账号，再更新价格。登录只保存在本机浏览器。</p>' +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">取消</button>' +
      '<button class="btn" data-price="login">直接登录</button>' +
      '<button class="btn btn-primary" data-price="go-overview">去比价概览</button></div>');
  }

  function showTransient(text, error = false, ms = 30000) {
    const doc = window.RetailLinkWorkspace?.activeDocument || document;
    let root = doc.getElementById('price-toast-root');
    if (!root) {
      root = doc.createElement('div');
      root.id = 'price-toast-root';
      doc.body.append(root);
    }
    const node = doc.createElement('button');
    node.type = 'button';
    node.className = 'price-toast' + (error ? ' error' : '');
    node.innerHTML = '<span>' + esc(text) + '</span><b>×</b>';
    node.addEventListener('click', () => node.remove());
    root.append(node);
    setTimeout(() => node.remove(), ms);
  }

  function jobBar() {
    const job = state.job;
    const paused = String(job && job.state || '').startsWith('paused');
    if (!job || (!paused && !['running', 'cancelling'].includes(job.state))) return '';
    const percent = job.total ? Math.round((job.done / job.total) * 100) : 0;
    const title = paused ? ('已暂停：' + (job.message || '需要人工处理'))
      : job.state === 'cancelling' ? '正在取消…（当前页面读取结束后停止）' : '正在更新价格';
    const hint = job.state === 'cancelling'
      ? '正在中断当前请求，通常 1–10 秒内结束；无需关闭窗口。'
      : paused ? '任务已暂停；可取消本次任务，或处理后重新更新。'
      : (job.message ? '' : '每款约 3–15 秒；主站每轮最多 3 条、间隔 12 秒（避免 429）。');
    const liveMessage = !paused && job.state !== 'cancelling' && job.message ? ' · ' + esc(job.message) : '';
    return '<div class="job-bar ' + (paused ? 'paused' : job.state === 'cancelling' ? 'cancelling' : '') + '">' +
      '<div class="job-text"><strong>' + title + '</strong>' +
      '<span>' + job.done + ' / ' + job.total + ' · 成功 ' + job.success + ' · 失败 ' + job.failed + liveMessage + '</span>' +
      (hint ? '<small class="job-hint">' + esc(hint) + '</small>' : '') + '</div>' +
      '<div class="job-progress"><i style="width:' + percent + '%"></i></div>' +
      '<div class="job-actions">' +
      (job.state === 'paused_login' ? '<button class="btn btn-small btn-primary" data-price="login">去登录</button>' : '') +
      (job.state === 'paused_rate_limited' ? '<button class="btn btn-small btn-warn" data-price="cooldown-info">冷却中 · 查看</button>' : '') +
      (job.state === 'cancelling'
        ? '<button class="btn btn-small" disabled>取消中…</button>'
        : '<button class="btn btn-small" data-price="cancel-job">取消</button>') + '</div></div>';
  }

  /* -------------------------------------------------------------- 列表查询 */
  async function loadSession() {
    try { state.session = await api('/api/price/session'); } catch { state.session = {present: false}; }
  }
  async function loadOverview() {
    try {
      const data = await api('/api/price/products?size=100&page=1&sort=updated_desc');
      const items = data.items || [];
      const regions = [...new Set(items.map(item => item.region).filter(Boolean))];
      state.overview = {
        total: data.total || 0,
        normal: items.filter(item => item.status === 'normal').length,
        soldOut: items.filter(item => item.status === 'sold_out').length,
        login: items.filter(item => item.status === 'login_required').length,
        stale: items.filter(item => item.freshness === 'stale').length,
        regions,
        recent: items.slice(0, 5),
      };
    } catch { state.overview = null; }
  }
  async function loadMatrix() {
    try { state.matrix = await api('/api/price/matrix'); } catch { state.matrix = null; }
  }
  async function loadSchedule() {
    try { state.schedule = await api('/api/price/schedule'); } catch { state.schedule = null; }
  }
  async function loadList() {
    const f = state.filters;
    const query = new URLSearchParams({q: f.q, platform: f.platform, region: f.region, status: f.status,
      group: f.group, tag: f.tag, sort: state.list.sort, page: state.list.page, size: state.list.size});
    const data = await api('/api/price/products?' + query.toString());
    state.list.items = data.items;
    state.list.total = data.total;
    state.groups = data.groups || state.groups;
    state.regions = data.regions || state.regions;
    state.job = data.activeJob || state.job;
    state.cooldown = data.cooldownSeconds || 0;
    if (state.job && ['running', 'cancelling'].includes(state.job.state)) startPolling();
  }

  /* ------------------------------------------------------------ 比价概览 */
  function overviewView() {
    const o = state.overview || {total: 0, normal: 0, soldOut: 0, login: 0, stale: 0, regions: [], recent: []};
    const latest = (o.recent || [])[0];
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE MONITOR / 比价</span><h2>比价概览</h2>' +
      '<p>商品数、状态和地区汇总。</p></div>' + accountCard() + '</header>' +
      '<div class="price-kpis">' +
      [['全部商品', o.total], ['正常', o.normal], ['补货中', o.soldOut], ['需登录', o.login], ['可能过期', o.stale], ['地区数', o.regions.length]]
        .map(([label, value]) => '<article class="price-kpi"><span>' + label + '</span><strong>' + value + '</strong></article>').join('') + '</div>' +
      '<p class="price-footnote">账号：' + (state.session.present ? '已登录' : '未登录') + '。' +
      (latest ? '最近成功更新：' + esc(latest.title || latest.goods_id || '商品') + ' · ' + ago(latest.last_success_at || latest.last_checked_at) : '还没有价格记录。') + '</p></section>';
  }

  /* ------------------------------------------------------------ 同品多地区 */
  function matrixView() {
    const data = state.matrix;
    if (!data) return '<section class="price-page"><header class="price-head"><div><span class="eyebrow">PRICE MONITOR / 同品多地区</span><h2>同品多地区</h2></div></header><div class="empty">正在读取…</div></section>';
    const regions = data.regions || [];
    if (!data.items || !data.items.length) {
      return '<section class="price-page"><header class="price-head"><div><span class="eyebrow">PRICE MONITOR / 同品多地区</span><h2>同品多地区</h2>' +
        '</div></header>' +
        '<div class="price-notice">还没有已登记商品，先去「商品价格」添加链接和地区。</div></section>';
    }
    const rows = data.items.map(item => {
      const cells = regions.map(region => {
        const value = item.regions && item.regions[region];
        if (!value) return '<td class="matrix-missing">—</td>';
        const price = value.price == null ? '—' : yuan(value.price);
        const labelText = value.status && value.status !== 'normal' ? label(value.status) : '';
        return '<td><strong>' + price + '</strong>' +
          (value.priceType ? '<small class="pr-type">' + esc(TYPE[value.priceType] || value.priceType) + '</small>' : '') +
          (labelText ? '<div class="matrix-status ' + tone(value.status) + '">' + esc(labelText) + '</div>' : '') +
          (value.freshness === 'stale' ? '<small class="pr-stale">可能过期</small>' : '') + '</td>';
      }).join('');
      return '<tr><td><strong>' + esc(item.title) + '</strong><small>' + esc(PLATFORM[item.platform] || '') + ' · ' + esc(item.goodsId || '') + '</small></td>' + cells +
        '<td>' + (item.spread == null ? '—' : yuan(item.spread)) + '</td>' +
        '<td>' + esc(item.lowRegion || '—') + ' / ' + esc(item.highRegion || '—') + '</td></tr>';
    }).join('');
    return '<section class="price-page"><header class="price-head"><div><span class="eyebrow">PRICE MONITOR / 同品多地区</span><h2>同品多地区</h2>' +
      '</div></header>' +
      '<div class="table-wrap"><table class="price-table matrix-table"><thead><tr><th>商品</th>' +
      regions.map(region => '<th>' + esc(region) + '</th>').join('') + '<th>价差</th><th>最低 / 最高地区</th></tr></thead><tbody>' + rows + '</tbody></table></div></section>';
  }

  /* ------------------------------------------------------------ 定时任务 */
  function fmtCountdown(seconds) {
    if (seconds == null) return '未启用';
    const s = Math.max(0, Number(seconds) || 0);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    return h > 0 ? (h + ' 小时 ' + m + ' 分') : (m + ' 分 ' + String(sec).padStart(2, '0') + ' 秒');
  }

  function scheduleCard(item) {
    const isMain = item.platform === 'main';
    const value = isMain ? Math.round(item.intervalMinutes / 60) : item.intervalMinutes;
    return '<article class="schedule-card card">' +
      '<div class="schedule-head"><div><h3>' + esc(item.label) + '</h3><small>' +
      (isMain ? '有冷却：主站 429 后冷却 60 分钟' : '无冷却：按 5 分钟为单位设置') + '</small></div>' +
      '<label class="schedule-switch"><input type="checkbox" data-schedule-enabled="' + item.platform + '"' + (item.enabled ? ' checked' : '') + '><span>启用</span></label></div>' +
      '<label class="field"><span>刷新周期（' + (isMain ? '小时' : '分钟') + '）</span>' +
      '<input type="number" min="' + (isMain ? Math.round(item.minMinutes / 60) : item.minMinutes) + '" step="' + (isMain ? 1 : item.stepMinutes) + '" data-schedule-interval="' + item.platform + '" value="' + esc(value) + '"></label>' +
      '<p class="schedule-hint">' + (isMain
        ? '最低 2 小时（冷却的 2 倍），默认 5 小时；按整小时。'
        : '默认 30 分钟；最低 5 分钟，按 5 分钟为单位。') + '</p>' +
      '<div class="schedule-status">下次执行：<strong data-schedule-next="' + item.platform + '">' + (item.nextRunAt ? esc(item.nextRunAt.replace('T', ' ').slice(0, 16)) : '未启用') + '</strong>' +
      '<span>倒计时：<b data-schedule-countdown="' + item.platform + '" data-seconds="' + (item.countdownSeconds == null ? '' : item.countdownSeconds) + '">' + fmtCountdown(item.countdownSeconds) + '</b></span></div>' +
      (item.lastRunAt ? '<p class="schedule-last">上次：' + esc(item.lastRunAt.replace('T', ' ').slice(0, 16)) + ' · ' + esc(item.lastResult || '') + '</p>' : '') +
      '<button class="btn btn-primary btn-small" data-price="save-schedule" data-schedule-platform="' + item.platform + '">保存设置</button></article>';
  }

  function scheduleView() {
    const data = state.schedule;
    return '<section class="price-page"><header class="price-head"><div><span class="eyebrow">PRICE MONITOR / 定时任务</span><h2>定时任务</h2>' +
      '<p>各平台分别设置刷新周期。</p></div></header>' +
      (state.notice ? '<div class="price-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '') +
      (data ? '<div class="schedule-grid">' + data.items.map(scheduleCard).join('') + '</div>' : '<div class="empty">正在读取定时任务设置…</div>') +
      '</section>';
  }

  /* ------------------------------------------------------------ 商品管理页 */
  function productsView() {
    const groups = state.groups.map(g => '<option value="' + (g.id == null ? 0 : g.id) + '"' +
      (String(state.filters.group) === String(g.id == null ? 0 : g.id) ? ' selected' : '') + '>' +
      esc(g.name) + '（' + g.total + '）</option>').join('');
    const rows = state.list.items.map(item => '<tr>' +
      '<td><div class="p-name">' + esc(item.title || '（未解析标题）') + '</div>' +
      (item.tags_list.length ? '<div class="p-tags">' + item.tags_list.map(t => '<span>' + esc(t) + '</span>').join('') + '</div>' : '') + '</td>' +
      '<td class="col-platform">' + esc(PLATFORM[item.platform] || item.platform) + '</td>' +
      '<td>' + esc(regionLabel(item.region)) + (item.store_name ? '<div class="p-sub">' + esc(item.store_name) + '</div>' : '') + '</td>' +
      '<td class="mono">' + esc(item.goods_id || '—') + '</td>' +
      '<td>' + esc(item.group_name || '未分组') + '</td>' +
      '<td><span class="pill ' + (item.enabled === 0 ? 'mute' : 'ok') + '">' + (item.enabled === 0 ? '已暂停' : '已启用') + '</span></td>' +
      '<td class="row-actions"><button class="btn btn-small" data-price="edit" data-id="' + item.id + '">编辑</button>' +
      '<button class="btn btn-small" data-price="detail" data-id="' + item.id + '">详情</button>' +
      (item.enabled === 0
        ? '<button class="btn btn-small" data-price="enable" data-id="' + item.id + '">恢复监控</button>'
        : '<button class="btn btn-small" data-price="pause" data-id="' + item.id + '">暂停监控</button>') +
      '<button class="btn btn-small" data-price="delete" data-id="' + item.id + '">删除</button></td></tr>').join('') ||
      '<tr><td colspan="7"><div class="empty">还没有监控商品，点「新增商品」把链接加进来。</div></td></tr>';
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE MONITOR / 商品价格</span><h2>商品价格</h2>' +
      '<p>维护链接、地区、门店、分组和启停。</p></div></header>' +
      noticeBox() +
      '<div class="price-toolbar">' +
      '<select data-price-filter="group"><option value="all">全部分组</option>' + groups + '<option value="__new">＋ 新建分组</option></select>' +
      '<input data-price-filter="region" placeholder="地区筛选，如 南京" value="' + esc(state.filters.region) + '">' +
      '<input data-price-filter="q" placeholder="搜索商品名 / 商品ID / 链接" value="' + esc(state.filters.q) + '">' +
      '<select data-price-filter="platform"><option value="">全部平台</option>' +
      '<option value="main"' + (state.filters.platform === 'main' ? ' selected' : '') + '>拼多多</option>' +
      '<option value="mall"' + (state.filters.platform === 'mall' ? ' selected' : '') + '>多多买菜</option></select>' +
      '<span class="spacer"></span>' +
      '<button class="btn btn-small" data-price="region-settings">地区设置</button><button class="btn btn-small" data-price="restore-paused">恢复全部暂停</button>' +
      '<button class="btn btn-primary" data-price="new">＋ 新增商品</button></div>' +
      '<div class="table-wrap"><table class="price-table" data-col-config="price-products"><thead><tr>' +
      '<th>商品</th><th>平台</th><th>地区 / 门店</th><th>商品ID</th><th>分组</th><th>监控</th><th>操作</th></tr></thead>' +
      '<tbody>' + rows + '</tbody></table></div>' + pager() + '</section>';
  }

  /* ------------------------------------------------------------ 价格记录页 */
  function sparkline(records) {
    const pts = (records || []).filter(r => typeof r.price === 'number');
    if (pts.length < 2) return '';
    const W = 96, H = 24, P = 3;
    const prices = pts.map(p => Number(p.price));
    let min = Math.min(...prices), max = Math.max(...prices);
    if (min === max) { min -= 0.5; max += 0.5; }
    const x = i => P + (W - 2 * P) * (i / (pts.length - 1));
    const y = v => P + (H - 2 * P) * (1 - (v - min) / (max - min));
    const line = pts.map((p, i) => x(i).toFixed(1) + ',' + y(Number(p.price)).toFixed(1)).join(' ');
    const dot = pts.map((p, i) => '<circle cx="' + x(i).toFixed(1) + '" cy="' + y(Number(p.price)).toFixed(1) + '" r="1.6"></circle>').join('');
    const delta = prices[prices.length - 1] - prices[0];
    const cls = delta > 0 ? 'spark-up' : delta < 0 ? 'spark-down' : 'spark-flat';
    const label = '最近 ' + pts.length + ' 次 · ' + yuan(prices[prices.length - 1]) +
      (delta ? '（' + (delta > 0 ? '+' : '') + yuan(delta) + '）' : '（持平）');
    return '<span class="spark ' + cls + '" title="' + esc(label) + '">' +
      '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="价格走势 ' + esc(label) + '">' +
      '<polyline points="' + line + '"></polyline>' + dot + '</svg></span>';
  }

  function recordsView() {
    const items = state.list.items;
    const allChecked = items.length > 0 && items.every(i => state.selection.has(i.id));
    const rows = items.map(item => '<tr' + (state.selection.has(item.id) ? ' class="selected"' : '') + '>' +
      '<td class="col-check"><input type="checkbox" data-price="select" data-id="' + item.id + '"' +
      (state.selection.has(item.id) ? ' checked' : '') + '></td>' +
      '<td><div class="p-name">' + esc(item.title || '（未解析标题）') + '</div>' +
      '<div class="p-sub">' + esc(PLATFORM[item.platform] || '') + ' · ' + esc(regionLabel(item.region)) + (item.group_name ? ' · ' + esc(item.group_name) : '') + '</div></td>' +
      '<td class="col-price">' + priceCell(item) + sparkline(item.spark) + '</td>' +
      '<td>' + badge(item) + '</td>' +
      '<td>' + ago(item.last_checked_at || item.last_success_at) + '</td>' +
      '<td class="row-actions"><button class="btn btn-small" data-price="detail" data-id="' + item.id + '">详情</button>' +
      refreshButton(item) + '</td></tr>').join('') ||
      '<tr><td colspan="6"><div class="empty">还没有价格记录。先在「商品管理」添加商品，然后点「全部更新价格」。</div></td></tr>';
    const groups = state.groups.map(g => '<option value="' + (g.id == null ? 0 : g.id) + '"' +
      (String(state.filters.group) === String(g.id == null ? 0 : g.id) ? ' selected' : '') + '>' +
      esc(g.name) + '</option>').join('');
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE MONITOR / 记录</span><h2>价格记录</h2>' +
      '<p>查看价格、状态、历史与导出。</p></div></header>' +
      noticeBox() +
      jobBar() +
      '<div class="price-toolbar">' +
      '<input data-price-filter="q" placeholder="搜索商品名 / 商品ID" value="' + esc(state.filters.q) + '">' +
      '<input data-price-filter="region" placeholder="地区筛选" value="' + esc(state.filters.region) + '">' +
      '<select data-price-filter="group"><option value="all">全部分组</option>' + groups + '</select>' +
      '<select data-price-filter="platform"><option value="">全部平台</option>' +
      '<option value="main"' + (state.filters.platform === 'main' ? ' selected' : '') + '>拼多多</option>' +
      '<option value="mall"' + (state.filters.platform === 'mall' ? ' selected' : '') + '>多多买菜</option></select>' +
      '<select data-price-filter="status"><option value="">全部状态</option><option value="abnormal"' +
      (state.filters.status === 'abnormal' ? ' selected' : '') + '>只看异常</option>' +
      ['normal', 'sold_out', 'login_required', 'captcha', 'invalid_url', 'delisted', 'parse_failed', 'browser_error', 'pending']
        .map(s => '<option value="' + s + '"' + (state.filters.status === s ? ' selected' : '') + '>' + label(s) + '</option>').join('') +
      '</select>' +
      '<select data-price-sort><option value="updated_desc"' + (state.list.sort === 'updated_desc' ? ' selected' : '') + '>按更新时间</option>' +
      '<option value="price_asc"' + (state.list.sort === 'price_asc' ? ' selected' : '') + '>价格从低到高</option>' +
      '<option value="price_desc"' + (state.list.sort === 'price_desc' ? ' selected' : '') + '>价格从高到低</option>' +
      '<option value="title_asc"' + (state.list.sort === 'title_asc' ? ' selected' : '') + '>按名称</option></select>' +
      '<span class="spacer"></span>' +
      (state.cooldown ? '<button class="cooldown-chip" data-price="cooldown-info">主站冷却中 · ' + Math.max(1, Math.ceil(state.cooldown / 60)) + ' 分钟</button>' : '') +
      '<button class="btn btn-small" data-price="export">导出 Excel</button>' +
      (state.session.present
        ? (state.cooldown > 0
          ? '<button class="btn btn-warn" data-price="cooldown-info" title="主站冷却中">主站冷却中</button>'
          : '<button class="btn btn-primary" data-price="refresh-all">全部更新价格</button>')
        : '<button class="btn btn-login" data-price="need-login">登录后更新</button>') + '</div>' +
      (state.selection.size ? '<div class="bulk-bar"><strong>已选 ' + state.selection.size + ' 个</strong>' +
        (state.session.present
          ? (state.cooldown > 0
            ? '<button class="btn btn-small btn-warn" data-price="cooldown-info">更新所选（主站冷却中）</button>'
            : '<button class="btn btn-small btn-primary" data-price="refresh-selected">更新所选</button>')
          : '<button class="btn btn-small btn-login" data-price="need-login">登录后更新所选</button>') +
        '<button class="btn btn-small" data-price="move-group">移动到分组</button>' +
        '<button class="btn btn-small" data-price="clear-selection">取消选择</button></div>' : '') +
      '<div class="table-wrap"><table class="price-table" data-col-config="price-records"><thead><tr>' +
      '<th class="col-check"><input type="checkbox" data-price="select-page"' + (allChecked ? ' checked' : '') + '></th>' +
      '<th>商品</th><th>当前价</th><th>状态</th><th>上次更新</th><th>操作</th></tr></thead>' +
      '<tbody>' + rows + '</tbody></table></div>' + pager() + '</section>';
  }

  function noticeBox() {
    return state.notice ? '<div class="price-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '';
  }
  function pager() {
    const pages = Math.max(1, Math.ceil(state.list.total / state.list.size));
    return '<div class="pager"><span>共 ' + state.list.total + ' 条 · 第 ' + state.list.page + ' / ' + pages + ' 页</span>' +
      '<select data-price-size>' + [20, 50, 100].map(n => '<option value="' + n + '"' +
        (state.list.size === n ? ' selected' : '') + '>' + n + ' 条/页</option>').join('') + '</select>' +
      '<button class="btn btn-small" data-price="prev"' + (state.list.page <= 1 ? ' disabled' : '') + '>上一页</button>' +
      '<button class="btn btn-small" data-price="next"' + (state.list.page >= pages ? ' disabled' : '') + '>下一页</button></div>';
  }

  /* ---------------------------------------------------------------- 渲染 */
  function render() {
    if (!productsRoot) return;
    if (overviewRoot) overviewRoot.innerHTML = overviewView();
    productsRoot.innerHTML = productsView();
    recordsRoot.innerHTML = recordsView();
    if (matrixRoot) matrixRoot.innerHTML = matrixView();
    if (scheduleRoot) scheduleRoot.innerHTML = scheduleView();
    ensureModal();
  }

  /* 勾选/取消勾选只改变选择态；重绘后同时恢复页面与表格内部滚动，避免在列表底部勾选时跳回顶部 */
  function renderKeepScroll() {
    const docEl = document.documentElement;
    const winY = (typeof window !== 'undefined' && (window.pageYOffset || window.scrollY))
      || (docEl && docEl.scrollTop) || 0;
    const grab = () => (recordsRoot ? [...recordsRoot.querySelectorAll('.table-wrap')] : []);
    const saved = grab().map(el => ({top: el.scrollTop, left: el.scrollLeft}));
    render();
    const restore = () => {
      if (typeof window !== 'undefined' && typeof window.scrollTo === 'function') window.scrollTo(0, winY);
      if (docEl) docEl.scrollTop = winY;
      grab().forEach((el, i) => {
        const spot = saved[i];
        if (!spot) return;
        el.scrollTop = spot.top;
        el.scrollLeft = spot.left;
      });
    };
    restore();
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(restore);
  }

  async function refreshAll() {
    try {
      await loadSession();
      await loadList();
      await loadOverview();
      await loadMatrix();
      await loadSchedule();
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  /* ---------------------------------------------------------------- 弹层 */
  let modalEl = null;
  function ensureModal() {
    if (modalEl && document.body.contains(modalEl)) return;
    modalEl = document.createElement('div');
    modalEl.id = 'price-modal';
    modalEl.hidden = true;
    document.body.appendChild(modalEl);
    modalEl.addEventListener('click', onModalClick);
    modalEl.addEventListener('change', onModalChange);
  }
  function closeModal() { if (modalEl) { modalEl.hidden = true; modalEl.innerHTML = ''; } state.detail = null; state.editing = null; }
  function showModal(html) {
    ensureModal();
    modalEl.innerHTML = '<div class="price-modal-mask" data-price="close-modal"></div><div class="price-modal-card">' + html + '</div>';
    modalEl.hidden = false;
    const input = modalEl.querySelector('input,select,textarea,button');
    if (input) setTimeout(() => input.focus(), 30);
  }

  function editorHtml(product) {
    const p = product || {};
    const groups = state.groups.map(g => '<option value="' + (g.id == null ? 0 : g.id) + '"' +
      (String(p.group_id == null ? 0 : p.group_id) === String(g.id == null ? 0 : g.id) ? ' selected' : '') + '>' + esc(g.name) + '</option>').join('');
    return '<h3>' + (product ? '编辑商品' : '新增商品') + '</h3>' +
      '<label class="field"><span>商品链接（必填）</span><textarea data-edit="url" rows="3" placeholder="https://mobile.yangkeduo.com/goods2.html?ps=...">' + esc(p.url || '') + '</textarea></label>' +
      '<div class="edit-row"><button class="btn btn-small" data-price="resolve">解析链接</button><span class="hint" data-role="resolve-hint">解析会打开页面，通常 3–8 秒</span></div>' +
      '<p class="hint" style="margin:-4px 0 10px">支持<b>多多买菜</b>分享链接与<b>主站商品链接</b>。同一商品在南京、北京等不同地区，请各建一条并填写地区；主站每轮最多 3 条、间隔约 12 秒，遇 429 冷却 60 分钟。</p>' +
      '<div class="edit-grid"><label class="field"><span>地区</span><select data-edit="region"><option value="">未知</option>' + state.regions.map(r => '<option value="' + esc(r) + '"' + (p.region === r ? ' selected' : '') + '>' + esc(r) + '</option>').join('') + ((p.region && !state.regions.includes(p.region)) ? '<option value="' + esc(p.region) + '" selected>未知（原值：' + esc(p.region) + '）</option>' : '') + '</select></label>' +
      '<label class="field"><span>门店名称（可选）</span><input data-edit="storeName" value="' + esc(p.store_name || '') + '" placeholder="留空则只显示门店ID"></label></div>' +
      '<label class="field"><span>商品名称（留空则用解析结果）</span><input data-edit="title" value="' + esc(p.title || '') + '" placeholder="可自定义名称"></label>' +
      '<div class="edit-grid"><label class="field"><span>分组</span><select data-edit="group">' + groups + '</select></label>' +
      '<label class="field"><span>标签（逗号分隔）</span><input data-edit="tags" value="' + esc((p.tags_list || []).join(',')) + '"></label></div>' +
      '<label class="field inline"><input type="checkbox" data-edit="enabled"' + (p.enabled === 0 ? '' : ' checked') + '><span>参与「全部更新价格」</span></label>' +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">取消</button>' +
      '<button class="btn btn-primary" data-price="save-product" data-id="' + (p.id || '') + '">保存</button></div>';
  }

  async function detailHtml(product) {
    const item = product;
    const all = (state.detail && state.detail.records) || [];
    const shown = all.slice(0, (state.detail && state.detail.display) || 20);
    const rows = shown.map(r => '<tr><td>' + ago(r.captured_at) + '</td>' +
      '<td>' + yuan(r.price) + (r.range_min != null && r.range_max != null ? ' <small>(' + yuan(r.range_min) + '~' + yuan(r.range_max) + ')</small>' : '') + '</td>' +
      '<td>' + esc(TYPE[r.price_type] || r.price_type || '—') + '</td>' +
      '<td>' + esc(r.coupon_desc || '—') + '</td>' +
      '<td>' + (r.sold_out ? '补货中' : '正常') + '</td></tr>').join('') || '<tr><td colspan="5"><div class="empty">还没有成功采集记录。</div></td></tr>';
    const more = all.length > shown.length
      ? '<div class="more-row"><button class="btn btn-small" data-price="more-history">查看更多（还有 ' + (all.length - shown.length) + ' 条）</button></div>'
      : '';
    const summary = (state.detail && state.detail.summary) || {};
    return '<h3>' + esc(item.title || item.goods_id || '商品详情') + '</h3>' +
      '<div class="detail-meta"><span class="pill ' + tone(item.status) + '">' + label(item.status) + '</span>' +
      '<span class="mono">ID ' + esc(item.goods_id || '—') + '</span>' +
      '<span>' + esc(PLATFORM[item.platform] || '') + '</span>' +
      '<span>地区 ' + esc(item.region || '未标注') + '</span>' +
      ((item.store_name || item.store_id) ? '<span>门店 ' + esc(item.store_name || item.store_id) + '</span>' : '') + '</div>' +
      '<div class="detail-price"><strong>' + yuan(item.price) + '</strong>' +
      (item.price_type ? '<small>' + esc(TYPE[item.price_type] || item.price_type) + '</small>' : '') +
      '<span>采集于 ' + ago(item.last_success_at) + '</span></div>' +
      (item.status_reason ? '<div class="detail-reason">' + esc(item.status_reason) + '</div>' : '') +
      '<div class="detail-sub">当前保留价 ' + yuan(item.price) + '（采集于 ' + ago(item.last_success_at) + '）<br>' +
      '最近一次尝试 ' + ago(item.last_checked_at) + ' · ' + label(item.status) + '</div>' +
      priceChart(all) +
      '<div class="history-head"><strong>历史价格</strong><span>' + (summary.total || 0) + ' 次' +
      (summary.low != null ? ' · 最低 ' + yuan(summary.low) + ' · 最高 ' + yuan(summary.high) : '') + '</span></div>' +
      '<div class="table-wrap small"><table class="price-table"><thead><tr><th>采集时间</th><th>价格</th><th>类型</th><th>优惠</th><th>状态</th></tr></thead><tbody>' + rows + '</tbody></table></div>' + more +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">关闭</button>' +
      '<button class="btn" data-price="open-external" data-id="' + item.id + '">用专用浏览器打开</button>' +
      '<button class="btn" data-price="edit" data-id="' + item.id + '">编辑</button>' +
      refreshButton(item) + '</div>';
  }

  async function openDetail(id) {
    const product = state.list.items.find(i => String(i.id) === String(id)) || await api('/api/price/products/' + id);
    state.detail = {product, records: [], summary: {}, display: 20};
    showModal('<div class="loading">加载历史价格…</div>');
    try {
      const [records, summary] = await Promise.all([
        api('/api/price/products/' + id + '/records?limit=200'),
        api('/api/price/products/' + id + '/records/summary'),
      ]);
      state.detail.records = records.items;
      state.detail.summary = summary;
    } catch (error) { state.notice = error.message; }
    showModal(await detailHtml(product));
  }

  /* ---------------------------------------------------------------- 动作 */
  function openRegionSettings() {
    state.regionDraft = [...state.regions];
    renderRegionSettings();
  }

  function renderRegionSettings() {
    const rows = state.regionDraft.map(name => '<span class="region-chip">' + esc(name) +
      '<button type="button" data-price="region-remove" data-region="' + esc(name) + '" aria-label="删除地区">×</button></span>').join('') ||
      '<span class="hint">还没有地区，新增后即可在下拉中选择。</span>';
    showModal('<h3>地区设置</h3><p class="hint">添加商品链接时从这里下拉选择；未选择、填写不存在或地区被删除时显示“未知”。</p>' +
      '<div class="region-list">' + rows + '</div>' +
      '<div class="edit-row"><input data-region-new placeholder="新增地区，例如 常州"><button class="btn btn-small" data-price="region-add">添加</button></div>' +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">取消</button><button class="btn btn-primary" data-price="save-regions">保存地区</button></div>');
  }

  async function saveRegions() {
    const data = await api('/api/price/regions', {method: 'POST', body: JSON.stringify({regions: state.regionDraft})});
    state.regions = data.items || [];
    closeModal();
    state.notice = '地区设置已保存。';
    state.error = false;
    await loadList();
    render();
  }

  async function saveSchedule(platform) {
    const enabledBox = document.querySelector('[data-schedule-enabled="' + platform + '"]');
    const intervalBox = document.querySelector('[data-schedule-interval="' + platform + '"]');
    if (!enabledBox || !intervalBox) return;
    const value = Number(intervalBox.value || 0);
    const intervalMinutes = platform === 'main' ? value * 60 : value;
    try {
      state.schedule = await api('/api/price/schedule', {method: 'POST', body: JSON.stringify({platform, enabled: enabledBox.checked, intervalMinutes})});
      state.notice = '定时任务设置已保存。'; state.error = false;
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  async function startJob(payload) {
    if (!state.session.present) {
      const choice = await askLogin();
      if (choice === 'cancel') return;
      if (choice === 'login') { await openLogin(); return; }
    }
    try {
      const job = await api('/api/price/jobs', {method: 'POST', body: JSON.stringify(payload)});
      state.job = job;
      state.notice = '已开始更新，共 ' + job.total + ' 个商品。';
      state.error = false;
      render();
      startPolling();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  function askLogin() {
    return new Promise(resolve => {
      showModal('<h3>刷新价格需要登录拼多多账号</h3>' +
        '<p class="muted">用专用浏览器扫码登录后重试；也可以只查看已有历史价格。登录信息只保存在本机浏览器。</p>' +
        '<div class="modal-actions"><button class="btn" data-price="ask-cancel">取消</button>' +
        '<button class="btn" data-price="ask-history">仅查看历史</button>' +
        '<button class="btn btn-primary" data-price="ask-login">去登录</button></div>');
      modalEl.dataset.ask = 'login';
      const handler = (event) => {
        const act = event.target.getAttribute && event.target.getAttribute('data-price');
        if (!act || !act.startsWith('ask-')) return;
        modalEl.removeEventListener('click', handler, true);
        const value = act === 'ask-login' ? 'login' : act === 'ask-history' ? 'history' : 'cancel';
        closeModal();
        if (value === 'history') {
          state.notice = '仅查看历史：未执行更新，商品状态已保留。';
          state.error = false;
          render();
        }
        resolve(value);
      };
      modalEl.addEventListener('click', handler, true);
    });
  }

  async function openLogin() {
    try {
      await api('/api/price/session/open', {method: 'POST'});
      state.notice = '已打开专用浏览器，请扫码登录。登录完成后回到这里点「我已登录」。';
      state.error = false;
      render();
      showModal('<h3>请在专用浏览器完成登录</h3><p class="muted">扫码登录后点下面的按钮确认。</p>' +
        '<div class="modal-actions"><button class="btn" data-price="close-modal">稍后再说</button>' +
        '<button class="btn btn-primary" data-price="verify-login">我已登录</button></div>');
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  function startPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(async () => {
      try {
        const job = state.job;
        if (!job) return stopPolling();
        const current = await api('/api/price/jobs/' + job.id);
        state.job = current;
        if (!(current.state === 'running' || current.state === 'cancelling')) {
          stopPolling();
          const message = current.state === 'cancelled' ? '更新已取消。'
            : current.state === 'interrupted' ? '任务已中断，可重新更新。'
            : current.state === 'failed' ? ('更新失败：' + (current.message || '请重试'))
            : current.state === 'paused_login' ? '更新暂停：需要登录后才能继续。'
            : String(current.state).startsWith('paused') ? ('更新暂停：' + (current.message || '请稍后重试'))
            : '更新完成：成功 ' + current.success + '，失败 ' + current.failed + '，跳过 ' + current.skipped + '。';
          state.notice = '';
          state.error = current.state === 'failed';
          showTransient(message, current.failed > 0, 30000);
          await loadList();
        }
        render();
      } catch (error) { stopPolling(); }
    }, 1000);
  }
  function stopPolling() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } }

  async function saveProduct(id) {
    const read = (key) => {
      const field = modalEl.querySelector('[data-edit="' + key + '"]');
      return field ? field.value : '';
    };
    const payload = {
      url: read('url').trim(),
      title: read('title').trim(),
      region: read('region').trim(),
      storeName: read('storeName').trim(),
      groupId: Number(read('group')) || null,
      tags: read('tags').split(',').map(t => t.trim()).filter(Boolean),
      enabled: modalEl.querySelector('[data-edit="enabled"]').checked,
    };
    if (!payload.url) { state.notice = '商品链接必填。'; state.error = true; render(); return; }
    try {
      if (id) await api('/api/price/products/' + id, {method: 'POST', body: JSON.stringify(payload)});
      else await api('/api/price/products', {method: 'POST', body: JSON.stringify(payload)});
      closeModal();
      state.notice = id ? '已保存。' : '已添加商品，可点「更新价格」开始采集。';
      state.error = false;
      await loadList();
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  async function exportPrice() {
    try {
      const f = state.filters;
      const payload = {filters: {q: f.q, platform: f.platform, region: f.region, status: f.status,
        group: f.group, tag: f.tag}};
      const result = await api('/api/price/export', {method: 'POST', body: JSON.stringify(payload)});
      const binary = atob(result.dataBase64);
      const bytes = Uint8Array.from(binary, c => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], {type: result.contentType}));
      const link = document.createElement('a');
      link.href = url; link.download = result.filename;
      document.body.append(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
      state.notice = '已导出当前筛选下的价格记录：' + result.filename;
      state.error = false;
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  async function onAction(act, id, target) {
    try {
      if (act === 'new') { state.editing = null; showModal(editorHtml(null)); }
      else if (act === 'edit') { const product = state.list.items.find(i => String(i.id) === String(id)) || await api('/api/price/products/' + id); state.editing = product; showModal(editorHtml(product)); }
      else if (act === 'detail') { await openDetail(id); }
      else if (act === 'status-detail') {
        const item = state.list.items.find(i => String(i.id) === String(id)) || await api('/api/price/products/' + id);
        await showStatusDetail(item);
      }
      else if (act === 'more-history') {
        state.detail.display = (state.detail.display || 20) + 20;
        showModal(await detailHtml(state.detail.product));
      }
      else if (act === 'save-product') { await saveProduct(id); }
      else if (act === 'region-settings') { openRegionSettings(); }
      else if (act === 'region-remove') {
        const name = target.getAttribute('data-region');
        state.regionDraft = state.regionDraft.filter(value => value !== name);
        renderRegionSettings();
      }
      else if (act === 'region-add') {
        const field = modalEl.querySelector('[data-region-new]');
        const name = field ? field.value.trim() : '';
        if (name && !state.regionDraft.includes(name)) state.regionDraft.push(name);
        renderRegionSettings();
      }
      else if (act === 'save-regions') { await saveRegions(); }
      else if (act === 'close-modal') { closeModal(); }
      else if (act === 'resolve') { await resolveLink(); }
      else if (act === 'refresh-one') { await startJob({scope: 'row', ids: [Number(id)]}); }
      else if (act === 'refresh-selected') { await startJob({scope: 'selected', ids: [...state.selection]}); }
      else if (act === 'refresh-all') { await startJob({scope: 'all'}); }
      else if (act === 'cancel-job') {
        if (!state.job) return;
        try {
          const job = await api('/api/price/jobs/' + state.job.id + '/cancel', {method: 'POST'});
          state.job = job;
          state.notice = '';
          state.error = false;
          if (job.state === 'cancelled') {
            stopPolling();
            showTransient('更新已取消。', false, 15000);
            await loadList();
          } else if (job.state === 'cancelling') {
            startPolling();
          }
          render();
        } catch (error) { state.notice = error.message; state.error = true; render(); }
      }
      else if (act === 'delete') {
        if (!confirm('删除该商品？历史价格会在回收期后清除。')) return;
        await api('/api/price/products/' + id + '/delete', {method: 'POST'});
        state.notice = '已删除。'; state.error = false; await loadList(); render();
      }
      else if (act === 'enable') { await api('/api/price/products/' + id + '/enable', {method: 'POST', body: JSON.stringify({enabled: true})}); state.notice = '已恢复监控。'; await loadList(); render(); }
      else if (act === 'pause') { await api('/api/price/products/' + id + '/enable', {method: 'POST', body: JSON.stringify({enabled: false})}); state.notice = '已暂停监控。'; await loadList(); render(); }
      else if (act === 'restore-paused') { const r = await api('/api/price/products/restore-all-paused', {method: 'POST'}); state.notice = '已恢复 ' + r.restored + ' 个暂停商品。'; await loadList(); render(); }
      else if (act === 'select') { toggleSelect(Number(id), target.checked); }
      else if (act === 'select-page') { togglePage(target.checked); }
      else if (act === 'clear-selection') { state.selection.clear(); renderKeepScroll(); }
      else if (act === 'prev') { state.list.page = Math.max(1, state.list.page - 1); await loadList(); render(); }
      else if (act === 'next') { state.list.page += 1; await loadList(); render(); }
      else if (act === 'export') { await exportPrice(); }
      else if (act === 'save-schedule') { await saveSchedule(target.dataset.schedulePlatform); }
      else if (act === 'go-products') { window.RetailLinkWorkspace?.activate('price-products'); }
      else if (act === 'go-records') { window.RetailLinkWorkspace?.activate('price-records'); }
      else if (act === 'need-login') { showNeedLogin(); }
      else if (act === 'cooldown-info') { showTransient('主站限流冷却中（还需约 ' + Math.max(1, Math.ceil(state.cooldown / 60)) + ' 分钟）；多多买菜不受影响，仍可更新。', false, 15000); }
      else if (act === 'go-overview') { closeModal(); window.RetailLinkWorkspace?.activate('price-overview'); }
      else if (act === 'login') { await openLogin(); }
      else if (act === 'verify-login') { await loadSession(); closeModal(); state.notice = state.session.present ? '已检测到登录会话。' : '仍未检测到登录，请确认已扫码完成。'; render(); }
      else if (act === 'clear-session') {
        if (!confirm('将删除本机保存的拼多多登录信息（Cookie / 浏览器会话）。历史价格与商品数据不受影响，下次更新价格需重新扫码登录。')) return;
        await api('/api/price/session/clear', {method: 'POST'});
        await loadSession(); state.notice = '已清除账号信息。'; state.error = false; render();
      }
      else if (act === 'open-external') {
        const product = (state.detail && state.detail.product) || state.list.items.find(i => String(i.id) === String(id));
        if (!product) return;
        await api('/api/price/session/open', {method: 'POST', body: JSON.stringify({url: product.url})});
        state.notice = '已在专用浏览器打开该链接，可手动确认页面是否正常。';
        state.error = false;
        render();
      }
      else if (act === 'move-group' && state.selection.size) { await moveGroup(); }
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  async function resolveLink() {
    const area = modalEl.querySelector('[data-edit="url"]');
    const hint = modalEl.querySelector('[data-role="resolve-hint"]');
    const url = area && area.value.trim();
    if (!url) { if (hint) hint.textContent = '先粘贴商品链接。'; return; }
    if (hint) hint.textContent = '解析中，请稍候（10–30 秒）…';
    try {
      const result = await api('/api/price/products/resolve', {method: 'POST', body: JSON.stringify({url})});
      const titleField = modalEl.querySelector('[data-edit="title"]');
      if (titleField && !titleField.value && result.suggestedTitle) titleField.value = result.suggestedTitle;
      if (hint) hint.textContent = result.status === 'price_read'
        ? '已解析：' + (result.suggestedTitle || '（无标题）') + ' · ' + yuan(result.price)
        : '解析结果：' + label(result.status) + (result.message ? ' · ' + result.message : '');
      if (area) area.value = result.savedUrl || url;
    } catch (error) { if (hint) hint.textContent = '解析失败：' + error.message; }
  }

  async function moveGroup() {
    const options = state.groups.filter(g => g.id != null).map(g => '<option value="' + g.id + '">' + esc(g.name) + '</option>').join('');
    showModal('<h3>移动到分组</h3><label class="field"><span>目标分组</span><select data-move="group">' + options + '</select></label>' +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">取消</button>' +
      '<button class="btn btn-primary" data-price="confirm-move">确定</button></div>');
    modalEl.dataset.move = '1';
  }

  /* ------------------------------------------------------------ 事件绑定 */
  function onModalClick(event) {
    const target = event.target.closest('[data-price]');
    if (!target) return;
    const act = target.dataset.price;
    if (act === 'confirm-move') { confirmMove(); return; }
    if (target.dataset.price === 'close-modal') { closeModal(); return; }
    if (['edit', 'refresh-one', 'detail'].includes(act)) closeModal();
    onAction(act, target.dataset.id, target);
  }
  function onModalChange() {}

  async function confirmMove() {
    const select = modalEl.querySelector('[data-move="group"]');
    const groupId = select ? Number(select.value) : null;
    const ids = [...state.selection];
    for (const id of ids) {
      await api('/api/price/products/' + id, {method: 'POST', body: JSON.stringify({groupId})});
    }
    closeModal();
    state.notice = '已移动 ' + ids.length + ' 个商品。';
    state.selection.clear();
    await loadList();
    render();
  }

  function toggleSelect(id, checked) {
    if (checked) state.selection.add(id); else state.selection.delete(id);
    renderKeepScroll();
  }
  function togglePage(checked) {
    for (const item of state.list.items) {
      if (checked) state.selection.add(item.id); else state.selection.delete(item.id);
    }
    renderKeepScroll();
  }

  function bind(root) {
    root.addEventListener('click', (event) => {
      const button = event.target.closest('[data-price]');
      if (!button) return;
      const act = button.dataset.price;
      if (act === 'select') return;
      if (act === 'select-page') return;
      onAction(act, button.dataset.id, button);
    });
    root.addEventListener('change', async (event) => {
      const target = event.target;
      if (target.hasAttribute && target.hasAttribute('data-schedule-enabled')) {
        await saveSchedule(target.getAttribute('data-schedule-enabled'));
        return;
      }
      if (target.dataset.price === 'select') { toggleSelect(Number(target.dataset.id), target.checked); return; }
      if (target.dataset.price === 'select-page') { togglePage(target.checked); return; }
      if (target.hasAttribute('data-price-filter')) {
        const key = target.getAttribute('data-price-filter');
        if (key === 'group' && target.value === '__new') {
          const name = prompt('新分组名称');
          target.value = state.filters.group;
          if (name) {
            try { await api('/api/price/groups', {method: 'POST', body: JSON.stringify({name})}); await loadList(); render(); }
            catch (error) { state.notice = error.message; state.error = true; render(); }
          }
          return;
        }
        state.filters[key] = target.value === 'all' && key === 'group' ? 'all' : target.value;
        state.list.page = 1;
        await loadList(); render();
      }
      if (target.hasAttribute('data-price-size')) {
        state.list.size = Number(target.value); state.list.page = 1; await loadList(); render();
      }
      if (target.hasAttribute('data-price-sort')) {
        state.list.sort = target.value; state.list.page = 1; await loadList(); render();
      }
    });
    root.addEventListener('input', (event) => {
      const target = event.target;
      if (target.getAttribute && target.getAttribute('data-price-filter') === 'q') {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(async () => {
          state.filters.q = target.value.trim();
          state.list.page = 1;
          await loadList(); render();
          const field = (state.view === 'products' ? productsRoot : recordsRoot).querySelector('[data-price-filter="q"]');
          if (field) { field.focus(); field.setSelectionRange(field.value.length, field.value.length); }
        }, 350);
      }
    });
  }

  /* ---------------------------------------------------------------- 启动 */
  function tickCountdowns() {
    if (String(window.RetailLinkWorkspace?.activeKey) !== 'price-schedule') return;
    for (const el of document.querySelectorAll('[data-schedule-countdown]')) {
      const raw = el.getAttribute('data-seconds');
      if (raw === null || raw === '') continue;
      const next = Math.max(0, Number(raw) - 1);
      el.setAttribute('data-seconds', String(next));
      el.textContent = fmtCountdown(next);
    }
  }

  function addNav() {
    const nav = document.querySelector('nav[aria-label="主导航"]');
    if (!nav) return;
    if (nav.querySelector('[data-price-nav="caption"]')) return;
    const caption = document.createElement('div');
    caption.className = 'nav-caption';
    caption.setAttribute('data-price-nav', 'caption');
    caption.textContent = '价格监控';
    nav.append(caption);
    const make = (key, text) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'nav-item nav-sub';
      button.setAttribute('aria-label', text);
      button.innerHTML = '<span>' + text + '</span>';
      button.addEventListener('click', () => window.RetailLinkWorkspace?.activate(key));
      nav.append(button);
      navButtons[key] = button;
      return button;
    };
    make('price-overview', '比价概览');
    make('price-products', '商品价格');
    make('price-records', '价格记录');
    make('price-matrix', '同品多地区');
    make('price-schedule', '定时任务');
  }

  function boot() {
    if (!document.getElementById('app')) return;
    addNav();
    overviewRoot = document.createElement('section');
    overviewRoot.id = 'price-overview-root';
    overviewRoot.hidden = true;
    productsRoot = document.createElement('section');
    productsRoot.id = 'price-products-root';
    productsRoot.hidden = true;
    recordsRoot = document.createElement('section');
    recordsRoot.id = 'price-records-root';
    recordsRoot.hidden = true;
    matrixRoot = document.createElement('section');
    matrixRoot.id = 'price-matrix-root';
    matrixRoot.hidden = true;
    scheduleRoot = document.createElement('section');
    scheduleRoot.id = 'price-schedule-root';
    scheduleRoot.hidden = true;

    bind(overviewRoot);
    bind(productsRoot);
    bind(recordsRoot);
    bind(matrixRoot);
    bind(scheduleRoot);

    window.RetailLinkWorkspace?.register('price-overview', {
      root: overviewRoot, title: '比价概览', nav: navButtons['price-overview'],
      open: () => { state.view = 'overview'; refreshAll(); },
      onActivate: () => { state.view = 'overview'; refreshAll(); },
    });
    window.RetailLinkWorkspace?.register('price-products', {
      root: productsRoot, title: '商品价格', nav: navButtons['price-products'],
      open: () => { state.view = 'products'; refreshAll(); },
      onActivate: () => { state.view = 'products'; refreshAll(); },
    });
    window.RetailLinkWorkspace?.register('price-records', {
      root: recordsRoot, title: '价格记录', nav: navButtons['price-records'],
      open: () => { state.view = 'records'; refreshAll(); },
      onActivate: () => { state.view = 'records'; refreshAll(); },
    });
    window.RetailLinkWorkspace?.register('price-matrix', {
      root: matrixRoot, title: '同品多地区', nav: navButtons['price-matrix'],
      open: () => { state.view = 'matrix'; refreshAll(); },
      onActivate: () => { state.view = 'matrix'; refreshAll(); },
    });
    window.RetailLinkWorkspace?.register('price-schedule', {
      root: scheduleRoot, title: '定时任务', nav: navButtons['price-schedule'],
      open: () => { state.view = 'schedule'; refreshAll(); },
      onActivate: () => { state.view = 'schedule'; refreshAll(); },
    });

    render();
    if (scheduleTimer) clearInterval(scheduleTimer);
    scheduleTimer = setInterval(tickCountdowns, 1000);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
