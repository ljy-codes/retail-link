/* 全局帮助与页面级问号帮助 */
(() => {
  'use strict';

  const COPYRIGHT = '零售通 © 2026 ljy-codes。保留全部权利，使用需另行书面授权。数据在本机处理，不上传云端。';

  const PAGES = {
    dashboard: {
      title: '生意看板',
      summary: '经营数据的总览仪表盘：计划、完成、库存、销量和待核对项。',
      sections: [
        ['主要区域', ['今日行动：只引用现有问题，跳到对应处理页；不自动改数据。', '经营参考分：数据完整30%、目标25%、库存25%、价格10%、利润10%，不参与业务计算。', '估算销售额/毛利率/利润：来自最近利润快照，标“估算”，不是平台GMV。', '销量趋势与单品目标分布来自当前保存的分析快照。']],
        ['按钮说明', ['导入数据：选择 Excel，确认工作表与字段后生成看盘。', '历史记录：查看、恢复或导出保存过的分析快照。', '分析配置：调整统计期间、目标口径、字段映射与主题。', '今日简报：导出本页摘要为 HTML（含来源、截止时间与口径，可直接打印为 PDF）。', '导出看盘表：按当前筛选导出 Excel/CSV。', '命令面板：⌘K（Windows 为 Ctrl+K）搜索页面、动作与当前快照商品；只跳转/打开，不直接执行有副作用的动作。']],
      ],
    },
    'inventory-overview': {
      title: '库存概览',
      summary: '汇总当前库存、在途、销量、周转和风险，不展示逐商品明细。',
      sections: [
        ['看什么', ['会断货、库存偏低、库存积压、在途超期、缺期初、资料不足的数量。', '指标卡可点击：直接进入库存明细并带入对应风险筛选。', '右上角「口径说明」（默认收起）：到达天数、平均库存口径、预警阈值。']],
        ['按钮说明', ['仓库 × 商品热力矩阵：按可售天数快速扫风险。', '查看库存明细：进入逐商品库存与周转表。', '查看补货排期：进入逐日余额与建议补货。', '导出排期表：生成库存汇总、明细、逐日排期、预警和口径说明。']],
      ],
    },
    'inventory-detail': {
      title: '库存明细',
      summary: '按商品和仓库查看现货、在途、日均销量、可售天数与周转。',
      sections: [
        ['列说明', ['现货/在途：统一换算为小单位；在途按预计到达。', '可售天数 = 现货 ÷ 日均销量；周转天数基于期初与期末平均库存。', '到达天数：每个品项可单独设置为 3/4/5 天或自定义。']],
        ['按钮说明', ['筛选：按仓库和风险过滤。', '导出排期表：导出当前口径的库存与排期。']],
      ],
    },
    'inventory-schedule': {
      title: '补货排期',
      summary: '按未来日期滚动显示预计库存余额和到货事件。',
      sections: [
        ['怎么看', ['余额 = 当日到货后的现货 − 当日销量。', '负数为预计缺口；空白表示缺销量或库存，不按 0 计算。', '预计到达日按“下单日 + N 天”计算，N 可在库存明细逐品设置。']],
        ['按钮说明', ['14/30/60 天切换排期长度。', '导出排期表包含逐日余额。']],
      ],
    },
    'profit-overview': {
      title: '利润概览',
      summary: '最近一次利润核算的汇总，只显示总额与缺资料数量。',
      sections: [
        ['口径', ['利润瀑布图：销售额 → 到岸成本 → 售后 → 基础服务费 → 类目服务费 → 利润。', '销售额 = 销售数量 × 商家报价；服务费按实收金额 0.6% + 2%。', '售后按“售后发生当期”；无日期标“期间未知”。']],
        ['按钮说明', ['去核算：进入利润核算。', '核算记录：查看历史核算快照。']],
      ],
    },
    'profit-calc': {
      title: '利润核算',
      summary: '选择期间和口径，逐商品计算销售额、成本、售后、服务费和利润。',
      sections: [
        ['输入', ['开始/结束日期：只统计该期间的商家货款。', '服务费基数：实收金额（默认）、销售额或销售数量。', '售后归期：已确认按“售后发生当期”；原销售日期不采用。']],
        ['按钮说明', ['导入原数据：打开经营核对导入商家货款与售后。', '开始计算：生成新的核算快照。', '导出利润核算表：汇总、明细、核对差异、口径说明。']],
      ],
    },
    'profit-history': {
      title: '核算记录',
      summary: '每次利润核算保存独立快照，不覆盖旧结果。',
      sections: [['按钮说明', ['查看：载入该次核算的汇总。', '去核算：新建一次核算。']]],
    },
    'price-overview': {
      title: '比价概览',
      summary: '只显示商品数、状态、地区和账号状态，不放价格明细。',
      sections: [
        ['看什么', ['全部商品、正常、补货中、需登录、可能过期、地区数。', '账号状态：已登录/未登录；已登录时“登录”按钮置灰。']],
        ['按钮说明', ['登录：未登录时打开专用浏览器扫码；只在登录卡出现。', '清除账号信息：只删本机浏览器会话，不动商品和价格历史。']],
      ],
    },
    'price-products': {
      title: '商品价格',
      summary: '只维护监控清单：链接、地区、门店、分组和启停。',
      sections: [
        ['说明', ['同一商品在不同地区请各建一条；地区从“地区设置”下拉选择，默认未知。', '地区配置默认徐州、南京、苏州、无锡、芜湖，可自行增删；漏填、失效或删除后显示未知。', '主站每轮最多 3 条、间隔约 12 秒；多多买菜不受主站冷却影响。']],
        ['按钮说明', ['新增商品：粘贴链接、填写地区和门店。', '编辑：修改链接、地区、门店、分组、标签和启停。', '暂停/恢复监控：只控制是否参与定时或批量更新。', '删除：软删除，历史保留。']],
      ],
    },
    'price-records': {
      title: '价格记录',
      summary: '只看价格结果：当前价、状态、时效、历史和导出。',
      sections: [
        ['按钮状态', ['已登录且可刷新：正常“更新价格”。', '已登录但主站冷却：琥珀色“冷却中”，点击提示冷却时间；多多买菜不受影响。', '未登录：紫色“登录后更新”，点击提示去比价概览登录。']],
        ['按钮说明', ['状态旁的圆形“?”：查看具体失败原因和上次成功时间。', '当前价下方迷你走势：最近几次成功价格，仅作参考，不代表真实成交。', '详情：查看历史价格和采集状态。', '导出 Excel：按当前筛选导出价格记录。']],
      ],
    },
    'price-matrix': {
      title: '同品多地区',
      summary: '把同一商品已登记地区横向对比，只统计已添加的商品和地区。',
      sections: [['怎么看', ['每格是该地区最新成功价；缺失显示“—”。', '价差 = 最高价 − 最低价；未登记地区不出现、不参与价差。', '可能过期会单独标注，不当作最新价。']]],
    },
    'price-schedule': {
      title: '定时任务',
      summary: '按平台分别设置自动刷新周期，倒计时按应用启动时间重新计算。',
      sections: [
        ['规则', ['拼多多主站：周期以小时为单位，最低为冷却时间的 2 倍（2 小时），默认 5 倍（5 小时）。', '多多买菜：默认 30 分钟，自定义以 5 分钟为单位。', '各平台可单独启用；重启应用后倒计时重新开始。']],
        ['按钮说明', ['启用：打开该平台定时刷新。', '保存设置：校验周期并重置倒计时。']],
      ],
    },

    import: {
      title: '数据导入 / 合并导入',
      summary: '选择一份或多份 Excel，逐表确认用途、字段、单位和业务日期，再生成看盘。',
      sections: [
        ['四步向导', ['① 选择文件：支持 .xlsx/.xlsm，每次最多 8 份。', '② 工作表与字段：库存、销量、报单、出库、在途、货损等分别指定角色。', '③ 预览核对：检查格式变化、重复、冲突和未使用工作表。', '④ 确认保存：核对无误后生成看盘；每步都可“上一步”返回。']],
        ['按钮说明', ['重新选择文件：保留当前看盘，重新挑选输入。', '预览导入范围：只预览，不保存。', '确认范围并生成看盘：生成新的分析快照。']],
      ],
    },
    daily: {
      title: '每日价格与销量',
      summary: '按日期、商品、店铺保存售价与销量，保留修订、删除和恢复。',
      sections: [
        ['功能', ['日记录：查看和筛选历史记录。', '导入价格表：支持长表和双层日期横表，先预览再保存。', '商品关联：把来源商品ID、规格、仓库对应到标准商品。', '手动记录：补录单日售价或销量。']],
        ['按钮说明', ['导出：按当前筛选导出 Excel/CSV，包含全部匹配记录。', '删除/恢复：删除只移动记录，原 Excel 不改写。']],
      ],
    },
    operations: {
      title: '经营核对',
      summary: '核对商家货款、售后、发货、净销量和货损，并可选受控源写回。',
      sections: [
        ['页面', ['来源记录：查看已导入的汇总和事件。', '导入与差异：选择工作簿、字段和覆盖说明，预览后保存。', '净销量双视角：原销售归属与售后发生分别计算，不相加。', '货损双轨：登记货损与公式盘差分别展示。', '受控源写回：默认关闭，每次预览并确认，备份可恢复。']],
        ['边界', ['缺事件ID、单位、关联或完整覆盖依据时，只显示已观察值。', '盘差不能直接认定为货损；原件默认只读。']],
      ],
    },
  };

  const GLOBAL = {
    title: '零售通帮助',
    summary: '本地电商经营工具：Excel 导入、库存、利润、比价和数据管理。',
    sections: [
      ['一级菜单', ['生意看板：经营仪表盘。', '库存：概览、明细、补货排期。', '利润：概览、核算、核算记录。', '比价：概览、商品价格、价格记录、同品多地区、定时任务。', '数据：导入与记录、日常业务、设置。']],
      ['数据与隐私', ['业务数据在本机处理；原始 Excel 只读。', '比价需要本机扫码登录，会话只保存在本机专用浏览器，可随时清除。', '不保存账号密码，不上传 Cookie，不接平台后台接口。']],
      ['版权', [COPYRIGHT]],
    ],
  };

  let overlay = null;
  let overlayDoc = null;

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }

  function renderHelp(content) {
    const sections = (content.sections || []).map(([heading, items]) =>
      '<section><h3>' + esc(heading) + '</h3><ul>' + items.map(item => '<li>' + esc(item) + '</li>').join('') + '</ul></section>').join('');
    return '<div class="help-mask" data-help-close="1"><aside class="help-panel" role="dialog" aria-modal="true" aria-label="帮助">' +
      '<header><div><span>HELP</span><h2>' + esc(content.title) + '</h2><p>' + esc(content.summary) + '</p></div>' +
      '<button class="help-close" data-help-close="1" aria-label="关闭帮助">×</button></header>' +
      '<div class="help-body">' + sections + '<p class="help-copyright">' + esc(COPYRIGHT) + '</p></div></aside></div>';
  }

  function openHelp(content) {
    closeHelp();
    overlayDoc = window.RetailLinkWorkspace?.activeDocument || document;
    overlay = overlayDoc.createElement('div');
    overlay.id = 'help-root';
    overlay.innerHTML = renderHelp(content);
    overlay.addEventListener('click', event => {
      if (event.target.closest('[data-help-close]')) closeHelp();
    });
    overlayDoc.body.append(overlay);
  }

  function closeHelp() {
    if (overlay && overlay.parentNode) overlay.remove();
    overlay = null;
    overlayDoc = null;
  }

  function pageKey() {
    return window.RetailLinkWorkspace?.activeKey || 'dashboard';
  }

  function attachPageButton() {
    const doc = window.RetailLinkWorkspace?.activeDocument || document;
    for (const old of doc.querySelectorAll('.page-help-button')) old.remove();
    const key = pageKey();
    const root = doc.querySelector('[data-workspace-page="' + key + '"]');
    if (!root) return;
    const header = root.querySelector('.page-heading, .inv-head, .profit-head, .price-head, .ds-header, .dr-header, .op-header');
    if (!header) return;
    const button = doc.createElement('button');
    button.type = 'button';
    button.className = 'page-help-button';
    button.setAttribute('aria-label', '页面帮助');
    button.title = '查看本页说明';
    button.textContent = '?';
    button.addEventListener('click', event => {
      event.stopPropagation();
      openHelp(PAGES[key] || GLOBAL);
    });
    header.append(button);
  }

  function addGlobalButton() {
    const tools = document.querySelector('.topbar-right');
    if (!tools) return;
    const existing = tools.querySelector('[data-help-trigger]');
    if (existing) {
      if (!existing.dataset.helpBound) {
        existing.dataset.helpBound = '1';
        existing.addEventListener('click', () => openHelp(GLOBAL));
      }
      return;
    }
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn btn-small help-trigger';
    button.setAttribute('data-help-trigger', '1');
    button.innerHTML = '<svg class="icon"><use href="#i-info"/></svg>帮助';
    button.addEventListener('click', () => openHelp(GLOBAL));
    tools.prepend(button);
  }

  window.RetailLinkHelp = Object.freeze({
    openGlobal: () => openHelp(GLOBAL),
    openPage: () => openHelp(PAGES[pageKey()] || GLOBAL),
  });

  function start() {
    addGlobalButton();
    attachPageButton();
    setTimeout(attachPageButton, 300);
    setTimeout(attachPageButton, 1000);
    document.addEventListener('retail-workspace-change', () => setTimeout(attachPageButton, 0));
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && overlay) closeHelp();
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
