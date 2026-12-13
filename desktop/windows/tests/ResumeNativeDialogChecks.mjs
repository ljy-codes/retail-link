import fs from 'node:fs';
import crypto from 'node:crypto';
import {connect,native,remoteText,remoteCopy,ssh,base,wait,evidence} from './NativeResumeClient.mjs';
if(!evidence)throw Error('NATIVE_EVENT_EVIDENCE is required');
const c=await connect();const checks=[];
const check=(name,pass,detail)=>{checks.push({name,pass,detail});fs.writeFileSync(evidence+'/native-dialogs-progress.json',JSON.stringify({checks},null,2));if(!pass)throw Error(name);};
const initial=base+'\\output';
function remotePowerShell(source){return ssh('powershell -NoProfile -EncodedCommand '+Buffer.from('[Console]::OutputEncoding=New-Object Text.UTF8Encoding;'+source,'utf16le').toString('base64'));}
async function snapshot(label){const r=await native({action:'snapshot'});fs.writeFileSync(evidence+'/'+label+'.json',JSON.stringify(r,null,2));return r;}
async function getDialog(title){for(let i=0;i<8;i++){const r=await snapshot('dialog-current');const win=r.windows.find(w=>w.title===title);if(win)return win;await wait(250);}throw Error('Dialog not observed '+title);}
async function fillDialog(title,fullpath){const win=await getDialog(title);const edit=win.controls.find(v=>v.id==='1001'&&!v.name.startsWith('地址:'));if(!edit)throw Error('No observed filename edit '+JSON.stringify(win));await native({action:'setNativeText',nativeHandle:edit.nativeHandle,value:fullpath});return win;}
async function click(win,kind){const button=win.controls.find(v=>(v.type==='ControlType.Button'||v.nativeHandle)&&(kind==='save'?(v.id==='1'||/保存|Save/.test(v.name)):kind==='cancel'?(v.id==='2'||/取消|Cancel/.test(v.name)):(v.id==='6'||/^是|^Yes/.test(v.name))));if(!button)throw Error('No observed '+kind+' button '+JSON.stringify(win));if(kind==='save'||kind==='yes')await native({action:'keys',handle:win.handle,keys:kind==='save'?'{ENTER}':'%y'});else await native({action:'postClick',handle:win.handle,id:button.id});}
async function postSave(id,name){await c.evaluate(`chrome.webview.postMessage(${JSON.stringify({action:'saveFile',id,filename:name,initialPath:initial})});true`);}
async function reply(id){for(let i=0;i<8;i++){const r=await c.evaluate(`window.__nativeReplies.find(v=>v.id===${JSON.stringify(id)})`);if(r)return r;await wait(200);}throw Error('No actual native reply '+id);}
async function hostVisible(name){const r=await snapshot(name);const all=r.windows.flatMap(w=>w.controls);check(name+' workspace visible',r.windows.length===1&&all.some(x=>x.name.includes('Web 内容'))&&!all.some(x=>/页面加载未完成|本地工作空间尚未就绪/.test(x.name)),r.windows.map(x=>x.title));}
const results={};
try{
 remotePowerShell(`[IO.Directory]::CreateDirectory('${initial}')|Out-Null;[IO.File]::WriteAllText('${initial}\\existing.csv','original sentinel');`);
 await c.evaluate(`window.__nativeReplies=[];if(!window.__savedDesktop){window.__nativeReplies=[];window.__savedDesktop=window.RetailLinkDesktop;window.RetailLinkDesktop={...window.__savedDesktop,resolve:(id,result)=>window.__nativeReplies.push({id,result})};}true`);
 await postSave('manual-cancel','cancel.csv');let win=await getDialog('选择保存位置');
 await native({action:'capture',name:'manual-save-dialog'});remoteCopy('manual-save-dialog.png',evidence+'/manual-save-dialog.png');
 await click(win,'cancel');let r=await reply('manual-cancel');check('actual SaveFileDialog cancellation resolves cancelled',r.result.cancelled===true,r);
 await postSave('manual-new','new.csv');win=await fillDialog('选择保存位置',initial+'\\new.csv');await click(win,'save');r=await reply('manual-new');check('actual SaveFileDialog selects ordinary new target',r.result.path===initial+'\\new.csv',r);
 await postSave('manual-existing','existing.csv');win=await fillDialog('选择保存位置',initial+'\\existing.csv');await click(win,'save');
 await wait(400);let state=await snapshot('overwrite-confirmation');let overwrite=state.windows.find(w=>w.title.includes('确认另存为')||w.title.includes('Confirm Save'));
 if(!overwrite){overwrite=state.windows.find(w=>w.controls.some(v=>(v.type==='ControlType.Button'||v.nativeHandle)&&(v.id==='6'||/^是|^Yes/.test(v.name))));}
 check('Windows overwrite confirmation is actually shown',!!overwrite,state.windows.map(w=>w.title));
 await native({action:'capture',name:'manual-overwrite-confirmation'});remoteCopy('manual-overwrite-confirmation.png',evidence+'/manual-overwrite-confirmation.png');
 await click(overwrite,'yes');r=await reply('manual-existing');check('host rejects overwrite even after native confirmation',typeof r.result.error==='string'&&r.result.error.includes('已存在'),r);
 const existing=remotePowerShell(`[IO.File]::ReadAllText('${initial}\\existing.csv')`).trim();check('existing file bytes unchanged',existing==='original sentinel',existing);
 for(const [name,target] of [['application',base+'\\install\\native-forbidden.csv'],['data',base+'\\fixture\\AppData\\Local\\零售通\\native-forbidden.csv']]){
  await postSave('manual-'+name,'native-forbidden.csv');win=await fillDialog('选择保存位置',target);await click(win,'save');r=await reply('manual-'+name);check('manual SaveFileDialog rejects '+name+' target',typeof r.result.error==='string'&&r.result.error.includes('受保护'),r);
 }
 await hostVisible('after-manual-dialogs');
 fs.writeFileSync(evidence+'/native-dialogs.json',JSON.stringify({passed:checks.length,checks,nativeExecutable:JSON.parse(remoteText('started.json'))},null,2));console.log(JSON.stringify({passed:checks.length},null,2));
}catch(error){fs.writeFileSync(evidence+'/native-dialogs-failed.json',JSON.stringify({checks,error:error.stack},null,2));throw error;}finally{c.close();}
