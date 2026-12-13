/* 今日行动：把现有问题转成行动入口，不改变任何业务计算。 */
(() => {
  'use strict';
  const cache = new Map();
  let loading = false;

  const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const result = () => window.RetailLinkAppState?.result || null;
  const pct = v => Math.round(Math.max(0, Math.min(1, v)) * 100);
  const money = v => (typeof v === 'number' && Number.isFinite(v)) ? '¥' + v.toLocaleString('zh-CN', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
  const percent = v => (typeof v === 'number' && Number.isFinite(v)) ? (v * 100).toFixed(2) + '%' : '—';

  async function loadAux(id) {
    if (cache.has(id) || loading) return cache.get(id) || null;
    loading = true;
    let price = {total: 0, normal: 0, abnormal: 0, stale: 0, login: 0};
    let profit = null;
    try {
      const response = await fetch('/api/price/products?size=100&page=1');
      const data = await response.json();
      const items = data.items || [];
      price = {
        total: data.total || 0,
        normal: items.filter(item => item.status === 'normal').length,
        abnormal: items.filter(item => !['normal', 'pending', 'sold_out'].includes(item.status)).length,
        stale: items.filter(item => item.freshness === 'stale').length,
        login: items.filter(item => item.status === 'login_required').length,
      };
    } catch {}
    try {
      const response = await fetch('/api/profit/runs');
      const data = await response.json();
      profit = (data.items || [])[0] || null;
    } catch {}
    const value = {price, profit};
    cache.set(id, value);
    loading = false;
    return value;
  }

  function metrics(r, aux) {
    const inventory = r.inventory || {};
    const summary = inventory.summary || {};
    const s = r.summary || {};
    const errors = (r.issues || []).filter(i => i.severity === 'error').length;
    const warnings = (r.issues || []).filter(i => i.severity === 'warning').length;
    const products = Math.max(1, (r.products || []).length);
    const dataScore = 1 - Math.min(1, (errors * 1.5 + warnings * 0.5) / (products * 2));
    const stockRisk = (summary.stockout || 0) + (summary.lowStock || 0);
    const stockScore = 1 - Math.min(1, stockRisk / products);
    const targetBase = (s.metCount || 0) + (s.belowTargetCount || 0);
    const targetScore = targetBase ? (s.metCount || 0) / targetBase : 0.5;
    const price = aux?.price || {total: 0, normal: 0, abnormal: 0, stale: 0, login: 0};
    const priceScore = price.total ? price.normal / price.total : 0.5;
    const latest = aux?.profit || null;
    const profitScore = latest?.summary?.lineCount ? 1 - (latest.summary.missingCost || 0) / latest.summary.lineCount : 0.5;
    const score = Math.round(100 * (0.3 * dataScore + 0.25 * targetScore + 0.25 * stockScore + 0.1 * priceScore + 0.1 * profitScore));
    return {score, dataScore, targetScore, stockScore, priceScore, profitScore, errors, warnings, stockRisk, price, latest,
      below: s.belowTargetCount || 0, unknown: s.unknownTargetCount || 0};
  }

  function scoreLabel(score) {
    return score >= 80 ? ['健康', 'good'] : score >= 60 ? ['需关注', 'warn'] : ['风险', 'bad'];
  }

  function actions(m) {
    const list = [];
    if (m.errors + m.warnings > 0) {
      list.push({key: 'issues', title: '数据问题 ' + (m.errors + m.warnings) + ' 项', desc: '先看校验与来源，避免带着问题做判断', tone: 'bad'});
    }
    if (m.below > 0) {
      list.push({key: 'unmet', title: '未达标 ' + m.below + ' 款', desc: '逐款缺口优先，而不是只看总额', tone: 'warn'});
    }
    if (m.stockRisk > 0) {
      list.push({key: 'stock', title: '库存风险 ' + m.stockRisk + ' 个', desc: '断货或低库存，查看补货排期', tone: 'bad'});
    }
    const priceRisk = (m.price.abnormal || 0) + (m.price.login || 0) + (m.price.stale || 0);
    if (priceRisk > 0) {
      list.push({key: 'price', title: '价格异常 ' + priceRisk + ' 个', desc: '需登录、限流或可能过期', tone: 'warn'});
    }
    const profitMissing = m.latest?.summary ? (m.latest.summary.missingCost || 0) + (m.latest.summary.missingAfterSales || 0) : 0;
    if (profitMissing > 0) {
      list.push({key: 'profit', title: '利润缺资料 ' + profitMissing + ' 项', desc: '缺口径会让利润不完整', tone: 'warn'});
    }
    return list.slice(0, 5);
  }

  function html(r, aux) {
    const m = metrics(r, aux);
    const [label, tone] = scoreLabel(m.score);
    const list = actions(m);
    return '<section class="today-actions card" id="today-actions"><div class="today-action-head"><div><span class="wb-kicker">TODAY / 今日行动</span><h2>先处理这几件事</h2>' +
      '<p>只引用现有指标和问题，不改变利润、库存和价格口径。</p></div>' +
      '<div class="today-score ' + tone + '"><div class="today-score-ring" style="--score:' + m.score + '"><span>' + m.score + '</span><small>' + label + '</small></div><div><strong>经营参考分</strong><small>数据完整 30% · 目标 25% · 库存 25% · 价格 10% · 利润 10%</small></div></div></div>' +
      '<div class="today-estimates">' +
      '<div><span>估算销售额</span><strong>' + money(m.latest?.summary?.salesAmount) + '</strong><small>数量 × 商家报价，仅参考</small></div>' +
      '<div><span>估算毛利率</span><strong>' + percent(m.latest?.summary?.margin) + '</strong><small>扣成本、售后和两项服务费后</small></div>' +
      '<div><span>估算利润</span><strong>' + money(m.latest?.summary?.profit) + '</strong><small>最近一次利润快照</small></div></div>' +
      '<div class="today-action-grid">' + (list.length ? list.map(item => '<button type="button" class="today-action-card ' + item.tone + '" data-today-action="' + item.key + '"><span>' + esc(item.title) + '</span><small>' + esc(item.desc) + '</small><b>去处理 →</b></button>').join('') : '<div class="today-empty">今天没有必须优先处理的事项。可继续查看趋势或导出经营简报。</div>') + '</div></section>';
  }

  function target() {
    const root = document.getElementById('app');
    return root && root.querySelector('.source-strip') ? root : null;
  }

  function render(aux) {
    if (window.RetailLinkWorkspace?.activeKey !== 'dashboard') return;
    const root = target();
    if (!root) return;
    const r = result();
    if (!r) return;
    let host = document.getElementById('today-actions');
    if (!host) {
      host = document.createElement('div');
      const strip = root.querySelector('.source-strip');
      if (strip) strip.insertAdjacentElement('afterend', host);
      else root.prepend(host);
    }
    host.innerHTML = html(r, aux);
  }

  function bind() {
    document.addEventListener('click', event => {
      const button = event.target.closest('[data-today-action]');
      if (!button) return;
      const key = button.dataset.todayAction;
      if (key === 'issues') {
        document.querySelector('[data-tab="issues"]')?.click();
        document.getElementById('active-panel')?.scrollIntoView({behavior: 'smooth', block: 'start'});
      } else if (key === 'unmet') {
        document.querySelector('[data-assessment-filter="unmet"]')?.click();
      } else if (key === 'stock') {
        window.RetailLinkWorkspace?.activate('inventory-overview');
      } else if (key === 'price') {
        window.RetailLinkWorkspace?.activate('price-overview');
      } else if (key === 'profit') {
        window.RetailLinkWorkspace?.activate('profit-overview');
      }
    });
    document.addEventListener('retail-workspace-change', () => {
      if (window.RetailLinkWorkspace?.activeKey === 'dashboard') {
        const r = result();
        if (r) render(cache.get(r.id) || null);
      }
    });
    document.addEventListener('retail-result-change', () => {
      const r = result();
      if (!r) return;
      const cached = cache.get(r.id);
      if (cached) render(cached);
      else {
        render(null);
        loadAux(r.id).then(aux => { if (result()?.id === r.id) render(aux); });
      }
    });
    const r = result();
    if (r) loadAux(r.id).then(aux => render(aux));
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
  else bind();
})();
