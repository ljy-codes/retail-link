/* Shared dataset.js regression: actual browser DOM/input/change/blur/click
 * events. Explicit synthetic network stubs isolate the frontend event contract;
 * this is not business backend, native Windows, or full GUI acceptance.
 *
 * node tests/check_dataset_preview_events.cjs --stage REAL_SYNTHETIC_STAGE.json
 *   [--output NEW_DIRECTORY] [--browser-executable CHROME_EXECUTABLE]
 * Set DATASET_EVENTS_PLAYWRIGHT to an installed Playwright module if necessary.
 */
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const crypto=require('node:crypto');
const assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..');
const arg=name=>{const index=process.argv.indexOf(name);return index>=0?process.argv[index+1]:undefined;};
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
function read(filename){assert.ok(fs.statSync(filename).size<=314572800,'Oversized file; metadata only');return fs.readFileSync(filename);}
const stagePath=arg('--stage');
if(!stagePath)throw Error('Required --stage: real DataSetService.stage output for synthetic workbooks');
const stageBytes=read(path.resolve(stagePath));
const stageFixture=JSON.parse(stageBytes.toString('utf8').replace(/^\uFEFF/,''));
assert.ok(stageFixture.sessionId&&stageFixture.files?.length&&stageFixture.sheets?.length&&stageFixture.mappingSchema?.length,'A real stage result is required');
const script=path.join(root,'web/dataset.js');
const scriptBytes=read(script);
const requestedOutput=arg('--output');
let output;
if(requestedOutput){output=path.resolve(requestedOutput);assert.equal(fs.existsSync(output),false,'Keep existing regression evidence');fs.mkdirSync(output,{recursive:true});}
else output=fs.mkdtempSync(path.join(os.tmpdir(),'dataset-preview-events-'));
let playwright;
for(const candidate of [process.env.DATASET_EVENTS_PLAYWRIGHT,'playwright',path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')].filter(Boolean)){
  try{playwright=require(candidate);break;}catch{}
}
if(!playwright)throw Error('Playwright missing; set DATASET_EVENTS_PLAYWRIGHT');
const report={schemaVersion:1,status:'running',scope:'actual repository dataset.js DOM event regression; synthetic fetch boundaries',
  platform:process.platform,nativeWindowsAcceptance:false,realBusinessBackend:false,
  sourcePath:script,sourceSha256:hash(scriptBytes),stagePath:path.resolve(stagePath),stageSha256:hash(stageBytes),
  networkStubs:['/api/health','/api/open','/api/import/stage','/api/import/preview','/api/import/confirm'],checks:[]};
const save=()=>fs.writeFileSync(path.join(output,'dataset-preview-events.json'),JSON.stringify(report,null,2)+'\n');
let browser;
async function setup(){
  const page=await browser.newPage({viewport:{width:1000,height:800}});
  const errors=[];page.on('pageerror',error=>errors.push(String(error)));
  await page.setContent('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"></head><body><aside class="sidebar"><nav></nav></aside></body></html>');
  await page.evaluate(stage=>{
    window.__datasetEventCalls=[];window.__datasetAccepted=[];window.__datasetEvents=[];
    for(const type of ['input','change','blur','click'])document.addEventListener(type,event=>{
      if(event.target.id==='ds-template-name'||event.target.id==='ds-asof'||event.target.dataset?.ds==='confirm')
        window.__datasetEvents.push({type,id:event.target.id,action:event.target.dataset?.ds,trusted:event.isTrusted});
    },true);
    let opened=0;
    window.fetch=async(url,options={})=>{
      const route=String(url),body=options.body?JSON.parse(options.body):null;
      window.__datasetEventCalls.push({route,body});let result;
      if(route==='/api/health')result={defaultDirectory:'C:\\SyntheticEventFixture'};
      else if(route==='/api/open')result={workbookId:'synthetic-'+opened++};
      else if(route==='/api/import/stage')result=structuredClone(stage);
      else if(route==='/api/import/preview')result={token:'synthetic-preview-token',canContinue:true,issues:[],selectedCount:stage.sheets.length,excludedCount:0};
      else if(route==='/api/import/confirm')result={inspection:{workbookId:'synthetic-combination',filename:'synthetic-only.xlsx'}};
      else throw Error('Unexpected network boundary in event test: '+route);
      return new Response(JSON.stringify(result),{status:200,headers:{'Content-Type':'application/json'}});
    };
    window.RetailLinkImport={acceptInspection:async inspection=>window.__datasetAccepted.push(inspection)};
  },stageFixture);
  await page.addScriptTag({path:script});
  // Establish state through the real module's public entry, then exercise real
  // browser inputs/events. This setup is not counted as a user import workflow.
  await page.evaluate(async count=>window.RetailLinkDataset.openPaths(Array.from({length:count},(_,i)=>'C:\\SyntheticEventFixture\\fixture-'+i+'.xlsx')),stageFixture.files.length);
  await page.locator('[data-ds="preview"]').click();
  await page.waitForFunction(()=>Boolean(document.querySelector('#ds-template-name'))&&document.querySelector('#dataset-root').getAttribute('aria-busy')==='false');
  return {page,errors};
}
async function state(page){return page.evaluate(()=>({
  templateName:document.querySelector('#ds-template-name')?.value,
  previewInvalidated:Boolean(document.querySelector('#ds-scope-preview .ds-preview-placeholder')),
  confirmPresent:Boolean(document.querySelector('[data-ds="confirm"]')),
  confirmDisabled:document.querySelector('[data-ds="confirm"]')?.disabled,
  confirmCalls:window.__datasetEventCalls.filter(call=>call.route==='/api/import/confirm'),events:window.__datasetEvents,
}));}
(async()=>{try{
  const options={headless:true};
  const explicit=arg('--browser-executable');
  if(explicit)options.executablePath=explicit;
  else if(process.platform==='darwin'&&fs.existsSync('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'))options.executablePath='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
  browser=await playwright.chromium.launch(options);report.browserVersion=browser.version();
  {
    const {page,errors}=await setup();const row={name:'optional name blur preserves preview and confirm captures name',before:await state(page)};
    assert.equal(row.before.previewInvalidated,false);assert.equal(row.before.confirmPresent,true);
    await page.locator('#ds-template-name').fill('虚构格式事件回归');await page.locator('#ds-template-name').press('Tab');
    row.afterBlur=await state(page);
    assert.equal(row.afterBlur.previewInvalidated,false);assert.equal(row.afterBlur.confirmPresent,true);assert.equal(row.afterBlur.confirmDisabled,false);
    assert.ok(row.afterBlur.events.some(e=>e.id==='ds-template-name'&&e.type==='change'));
    assert.ok(row.afterBlur.events.some(e=>e.id==='ds-template-name'&&e.type==='blur'));
    await page.locator('[data-ds="confirm"]').click();await page.waitForFunction(()=>window.__datasetAccepted.length===1);
    row.afterConfirm=await state(page);assert.equal(row.afterConfirm.confirmCalls.length,1);
    assert.equal(row.afterConfirm.confirmCalls[0].body.templateName,'虚构格式事件回归');assert.equal(row.afterConfirm.confirmCalls[0].body.confirmed,true);
    assert.deepEqual(errors,[]);row.pageErrors=errors;row.status='passed';report.checks.push(row);save();await page.close();
  }
  {
    const {page,errors}=await setup();const row={name:'actual asOf edit still invalidates preview',before:await state(page)};
    await page.locator('#ds-asof').fill('2026-11-21');await page.locator('#ds-asof').press('Tab');row.afterChange=await state(page);
    assert.equal(row.afterChange.previewInvalidated,true);assert.equal(row.afterChange.confirmPresent,false);assert.equal(row.afterChange.confirmCalls.length,0);
    assert.ok(row.afterChange.events.some(e=>e.id==='ds-asof'&&e.type==='input'));assert.deepEqual(errors,[]);
    row.pageErrors=errors;row.status='passed';report.checks.push(row);save();await page.close();
  }
  assert.equal(hash(read(script)),report.sourceSha256,'Source must remain unchanged during event checks');
  report.status='passed_actual_repository_js_events_synthetic_network';
}catch(error){report.status='failed';report.error=error.stack;process.exitCode=1;}finally{save();if(browser)await browser.close();console.log(JSON.stringify({status:report.status,checks:report.checks.length,evidence:path.join(output,'dataset-preview-events.json')}));}})();
