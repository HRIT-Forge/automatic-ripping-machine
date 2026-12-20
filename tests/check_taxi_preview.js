// Exercise the offline page's actual event handlers without installing a browser.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname,'../ARM-Taxi-Drive-Preview.html'),'utf8');
const elements = new Map(), on = {};
function get(select){
 if(!elements.has(select)) elements.set(select,{
  open:false,innerHTML:'',dataset:{},style:{},addEventListener(){},setAttribute(){},removeAttribute(){},
  close(){this.open=false;},showModal(){this.open=true;},focus(){},select(){},scrollIntoView(){},reportValidity(){return true;}
 });
 return elements.get(select);
}
const fields=html=>[...html.matchAll(/<input [^>]*name="([^"]+)"[^>]*value="([^"]*)"[^>]*>/g)].map(m=>({name:m[1],value:m[2],checked:m[0].includes('checked')}));
const document={querySelector:get,querySelectorAll:sel=>sel==='.season'?[...main.innerHTML.matchAll(/class="fields season">(.*?)<\/div>/g)].map(m=>({querySelectorAll:()=>fields(m[1])})):[],addEventListener:(event,cb)=>{on[event]=cb;}};
class FormData{
 constructor(form){
  this.rows=fields(main.innerHTML);
  if(form===get('#search')){
   get('#search input').value=this.rows.find(i=>i.name==='query').value;
   this.rows.push({name:'media',value:'dvd'});
  }
 }
 [Symbol.iterator](){return this.rows.map(i=>[i.name,i.value])[Symbol.iterator]();}
 getAll(name){return this.rows.filter(i=>i.name===name&&i.checked).map(i=>i.value);}
}
const context=vm.createContext({document,FormData,setTimeout:()=>0,clearTimeout:()=>{},window:{}});
const settle=()=>new Promise(resolve=>setImmediate(resolve));
const main=get('#main'), dialog=get('#dialog');
async function click(action,disc){
 const target={dataset:{action,disc,key:'taxi'},closest(){return this;}};
 on.click({target});await settle();
}
async function confirm(position){
 get('#confirm-disc input').value=position;
 on.submit({preventDefault(){},target:{id:'confirm-disc'}});
 await settle();
}
(async()=>{
 const scripts=[...html.matchAll(/<script>([\s\S]*?)<\/script>/g)];
 assert.equal(scripts.length,3);
 for(const script of scripts)vm.runInContext(script[1],context);
 await settle();
 assert.match(main.innerHTML,/Name the series that you are ripping\?/);
 await click('useExample');
 assert.match(get('#results').innerHTML,/Disc count matches/);
 await click('load');
 assert.match(main.innerHTML,/114 episodes/);
 assert.match(get('#countHint').textContent,/17 of 17/);
 const setup=get('#setup');setup.id='setup';
 on.submit({preventDefault(){},target:setup});await settle();
 assert.match(get('#firstLoad').innerHTML,/8 in the first load · 9 queued/);
 await click('editInventory');
 on.submit({preventDefault(){},target:setup});await settle();
 on.submit({preventDefault(){},target:setup});await settle();
 assert.equal((main.innerHTML.match(/class="replay-row"/g)||[]).length,8);
 assert.ok(!dialog.open);
 await click('guideTrays');
 for(let bay=1;bay<=8;bay++){
  assert.match(main.innerHTML,new RegExp('Load this drive</div><h3>Bay '+bay+' '));
  assert.equal((main.innerHTML.match(/>Tray open</g)||[]).length,1);
  await click('insertOne');
  if(bay===3||bay===8){
   assert.ok(dialog.open);
   assert.match(dialog.innerHTML,new RegExp('Bay '+bay+' '));
   assert.match(dialog.innerHTML,/Eject and replace disc/);
   if(bay===3){
    await click('replaceDisc');
    assert.ok(!dialog.open);
    assert.match(main.innerHTML,/Load this drive<\/div><h3>Bay 3 /);
    await click('insertOne');
    assert.ok(dialog.open);
    assert.match(dialog.innerHTML,/Is this Season 1, Disc 3/);
   }
   await confirm(bay===3?'S1D3':'S3D1');
  }else assert.ok(!dialog.open);
 }
 assert.match(main.innerHTML,/8 of 8 identified/);
 assert.doesNotMatch(main.innerHTML,/>Tray open</);
 await click('replayAgain');await click('guideTrays');await click('stopGuide');
 assert.doesNotMatch(main.innerHTML,/>Tray open</);
 await click('readExample');
 assert.match(main.innerHTML,/6 by label/);
 assert.ok(dialog.open);
 assert.match(dialog.innerHTML,/Is this Season 1, Disc 3\?/);
 assert.match(dialog.innerHTML,/Bay 3 \(sr3\)/);
 assert.match(dialog.innerHTML,/value="Season 1, Disc 3"/);
 await confirm('S02D01');
 assert.match(get('#confirm-error').textContent,/already/);
 await confirm('Season 1, Disc 3');
 assert.match(dialog.innerHTML,/Is this Season 3, Disc 1\?/);
 assert.match(dialog.innerHTML,/Bay 8 \(sr6\)/);
 await click('close');
 assert.ok(!dialog.open);
 await click('askExample','8');
 assert.ok(dialog.open);
 await confirm('S03D01');
 assert.ok(!dialog.open);
 assert.match(main.innerHTML,/6 by label · 2 by you/);
 assert.match(main.innerHTML,/8 of 8 identified/);
 await click('replayAgain');await click('readExample');
 await confirm('S03D01');
 assert.match(dialog.innerHTML,/Bay 8 \(sr6\)/);
 assert.match(dialog.innerHTML,/Is this Season 1, Disc 3\?/);
 await confirm('S01D03');
 assert.match(main.innerHTML,/8 of 8 identified/);
 await click('reset');
 assert.match(main.innerHTML,/Name the series/);
 // Swap a display name only. Sorting may change, but the path must remain the same.
 const savedAPI=context.window.armSeriesDemo;
 const custom=await savedAPI('state',{});
 custom.drives[0].name='Top shelf & left';
 const demoIndex=scripts.findIndex(s=>s[1].includes('const main = '));
 const named=vm.createContext({document,FormData,setTimeout:()=>0,clearTimeout:()=>{},window:{
  armSeriesExample:context.window.armSeriesExample,
  armSeriesDemo:async(op,p)=>op==='state'?custom:savedAPI(op,p)
 }});
 vm.runInContext(scripts[demoIndex][1],named);
 await settle();await click('useExample');await click('load');
 assert.match(main.innerHTML,/Top shelf &amp; left \(sr1\)/);
 console.log('Passed setup, custom names, drive order, sequential trays, eight-bay replay, confirmation and reset.');
})().catch(error=>{console.error(error);process.exitCode=1;});
