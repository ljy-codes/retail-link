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
    groups: [], session: {present: false}, job: null, overview: null, schedule: null,
    list: {items: [], total: 0, page: 1, size: 20, sort: 'updated_desc'},
    filters: {q: '', platform: '', region: '', status: '', group: 'all', tag: ''},
    selection: new Set(), notice: '', error: false, busy: false,
    detail: null, editing: null, cooldown: 0, regions: [], regionList: [], regionFilters: {q: ''},
    regionDraft: null, refreshing: '',
    stores: [], storeFilters: {region: '', q: ''},
    search: {region: '', storeRowId: '', storeQuery: '', keyword: '', min: '', max: '', basis: 'final',
      items: [], selection: new Set(), loading: false, executed: false, note: '',
      storeName: '', total: 0, scanned: 0},
    storeDraft: null, storeError: '', pendingConflicts: [],
  };
  let overviewRoot, productsRoot, recordsRoot, scheduleRoot, searchRoot, storesRoot, regionsRoot, navButtons = {}, pollTimer = null, searchTimer = null, storeSearchTimer = null, scheduleTimer = null;

  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const yuan = (v) => (v == null ? '—' : '¥' + Number(v).toFixed(2));
  const api = async (path, options = {}) => {
    const res = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(data.error || '请求失败');
      error.data = data;
      error.status = res.status;
      throw error;
    }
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
  /* 标价 = 原价；有优惠时在标价后显示 −¥优惠。 */
  function priceCell(item) {
    const orig = item.original_price != null ? item.original_price : item.price;
    const parts = [];
    if (orig == null) parts.push('<span class="pr-none">—</span>');
    else parts.push('<strong>' + yuan(orig) + '</strong>');
    if (item.range_min != null && item.range_max != null && item.range_max !== item.range_min) {
      parts.push('<small class="pr-range">' + yuan(item.range_min) + ' ~ ' + yuan(item.range_max) + '</small>');
    }
    if (item.price != null && item.freshness === 'stale') {
      parts.push('<span class="pr-stale" title="最近一次更新未成功，价格可能过期">可能过期</span>');
    }
    if (item.price_type) parts.push('<small class="pr-type">' + esc(TYPE[item.price_type] || item.price_type) + '</small>');
    return parts.join(' ');
  }
  /* 到手价 = 已减后商品价（不含平台券）。 */
  function finalPriceCell(item) {
    if (item.final_price == null) return '<span class="pr-none">—</span>';
    return '<strong class="pr-final">' + yuan(item.final_price) + '</strong>';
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
    state.session = {present: false};
    state.notice = '';
    state.error = false;
    render();
    showTransient('请到「价格概览」先登录拼多多账号。', true, 15000);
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
      : paused ? (job.state === 'paused_login'
          ? (state.session.present
            ? '已检测到登录；点“全部重新更新”会替换本暂停任务并重新开始。'
            : '账号已失效并清除，请到「价格概览」重新登录。')
          : '任务已暂停；可取消本次任务，或处理后重新更新。')
      : (job.message ? '' : '每款约 3–15 秒；主站每轮最多 3 条、间隔 12 秒（避免 429）。');
    const liveMessage = !paused && job.state !== 'cancelling' && job.message ? ' · ' + esc(job.message) : '';
    return '<div class="job-bar ' + (paused ? 'paused' : job.state === 'cancelling' ? 'cancelling' : '') + '">' +
      '<div class="job-text"><strong>' + title + '</strong>' +
      '<span>' + job.done + ' / ' + job.total + ' · 成功 ' + job.success + ' · 失败 ' + job.failed + liveMessage + '</span>' +
      (hint ? '<small class="job-hint">' + esc(hint) + '</small>' : '') + '</div>' +
      '<div class="job-progress"><i style="width:' + percent + '%"></i></div>' +
      '<div class="job-actions">' +
      (job.state === 'paused_login'
        ? (state.session.present
          ? '<button class="btn btn-small btn-primary" data-price="refresh-all">登录已恢复 · 全部重新更新</button>'
          : '<button class="btn btn-small btn-primary" data-price="go-overview">去价格概览登录</button>')
        : '') +
      (job.state === 'paused_rate_limited' ? '<button class="btn btn-small btn-warn" data-price="cooldown-info">冷却中 · 查看</button>' : '') +
      (job.state === 'cancelling'
        ? '<button class="btn btn-small" disabled>取消中…</button>'
        : '<button class="btn btn-small" data-price="cancel-job">取消</button>') + '</div></div>';
  }

  /* -------------------------------------------------------------- 列表查询 */
  async function loadSession() {
    try { state.session = await api('/api/price/session'); } catch { state.session = {present: false}; }
  }

  /* 登录在专用浏览器完成后，概览页可能一直停留在旧状态。
     轮询轻量的 session 接口，检测到变化再重绘；不打断正在编辑的页面。 */
  let sessionWatch = null;
  function sessionSignature() {
    const s = state.session || {};
    return (s.present ? '1' : '0') + '|' + (s.unverified ? '1' : '0') + '|' + (s.lastActivityAt || '');
  }
  function priceViewActive() {
    return [overviewRoot, productsRoot, recordsRoot, searchRoot, scheduleRoot, storesRoot, regionsRoot]
      .some(root => root && !root.hidden);
  }
  async function refreshSessionIfChanged() {
    if (!priceViewActive()) return;
    const before = sessionSignature();
    await loadSession();
    if (sessionSignature() === before) return;
    if (state.session.present && modalEl && !modalEl.hidden) closeModal();
    if (state.session.present) { state.notice = '已检测到登录会话。'; state.error = false; }
    render();
  }
  function watchSession() {
    if (sessionWatch) return;
    sessionWatch = setInterval(() => {
      if (document.visibilityState === 'hidden') return;
      refreshSessionIfChanged().catch(() => {});
    }, 3000);
    window.addEventListener('focus', () => { refreshSessionIfChanged().catch(() => {}); });
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') refreshSessionIfChanged().catch(() => {});
    });
  }
  async function loadOverview() {
    try {
      const data = await api('/api/price/products?size=100&page=1&sort=updated_desc');
      const items = [...(data.items || [])];
      for (let page = 2; items.length < data.total; page++) {
        const next = await api('/api/price/products?size=100&page=' + page + '&sort=updated_desc');
        if (!next.items?.length) break;
        items.push(...next.items);
      }
      const regions = [...new Set(items.map(item => item.region).filter(Boolean))];
      state.overview = {
        total: data.total || 0,
        normal: items.filter(item => item.status === 'normal').length,
        soldOut: items.filter(item => item.status === 'sold_out').length,
        login: items.filter(item => item.status === 'login_required').length,
        needsAttention: items.filter(item => !['normal', 'pending', 'sold_out'].includes(item.status)).length,
        stale: items.filter(item => item.freshness === 'stale').length,
        regions,
        recent: items.slice(0, 5),
      };
    } catch { state.overview = null; }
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
    pruneSelection();
    state.list.total = data.total;
    state.groups = data.groups || state.groups;
    state.regions = data.regions || state.regions;
    state.job = data.activeJob || state.job;
    state.cooldown = data.cooldownSeconds || 0;
    if (state.job && ['running', 'cancelling'].includes(state.job.state)) startPolling();
  }

  async function loadStores() {
    try {
      const data = await api('/api/price/stores');
      state.stores = data.items || [];
      if (data.regions) state.regions = data.regions;
    } catch { state.stores = []; }
  }

  async function loadRegions(q) {
    const keyword = q == null ? '' : q;
    const data = await api('/api/price/regions' + (keyword ? '?q=' + encodeURIComponent(keyword) : ''));
    state.regionList = data.items || [];
    state.regions = data.names || state.regionList.map(item => item.name);
  }

  function regionIdOf(name) {
    const hit = state.regionList.find(item => item.name === name);
    return hit ? hit.id : '';
  }
  function regionNameById(id) {
    const hit = state.regionList.find(item => String(item.id) === String(id));
    return hit ? hit.name : '';
  }

  /* ------------------------------------------------------------ 门店搜索 */
  function storeLabel(store) {
    return (store.region ? store.region + ' · ' : '') + store.name;
  }
  function searchStores() {
    const region = state.search.region;
    return state.stores.filter(item => !region || item.region === region);
  }

  const SEARCH_TIP = '搜索会打开一次门店页面，通常 3–10 秒。当前只能浏览门店在售首屏（约 5–15 条），不是全店关键词搜索；未命中可换关键词或手动粘贴链接监控。已监控商品不提供重复添加操作，可在「商品价格」查看或更新。拼多多主站不在此搜索范围。';

  function searchView() {
    const s = state.search;
    const stores = searchStores();
    const regionOptions = '<option value="">全部地区</option>' + state.regions.map(region =>
      '<option value="' + esc(region) + '"' + (s.region === region ? ' selected' : '') + '>' + esc(region) + '</option>').join('');
    const storeOptions = stores.map(store =>
      '<option value="' + esc(storeLabel(store)) + '"></option>').join('');
    const selectable = s.items.filter(item => !item.exists);
    const allChecked = selectable.length > 0 && selectable.every(item => s.selection.has(item.goodsId));
    const rows = s.items.map(item => {
      const checked = s.selection.has(item.goodsId);
      const score = Math.round((item.matchScore == null ? 1 : item.matchScore) * 100);
      return '<tr' + (checked ? ' class="selected"' : '') + (item.exists ? ' class="search-existing"' : '') + '>' +
        '<td class="col-check"><input type="checkbox" data-price="search-select" data-goods="' + esc(item.goodsId) + '"' +
        (item.exists ? ' disabled' : (checked ? ' checked' : '')) + '></td>' +
        '<td><div class="p-name">' + esc(item.title || '（无标题）') + '</div>' +
        '<div class="p-sub">' + esc(item.goodsId) + '</div></td>' +
        '<td class="col-store">' + esc(item.storeName || s.storeName || '—') + '</td>' +
        '<td>' + (item.originalPrice == null ? '<span class="pr-none">—</span>' : '<strong>' + yuan(item.originalPrice) + '</strong>') + '</td>' +
        '<td><strong class="pr-final">' + yuan(item.price) + '</strong></td>' +
        '<td><span class="match-score" title="商品名匹配度">' + score + '%</span></td>' +
        '<td>' + (item.exists ? '<span class="pill ok">已在监控</span>' : '<span class="pill mute">未添加</span>') +
        (item.soldOut ? ' <span class="pill warn">补货中</span>' : '') + '</td>' +
        '<td class="row-actions">' + (item.exists
          ? '<span class="search-locked">已监控 · 无需重复添加</span>'
          : '<button class="btn btn-small" data-price="search-add-one" data-goods="' + esc(item.goodsId) + '">加入监控</button>') + '</td></tr>';
    }).join('') || '<tr><td colspan="8"><div class="empty">' +
      (s.loading ? '正在读取门店在售商品…' : s.executed ? '没有匹配的商品，换关键词或放宽价格范围试试。' : '选择门店并输入关键词后点「搜索」。') +
      '</div></td></tr>';
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE CENTER / 门店选品</span>' +
      '<h2>门店选品<button class="info-dot" type="button" aria-label="门店选品范围说明" data-tip="' + esc(SEARCH_TIP) + '">?</button></h2></div>' + refreshButtonHtml() + '</header>' +
      noticeBox() + loginBanner() +
      (!state.regions.length
        ? '<div class="price-notice">还没有地区，请先到 <button class="store-link link-button" data-price="go-regions">地区管理</button> 添加。</div>'
        : (!stores.length ? '<div class="price-notice">' + (s.region ? '当前地区（' + esc(s.region) + '）还没有门店' : '还没有门店') +
          '，请先到 <button class="store-link link-button" data-price="go-stores">门店管理</button> 添加。</div>' : '')) +
      '<div class="price-toolbar store-search-bar">' +
      '<select data-search="region">' + regionOptions + '</select>' +
      '<input data-search="storeQuery" list="price-store-options" placeholder="输入门店名或地区筛选" value="' + esc(s.storeQuery) + '" autocomplete="off">' +
      '<datalist id="price-store-options">' + storeOptions + '</datalist>' +
      '<input data-search="keyword" placeholder="商品名，如 心相印抽纸" value="' + esc(s.keyword) + '">' +
      '<input data-search="min" type="number" min="0" step="0.01" placeholder="最低价" value="' + esc(s.min) + '">' +
      '<input data-search="max" type="number" min="0" step="0.01" placeholder="最高价" value="' + esc(s.max) + '">' +
      '<select data-search="basis"><option value="final"' + (s.basis === 'final' ? ' selected' : '') + '>按到手价</option>' +
      '<option value="original"' + (s.basis === 'original' ? ' selected' : '') + '>按原价</option></select>' +
      '<button class="btn btn-primary" data-price="store-search"' + (s.loading ? ' disabled' : '') + '>' +
      (s.loading ? '读取中…' : '搜索') + '</button></div>' +
      (s.executed ? '<p class="search-meta">门店：' + esc(s.storeName || '—') +
        ' · 扫到 ' + s.scanned + ' 条 · 命中 ' + s.total + ' 条</p>' : '') +
      (s.selection.size ? '<div class="bulk-bar"><strong>已选 ' + s.selection.size + ' 个</strong>' +
        '<button class="btn btn-small btn-primary" data-price="search-add">加入监控</button>' +
        '<button class="btn btn-small" data-price="search-clear">取消选择</button></div>' : '') +
      '<div class="table-wrap"><table class="price-table"><thead><tr>' +
      '<th class="col-check"><input type="checkbox" data-price="search-select-all"' + (allChecked ? ' checked' : '') + '></th>' +
      '<th>商品</th><th>门店</th><th>原价</th><th>到手价</th><th>匹配度</th><th>状态</th><th>操作</th></tr></thead>' +
      '<tbody>' + rows + '</tbody></table></div></section>';
  }

  async function refreshSearch() {
    try { await loadSession(); await loadRegions(); await loadStores(); render(); }
    catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  async function runStoreSearch() {
    const s = state.search;
    if (!s.storeRowId) { state.notice = '请先选择门店；没有门店请到「门店管理」添加。'; state.error = true; render(); return; }
    s.loading = true; s.executed = false; s.note = ''; s.selection.clear(); render();
    try {
      const result = await api('/api/price/store-search', {method: 'POST', body: JSON.stringify({
        storeRowId: Number(s.storeRowId), keyword: s.keyword.trim(),
        priceMin: s.min === '' ? null : Number(s.min), priceMax: s.max === '' ? null : Number(s.max),
        priceBasis: s.basis, limit: 100})});
      s.items = result.items || [];
      s.total = result.total || 0;
      s.scanned = result.scanned || 0;
      s.storeName = result.storeName || '';
      s.note = result.note || '';
      s.executed = true;
      if (result.sessionCleared) {
        state.session = {present: false};
        state.notice = '';
        state.error = false;
        showTransient(result.message || '账号信息已失效，已自动清除。请到「价格概览」先登录。', true, 15000);
      } else if (result.status !== 'ok') {
        state.notice = result.message || '门店读取失败。';
        state.error = true;
      } else { state.notice = ''; state.error = false; }
    } catch (error) {
      s.items = []; s.executed = true;
      state.notice = error.message; state.error = true;
    }
    s.loading = false; render();
  }

  function searchSelectedItems(extra) {
    const s = state.search;
    if (extra) return extra;
    return s.items.filter(item => !item.exists && s.selection.has(item.goodsId));
  }

  async function addStoreItems(items) {
    const fresh = (items || []).filter(item => !item.exists);
    if (!fresh.length) { state.notice = '这些商品都已在监控中，无需重复添加。'; state.error = false; render(); return; }
    const s = state.search;
    try {
      const result = await api('/api/price/products/batch-add', {method: 'POST', body: JSON.stringify({
        storeRowId: Number(s.storeRowId), overwrite: false, items: fresh.map(item => ({
          goodsId: item.goodsId, title: item.title, price: item.price, originalPrice: item.originalPrice,
          soldOut: item.soldOut, storeId: item.storeId, storeName: item.storeName, region: item.region, url: item.url,
        }))})});
      for (const item of fresh) {
        item.exists = true;
        const local = s.items.find(row => row.goodsId === item.goodsId);
        if (local) local.exists = true;
      }
      s.selection.clear();
      state.notice = '已加入 ' + result.addedCount + ' 个商品' +
        (result.conflictCount ? '，' + result.conflictCount + ' 个已在监控中已跳过' : '') +
        (result.failedCount ? '，失败 ' + result.failedCount + ' 个' : '') + '。';
      state.error = result.failedCount > 0;
      await loadList();
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  /* ------------------------------------------------------------ 地区管理 */
  function refreshButtonHtml() {
    const busy = state.refreshing === state.view;
    return '<button class="page-refresh' + (busy ? ' spinning' : '') + '" type="button" data-price="refresh-page"' +
      ' aria-label="刷新" title="刷新当前页面数据"' + (busy ? ' disabled aria-busy="true"' : '') + '>' +
      '<svg class="icon" aria-hidden="true"><use href="#i-refresh"/></svg></button>';
  }

  function regionsView() {
    const rows = state.regionList.map(item => '<tr>' +
      '<td><strong>' + esc(item.name) + '</strong></td>' +
      '<td>' + (item.storeCount ? '<button class="store-link link-button" data-price="view-region-stores" data-region="' + esc(item.name) + '">' + item.storeCount + ' 家</button>' : '<span class="pr-none">0</span>') + '</td>' +
      '<td>' + (item.productCount ? '<span class="pill ok">' + item.productCount + ' 个</span>' : '<span class="pr-none">0</span>') + '</td>' +
      '<td class="mono">' + item.sortOrder + '</td>' +
      '<td class="col-updated">' + esc(ago(item.updatedAt)) + '</td>' +
      '<td class="row-actions"><button class="btn btn-small" data-price="region-edit" data-id="' + item.id + '">编辑</button>' +
      '<button class="btn btn-small" data-price="view-region-stores" data-region="' + esc(item.name) + '">查看门店</button>' +
      '<button class="btn btn-small" data-price="region-delete" data-id="' + item.id + '">删除</button></td></tr>').join('') ||
      '<tr><td colspan="6"><div class="empty">' + (state.regionFilters.q ? '没有匹配的地区。' : '还没有地区，点「＋ 新增地区」添加。') + '</div></td></tr>';
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE CENTER / 地区管理</span><h2>地区管理</h2>' +
      '<p>地区与门店为 1:N；删除前需先处理该地区下的门店和有效商品。</p></div>' + refreshButtonHtml() + '</header>' +
      noticeBox() +
      '<div class="price-toolbar">' +
      '<input data-region-filter="q" placeholder="搜索地区名称" value="' + esc(state.regionFilters.q) + '">' +
      '<span class="spacer"></span>' +
      '<button class="btn btn-primary" data-price="region-new">＋ 新增地区</button></div>' +
      '<div class="table-wrap"><table class="price-table region-table" data-col-config="price-regions"><thead><tr>' +
      '<th>地区</th><th>门店数</th><th>监控商品数</th><th>排序</th><th>更新时间</th><th>操作</th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<p class="price-footnote">有效商品包含已暂停但未彻底删除的商品；彻底删除后才会释放地区引用。</p></section>';
  }

  async function refreshRegions() {
    try {
      await loadRegions(state.regionFilters.q);
      state.notice = '';
      state.error = false;
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  function openRegionEditor(region) {
    state.regionDraft = region ? {id: region.id, name: region.name, sortOrder: region.sortOrder} : {name: '', sortOrder: ''};
    renderRegionEditor();
  }

  function renderRegionEditor() {
    const draft = state.regionDraft || {};
    const isNew = !draft.id;
    showModal('<h3>' + (isNew ? '新增地区' : '编辑地区') + '</h3>' +
      (state.storeError ? '<div class="price-notice error">' + esc(state.storeError) + '</div>' : '') +
      '<label class="field"><span>地区名称（必填，≤20 字）</span><input data-region-edit="name" maxlength="20" value="' + esc(draft.name || '') + '" placeholder="如 南京"></label>' +
      '<label class="field"><span>排序值（可选，数字越小越靠前）</span><input type="number" data-region-edit="sortOrder" value="' + esc(draft.sortOrder == null ? '' : draft.sortOrder) + '" placeholder="留空自动排在末尾"></label>' +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">取消</button>' +
      '<button class="btn btn-primary" data-price="region-save">' + (isNew ? '新增地区' : '保存修改') + '</button></div>');
  }

  async function saveRegion() {
    const read = (key) => {
      const field = modalEl.querySelector('[data-region-edit="' + key + '"]');
      return field ? field.value.trim() : '';
    };
    const payload = {name: read('name'), sortOrder: read('sortOrder') === '' ? null : Number(read('sortOrder'))};
    if (!payload.name) { state.storeError = '请填写地区名称'; renderRegionEditor(); return; }
    if (state.regionDraft && state.regionDraft.id) payload.id = state.regionDraft.id;
    try {
      await api('/api/price/regions', {method: 'POST', body: JSON.stringify(payload)});
      closeModal();
      state.storeError = '';
      state.notice = payload.id ? '地区已更新。' : '地区已新增。';
      state.error = false;
      await loadRegions(state.regionFilters.q);
      render();
    } catch (error) {
      state.storeError = error.message;
      renderRegionEditor();
    }
  }

  async function deleteRegion(id) {
    if (!confirm('删除该地区？有门店或有效商品时会被拒绝。')) return;
    try {
      await api('/api/price/regions/' + id + '/delete', {method: 'POST'});
      state.notice = '已删除地区。';
      state.error = false;
    } catch (error) {
      state.notice = error.message;
      state.error = true;
      showTransient(error.message, true, 15000);
    }
    await loadRegions(state.regionFilters.q);
    render();
  }

  /* ------------------------------------------------------------ 门店管理 */
  function filteredStores() {
    const f = state.storeFilters;
    const keyword = (f.q || '').trim().toLowerCase();
    return state.stores.filter(store =>
      (!f.region || store.region === f.region) &&
      (!keyword || (store.name || '').toLowerCase().includes(keyword) ||
        String(store.storeId || '').includes(keyword)));
  }

  function storesView() {
    const f = state.storeFilters;
    const regions = [...new Set([...state.regions, ...state.stores.map(store => store.region).filter(Boolean)])];
    const regionOptions = '<option value="">全部地区</option>' + regions.map(region =>
      '<option value="' + esc(region) + '"' + (f.region === region ? ' selected' : '') + '>' +
      esc(region) + '</option>').join('');
    const rows = filteredStores().map(store => '<tr>' +
      '<td class="col-store-name"><strong>' + esc(store.name) + '</strong><small class="wb-success-time">store_id ' + esc(store.storeId) + '</small></td>' +
      '<td class="col-region">' + (store.region
        ? '<button class="store-link link-button" data-price="go-region" data-region="' + esc(store.region) + '">' + esc(store.region) + '</button>'
        : '<span class="pr-none">未标注</span>') + '</td>' +
      '<td>' + (store.productCount ? '<span class="pill ok">' + store.productCount + ' 个</span>' : '<span class="pr-none">0</span>') + '</td>' +
      '<td>' + (store.sampleUrl
        ? '<a class="store-link" href="' + esc(store.sampleUrl) + '" target="_blank" rel="noreferrer">示例链接</a>'
        : '<span class="pr-none">—</span>') + '</td>' +
      '<td class="col-updated">' + esc(ago(store.updatedAt)) + '</td>' +
      '<td class="row-actions"><button class="btn btn-small" data-price="store-edit" data-id="' + store.id + '">编辑</button>' +
      '<button class="btn btn-small" data-price="store-delete" data-id="' + store.id + '">删除</button></td></tr>').join('') ||
      '<tr><td colspan="6"><div class="empty">' +
      (state.stores.length ? '没有符合筛选条件的门店。' : '还没有门店，点「＋ 新增门店」添加。') + '</div></td></tr>';
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE CENTER / 门店管理</span><h2>门店管理</h2>' +
      '<p>维护门店名称、store_id 与所属地区；store_id 全局唯一，有商品记录时不可修改。</p></div>' + refreshButtonHtml() + '</header>' +
      noticeBox() +
      '<div class="price-toolbar">' +
      '<select data-store-filter="region">' + regionOptions + '</select>' +
      '<input data-store-filter="q" placeholder="搜索门店名 / store_id" value="' + esc(f.q) + '">' +
      '<span class="spacer"></span>' +
      '<button class="btn btn-primary" data-price="store-new">＋ 新增门店</button></div>' +
      '<div class="table-wrap"><table class="price-table store-table" data-col-config="price-stores-v2"><thead><tr>' +
      '<th>门店名称 / ID</th><th>地区</th><th>监控商品</th><th>示例链接</th><th>更新时间</th><th>操作</th>' +
      '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
      '<p class="price-footnote">删除前请先处理该门店下已监控的商品；删除有有效商品的门店会被拒绝。地区名称可点击进入地区管理。</p></section>';
  }

  async function refreshStores() {
    try {
      await loadSession();
      await loadRegions();
      await loadStores();
      state.notice = '';
      state.error = false;
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  let storeResolveSequence = 0;
  function openStoreEditor(store) {
    if (modalEl && !modalEl.hidden && !closeModal()) return;
    state.storeDraft = store ? {...store} : {};
    state.storeError = '';
    renderStoreEditor();
  }

  function captureStoreDraft() {
    if (!state.storeDraft || !modalEl) return;
    modalEl.querySelectorAll('[data-store-edit]').forEach(field => {
      state.storeDraft[field.dataset.storeEdit] = field.value;
    });
  }

  function renderStoreEditor() {
    const draft = state.storeDraft || {};
    const isNew = !draft.id;
    const currentRegionId = draft.regionId != null ? draft.regionId : regionIdOf(draft.region);
    const regionOptions = '<option value="">请选择地区</option>' + state.regionList.map(region =>
      '<option value="' + region.id + '"' + (String(currentRegionId) === String(region.id) ? ' selected' : '') + '>' +
      esc(region.name) + '</option>').join('');
    showModal('<h3>' + (isNew ? '新增门店' : '编辑门店') + '</h3>' +
      '<p class="wb-form-step">粘贴链接 → 核对门店信息 → 选择地区 → 保存</p>' +
      (state.storeError ? '<div class="price-notice error" role="alert">' + esc(state.storeError) + '</div>' : '') +
      '<label class="field"><span>示例链接</span><textarea data-store-edit="sampleUrl" rows="3" placeholder="粘贴该门店任一标准商品链接">' + esc(draft.sampleUrl || '') + '</textarea></label>' +
      '<div class="edit-row"><button type="button" class="btn" data-price="store-resolve">识别门店</button>' +
      '<span class="hint" data-role="store-resolve-hint" role="status">读取平台门店名称与 ID</span></div>' +
      '<div class="wb-store-result" data-role="store-result" hidden></div>' +
      '<label class="field"><span>门店名称（必填，≤60 字）</span><input data-store-edit="name" maxlength="60" value="' + esc(draft.name || '') + '" placeholder="识别后核对门店名称"></label>' +
      '<label class="field"><span>门店 ID（store_id，必填）</span><input data-store-edit="storeId" inputmode="numeric" value="' + esc(draft.storeId || '') + '"' + (draft.productCount ? ' readonly' : '') + ' placeholder="链接识别后自动填写"></label>' +
      (draft.productCount ? '<p class="wb-store-id-note">该门店关联 ' + draft.productCount + ' 个商品，门店 ID 不可修改。</p>' : '') +
      '<label class="field"><span>所属地区（必填）</span><select data-store-edit="regionId">' + regionOptions + '</select></label>' +
      '<p class="hint">地区由你选择；更换有商品的门店地区时，需要确认商品一并迁移。</p>' +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">取消</button>' +
      '<button class="btn btn-primary" data-price="store-save">' + (isNew ? '新增门店' : '保存修改') + '</button></div>', {kind: 'store'});
  }

  async function saveStore() {
    const read = (key) => {
      const field = modalEl.querySelector('[data-store-edit="' + key + '"]');
      return field ? field.value.trim() : '';
    };
    if (modalEl.dataset.resolving === 'true') return;
    captureStoreDraft();
    const payload = {
      regionId: read('regionId'), name: read('name'),
      storeId: read('storeId'), sampleUrl: read('sampleUrl'),
    };
    if (!payload.regionId) { state.storeError = '请选择门店所属地区'; renderStoreEditor(); return; }
    payload.regionId = Number(payload.regionId);
    if (!payload.name) { state.storeError = '请填写门店名称'; renderStoreEditor(); return; }
    if (!payload.storeId && !payload.sampleUrl) { state.storeError = '请填写 store_id，或粘贴示例链接识别'; renderStoreEditor(); return; }
    if (state.storeDraft && state.storeDraft.id) payload.id = state.storeDraft.id;
    try {
      const data = await api('/api/price/stores', {method: 'POST', body: JSON.stringify(payload)});
      closeModal(true);
      state.notice = '已保存门店：' + data.store.name + '（' + data.store.storeId + '）。';
      state.error = false;
      await loadStores();
      await loadRegions();
      render();
    } catch (error) {
      if (error.data && error.data.requiresCascade) {
        const regionName = error.data.region || regionNameById(payload.regionId);
        if (confirm(error.message || ('该门店下有 ' + error.data.productCount + ' 个商品，确认后会一并迁移。'))) {
          try {
            const data = await api('/api/price/stores', {method: 'POST',
              body: JSON.stringify({...payload, cascadeProducts: true})});
            closeModal(true);
            state.notice = '已保存门店并把商品迁移到「' + (regionName || data.store.region) + '」。';
            state.error = false;
            await loadStores();
            await loadRegions();
            render();
            return;
          } catch (inner) {
            state.storeError = inner.message;
          }
        } else {
          state.storeError = '';
          closeModal(true);
          return;
        }
      } else {
        state.storeError = error.message;
      }
      renderStoreEditor();
    }
  }

  async function resolveStoreFromUrl() {
    const draft = state.storeDraft;
    const urlField = modalEl.querySelector('[data-store-edit="sampleUrl"]');
    const hint = modalEl.querySelector('[data-role="store-resolve-hint"]');
    const resultBox = modalEl.querySelector('[data-role="store-result"]');
    const idField = modalEl.querySelector('[data-store-edit="storeId"]');
    const nameField = modalEl.querySelector('[data-store-edit="name"]');
    const url = urlField && urlField.value.trim();
    if (!url) { if (hint) hint.textContent = '先粘贴该门店的标准链接。'; return; }
    const sequence = ++storeResolveSequence;
    const epoch = modalEpoch;
    const valid = () => sequence === storeResolveSequence && epoch === modalEpoch &&
      state.storeDraft === draft && !modalEl.hidden && urlField.isConnected && urlField.value.trim() === url;
    const button = modalEl.querySelector('[data-price="store-resolve"]');
    const save = modalEl.querySelector('[data-price="store-save"]');
    button.disabled = true; save.disabled = true; modalEl.dataset.resolving = 'true';
    resultBox.hidden = true; draft.recognized = null;
    hint.textContent = '正在读取平台门店信息，请稍候…';
    try {
      const result = await api('/api/price/stores/resolve', {method: 'POST', body: JSON.stringify({url})});
      if (!valid()) return;
      if (result.sessionCleared) state.session = {present: false};
      if (result.status !== 'ok' || !result.storeName) {
        hint.textContent = result.message || '没有读取到门店名称，请确认链接后重试。';
        return;
      }
      if (idField.value.trim() && idField.value.trim() !== result.storeId) {
        hint.textContent = '链接中的门店 ID 与当前门店不同，请核对后再识别。';
        return;
      }
      draft.recognized = {...result, url};
      if (!idField.value.trim()) idField.value = result.storeId;
      if (!nameField.value.trim()) nameField.value = result.storeName;
      resultBox.innerHTML = '<p>平台识别结果</p><strong>' + esc(result.storeName) + '</strong><code>store_id ' + esc(result.storeId) + '</code>' +
        '<p>当前名称：' + esc(nameField.value.trim() || '未填写') + '</p>' +
        '<button type="button" class="btn" data-price="store-adopt-name">采用此名称</button>';
      resultBox.hidden = false;
      hint.textContent = '识别完成，请核对名称后保存。';
      modalEl.dataset.dirty = 'true';
      captureStoreDraft();
    } catch (error) {
      if (valid()) hint.textContent = '识别失败：' + error.message;
    } finally {
      if (valid()) { button.disabled = false; save.disabled = false; delete modalEl.dataset.resolving; }
    }
  }

  /* ------------------------------------------------------------ 价格概览 */
  function overviewView() {
    const o = state.overview || {total: 0, normal: 0, soldOut: 0, login: 0, stale: 0, regions: [], recent: []};
    const latest = (o.recent || [])[0];
    return '<section class="price-page">' +
      '<header class="price-head"><div><h2>价格概览</h2><p>先查看状态，再进入记录处理。</p></div>' +
      '<div class="price-head-actions">' + refreshButtonHtml() + accountCard() + '</div></header>' +
      noticeBox() + jobBar() +
      '<div class="price-kpis">' +
      [['监控总数', o.total, '', '全部已登记商品'], ['正常', o.normal, 'normal', '最近采集状态'],
       ['需处理', o.needsAttention, 'abnormal', '登录、验证或采集异常'], ['可能过期', o.stale, '', '与其他状态可能重叠']]
        .map(([name, count, status, note]) => '<button type="button" class="price-kpi" data-price="overview-records" data-status="' + status + '"><span>' + name + '</span><strong>' + (count || 0) + '</strong><small>' + note + '</small></button>').join('') + '</div>' +
      '<div class="wb-overview-meta"><span>补货中 ' + (o.soldOut || 0) + '</span><span>地区 ' + state.regionList.length + '</span><span>门店 ' + state.stores.length + '</span></div>' +
      '<div class="overview-actions"><button class="btn btn-primary" data-price="new">＋ 新增商品</button>' +
      '<button class="btn" data-price="go-search">门店选品</button><button class="btn" data-price="go-regions">地区管理</button><button class="btn" data-price="go-stores">门店管理</button></div>' +
      '<p class="price-footnote">' + (latest ? '最近成功更新：' + esc(latest.title || latest.goods_id || '商品') + ' · ' + ago(latest.last_success_at || latest.last_checked_at) : '还没有成功采集记录。') + '</p></section>';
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
    return '<section class="price-page"><header class="price-head"><div><span class="eyebrow">PRICE CENTER / 定时任务</span><h2>定时任务</h2>' +
      '<p>各平台分别设置刷新周期；不承担档案维护。</p></div>' + refreshButtonHtml() + '</header>' +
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
      '<td class="col-region">' + esc(regionLabel(item.region)) + '</td>' +
      '<td class="col-store">' + esc(item.store_name || '—') + '</td>' +
      '<td class="mono">' + esc(item.goods_id || '—') + '</td>' +
      '<td>' + esc(item.group_name || '未分组') + '</td>' +
      '<td><span class="pill ' + (item.enabled === 0 ? 'mute' : 'ok') + '">' + (item.enabled === 0 ? '已暂停' : '已启用') + '</span></td>' +
      '<td class="row-actions"><button class="btn btn-small" data-price="edit" data-id="' + item.id + '">编辑</button>' +
      '<button class="btn btn-small" data-price="detail" data-id="' + item.id + '">详情</button>' +
      (item.enabled === 0
        ? '<button class="btn btn-small" data-price="enable" data-id="' + item.id + '">恢复监控</button>'
        : '<button class="btn btn-small" data-price="pause" data-id="' + item.id + '">暂停监控</button>') +
      '<button class="btn btn-small btn-warn" data-price="purge" data-id="' + item.id + '">彻底删除</button></td></tr>').join('') ||
      '<tr><td colspan="8"><div class="empty">还没有监控商品，点「新增商品」把链接加进来。</div></td></tr>';
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE CENTER / 监控商品</span><h2>监控商品</h2>' +
      '<p>维护链接、地区、门店、分组和启停；不需要时可暂停或彻底删除。</p></div>' + refreshButtonHtml() + '</header>' +
      noticeBox() + loginBanner() +
      '<div class="price-toolbar">' +
      '<select data-price-filter="group"><option value="all">全部分组</option>' + groups + '<option value="__new">＋ 新建分组</option></select>' +
      '<input data-price-filter="region" placeholder="地区筛选，如 南京" value="' + esc(state.filters.region) + '">' +
      '<input data-price-filter="q" placeholder="搜索商品名 / 商品ID / 链接" value="' + esc(state.filters.q) + '">' +
      '<select data-price-filter="platform"><option value="">全部平台</option>' +
      '<option value="main"' + (state.filters.platform === 'main' ? ' selected' : '') + '>拼多多</option>' +
      '<option value="mall"' + (state.filters.platform === 'mall' ? ' selected' : '') + '>多多买菜</option></select>' +
      '<span class="spacer"></span>' +
      '<button class="btn btn-small" data-price="restore-paused">恢复全部暂停</button>' +
      '<button class="btn btn-primary" data-price="new">＋ 新增商品</button></div>' +
      '<div class="table-wrap"><table class="price-table" data-col-config="price-products"><thead><tr>' +
      '<th>商品</th><th>平台</th><th>地区</th><th>门店</th><th>商品ID</th><th>分组</th><th>监控</th><th>操作</th></tr></thead>' +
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

  function selectedVisibleIds() {
    return state.list.items.filter(item => state.selection.has(Number(item.id))).map(item => Number(item.id));
  }
  function pruneSelection() {
    state.selection = new Set(selectedVisibleIds());
  }

  function recordsView() {
    pruneSelection();
    const items = state.list.items;
    const allChecked = items.length > 0 && items.every(i => state.selection.has(i.id));
    const rows = items.map(item => '<tr' + (state.selection.has(item.id) ? ' class="selected"' : '') + '>' +
      '<td class="col-check"><input type="checkbox" data-price="select" data-id="' + item.id + '"' +
      (state.selection.has(item.id) ? ' checked' : '') + '></td>' +
      '<td><div class="p-name">' + esc(item.title || '（未解析标题）') + '</div>' +
      '<div class="p-sub">' + esc(PLATFORM[item.platform] || '') + (item.group_name ? ' · ' + esc(item.group_name) : '') + '</div></td>' +
      '<td class="col-region">' + esc(regionLabel(item.region)) + '</td>' +
      '<td class="col-store">' + esc(item.store_name || '—') + '</td>' +
      '<td class="col-price">' + priceCell(item) + '</td>' +
      '<td class="col-final">' + finalPriceCell(item) + sparkline(item.spark) + '</td>' +
      '<td>' + badge(item) + '</td>' +
      '<td>' + ago(item.last_checked_at || item.last_success_at) + '<small class="wb-success-time">最近成功：' + ago(item.last_success_at) + '</small></td>' +
      '<td class="row-actions"><button class="btn btn-small" data-price="detail" data-id="' + item.id + '">详情</button>' +
      refreshButton(item) + '</td></tr>').join('') ||
      '<tr><td colspan="9"><div class="empty">还没有价格记录。先在「商品管理」添加商品，然后点「全部更新价格」。</div></td></tr>';
    const groups = state.groups.map(g => '<option value="' + (g.id == null ? 0 : g.id) + '"' +
      (String(state.filters.group) === String(g.id == null ? 0 : g.id) ? ' selected' : '') + '>' +
      esc(g.name) + '</option>').join('');
    return '<section class="price-page">' +
      '<header class="price-head"><div><span class="eyebrow">PRICE CENTER / 价格记录</span><h2>价格记录</h2>' +
      '<p>查看价格、状态、历史与导出；这里不会维护地区或门店。</p></div>' + refreshButtonHtml() + '</header>' +
      noticeBox() + loginBanner() +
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
        : '<button class="btn btn-login" data-price="need-login">登录后更新</button>') +
      (state.session.present ? '<button class="btn btn-small" data-price="precise" title="逐个加购→结算读取原价和到手价，较慢（约10秒/个）">精算到手价</button>' : '') + '</div>' +
      (state.selection.size ? '<div class="bulk-bar"><strong>已选 ' + state.selection.size + ' 个</strong>' +
        (state.session.present
          ? (state.cooldown > 0
            ? '<button class="btn btn-small btn-warn" data-price="cooldown-info">更新所选（主站冷却中）</button>'
            : '<button class="btn btn-small btn-primary" data-price="refresh-selected">更新所选</button>')
          : '<button class="btn btn-small btn-login" data-price="need-login">登录后更新所选</button>') +
        (state.session.present ? '<button class="btn btn-small" data-price="precise-selected">精算所选到手价</button>' : '') +
        '<button class="btn btn-small" data-price="move-group">移动到分组</button>' +
        '<button class="btn btn-small" data-price="clear-selection">取消选择</button></div>' : '') +
      '<div class="table-wrap"><table class="price-table" data-col-config="price-records"><thead><tr>' +
      '<th class="col-check"><input type="checkbox" data-price="select-page"' + (allChecked ? ' checked' : '') + '></th>' +
      '<th>商品</th><th>地区</th><th>门店</th><th>原价</th><th>到手价</th><th>状态</th><th>上次更新</th><th>操作</th></tr></thead>' +
      '<tbody>' + rows + '</tbody></table></div>' + pager() + '</section>';
  }

  function noticeBox() {
    return state.notice ? '<div class="price-notice ' + (state.error ? 'error' : '') + '">' + esc(state.notice) + '</div>' : '';
  }
  function loginBanner() {
    if (state.session.present) return '';
    return '<div class="login-strip"><span>账号未登录 · 请到「价格概览」登录</span><button class="btn btn-small btn-login" data-price="go-overview">去登录</button></div>';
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
    if (scheduleRoot) scheduleRoot.innerHTML = scheduleView();
    if (searchRoot) searchRoot.innerHTML = searchView();
    if (storesRoot) storesRoot.innerHTML = storesView();
    if (regionsRoot) regionsRoot.innerHTML = regionsView();
    ensureModal();
    document.dispatchEvent(new CustomEvent('retail-price-context', {detail: {present: Boolean(state.session.present), scope: state.storeFilters.region || state.search.region || state.filters.region || '全部地区'}}));
    window.RetailLinkWorkbench?.scan();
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
      await loadRegions();
      await loadStores();
      await loadList();
      await loadOverview();
      await loadSchedule();
      render();
    } catch (error) { state.notice = error.message; state.error = true; render(); }
  }

  async function refreshPage() {
    const view = state.view;
    if (!view || state.refreshing === view) return;
    const rerunSearch = view === 'search' && state.search.executed;
    state.refreshing = view;
    render();
    try {
      if (view === 'overview') {
        await loadSession(); await loadRegions(); await loadStores(); await loadList(); await loadOverview(); await loadSchedule();
      } else if (view === 'products') {
        await loadSession(); await loadRegions(); await loadStores(); await loadList(); await loadOverview();
      } else if (view === 'records') {
        await loadSession(); await loadList(); await loadSchedule();
      } else if (view === 'regions') {
        await loadRegions(state.regionFilters.q);
      } else if (view === 'stores') {
        await loadSession(); await loadRegions(); await loadStores();
      } else if (view === 'schedule') {
        await loadSchedule();
      } else if (view === 'search') {
        await loadSession(); await loadRegions(); await loadStores();
        if (rerunSearch) {
          const previous = new Set(state.search.selection);
          showTransient('正在重新读取门店，通常 3–10 秒…', false, 5000);
          await runStoreSearch();
          for (const goodsId of previous) {
            const item = state.search.items.find(row => row.goodsId === goodsId && !row.exists);
            if (item) state.search.selection.add(goodsId);
          }
        }
      }
      state.refreshing = '';
      state.notice = '';
      state.error = false;
      render();
      showTransient('已刷新', false, 2500);
    } catch (error) {
      state.refreshing = '';
      state.notice = error.message;
      state.error = true;
      render();
      showTransient(error.message, true, 15000);
    }
  }

  /* ---------------------------------------------------------------- 弹层 */
  let modalEl = null, modalEpoch = 0, modalReturnFocus = null;
  function syncModalLayout() {
    const parallel = modalEl && !modalEl.hidden && ['store', 'product', 'detail'].includes(modalEl.dataset.kind) && window.innerWidth >= 1280;
    document.body.classList.toggle('wb-detail-open', Boolean(parallel));
    if (!modalEl || modalEl.hidden) return;
    modalEl.dataset.parallel = String(Boolean(parallel));
    const panel = modalEl.querySelector('.price-modal-card');
    panel.setAttribute('role', parallel ? 'region' : 'dialog');
    if (parallel) panel.removeAttribute('aria-modal'); else panel.setAttribute('aria-modal', 'true');
  }
  function ensureModal() {
    if (modalEl && document.body.contains(modalEl)) return;
    modalEl = document.createElement('div');
    modalEl.id = 'price-modal';
    modalEl.hidden = true;
    document.body.appendChild(modalEl);
    modalEl.addEventListener('click', onModalClick);
    modalEl.addEventListener('change', onModalChange);
    modalEl.addEventListener('input', onModalChange);
    modalEl.addEventListener('keydown', event => {
      if (event.key === 'Escape') { event.preventDefault(); closeModal(); return; }
      if (event.key !== 'Tab' || modalEl.dataset.parallel === 'true') return;
      const fields = [...modalEl.querySelectorAll('button,input,select,textarea,a[href],summary')].filter(el => !el.disabled && el.getClientRects().length);
      if (!fields.length) return;
      const first = fields[0], last = fields[fields.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    });
    window.addEventListener('resize', syncModalLayout);
  }
  function closeModal(force = false) {
    if (modalEl && !modalEl.hidden && !force && modalEl.dataset.dirty === 'true' &&
        !confirm('还有未保存的修改，放弃修改并关闭？')) return false;
    ++modalEpoch; ++storeResolveSequence; ++productStoreSequence;
    clearTimeout(productStoreTimer); productStorePromise = null;
    if (modalEl) { modalEl.hidden = true; modalEl.innerHTML = ''; delete modalEl.dataset.dirty; delete modalEl.dataset.resolving; delete modalEl.dataset.saving; }
    document.body.classList.remove('wb-detail-open');
    state.detail = null; state.editing = null;
    if (modalReturnFocus?.isConnected) modalReturnFocus.focus({preventScroll: true});
    return true;
  }
  function showModal(html, options = {}) {
    ensureModal();
    const continuing = !modalEl.hidden && modalEl.dataset.kind === (options.kind || 'dialog');
    if (modalEl.hidden) modalReturnFocus = document.activeElement;
    const dirty = continuing && modalEl.dataset.dirty === 'true';
    ++modalEpoch;
    modalEl.dataset.kind = options.kind || 'dialog';
    modalEl.dataset.dirty = String(Boolean(dirty));
    delete modalEl.dataset.resolving;
    const close = ['store', 'product', 'detail'].includes(options.kind) ? '<button type="button" class="btn wb-detail-close" data-price="close-modal" aria-label="关闭详情">关闭</button>' : '';
    modalEl.innerHTML = '<div class="price-modal-mask" data-price="close-modal"></div><div class="price-modal-card">' + close + html + '</div>';
    modalEl.hidden = false;
    const panel = modalEl.querySelector('.price-modal-card');
    panel.setAttribute('aria-label', panel.querySelector('h3')?.textContent || '详情');
    syncModalLayout();
    const epoch = modalEpoch;
    requestAnimationFrame(() => {
      if (epoch !== modalEpoch || modalEl.hidden) return;
      (panel.querySelector('input:not([readonly]),textarea,select') || panel.querySelector('button'))?.focus({preventScroll: true});
    });
  }

  function editorHtml(product) {
    const p = product || {};
    const groups = state.groups.map(g => '<option value="' + (g.id == null ? 0 : g.id) + '"' +
      (String(p.group_id == null ? 0 : p.group_id) === String(g.id == null ? 0 : g.id) ? ' selected' : '') + '>' + esc(g.name) + '</option>').join('');
    return '<h3>' + (product ? '编辑商品' : '新增商品') + '</h3>' +
      '<label class="field"><span>商品链接（必填）</span><textarea data-edit="url" rows="3" placeholder="https://mobile.yangkeduo.com/goods2.html?ps=...">' + esc(p.url || '') + '</textarea></label>' +
      '<div class="edit-row"><button class="btn btn-small" data-price="resolve">解析链接</button><span class="hint" data-role="resolve-hint">解析会打开页面，通常 3–8 秒</span></div>' +
      '<p class="hint" style="margin:-4px 0 10px">支持<b>多多买菜</b>分享链接与<b>主站商品链接</b>。同一商品在南京、北京等不同地区，请各建一条并填写地区；主站每轮最多 3 条、间隔约 12 秒，遇 429 冷却 60 分钟。</p>' +
      '<div class="edit-grid"><label class="field"><span>地区（必填）</span><select data-edit="regionId"><option value="">' + ((p.region && !regionIdOf(p.region)) ? '未知（请选择）' : '请选择地区') + '</option>' + state.regionList.map(r => '<option value="' + r.id + '"' + (String(regionIdOf(p.region)) === String(r.id) ? ' selected' : '') + '>' + esc(r.name) + '</option>').join('') + '</select></label>' +
      '<label class="field"><span>门店名称（自动识别）</span><input data-edit="storeName" value="' + esc(p.store_name || '') + '" readonly placeholder="粘贴链接后自动匹配门店"></label></div>' +
      '<p class="hint" data-role="product-store-hint" role="status">已有门店直接沿用；未登记门店会识别真实名称，保存商品时自动添加。</p>' +
      '<label class="field"><span>商品名称（留空则用解析结果）</span><input data-edit="title" value="' + esc(p.title || '') + '" placeholder="可自定义名称"></label>' +
      '<label class="field"><span>标价（原价，元，留空=用采集到的原价）</span><input type="number" step="0.01" min="0" data-edit="originalPrice" value="' + esc(p.original_price == null ? '' : p.original_price) + '" placeholder="例如 9.99"></label>' +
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
      '<td>' + yuan(r.original_price != null ? r.original_price : r.price) + (r.range_min != null && r.range_max != null ? ' <small>(' + yuan(r.range_min) + '~' + yuan(r.range_max) + ')</small>' : '') + '</td>' +
      '<td>' + (r.final_price != null ? yuan(r.final_price) : '—') + '</td>' +
      '<td>' + esc(TYPE[r.price_type] || r.price_type || '—') + '</td>' +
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
      (item.final_price != null
        ? '<div class="detail-final">原价 <b>' + yuan(item.original_price != null ? item.original_price : item.price) + '</b>　到手价 <strong>' + yuan(item.final_price) + '</strong></div>'
        : '') +
      (item.status_reason ? '<div class="detail-reason">' + esc(item.status_reason) + '</div>' : '') +
      '<div class="detail-sub">当前到手价 ' + yuan(item.price) + '（采集于 ' + ago(item.last_success_at) + '）<br>' +
      '最近一次尝试 ' + ago(item.last_checked_at) + ' · ' + label(item.status) + '</div>' +
      priceChart(all) +
      '<div class="history-head"><strong>历史价格</strong><span>' + (summary.total || 0) + ' 次' +
      (summary.low != null ? ' · 最低 ' + yuan(summary.low) + ' · 最高 ' + yuan(summary.high) : '') + '</span></div>' +
      '<div class="table-wrap small"><table class="price-table"><thead><tr><th>采集时间</th><th>原价</th><th>到手价</th><th>类型</th><th>状态</th></tr></thead><tbody>' + rows + '</tbody></table></div>' + more +
      '<div class="modal-actions"><button class="btn" data-price="close-modal">关闭</button>' +
      '<button class="btn" data-price="open-external" data-id="' + item.id + '">用专用浏览器打开</button>' +
      '<button class="btn" data-price="edit" data-id="' + item.id + '">编辑</button>' +
      refreshButton(item) + '</div>';
  }

  async function openDetail(id) {
    const product = state.list.items.find(i => String(i.id) === String(id)) || await api('/api/price/products/' + id);
    if (modalEl && !modalEl.hidden && !closeModal()) return;
    const detail = {product, records: [], summary: {}, display: 20};
    state.detail = detail;
    showModal('<div class="loading">加载历史价格…</div>', {kind: 'detail'});
    try {
      const [records, summary] = await Promise.all([
        api('/api/price/products/' + id + '/records?limit=200'),
        api('/api/price/products/' + id + '/records/summary'),
      ]);
      if (state.detail !== detail || modalEl.hidden) return;
      detail.records = records.items;
      detail.summary = summary;
    } catch (error) { if (state.detail !== detail || modalEl.hidden) return; state.notice = error.message; }
    if (state.detail !== detail || modalEl.hidden) return;
    showModal(await detailHtml(product), {kind: 'detail'});
  }

  /* ---------------------------------------------------------------- 动作 */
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
    if (!state.session.present) { showNeedLogin(); return; }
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
      showModal('<h3>请在专用浏览器完成登录</h3><p class="muted">扫码登录后点下面的按钮确认。Windows 确认时会按需关闭本产品打开的专用窗口后检查登录；若仍无法确认，请先关闭专用窗口再确认。</p>' +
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
          let expiredLogin = false;
          if (current.state === 'paused_login') {
            await loadSession();
            expiredLogin = !state.session.present;
          }
          const message = current.state === 'cancelled' ? '更新已取消。'
            : current.state === 'interrupted' ? '任务已中断，可重新更新。'
            : current.state === 'failed' ? ('更新失败：' + (current.message || '请重试'))
            : current.state === 'paused_login'
              ? (expiredLogin ? '账号信息已失效，已自动清除。请到「价格概览」先登录。'
                              : '更新暂停：需要登录后才能继续。')
            : String(current.state).startsWith('paused') ? ('更新暂停：' + (current.message || '请稍后重试'))
            : '更新完成：成功 ' + current.success + '，失败 ' + current.failed + '，跳过 ' + current.skipped + '。';
          state.notice = '';
          state.error = current.state === 'failed' || expiredLogin;
          showTransient(message, current.failed > 0 || expiredLogin, 30000);
          await loadList();
        }
        render();
      } catch (error) { stopPolling(); }
    }, 1000);
  }
  function stopPolling() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } }

  async function saveProduct(id) {
    if (modalEl.dataset.saving === 'true') return;
    const opening = modalEpoch;
    clearTimeout(productStoreTimer);
    if (productStorePromise) await productStorePromise;
    if (opening !== modalEpoch || modalEl.hidden || modalEl.dataset.kind !== 'product' || modalEl.dataset.saving === 'true') return;
    const read = (key) => {
      const field = modalEl.querySelector('[data-edit="' + key + '"]');
      return field ? field.value : '';
    };
    const payload = {
      url: read('url').trim(),
      title: read('title').trim(),
      regionId: read('regionId') === '' ? null : Number(read('regionId')),
      storeName: read('storeName').trim(),
      groupId: Number(read('group')) || null,
      tags: read('tags').split(',').map(t => t.trim()).filter(Boolean),
      originalPrice: read('originalPrice').trim() === '' ? null : Number(read('originalPrice')),
      enabled: modalEl.querySelector('[data-edit="enabled"]').checked,
    };
    if (!payload.url) { state.notice = '商品链接必填。'; state.error = true; render(); return; }
    if (!payload.regionId) { state.notice = '请选择地区'; state.error = true; showTransient('请选择地区', true, 12000); return; }
    const epoch = modalEpoch;
    modalEl.dataset.saving = 'true';
    const save = modalEl.querySelector('[data-price="save-product"]');
    if (save) save.disabled = true;
    const hint = modalEl.querySelector('[data-role="product-store-hint"]');
    if (hint) hint.textContent = '正在核对门店并保存商品…';
    try {
      if (id) await api('/api/price/products/' + id, {method: 'POST', body: JSON.stringify(payload)});
      else await api('/api/price/products', {method: 'POST', body: JSON.stringify(payload)});
      if (epoch === modalEpoch) closeModal(true);
      state.notice = id ? '已保存。' : '已添加商品，可点「更新价格」开始采集。';
      state.error = false;
      await loadList();
      await loadStores();
      render();
    } catch (error) {
      state.notice = error.message; state.error = true;
      if (epoch === modalEpoch && !modalEl.hidden && hint) hint.textContent = error.message;
      showTransient(error.message, true, 15000); render();
    } finally {
      if (epoch === modalEpoch) { delete modalEl.dataset.saving; if (save) save.disabled = false; }
    }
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
      if (act === 'refresh-page') { await refreshPage(); }
      else if (act === 'region-new') { openRegionEditor(null); }
      else if (act === 'region-edit') {
        const region = state.regionList.find(item => String(item.id) === String(id));
        if (region) openRegionEditor(region);
      }
      else if (act === 'region-save') { await saveRegion(); }
      else if (act === 'region-delete') { await deleteRegion(id); }
      else if (act === 'view-region-stores') {
        state.storeFilters.region = target.getAttribute('data-region') || '';
        window.RetailLinkWorkspace?.activate('price-stores');
      }
      else if (act === 'go-region') {
        state.regionFilters.q = target.getAttribute('data-region') || '';
        window.RetailLinkWorkspace?.activate('price-regions');
      }
      else if (act === 'go-regions') {
        state.regionFilters.q = '';
        window.RetailLinkWorkspace?.activate('price-regions');
      }
      else if (act === 'go-stores') { window.RetailLinkWorkspace?.activate('price-stores'); }
      else if (act === 'go-search') { window.RetailLinkWorkspace?.activate('price-search'); }
      else if (act === 'purge') {
        if (!confirm('彻底删除该商品及其全部历史价格？确认后不可恢复。')) return;
        try {
          await api('/api/price/products/' + id + '/purge', {method: 'POST'});
          state.notice = '已彻底删除商品及历史价格。'; state.error = false;
        } catch (error) {
          state.notice = error.message; state.error = true;
          showTransient(error.message, true, 15000);
        }
        await loadList(); await loadRegions(); render();
      }
      else if (act === 'store-new') { openStoreEditor(null); }
      else if (act === 'store-edit') {
        const store = state.stores.find(item => String(item.id) === String(id));
        if (store) openStoreEditor(store);
      }
      else if (act === 'store-save') { await saveStore(); }
      else if (act === 'store-resolve') { await resolveStoreFromUrl(); }
      else if (act === 'store-adopt-name') {
        const result = state.storeDraft?.recognized;
        const area = modalEl.querySelector('[data-store-edit="sampleUrl"]');
        if (result && area && area.value.trim() === result.url) {
          modalEl.querySelector('[data-store-edit="name"]').value = result.storeName;
          modalEl.dataset.dirty = 'true'; captureStoreDraft();
          modalEl.querySelector('[data-role="store-resolve-hint"]').textContent = '已采用平台名称，保存后生效。';
        }
      }
      else if (act === 'overview-records') {
        state.filters.status = target.dataset.status || '';
        state.list.page = 1;
        window.RetailLinkWorkspace?.activate('price-records');
        await loadList(); render();
      }
      else if (act === 'store-delete') {
        if (!confirm('删除该门店？门店下若还有监控商品将无法删除。')) return;
        try {
          await api('/api/price/stores/' + id + '/delete', {method: 'POST'});
          await loadStores();
          await loadRegions();
          state.notice = '已删除门店。'; state.error = false; render();
        } catch (error) {
          state.notice = error.message; state.error = true; render();
        }
      }
      else if (act === 'store-search') { await runStoreSearch(); }
      else if (act === 'search-clear') { state.search.selection.clear(); render(); }
      else if (act === 'search-add') { await addStoreItems(searchSelectedItems()); }
      else if (act === 'search-add-one') {
        const goodsId = target.getAttribute('data-goods');
        const item = state.search.items.find(row => row.goodsId === goodsId);
        if (item) await addStoreItems([item]);
      }
      else if (act === 'new') { state.editing = null; showModal(editorHtml(null), {kind: 'product'}); }
      else if (act === 'edit') { const product = state.list.items.find(i => String(i.id) === String(id)) || await api('/api/price/products/' + id); state.editing = product; showModal(editorHtml(product), {kind: 'product'}); }
      else if (act === 'detail') { await openDetail(id); }
      else if (act === 'status-detail') {
        const item = state.list.items.find(i => String(i.id) === String(id)) || await api('/api/price/products/' + id);
        await showStatusDetail(item);
      }
      else if (act === 'more-history') {
        state.detail.display = (state.detail.display || 20) + 20;
        showModal(await detailHtml(state.detail.product), {kind: 'detail'});
      }
      else if (act === 'save-product') { await saveProduct(id); }
      else if (act === 'close-modal') { closeModal(); }
      else if (act === 'resolve') { await resolveLink(); }
      else if (act === 'refresh-one') { await startJob({scope: 'row', ids: [Number(id)]}); }
      else if (act === 'refresh-selected') { await startJob({scope: 'selected', ids: selectedVisibleIds()}); }
      else if (act === 'refresh-all') { await startJob({scope: 'all'}); }
      else if (act === 'precise') { await startJob({scope: 'all', platform: 'mall', precise: true}); }
      else if (act === 'precise-selected') { await startJob({scope: 'selected', ids: selectedVisibleIds(), precise: true}); }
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
      else if (act === 'verify-login') {
        state.session = await api('/api/price/session', {method: 'POST'});
        state.notice = state.session.present ? '已检测到登录会话。'
          : state.session.unverified ? '暂时无法确认登录，请先关闭专用浏览器窗口，再点「我已登录」。'
            : '仍未检测到登录，请确认已扫码完成。';
        state.error = !state.session.present;
        if (!state.session.unverified) closeModal();
        else showTransient(state.notice, true, 15000);
        render();
      }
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

  let productStoreSequence = 0, productStoreTimer = null, productStorePromise = null;
  async function resolveProductStore() {
    const area = modalEl.querySelector('[data-edit="url"]');
    const hint = modalEl.querySelector('[data-role="product-store-hint"]');
    if (!area || !hint) return;
    const sequence = ++productStoreSequence, epoch = modalEpoch, url = area.value.trim();
    const name = modalEl.querySelector('[data-edit="storeName"]');
    const region = modalEl.querySelector('[data-edit="regionId"]');
    name.value = '';
    let parsed;
    try { parsed = new URL(url); } catch { return; }
    if (parsed.pathname !== '/ywgnpxpt.html') { hint.textContent = '此商品无需登记多多买菜门店。'; return; }
    const current = () => sequence === productStoreSequence && epoch === modalEpoch && area.isConnected && area.value.trim() === url;
    hint.textContent = '正在匹配门店；未登记的门店将读取平台名称…';
    try {
      const result = await api('/api/price/products/store-context', {method: 'POST', body: JSON.stringify({url})});
      if (!current()) return;
      if (result.sessionCleared) state.session = {present: false};
      if (result.status !== 'ok') { hint.textContent = result.message || '门店识别失败，请稍后重试。'; return; }
      name.value = result.storeName;
      if (result.storeExists && result.regionId) region.value = String(result.regionId);
      hint.textContent = result.storeExists ? '已匹配已有门店：' + result.storeName + '（' + result.region + '），门店资料不变。'
        : '已识别门店：' + result.storeName + '；保存商品时会自动加入所选地区。';
    } catch (error) { if (current()) hint.textContent = '门店识别失败：' + error.message; }
  }

  async function resolveLink() {
    const area = modalEl.querySelector('[data-edit="url"]');
    const hint = modalEl.querySelector('[data-role="resolve-hint"]');
    const url = area && area.value.trim();
    if (!url) { if (hint) hint.textContent = '先粘贴商品链接。'; return; }
    const epoch = modalEpoch;
    if (hint) hint.textContent = '解析中，请稍候（10–30 秒）…';
    try {
      const result = await api('/api/price/products/resolve', {method: 'POST', body: JSON.stringify({url})});
      if (epoch !== modalEpoch || !area.isConnected || area.value.trim() !== url) return;
      if (result.sessionCleared) {
        state.session = {present: false};
        closeModal();
        state.notice = '';
        state.error = false;
        render();
        showTransient(result.message || '账号信息已失效，已自动清除。请到「价格概览」先登录。', true, 15000);
        return;
      }
      const titleField = modalEl.querySelector('[data-edit="title"]');
      if (titleField && !titleField.value && result.suggestedTitle) titleField.value = result.suggestedTitle;
      const parsedStoreName = modalEl.querySelector('[data-edit="storeName"]');
      if (parsedStoreName && !parsedStoreName.value.trim() && result.storeName) parsedStoreName.value = result.storeName;
      const resolvedStoreId = result.storeId || result.store_id || '';
      let matchedNote = '';
      if (resolvedStoreId) {
        const knownStore = state.stores.find(store => String(store.storeId) === String(resolvedStoreId));
        if (knownStore) {
          const regionField = modalEl.querySelector('[data-edit="regionId"]');
          const storeField = modalEl.querySelector('[data-edit="storeName"]');
          if (regionField && knownStore.region) regionField.value = String(regionIdOf(knownStore.region) || '');
          if (storeField) storeField.value = knownStore.name;
          matchedNote = ' · 已匹配门店：' + knownStore.name + '（' + knownStore.region + '）';
        }
      }
      if (hint) hint.textContent = (result.status === 'price_read'
        ? '已解析：' + (result.suggestedTitle || '（无标题）') + ' · ' + yuan(result.price)
        : '解析结果：' + label(result.status) + (result.message ? ' · ' + result.message : '')) + matchedNote;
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
    if (['edit', 'refresh-one', 'detail'].includes(act) && !closeModal()) return;
    onAction(act, target.dataset.id, target);
  }
  function onModalChange(event) {
    const field = event.target;
    if (field.matches('[data-edit="url"]')) {
      ++productStoreSequence; clearTimeout(productStoreTimer);
      productStorePromise = null;
      modalEl.querySelector('[data-edit="storeName"]').value = '';
      productStoreTimer = setTimeout(() => { productStorePromise = resolveProductStore(); }, 350);
    }
    if (field.matches('[data-store-edit],[data-edit]')) modalEl.dataset.dirty = 'true';
    if (field.matches('[data-store-edit]')) captureStoreDraft();
    if (field.matches('[data-store-edit="sampleUrl"]')) {
      ++storeResolveSequence;
      if (state.storeDraft) state.storeDraft.recognized = null;
      modalEl.querySelector('[data-role="store-result"]').hidden = true;
      modalEl.querySelector('[data-role="store-resolve-hint"]').textContent = '链接已更改，请重新识别。';
      modalEl.querySelector('[data-price="store-resolve"]').disabled = false;
      modalEl.querySelector('[data-price="store-save"]').disabled = false;
      delete modalEl.dataset.resolving;
    }
  }

  async function confirmMove() {
    const select = modalEl.querySelector('[data-move="group"]');
    const groupId = select ? Number(select.value) : null;
    const ids = selectedVisibleIds();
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
    if (!state.list.items.some(item => Number(item.id) === Number(id))) return;
    if (checked) state.selection.add(id); else state.selection.delete(id);
    renderKeepScroll();
  }
  function togglePage(checked) {
    pruneSelection();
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
      if (target.dataset.price === 'search-select') {
        const goodsId = target.dataset.goods;
        const item = state.search.items.find(row => row.goodsId === goodsId);
        if (!item || item.exists) return;
        if (target.checked) state.search.selection.add(goodsId); else state.search.selection.delete(goodsId);
        render(); return;
      }
      if (target.dataset.price === 'search-select-all') {
        state.search.selection.clear();
        if (target.checked) for (const item of state.search.items) if (!item.exists) state.search.selection.add(item.goodsId);
        render(); return;
      }
      if (target.hasAttribute('data-search')) {
        const key = target.getAttribute('data-search');
        state.search[key] = target.value;
        if (key === 'region') { state.search.storeRowId = ''; state.search.storeQuery = ''; }
        if (key === 'storeQuery') {
          const match = searchStores().find(store => storeLabel(store) === target.value.trim());
          state.search.storeRowId = match ? String(match.id) : '';
        }
        render(); return;
      }
      if (target.hasAttribute('data-store-filter')) {
        const key = target.getAttribute('data-store-filter');
        state.storeFilters[key] = target.value;
        render(); return;
      }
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
      if (target.hasAttribute && target.hasAttribute('data-search')) {
        state.search[target.getAttribute('data-search')] = target.value;
      }
      if (target.hasAttribute && target.hasAttribute('data-store-filter')) {
        const key = target.getAttribute('data-store-filter');
        state.storeFilters[key] = target.value;
        clearTimeout(storeSearchTimer);
        storeSearchTimer = setTimeout(() => {
          render();
          const field = storesRoot && storesRoot.querySelector('[data-store-filter="' + key + '"]');
          if (field) { field.focus(); field.setSelectionRange(field.value.length, field.value.length); }
        }, 250);
      }
      if (target.hasAttribute && target.hasAttribute('data-region-filter')) {
        const key = target.getAttribute('data-region-filter');
        state.regionFilters[key] = target.value;
        clearTimeout(storeSearchTimer);
        storeSearchTimer = setTimeout(async () => {
          try { await loadRegions(state.regionFilters.q); render(); } catch { render(); }
          const field = regionsRoot && regionsRoot.querySelector('[data-region-filter="' + key + '"]');
          if (field) { field.focus(); field.setSelectionRange(field.value.length, field.value.length); }
        }, 250);
      }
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
  function bindSearchKeys(root) {
    root.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter') return;
      const key = event.target && event.target.getAttribute && event.target.getAttribute('data-search');
      if (key === 'keyword' || key === 'min' || key === 'max') { event.preventDefault(); runStoreSearch(); }
    });
  }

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
    caption.textContent = '价格中心';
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
    make('price-overview', '价格概览');
    make('price-products', '监控商品');
    make('price-search', '门店选品');
    make('price-regions', '地区管理');
    make('price-stores', '门店管理');
    make('price-records', '价格记录');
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
    scheduleRoot = document.createElement('section');
    scheduleRoot.id = 'price-schedule-root';
    scheduleRoot.hidden = true;
    searchRoot = document.createElement('section');
    searchRoot.id = 'price-search-root';
    searchRoot.hidden = true;
    storesRoot = document.createElement('section');
    storesRoot.id = 'price-stores-root';
    storesRoot.hidden = true;
    regionsRoot = document.createElement('section');
    regionsRoot.id = 'price-regions-root';
    regionsRoot.hidden = true;

    bind(overviewRoot);
    bind(productsRoot);
    bind(recordsRoot);
    bind(scheduleRoot);
    bind(searchRoot);
    bind(storesRoot);
    bind(regionsRoot);
    bindSearchKeys(searchRoot);

    window.RetailLinkWorkspace?.register('price-overview', {
      beforeLeave: () => !modalEl || modalEl.hidden || closeModal(),
      root: overviewRoot, title: '价格概览', nav: navButtons['price-overview'],
      open: () => { state.view = 'overview'; refreshAll(); },
      onActivate: () => { state.view = 'overview'; refreshAll(); },
    });
    window.RetailLinkWorkspace?.register('price-products', {
      beforeLeave: () => !modalEl || modalEl.hidden || closeModal(),
      root: productsRoot, title: '监控商品', nav: navButtons['price-products'],
      open: () => { state.view = 'products'; refreshAll(); },
      onActivate: () => { state.view = 'products'; refreshAll(); },
    });
    window.RetailLinkWorkspace?.register('price-search', {
      beforeLeave: () => !modalEl || modalEl.hidden || closeModal(),
      root: searchRoot, title: '门店选品', nav: navButtons['price-search'],
      open: () => { state.view = 'search'; refreshSearch(); },
      onActivate: () => { state.view = 'search'; refreshSearch(); },
    });
    window.RetailLinkWorkspace?.register('price-regions', {
      beforeLeave: () => !modalEl || modalEl.hidden || closeModal(),
      root: regionsRoot, title: '地区管理', nav: navButtons['price-regions'],
      open: () => { state.view = 'regions'; refreshRegions(); },
      onActivate: () => { state.view = 'regions'; refreshRegions(); },
    });
    window.RetailLinkWorkspace?.register('price-stores', {
      beforeLeave: () => !modalEl || modalEl.hidden || closeModal(),
      root: storesRoot, title: '门店管理', nav: navButtons['price-stores'],
      open: () => { state.view = 'stores'; refreshStores(); },
      onActivate: () => { state.view = 'stores'; refreshStores(); },
    });
    window.RetailLinkWorkspace?.register('price-records', {
      beforeLeave: () => !modalEl || modalEl.hidden || closeModal(),
      root: recordsRoot, title: '价格记录', nav: navButtons['price-records'],
      open: () => { state.view = 'records'; refreshAll(); },
      onActivate: () => { state.view = 'records'; refreshAll(); },
    });
    window.RetailLinkWorkspace?.register('price-schedule', {
      beforeLeave: () => !modalEl || modalEl.hidden || closeModal(),
      root: scheduleRoot, title: '定时任务', nav: navButtons['price-schedule'],
      open: () => { state.view = 'schedule'; refreshAll(); },
      onActivate: () => { state.view = 'schedule'; refreshAll(); },
    });

    render();
    if (scheduleTimer) clearInterval(scheduleTimer);
    scheduleTimer = setInterval(tickCountdowns, 1000);
    watchSession();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
