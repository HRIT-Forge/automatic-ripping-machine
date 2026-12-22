"use strict";
(() => {
const $ = s => document.querySelector(s), $$ = s => Array.from(document.querySelectorAll(s));
const main = $('#main'), modal = $('#dialog'), demo = window.armSeriesDemo;
const h = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const pad = n => String(n).padStart(2,'0');
const deviceId = path => String(path||'').split('/').pop();
const driveInfo = path => data.drives.find(d=>d.path===path);
const bayPrefix = /^Bay\s+(\d{1,3})\b\s*(?:[·:-]\s*)?/i;
const bayNumber = path => Number(driveInfo(path)?.name?.match(bayPrefix)?.[1])||0;
const bayOrder = (a,b) => (bayNumber(a)||1000)-(bayNumber(b)||1000);
const friendly = path => {
 const name=driveInfo(path)?.name?.trim();
 return name&&name!==path?name:deviceId(path);
};
const badge = path => bayNumber(path)?'Bay '+bayNumber(path):friendly(path);
const drive = path => {
 const tail=bayNumber(path)?friendly(path).replace(bayPrefix,'').trim():'';
 return (badge(path)===deviceId(path)?deviceId(path):badge(path)+' ('+deviceId(path)+')')+(tail?' · '+tail:'');
};
const duration = n => n ? Math.floor(Math.round(n)/60)+':'+pad(Math.round(n)%60) : '—';
const discName = d => 'Season '+d.s+' · Disc '+d.d;
const status = {insert:'Insert disc',confirming:'Confirm disc',replacing:'Ejecting disc',checking:'Checking',ripping:'Ripping',verifying:'Verifying',publishing:'Saving',review:'Review',blocked:'Check disc',verified:'Complete',partial:'Saved with gaps',queued:'Queued',idle:'Available'};
const tag = state => '<span class="tag '+state+'">'+({verified:'✓ ',blocked:'! ',review:'? ',partial:'! '}[state]||'')+status[state]+'</span>';
const btn = (action,label,cls='',attr='') => '<button type="button" class="'+cls+'" data-action="'+action+'" '+attr+'>'+label+'</button>';
const field = (label,name,v,min=0,max=9999) => '<label>'+label+'<input name="'+name+'" type="number" min="'+min+'" max="'+max+'" required value="'+h(v)+'"></label>';
const number = f => f.skip?'Skipped':f.unresolved?'Unassigned':f.a ? 'S'+pad(f.s)+'E'+pad(f.a)+(f.b>f.a?'-E'+pad(f.b):'') : 'Extra';
const mapping = f => f.skip?'SKIP':f.unresolved?'':f.a?String(f.a)+(f.b>f.a?'-'+f.b:''):'X';
let data = {history:[],drives:[]}, active = null, selected = 0, page = 'board', timer, busy = false;
const inspectionState=new Map();
let soundOn=false,soundContext=null;
let renameTargets=null;
let pack, packKey, dirty = false, last = '', inFlight = 0;
const current = () => active?.discs.find(d=>d.id===selected);
const tracked = d => ['insert','confirming','replacing','checking','ripping','verifying','publishing','blocked'].includes(d.state);
function message(text,error=false){
 const dialogError=$('#dialog-error');
 if(error&&modal.open&&dialogError){dialogError.textContent=text;dialogError.hidden=false;}
 const alert = $('#alert');alert.textContent=text;alert.hidden=false;alert.className=error?'error':'';
 clearTimeout(timer);timer=setTimeout(()=>alert.hidden=true,error?9000:3800);
}
async function api(op,args={}){
 if(demo) return demo(op,args);
 const config = {cache:'no-store',credentials:'same-origin'};
 let path = '/series/state'+(args.id?'?id='+encodeURIComponent(args.id):'');
 if(op!=='state'){
  path='/series/action';config.method='POST';
  config.headers={'Content-Type':'application/json','X-CSRFToken':$('meta[name=csrf-token]').content};
  config.body=JSON.stringify({op,...args});
 }
 const response = await fetch(path,config);
 if(!response.headers.get('content-type')?.includes('application/json')) throw Error('ARM session expired or unavailable. Reload the page.');
 const result = await response.json();
 if(!response.ok||result.error) throw Error(result.error||'Unable to connect to ARM.');
 return result;
}
function signal(good){
 $('#signal').textContent=good?(demo?'Demo drives':'ARM connected'):'Connection lost';
 $('#signal').className=good?'good':'bad';
}
function view(result,focus=0){
 data=result;active=data.current;last=JSON.stringify(result);
 if(result.development){
  document.title='DEV | Series | ARM';
  $('#demo-banner').hidden=false;
  $('#demo-banner').textContent='SERIES DEV · Separate development instance';
 }
 if(!active){landing();return;}
 page='board';dirty=false;renameTargets=null;
 selected=focus||active.discs.find(d=>d.state==='blocked')?.id||active.discs.find(d=>d.state==='review')?.id||
    active.discs.find(tracked)?.id||active.discs[0].id;
 board();
}
async function poll(){
 if(busy||page!=='board'||modal.open||document.hidden||demo && active)return;
 const req=++inFlight;
 try{
  const fresh=await api('state',{id:active?.id});
  if(req!==inFlight||busy||page!=='board')return;
  signal(true);
  if(JSON.stringify(fresh)===last){continueGuide();return;}
  if(renameTargets || dirty && current()?.state==='review'){
    const next=fresh.current?.discs.find(x=>x.id===selected);
    const unchanged=!renameTargets||JSON.stringify(next?.files.map(f=>f.target))===JSON.stringify(renameTargets);
    if(next&&next.job===current().job&&next.state===current().state&&unchanged){
       data=fresh;active=fresh.current;last=JSON.stringify(fresh);board(true);continueGuide();return;
    }
  }
  const newlyReady=fresh.current?.discs.filter(d=>['review','verified'].includes(d.state)&&active?.discs.find(old=>old.id===d.id)?.state!==d.state)||[];
  if(renameTargets)message('Saved disc changed elsewhere. Reloaded its current assignments.',true);
  view(fresh,selected);
  if(soundOn&&soundContext&&newlyReady.length){const tone=soundContext.createOscillator(),gain=soundContext.createGain();gain.gain.value=.08;tone.connect(gain);gain.connect(soundContext.destination);tone.start();tone.stop(soundContext.currentTime+.15);}
  continueGuide();
 }catch(err){guideOwner=null;signal(false);if(!active)main.innerHTML='<div class="box blank">'+h(err.message)+' '+btn('refresh','Retry')+'</div>';}
}
let details={query:'',year:'',total:'',seasonCount:'',media:'any'};
const steps=step=>'<ol class="steps">'+['Series','Inventory','Drives','Load'].map((name,i)=>'<li '+(i+1===step?'aria-current="step"':'')+' class="'+(i+1<step?'past':'')+'"><span>'+(i+1)+'</span>'+name+'</li>').join('')+'</ol>';
const optional=(label,name,value,min,max,placeholder='Optional')=>'<label>'+label+'<input name="'+name+'" type="number" min="'+min+'" max="'+max+'" placeholder="'+placeholder+'" value="'+h(value??'')+'"></label>';
function landing(clear=false){
 page='search';dirty=false;
 if(clear)details={query:'',year:'',total:'',seasonCount:'',media:'any'};
 main.innerHTML='<section class="box setup">'+steps(1)+'<h1>Name the series that you are ripping?</h1>'+
 '<p class="intro">Start with the title. Details from your box set help narrow down the edition and plan the loading order.</p>'+
 '<form id="search"><div class="fields title-field"><label>Series name<input name="query" placeholder="e.g. Taxi" required maxlength="90" value="'+h(details.query)+'"></label></div>'+
 '<div class="fields metadata">'+optional('Premiere year','year',details.year,1800,2200)+optional('Seasons in set','seasonCount',details.seasonCount,1,300)+optional('Total discs in set','total',details.total,1,300)+
 '<label>Format<select name="media">'+[['any','Mixed / unknown'],['dvd','DVD'],['bd','Blu-ray']].map(([v,t])=>'<option value="'+v+'" '+(details.media===v?'selected':'')+'>'+t+'</option>').join('')+'</select></label></div>'+
 '<p class="sub">Count every disc in the box. You can load a few at a time.</p>'+
 '<div class="actions">'+btn('manual','Plan manually')+'<button type="submit" class="primary">Find editions</button></div></form>'+
 '<div id="results" aria-live="polite"></div>'+
 (window.armSeriesExample?'<div class="hint example"><span><b>Taxi · 1978</b><br>17 DVDs · 8 recorded bay labels</span>'+btn('useExample','Use Taxi example','small')+'</div>':'')+
 (active?btn('back','Return to session','quiet'):'')+'</section>';
 $('#search input').focus();
}
function readDetails(){
 const form=$('#search');
 if(!form.reportValidity())return false;
 details=Object.fromEntries(new FormData(form));
 details.query=details.query.trim();
 if(!details.query)throw Error('Enter the series name.');
 return true;
}
function rankEdition(x){
 let score=0;
 if(details.year&&x.year)score+=String(x.year)===details.year?4:-4;
 if(details.total&&x.count)score+=Number(details.total)===Number(x.count)?8:-8;
 if(details.media!=='any'&&x.edition){
  const dvd=/\bdvd\b/i.test(x.edition),bd=/blu[ -]?ray|\bbd\b/i.test(x.edition);
  if(dvd!==bd)score+=(details.media==='dvd'?dvd:bd)?2:-2;
 }
 return score;
}
function references(items=[]){
 return items.length?'<div class="sources">'+items.map(item=>'<a target="_blank" rel="noopener noreferrer" href="'+h(item.url)+'">'+
  h(item.title)+(item.sets||[]).map(x=>' · '+h(x.discs)+' discs · '+h(x.episodes)+' episodes').join('')+' ↗</a>').join('')+'</div>':'';
}
async function search(){
 if(!readDetails())return;
 const query=details.query;
 $('#results').innerHTML='<div class="hint">Checking disc editions and episode guides.</div>';
 const result=await api('search',{query});
 if(page!=='search'||$('#search input').value.trim()!==query)return;
 result.results.sort((a,b)=>rankEdition(b)-rankEdition(a));
 $('#results').innerHTML=result.warnings.map(w=>'<p class="hint">'+h(w)+'</p>').join('')+
 references((result.references||[]).map(r=>({...r,title:(r.site||'Wikipedia')+' · '+r.title})))+
 (result.results.length?'<h3>Choose a release or guide</h3>':'<p class="hint">No matching series found. You can plan manually.</p>')+
 result.results.map(x=>{
  const count=x.count&&details.total?(Number(x.count)===Number(details.total)?' · Disc count matches':' · Different disc count'):'';
  return btn('load','<span><b>'+h(x.title)+' '+h(x.year)+'</b><small>'+h(x.edition)+(x.count?' · '+x.count+' discs':'')+count+'</small></span><span class="tag '+(x.provider==='disc'?'verified':'review')+'">'+(x.provider==='disc'?'Disc map':'Disc order')+'</span>','option','data-key="'+h(x.key)+'"');
 }).join('');
}
function advisorPanel(){
 return '<details class="advisor"><summary>Optional AI assistance · '+(data.ai?'Available':'Off')+'</summary>'+
 (data.ai?'<p class="sub">Estimate blank disc counts across the full set. Check the numbers before applying. OpenAI API usage may incur charges.</p>'+
 btn('reviewAI','Review what will be sent','small')+'<div id="estimate"></div>':
 '<p class="sub">'+(demo?'This offline preview makes no API requests. ':'')+'To enable suggestions, the server owner can mount their OpenAI key at <code>/run/secrets/arm_series_openai_key</code> and set <code>ARM_SERIES_AI_ENABLED=1</code>. Catalog lookup and manual planning work independently.</p>')+'</details>';
}
let disclosure,proposal;
function advisorInput(){
 const seasons=$$('.season').map(row=>{
  const season=Number(row.querySelector('[name=s]').value);
  return {season,episodes:Object.keys(pack.guide?.[season]||{}).length,discs:Number(row.querySelector('[name=count]').value)};
 });
 return {series:pack.title,year:Number(pack.year)||null,total:Number(details.total),seasons};
}
function reviewAI(){
 if(!data.ai)return;
 disclosure=advisorInput();
 if(!disclosure.total||!disclosure.seasons.some(r=>!r.discs))throw Error('Enter the full disc count and leave at least one season count blank.');
 showDialog('Review the OpenAI request','<p>Only the following series details will be sent. Zero means unknown. API charges may apply.</p>'+
  '<pre class="disclosure">'+h(JSON.stringify(disclosure,null,2))+'</pre><div class="actions">'+btn('close','Cancel')+
  btn('askAI','Send for an estimate','primary')+'</div>');
}
function showEstimate(){
 if(!proposal||!$('#estimate'))return;
 $('#estimate').innerHTML='<div class="hint">AI estimate · '+proposal.map((n,i)=>'S'+pad(disclosure.seasons[i].season)+' · '+h(n)+' discs').join(' / ')+
  '</div>'+btn('applyAI','Fill blank counts','small');
}
function seasonFields(s=1,count=''){
 return '<div class="fields season">'+field('Season','s',s,0,999)+field('First disc','disc',1,1,999)+
 optional('Disc count','count',count,0,100,'Skip')+field('First episode','start',1,1)+
 optional('Episodes / disc','per','',1,100,'Unknown')+btn('remove','×','small','aria-label="Remove season"')+'</div>';
}
function configure(){
 page='setup';
 const exact=pack.provider==='disc',seasons=Object.keys(pack.guide||{}).map(Number).sort((a,b)=>a-b);
 let selection='';
 if(exact){
  const groups=[...new Set(pack.discs.map(d=>d.s))];
  selection='<p class="sub">Uncheck discs you already have. The selected edition supplies the sequence.</p>'+groups.map(s=>'<details '+(groups.length===1?'open':'')+'><summary>Season '+s+' · '+pack.discs.filter(d=>d.s===s).length+' discs</summary><div class="buttons">'+btn('toggleSeason','Toggle season','small','data-s="'+s+'"')+pack.discs.filter(d=>d.s===s).map(d=>'<label class="check"><input type="checkbox" checked name="selection" value="'+d.s+'.'+d.d+'" data-s="'+s+'">Disc '+d.d+'</label>').join('')+'</div></details>').join('');
 }else{
  const n=Number(details.seasonCount)||pack.layout?.length||seasons.length||1;
  const rows=Array.from({length:n},(_,i)=>seasonFields(seasons[i]??i+1,pack.layout?.[i]??(n===1&&+details.total<=100?details.total:''))).join('');
  selection='<p class="sub">Enter how many discs to include in each season. Leave a count blank to skip it. Add a row to start partway through a season.</p>'+
  (pack.layout?'<p class="hint">Suggested layout for your 17 DVDs. Bays 1–8 cover seasons 1 and 2 and the first disc of season 3. Check the remaining counts against the packaging.</p>':'')+
  (seasons.length?'<p class="hint">Aired episodes · '+seasons.map(s=>'S'+pad(s)+' ('+Object.keys(pack.guide[s]).length+')').join(' · ')+'</p>':'')+
  (pack.episodeCounts?'<p class="hint">'+pack.episodeCounts.reduce((a,b)=>a+b,0)+' episodes · '+pack.episodeCounts.map((n,i)=>'S'+pad(i+1)+' ('+n+')').join(' · ')+'</p>':'')+
  (pack.orderNote?'<p class="message review">'+h(pack.orderNote)+'</p>':'')+references(pack.references)+
  '<div id="seasons">'+rows+'</div>'+btn('addSeason','+ Add row','small')+
  '<p class="sub">Episodes per disc is optional. If it varies, leave it blank to review episode numbers after the scan.</p>'+advisorPanel();
 }
 main.innerHTML='<section class="box setup"><div id="stepper">'+steps(2)+'</div><div class="eyebrow">'+h(pack.title)+' '+h(pack.year||'')+'</div>'+
 '<form id="setup"><section id="inventory"><h2>Plan the disc order</h2>'+selection+
 '<div id="countHint" class="hint" aria-live="polite"></div><div class="actions">'+btn('search','Back')+'<button class="primary">Choose drives</button></div></section>'+
 '<section id="chooseDrives" hidden><h2>Choose the drives</h2><p class="sub">Leave a bay unchecked to keep it free. Load discs when prompted.</p><div class="buttons bay-picks">'+
 ([...data.drives].sort((a,b)=>bayOrder(a.path,b.path)).map(d=>{
  const unavailable=d.busy||details.media==='bd'&&!d.bd;
  const format=/\b(?:dvd|blu-ray)\b/i.test(d.name||'')?'':d.bd?' · Blu-ray':' · DVD';
  return '<label class="check" title="'+h(d.name)+'"><input name="drives" type="checkbox" value="'+h(d.path)+'" '+(unavailable?'disabled':'checked')+'>'+h(drive(d.path))+format+(d.offline?' · offline':d.busy?' · busy':'')+'</label>';
 }).join('')||'<p>No automatic drives found. Check ARM settings.</p>')+
 '</div><div id="firstLoad" aria-live="polite"></div><p class="sub">One folder per show · Extras in Featurettes · Minimum length '+h(data.minimum)+'s</p>'+
 '<div class="actions">'+btn('editInventory','Back')+'<button class="primary">'+(demo?'Preview loading plan':'Start series')+'</button></div></section></form></section>';
 updateCounts();
}
function getSetup(form){
 const fields=new FormData(form);
 return {key:packKey,title:pack.title,year:pack.year,total:details.total,seasonCount:details.seasonCount,media:details.media,
  selection:fields.getAll('selection'),drives:fields.getAll('drives'),
  seasons:$$('.season').map(row=>Object.fromEntries([...row.querySelectorAll('input')].map(i=>[i.name,i.value===''?null:Number(i.value)]))).filter(x=>x.count>0).sort((a,b)=>a.s-b.s||a.disc-b.disc)};
}
function orderFor(x){
 if(pack.provider==='disc')return pack.discs.filter(d=>x.selection.includes(d.s+'.'+d.d));
 return x.seasons.flatMap(r=>Array.from({length:Math.min(r.count,100)},(_,i)=>({s:r.s,d:r.disc+i})));
}
function checkOrder(x,order){
 const n=order.length;
 if(!n)return 'Include at least one disc to continue.';
 if(n>300||order.some(d=>d.d>999))return 'Check the disc counts and starting disc numbers.';
 if(new Set(order.map(d=>d.s+'.'+d.d)).size!==n)return 'Two rows request the same season and disc. Adjust the first disc or count.';
 if(x.total&&n>+x.total)return 'The plan includes more discs than the full set.';
 if(x.seasonCount&&new Set(order.filter(d=>d.s).map(d=>d.s)).size>+x.seasonCount)return 'The plan includes more seasons than the set.';
 return '';
}
function firstAssignments(request,order){
 const free=[...request.drives];
 const needsBD=d=>{
  const fmt=String(d.format||'').toLowerCase().replace(/[^a-z0-9]/g,'');
  return fmt.includes('bluray')||/^(bd|uhd)/.test(fmt)||(!fmt.startsWith('dvd')&&request.media==='bd');
 };
 if(order.some(needsBD)){
  if(!free.some(p=>driveInfo(p)?.bd))return null;
  free.sort((a,b)=>Number(!!driveInfo(a)?.bd)-Number(!!driveInfo(b)?.bd));
 }
 const assignments=[];
 for(const disc of order){
  const i=free.findIndex(p=>!needsBD(disc)||driveInfo(p)?.bd);
  if(i>=0)assignments.push({path:free.splice(i,1)[0],disc});
 }
 return assignments;
}
function updateCounts(){
 const x=getSetup($('#setup')),order=orderFor(x),n=order.length,err=checkOrder(x,order),remaining=Number(x.total)-n;
 $('#countHint').textContent=err||n+(x.total?' of '+x.total:'')+' discs planned'+(remaining>0?' · '+remaining+' outside this session':'');
 if(page!=='drives')return;
 const selected=firstAssignments(x,order);
 if(!selected){$('#firstLoad').textContent='Select an available Blu-ray drive for this set.';return;}
 const waiting=n-selected.length,next=order.find(d=>!selected.some(row=>row.disc===d));
 $('#firstLoad').innerHTML='<div class="hint">'+n+' planned · '+selected.length+' in the first load · '+waiting+' queued'+(remaining>0?' · '+remaining+' outside this session':'')+'</div>'+
 selected.map(({path,disc})=>'<div class="first-load"><b>'+h(badge(path))+'</b><span>'+discName(disc)+'</span><small>'+h(deviceId(path))+'</small></div>').join('')+
 (next&&selected.length?'<p class="sub">Next up when a compatible drive is free · '+discName(next)+'</p>':'');
}
function setupStep(drives){
 page=drives?'drives':'setup';$('#inventory').hidden=drives;$('#chooseDrives').hidden=!drives;
 $('#stepper').innerHTML=steps(drives?3:2);updateCounts();
 main.scrollIntoView({block:'start'});
}
const deferred=new Set();
let promptDisc=null;
const promptKey=d=>[active.id,d.id,d.job,d.s,d.d].join('/');
function nextPrompt(requested){
 if(page!=='board'||!active?.active||modal.open||document.hidden)return;
 const gaps=active.discs.filter(d=>d.state==='confirming').sort((a,b)=>bayOrder(a.drive,b.drive));
 const d=requested||gaps.find(x=>!deferred.has(promptKey(x)));
 if(!d||d.state!=='confirming')return;
 promptDisc={id:active.id,disc:d.id,job:d.job,drive:d.drive,s:d.s,d:d.d};
 const expected='Season '+d.s+', Disc '+d.d;
 showDialog('Is this '+expected+'?', '<form id="confirm-disc">'+
  '<p><b>'+h(active.title)+' · '+h(drive(d.drive))+'</b><br>Original label <code>'+h(d.label||'No label')+'</code></p>'+
  '<p>'+h(d.evidence||'Check the printed disc.')+'</p>'+
  '<div class="fields"><label>Season and disc<input name="position" required maxlength="80" autocomplete="off" value="'+expected+'"></label></div>'+
  '<small>Edit the assignment or press Enter to confirm. Other drives can continue.'+(demo?'':' Unanswered requests time out after 30 minutes by default.')+'</small>'+
  '<p role="alert" id="confirm-error" hidden></p>'+
  '<div class="actions">'+btn('close','Later','quiet')+btn('replaceDisc','Eject and replace disc','quiet')+'<button type="submit" class="primary">Confirm</button></div>'+
  (gaps.length>1?'<small>'+gaps.length+' bays need confirmation</small>':'')+'</form>');
 const input=$('#confirm-disc input');input.focus();input.select();
}
function later(){
 if(promptDisc){
  deferred.add([promptDisc.id,promptDisc.disc,promptDisc.job,promptDisc.s,promptDisc.d].join('/'));
  promptDisc=null;
 }
 modal.close();nextPrompt();
}
modal.addEventListener('cancel',e=>{e.preventDefault();if(!busy)later();});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!busy)nextPrompt();});
let guideOwner=null;
function loadingDisc(){
 return active.loading?active.discs.find(d=>d.id===active.loading.queue[0]):active.discs.find(d=>d.state==='insert');
}
function loadingPanel(){
 if(!active.active||demo&&!active.replay)return '';
 const d=loadingDisc(),run=active.loading;
 if(!d)return '';
 const open=run?.tray;
 const text=d.state==='confirming'?'Confirm the disc in':d.state==='checking'?'Checking the disc in':open?'Load this drive':'Next drive';
 const title=h(drive(d.drive))+' · '+discName(d);
 const hint=d.state==='confirming'?'Check the printed disc before continuing.':open?(demo?'Simulated open tray. Load the recorded label to continue.':
  'Insert the requested disc and close the tray. Wait for ARM to identify it.') :
  'One empty tray opens at a time. The next opens after identification. Keep this page visible.';
 const action=d.state==='confirming'?btn('askExample','Confirm disc','primary','data-disc="'+d.id+'"'):
  d.state==='checking'?'':open?(demo?btn('insertOne','Insert recorded disc','primary'):''):
  btn('guideTrays',run?'Open next tray':(demo?'Simulate guided loading':'Start guided loading'),'primary');
 return '<section class="box load-guide"><div><div class="eyebrow">'+text+'</div><h3>'+title+'</h3><p class="sub">'+hint+'</p></div>'+
  '<div class="buttons">'+action+(run?btn('stopGuide','Stop guiding','small'):'')+'</div></section>';
}
function applyLoadingResult(result){
 if(dirty){data=result;active=data.current;last=JSON.stringify(result);board(true);}
 else view(result,result.current?.loading?.queue[0]||selected);
}
async function openNextTray(d=loadingDisc(),switchGuide=false){
 if(!d||d.state!=='insert'||document.hidden||modal.open)return;
 guideOwner=null;
 const result=await api('open_next',{id:active.id,run:active.loading?.run,switch:switchGuide,disc:d.id,s:d.s,d:d.d,attempt:d.attempts?.length||0});
 guideOwner=result.current.loading?.run;
 applyLoadingResult(result);
}
function continueGuide(){
 if(!guideOwner||page!=='board'||!active?.active||active.loading?.run!==guideOwner||active.loading.tray||
    document.hidden||modal.open||busy||loadingDisc()?.state!=='insert')return;
 task(openNextTray);
}
function replayBoard(){
 const discs=active.discs.filter(d=>d.drive).sort((a,b)=>bayOrder(a.drive,b.drive));
 const count=kind=>discs.filter(d=>d.source===kind).length;
 const waiting=discs.filter(d=>d.state==='confirming').length;
 const ready=count('label')+count('user');
 const mainButton=active.loaded||active.loading?btn('replayAgain','Show loading plan','small'):btn('readExample','Read all 8 labels','small');
 main.innerHTML=steps(4)+'<div class="hero"><div><div class="eyebrow">Guided loading · DVD · '+active.discs.length+' planned · '+(active.discs.length-discs.length)+' queued</div>'+
  '<h1>'+h(active.title)+' <span class="year">'+h(active.year)+'</span></h1>'+
  '<p class="sub">'+(active.loaded?'Each answer applies to one bay. Use Later to leave a disc pending.':'Try one tray at a time or read all eight recorded labels together.')+'</p></div>'+
  '<div class="progress"><div class="row"><strong>'+ready+' of '+discs.length+' identified</strong>'+mainButton+'</div>'+
  '<div class="track"><i style="width:'+100*ready/discs.length+'%"></i></div>'+
  '<div class="row muted"><span>'+count('label')+' by label · '+count('user')+' by you</span><span>'+waiting+' pending</span></div></div></div>'+
  loadingPanel()+'<section class="box"><div class="panelhead"><h2>Drive assignments</h2>'+btn('reset','Start over','quiet small')+'</div>'+
  discs.map(d=>'<div class="replay-row"><div><b>'+h(badge(d.drive))+'</b><small>'+h(deviceId(d.drive))+'</small></div>'+
   '<div><b>'+discName(d)+'</b><small>'+h(driveInfo(d.drive).name.replace(bayPrefix,''))+'</small></div>'+
   '<div><small>'+(active.loaded?'Original volume label':'Volume label')+'</small><code>'+h(d.label||'Awaiting disc')+'</code></div>'+
   '<div>'+(d.state==='insert'?(active.loading?.tray&&loadingDisc()===d?'<span class="tag checking">Tray open</span>':'<span class="tag queued">Waiting</span>'):d.state==='confirming'?btn('askExample','Confirm disc','primary small','data-disc="'+d.id+'"'):
    '<span class="tag '+(active.loaded?'verified':'insert')+'"><i class="dot"></i>'+(active.loaded?(d.source==='user'?'Confirmed by you':'Label matched'):'Insert disc')+'</span>')+'</div></div>').join('')+
  '<div class="note">'+(ready===discs.length?'All eight loaded positions are accounted for. Episode names and track order still require a title scan.':'The requested position stays with the bay unless you edit it. The original volume label is preserved.')+'</div></section>'+
  (active.discs.length>discs.length?'<details class="box upcoming" data-inspection="'+h(active.id)+'/upcoming"><summary>Upcoming discs · '+(active.discs.length-discs.length)+'</summary>'+active.discs.filter(d=>!d.drive).map(d=>'<p>'+discName(d)+'</p>').join('')+'</details>':'');
 restoreExpanded();
 nextPrompt();
}
function rememberExpanded(){
 for(const el of $$('details[data-inspection]'))inspectionState.set(el.dataset.inspection,el.open);
}
function restoreExpanded(){
 for(const el of $$('details[data-inspection]'))if(inspectionState.has(el.dataset.inspection))el.open=inspectionState.get(el.dataset.inspection);
}
function board(keep=false){
 rememberExpanded();
 if(active.replay){replayBoard();return;}
 const discs=active.discs, done=discs.filter(d=>['verified','partial'].includes(d.state)), pending=discs.filter(d=>d.state==='review');
 const total=done.reduce((sum,d)=>sum+d.files.reduce((n,f)=>n+(!f.skip&&f.a?1+f.b-f.a:0),0),0);
 const extras=done.reduce((sum,d)=>sum+d.files.filter(f=>!f.skip&&!f.a).length,0);
 const completed=done.length===discs.length;
 let lastS=-1;
 const previous=keep?$('#detail'):null;
 if(previous)previous.remove();
 main.innerHTML='<div class="hero"><div><div class="eyebrow">'+(completed?(discs.some(d=>d.state==='partial')?'Finished · manual follow-up needed':'Series complete'):active.active?'Series in progress':'Paused session')+'</div>'+
 '<h1>'+h(active.title)+' <span class="year">'+h(active.year)+'</span></h1><p class="sub">'+h(active.edition)+
 ' · '+active.drives.length+' drive'+(active.drives.length===1?'':'s')+(active.url?' · <a href="'+h(active.url)+'" target="_blank" rel="noopener">View source ↗</a>':'')+'</p></div>'+
 '<div class="progress"><div class="row"><strong>'+done.length+' of '+discs.length+' discs processed</strong>'+
 (completed?tag(discs.some(d=>d.state==='partial')?'partial':'verified'):btn(active.active?'pause':'resume',active.active?'Pause':'Resume','small'))+'</div>'+
 '<div class="track"><i style="width:'+100*done.length/discs.length+'%"></i></div><div class="row muted"><span>'+total+' episodes · '+extras+' extras</span>'+
 (pending.length?btn('review',pending.length+' to review →','quiet small review'):'<span>'+Math.round(done.length*100/discs.length)+'%</span>')+'</div></div></div>'+
 nextAction()+'<p><a class="manual-report" href="/series/report?id='+encodeURIComponent(active.id)+'">Download manual follow-up report (CSV)</a></p>'+(active.loading?loadingPanel():'')+'<section class="box queue"><div class="row"><h3>Disc queue</h3><div class="stats muted">'+
 [['ripping','↻ Ripping'],['checking','… Scanning'],['verified','✓ Complete'],['review','? Review'],['blocked','! Needs attention']].map(([s,t])=>'<span class="cell">'+t+'</span>').join('')+'</div></div>'+
 '<div class="strip">'+discs.map(d=>{const season=lastS===d.s?'':'<b>S'+pad(d.s)+' · '+discs.filter(x=>x.s===d.s&&x.state==='verified').length+'/'+discs.filter(x=>x.s===d.s).length+'</b>';lastS=d.s;
 return season+btn('select',({verified:'✓ ',blocked:'! ',review:'? ',partial:'! '}[d.state]||'')+pad(d.d),d.state+(selected===d.id?' selected':''),'data-disc="'+d.id+'" aria-label="'+discName(d)+' '+status[d.state]+'" title="'+discName(d)+' · '+status[d.state]+'"');}).join('')+'</div></section>'+
 '<div class="grid"><details class="box bay-details" data-inspection="'+h(active.id)+'/bays"><summary>All '+active.drives.length+' bays in this session</summary>'+
 [...active.drives].sort(bayOrder).map(path=>{
  let d=discs.find(t=>t.drive===path&&tracked(t));
  const last=discs.filter(t=>t.drive===path).at(-1);
  const name=driveInfo(path)?.name||path;
  const detailName=name.replace(bayPrefix,'');
  const subtitle=d?(d.label||d.probe||detailName):(last?'Last · '+discName(last):detailName);
  const summary=bayNumber(path)?[deviceId(path),subtitle].filter(Boolean).join(' · '):subtitle;
  const chip=bayNumber(path)?badge(path):deviceId(path);
  const prefix=!bayNumber(path)&&friendly(path)!==deviceId(path)?h(friendly(path))+' · ':'';
  return btn('select','<span class="device">'+h(chip)+'</span><span><b>'+prefix+(d?(d.state==='insert'?'Insert ':'')+discName(d):'No disc requested')+'</b><small title="'+h(name)+'">'+h(summary)+'</small></span>'+
      tag(active.active&&d?d.state:'idle'),'drive '+(d?.id===selected?'selected':''),'data-disc="'+(d?.id||last?.id||0)+'" '+(!d&&!last?'disabled':''));
 }).join('')+'<div class="note">'+(active.active?'Follow the drive prompts. Select any disc above to inspect its label and file names.':'Drives are available for normal ARM jobs.')+'</div></details><section id="detail" class="box"></section></div>';
 const strip=$('.strip'), chip=$('.strip .selected');
 if(chip)strip.scrollLeft=Math.max(0,chip.offsetLeft-strip.offsetLeft-strip.clientWidth/2);
 if(previous)$('#detail').replaceWith(previous);else detail();
 restoreExpanded();
 nextPrompt();
}
function problemSummary(d){
 if(/database is locked|Session[.]rollback|transaction has been rolled back/i.test(d.reason||''))return 'ARM could not update its job database because another operation held a write lock. This is an application error, not a disc-read failure. Once the bay is idle, retry the disc. Existing RAW files are kept.';
 const files=(d.files||[]).filter(f=>!f.skip),missing=files.filter(f=>f.progress?.status==='missing');
 const bad=files.filter(f=>f.progress?.status==='partial');
 if(missing.length||bad.length)return [missing.length?missing.length+' of '+files.length+' required files were not written ('+missing.map(f=>f.name).join(', ')+').':'',bad.length?bad.length+' files failed checks ('+bad.map(f=>f.name).join(', ')+').':'','Recheck the saved files or re-rip. All RAW files are kept.'].filter(Boolean).join(' ');
 return d.check_summary||(/^Check RAW[.]/.test(d.reason||'')?'The previous file check failed. Recheck saved files to exclude Play All and update the result. All RAW files are kept.':d.reason)||'This disc needs attention. All RAW files are kept.';
}
function nextAction(){
 const problem=active.discs.find(d=>d.state==='blocked'||(d.state==='insert'&&d.attempts?.length)),load=loadingDisc();
 const ready=active.discs.find(d=>d.state==='review');
 const primary=problem||ready;
 return '<section class="box next-action"><div><h2>Next action</h2>'+
  (primary?'<p>'+h(badge(primary.drive)+' · '+discName(primary)+(problem?' needs attention':' is ready to review'))+'</p>'+btn('select',problem?'Resolve problem':'Review episodes','primary','data-disc="'+primary.id+'"'):'<p>'+(load?'Ready for the next disc.':'No action needed.')+'</p>')+
  (load&&!active.loading?'<p class="next-load">Load next: <b>'+h(badge(load.drive)+' · '+discName(load))+'</b></p>'+btn('guideTrays','Open '+h(badge(load.drive)),primary?'small':'primary'):'')+'</div>'+btn('sound',soundOn?'Sound on':'Sound off','quiet small')+'</section>';
}
function episodeEditor(d,f,i,renaming=false){
 const shown=f.suggestion&&!f.skip?{...f,...f.suggestion,unresolved:false}:f;
 const guide=active.guide?.[f.s??d.s]||{},value=mapping(shown),locked=!!f.check_error;
 const options=Object.entries(guide).map(([n,title])=>'<option value="'+n+'" '+(value===n?'selected':'')+'>'+h('E'+pad(n)+' · '+title)+'</option>').join('');
 return '<div class="episode-editor"><label>Episode<select class="episode-choice" data-i="'+i+'" '+(f.skip||locked?'disabled':'')+'><option value="">Choose episode</option>'+options+'</select></label>'+
  '<div class="file-choices">'+(renaming?'':'<label><input type="checkbox" class="exclude-file" data-i="'+i+'" '+(f.skip?'checked':'')+' '+(locked?'disabled':'')+'> Exclude file</label>')+btn('setExtra','Extra',value==='X'?'small primary':'small','data-i="'+i+'" '+(locked?'disabled':''))+'</div>'+
  '<details '+(renaming&&(!options||!guide[value])?'open ':'')+'data-inspection="'+h(active.id+'/'+d.id+'/assignment/'+f.index)+'"><summary>'+(renaming?'Episode number or range':'Advanced assignment')+'</summary><input aria-label="Episode or extra for track '+(i+1)+'" class="mapping" maxlength="9" placeholder="Episode or range" value="'+h(value)+'" '+(locked?'readonly':'')+'><small>Episode range, X for extra'+(renaming?'.':', SKIP to exclude.')+'</small></details></div>';
}
function retryBayOptions(disc){
 const format=String(disc.format||'').toLowerCase().replace(/[^a-z0-9]/g,'');
 const bd=format.includes('bluray')||/^(bd|uhd)/.test(format)||(!format.startsWith('dvd')&&active.media==='bd');
 return data.drives.filter(d=>active.drives.includes(d.path)&&!d.busy&&!d.offline&&(!bd||d.bd)&&
  !active.discs.some(other=>other.id!==disc.id&&other.drive===d.path&&['replacing','confirming','checking','ripping','verifying','publishing','blocked'].includes(other.state)))
  .sort((a,b)=>bayOrder(a.path,b.path)).map(d=>'<option value="'+h(d.path)+'" '+(d.path===disc.drive?'selected':'')+'>'+h(drive(d.path))+(d.path===disc.drive?' · current bay':'')+'</option>').join('');
}
function numberingContext(d){
 if(d.d===1)return '<p class="review-hint">First disc of Season '+h(d.s)+': episode numbering normally starts at E01. Confirm against the disc.</p>';
 const previous=active.discs?.find(x=>x.s===d.s&&x.d===d.d-1);
 if(!previous||!['verified','partial'].includes(previous.state))return '<p class="review-hint">Previous disc (D'+pad(d.d-1)+') has not been saved yet. Its last episode number is not confirmed.</p>';
 const episodes=(previous.files||[]).filter(f=>!f.skip&&f.s===d.s&&f.a>0);
 const last=episodes.reduce((n,f)=>Math.max(n,f.b||f.a),0);
 return '<p class="review-hint">'+(last?'Previous disc (D'+pad(previous.d)+') last saved episode: <b>E'+pad(last)+'</b>.':'Previous disc has no saved episode assignments.')+
  (previous.state==='partial'?' That disc has missing episodes; preserve their numbering gaps.':'')+' Check the assignments below against your disc.</p>';
}
function detail(){
 const d=current();if(!d)return;
 const done=['verified','partial'].includes(d.state),renaming=done&&!!renameTargets;
 const review=d.state==='review'||renaming,blocked=d.state==='blocked';
 const list=d.files||[],included=list.filter(f=>!f.skip);
 let content='';
 if(blocked)content='<p class="message blocked">'+h(problemSummary(d))+'</p><div class="recovery-actions">'+
  btn('recheck','Recheck saved files','primary')+btn('retryMissing','Re-rip missing / failed · keep partials')+
  btn('retry','Re-rip disc · keep partials')+btn('acceptPartial','Skip missing / failed files · review the rest')+btn('openRaw','Open RAW file list','quiet')+'</div>';
 else if(d.state==='insert'&&d.attempts?.length){
  const previous=d.attempts[d.attempts.length-1];
  content='<p class="message blocked">Previous attempt: '+h(problemSummary(previous))+'</p><p class="review-hint">Re-rip pending in '+h(badge(d.drive))+'. Load the disc there, or choose another empty bay below. Previous RAW files are kept.</p><div class="recovery-actions">'+btn('retryMissing','Re-rip missing / failed · choose bay','primary')+btn('retry','Re-rip disc · choose bay')+btn('acceptPartial','Skip missing / failed files · review the rest')+'</div>';
 }
 else if(done&&!renaming)content='<p class="message '+(d.state==='partial'?'review':'verified')+'">'+included.length+' files saved'+(d.state==='partial'?' · some episodes are still missing.':'.')+'</p><ul class="episode-summary">'+included.map(f=>'<li>'+h(number(f)+(f.title?' · '+f.title:''))+'</li>').join('')+'</ul>'+btn('editNames','Rename MKV files');
 else if(d.state==='confirming')content='<p class="message review">Confirm the printed disc label in '+h(badge(d.drive))+'.</p>'+btn('confirmLoad','Confirm disc','primary');
 else if(list.length){
  if(renaming){
   const first=included.find(f=>f.a)?.a;
   content+=numberingContext(d)+'<p class="message review">Rename completed MKVs. Check each current and proposed filename before saving. Excluded files stay unchanged.</p>'+
    (first?'<div class="actions">'+field('First episode','first',first,1)+btn('renumber','Renumber in track order')+'</div>':'')+
    (d.state==='partial'?'<p class="review-hint">Check numbering gaps for missing episodes after renumbering.</p>':'');
  }else if(review)content+=numberingContext(d)+(d.incomplete?'<p class="message blocked">Missing or failed files will be skipped. Keep their episode-number gaps; the manual follow-up report records them.</p>':'')+'<p class="message review">Confirm episode order. Excluded files stay in RAW; they are not extras.</p>'+
   (list.some(f=>f.suggestion)?'<p class="review-hint">Suggestions use the preceding disc and aired episode guide. DVD order may differ.</p>':'');
  content+=list.map((f,i)=>{
   if(renaming&&f.skip)return '<p class="sub">Excluded · '+h(f.name)+'</p>';
   const shown=f.suggestion&&!f.skip?{...f,...f.suggestion,unresolved:false}:f;
   return '<div class="trackrow '+(f.skip?'excluded-row':'')+'" data-i="'+i+'"><div><b id="title'+i+'">'+h(f.missing_episode?.a?'Missing '+number(f.missing_episode)+' · '+(f.missing_episode.title||f.name):shown.title||f.name)+'</b><span class="duration"> · '+duration(f.sec)+'</span>'+
    '<small>'+h(renaming?'Current · '+(f.target||filename(d,f)):f.name)+'</small><small>'+(renaming?'Proposed · ':'')+'<span id="target'+i+'">'+h(f.target||filename(d,shown))+'</span></small>'+episodeProgress(d,f)+
    (f.exclusion_reason?'<small>'+h(f.exclusion_reason)+'</small>':'')+
    (review?'<input aria-label="Extra name '+(i+1)+'" class="etitle" placeholder="Extra title" '+(shown.a||shown.unresolved||f.skip?'hidden':'')+' value="'+h(shown.a?'':shown.title)+'">':'')+'</div>'+
    (review?episodeEditor(d,f,i,renaming):'')+'</div>';
  }).join('');
  if(renaming)content+='<div class="actions">'+btn('saveNames','Save MKV filenames','primary')+btn('cancelNames','Cancel')+'</div>';
  else if(review)content+='<div class="actions">'+btn('approve','Confirm assignments & save','primary')+'<small>Excluded originals stay in RAW.</small></div>';
 }else content='<p class="blank">'+h(d.state==='insert'?'Waiting for '+discName(d)+' in '+badge(d.drive)+'.':'Waiting for the disc scan.')+'</p>';
 if(d.state==='insert'&&!d.attempts?.length)content+='<div class="recovery-actions">'+btn('loadSelected','Load this disc in '+h(badge(d.drive)),'primary')+'</div>';
 $('#detail').innerHTML='<div class="cardhead"><div><h2>'+discName(d)+'</h2><div class="sub">'+h(d.drive?badge(d.drive):'Not assigned to a bay')+'</div></div>'+tag(d.state)+'</div>'+content+fileInspection(d);
}

