/* Capture the real Windows WebView2 app at a physically sized 1440x900 CSS viewport.
   Requires capture_windows_golden_watcher.ps1, an existing isolated app PID,
   a fresh session token, and real 100% display/text scaling.
   Neither script changes DPI or launches an app.
   Uses the same fixture, UI interaction sequence, DOM snapshot and fixed clock as capture_golden.cjs. */
'use strict';
const fs = require('node:fs'), fsp = fs.promises, path = require('node:path');
const os = require('node:os'), crypto = require('node:crypto');
const {spawn, spawnSync} = require('node:child_process');
const ROOT = path.resolve(__dirname, '../../..');
const arg = name => {const i=process.argv.indexOf(name);return i<0?null:process.argv[i+1];};
const pilotTwoPages=process.argv.includes('--pilot-two-pages');
const captureScope=pilotTwoPages?'experiment-not-formal-golden':'formal-golden-candidate';
const runId=crypto.randomUUID(),startedAt=new Date().toISOString();
const OUT = path.resolve(arg('--out') || path.join(ROOT,'../../..','概览/证据/Windows续验-'+startedAt.slice(0,10).replaceAll('-',''),'visual','windows-native-'+runId));
const protectedRoot=path.join(ROOT,'docs/设计/golden');
function canonical(p){const tail=[];while(!fs.existsSync(p)){tail.unshift(path.basename(p));const parent=path.dirname(p);if(parent===p)throw Error('No existing output ancestor');p=parent;}return path.resolve(fs.realpathSync(p),...tail);}
const actualOutput=canonical(OUT),actualProtected=canonical(protectedRoot);
if(actualOutput===actualProtected||actualOutput.startsWith(actualProtected+path.sep))throw Error('Golden reference directories are immutable; choose a new evidence directory.');
if(fs.existsSync(OUT)&&fs.readdirSync(OUT).length)throw Error('Output directory is not empty; refusing overwrite: '+OUT);
const deadlineSeconds=Number(arg('--deadline-seconds') || 240);
if(!Number.isFinite(deadlineSeconds)||deadlineSeconds<1||deadlineSeconds>600)throw Error('Deadline must be between 1 and 600 seconds.');
const deadlineAt=Date.now()+deadlineSeconds*1000;
const remaining=()=>{const n=deadlineAt-Date.now();if(n<=0)throw Error('Capture total deadline exceeded; no retry.');return n;};
const python = arg('--python') || process.env.GOLDEN_PYTHON || 'python3';
let playwright;
for (const candidate of [process.env.GOLDEN_PLAYWRIGHT, 'playwright', path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright')].filter(Boolean)) {
  try {playwright=require(candidate);break;} catch {}
}
if (!playwright) throw new Error('Install playwright or set GOLDEN_PLAYWRIGHT to its module directory.');
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
const delay = ms => new Promise(resolve=>setTimeout(resolve,ms));
const fixture = JSON.parse(fs.readFileSync(path.join(ROOT,'docs/设计/golden/fixture/input.json'),'utf8'));
const policyPath=arg('--policy'),policyBytes=policyPath?fs.readFileSync(policyPath):null,capturePolicy=policyBytes?JSON.parse(policyBytes):null;
if(capturePolicy&&!['bridge-equivalent-v1','bridge-equivalent-srgb-v2'].includes(capturePolicy.id))throw Error('Unsupported explicit equivalence policy');
const forceSrgb=capturePolicy?.id==='bridge-equivalent-srgb-v2';
if(pilotTwoPages&&!forceSrgb)throw Error('--pilot-two-pages requires the explicit bridge-equivalent-srgb-v2 policy; native/sRGB preconditions are not optional.');
const referenceDirectory=arg('--reference');
if(forceSrgb&&!referenceDirectory)throw Error('v2 requires --reference for exact CSS scroll replay');
const scrollReferences=forceSrgb?Object.fromEntries(capturePolicy.capture.navigationSequence.flatMap(page=>capturePolicy.capture.themes.map(theme=>{const d=JSON.parse(fs.readFileSync(path.join(referenceDirectory,page+'-'+theme+'.dom.json'),'utf8'));return [page+'-'+theme,d.captureMetadata.interaction.scroll];}))):null;
let runtimeHealth,navigationSequence=[];
const remoteBase=arg('--remote-base'),captureSession=arg('--capture-session');
if(!remoteBase||!/^[A-Za-z]:\/[A-Za-z0-9_./-]+$/.test(remoteBase))throw Error('--remote-base must be a new watcher session directory (ASCII path without spaces).');
if(!captureSession||!/^[a-zA-Z0-9-]{16,80}$/.test(captureSession))throw Error('--capture-session must match the watcher session token.');
const resetHistoryScript=arg('--reset-history-script');
if(!forceSrgb&&(!resetHistoryScript||!/^[A-Za-z]:\/[A-Za-z0-9_./-]+\.ps1$/.test(resetHistoryScript)))throw Error('--reset-history-script must explicitly name the isolated fixture reset script; no legacy global default.');
const hostName=arg('--ssh-host') || (process.env.RETAIL_LINK_SSH_HOST || 'windows-user@windows-host');
const sshKey=arg('--ssh-key') || path.join(os.homedir(),(process.env.RETAIL_LINK_SSH_KEY || '.ssh/retail_link_windows'));
const meta=JSON.parse(fs.readFileSync(arg('--fixture-meta'),'utf8').replace(/^\uFEFF/,''));
const ready={url:arg('--url')?.replace(/\/$/,'')};
function boundedProcess(command,args,options={}){const r=spawnSync(command,args,{encoding:'utf8',timeout:Math.min(5000,remaining()),killSignal:'SIGKILL',maxBuffer:4*1024*1024,...options});if(r.error||r.status!==0)throw new Error(r.error?.message||r.stderr||r.stdout);return r.stdout;}
const sshOptions=['-i',sshKey,'-o','BatchMode=yes','-o','ConnectTimeout=3','-o','ServerAliveInterval=2','-o','ServerAliveCountMax=1'];
if(arg('--control-path'))sshOptions.push('-o','ControlPath='+arg('--control-path'));
const sftpBase='/'+remoteBase;
const quote=value=>'"'+String(value).replaceAll('\\','/').replaceAll('"','\\"')+'"';
function transfer(batch){return boundedProcess('sftp',['-q','-b','-',...sshOptions,hostName],{input:batch+'\n'});}
function readRemote(name,optional=false){const local=path.join(OUT,'.transport-'+name.replaceAll('/','-'));if(fs.existsSync(local))fs.unlinkSync(local);transfer((optional?'-':'')+'get '+quote(sftpBase+'/'+name)+' '+quote(local));return fs.existsSync(local)?fs.readFileSync(local,'utf8').replace(/^\uFEFF/,''):null;}
function publish(name,value){const tmp=path.join(OUT,'.publish-'+crypto.randomUUID()+'.json');fs.writeFileSync(tmp,typeof value==='string'?value:JSON.stringify(value));try{const unique=name+'.'+crypto.randomUUID()+'.tmp';transfer('put '+quote(tmp)+' '+quote(sftpBase+'/'+unique)+'\nrename '+quote(sftpBase+'/'+unique)+' '+quote(sftpBase+'/'+name));}finally{fs.unlinkSync(tmp);}}
async function nativeRequest(name,action='capture'){
  if(!/^[a-z0-9-]+$/.test(name))throw Error('Invalid capture name');
  const requestToken=crypto.randomUUID(),captureName=name+'-'+requestToken;
  if(readRemote('capture-request.json',true))throw Error('Another native request owns the watcher');
  publish('capture-request.json',{protocolVersion:2,sessionId:captureSession,requestToken,captureName,page:name,action,requestedAt:new Date().toISOString()});
  const screenshotDeadline=Math.min(deadlineAt,Date.now()+20000);
  while(Date.now()<screenshotDeadline){
    const raw=readRemote(captureName+'.native.json',true);
    if(raw){const native=JSON.parse(raw);if(native.protocolVersion!==2||native.sessionId!==captureSession||native.requestToken!==requestToken||native.captureName!==captureName)throw Error('Stale or mismatched native response token');if(native.error)throw Error('Native capture rejected: '+native.error);return native;}
    await delay(100);
  }
  throw Error('Single native response deadline '+name);
}
async function nativeScreenshot(name,output){
  const native=await nativeRequest(name);
  if(native.width!==1440||native.height!==900||native.dpi!==96)throw Error('Native viewport/DPI invalid: '+JSON.stringify(native));
  transfer('get '+quote(sftpBase+'/'+native.captureName+'.png')+' '+quote(output));
  if(hash(fs.readFileSync(output))!==native.pngSha256?.toLowerCase())throw Error('Native PNG bytes mismatch');
  fs.writeFileSync(output.replace(/\.png$/,'.native.json'),JSON.stringify(native,null,2));
  return native;
}
let browser,watcher,diagnosticSession;
const failures=[], artifacts=[], viewportChecks=[],traversedPages=[];
const watchdog=setTimeout(()=>{
  fs.mkdirSync(OUT,{recursive:true});fs.writeFileSync(path.join(OUT,'capture-failure.json'),JSON.stringify({runId,startedAt,captureScope,failedAt:new Date().toISOString(),reason:'Capture total deadline exceeded; no retry.',deadlineSeconds,failures,artifacts},null,2)+'\n');process.exit(1);
},Math.max(1,deadlineAt-Date.now()));
async function sourceHash() {
  const files=[];
  async function visit(dir){for(const entry of await fsp.readdir(dir,{withFileTypes:true})){const p=path.join(dir,entry.name);if(entry.isDirectory())await visit(p);else if(/\.(?:js|css|html|svg)$/.test(p))files.push(p);}}
  await visit(path.join(ROOT,'web'));
  return hash(files.map(p=>({file:p,relative:path.relative(ROOT,p).split(path.sep).join('/')})).sort((a,b)=>a.relative.localeCompare(b.relative,'en')).map(p=>p.relative+'\0'+hash(fs.readFileSync(p.file))).join('\n'));
}
async function platformFontEvidence(page){
  const evidence={method:'CDP CSS.getPlatformFontsForNode',status:'passed',nodes:[]};
  const send=async(method,params={})=>{
    let timer;
    try{return await Promise.race([diagnosticSession.send(method,params),new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error('Single font probe deadline: '+method)),Math.min(5000,remaining()));})]);}
    finally{clearTimeout(timer);}
  };
  try{
    await send('DOM.enable');await send('CSS.enable');
    const {root}=await send('DOM.getDocument',{depth:0});
    for(const selector of ['.sidebar nav .nav-item','.ck-title h3','[data-global-warehouse]','#ds-directory','#desktop-choose-ds-directory']){
      const element=await page.locator(selector).first().evaluateAll(nodes=>nodes.length?{visible:!!(nodes[0].getBoundingClientRect().width&&nodes[0].getBoundingClientRect().height),computedFontFamily:getComputedStyle(nodes[0]).fontFamily}:null);
      if(!element||!element.visible){evidence.nodes.push({selector,status:element?'not-visible':'missing'});continue;}
      const {nodeId}=await send('DOM.querySelector',{nodeId:root.nodeId,selector});
      if(!nodeId)throw Error('Visible font probe node missing: '+selector);
      const result=await send('CSS.getPlatformFontsForNode',{nodeId});
      evidence.nodes.push({selector,status:'observed',computedFontFamily:element.computedFontFamily,fonts:result.fonts});
    }
  }catch(error){evidence.status='incomplete';evidence.error=String(error);}
  return evidence;
}
async function capture(page,name,theme,expected,options={}) {
  navigationSequence.push(name);
  if(expected)await page.getByText(expected,{exact:false}).first().waitFor({state:'visible',timeout:12000});
  if(await page.locator('.toast.error,.price-toast.error').filter({visible:true}).count())throw new Error('Error notification present; capture aborted.');
  await page.waitForFunction(()=>!document.querySelector('#toast-root')?.children.length&&!document.querySelector('#price-toast-root')?.children.length,{},{timeout:10000});
  await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo({top:0,behavior:'instant'});});
  await page.mouse.move(0,0);
  await page.evaluate(()=>document.fonts.ready);
  if(options.scrollTo){if(options.center)await page.locator(options.scrollTo).evaluate(el=>el.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'}));else await page.locator(options.scrollTo).scrollIntoViewIfNeeded();}
  await delay(250);
  let requestedScroll=null;
  if(forceSrgb){requestedScroll=scrollReferences[name+'-'+theme];await page.evaluate(p=>window.scrollTo({left:p.x,top:p.y,behavior:'instant'}),requestedScroll);await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));await delay(80);}
  let requiredInViewport=null;
  if(options.requiredInViewport){const box=await page.locator(options.requiredInViewport).boundingBox(),view=await page.evaluate(()=>({width:innerWidth,height:innerHeight}));if(!box||box.x<0||box.y<60||box.x+box.width>view.width||box.y+box.height>view.height)throw new Error('Core capture content is clipped: '+JSON.stringify({page:name,theme,selector:options.requiredInViewport,box,view}));requiredInViewport={selector:options.requiredInViewport,box,passed:true};viewportChecks.push({page:name,theme,...requiredInViewport});}
  const base=path.join(OUT,`${name}-${theme}`);
  const health=capturePolicy?await page.evaluate(async()=>{const r=await fetch('/api/health',{cache:'no-store'});if(!r.ok)throw Error('Health request failed');return r.json();}):null;
  if(capturePolicy&&(health.app!=='零售通'||health.version!==capturePolicy.platforms.candidate.expectedHealthVersion||health.platform!==capturePolicy.platforms.candidate.expectedHealthPlatform))throw Error('Real Windows health metadata is not the expected platform release');
  if(health)runtimeHealth=health;
  const snapshot=await page.evaluate(({name,theme,health,navigationSequence,policyEnabled,pilotTwoPages})=>{
    const sel=e=>{if(!e)return null;if(e===document.documentElement)return 'html';if(e===document.body)return 'body';if(e.id)return '#'+CSS.escape(e.id);const parts=[];for(let p=e;p&&p!==document.body;p=p.parentElement){const index=[...p.parentElement.children].indexOf(p)+1;parts.unshift(p.tagName.toLowerCase()+':nth-child('+index+')');}return 'body>'+parts.join('>');};
    const visible=e=>{const s=getComputedStyle(e),b=e.getBoundingClientRect();return s.visibility!=='hidden'&&s.display!=='none'&&b.width>0&&b.height>0&&b.x<innerWidth&&b.y<innerHeight&&b.right>0&&b.bottom>0;};
    const elements=[...document.querySelectorAll('button,input,select,summary,h1,h2,h3,th,.ck-card,.inv-kpi,.profit-kpi,.card'+(policyEnabled?',#app-version':''))].filter(visible).map(e=>{const b=e.getBoundingClientRect(),s=getComputedStyle(e);return {selector:sel(e),tag:e.tagName.toLowerCase(),text:(e.innerText||e.getAttribute('aria-label')||'').replace(/\s+/g,' ').trim(),role:e.getAttribute('role'),disabled:!!e.disabled,checked:typeof e.checked==='boolean'?e.checked:null,value:e.matches('input,select')?e.value:null,box:Object.fromEntries(['x','y','width','height'].map(k=>[k,Math.round(b[k]*100)/100])),style:Object.fromEntries(['color','backgroundColor','fontSize','fontFamily','fontWeight','lineHeight'].map(k=>[k,s[k]]))};});
    const textRects=[];const walker=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);while(walker.nextNode()){const n=walker.currentNode;if(!n.textContent.trim()||!visible(n.parentElement))continue;const range=document.createRange();range.selectNodeContents(n);for(const r of range.getClientRects()){if(r.right<=0||r.bottom<=0||r.x>=innerWidth||r.y>=innerHeight)continue;textRects.push({x:Math.max(0,r.x),y:Math.max(0,r.y),width:Math.min(innerWidth,r.right)-Math.max(0,r.x),height:Math.min(innerHeight,r.bottom)-Math.max(0,r.y)});}}
    const captureState={hover:[...document.querySelectorAll(':hover')].map(sel),hoverControls:[...document.querySelectorAll('button:hover,input:hover,select:hover,summary:hover')].map(sel),activeElement:sel(document.activeElement),scroll:{x:scrollX,y:scrollY},fontsStatus:document.fonts.status,bridge:!!window.RetailLinkDesktop?.enabled,appVersion:document.querySelector('#app-version')?.textContent,language:navigator.language,languages:navigator.languages,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,snapshotEpochMs:performance.timeOrigin+performance.now(),animations:document.getAnimations().map(a=>({playState:a.playState,currentTime:a.currentTime}))};
    const text=document.body.innerText;
    let captureMetadata;
    if(policyEnabled){const nodes=[...document.querySelectorAll('#app-version')],versionText=nodes[0]?.innerText,indices=text.split('\n').flatMap((line,index)=>line===versionText?[index]:[]);if(nodes.length!==1||indices.length!==1)throw Error('Version node/body line missing or ambiguous');captureMetadata={health,versionNode:{selector:'#app-version',count:nodes.length,text:versionText,lineIndex:indices[0]},bridge:{enabled:!!window.RetailLinkDesktop?.enabled,kind:'native'},interaction:{pointer:{x:0,y:0},hoverControls:captureState.hoverControls,activeElement:captureState.activeElement,scroll:captureState.scroll},navigationSequence};}
    if(policyEnabled&&pilotTwoPages){
      captureMetadata.metrics=Object.fromEntries(['html','body','.sidebar nav','.sidebar','.topbar','.app-shell','#app','#dataset-root','#ds-directory','.ck-title h3','[data-global-warehouse]'].flatMap(selector=>{const e=document.querySelector(selector);if(!e)return [];const b=e.getBoundingClientRect(),s=getComputedStyle(e);return [[selector,{clientWidth:e.clientWidth,offsetWidth:e.offsetWidth,scrollWidth:e.scrollWidth,clientHeight:e.clientHeight,offsetHeight:e.offsetHeight,scrollHeight:e.scrollHeight,box:Object.fromEntries(['x','y','width','height'].map(k=>[k,b[k]])),overflowX:s.overflowX,overflowY:s.overflowY,scrollbarWidth:s.scrollbarWidth,scrollbarGutter:s.scrollbarGutter}]];}));
      captureMetadata.navigationDetails=[...document.querySelectorAll('.sidebar details')].map(e=>({id:e.id,open:e.open,text:e.querySelector('summary')?.innerText}));
    }
    return {page:name,theme,textRects,captureState,captureMetadata,viewport:{width:innerWidth,height:innerHeight,deviceScaleFactor:devicePixelRatio},route:window.RetailLinkWorkspace?.activeKey,text,elements};
  },{name,theme,health,navigationSequence,policyEnabled:!!capturePolicy,pilotTwoPages});
  if(capturePolicy){if(!snapshot.captureMetadata.bridge.enabled||snapshot.captureMetadata.interaction.activeElement!=='body')throw Error('Native bridge/neutral focus precondition failed');if(snapshot.captureMetadata.versionNode.text!=='v'+capturePolicy.platforms.candidate.expectedHealthVersion)throw Error('Actual version node does not match expected Windows metadata');if(name==='import-1'&&!snapshot.elements.some(e=>e.selector==='#desktop-choose-ds-directory'))throw Error('Native picker component missing');}
  snapshot.requiredInViewport=requiredInViewport;
  if(forceSrgb)snapshot.captureMetadata.requestedScroll=requestedScroll;
  if(snapshot.captureState.hoverControls.length)throw Error('Neutral capture pointer still hovers a control: '+JSON.stringify(snapshot.captureState.hoverControls));
  if(pilotTwoPages){
    const retained=['dashboard','import-1'].includes(name);
    traversedPages.push({page:name,theme,route:snapshot.route,scroll:snapshot.captureState.scroll,healthVersion:health.version,nativeBridge:snapshot.captureMetadata.bridge.enabled,captured:retained});
    if(!retained){console.log(`traversed ${name}-${theme}; original waits/scroll/preconditions checked; no artifacts`);return;}
    snapshot.captureScope=captureScope;
    snapshot.captureMetadata.platformFonts=await platformFontEvidence(page);
  }
  // No screenshot masks: error notifications abort; successful notifications must expire first.
  await fsp.writeFile(base+'.dom.json',JSON.stringify(snapshot,null,2)+'\n');
  snapshot.nativeCapture=await nativeScreenshot(`${name}-${theme}`,base+'.png');
  const after=await page.evaluate(()=>({scroll:{x:scrollX,y:scrollY},hoverControls:[...document.querySelectorAll('button:hover,input:hover,select:hover,summary:hover')].map(e=>e.id||e.tagName)}));
  snapshot.afterNativeCapture=after;
  await fsp.writeFile(base+'.dom.json',JSON.stringify(snapshot,null,2)+'\n');
  if(forceSrgb&&(after.scroll.x!==snapshot.captureMetadata.interaction.scroll.x||after.scroll.y!==snapshot.captureMetadata.interaction.scroll.y||after.hoverControls.length))throw Error('Scroll/hover moved between DOM/native capture; aborting single run');
  if(name==='dashboard'&&theme==='light'){
    const pilot=JSON.parse(boundedProcess(python,['-c','import json,sys;from PIL import Image;im=Image.open(sys.argv[1]).convert("RGB");colors={im.getpixel((x,y)) for y in range(0,im.height,8) for x in range(0,im.width,8)};print(json.dumps({"width":im.width,"height":im.height,"sampledDistinctColors":len(colors),"extrema":im.getextrema()}))',base+'.png']));
    if(pilot.width!==1440||pilot.height!==900||pilot.sampledDistinctColors<16)throw Error('First dashboard native PNG pilot invalid: '+JSON.stringify(pilot));
    await fsp.writeFile(path.join(OUT,'protocol-pilot.json'),JSON.stringify({sessionId:captureSession,requestToken:snapshot.nativeCapture.requestToken,pngSha256:snapshot.nativeCapture.pngSha256,pilot,passed:true},null,2)+'\n');
    console.log(pilotTwoPages?'first dashboard protocol/pixels pilot passed; continuing original navigation to import-1 only':'first dashboard protocol/pixels pilot passed; continuing remaining 19');
  }
  await fsp.writeFile(base+'.dom.json',JSON.stringify(snapshot,null,2)+'\n');
  await fsp.writeFile(base+'.txt',snapshot.text+'\n');
  for(const ext of ['png','dom.json','txt','native.json']){const filename=path.basename(base+'.'+ext),bytes=fs.readFileSync(base+'.'+ext);artifacts.push({file:filename,bytes:bytes.length,sha256:hash(bytes),page:name,theme});}
  console.log(`captured ${name}-${theme}`);
}
(async()=>{
  await fsp.mkdir(OUT,{recursive:true});
  await fsp.writeFile(path.join(OUT,'capture-run.json'),JSON.stringify({runId,startedAt,deadlineSeconds,captureSession,remoteBase,captureScope,pilotTwoPages,mode:'Windows actual native; original thresholds; immutable reference'},null,2)+'\n',{flag:'wx'});
  watcher=JSON.parse(readRemote('capture-session.json'));
  if(watcher.protocolVersion!==2||watcher.sessionId!==captureSession||watcher.dpi!==96||watcher.textScale!==100)throw Error('Watcher session/DPI/text scaling preflight failed: '+JSON.stringify(watcher));
  if(!arg('--app-sha256')||watcher.appSha256?.toLowerCase()!==arg('--app-sha256').toLowerCase())throw Error('Watcher app SHA does not match the explicitly selected candidate');
  if(forceSrgb){
    if(!watcher.captureEnvironment||!watcher.backendProvenance)throw Error('v2 requires actual sRGB process and packaged backend provenance');
    const entry=watcher.captureEnvironment.browserArgumentsEvidence;transfer('get '+quote(sftpBase+'/'+entry.file)+' '+quote(path.join(OUT,entry.file)));const bytes=fs.readFileSync(path.join(OUT,entry.file));
    if(bytes.length!==entry.bytes||hash(bytes)!==entry.sha256)throw Error('Actual browser argument proof bytes mismatch');artifacts.push(entry);
  }
  browser=await playwright.chromium.connectOverCDP(arg('--cdp') || 'http://127.0.0.1:19225',{timeout:Math.min(20000,remaining())});
  if(!ready.url)ready.url=new URL(browser.contexts()[0].pages().find(p=>/^http:\/\/127\.0\.0\.1:/.test(p.url())).url()).origin;
  if(capturePolicy&&((forceSrgb?watcher.backendProvenance.sourceWebSha256:await sourceHash())!==capturePolicy.capture.sourceWebSha256||meta.inputSha256!==capturePolicy.capture.fixtureSha256))throw Error('Source/fixture hash differs from explicit policy');
  for(const theme of (pilotTwoPages?['light']:['light','dark'])){
    navigationSequence=[];
    const context=browser.contexts()[0];
    const page=context.pages().find(p=>p.url().startsWith(ready.url));
    if(!page)throw Error('No app-owned page');
    page.setDefaultTimeout(Math.min(12000,remaining()));page.setDefaultNavigationTimeout(Math.min(20000,remaining()));
    await page.emulateMedia({colorScheme:theme,reducedMotion:'reduce'});
    const session=await context.newCDPSession(page);
    diagnosticSession=session;
    await session.send('Emulation.setTimezoneOverride',{timezoneId:'Asia/Shanghai'});
    await session.send('Network.setUserAgentOverride',{userAgent:await page.evaluate(()=>navigator.userAgent),acceptLanguage:'zh-CN'});
    const physical=await page.evaluate(()=>({width:innerWidth,height:innerHeight,deviceScaleFactor:devicePixelRatio}));
    if(physical.width!==1440||physical.height!==900||physical.deviceScaleFactor!==1)throw Error('Golden viewport invalid '+JSON.stringify(physical));
    await context.addInitScript(({clock,theme})=>{
      const RealDate=Date,epoch=RealDate.parse(clock);class FixedDate extends RealDate {constructor(...args){super(...(args.length?args:[epoch]));}static now(){return epoch;}}globalThis.Date=FixedDate;
      localStorage.setItem('operator-console-appearance-v1',JSON.stringify({mode:theme,palette:'focus',fontSize:'standard',glass:false}));
    },{clock:fixture.clock,theme});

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
    if(pilotTwoPages){await context.unrouteAll({behavior:'wait'});await session.detach();diagnosticSession=null;break;}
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
    await context.unrouteAll({behavior:'wait'});
    await session.detach();
    // Confirm creates another snapshot. Keep the next theme tied to the original fixed snapshot.
    if(forceSrgb){const reset=await nativeRequest('reset-history-'+theme,'resetHistory');await fsp.writeFile(path.join(OUT,'reset-history-'+theme+'.json'),JSON.stringify(reset,null,2)+'\n');}else throw Error('Legacy reset requires separately supervised fixture handling; use v2 Session1 reset protocol');
  }
  const manifest={schemaVersion:2,captureScope,experimentOnly:pilotTwoPages,formalGoldenCandidate:!pilotTwoPages,pilotTwoPages,capturedPages:pilotTwoPages?['dashboard','import-1']:undefined,capturedThemes:pilotTwoPages?['light']:undefined,traversedPages:pilotTwoPages?traversedPages:undefined,capturePolicyId:capturePolicy?.id,capturePolicySha256:policyBytes?hash(policyBytes):undefined,capabilities:capturePolicy?{nativeBridge:true,bridgeKind:'native'}:undefined,runtimeMetadata:runtimeHealth?{health:runtimeHealth}:undefined,colorOutput:'Actual WebView2/native output; raw PNG; no profile or pixel postprocessing',runId,startedAt,captureSession,deadlineSeconds,captureProtocol:2,watcher,resetHistoryScript,sourceCommit:forceSrgb?null:spawnSync('git',['rev-parse','HEAD'],{cwd:ROOT,encoding:'utf8'}).stdout.trim(),sourceBaseCommit:watcher.backendProvenance?.baseSourceCommit,captureEnvironment:watcher.captureEnvironment,appProcess:forceSrgb?{pid:watcher.pid,sha256:watcher.appSha256}:undefined,backendProvenance:watcher.backendProvenance,referenceManifestSha256:forceSrgb?hash(fs.readFileSync(path.join(referenceDirectory,'manifest.json'))):undefined,captureScriptSha256:hash(fs.readFileSync(__filename)),seedScriptSha256:hash(fs.readFileSync(path.join(ROOT,'scripts/seed_golden_fixture.py'))),title:pilotTwoPages?'Windows WebView2 two-page diagnostic experiment; not formal golden':'Windows WebView2 actual app candidate',nativeMacApp:false,nativeWindowsApp:true,platform:'win32',architecture:'x64',engine:'WebView2',appSha256:arg('--app-sha256'),capture:'Native CopyFromScreen of actual HWND content; no device emulation or product DOM replacement',browserVersion:browser.version(),viewport:{width:1440,height:900,deviceScaleFactor:1},locale:'zh-CN',timezone:'Asia/Shanghai',clock:fixture.clock,fixtureId:fixture.fixtureId,fixtureSha256:meta.inputSha256,sourceWebSha256:forceSrgb?watcher.backendProvenance.sourceWebSha256:await sourceHash(),backend:forceSrgb?'Actual candidate2 payload/backend with the three authorized source overrides; isolated fictional stores; no server wrapper':'legacy source provenance; see source fields',network:'loopback only; no external requests permitted',notifications:'No masks; visible error notification aborts; other transient notifications must expire before capture',scope:pilotTwoPages?'experiment-not-formal-golden; dashboard/import-1 light only; original seven-page navigation and capture preconditions; no import confirmation or dark theme; not a 20-page gate or Windows acceptance':'10 representative page states × light/dark; does not certify full state matrix or native Windows runtime',viewportChecks,failures,artifacts};
  await fsp.writeFile(path.join(OUT,'manifest.json'),JSON.stringify(manifest,null,2)+'\n');
  if(failures.length)throw new Error('Capture errors: '+JSON.stringify(failures));
})().catch(error=>{console.error(error.stack||error);process.exitCode=1;fs.mkdirSync(OUT,{recursive:true});fs.writeFileSync(path.join(OUT,'capture-failure.json'),JSON.stringify({runId,startedAt,captureScope,failedAt:new Date().toISOString(),error:error.stack||String(error),failures,artifacts},null,2)+'\n');}).finally(async()=>{
  try{publish('capture-stop','stop');}catch(error){fs.writeFileSync(path.join(OUT,'stop-request-failure.json'),JSON.stringify({error:String(error)},null,2));}
  if(browser)await browser.close();
  clearTimeout(watchdog);
});
