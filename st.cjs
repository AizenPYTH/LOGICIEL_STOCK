const {chromium}=require('playwright');(async()=>{const b=await chromium.launch({args:['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream']});
const p=await b.newPage({viewport:{width:400,height:820}});const e=[];p.on('pageerror',x=>e.push(String(x)));
await p.goto('http://127.0.0.1:5099/studio');await p.waitForTimeout(5000);
console.log('video', await p.isVisible('#video'), 'etat:', await p.innerText('#etat'), 'erreurs:', e);
await p.screenshot({path:'studio.png'});await b.close()})()