function fileInspection(d){
 const savedDisc=['verified','partial'].includes(d.state);
 const files=d.files||[],excluded=d.excluded_outputs||[],skipped=d.skipped_titles||[];
 const saved=files.filter(f=>!f.skip).length;
 const field=(label,value)=>'<div><dt>'+h(label)+'</dt><dd>'+h(value??'Not recorded')+'</dd></div>';
 const size=n=>Number.isFinite(n)?n.toLocaleString()+' bytes ('+(n/1073741824).toFixed(2)+' GiB)':'Not recorded';
 const row=(f,kind)=>{
  const omitted=kind==='excluded'||f.skip,before=kind==='scan',historical=kind==='attempt';
  const recorded=f.duration!=null;
  const target=f.target?data.root+active.folder+'/'+f.target:null;
  const outcome=before?'Skipped before copying':omitted?'Excluded from episode output':historical?'Previous attempt':
   savedDisc?'Saved · verification passed':f.progress?.stage||'Not yet saved';
  return '<article class="file-record"><div class="file-record-head"><b>'+h((omitted||before?f.name:f.title||f.name)||'Title '+f.index)+'</b><span>'+h(outcome)+'</span></div>'+
   '<dl>'+field('Source file',f.name)+(f.scan_name?field('Name reported by scan',f.scan_name):'')+
   (f.match_note?field('Filename match',f.match_note):'')+
   (!before&&!omitted?field('Episode assignment',f.a?number(f)+(f.title?' · '+f.title:''):'Not assigned'):'')+
   (target&&!historical&&!omitted?field(savedDisc?'Saved file':'Planned destination',target):'')+
   (f.quarantine?field('Quarantine location',f.quarantine):'')+
   field('Scanned runtime',f.sec?duration(f.sec)+' · '+f.sec+' seconds':null)+
   (!before?field('Measured runtime',recorded?duration(f.duration)+' · '+f.duration+' seconds':null)+
    field('Size at verification',size(f.stamp?.[2]))+
    field('Video / runtime check',recorded?'Passed when verified':'No successful check recorded'):'')+
   (f.reason?field('Observation',f.reason):'')+'</dl></article>';
 };
 const key=h(active.id+'/'+d.id);
 return '<details class="file-inspection" data-inspection="'+key+'"><summary>Details · files & checks · '+saved+' '+(savedDisc?'saved':'selected')+' · '+(excluded.length+skipped.length+files.filter(f=>f.skip).length)+' excluded</summary>'+
  '<p class="sub">Recorded checks confirm video and runtime, not episode identity or story order. Files are not rescanned here. Original RAW folders may have been cleaned up after saving.</p>'+
  '<dl class="file-locations">'+field('Original disc label',d.label||d.probe)+field('Episode mapping basis',d.renamed?'Manually renamed':d.exact?'Matched edition catalog':'Suggested order; confirm against the DVD')+(d.raw?field('Original RAW folder',d.raw):'')+field('Completed folder',data.root+active.folder+'/')+'</dl>'+
  (files.length?files.map(f=>row(f,'file')).join(''):'<p class="sub">No output file records for this attempt.</p>')+
  (excluded.length?'<h3>Excluded outputs</h3>'+excluded.map(f=>row(f,'excluded')).join(''):'')+
  (skipped.length?'<h3>Skipped before copying</h3>'+skipped.map(f=>row(f,'scan')).join(''):'')+
  (d.attempts?.length?'<h3>Previous attempts</h3>'+d.attempts.map((a,i)=>'<details class="attempt-record" data-inspection="'+key+'/'+i+'"><summary>Attempt '+(i+1)+(a.job?' · Job #'+h(a.job):'')+'</summary><dl>'+field('Disc label',a.label||a.probe)+field('Result',a.reason)+field('RAW folder',a.raw)+'</dl>'+
   (a.files?.length?a.files.map(f=>row(f,'attempt')).join(''):'<p class="sub">This older attempt did not retain a file list. Its RAW folder may still contain files.</p>')+'</details>').join(''):'')+'</details>';
}
function episodeProgress(d,f){
 const p=f.progress||{stage:f.skip?'Excluded · stays in RAW':'Awaiting checks',bytes:null};
 if(f.skip)return '';
 const expected=p.expected_bytes;
 const writing=p.status==='writing';
 const bar=writing?'<progress'+(expected&&p.bytes!=null?' max="'+expected+'" value="'+Math.min(expected,p.bytes)+'"':'')+' aria-label="File copying progress"></progress>':'';
 const unusuallySmall=!writing&&p.bytes>0&&expected>0&&p.bytes<expected*.6;
 const warning=unusuallySmall?'Much smaller than the disc scan suggests. Check playback and runtime before saving; this may be incomplete or a different title.':p.warning;
 return '<div class="episode-progress"><span>'+h(p.stage)+'</span>'+bar+(warning?'<small class="size-warning">'+h(warning)+'</small>':'')+'</div>';
}

