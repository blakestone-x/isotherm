// Local application integration only. The test adapter does not measure visual layout.
import assert from 'node:assert/strict';
const host='http://127.0.0.1:'+Number(process.argv[2]);
const nodes={}, listeners={};
const $=id=>nodes[id]??=({
  setAttribute(){},replaceChildren(){},focus(){},scrollIntoView(){},
  showModal(){this.open=true;},close(){this.open=false;},innerHTML:'',
  value:id==='range'?'focus':id==='channels'?'both':'',clientWidth:700
});
globalThis.document={
  getElementById:$,addEventListener(event,fn){listeners[event]=fn;},querySelector(){return null;}
};
globalThis.location={hash:'#workbench'};
globalThis.history={pushState(a,b,h){location.hash=h;}};
globalThis.window={scrollTo(){}};
globalThis.ResizeObserver=class{observe(){}disconnect(){}};
const localFetch=globalThis.fetch;
const cookie=(await localFetch(host+'/')).headers.get('set-cookie').split(';')[0];
globalThis.fetch=(url,opts)=>localFetch(host+url,{...opts,headers:{...opts.headers,Cookie:cookie}});
const {s,commands:c,route}=await import('./app.js');

import {writeFileSync,readFileSync} from "node:fs";
import {join} from "node:path";
function snapshot(name){
 const path=process.env.ISOTHERM_SNAPSHOTS;
 if(!path)return;
 let html=readFileSync(join(path,"../web/index.html"),"utf8");
 const style=readFileSync(join(path,"../web/style.css"),"utf8");
 const mark='data:image/svg+xml;base64,'+readFileSync(join(path,"../web/mark.svg")).toString("base64");
 html=html.replaceAll('/assets/mark.svg',mark).replace(/<script.*<\/script>/,'').replace(/<noscript>.*<\/noscript>/,'')
  .replace('<link rel="stylesheet" href="/assets/style.css">',()=>'<style>'+style+' button,select,a{pointer-events:none}</style>')
  .replace('Opening local catalog…','').replace('<p role="status"></p>',()=>$('main').innerHTML)
  .replace('<body>','<body><div style="text-align:center;background:#ffe9cd;padding:7px">Static interface snapshot from synthetic tests · Controls inactive</div>');
 for (const id of ['bar','nav','plot','hair','legend','cursor','plot-note']){
   html=html.replace(new RegExp('(<[^>]+id="'+id+'"[^>]*>)'),m=>m+($(id).innerHTML||$(id).textContent||''));
 }
 writeFileSync(join(path,name+'.html'),html);
}
async function wait(){
  for(let k=0;k<200;k++){
    if(s.run?.digest)return;
    if(s.run?.status==='failed')throw new Error(s.run.error);
    await new Promise(r=>setTimeout(r,150));
  }
  throw new Error('Client did not render the result.');
}
async function load(fixture){
  c.examples(); await c.fixture({dataset:{fixture}}); await c.save();
}
await wait();
for(const k of ['main','nav','plot','legend','cursor']){
  assert(!/NaN|undefined/.test($(k).innerHTML));
}
assert($('main').innerHTML.includes('+4.061%'));
assert($('plot').innerHTML.includes('<path'));
assert($('main').innerHTML.includes('Heat-loss sensitivity is inconclusive'));
assert($('main').innerHTML.includes('−0.654%'));
assert($('main').innerHTML.includes('−1.674% to +0.368%'));
assert($('main').innerHTML.includes('1× · reference'));
console.log('PASS  nominal and rebalanced heat-loss decisions are separate');
assert($('cursor').innerHTML.includes('CSV 802'));
$('plot').onkeydown({key:'ArrowRight',preventDefault(){}});
assert($('cursor').innerHTML.includes('CSV 803'));
const first=s.run.id;
snapshot('01-reference');
console.log('PASS  clean replay, SVG traces and keyboard sample inspector');
route('reviews');
$('review-note').value='Test only <untrusted>';
await c.approve();
assert(s.run.reviews.length===1);
snapshot('02-review');
assert(!$('main').innerHTML.includes('<untrusted>'));
$('review-note').value='Second simulated review';
await c.reject();
assert(s.run.reviews.at(-1).decision==='reject');
console.log('PASS  local review chronology and escaping');
route('blind');
$('primary').value=s.run.id;
await c.commit();
assert(s.blind.phase==='committed');
assert.equal(s.blind.observation,null);
snapshot('03-sealed-forecast');
await c.reveal();
assert(s.blind.phase==='revealed');
console.log('PASS  hidden observation, commit and reveal');
for(const k of ['deceptive','ambiguous']){
  await load(k);
  if(k==='deceptive')assert($('main').innerHTML.includes('602'));
  assert(!$('main').innerHTML.includes('data-action="analyze"'));
  assert(!$('main').innerHTML.includes('data-action="approve"'));
  assert.throws(()=>c.analyze(),/blocked/);
  snapshot(k==='deceptive'?'04-deceptive':'05-ambiguous');
  await c.intake(); await wait();
  assert.equal(s.run.model,'intake');
  assert.equal(s.run.result.processing,'blocked');
  assert(!s.run.result.power_aw);
  assert(!$('main').innerHTML.includes('How heat loss changes the result'));
}
console.log('PASS  deceptive and ambiguous intake blocked in client');
await load('asymmetric-a');
await c.analyze();
await wait();
assert(s.run.exploratory);
$('compare').value=first;
await listeners.change({target:{id:'compare',value:first}});
assert($('main').innerHTML.includes('Run comparison'));
snapshot('06-compare');
console.log('PASS  exploratory replay and comparison');
route('research');
await c.diagnostic({dataset:{model:'voltage-003'}});
await wait();
assert(s.run.result.outcome==='inconclusive');
assert($('main').innerHTML.includes('Abstain'));
snapshot('07-voltage');
c.new(); $('name').value='Test project'; await c.create();
assert(s.projects.length===2 && s.imports.length===0);
console.log('PASS  sign-crossing abstention and isolated new project');
