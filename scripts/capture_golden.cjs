/* Capture the real shared UI against an isolated real Python backend. */
'use strict';
const fs = require('node:fs'), fsp = fs.promises, path = require('node:path');
const os = require('node:os'), crypto = require('node:crypto');
const {spawn, spawnSync} = require('node:child_process');
const ROOT = path.resolve(__dirname, '..');
const arg = name => {const i=process.argv.indexOf(name);return i<0?null:process.argv[i+1];};
const OUT = path.resolve(arg('--out') || path.join(ROOT,'docs/设计/golden/macos-shared-web'));
const python = arg('--python') || process.env.GOLDEN_PYTHON || 'python3';
let playwright;
for (const candidate of [process.env.GOLDEN_PLAYWRIGHT, 'playwright', path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')].filter(Boolean)) {
  try {playwright=require(candidate);break;} catch {}
}
if (!playwright) throw new Error('Install playwright or set GOLDEN_PLAYWRIGHT to its module directory.');
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
const fixture = JSON.parse(fs.readFileSync(path.join(ROOT,'docs/设计/golden/fixture/input.json'),'utf8'));
const runtimeParent = fs.mkdtempSync(path.join(os.tmpdir(),'retail-golden-'));
const runtime = path.join(runtimeParent,'runtime');
const seeded = spawnSync(python,['-B','scripts/seed_golden_fixture.py',runtime],{cwd:ROOT,encoding:'utf8'});
if(seeded.status!==0)throw new Error(seeded.stderr || seeded.stdout);
const meta=JSON.parse(seeded.stdout.trim());
const host=spawn(python,['-B','scripts/seed_golden_fixture.py','--serve',runtime],{cwd:ROOT,stdio:['pipe','pipe','pipe']});
let hostLog='';host.stdout.on('data',chunk=>hostLog+=chunk);host.stderr.on('data',chunk=>hostLog+=chunk);
let browser;
const failures=[], artifacts=[], viewportChecks=[];
async function sourceHash() {
  const files=[];
  async function visit(dir){for(const entry of await fsp.readdir(dir,{withFileTypes:true})){const p=path.join(dir,entry.name);if(entry.isDirectory())await visit(p);else if(/\.(?:js|css|html|svg)$/.test(p))files.push(p);}}
  await visit(path.join(ROOT,'web'));
  return hash(files.map(p=>({file:p,relative:path.relative(ROOT,p).split(path.sep).join('/')})).sort((a,b)=>a.relative.localeCompare(b.relative,'en')).map(p=>p.relative+'\0'+hash(fs.readFileSync(p.file))).join('\n'));
}
async function capture(page,name,theme,expected,options={}) {
  if(expected)await page.getByText(expected,{exact:false}).first().waitFor({state:'visible',timeout:12000});
  if(await page.locator('.toast.error,.price-toast.error').filter({visible:true}).count())throw new Error('Error notification present; capture aborted.');
  await page.waitForFunction(()=>!document.querySelector('#toast-root')?.children.length&&!document.querySelector('#price-toast-root')?.children.length,{},{timeout:10000});
  await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo({top:0,behavior:'instant'});});
  if(options.scrollTo){if(options.center)await page.locator(options.scrollTo).evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));else await page.locator(options.scrollTo).scrollIntoViewIfNeeded();}
  await delay(250);
  let requiredInViewport=null;
  if(options.requiredInViewport){const box=await page.locator(options.requiredInViewport).boundingBox(),view=page.viewportSize();if(!box||box.x<0||box.y<60||box.x+box.width>view.width||box.y+box.height>view.height)throw new Error('Core capture content is clipped: '+JSON.stringify({page:name,theme,selector:options.requiredInViewport,box,view}));requiredInViewport={selector:options.requiredInViewport,box,passed:true};viewportChecks.push({page:name,theme,...requiredInViewport});}
  const base=path.join(OUT,`${name}-${theme}`);
  const snapshot=await page.evaluate(({name,theme})=>{
    const sel=e=>{if(e.id)return '#'+CSS.escape(e.id);const parts=[];for(let p=e;p&&p!==document.body;p=p.parentElement){const index=[...p.parentElement.children].indexOf(p)+1;parts.unshift(p.tagName.toLowerCase()+':nth-child('+index+')');}return 'body>'+parts.join('>');};
    const visible=e=>{const s=getComputedStyle(e),b=e.getBoundingClientRect();return s.visibility!=='hidden'&&s.display!=='none'&&b.width>0&&b.height>0&&b.x<innerWidth&&b.y<innerHeight&&b.right>0&&b.bottom>0;};
    const elements=[...document.querySelectorAll('button,input,select,summary,h1,h2,h3,th,.ck-card,.inv-kpi,.profit-kpi,.card')].filter(visible).map(e=>{const b=e.getBoundingClientRect(),s=getComputedStyle(e);return {selector:sel(e),tag:e.tagName.toLowerCase(),text:(e.innerText||e.getAttribute('aria-label')||'').replace(/\s+/g,' ').trim(),role:e.getAttribute('role'),disabled:!!e.disabled,checked:typeof e.checked==='boolean'?e.checked:null,value:e.matches('input,select')?e.value:null,box:Object.fromEntries(['x','y','width','height'].map(k=>[k,Math.round(b[k]*100)/100])),style:Object.fromEntries(['color','backgroundColor','fontSize','fontFamily','fontWeight','lineHeight'].map(k=>[k,s[k]]))};});
    const textRects=[];const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);while(walker.nextNode()){const n=walker.currentNode;if(!n.textContent.trim()||!visible(n.parentElement))continue;const range=document.createRange();range.selectNodeContents(n);for(const r of range.getClientRects()){if(r.right<=0||r.bottom<=0||r.x>=innerWidth||r.y>=innerHeight)continue;textRects.push({x:Math.max(0,r.x),y:Math.max(0,r.y),width:Math.min(innerWidth,r.right)-Math.max(0,r.x),height:Math.min(innerHeight,r.bottom)-Math.max(0,r.y)});}}
    return {page:name,theme,textRects,viewport:{width:innerWidth,height:innerHeight,deviceScaleFactor:devicePixelRatio},route:window.RetailLinkWorkspace?.activeKey,text:document.body.innerText,elements};
  },{name,theme});
  snapshot.requiredInViewport=requiredInViewport;
  // No screenshot masks: error notifications abort; successful notifications must expire first.
  await page.screenshot({path:base+'.png',animations:'disabled',caret:'hide'});
  await fsp.writeFile(base+'.dom.json',JSON.stringify(snapshot,null,2)+'\n');
  await fsp.writeFile(base+'.txt',snapshot.text+'\n');
  for(const ext of ['png','dom.json','txt']){const filename=path.basename(base+'.'+ext),bytes=fs.readFileSync(base+'.'+ext);artifacts.push({file:filename,bytes:bytes.length,sha256:hash(bytes),page:name,theme});}
  console.log(`captured ${name}-${theme}`);
}
(async()=>{
  await fsp.mkdir(OUT,{recursive:true});
  let ready;
  for(let n=0;n<100;n++){if(host.exitCode!==null)throw new Error(hostLog);if(fs.existsSync(path.join(runtime,'ready.json'))){ready=JSON.parse(fs.readFileSync(path.join(runtime,'ready.json')));break;}await delay(100);}
  if(!ready)throw new Error('Backend ready timeout: '+hostLog);
  browser=await playwright.chromium.launch({headless:true,...(arg('--executable')?{executablePath:arg('--executable')}:{})});
  for(const theme of ['light','dark']){
    const context=await browser.newContext({viewport:{width:1440,height:900},deviceScaleFactor:1,locale:'zh-CN',timezoneId:'Asia/Shanghai',colorScheme:theme,reducedMotion:'reduce'});
    await context.addInitScript(({clock,theme})=>{
      const RealDate=Date,epoch=RealDate.parse(clock);class FixedDate extends RealDate {constructor(...args){super(...(args.length?args:[epoch]));}static now(){return epoch;}}globalThis.Date=FixedDate;
      localStorage.setItem('operator-console-appearance-v1',JSON.stringify({mode:theme,palette:'focus',fontSize:'standard',glass:false}));
    },{clock:fixture.clock,theme});
    const page=await context.newPage();
    page.on('pageerror',error=>failures.push({theme,type:'pageerror',message:error.message}));
    page.on('response',response=>{if(response.status()>=400)failures.push({theme,type:'response',path:new URL(response.url()).pathname,status:response.status()});});
    await context.route('**/*',route=>{const u=new URL(route.request().url());return u.origin===ready.url?route.continue():route.abort('blockedbyclient');});
    await page.goto(ready.url,{waitUntil:'networkidle'});
    await page.waitForFunction(()=>window.RetailLinkAppState?.result?.id==='202612020001');
    await page.waitForFunction(()=>!!document.querySelector('.ck-head'));
    await page.waitForFunction(()=>document.querySelectorAll('[data-global-snapshot] option').length>0 && document.querySelectorAll('[data-global-warehouse] option').length>0);
    await delay(4200);
    await capture(page,'dashboard',theme,'今日经营驾驶舱');
    await page.evaluate(()=>window.RetailLinkWorkspace.activate('inventory-overview'));await capture(page,'inventory',theme,'库存概览');
    await page.evaluate(()=>window.RetailLinkWorkspace.activate('profit-overview'));await capture(page,'profit',theme,'利润形成');
    await page.evaluate(()=>window.RetailLinkWorkspace.activate('price-records'));await capture(page,'prices',theme,'价格记录');
    await page.evaluate(()=>window.RetailLinkWorkspace.activate('history'));await capture(page,'history',theme,'分析历史');
    await page.evaluate(()=>window.RetailLinkWorkspace.activate('config'));await capture(page,'settings',theme,'指标与口径');
    await page.evaluate(()=>window.RetailLinkDataset.open());await page.locator('#ds-directory').fill('');await capture(page,'import-1',theme,'选择一份或多份 Excel');
    await page.evaluate(p=>window.RetailLinkDataset.openPaths([p]),meta.workbook);
    await page.locator('#ds-period').fill(fixture.period);await page.locator('#ds-asof').fill(fixture.asOf);
    const maps=[{product:'A',name:'B',plan:'C'},{product:'A',name:'B',pack:'C',basePrice:'D',basePriceLarge:'E'},{product:'A',name:'B',warehouse:'C',pack:'D',stockSmall:'E',basePrice:'F',date:'G'},{product:'A',warehouse:'B',date:'C',quantity:'D',basePrice:'E',supplyPrice:'F'},{product:'A',warehouse:'B',date:'C',quantity:'D',basePrice:'E',supplyPrice:'F'},{product:'A',warehouse:'B',date:'C',quantity:'D',basePrice:'E',supplyPrice:'F'}];
    for(let i=0;i<maps.length;i++){
      const detail=page.locator('.ds-source').nth(i);if(!await detail.evaluate(el=>el.open))await detail.locator('summary').click();
      const columns=detail.locator('[data-ds-column]');for(let j=0;j<await columns.count();j++){const el=columns.nth(j),key=await el.getAttribute('data-ds-column');await el.selectOption(maps[i][key]||'');}
      await detail.locator('[data-ds-unit]').selectOption(i===5?'large':'small');
      if(i!==0)await detail.locator('summary').click();
    }
    await capture(page,'import-2',theme,'工作表与字段');
    await page.locator('.ds-source[open] > summary').click();
    await page.locator('[data-ds="preview"]').click();
    await page.locator('#ds-scope-preview').waitFor();
    await page.waitForFunction(()=>document.querySelector('#dataset-root')?.getAttribute('aria-busy')==='false');
    const confirm=page.locator('[data-ds="confirm"]');
    if(await confirm.isDisabled())throw new Error('Synthetic import is blocked: '+await page.locator('#ds-scope-preview').innerText());
    await capture(page,'import-3',theme,'本次导入预览',{scrollTo:'#ds-scope-preview'});
    let release,held;
    const gate=new Promise(resolve=>release=resolve);
    await page.route('**/api/import/confirm',async route=>{held=true;await gate;await route.continue();});
    await confirm.click();
    for(let n=0;n<50&&!held;n++)await delay(20);
    await page.waitForFunction(()=>document.querySelector('.ds-steps .active')?.innerText.includes('4'));
    await capture(page,'import-4',theme,'正在按确认范围生成看盘',{scrollTo:'#ds-busy > div',center:true,requiredInViewport:'#ds-busy > div'});
    release();await page.waitForFunction(()=>document.querySelector('#dataset-root')?.getAttribute('aria-busy')==='false');
    await page.waitForTimeout(300);
    await context.close();
    // Confirm creates another snapshot. Keep the next theme tied to the original fixed snapshot.
    for(const filename of fs.readdirSync(path.join(runtime,'data/history')))if(filename!=='202612020001.json')fs.unlinkSync(path.join(runtime,'data/history',filename));
  }
  const manifest={schemaVersion:1,sourceCommit:spawnSync('git',['rev-parse','HEAD'],{cwd:ROOT,encoding:'utf8'}).stdout.trim(),captureScriptSha256:hash(fs.readFileSync(__filename)),seedScriptSha256:hash(fs.readFileSync(path.join(ROOT,'scripts/seed_golden_fixture.py'))),title:'macOS Chromium shared-web visual baseline',nativeMacApp:false,platform:os.platform(),architecture:os.arch(),engine:'Chromium',browserVersion:browser.version(),viewport:{width:1440,height:900,deviceScaleFactor:1},locale:'zh-CN',timezone:'Asia/Shanghai',clock:fixture.clock,fixtureId:fixture.fixtureId,fixtureSha256:meta.inputSha256,sourceWebSha256:await sourceHash(),backend:'unmodified real server.py/backend; isolated fictional stores; test-only price-browser path override',network:'loopback only; no external requests permitted',notifications:'No masks; visible error notification aborts; other transient notifications must expire before capture',scope:'10 representative page states × light/dark; does not certify full state matrix or native Windows runtime',viewportChecks,failures,artifacts};
  await fsp.writeFile(path.join(OUT,'manifest.json'),JSON.stringify(manifest,null,2)+'\n');
  if(failures.length)throw new Error('Capture errors: '+JSON.stringify(failures));
})().catch(error=>{console.error(error.stack||error);process.exitCode=1;}).finally(async()=>{
  if(browser)await browser.close();host.stdin.end();await delay(300);if(host.exitCode===null)host.kill('SIGTERM');
  // All generated runtime files belong to this task-created temporary directory.
  fs.rmSync(runtimeParent,{recursive:true,force:true});
});