function filename(d,f){
 if(f.skip)return 'Excluded · stays in RAW, no episode name';
 if(f.unresolved)return 'Assign an episode, range, X for an extra, or SKIP';
 if(f.a)return active.title.replaceAll(' ','-')+'-'+number(f)+'.mkv';
 return 'Featurettes/S'+pad(d.s)+'D'+pad(d.d)+'-T'+pad(f.index)+' - '+(f.title||'Extra').replace(/[\\/:*?"<>|]+/g,' ').replace(/\s+/g,' ').trim()+'.mkv';
}
function changes(validate){
 const disc=current(),used=new Set();
 const rows=new Map($$('.trackrow').map(row=>[Number(row.dataset.i),row]));
 return disc.files.map((file,i)=>{
  if(renameTargets&&file.skip)return {index:file.index,skip:true};
  const row=rows.get(i);
  const old=disc.files[i],value=row.querySelector('.mapping'),title=row.querySelector('.etitle');
  const v=value.value.trim().toUpperCase(),extra=v==='X',skip=v==='SKIP';
  const m=v.match(/^(\d{1,4})(?:-(\d{1,4}))?$/);
  let a=extra||skip?0:Number(m?.[1]),b=extra||skip?0:Number(m?.[2]||a);
  const bad=!extra&&!skip&&(!m||a<1||b<a||b-a>99);
  value.setAttribute('aria-invalid',String(bad));
  if(bad){
   title.hidden=true;$('#target'+i).textContent='Assign an episode, range, X for an extra, or SKIP';
   if(validate)throw Error('Use a valid episode number, range, X or SKIP on row '+(i+1)+'.');
   return null;
  }
  for(let e=a;e&&e<=b;e++){
   const id=old.s+'.'+e;
   if(validate&&used.has(id))throw Error('Two files cover episode '+e+'.');
   used.add(id);
  }
  if(renameTargets&&skip&&validate)throw Error('Saved files cannot be excluded during rename.');
  if(!renameTargets)row.querySelector('.exclude-file').checked=skip;
  const choice=row.querySelector('.episode-choice');
  choice.disabled=skip||Boolean(old.check_error);
  choice.value=a>0&&a===b?String(a):'';
  row.querySelector('[data-action="setExtra"]').classList.toggle('primary',extra);
  row.classList.toggle('excluded-row',skip);
  title.hidden=!extra||skip;
  const suggestion=active.guide?.[old.s]?.[a]||(a===old.a?old.title:'')||old.name;
  const f={s:old.s,a,b,index:old.index,skip,title:extra?title.value.trim()||'Extra':suggestion};
  $('#title'+i).textContent=extra?old.name:suggestion;
  $('#target'+i).textContent=filename(disc,f);
  return f;
 });
}
function showDialog(title,body){
 modal.innerHTML='<div class="row"><h2 id="dialogTitle">'+h(title)+'</h2>'+btn('close','×','small','aria-label="Close"')+'</div><p id="dialog-error" class="message blocked" role="alert" hidden></p>'+body;
 if(!modal.open)modal.showModal();
}
async function task(fn){
 if(busy)return;
 busy=true;inFlight++;main.setAttribute('aria-busy','true');
 try{await fn();signal(true);}catch(err){message(err.message||String(err),true);if($('#results')?.textContent.startsWith('Checking'))$('#results').textContent='Search could not finish. Try manual entry.';}
 finally{busy=false;main.removeAttribute('aria-busy');}
}
document.addEventListener('submit',event=>{
 event.preventDefault();
 if(event.target.id==='confirm-disc'&&promptDisc)task(async()=>{
  const request={...promptDisc,position:$('#confirm-disc input').value};
  try{
   const result=await api('confirm_load',request);
   promptDisc=null;modal.close();
   if(dirty){data=result;active=data.current;last=JSON.stringify(result);board(true);}
   else view(result,request.disc);
  }catch(err){
   const error=$('#confirm-error');error.hidden=false;error.textContent=err.message;
  }
 }).then(continueGuide);
 if(event.target.id==='search')task(search);
 if(event.target.id==='setup')task(async()=>{
  const request=getSetup(event.target),order=orderFor(request),err=checkOrder(request,order);
  if(err)throw Error(err);
  if(page==='setup'){setupStep(true);return;}
  if(!request.drives.length)throw Error('Select at least one available drive.');
  const first=firstAssignments(request,order);
  if(!first)throw Error('Select an available Blu-ray drive for this set.');
  request.drives=request.drives.filter(path=>first.some(x=>x.path===path));
  view(await api('start',request));
 });
 if(event.target.id==='tray')task(async()=>{const value=$('#tray input').value;modal.close();view(await api('simulate',{disc:selected,label:value}),selected);});
});
document.addEventListener('change',e=>{
 if(!e.target.matches('.episode-choice,.exclude-file'))return;
 const i=Number(e.target.dataset.i),row=e.target.closest('.trackrow'),f=current().files[i];
 const choice=row.querySelector('.episode-choice'),excluded=row.querySelector('.exclude-file');
 row.querySelector('.mapping').value=excluded?.checked?'SKIP':choice.value||(f.suggestion?mapping({...f,...f.suggestion,skip:false,unresolved:false}):f.a>0?mapping({...f,skip:false}):'');
 choice.disabled=!!excluded?.checked;dirty=true;changes(false);
});
document.addEventListener('input',e=>{
 if(e.target.matches('input[name=first]')&&renameTargets)dirty=true;
 if(e.target.matches('.mapping,.etitle')){dirty=true;changes(false);}
 if(e.target.closest('#setup')){updateCounts();if($('#estimate'))$('#estimate').innerHTML='';proposal=null;}
 if(e.target.closest('#search'))$('#results').innerHTML='';
});
document.addEventListener('click',event=>{
 const target=event.target.closest('[data-action]');
 if(!target||target.disabled||busy)return;
 const action=target.dataset.action, id=active?.id, disc=current();
 if(dirty&&['new','back','select','sessions','review','pause','resume'].includes(action)&&!confirm('Discard unsaved episode edits?'))return;
 task(async()=>{
 switch(action){
  case 'guideTrays':await openNextTray();break;
  case 'loadSelected':await openNextTray(disc,true);break;
  case 'insertOne':{
   applyLoadingResult(await api('insert_one',{disc:loadingDisc().id}));
   if(active.loading&&!active.loading.tray&&!modal.open&&guideOwner===active.loading.run)await openNextTray();
   break;}
  case 'stopGuide':{
   guideOwner=null;
   applyLoadingResult(await api('stop_loading',{id,run:active.loading.run}));
   message('Guidance stopped. Close any open tray manually.');break;}
  case 'readExample':view(await api('read_example'));break;
  case 'replayAgain':deferred.clear();view(await api('replay_again'));break;
  case 'reviewAI':reviewAI();break;
  case 'askAI':{
   if(!data.ai||!disclosure)break;
   modal.close();proposal=null;
   const answer=await api('suggest_counts',disclosure);
   if(JSON.stringify(advisorInput())!==JSON.stringify(disclosure))throw Error('The inventory changed. Request a fresh estimate.');
   proposal=answer.counts;showEstimate();break;}
  case 'applyAI':{
   if(!proposal||JSON.stringify(advisorInput())!==JSON.stringify(disclosure))throw Error('Check the season counts first.');
   $$('.season input[name=count]').forEach((input,i)=>{if(!Number(input.value))input.value=proposal[i];});
   $('#estimate').innerHTML='';proposal=null;updateCounts();break;}
  case 'useExample':{
   const ex=window.armSeriesExample;
   details={query:ex.title,year:ex.year,total:String(ex.total),seasonCount:String(ex.layout.length),media:'dvd'};
   landing();await search();break;}
  case 'editInventory':setupStep(false);break;
  case 'askExample':nextPrompt(active.discs.find(x=>x.id===Number(target.dataset.disc)));break;
  case 'new':
   if(data.history.some(s=>s.active))showDialog('A session is active','<p>Pause the current series before starting another. Your queue and pending reviews will be saved.</p>'+btn('pauseNew','Pause and start another','primary'));
   else landing(true);break;
  case 'pauseNew':{modal.close();const x=data.history.find(s=>s.active);data=await api('pause',{id:x.id});active=data.current;landing();break;}
  case 'back': view(data);break;
  case 'search':landing();break;
  case 'manual':if(readDetails()){pack={provider:'manual',title:details.query,year:details.year};packKey=null;configure();}break;
  case 'load':{const prior=target.innerHTML;target.textContent='Loading disc information…';try{const result=await api('load',{key:target.dataset.key});pack=result.pack;packKey=result.key;configure();}finally{target.innerHTML=prior;}break;}
  case 'addSeason':$('#seasons').insertAdjacentHTML('beforeend',seasonFields(1+Number($$('.season input[name=s]').at(-1)?.value||0)));updateCounts();break;
  case 'remove':if($$('.season').length>1)target.closest('.season').remove();updateCounts();break;
  case 'toggleSeason':{const boxes=$$('input[name=selection][data-s="'+target.dataset.s+'"]'),on=boxes.some(el=>!el.checked);boxes.forEach(el=>el.checked=on);updateCounts();break;}
  case 'review':
  case 'select':{
   const n=action==='review'?active.discs.find(x=>x.state==='review').id:Number(target.dataset.disc);
   if(n){dirty=false;renameTargets=null;selected=n;board();if(innerWidth<775)$('#detail').scrollIntoView({behavior:'smooth'});}break;}
  case 'replaceDisc':{
   if(!promptDisc)break;
   try{
    const result=await api('replace_disc',{...promptDisc});
    promptDisc=null;modal.close();
    applyLoadingResult(result);
    message('Ejecting the disc. Insert its replacement in the same bay; the assignment stays the same.');
   }catch(err){const error=$('#confirm-error');error.hidden=false;error.textContent=err.message;}
   break;}
  case 'confirmLoad':nextPrompt(disc);break;
  case 'editNames':renameTargets=disc.files.map(f=>f.target);detail();break;
  case 'cancelNames':renameTargets=null;dirty=false;detail();break;
  case 'saveNames':{
   const rows=changes(true);
   const result=await api('rename',{id,disc:selected,job:disc.job,previous:renameTargets,changes:rows});
   view(result,selected);message('Completed MKV filenames updated.');break;}
  case 'renumber':{
   if(!disc.first_unknown&&$$('.mapping').some(input=>!input.value.trim()))throw Error('Identify the blank tracks before renumbering.');
   let next=Number($('input[name=first]').value);
   if(!Number.isInteger(next)||next<1)throw Error('Choose a first episode.');
   for(const input of $$('.mapping')){
    if(['X','SKIP'].includes(input.value.trim().toUpperCase()))continue;
    const [a,b]=input.value.split('-').map(Number),count=b>a?b-a:0;
    input.value=String(next)+(count?'-'+(next+count):'');next+=count+1;
   }
   dirty=true;changes(false);break;}
  case 'approve':{const rows=changes(true);const result=await api('approve',{id,disc:selected,job:disc.job,changes:rows});view(result);message('Disc approved. '+rows.filter(f=>!f.skip).length+' files saved; skipped titles remain in RAW.');break;}
  case 'retryMissing':
  case 'retry': {
   const options=retryBayOptions(disc);
   const noScan=action==='retryMissing'&&!(disc.files?.length||(disc.state==='insert'&&disc.attempts?.at(-1)?.files?.length));
   const mode=action==='retryMissing'&&!noScan?'missing':'all';
   showDialog('Choose a bay for the re-rip','<p>'+h(discName(disc))+' · Previous RAW files are kept.</p>'+
    (noScan?'<p>No title scan was saved, so missing titles cannot be identified. Re-rip the disc to scan it again. Previous RAW files are kept.</p>':'')+
    (options?'<label>Re-rip bay<select id="retryBay">'+options+'</select></label><p>Use an empty bay. Any disc waiting for that bay goes back into the queue.</p>'+btn('confirmRetry',noScan?'Open selected bay · re-rip disc':'Open selected bay','primary','data-mode="'+mode+'"'):'<p>No compatible bays are available. Wait for a bay to finish.</p>'));break;}
  case 'confirmRetry': {
   const path=$('#retryBay').value;
   const result=await api('retry',{id,disc:selected,job:disc.job,drive:path,mode:target.dataset.mode});
   modal.close();guideOwner=null;applyLoadingResult(result);
   if(result.current.discs.find(d=>d.id===selected)?.state==='review'){message('All required files passed. Review the episode assignments.');break;}
   message('Load '+discName(disc)+' into '+drive(path)+' and close the tray. Previous RAW files are preserved.');
   $('.load-guide')?.scrollIntoView({behavior:'smooth',block:'center'});break;}
  case 'recheck':case 'acceptPartial':{
   view(await api(action==='recheck'?'recheck':'accept_partial',{id,disc:selected,job:disc.job}),selected);break;}
  case 'openRaw':{
   const raw=await api('open_raw',{id,disc:selected,job:disc.job});
   showDialog('RAW files · originals preserved','<p class="raw-path">'+h(raw.path)+'</p><ul class="raw-files">'+raw.files.map(f=>'<li><b>'+h(f.name)+'</b> · '+(f.bytes/1048576).toFixed(1)+' MiB</li>').join('')+'</ul><small>This folder is on Ripperbox. No files are changed.</small>');break;}
  case 'setExtra':{
   const row=target.closest('.trackrow');row.querySelector('.mapping').value='X';if(!renameTargets)row.querySelector('.exclude-file').checked=false;row.querySelector('.episode-choice').disabled=false;dirty=true;changes(false);break;}
  case 'sound':{
   soundOn=!soundOn;if(soundOn&&window.AudioContext){soundContext=new window.AudioContext();await soundContext.resume();}board();break;}
  case 'pause':case 'resume': view(await api(action,{id}),selected);break;
  case 'sessions':showDialog('Series sessions',data.history.map(s=>btn('open','<span><b>'+h(s.title)+' '+h(s.year)+'</b><small>'+s.done+' of '+s.total+' verified</small></span>'+(s.active?'Active':s.done===s.total?'Complete':'Paused'),'option','data-id="'+h(s.id)+'"')).join('')||'<p>No saved series yet.</p>');break;
  case 'open':modal.close();view(await api('state',{id:target.dataset.id}));break;
  case 'refresh':view(await api('state'));break;
  case 'close':later();break;
  case 'wrong':case 'simulate':{
    const raw='SHOW_S'+pad(disc.s)+'_D'+pad(disc.d+(action==='wrong'?1:0));
    showDialog('Simulate disc insertion','<form id="tray"><p>Try a full label, a disc number only, or a blank label. No drive will be accessed.</p><div class="fields"><label>Original disc label<input maxlength="128" value="'+raw+'"></label></div><button class="primary">Read simulated disc</button></form>');break;}
  case 'reset':promptDisc=null;deferred.clear();modal.close();data=await api('reset');active=data.current;if(active)view(data);else landing(true);break;
 }
 });
});
if(demo){
 $('#brand').href='#';$('#brand').dataset.action='reset';
 $('#demo-banner').hidden=false;
 if(window.armSeriesExample){
  $('#sessions').hidden=true;$('[data-action=new]').hidden=true;
  $('#demo-banner').innerHTML='Offline preview · Saved catalog information and recorded DVD labels. No drive access or file changes. '+btn('reset','Start over','small');
 }else
 $('#demo-banner').innerHTML='Interactive preview · Simulated drives and catalog. No files are changed. '+btn('reset','Reset demo');
}
poll();if(!demo)setInterval(poll,3500);
})();
