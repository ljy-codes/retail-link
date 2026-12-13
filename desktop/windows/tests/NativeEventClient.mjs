// Mac-side driver for the isolated Session 1 harness. Native dialogs remain real UIA targets.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {execFileSync} from 'node:child_process';
const host=(process.env.RETAIL_LINK_SSH_HOST || 'windows-user@windows-host');
const key=path.join(os.homedir(),(process.env.RETAIL_LINK_SSH_KEY || '.ssh/retail_link_windows'));
const remote='C:/Users/windows-user/RetailLink-Native-Security';
export const base='C:\\Users\\windows-user\\RetailLink-Native-Security';
export const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
export const evidence=process.env.NATIVE_EVENT_EVIDENCE;
export function ssh(command){return execFileSync('ssh',['-i',key,host,command],{encoding:'utf8',stdio:['ignore','pipe','pipe'],timeout:20000});}
export function remoteText(name){return ssh('powershell -NoProfile -Command "[Console]::OutputEncoding=New-Object Text.UTF8Encoding; Get-Content -Raw -Encoding UTF8 -LiteralPath '+remote.replaceAll('/','\\')+'\\'+name+'"').replace(/^\uFEFF/,'');}
export function remoteCopy(name, destination){execFileSync('scp',['-i',key,host+':'+remote+'/'+name,destination]);}
export async function native(action){
 const nonce=Date.now().toString()+'-'+Math.random().toString(16).slice(2);
 const local=path.join(os.tmpdir(),'native-event-command-'+nonce+'.json');
 fs.writeFileSync(local,JSON.stringify({...action,nonce}));
 execFileSync('scp',['-i',key,local,host+':'+remote+'/command.tmp']);
 fs.unlinkSync(local);
 ssh('cmd /c move /Y '+remote.replaceAll('/','\\')+'\\command.tmp '+remote.replaceAll('/','\\')+'\\command.json');
 for(let i=0;i<20;i++){
  try{const result=JSON.parse(remoteText('reply-'+nonce+'.json'));if(!result.ok)throw new Error(JSON.stringify(result));return result;}
  catch(error){if(i===19)throw error;await wait(250);}
 }
}
export async function connect(){
 let pages;for(let attempt=0;attempt<30;attempt++){try{pages=await (await fetch('http://127.0.0.1:19226/json/list')).json();if(pages.some(page=>page.type==='page'&&page.url.startsWith('http://127.0.0.1:')))break;}catch{}await wait(300);}if(!pages)throw Error('App CDP never became available');
 const ws=new WebSocket(pages.find(page=>page.type==='page'&&page.url.startsWith('http://127.0.0.1:')).webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true});});
 let seq=0;const pending=new Map();const events=[];
 ws.addEventListener('message',event=>{const message=JSON.parse(event.data);if(message.id&&pending.has(message.id)){const [resolve,reject]=pending.get(message.id);pending.delete(message.id);message.error?reject(new Error(JSON.stringify(message.error))):resolve(message.result);}else if(message.method)events.push(message);});
 function call(method,params={}){return new Promise((resolve,reject)=>{const id=++seq;pending.set(id,[resolve,reject]);ws.send(JSON.stringify({id,method,params}));setTimeout(()=>{if(pending.has(id)){pending.delete(id);reject(new Error('CDP timeout '+method));}},12000).unref();});}
 async function evaluate(expression){const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true,userGesture:true});if(r.exceptionDetails)throw new Error(JSON.stringify(r.exceptionDetails));return r.result.value;}
 await call('Page.enable'); await call('Runtime.enable');
 for(let attempt=0;attempt<50;attempt++){if(await evaluate(`Boolean(document.body && document.readyState==='complete' && document.querySelector('#appearance-trigger'))`))break;await wait(200);}
 return {call,evaluate,events,close:()=>ws.close()};
}
