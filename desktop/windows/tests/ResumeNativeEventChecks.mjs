import fs from 'node:fs';
import {connect,native,remoteText,remoteCopy,ssh,base,wait,evidence} from './NativeResumeClient.mjs';
if(!evidence)throw Error('NATIVE_EVENT_EVIDENCE is required');
fs.mkdirSync(evidence,{recursive:true});
const checks=[];
const client=await connect();
const {evaluate,call}=client;
const check=(name,pass,detail)=>{checks.push({name,pass,detail});fs.writeFileSync(evidence+'/native-events-progress.json',JSON.stringify({checks},null,2));if(!pass)throw Error(name);};
const missing=base+'\\fixture\\never-exists.file';
const resolveProbe=`window.__nativeReplies=[];window.__savedDesktop=window.RetailLinkDesktop;window.RetailLinkDesktop={...window.__savedDesktop,resolve:(id,result)=>window.__nativeReplies.push({id,result})};true`;
async function visible(name){const state=await native({action:'snapshot'});fs.writeFileSync(evidence+'/'+name+'-native.json',JSON.stringify(state,null,2));const all=state.windows.flatMap(w=>w.controls);check(name+' host workspace remains visible',all.some(c=>c.name.includes('Web 内容'))&&!all.some(c=>/页面加载未完成|本地工作空间尚未就绪/.test(c.name)),{windowTitles:state.windows.map(w=>w.title),web:all.filter(c=>c.name.includes('Web 内容')).length});return state;}
try {
 const info=await evaluate('({url:location.href,title:document.title,bridge:typeof chrome.webview.postMessage,platform:window.__RETAIL_LINK_DESKTOP__,body:document.body.innerText.slice(0,180)})');
 check('real candidate WebView2 workspace ready',info.bridge==='function'&&info.platform?.platform==='windows',info);
 await evaluate(resolveProbe);
 await evaluate(`chrome.webview.postMessage(${JSON.stringify({action:'showInFolder',id:'positive-before',path:missing})});true`);await wait(400);
 check('actual top-level native message positive control',(await evaluate('window.__nativeReplies')).some(v=>v.id==='positive-before'),await evaluate('window.__nativeReplies'));
 const foreign=remoteText('http-events.jsonl').trim().split(/\r?\n/).map(JSON.parse).findLast(v=>v.event==='foreign-frame-origin').url;
 await evaluate(`window.__foreignReports=[];window.addEventListener('message',event=>{if(event.origin===${JSON.stringify(new URL(foreign).origin)}&&event.data?.nativeForeignFrame)window.__foreignReports.push(event.data.nativeForeignFrame)});window.__securityFrame=document.createElement('iframe');window.__securityFrame.src=${JSON.stringify(foreign)};window.__securityFrame.style='width:500px;height:80px';document.body.append(window.__securityFrame);true`);
 await wait(700);await evaluate(`window.__securityFrame.contentWindow.postMessage('probe',${JSON.stringify(new URL(foreign).origin)});true`);await wait(650);
 const reports=await evaluate('window.__foreignReports');
 check('cross-origin frame executed real chrome.webview messages',reports.length===1&&reports[0].posted===5&&reports[0].origin!==new URL(info.url).origin,reports);
 const replies=await evaluate('window.__nativeReplies');check('foreign frame requests generated no top-level native reply',replies.length===1,replies);
 const state=await visible('after-foreign-frame');
 check('foreign frame save/open/folder requests opened no system dialog',state.windows.length===1,state.windows.map(w=>w.title));
 await evaluate(`window.__securityFrame.remove();chrome.webview.postMessage(${JSON.stringify({action:'showInFolder',id:'positive-after-frame',path:missing})});document.querySelector('#appearance-trigger').click();true`);await wait(400);
 check('workspace DOM reacts after foreign frame',await evaluate(`!document.querySelector('#appearance-root').hidden`));
 check('trusted native event path still responds',(await evaluate('window.__nativeReplies')).length===2,await evaluate('window.__nativeReplies'));
 await evaluate(`document.querySelector('[data-appearance-close]').click();true`);
 await native({action:'capture',name:'foreign-frame-workspace'});remoteCopy('foreign-frame-workspace.png',evidence+'/foreign-frame-workspace.png');
 fs.writeFileSync(evidence+'/native-events.json',JSON.stringify({checks,passed:checks.filter(v=>v.pass).length,nativeExecutable:JSON.parse(remoteText('started.json')),limitations:['Unchanged candidate native executable; HTTP fixture wrapper adds only synthetic download routes and independent foreign frame origin. Frozen original backend loaded unchanged from renamed copied file.']},null,2));
 console.log(JSON.stringify({passed:checks.length,foreignFrame:reports},null,2));
} catch(error){fs.writeFileSync(evidence+'/native-events-failed.json',JSON.stringify({checks,error:error.stack},null,2));throw error;}finally{client.close();}
