/* Real load/render/action code: invisible or removed rows must never be submitted. */
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
let source = fs.readFileSync(require('node:path').join(__dirname, '../web/price.js'), 'utf8');
const start = source.lastIndexOf("  if (document.readyState === 'loading')");
assert(start > 0);
source = source.slice(0, start) + '\n globalThis.testPrice = {state,loadList,recordsView,onAction,toggleSelect};\n})();';
let items = [], submissions = [];
const context = vm.createContext({
  document: {}, window: {}, URLSearchParams, Set, Map, Date, console,
  setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  fetch: async (url, options = {}) => {
    if (url === '/api/price/jobs') {
      submissions.push(JSON.parse(options.body));
      return {ok:true,json:async()=>({id:'abc',total:submissions.at(-1).ids.length,state:'running'})};
    }
    return {ok:true,json:async()=>({items,total:items.length,groups:[],regions:['南京']})};
  },
});
vm.runInContext(source, context);
const t = context.testPrice;
const product = id => ({id,title:'测试商品'+id,platform:'mall',region:'南京',store_name:'门店',
  tags_list:[],status:'normal',price:1,final_price:1,enabled:1,spark:[]});
(async () => {
  t.state.session = {present:true};
  items = [1,2,3,4,5].map(product);
  await t.loadList();
  items.forEach(item => t.state.selection.add(item.id));
  items = [1,3,4].map(product);
  await t.loadList();
  assert.equal(t.state.selection.size,3);
  assert.match(t.recordsView(),/已选 3 个/);
  await t.onAction('refresh-selected',null,{});
  assert.deepEqual(submissions.at(-1).ids,[1,3,4]);
  items = [product(3)];
  await t.loadList();
  assert.match(t.recordsView(),/已选 1 个/);
  await t.onAction('precise-selected',null,{});
  assert.deepEqual(submissions.at(-1).ids,[3]);
  t.toggleSelect(999,true);
  assert.equal(t.state.selection.size,1);
  items = [product(8)];
  await t.loadList();
  assert.equal(t.state.selection.size,0);
  assert(!t.recordsView().includes('已选 1 个'));
  console.log('PASS: filter/delete/page changes reconcile counts and submitted IDs');
})().catch(error => {console.error(error);process.exitCode=1;});
