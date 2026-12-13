// Bounded driver for a separately prepared, interactive Windows fixture.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
const host=(process.env.RETAIL_LINK_SSH_HOST || 'windows-user@windows-host');
const key=path.join(os.homedir(),(process.env.RETAIL_LINK_SSH_KEY || '.ssh/retail_link_windows'));
export const base=process.env.NATIVE_RESUME_BASE;
export const evidence=process.env.NATIVE_EVENT_EVIDENCE;
if(!base||!evidence)throw Error('Explicit NATIVE_RESUME_BASE and NATIVE_EVENT_EVIDENCE required');
export const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const remote=base.replaceAll('\\','/');
export function ssh(command){return execFileSync('ssh',['-i',key,'-o','ConnectTimeout=5',host,command],{encoding:'utf8',stdio:['ignore','pipe','pipe'],timeout:15000});}
export function ps(source){return ssh('powershell -NoProfile -EncodedCommand '+Buffer.from('$ProgressPreference="SilentlyContinue";[Console]::OutputEncoding=New-Object Text.UTF8Encoding;'+source,'utf16le').toString('base64'));}
export function remoteText(name){return ps(`Get-Content -Raw -Encoding UTF8 -LiteralPath '${base}\\${name}'`).replace(/^\uFEFF/,'');}
export function remoteCopy(name,destination){execFileSync('scp',['-i',key,host+':'+remote+'/'+name,destination],{timeout:15000});}
export async function native(action){
 const nonce=Date.now()+'-'+Math.random().toString(16).slice(2);
 const local=path.join(os.tmpdir(),'native-resume-'+nonce+'.json');
 fs.writeFileSync(local,JSON.stringify({...action,nonce}));
 try{execFileSync('scp',['-i',key,local,host+':'+remote+'/command.tmp'],{timeout:10000});}finally{fs.unlinkSync(local);}
 ssh('cmd /c move /Y '+base+'\\command.tmp '+base+'\\command.json');
 const deadline=Date.now()+15000;let last;
 while(Date.now()<deadline){
  let result;
  try{result=JSON.parse(remoteText('reply-'+nonce+'.json'));}catch(error){last=error;await wait(200);continue;}
  if(!result.ok)throw Error(JSON.stringify(result));return result;
 }
 throw Error('Native command deadline '+action.action+': '+last);
}
export async function pages(){return await (await fetch('http://127.0.0.1:19226/json/list',{signal:AbortSignal.timeout(3000)})).json();}
export async function connect(){
 const deadline=Date.now()+40000;let page;
 while(Date.now()<deadline){
  try{page=(await pages()).find(p=>p.type==='page'&&/^http:\/\/127\.0\.0\.1:\d+\//.test(p.url));if(page)break;}catch{}
  await wait(300);
 }
 if(!page)throw Error('Loopback workspace CDP deadline; inspect startup/UIA before retry');
 const ws=new WebSocket(page.webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('CDP websocket deadline')),6000);ws.addEventListener('open',()=>{clearTimeout(timer);resolve();},{once:true});ws.addEventListener('error',reject,{once:true});});
 let seq=0;const pending=new Map(),events=[];
 ws.addEventListener('message',e=>{const m=JSON.parse(e.data);if(m.id&&pending.has(m.id)){const [ok,no]=pending.get(m.id);pending.delete(m.id);m.error?no(Error(JSON.stringify(m.error))):ok(m.result);}else if(m.method)events.push({...m,receivedAt:Date.now()});});
 function call(method,params={}){return new Promise((resolve,reject)=>{const id=++seq;pending.set(id,[resolve,reject]);ws.send(JSON.stringify({id,method,params}));setTimeout(()=>{if(pending.has(id)){pending.delete(id);reject(Error('CDP deadline '+method));}},8000).unref();});}
 async function evaluate(expression){const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw Error(JSON.stringify(r.exceptionDetails));return r.result.value;}
 await call('Page.enable');await call('Runtime.enable');await call('Network.enable');
 const readyDeadline=Date.now()+20000;let ready=false;
 while(Date.now()<readyDeadline){if(ready=await evaluate(`Boolean(document.readyState==='complete'&&document.querySelector('#appearance-trigger'))`))break;await wait(300);}
 if(!ready){ws.close();throw Error('Workspace DOM not ready at deadline');}
 return {page,call,evaluate,events,close:()=>ws.close()};
}
