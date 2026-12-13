import fs from 'node:fs';
import {connect,native,remoteText,remoteCopy,ssh,base,wait,evidence} from './NativeEventClient.mjs';
if(!evidence)throw Error('NATIVE_EVENT_EVIDENCE required');
const c=await connect();const checks=[];const output=base+'\\output';
const ps=source=>ssh('powershell -NoProfile -EncodedCommand '+Buffer.from('$ProgressPreference="SilentlyContinue";[Console]::OutputEncoding=New-Object Text.UTF8Encoding;'+source,'utf16le').toString('base64'));
const check=(name,pass,detail)=>{checks.push({name,pass,detail});fs.writeFileSync(evidence+'/native-downloads-progress.json',JSON.stringify({checks},null,2));if(!pass)throw Error(name);};
async function snapshot(name){const r=await native({action:'snapshot'});fs.writeFileSync(evidence+'/'+name+'.json',JSON.stringify(r,null,2));return r;}
async function dialog(title){for(let i=0;i<15;i++){let r=await snapshot('download-current');const w=r.windows.find(w=>w.title===title);if(w)return w;await wait(250);}throw Error('Missing dialog '+title);}
async function begin(mode,name){const point=await c.evaluate(`(()=>{document.querySelector('#native-download-test')?.remove();const link=document.createElement('a');link.id='native-download-test';link.href='/__native_fixture/download/${mode}';link.textContent='Native download fixture';link.style='position:fixed;top:90px;left:300px;width:220px;height:60px;z-index:2147483647;background:white;color:black';document.body.append(link);const r=link.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`);await c.call('Input.dispatchMouseEvent',{type:'mousePressed',...point,button:'left',clickCount:1});await c.call('Input.dispatchMouseEvent',{type:'mouseReleased',...point,button:'left',clickCount:1});const win=await dialog('下载文件');const edit=win.controls.find(v=>v.id==='1001'&&!v.name.startsWith('地址:'));if(!edit)throw Error('No observed filename edit');await native({action:'setNativeText',nativeHandle:edit.nativeHandle,value:output+'\\'+name});await native({action:'keys',handle:win.handle,keys:'{ENTER}'});}
function files(){return JSON.parse(ps(`ConvertTo-Json -Compress -InputObject @(Get-ChildItem -LiteralPath '${output}' -Force|Select-Object Name,Length)`));}
async function until(condition,timeout=45000){const start=Date.now();while(Date.now()-start<timeout){if(await condition())return;await wait(250);}throw Error('Timed out waiting for download state');}
async function feedback(status){let result;await until(async()=>{const state=await snapshot('download-feedback-current');result=state.windows.find(w=>w.title==='下载 · 零售通'&&w.controls.some(v=>v.name===status));return !!result;});return result;}
async function closeFeedback(win){await native({action:'keys',handle:win.handle,keys:'%{F4}'});}
async function hostVisible(label){const r=await snapshot(label);const all=r.windows.flatMap(w=>w.controls);check(label+' workspace visible',r.windows.every(w=>w.title==='零售通'||w.title==='下载 · 零售通')&&all.some(v=>v.name.includes('Web 内容'))&&!all.some(v=>/页面加载未完成|本地工作空间尚未就绪/.test(v.name)),r.windows.map(v=>v.title));}
async function completed(name,label){await until(()=>files().some(v=>v.Name===name));const view=await feedback('下载完成');check(label+' shows final filename and completion',view.controls.some(v=>v.name===name)&&!view.controls.some(v=>v.name.includes('.part')),view.controls.filter(v=>v.type==='ControlType.Text'||v.type==='ControlType.Edit').map(v=>v.name));await hostVisible(label);await closeFeedback(view);}
try{
 if(!process.argv.includes('--resume')){
 await begin('success','download-success.csv');await completed('download-success.csv','after-successful-download');
 check('real download publishes expected full bytes',ps(`[IO.File]::ReadAllText('${output}\\download-success.csv')`).trim()==='item,value\nnative fixture,1');
 check('completed download leaves no part file',!files().some(v=>v.Name.endsWith('.part')),files());
 }else{checks.push(...JSON.parse(fs.readFileSync(evidence+'/native-downloads-progress.json','utf8')).checks);}
 await begin('success','download-success-second.csv');await completed('download-success-second.csv','after-second-download');
 check('second consecutive download publishes expected full bytes',ps(`[IO.File]::ReadAllText('${output}\\download-success-second.csv')`).trim()==='item,value\nnative fixture,1');
 await begin('truncated','download-truncated.csv');const error=await feedback('下载中断');
 check('truncated HTTP response reports actual interrupted download',error.controls.some(v=>v.name.includes('未收到完整文件')),error.controls.map(v=>v.name));
 await native({action:'capture',name:'download-truncated-error'});remoteCopy('download-truncated-error.png',evidence+'/download-truncated-error.png');
 check('truncated response creates no final file or part file',!files().some(v=>v.Name==='download-truncated.csv'||v.Name.endsWith('.part')),files());
 await hostVisible('after-truncated-download');await closeFeedback(error);
 await begin('slow','download-cancel.csv');await until(()=>files().some(v=>v.Name.endsWith('.part')&&v.Length>0));
 let active=await feedback('正在下载');
 check('native progress shows real byte counts and cancellable final filename',active.controls.some(v=>v.name==='download-cancel.csv')&&active.controls.some(v=>/已接收.+8\.00 MB.+%/.test(v.name))&&active.controls.some(v=>v.name==='取消下载'&&v.enabled)&&!active.controls.some(v=>v.name.includes('.part')),active.controls.map(v=>v.name));
 await native({action:'capture',name:'download-native-progress'});remoteCopy('download-native-progress.png',evidence+'/download-native-progress.png');
 await native({action:'keys',handle:active.handle,keys:'{ENTER}'});let cancelled=await feedback('下载已取消');
 check('native cancel removes incomplete target and part',!files().some(v=>v.Name==='download-cancel.csv'||v.Name.endsWith('.part')),files());
 await hostVisible('after-cancelled-download');await closeFeedback(cancelled);
 await begin('slow','download-close.csv');await until(()=>files().some(v=>v.Name.endsWith('.part')&&v.Length>0));
 const before=files();check('active streamed download uses staging file only',before.some(v=>v.Name.endsWith('.part'))&&!before.some(v=>v.Name==='download-close.csv'),before);
 await native({action:'capture',name:'download-before-close'});remoteCopy('download-before-close.png',evidence+'/download-before-close.png');
 const closed=await native({action:'close'});check('app closes cleanly during active download',closed.exited,closed);
 await wait(900);const after=files();check('closing during download leaves no final or part file',!after.some(v=>v.Name==='download-close.csv'||v.Name.endsWith('.part')),after);
 fs.writeFileSync(evidence+'/native-downloads.json',JSON.stringify({passed:checks.length,checks,nativeExecutable:JSON.parse(remoteText('started.json')),events:c.events},null,2));console.log(JSON.stringify({passed:checks.length},null,2));
}catch(error){fs.writeFileSync(evidence+'/native-downloads-failed.json',JSON.stringify({checks,error:error.stack,events:c.events},null,2));throw error;}finally{c.close();}
