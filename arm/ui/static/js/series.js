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
const discName = d => d.capture?"Disc "+d.d:(d.through?'Seasons '+d.s+'–'+d.through:'Season '+d.s)+' · Disc '+d.d;
const volume=d=>'Volume · '+(d.label||d.probe||d.attempts?.at(-1)?.label||'Awaiting scan');
const identity=d=>[discName(d),d.user_label,volume(d)].filter(Boolean).join(' · ');
const status = {cancelling:'Stopping',insert:'Insert disc',confirming:'Confirm disc',replacing:'Ejecting disc',checking:'Checking',selecting:'Select titles',ripping:'Ripping',verifying:'Verifying',publishing:'Saving',review:'Review',blocked:'Check disc',verified:'Complete',partial:'Saved with gaps',queued:'Queued',idle:'Available'};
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
const tracked = d => ['insert','confirming','replacing','checking','selecting','ripping','verifying','publishing','blocked'].includes(d.state);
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
 selected=(active.discs.some(d=>d.id===focus)&&focus)||active.discs.find(d=>d.state==='selecting')?.id||active.discs.find(d=>d.state==='blocked')?.id||
    (active.title_review==='capture'&&active.discs.find(tracked)?.id)||active.discs.find(d=>d.state==='review')?.id||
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
  if(renameTargets || dirty && ['review','selecting'].includes(current()?.state)){
    const next=fresh.current?.discs.find(x=>x.id===selected);
    const unchanged=!next?.selected_titles&&(!renameTargets||JSON.stringify(next?.files.map(f=>f.target))===JSON.stringify(renameTargets));
    if(next&&next.job===current().job&&next.state===current().state&&unchanged){
       data=fresh;active=fresh.current;last=JSON.stringify(fresh);board(true);continueGuide();return;
    }
  }
  const newlyReady=fresh.current?.discs.filter(d=>['selecting','review','verified'].includes(d.state)&&active?.discs.find(old=>old.id===d.id)?.state!==d.state)||[];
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
 main.innerHTML='<section class="box setup"><h1>Which series are you ripping?</h1>'+
 '<p class="intro">Find an episode guide or start without one.</p>'+
 '<form id="search"><div class="fields title-field"><label>Series name<input name="query" placeholder="e.g. Taxi" required maxlength="90" value="'+h(details.query)+'"></label></div>'+
 '<details><summary>Optional edition details</summary><div class="fields metadata">'+optional('Premiere year','year',details.year,1800,2200)+optional('Seasons in set','seasonCount',details.seasonCount,1,300)+optional('Total discs in set','total',details.total,1,300)+
 '<label>Format<select name="media">'+[['any','Mixed / unknown'],['dvd','DVD'],['bd','Blu-ray']].map(([v,t])=>'<option value="'+v+'" '+(details.media===v?'selected':'')+'>'+t+'</option>').join('')+'</select></label></div>'+
 '<p class="sub">Count every disc in the box. You can load a few at a time.</p></details>'+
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
 result.results=result.results.filter(x=>{
  if(x.provider!=='disc'||!x.edition||details.media==='any')return true;
  const dvd=/\bdvd\b/i.test(x.edition),bd=/blu[ -]?ray|\bbd\b/i.test(x.edition);
  return dvd===bd||(details.media==='dvd'?dvd:bd);
 });
 result.results.sort((a,b)=>rankEdition(b)-rankEdition(a));
 $('#results').innerHTML=result.warnings.map(w=>'<p class="hint">'+h(w)+'</p>').join('')+
 references((result.references||[]).map(r=>({...r,title:(r.site||'Wikipedia')+' · '+r.title})))+
 (result.results.length?'<h3>Choose a release or guide</h3>':'<p class="hint">No matching series found. You can plan manually.</p>')+
 result.results.map(x=>{
  const count=x.count&&details.total?(Number(x.count)===Number(details.total)?' · Disc count matches':' · Different disc count'):'';
  return btn('load','<span><b>'+h(x.title)+' '+h(x.year)+'</b><small>'+h(x.edition)+(x.count?' · '+x.count+' discs':'')+count+'</small></span><span class="tag '+(x.provider==='disc'?'verified':'review')+'">'+(x.provider==='disc'?'Disc map':'Episode guide · DVD or Blu-ray')+'</span>','option','data-key="'+h(x.key)+'"');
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
 if($$('.season').some(row=>Number(row.querySelector('[name=through]').value)>Number(row.querySelector('[name=s]').value)))throw Error('Enter disc counts from the packaging for combined seasons.');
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
 return '<div class="fields season">'+field('Season','s',s,0,999)+optional('Through season','through','',1,999,'Same')+field('First disc','disc',1,1,999)+
 optional('Disc count','count',count,0,100,'Skip')+field('First episode','start',1,1)+
 '<label>Episodes per disc<input name="per" placeholder="8 or 8,8,6" maxlength="399"></label>'+btn('remove','×','small','aria-label="Remove season"')+
 '<label class="season-totals" hidden>Episodes per season<input name="totals" maxlength="999" placeholder="Use guide or enter 24,6"><small></small></label></div>';
}
function driveChoices(form){
 return Object.fromEntries(Array.from(form.querySelectorAll('input[name=drives]:enabled'),box=>[box.value,box.checked]));
}
function driveFields(){
 return '<h2>Series drives</h2><p class="sub">Uncheck a drive to leave it available for normal ARM jobs. Starting a series saves these choices for future series on this server.</p><div class="buttons bay-picks">'+
 ([...data.drives].sort((a,b)=>bayOrder(a.path,b.path)).map(d=>{
  const checked=captureDefaults?.choices[d.path]??!d.excluded;
  const unavailable=d.offline||d.busy||details.media==='bd'&&!d.bd;
  const format=/\b(?:dvd|blu-ray)\b/i.test(d.name||'')?'':d.bd?' · Blu-ray':' · DVD';
  return '<label class="check" title="'+h(d.name)+'"><input name="drives" type="checkbox" value="'+h(d.path)+'" '+(unavailable?'disabled':checked?'checked':'')+'>'+h(drive(d.path))+format+(d.offline?' · offline':d.busy?' · busy':'')+'</label>';
 }).join('')||'<p>No automatic drives found. Check ARM settings.</p>')+'</div>';
}
function guideOrder(guide){
 return Object.keys(guide||{}).map(Number).filter(s=>s>0).sort((a,b)=>a-b).flatMap(s=>
  Object.keys(guide[s]).map(Number).sort((a,b)=>a-b).map(a=>({s,a,b:a})));
}
function parseCode(value){
 const m=value.trim().match(/^S(\d{1,3})E(\d{1,4})(?:-E?(\d{1,4}))?$/i);
 if(!m)return null;
 const s=+m[1],a=+m[2],b=+(m[3]||a);
 return a>0&&b>=a&&b-a<=99?{s,a,b}:null;
}
function previewButton(d,f,i){
 if(demo||f.skip||f.check_error||!captureComplete()||!(d.state==='review'?f.stamp:f.output_stamp))return '';
 return btn('playClip','▶ Preview','small','data-disc="'+d.id+'" data-row="'+i+'"'+(data.drives.some(x=>x.busy&&!x.offline)?' disabled title="Wait for all bays to finish"':''));
}
function playClip(d,i){
 const f=d.files[i],length=Math.max(1,Math.floor(f.duration||f.sec));
 const player=document.createElement('dialog');
 player.className='clip-player';
 player.setAttribute('aria-label','Title preview');
 player.innerHTML='<div class="row"><h3>'+h(discName(d)+' · '+(f.target||f.name))+'</h3><button type="button">Close</button></div>'+
  '<video controls playsinline></video><p role="status"></p>'+
  '<label>Preview from <output>0:00</output><input type="range" min="0" max="'+(length-1)+'" value="0"></label>'+
  '<div class="buttons"><button>Beginning</button><button>Middle</button><button>End</button></div>';
 document.body.append(player);
 const video=player.querySelector('video'),slider=player.querySelector('input'),note=player.querySelector('p');
 let url,loading=false;
 const release=()=>{video.pause();video.removeAttribute('src');video.load();if(url)URL.revokeObjectURL(url);url=null;};
 const offset=()=>player.querySelector('output').textContent=Number(slider.value)?duration(+slider.value):'0:00';
 const load=async start=>{
  if(loading)return;
  loading=true;release();slider.value=start;offset();note.textContent='Preparing a 30-second preview…';
  slider.disabled=true;
  try{
   const response=await fetch('/series/action',{method:'POST',cache:'no-store',credentials:'same-origin',
    headers:{'Content-Type':'application/json','X-CSRFToken':$('meta[name=csrf-token]').content},
    body:JSON.stringify({op:'preview',id:active.id,disc:d.id,job:d.job,row:i,offset:start})});
   if(!response.ok||!response.headers.get('content-type')?.startsWith('video/mp4')){
    throw Error((await response.json().catch(()=>({}))).error||'Preview unavailable. Check your session.');
   }
   const blob=await response.blob();
   if(!player.open)return;
   url=URL.createObjectURL(blob);video.src=url;
   note.textContent='Move the slider to preview another part of this title.';
   await video.play().catch(()=>{note.textContent='Press Play to start the preview.';});
  }catch(err){note.textContent=err.message;}
  finally{loading=false;slider.disabled=false;}
 };
 const [close,...jumps]=player.querySelectorAll('button');
 close.onclick=()=>player.close();
 jumps.forEach((button,n)=>button.onclick=()=>load([0,Math.floor(length/2),Math.max(0,length-30)][n]));
 slider.oninput=offset;slider.onchange=()=>load(+slider.value);
 const monitor=setInterval(async()=>{
  try{
   const result=await api('state',{id:active.id});
   if(result.drives.some(x=>x.busy&&!x.offline)||result.current.discs.some(x=>!['review','verified','partial'].includes(x.state)))player.close();
  }catch{player.close();}
 },3500);
 player.onclose=()=>{clearInterval(monitor);release();player.remove();};
 player.showModal();load(0);
}
function seriesEditor(){
 if(!captureComplete())throw Error('Finish ripping the series before naming files.');
 const discs=active.discs.filter(d=>d.state==='review');
 const expected=guideOrder(active.guide).length;
 const covered=active.discs.filter(d=>!discs.includes(d)).flatMap(d=>d.files)
  .reduce((sum,f)=>sum+(f.a&&!f.skip?f.b-f.a+1:0),0);
 const files=discs.flatMap(d=>d.files.filter((f,i)=>!f.check_error&&!d.draft?.[i]?.skip));
 const surplus=files.length+covered-expected;
 const outliers=discs.flatMap(d=>d.files.filter(f=>!f.check_error&&(f.possible_play_all||
  (d.typical&&f.sec>0&&f.sec<d.typical*.55))));
 const extras=new Set(!expected||outliers.length<=surplus?outliers:[]);
 const comparison=expected?files.length+' available files · '+covered+' episodes already saved · '+expected+' guide episodes. '+
  (surplus>0?surplus+' more files than remaining episodes. Check extras and alternate versions.':
   surplus<0?'Check for double episodes or missing titles.':'Counts match. Check the order.'):'No episode guide. Check the count against the box.';
 showDialog('Name '+active.title,'<div id="series-editor"><p><b>'+comparison+'</b></p><p>Double episode counts twice. For example, E05 covers E05 and E06, then numbering resumes at E07.</p><p>Auto follows disc and title order. Check against the packaging. Choose Episode to enter a different number or range, such as S02E01 or S02E01-E02.</p>'+
  discs.map(d=>'<section data-names="'+d.id+'"><h3>'+discName(d)+' · '+h([d.user_label,volume(d)].filter(Boolean).join(' · '))+'</h3>'+
  d.files.map((f,i)=>{
   const saved=d.draft?.[i],kind=f.check_error||saved?.skip?'RAW only':saved?(saved.double?'Double episode':saved.auto?'Auto':saved.a?'Episode':'Extra'):extras.has(f)?'Extra':'Auto';
   const label=h(discName(d)+' '+f.name);
   return '<div class="name-file"><div><b>'+h(f.name)+'</b> '+previewButton(d,f,i)+'<small>'+h(duration(f.duration||f.sec)+' · '+sizeLabel(f)+' · '+(f.check_error||(f.hint==='Possible extra'?'Check runtime':f.hint)||''))+'</small></div>'+
    '<select aria-label="Assignment for '+label+'" '+(f.check_error?'disabled':'')+'>'+['Auto','Double episode','Episode','Extra','RAW only'].map(k=>'<option '+(k===kind?'selected':'')+'>'+k+'</option>').join('')+'</select>'+
    '<input aria-label="Number or title for '+label+'" maxlength="62" value="'+h(saved?.a?number(saved):saved?.title||'')+'"><small class="name-target"></small></div>';
  }).join('')+'</section>').join('')+
  '<div class="scan-footer"><p id="series-count" aria-live="polite"></p>'+btn('prepareNames','Review filenames','primary')+btn('close','Cancel')+'</div></div>');
 updateSeriesNames();
}
function updateSeriesNames(){
 const order=guideOrder(active.guide),used=new Set(),assignments=[];
 let cursor=0,extras=0,excluded=0,error='';
 const advance=f=>{
  if(!f?.a||f.skip)return;
  for(let n=f.a;n<=f.b;n++){
   const key=f.s+'.'+n;
   if(used.has(key))error='Duplicate assignment at S'+pad(f.s)+'E'+pad(n)+'.';
   used.add(key);
  }
  if(order.length){
   const pos=order.findIndex(p=>p.s===f.s&&p.a===f.b);
   if(pos>=0)cursor=pos+1;
  }else cursor=f.b;
 };
 let season=1;
 for(const d of active.discs){
  if(d.state!=='review'){
   for(const f of d.files){advance(f);if(f.a&&!f.skip)season=f.s;}
   continue;
  }
  const rows=$$('[data-names="'+d.id+'"] .name-file'),changes=[];
  for(const [i,row] of rows.entries()){
   const file=d.files[i],mode=row.querySelector('select').value,input=row.querySelector('input'),target=row.querySelector('.name-target');
   const double=mode==='Double episode',automatic=mode==='Auto'||double;
   input.hidden=mode==='RAW only';input.readOnly=automatic;
   input.placeholder=mode==='Extra'?'Extra title':'S01E01';
   let change={index:file.index};
   if(mode==='RAW only'){
    change.skip=true;excluded++;
    if(file.check_error){cursor++;target.textContent='Missing file · gap retained';}
    else target.textContent='Keep in RAW';
   }else if(mode==='Extra'){
    if(input.dataset.mode!=='Extra'&&input.dataset.mode)input.value='';
    extras++;Object.assign(change,{s:1,a:0,b:0,title:input.value.trim()||'Extra'});
    target.textContent=filename(d,change);
   }else{
    let point=automatic?(order.length?order[cursor]:{s:season,a:cursor+1,b:cursor+1}):parseCode(input.value);
    if(double&&point){
     const next=order[cursor+1];
     point=!order.length||(next?.s===point.s&&next.a===point.a+1)?{...point,b:point.a+1}:null;
    }
    if(automatic)input.value=point?number(point):'';
    if(!point){
     error='Check the assignment on '+discName(d)+' · '+file.name;
     target.textContent=double?'Two consecutive episodes in one season are required.':automatic?'Past the guide. Choose Extra, Episode or RAW only.':'Enter a code such as S02E01.';
    }else{
     Object.assign(change,point,{auto:automatic,double});advance(change);season=point.s;
     target.textContent=filename(d,change)+' · '+(active.guide?.[point.s]?.[point.a]||'');
    }
   }
   input.dataset.mode=mode;
   changes.push(change);
  }
  if(changes.every(f=>f.skip))error='Choose at least one episode or extra on '+discName(d)+'.';
  assignments.push({disc:d.id,job:d.job,changes});
 }
 const covered=order.filter(p=>used.has(p.s+'.'+p.a)).length;
 $('#series-count').textContent=error||used.size+' episodes · '+extras+' extras · '+excluded+' excluded'+(order.length?' · '+covered+' of '+order.length+' guide episodes covered':'');
 $('[data-action="prepareNames"]').disabled=!!error;
 return error?[]:assignments;
}
let preparedNames=null;
async function prepareNames(){
 const assignments=updateSeriesNames();
 if(!assignments.length)return;
 const result=await api('prepare_names',{id:active.id,assignments});
 preparedNames=assignments;
 for(const item of assignments)active.discs.find(d=>d.id===item.disc).draft=item.changes;
 showDialog('Confirm final filenames','<p>'+h($('#series-count').textContent)+'</p><div id="final-names">'+
  assignments.map((item,i)=>'<h3>'+h(identity(active.discs.find(d=>d.id===item.disc)))+'</h3><ul class="save-preview">'+item.changes.map((change,k)=>{
   const d=active.discs.find(d=>d.id===item.disc);
   return '<li>'+h(d.files[k].name)+' → '+h(change.skip?'Excluded':result.names?.[i]?.[k]||filename(d,change))+'</li>';
  }).join('')+'</ul>').join('')+'<div class="scan-footer">'+btn('publishSeries','Finalize series','primary')+btn('nameSeries','Edit assignments')+'</div></div>');
 modal.scrollTop=0;
}
async function publishSeries(){
 const id=active.id;
 let result;
 try{
  for(const [i,item] of preparedNames.entries()){
   $('#final-names').textContent='Saving disc '+(i+1)+' of '+preparedNames.length+'…';
   result=await api('approve',{id,...item});
  }
 }catch(err){
  modal.close();view(await api('state',{id}));
  throw Error('Saving stopped. Saved discs are kept. '+err.message);
 }
 preparedNames=null;modal.close();view(result);
 message('Series saved. Review seasons to check coverage.');
}

let captureDefaults;
const modes={manual:'Manual',assisted:'Assisted',automatic:'Automatic'};
const modeHelp={
 manual:'After each scan, check the titles and click Rip selected titles. At timeout, copy all titles except clear Play All compilations.',
 assisted:'Copy uniform scans automatically. Review uncertain scans. At timeout, copy all titles except clear Play All compilations.',
 automatic:'Copy every scanned title immediately, including extras, alternate versions and Play All. Allow extra time and storage.'
};
function modeField(mode){
 return '<label>Rip mode<select name="ripMode">'+Object.entries(modes).map(([key,name])=>
  '<option value="'+key+'" '+(mode===key?'selected':'')+'>'+name+'</option>').join('')+
  '</select><small class="mode-help">'+modeHelp[mode]+'</small></label>';
}
function labelEditor(list){
 showDialog('Disc labels','<p>Enter what’s printed on each disc. Labels stay with the box position and leave files and volume names unchanged.</p>'+
  list.map(d=>'<label class="disc-label"><span><b>'+discName(d)+'</b> · '+h(d.state==='insert'&&!d.attempts?.length?'Next disc':d.drive?badge(d.drive):status[d.state])+
   '<small>'+h(volume(d))+' · '+(d.state==='review'?'Ripped':status[d.state])+'</small></span>'+
   '<input aria-label="Label for '+discName(d)+'" data-label="'+d.id+'" maxlength="120" placeholder="Season 3 Disc 1" value="'+h(d.user_label)+'"></label>').join('')+
  '<div class="scan-footer">'+btn('saveLabels','Save labels','primary')+btn('close','Cancel')+'</div>');
 modal.scrollTop=0;
 const input=modal.querySelector("[data-label]");input?.focus();input?.select();
}
function orderEditor(){
 if(active.loading)throw Error('Stop guiding before changing box order.');
 if(active.discs.some(d=>!['review','queued','insert','blocked'].includes(d.state)||d.repair||
    (d.state==='insert'&&d.attempts?.length)))throw Error('Finish active jobs and retries before changing box order.');
 if(active.discs.some(d=>d.draft||d.saved_names))throw Error('Order is locked after preparing final names.');
 const options=active.discs.map(d=>'<option value="'+d.id+'" '+(d.id===selected?'selected':'')+'>'+
  h([discName(d),d.user_label,d.label||d.probe||status[d.state]].filter(Boolean).join(' · '))+'</option>').join('');
 showDialog('Change disc order','<label>Move disc<select id="move-disc">'+options+'</select></label>'+
  '<label>To box position<select id="move-position">'+active.discs.map(d=>'<option value="'+d.d+'" '+
  (d.id===selected?'selected':'')+'>'+discName(d)+'</option>').join('')+'</select></label>'+
  '<p>Discs between the two positions shift by one. Labels and files stay with their disc. RAW filenames stay unchanged.</p>'+
  btn('saveOrder','Move disc','primary')+btn('close','Cancel'));
}
function bayEditor(){
 const pending=p=>active.discs.find(d=>d.drive===p&&d.state==='insert');
 const occupied=p=>active.discs.find(d=>d.drive===p&&!['insert','queued','review','partial','verified'].includes(d.state));
 const disabled=p=>active.disabled_drives?.includes(p);
 const free=p=>driveInfo(p)&&!driveInfo(p).busy&&!driveInfo(p).offline;
 showDialog('Manage bays','<p>Use any free selected bay for the next disc. Move changes the suggested tray. A retry keeps its chosen bay. Changes stop guided loading without moving trays.</p>'+
 active.drives.map((p,i)=>{
  const d=pending(p),job=occupied(p);
  const targets=active.drives.filter(t=>t!==p&&free(t)&&!pending(t)&&!disabled(t)&&!occupied(t)&&(active.media!=='bd'||driveInfo(t).bd));
  const action=(a,text)=>btn('bayAction',text,'small','data-bay="'+i+'" data-op="'+a+'"');
  return '<section class="bay-edit"><b>'+h(drive(p))+'</b> · '+(disabled(p)?'Disabled':job?status[job.state]:d?discName(d):'Idle')+
   (!driveInfo(p)||driveInfo(p).offline?' · Offline':'')+'<div class="buttons">'+(job||d?.attempts?.length?'':disabled(p)?(free(p)?action('enable','Enable'):''):
    (d&&targets.length?'<select aria-label="Move '+discName(d)+' to">'+targets.map(t=>'<option value="'+h(t)+'">'+h(badge(t))+
      (pending(t)?' · requeue '+discName(pending(t)):'')+'</option>').join('')+'</select>'+action('move','Move'):'')+
    action('disable','Disable bay'))+'</div></section>';
 }).join(''));
}
function captureSetup(){
 if(packKey==='taxi'&&window.armSeriesExample)return configure();
 page='capture';
 const count=Object.values(pack.guide||{}).reduce((n,season)=>n+Object.keys(season).length,0);
 main.innerHTML='<section class="box setup"><div class="eyebrow">Disc order</div><h1>'+h(pack.title)+' '+h(pack.year)+'</h1>'+
  '<p class="sub">'+(count?count+' episodes in the guide. ':'')+'Load discs in box order. Choose how to handle scanned titles. Name the series after the last disc.</p>'+
  '<form id="capture"><div class="fields">'+field('Total discs','total',details.total||pack.discs?.length||'',1,300)+
  modeField(captureDefaults?.mode||'assisted')+'</div>'+
  '<p class="sub">MakeMKV minimum title length · '+duration(data.minimum)+'</p>'+
  driveFields()+
  '<div class="actions">'+btn('search','Back')+btn('advancedSetup','Advanced options','quiet')+
  '<button type="submit" class="primary">Start series</button></div></form></section>';
}
function captureScan(d){
 const count=d.files.filter(f=>f.likely_episode).length,versions=grouped(d);
 const estimate=!d.typical?'No clear runtime pattern. Choose titles below.':
  h(d.runtime_source)+' · '+duration(d.typical)+' · '+(versions?count+' episode-length titles in alternate groups. Choose a group or individual files.':count+' likely episode'+(count===1?'':'s')+'.');
 return '<p class="message review"><b>'+d.files.length+' titles found</b> · '+h(d.label||d.probe||badge(d.drive))+'</p>'+
  '<p class="review-hint" id="selection-limit">'+(d.select_by?'If untouched, all titles except clear Play All compilations start at '+new Date(d.select_by*1000).toLocaleTimeString()+'. Editing pauses the timer.':'Waiting for your selection.')+'</p>'+
  '<p class="review-hint">'+estimate+' Check the lengths and sizes before ripping.</p>'+pickControls(d,true)+
  d.files.map((f,i)=>'<label class="scan-row"><input type="checkbox" class="save-file" data-i="'+i+'" '+((f.likely_episode&&!versions)?'checked':'')+'>'+
   '<b>'+h(f.name)+'<small>'+h(f.hint==='Possible extra'?'Check runtime':f.hint)+'</small></b><span>'+duration(f.sec)+'</span><span>'+sizeLabel(f)+'</span></label>').join('')+
  '<div class="actions">'+btn('copySelected','Rip selected titles','primary')+'<small>Click Rip to copy only checked titles.</small></div>';
}
function captureStatus(d){
 return d.files.filter(f=>!d.selected_titles||d.selected_titles.includes(f.index)).map(f=>
  '<div class="capture-file"><b>'+h(f.name)+'</b> · '+duration(f.sec)+' · '+sizeLabel(f)+episodeProgress(d,f)+'</div>').join('');
}
function captureComplete(){
 return active.discs.every(d=>['review','verified','partial'].includes(d.state)&&!d.repair);
}
function queueGroups(discs){
 const attention=[],pending=[],ripped=[];
 for(const d of discs){
  if(['blocked','partial','confirming'].includes(d.state)||d.incomplete||
     (d.state==='selecting'&&!d.selected_titles)||(d.state==='review'&&d.repair))attention.push(d);
  else if(['review','verified'].includes(d.state))ripped.push(d);
  else pending.push(d);
 }
 return {attention,pending,ripped};
}
function captureQueue(discs,label){
 const {attention,pending,ripped}=queueGroups(discs);
 const row=d=>{
  const writing=d.state==='ripping'&&d.files.find(f=>d.writing_index!=null?f.index===d.writing_index:f.progress?.status==='writing');
  const file=writing?'File '+(d.files.indexOf(writing)+1)+' of '+d.files.length:d.files.length?d.files.length+' titles':'';
  const info=[d.drive&&(d.state!=='insert'||d.attempts?.length)?badge(d.drive):'',file].filter(Boolean).join(' · ');
  const state=d.incomplete&&d.state==='review'?'Check gaps':d.state==='insert'&&!d.attempts?.length?'Next disc':label(d);
  return btn('select','<b>'+discName(d)+'</b><span>'+h(state)+'</span>'+
   (d.user_label?'<strong>'+h(d.user_label)+'</strong>':'')+
   (info?'<small>'+h(info)+'</small>':'')+
   (d.label||d.probe||d.attempts?.length?'<span class="volume">'+h(volume(d))+'</span>':''),
   'drive '+(selected===d.id?'selected':''),'data-disc="'+d.id+'" aria-pressed="'+(selected===d.id)+'"');
 };
 const group=(heading,rows,kind)=>rows.length?'<div data-group="'+kind+'"><h4>'+heading+' · '+rows.length+'</h4>'+rows.map(row).join('')+'</div>':'';
 const session=h(active.id);
 const completed=ripped.length?'<details class="box capture-queue" data-session="'+session+'" data-group="ripped" data-inspection="'+session+'/ripped"><summary>Ripped · '+ripped.length+' of '+discs.length+'</summary>'+
  ripped.map(row).join('')+'</details>':'';
 const remaining=attention.length||pending.length?'<section class="capture-queue" data-session="'+session+'">'+
  group('Needs attention',attention,'attention')+group('In progress &amp; upcoming',pending,'pending')+'</section>':'';
 return {completed,remaining,ripped};
}
// Preserve the visible disc even when rows above it finish or change height.
function queuePosition(selector){
 const queue=$(selector);
 if(!queue||queue.dataset.session!==String(active.id))return null;
 const top=queue.getBoundingClientRect().top,focus=document.activeElement;
 const rows=Array.from(queue.querySelectorAll('[data-disc]')).filter(el=>el.getClientRects().length);
 const anchors=rows.map(el=>({id:el.dataset.disc,group:el.parentElement.dataset.group,rect:el.getBoundingClientRect()}))
  .filter(a=>a.rect.bottom>top&&a.rect.top<top+queue.clientHeight);
 return {selector,scroll:queue.scrollTop,top,anchors,focus:queue.contains(focus)?focus.dataset.disc||'summary':null};
}
function restoreQueue(pos){
 if(!pos)return;
 const queue=$(pos.selector);
 if(!queue)return;
 const row=id=>queue.querySelector('[data-disc="'+id+'"]');
 if(pos.scroll){
  const anchor=pos.anchors.find(a=>row(a.id)?.parentElement.dataset.group===a.group);
  queue.scrollTop=anchor?row(anchor.id).getBoundingClientRect().top-queue.getBoundingClientRect().top-(anchor.rect.top-pos.top):pos.scroll;
 }
 if(pos.focus){
  const el=pos.focus==='summary'?queue.querySelector('summary'):row(pos.focus);
  if(el?.getClientRects().length)el.focus({preventScroll:true});
 }
}
const orderOpen=new Map();
const liveCard=d=>['checking','ripping','verifying','cancelling'].includes(d.state)&&!d.repair;
function discMeter(d){
 const files=d.files.filter(f=>!f.skip),n=files.length;
 const bar=p=>'<progress aria-label="Disc progress" max="100"'+(p==null?'':' value="'+p+'"')+'></progress>';
 if(!n||['checking','cancelling'].includes(d.state))return bar(null);
 let i=files.findIndex(f=>d.writing_index!=null?f.index===d.writing_index:f.progress?.status==='writing');
 if(i<0)i=files.findIndex(f=>!['complete','unchecked'].includes(f.progress?.status));
 const verifying=d.state==='verifying'||i<0;
 if(verifying)i=n-1;
 const p=files[i].progress||{},fraction=p.expected_bytes?Math.min(1,(p.bytes||0)/p.expected_bytes):0;
 const percent=verifying?99:Math.min(99,Math.floor(100*(i+fraction)/n));
 return '<span>File '+(i+1)+' of '+n+' · ~'+percent+'%</span>'+bar(percent);
}
function cancelButton(d){
 return btn('cancelCapture',d.state==='blocked'?'Release position':'Cancel disc','small','data-disc="'+d.id+'"');
}
const labelDrafts=new Map(), arrivals=[];
let boardKey='',previousJobs=new Set();
function bayCard(path,label){
 const rows=active.discs.filter(d=>d.drive===path&&d.state!=='queued');
 const d=rows.find(d=>!['review','verified','partial'].includes(d.state))||
  rows.sort((a,b)=>Number(b.job)-Number(a.job))[0];
 const off=active.disabled_drives?.includes(path)||driveInfo(path)?.offline;
 const bay=h(badge(path)),load=d?.state==='insert',last=d&&['review','verified','partial'].includes(d.state);
 const state=off?'Unavailable':!d?'Ready':load?'Load now':last?'Ripped · Ready':label(d);
 const prefix='<section class="box bay-row '+(d?.state||'idle')+'" data-path="'+h(path)+'"><div class="bay-bar"><div class="bay-id"><b>'+bay+'</b><small>'+h(state)+'</small></div>';
 if(!d)return prefix+'<span>'+h(friendly(path))+'</span></div></section>';
 const attr='data-disc="'+d.id+'"',key=active.id+'/'+d.id;
 const edit=labelDrafts.get(key);
 const prompt=load&&!d.attempts?.length?'Suggested · ':'';
 const text=prompt+discName(d)+(d.timeout_used?' · Timed selection':'');
 const buttons=d.state==='selecting'||d.state==='blocked'||d.before_add&&load;
 const info='<div class="bay-volume"><b>'+h(text)+'</b><small title="'+h(volume(d))+'">'+h(volume(d))+'</small></div>';
 const field='<form class="inline-label" data-key="'+h(key)+'" '+attr+'><input maxlength="120" aria-label="'+bay+' printed label · '+discName(d)+'" placeholder="Printed disc label" value="'+h(edit?.value??d.user_label)+'">'+
  '<button class="small" type="submit">Save</button>'+btn('skipLabel','Skip','small',attr)+'</form>';
 const action=buttons?btn('select',d.state==='selecting'?'Choose titles':d.before_add?'Review retry':'Check disc','primary small',attr)+
  (d.state==='selecting'&&d.select_by?'<small>Starts '+new Date(d.select_by*1000).toLocaleTimeString()+'</small>':''):
  liveCard(d)?discMeter(d):last?btn('select',d.files.length+' files · Review','small',attr):'';
 const body=liveCard(d)?(d.state==='cancelling'?'':cancelButton(d))+captureStatus(d)+fileInspection(d):'';
 return prefix+info+field+'<div class="bay-action">'+action+'</div></div>'+
  '<details class="capture-other" data-card="'+d.id+'" data-inspection="'+h('bay/'+key+'/'+d.job)+'"><summary>'+
  (liveCard(d)?'Progress':'Details')+'</summary>'+
  '<div class="bay-content">'+body+'</div></details></section>';
}
function rememberBay(){
 const input=document.activeElement,form=input?.closest('.inline-label');
 const anchor=input?.closest('.bay-row')||$$('.bay-row').find(el=>el.getBoundingClientRect().bottom>0);
 return {key:form?.dataset.key,start:input?.selectionStart,end:input?.selectionEnd,
  path:anchor?.dataset.path,top:anchor?.getBoundingClientRect().top,y:window.scrollY};
}
function focusArrival(){
 if(modal.open||dirty||document.hidden)return;
 while(arrivals.length){
  const input=$$('.inline-label').find(el=>el.dataset.key===arrivals[0])?.querySelector('input');
  if(input){input.focus({preventScroll:true});input.scrollIntoView({block:'nearest'});return;}
  arrivals.shift();
 }
}
function restoreBay(pos){
 const jobs=new Set(active.discs.filter(d=>d.job!=null).map(d=>d.job));
 const same=boardKey===active.id;
 if(!same)arrivals.length=0;
 for(let i=arrivals.length-1;i>=0;i--){
  if(!$$('.inline-label').some(el=>el.dataset.key===arrivals[i]))arrivals.splice(i,1);
 }
 const count=arrivals.length;
 if(same)for(const d of active.discs){
  if(d.job!=null&&!previousJobs.has(d.job)&&!arrivals.includes(active.id+'/'+d.id)&&!d.user_label&&['checking','selecting','ripping'].includes(d.state)){
   arrivals.push(active.id+'/'+d.id);
  }
 }
 boardKey=active.id;previousJobs=jobs;
 const form=$$('.inline-label').find(el=>el.dataset.key===pos.key);
 if(form){
  const input=form.querySelector('input');
  input.focus({preventScroll:true});
  if(pos.start!=null)input.setSelectionRange(pos.start,pos.end);
 }
 const anchor=$$('.bay-row').find(el=>el.dataset.path===pos.path);
 if(same&&anchor&&pos.y>0)window.scrollBy(0,anchor.getBoundingClientRect().top-pos.top);
 if(!count&&arrivals.length&&!form&&!dirty&&!pos.editing)focusArrival();
}
async function finishLabel(form,save){
 const key=form.dataset.key,d=active.discs.find(x=>x.id===Number(form.dataset.disc));
 const draft=labelDrafts.get(key),value=form.querySelector('input').value.trim();
 let result;
 if(save&&value!==(d.user_label||'')){
  result=await api('label_discs',{id:active.id,edits:[{disc:d.id,s:d.s,d:d.d,previous:draft?.previous??d.user_label??'',label:value}]});
 }
 labelDrafts.delete(key);
 const i=arrivals.indexOf(key);
 if(i>=0)arrivals.splice(i,1);
 document.activeElement.blur();
 if(result)applyLoadingResult(result);else board(dirty);
 if(save){
  const button=$$('.inline-label').find(el=>el.dataset.key===key)?.querySelector('[type=submit]');
  if(button){button.textContent='Saved';setTimeout(()=>button.textContent='Save',1800);}
 }
 focusArrival();
}
function holdSelection(){
 const d=current();
 if(!d?.capture||d.state!=='selecting'||!d.select_by||d.selection_held)return;
 d.selection_held=true;
 api('hold_selection',{id:active.id,disc:d.id,job:d.job}).then(()=>{
  const hint=$('#selection-limit');
  if(current()?.job===d.job&&hint)hint.textContent='Automatic start paused while you edit. Click Rip selected titles when ready.';
 }).catch(()=>{d.selection_held=false;message('Could not pause the timer. Refresh and check this disc.',true);});
}
function duplicateAlerts(){
 return Object.entries(active.duplicates||{}).map(([drive,item])=>{
  const original=active.discs.find(d=>d.id===item.original);
  const available=active.discs.some(d=>['insert','queued'].includes(d.state)&&!d.attempts?.length);
  const allowed=available&&item.until>Date.now()/1000,attr='data-job="'+Number(item.job)+'"';
  return '<section class="box next-action"><div><b>'+h(badge(drive)+' · '+item.label)+'</b><p>'+
   (allowed?'Reinsert in this bay within five minutes to use the next position once.':
    'Possible duplicate of '+h(original?identity(original):'a previous disc')+'. No position used. Remove the disc.'+(available?' To keep another copy, allow it and reinsert the disc.':''))+
   '</p></div><div class="buttons">'+(allowed||!available?'':btn('allowCopy','Allow once','small',attr))+
   btn('dismissCopy',allowed?'Revoke approval':'Dismiss','small',attr)+'</div></section>';
 }).join('');
}
function boxProgress(discs){
 // Box order is authoritative even when a retry has the newest job number.
 const fresh=d=>['queued','insert'].includes(d.state)&&!d.attempts?.length;
 const next=discs.find(fresh);
 const loaded=discs.filter(d=>!fresh(d));
 const last=loaded.at(-1);
 if(!last)return '';
 const known=loaded.reverse().find(d=>d.user_label||d.volume_position);
 const item=(heading,text)=>'<div><small>'+heading+'</small><strong>'+h(text)+'</strong></div>';
 const reference=known?item((known.user_label?'Last printed label':'Last season and disc from volume')+' · Box disc '+known.d,
  known.user_label||known.volume_position):'';
 const recent=last!==known?item('Box disc '+last.d,last.label||last.attempts?.at(-1)?.label||'No label recorded'):'';
 const upcoming=next?item('Next in box order','Box disc '+next.d+(next.user_label?' · '+next.user_label:'')):'';
 return '<section class="box box-progress" aria-label="Box position">'+reference+recent+upcoming+'</section>';
}
function captureBoard(keep){
 const positions=['[data-group="ripped"]','.disc-order .capture-queue'].map(queuePosition),pos=rememberBay();
 pos.editing=!!document.activeElement.closest("#detail,.capture-queue");
 const discs=active.discs;
 const complete=captureComplete();
 const open=orderOpen.get(active.id)??(active.active&&discs.some(d=>d.state==='insert'));
 const old=keep?$('#detail'):null;
 if(old)old.remove();
 const label=d=>d.state==='review'&&!d.repair?'Ripped':d.state==='checking'?'Scanning':status[d.state];
 const {completed,remaining,ripped}=captureQueue(discs,label);
 main.innerHTML='<section class="hero"><div><div class="eyebrow">'+(complete?'Ready to name':'Rip in box order')+'</div><h1>'+h(active.title)+'</h1>'+
  '<p class="sub">'+ripped.length+' of '+discs.length+' discs ripped · '+ripped.reduce((n,d)=>n+d.files.filter(f=>!f.skip).length,0)+' files</p></div>'+
  btn(active.active?'pause':'resume',active.active?'Pause':'Resume','small')+'</section>'+
  completed+boxProgress(discs)+
  '<section class="box workflow"><b>Load → Scan → Rip → Name → Finalize</b><div class="buttons">'+btn('labels','Disc labels')+btn('order','Change disc order')+btn('resize','Disc count')+
  (complete?'':btn('bays','Manage bays')+btn('mode','Rip mode · '+modes[active.rip_mode||'manual']))+'</div>'+
  (complete?'':'<p>'+modeHelp[active.rip_mode||'manual']+'</p>')+'</section>'+
  duplicateAlerts()+
  (complete?'<div class="box next-action"><div><h2>All discs accounted for</h2><p>Review episodes, extras and final filenames.</p></div>'+btn('nameSeries','Name series','primary')+'</div>':loadingPanel())+
  '<div class="bay-board">'+[...active.drives].sort(bayOrder).map(path=>bayCard(path,label)).join('')+'</div>'+
  '<section class="box" id="detail"></section>'+
  (remaining?'<details class="box disc-order" '+(open?'open':'')+'><summary>Disc order</summary>'+remaining+'</details>':'');
 $('.disc-order>summary')?.addEventListener('click',event=>orderOpen.set(active.id,!event.currentTarget.parentElement.open));
 if(old)$('#detail').replaceWith(old);
 else if(liveCard(current()))$('#detail').hidden=true;
 else detail();
 const card=$('[data-card="'+selected+'"]');
 if(card&&!liveCard(current())){
  card.querySelector('.bay-content').append($('#detail'));
  if(!inspectionState.has(card.dataset.inspection)&&current().state==='selecting')card.open=true;
 }
 for(const item of $$('.bay-row [data-card]')){
  if(Number(item.dataset.card)===selected||liveCard(active.discs.find(x=>x.id===Number(item.dataset.card))))continue;
  item.querySelector('summary').addEventListener('click',e=>{
   e.preventDefault();
   if(dirty&&!confirm('Discard unsaved title selections?'))return;
   dirty=false;selected=Number(item.dataset.card);board();$('[data-card="'+selected+'"]').open=true;
  });
 }
 restoreExpanded();
 if(demo&&card)card.open=true;
 positions.forEach(restoreQueue);
 restoreBay(pos);
 nextPrompt();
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
  selection='<p class="sub">Enter how many discs to include in each season. For discs labeled Seasons 7 and 8, enter 7 through 8 on one row and leave the Season 8 disc count blank. Numbering continues across the boundary. No AI or URL needed.</p>'+
  (pack.layout?'<p class="hint">Suggested layout for your 17 DVDs. Bays 1–8 cover seasons 1 and 2 and the first disc of season 3. Check the remaining counts against the packaging.</p>':'')+
  (seasons.length?'<p class="hint">Aired episodes · '+seasons.map(s=>'S'+pad(s)+' ('+Object.keys(pack.guide[s]).length+')').join(' · ')+'</p>':'')+
  (pack.episodeCounts?'<p class="hint">'+pack.episodeCounts.reduce((a,b)=>a+b,0)+' episodes · '+pack.episodeCounts.map((n,i)=>'S'+pad(i+1)+' ('+n+')').join(' · ')+'</p>':'')+
  (pack.orderNote?'<p class="message review">'+h(pack.orderNote)+'</p>':'')+references(pack.references)+
  '<div id="seasons">'+rows+'</div>'+btn('addSeason','+ Add row','small')+
  '<p class="sub" id="batch-help">Review all ready drives together. Select one title per episode and check the proposed order before copying. No episode counts per disc needed.</p>'+
  '<p class="sub" id="per-help">Enter one episode count for all discs or a comma-separated list in disc order, such as 8,8,6. Leave blank to choose titles after each scan.</p>'+advisorPanel();
 }
 main.innerHTML='<section class="box setup"><div id="stepper">'+steps(2)+'</div><div class="eyebrow">'+h(pack.title)+' '+h(pack.year||'')+'</div>'+
 '<form id="setup"><section id="inventory"><h2>Plan the disc order</h2>'+selection+
 '<div class="review-settings"><label>Review method<select name="titleReview">'+(exact?'':'<option value="batch">Review scans together and save approved episodes automatically</option>')+'<option value="mismatch">Review separately when the count differs or is unknown</option><option value="always">Review each disc separately</option></select></label>'+
 (exact?'<label class="check"><input type="checkbox" name="reviewAll" checked> Review filenames even for exact catalog matches</label>':'')+'</div>'+
 '<div id="countHint" class="hint" aria-live="polite"></div><div class="actions">'+btn(captureDefaults?'discOrder':'search','Back')+'<button class="primary">Choose drives</button></div></section>'+
 '<section id="chooseDrives" hidden>'+
 driveFields()+
 '<div id="firstLoad" aria-live="polite"></div><p class="sub">One folder per show · Extras in Featurettes · Minimum length '+h(data.minimum)+'s</p>'+
 '<div class="actions">'+btn('editInventory','Back')+'<button class="primary">'+(demo?'Preview loading plan':'Start series')+'</button></div></section></form></section>';
 updateCounts();
}
function getSetup(form){
 const fields=new FormData(form);
 return {titleReview:fields.get("titleReview"),reviewAll:pack.provider!=="disc"||fields.has("reviewAll"),key:packKey,title:pack.title,year:pack.year,total:details.total,seasonCount:details.seasonCount,media:details.media,
  selection:fields.getAll('selection'),drives:fields.getAll('drives'),
  seasons:$$('.season').map(row=>Object.fromEntries([...row.querySelectorAll('input')].map(i=>[i.name,i.disabled||i.value.trim()===''?null:(i.name==='totals'||i.name==='per'&&i.value.includes(','))?i.value.split(',').map(Number):Number(i.value)]))).filter(x=>x.count>0).sort((a,b)=>a.s-b.s||a.disc-b.disc)};
}
function orderFor(x){
 if(pack.provider==='disc')return pack.discs.filter(d=>x.selection.includes(d.s+'.'+d.d));
 return x.seasons.flatMap(r=>Array.from({length:Math.min(r.count,100)},(_,i)=>({s:r.s,d:r.disc+i,through:r.through>r.s?r.through:null})));
}
function groupSizes(row){
 if(row.totals)return row.totals;
 return Array.from({length:Math.min(999,row.through-row.s+1)},(_,i)=>{
  const guide=pack.guide?.[row.s+i]||{},n=Object.keys(guide).length;
  return Array.from({length:n},(_,k)=>k+1).every(k=>k in guide)?n:0;
 });
}
function checkOrder(x,order){
 for(const row of x.seasons){
  if(row.through!=null&&row.through<row.s)return 'Through season must be at least the starting season.';
  if(row.through>row.s){
   const sizes=groupSizes(row);
   if(sizes.length!==row.through-row.s+1||sizes.some(n=>!Number.isInteger(n)||n<1||n>9999))return 'Enter the episode totals for seasons '+row.s+'–'+row.through+' in order.';
   const planned=Array.isArray(row.per)?row.per.reduce((a,b)=>a+b,0):(row.per||1)*row.count;
   if(row.start>sizes[0]||row.start-1+planned>sizes.reduce((a,b)=>a+b,0))return 'Planned episodes exceed the combined season range.';
   if(x.seasons.some(r=>r!==row&&r.s>=row.s&&r.s<=row.through))return 'Leave the disc counts blank for seasons already included in a combined row.';
  }
  if(row.per==null)continue;
  const counts=[].concat(row.per);
  if((Array.isArray(row.per)&&counts.length!==row.count)||counts.some(n=>!Number.isInteger(n)||n<1||n>100))return 'Season '+row.s+' · Enter one episode count or '+row.count+' counts separated by commas (1–100).';
 }
 const n=order.length;
 if(!n)return 'Include at least one disc to continue.';
 if(n>300||order.some(d=>d.d>999))return 'Check the disc counts and starting disc numbers.';
 if(new Set(order.map(d=>d.s+'.'+d.d)).size!==n)return 'Two rows request the same season and disc. Adjust the first disc or count.';
 if(x.total&&n>+x.total)return 'The plan includes more discs than the full set.';
 if(x.seasonCount&&new Set(x.seasons.length?x.seasons.flatMap(r=>Array.from({length:(r.through||r.s)-r.s+1},(_,i)=>r.s+i)).filter(Boolean):order.filter(d=>d.s).map(d=>d.s)).size>+x.seasonCount)return 'The plan includes more seasons than the set.';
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
 const batch=$('[name=titleReview]').value==='batch';
 if($('#per-help'))$('#per-help').hidden=batch;
 if($('.advisor'))$('.advisor').hidden=batch;
 if($('#batch-help'))$('#batch-help').hidden=!batch;
 for(const el of $$('.season')){
  const per=el.querySelector('[name=per]');
  per.disabled=batch;per.closest('label').hidden=batch;
  const s=Number(el.querySelector('[name=s]').value),through=Number(el.querySelector('[name=through]').value);
  const totals=el.querySelector('.season-totals');
  totals.hidden=through<=s;
  if(totals.hidden)continue;
  const sizes=groupSizes({s,through});
  totals.querySelector('small').textContent=sizes.every(Boolean)?'Guide · '+sizes.join(' + ')+' episodes. Leave blank to use these counts.':'Enter one total per season, separated by commas.';
 }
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
 const expected=d.capture?discName(d):'Season '+d.s+', Disc '+d.d;
 showDialog('Is this '+(d.through?discName(d):expected)+'?', '<form id="confirm-disc">'+
  '<p><b>'+h(active.title)+' · '+h(drive(d.drive))+'</b><br>Original label <code>'+h(d.label||'No label')+'</code></p>'+
  '<p>'+h(d.evidence||'Check the printed disc.')+'</p>'+
  '<div class="fields"><label>'+(d.capture?'Box position':'Season and disc')+'<input '+(d.capture?'readonly ':'')+'name="position"  required maxlength="80" autocomplete="off" value="'+expected+'"></label></div>'+
  (d.through?'<small>The first season identifies the combined set.</small>':'')+'<small>'+(d.capture?'Confirm the box position or replace the disc.':'Edit the assignment or press Enter to confirm.')+' Other drives can continue.'+(demo?'':' Unanswered requests time out after 30 minutes by default.')+'</small>'+
  '<p role="alert" id="confirm-error" hidden></p>'+
  '<div class="actions">'+btn('close','Later','quiet')+btn('replaceDisc','Eject and replace disc','quiet')+'<button type="submit" class="primary">Confirm</button></div>'+
  (gaps.length>1?'<small>'+gaps.length+' bays need confirmation</small>':'')+'</form>');
 const input=$('#confirm-disc input');input.focus();input.select();
}
function currentPromptPosition(){
 return active.title_review==='capture'?'Season 1, Disc '+promptDisc.d:$('#confirm-disc input').value;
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
 return active.loading?active.discs.find(d=>d.id===active.loading.queue[0]):(active.discs.find(d=>d.state==='insert'&&!d.deferred)||active.discs.find(d=>d.state==='insert'));
}
function loadingPanel(){
 if(!active.active||demo&&!active.replay)return '';
 const d=loadingDisc(),run=active.loading;
 if(!d)return '';
 const open=run?.tray;
 const text=d.capture&&d.attempts?.length&&d.state==='insert'?'Retry in assigned bay':d.state==='confirming'?'Confirm the disc in':d.state==='checking'?'Checking the disc in':open?'Load this drive':d.capture?'Next in box order':'Next drive';
 const flexible=d.capture&&!d.attempts?.length&&d.state==='insert';
 const title=(flexible&&!open?'':h(drive(d.drive))+' · ')+h(d.user_label?discName(d)+' · '+d.user_label:discName(d));
 const hint=d.state==='confirming'?'Check the printed disc before continuing.':open?(demo?'Simulated open tray. Load the recorded label to continue.':
  'Insert the requested disc and close the tray. Wait for ARM to identify it.') :
  flexible?'Insert in any free selected bay, or open '+h(badge(d.drive))+' with guided loading. Wait for detection before loading another disc.':
  'One empty tray opens at a time. The next opens after identification. Keep this page visible.';
 const action=d.state==='confirming'?btn('askExample','Confirm disc','primary','data-disc="'+d.id+'"'):
  d.state==='checking'?'':open?(demo?btn('insertOne','Insert recorded disc','primary'):''):
  btn('guideTrays',run?'Open next tray':(demo?'Simulate guided loading':'Start guided loading'),'primary');
 return '<section class="box load-guide"><div><div class="eyebrow">'+text+'</div><h3>'+title+'</h3><p class="sub">'+hint+'</p>'+
  (d.capture&&open&&d.state==='insert'?'<p>'+(open==='already_open'?'Drive reports an open tray. ':'')+'No response? Retry an empty tray or use Manage bays to move this disc.</p>'+btn('retryTray','Retry empty tray','small'):'')+'</div>'+
  '<div class="buttons">'+action+(run?btn('stopGuide','Stop guiding','small'):'')+'</div></section>';
}
function applyLoadingResult(result){
 if(dirty||renameTargets){data=result;active=data.current;last=JSON.stringify(result);board(true);}
 else view(result,active?.title_review==='capture'?selected:result.current?.loading?.queue[0]||selected);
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
 if(active.title_review==='capture'&&active.discs.some(d=>!['verified','partial'].includes(d.state))){captureBoard(keep);return;}
 const discs=active.discs, done=discs.filter(d=>['verified','partial'].includes(d.state)), pending=discs.filter(d=>d.state==='review');
 const saved=done.concat(discs.filter(d=>d.repair).map(d=>d.repair.original));
 const total=saved.reduce((sum,d)=>sum+d.files.reduce((n,f)=>n+(!f.skip&&f.a?1+f.b-f.a:0),0),0);
 const extras=saved.reduce((sum,d)=>sum+d.files.filter(f=>!f.skip&&!f.a).length,0);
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
 nextAction()+'<p>'+(active.title_review==='capture'?btn('labels','Disc labels'):'')+btn('inventory','Review seasons')+' <a class="manual-report" href="/series/report?id='+encodeURIComponent(active.id)+'">Download manual follow-up report (CSV)</a></p>'+(active.loading?loadingPanel():'')+'<section class="box queue"><div class="row"><h3>Disc queue</h3><div class="stats muted">'+
 [['ripping','↻ Ripping'],['checking','… Scanning'],['verified','✓ Complete'],['review','? Review'],['blocked','! Needs attention']].map(([s,t])=>'<span class="cell">'+t+'</span>').join('')+'</div></div>'+
 '<div class="strip">'+discs.map(d=>{const season=d.capture||lastS===d.s?'':'<b>S'+pad(d.s)+(d.through?'–S'+pad(d.through):'')+' · '+discs.filter(x=>x.s===d.s&&x.state==='verified').length+'/'+discs.filter(x=>x.s===d.s).length+'</b>';lastS=d.s;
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
 if(d.awaiting_selection)return d.reason||'No titles selected. Retry to scan again.';
 if(/database is locked|Session[.]rollback|transaction has been rolled back/i.test(d.reason||''))return 'ARM could not update its job database because another operation held a write lock. This is an application error, not a disc-read failure. Once the bay is idle, retry the disc. Existing RAW files are kept.';
 const files=(d.files||[]).filter(f=>!f.skip),missing=files.filter(f=>f.progress?.status==='missing');
 const bad=files.filter(f=>f.progress?.status==='partial');
 if(missing.length||bad.length)return [missing.length?missing.length+' of '+files.length+' required files were not written ('+missing.map(f=>f.name).join(', ')+').':'',bad.length?bad.length+' files failed checks ('+bad.map(f=>f.name).join(', ')+').':'','Recheck the saved files or re-rip. All RAW files are kept.'].filter(Boolean).join(' ');
 return d.check_summary||(/^Check RAW[.]/.test(d.reason||'')?'The previous file check failed. Recheck saved files to exclude Play All and update the result. All RAW files are kept.':d.reason)||'This disc needs attention. All RAW files are kept.';
}
function nextAction(){
 const problem=active.discs.find(d=>d.state==='blocked'||(d.state==='insert'&&d.attempts?.length)),load=loadingDisc();
 const ready=active.discs.find(d=>d.state==='review');
 const gap=active.discs.find(d=>d.state==='partial');
 const scan=active.discs.find(d=>d.state==='selecting'&&!d.selected_titles),primary=scan||problem||ready||gap;
 return '<section class="box next-action"><div><h2>Next action</h2>'+
  (primary?'<p>'+h(badge(primary.drive)+' · '+discName(primary)+(scan?' · choose titles before ripping':problem?' needs attention':ready?' is ready to review':' has missing titles'))+'</p>'+btn(scan&&active.title_review==='batch'?'reviewScans':'select',scan&&active.title_review==='batch'?'Review scans ('+readyScans().length+')':scan?'Choose titles':problem?'Resolve problem':ready?'Review episodes':'Review gap','primary','data-disc="'+primary.id+'"'):'<p>'+(load?'Ready for the next disc.':'No action needed.')+'</p>')+
  (load&&!active.loading?'<p class="next-load">Load next: <b>'+h(badge(load.drive)+' · '+discName(load))+'</b></p>'+btn('guideTrays','Open '+h(badge(load.drive)),primary?'small':'primary'):'')+'</div>'+btn('sound',soundOn?'Sound on':'Sound off','quiet small')+'</section>';
}
function titleGroup(f){
 return (f.scan_name||f.name||'').match(/^[a-z]([12])_t\d+\.mkv$/i)?.[1]||'';
}
function grouped(d){
 const groups=d.files.map(titleGroup);
 const count=groups.filter(g=>g==='1').length;
 return count>=2&&count===groups.filter(g=>g==='2').length;
}
function sizeLabel(f){
 const bytes=f.stamp?.[2]||f.progress?.bytes||f.expected_bytes;
 return bytes?(f.stamp?.[2]||f.progress?.bytes?'':'~')+Math.round(bytes/1e6).toLocaleString()+' MB':'Size unknown';
}
function pickControls(d,scan){
 const groups=grouped(d);
 const choices=(groups?['1','2']:[]).map(n=>btn('pick','Only group '+n+' ('+d.files.filter(f=>titleGroup(f)===n).length+')','small','data-group="'+n+'"')).join('');
 if(d.repair)return '<div class="pick-controls"><strong id="picked" aria-live="polite"></strong>Confirm the episode number for each recovered title.</div>';
 const count=d.episode_count;
 return '<div class="pick-controls"><strong id="picked" aria-live="polite"></strong>'+
  (d.capture?'':'<span>'+(count?count+' episodes expected':'Episode count unknown')+'</span>')+
  choices+btn('pick','All','small','data-group="all"')+btn('pick','None','small','data-group="none"')+'</div>'+
  (groups?'<p class="review-hint">Two filename groups detected. Choose a group or individual titles. The digit before _t identifies the group, not the episode.</p>':'')+
  (scan?'':numberControls(d,startingEpisode(d),false));
}
function numberControls(d,first,renaming){
 return '<div class="pick-controls numbering">'+
  seasonSelect(d,renaming?d.files.find(f=>!f.skip&&f.a)?.s:d.sizes?groupContext(d).start?.s:d.s,'first-season')+
  field('First episode on Disc '+h(d.d),'first',first,1)+
  btn('renumber',renaming?'Renumber in track order':'Number selected in order','small')+
  '<span id="numberPreview" aria-live="polite"></span></div>';
}
function numberPlan(first,inputs,d,season){
 let next=Number(first);
 if(!Number.isInteger(next)||next<1||next>9999)return null;
 const plan=[];
 for(const input of inputs){
  if(input.disabled||['X','SKIP'].includes(input.value.trim().toUpperCase()))continue;
  if(d?.sizes&&next===d.sizes[season-d.s]+1&&plan.length){season++;next=1;}
  const [a,b]=input.value.split('-').map(Number),end=next+(b>a?b-a:0);
  if(d?.sizes&&(!d.sizes[season-d.s]||end>d.sizes[season-d.s]))return null;
  if(end>9999)return null;
  plan.push({input,start:next,end,season});
  next=end+1;
 }
 return plan;
}
function updateNumberPreview(){
 const output=$('#numberPreview');
 if(!output)return;
 const plan=numberPlan($('input[name=first]').value,$$('.mapping'),current(),Number($('.first-season')?.value));
 if(!plan&&current()?.sizes){output.textContent='Check the starting number and season limits. A single file cannot span two seasons.';return;}
 if(!plan){output.textContent='Enter the episode number for the first selected file on this disc.';return;}
 if(!plan.length){output.textContent='Select an episode file to preview numbering.';return;}
 const first=plan[0].start,last=plan.at(-1).end;
 if(current()?.sizes){output.textContent='Proposed sequence · S'+pad(plan[0].season)+'E'+pad(first)+' → S'+pad(plan.at(-1).season)+'E'+pad(last);return;}
 output.textContent='First selected episode → E'+pad(first)+(last>first?' · Last → E'+pad(last):'')+'. Extras and unchecked files are skipped.';
}
function readyScans(){
 return active.discs.filter(d=>d.state==='selecting'&&!d.selected_titles).sort((a,b)=>a.s-b.s||a.d-b.d);
}
function scanHints(d){
 const times=d.files.filter(f=>!f.possible_play_all).map(f=>f.sec).sort((a,b)=>a-b);
 const typical=times[Math.floor((times.length-1)/2)];
 const repeated=grouped(d);
 return d.files.map(f=>{
  if(f.possible_play_all)return 'Possible Play All';
  if(repeated&&titleGroup(f))return 'Choose a version';
  if(times.length>=3&&f.sec<typical*.55)return 'Possible extra';
  if(times.length>=3&&f.sec>typical*1.6)return 'Check long title';
  return '';
 });
}
function scanFirst(d,ends){
 if(!d.first_unknown)return d.first;
 const prev=active.discs.find(x=>x.s===d.s&&x.d===d.d-1);
 if(!prev)return null;
 if(ends.has(prev.id))return ends.get(prev.id);
 if(prev.state==='verified'){
  const last=Math.max(0,...prev.files.filter(f=>!f.skip&&f.a).map(f=>(d.sizes||[]).slice(0,f.s-d.s).reduce((x,y)=>x+y,0)+f.b));
  return last?last+1:null;
 }
 return ['selecting','ripping','verifying','publishing'].includes(prev.state)?prev.approved_next:null;
}
function scanPoint(d,n){
 if(!n)return null;
 if(d.sizes)return groupPoint(d,n);
 const guide=active.guide?.[d.s];
 return n<=9999&&(!guide||!Object.keys(guide).length||n in guide)?{s:d.s,a:n}:null;
}
function scanSection(d){
 const hints=scanHints(d);
 const groups=grouped(d)?['1','2'].map(g=>btn('scanPick','Group '+g,'small','data-group="'+g+'"')).join(''):'';
 return '<section class="scan-disc" data-disc="'+d.id+'"><h3>'+h(discName(d)+' · '+badge(d.drive))+'</h3>'+
  '<div class="actions">'+groups+btn('scanPick','All','small','data-group="all"')+btn('scanPick','None','small','data-group="none"')+
  '<strong class="scan-count"></strong></div>'+
  d.files.map((f,i)=>'<label class="scan-row"><input type="checkbox" class="scan-check" '+(hints[i]?'':'checked')+'>'+
  '<b>'+h(f.name)+'<small>'+h(hints[i])+'</small></b><span>'+duration(f.sec)+'</span><span>'+sizeLabel(f)+'</span><strong></strong></label>').join('')+'</section>';
}
function reviewScans(){
 const discs=readyScans();
 if(!discs.length)throw Error('No scans are waiting.');
 const pending=active.discs.filter(d=>['checking','confirming'].includes(d.state)).length;
 showDialog('Review scanned titles','<div id="scan-review"><p>'+discs.length+' ready'+(pending?' · '+pending+' still being checked. Close and reopen to include them.':'.')+
  ' Check the DVD order. Each checked title becomes one episode. Unchecked titles stay on the disc. A disc with no selections stays waiting.</p>'+
  discs.map(scanSection).join('')+'<div class="scan-footer"><p id="scan-summary" aria-live="polite"></p>'+
  btn('commitScans','Rip and save','primary')+btn('close','Back')+'</div></div>');
 updateScans();
}
function updateScans(){
 const ends=new Map(),requests=[];
 let total=0,error='';
 for(const d of readyScans()){
  const section=$('#scan-review [data-disc="'+d.id+'"]'),choices=[];
  let next=scanFirst(d,ends);
  section.querySelectorAll('.scan-row').forEach((row,i)=>{
   const label=row.querySelector('strong');
   label.title='';
   if(!row.querySelector('input').checked){label.textContent='Skipped';return;}
   total++;
   const point=scanPoint(d,next);
   if(!point){
    label.textContent=next?'Outside guide':'Waiting';
    error=error||(next?'Check the season limit or deselect extra titles.':'Select or finish the preceding disc first.');
    return;
   }
   next++;
   choices.push({index:d.files[i].index,...point});
   label.textContent=number(point);
   label.title=active.guide?.[point.s]?.[point.a]||'';
  });
  section.querySelector('.scan-count').textContent=section.querySelectorAll('input:checked').length+' of '+d.files.length+' selected';
  if(choices.length){
   ends.set(d.id,next);
   requests.push({disc:d.id,job:d.job,choices});
  }
 }
 $('#scan-summary').textContent=error||(!total?'Select titles to rip.':total+' episode'+(total===1?'':'s')+' on '+requests.length+' disc'+(requests.length===1?'':'s')+'. Save automatically after verification.');
 $('[data-action="commitScans"]').disabled=!!error||!total;
 return error?[]:requests;
}
function scanList(d){
 if(d.selected_titles)return '<p class="message review">Selection received. Waiting for MakeMKV…</p>';
 if(d.capture)return captureScan(d);
 const reason=!d.episode_count?'Expected episode count unknown.':d.files.length+' titles found · '+d.episode_count+' episodes expected.';
 return '<p class="message review"><b>'+reason+'</b> Choose titles to rip from '+h(badge(d.drive))+'. Sizes are estimates. Review episode names after copying.</p>'+
  pickControls(d,true)+d.files.map((f,i)=>'<label class="scan-row"><input type="checkbox" class="save-file" data-i="'+i+'" '+(d.episode_count===d.files.length?'checked':'')+'><b>'+h(f.name)+'</b><span>'+duration(f.sec)+'</span><span>'+sizeLabel(f)+'</span></label>').join('')+
  '<div class="actions">'+btn('copySelected','Rip selected titles','primary')+'<small>Unchecked titles will not be copied.</small></div>';
}
function updatePicks(){
 const boxes=$$('.save-file'),selected=boxes.filter(el=>el.checked);
 if(!boxes.length)return;
 $('#picked').textContent=selected.length+' of '+boxes.length+' selected';
 const action=$('[data-action="copySelected"],[data-action="approve"]');
 if(action){
  action.disabled=!selected.length;
  action.textContent=action.dataset.action==='copySelected'?'Rip selected titles ('+selected.length+')':'Review selected files ('+selected.length+')';
 }
}
function ranges(nums){
 const parts=[];
 for(const n of [...new Set(nums)].sort((a,b)=>a-b)){
  if(parts.length&&parts.at(-1)[1]+1===n)parts.at(-1)[1]=n;
  else parts.push([n,n]);
 }
 return parts.map(([a,b])=>'E'+pad(a)+(b===a?'':'–'+pad(b))).join(', ')||'None';
}
function episodeNumbers(rows,s){
 return rows.filter(f=>!f.skip&&f.s===s&&f.a>0).flatMap(f=>Array.from({length:(f.b||f.a)-f.a+1},(_,i)=>f.a+i));
}
function inventoryPanel(stock){
 const seasons=[...new Set([...(active.title_review==='capture'?Object.keys(active.guide||{}).map(s=>({s:+s})):active.discs),...stock.files].flatMap(d=>d.sizes?d.sizes.map((_,i)=>d.s+i):[d.s]))].sort((a,b)=>a-b);
 return '<p>'+h(active.title)+' · '+stock.files.length+' episode MKVs in the completed folder. Coverage uses filenames. RAW counts include unverified titles.</p>'+
  seasons.map(s=>{
   const group=active.discs.find(d=>d.sizes&&d.s<=s&&d.through>=s);
   const guide=group?Array.from({length:group.sizes[s-group.s]},(_,i)=>i+1):Object.keys(active.guide?.[s]||{}).map(Number);
   const found=episodeNumbers(stock.files,s);
   const gaps=guide.filter(n=>!found.includes(n)),duplicates=found.filter((n,i)=>found.indexOf(n)!==i);
   const discs=active.discs.filter(d=>d.capture?episodeNumbers(d.files,s).length:d.s===s||(d.through>=s&&d.s<s));
   return '<section class="season-review"><h3>Season '+s+'</h3><p>On disk · '+ranges(found)+'</p>'+
    (guide.length?'<p class="'+(gaps.length?'size-warning':'')+'">'+(guide.length-gaps.length)+' of '+guide.length+(group?' planned':' guide')+' episodes present'+(gaps.length?' · Missing '+ranges(gaps):'')+'</p>':'<p>No episode guide</p>')+
    (duplicates.length?'<p class="size-warning">Overlapping names · '+ranges(duplicates)+'</p>':'')+
    discs.map(d=>btn('inspectDisc','<b>Disc '+d.d+'</b><span>'+h(status[d.state])+(d.episode_count?' · '+d.episode_count+' expected':'')+'</span><span>'+
     (['partial','verified'].includes(d.state)?ranges(episodeNumbers(d.files,s)):h(stock.raw[d.id]||0)+' in RAW')+'</span>','inspect-disc','data-disc="'+d.id+'"')).join('')+'</section>';
  }).join('')+stock.issues.map(x=>'<p class="size-warning">'+h(x)+'</p>').join('');
}
function episodeSummary(d,rows){
 if(d.capture)return [...new Set(rows.filter(f=>f.a).map(f=>f.s))].map(s=>'S'+pad(s)+' '+ranges(episodeNumbers(rows,s))).join(' · ')||'None';
 if(!d.sizes)return ranges(episodeNumbers(rows,d.s));
 return d.sizes.map((_,i)=>d.s+i).filter(s=>episodeNumbers(rows,s).length).map(s=>'S'+pad(s)+' '+ranges(episodeNumbers(rows,s))).join(' · ')||'None';
}
function previewSave(d,rows){
 const kept=rows.filter(f=>!f.skip),seasons=[...new Set(kept.map(f=>f.s))],episodes=seasons.flatMap(s=>episodeNumbers(kept,s));
 const others=active.discs.filter(x=>x!==d&&['verified','partial','publishing'].includes(x.state));
 const warnings=[];
 for(const s of seasons){
  const selected=episodeNumbers(kept,s);
  for(const other of [...others,...(d.repair?[d.repair.original]:[])]){
   const overlap=episodeNumbers(other.files,s).filter(n=>selected.includes(n));
   if(overlap.length)warnings.push('S'+pad(s)+' '+ranges(overlap)+' already assigned to '+discName(other)+'.');
  }
 }
 if(d.repair&&kept.some(f=>!f.a))warnings.push('Assign an episode number to each recovered title.');
 const conflict=warnings.length>0;
 for(const s of seasons){
  const guide=active.guide?.[s],outside=guide&&episodeNumbers(kept,s).filter(n=>!guide[n]);
  if(outside?.length)warnings.push('Outside the guide · S'+pad(s)+' '+ranges(outside));
 }
 if(!d.repair&&d.episode_count&&episodes.length!==d.episode_count)warnings.push(episodes.length+' episode numbers assigned · '+d.episode_count+' expected. Check extras, ranges and gaps.');
 if(d.incomplete||d.state==='partial')warnings.push('Check the gap left by missing titles.');
 const list=rows.map((r,i)=>{
  if(r.skip)return '';
  const f=d.files[i];
  return '<li><b>'+h(filename(d,r))+'</b><small>'+h(renameTargets?f.target:f.name)+' · '+duration(f.duration||f.sec)+' · '+sizeLabel(f)+'</small></li>';
 }).join('');
 showDialog('Review '+discName(d),'<p>'+kept.length+' files · '+episodeSummary(d,kept)+' · '+kept.filter(f=>!f.a).length+' extras</p>'+
  warnings.map(x=>'<p class="size-warning">'+h(x)+'</p>').join('')+'<ul class="save-preview">'+list+'</ul>'+
  (!renameTargets?'<p>'+ (rows.length-kept.length)+' unchecked · Only selected files will be published.</p>':'')+
  '<div class="actions">'+btn('close','Back to titles')+(conflict?'':btn('commitFiles',renameTargets?'Rename files':'Save selected files','primary'))+'</div>');
}
function episodeOptions(d,s,value){
 const guide=active.guide?.[s]||{};
 const numbers=d.sizes?Array.from({length:d.sizes[s-d.s]},(_,i)=>String(i+1)):Object.keys(guide);
 return '<option value="">Choose episode</option>'+numbers.map(n=>'<option value="'+n+'" '+(value===n?'selected':'')+'>'+h('E'+pad(n)+(guide[n]?' · '+guide[n]:''))+'</option>').join('');
}
function episodeEditor(d,f,i,renaming=false,checked=!f.skip){
 const shown=f.suggestion&&!f.skip?{...f,...f.suggestion,unresolved:false}:f;
 const s=shown.s??d.s,guide=active.guide?.[s]||{},value=mapping(shown),locked=!!(f.check_error||f.play_all_candidate);
 const options=episodeOptions(d,s,value);
 return '<div class="episode-editor">'+seasonSelect(d,s,'row-season')+'<label>Episode<select class="episode-choice" data-i="'+i+'" '+(!checked||locked?'disabled':'')+'>'+options+'</select></label>'+
  '<div class="file-choices">'+(renaming?'':'<label><input type="checkbox" class="save-file" aria-label="Save '+h(f.name)+'" data-i="'+i+'" '+(checked&&!locked?'checked':'')+' '+(locked?'disabled':'')+'> Save</label>')+btn('setExtra','Extra',value==='X'?'small primary':'small','data-i="'+i+'" '+(locked?'disabled':''))+'</div>'+
  '<details '+(renaming&&(!options||!guide[value])?'open ':'')+'data-inspection="'+h(active.id+'/'+d.id+'/assignment/'+f.index)+'"><summary>'+(renaming?'Episode number or range':'Advanced assignment')+'</summary><input aria-label="Episode or extra for track '+(i+1)+'" class="mapping" maxlength="9" placeholder="Episode or range" value="'+h(value)+'" '+(locked?'readonly':'')+'><small>Episode range, X for extra'+(renaming?'.':', SKIP to exclude.')+'</small></details></div>';
}
function retryBayOptions(disc){
 const format=String(disc.format||'').toLowerCase().replace(/[^a-z0-9]/g,'');
 const bd=format.includes('bluray')||/^(bd|uhd)/.test(format)||(!format.startsWith('dvd')&&active.media==='bd');
 return data.drives.filter(d=>active.drives.includes(d.path)&&!active.disabled_drives?.includes(d.path)&&!d.busy&&!d.offline&&(!bd||d.bd)&&
  !active.discs.some(other=>other.id!==disc.id&&other.drive===d.path&&(other.state==='insert'&&other.attempts?.length||['replacing','confirming','checking','selecting','ripping','verifying','publishing','blocked'].includes(other.state))))
  .sort((a,b)=>bayOrder(a.path,b.path)).map(d=>'<option value="'+h(d.path)+'" '+(d.path===disc.drive?'selected':'')+'>'+h(drive(d.path))+(d.path===disc.drive?' · current bay':'')+'</option>').join('');
}
function groupPoint(d,ordinal){
 if(!d.sizes||!ordinal)return null;
 for(const [i,n] of d.sizes.entries()){
  if(ordinal<=n)return {s:d.s+i,a:ordinal};
  ordinal-=n;
 }
 return null;
}
function groupContext(d){
 const prev=active.discs.find(x=>x.s===d.s&&x.d===d.d-1&&x.through===d.through&&x.state==='verified');
 const end=Math.max(0,...(prev?.files||[]).filter(f=>!f.skip&&f.a).map(f=>d.sizes.slice(0,f.s-d.s).reduce((a,b)=>a+b,0)+f.b));
 const start=groupPoint(d,d.first_unknown?(end?end+1:0):d.first);
 return {start,last:groupPoint(d,end),next:groupPoint(d,end+1)};
}
function seasonSelect(d,selected,cls){
 if(d.capture&&cls==='row-season')return '<label>Season<input type="number" min="0" max="999" class="row-season" value="'+selected+'"></label>';
 if(!d.sizes)return '';
 return '<label>'+(cls==='first-season'?'Starting season':'Season')+'<select class="'+cls+'">'+d.sizes.map((_,i)=>'<option value="'+(d.s+i)+'" '+(selected===d.s+i?'selected':'')+'>Season '+(d.s+i)+'</option>').join('')+'</select></label>';
}
function previousNumbering(d){
 const previous=active.discs?.find(x=>x.s===d.s&&x.d===d.d-1);
 const saved=['verified','partial'].includes(previous?.state);
 const last=saved?Math.max(0,...episodeNumbers(previous.files||[],d.s)):0;
 return {saved,last,partial:previous?.state==='partial'};
}
function startingEpisode(d){
 if(d.sizes)return groupContext(d).start?.a||'';
 if(!d.first_unknown)return d.first||1;
 const {last,partial}=previousNumbering(d);
 return last&&!partial?last+1:'';
}
function numberingContext(d){
 if(d.capture)return '';
 if(d.sizes){
  const {start,last,next}=groupContext(d);
  return '<p class="review-hint">'+(last?'The last numbered episode on Disc '+(d.d-1)+' was <b>'+number(last)+'</b>. '+(next?'The next in sequence would be <b>'+number(next)+'</b>. ':''):'')+
   (start?'Planned start · '+number(start)+'.':'Confirm a starting season and episode before numbering.')+'</p>';
 }
 if(d.d===1)return '<p class="review-hint">Season '+h(d.s)+' normally starts at E01.</p>';
 const {saved,last,partial}=previousNumbering(d);
 const planned=!d.first_unknown&&d.first?' The planned start for Disc '+h(d.d)+' is <b>E'+pad(d.first)+'</b>.':'';
 const prior='Disc '+h(d.d-1);
 if(!saved)return '<p class="review-hint">The last episode on '+prior+' is not confirmed.'+planned+'</p>';
 if(!last)return '<p class="review-hint">'+prior+' has no saved episode numbers.'+planned+'</p>';
 return '<p class="review-hint">The last numbered episode on '+prior+' was <b>E'+pad(last)+'</b>. The next in sequence would be <b>E'+pad(last+1)+'</b>.'+
  (partial?' Check for numbering gaps before using this number.':'')+'</p>';
}
function detail(){
 const d=current();if(!d)return;
 const done=['verified','partial'].includes(d.state),renaming=done&&!!renameTargets;
 const capture=d.capture&&!d.repair&&!done;
 const review=d.state==='review'&&!capture||renaming,blocked=d.state==='blocked';
 const list=d.files||[],included=list.filter(f=>!f.skip);
 let content='';
 if(d.before_add&&['blocked','insert'].includes(d.state)){
  content='<p class="message">'+h(d.reason)+'</p>'+btn('restoreCapture','Restore original capture');
 }
 else if(d.state==='selecting'){
  content=scanList(d);
  if(active.title_review==='batch'&&!d.selected_titles){
   content='<div class="actions">'+btn('reviewScans','Review all ready discs','primary')+'</div>'+
    '<details class="separate-scan"><summary>Rip this disc separately and name files later</summary>'+content+'</details>';
  }
 }
 else if(capture&&['ripping','verifying','review','publishing'].includes(d.state)){
  const omitted=d.skipped_titles?.filter(f=>f.manual_skip)||[];
  if(d.state==='review'&&omitted.length&&!d.incomplete&&!d.draft&&!d.saved_names){
   content='<div class="message review">'+(d.timeout_used?'Started after the review timer expired. ':'')+
    btn('additional','Rip additional titles ('+omitted.length+')')+'</div>';
  }
  content+=(d.state==='review'?'<p class="message review">'+h(d.reason||'Verified in RAW.')+'</p>':'')+captureStatus(d);
 }
 else if(d.repair&&['blocked','insert'].includes(d.state)){
  content='<p class="message">'+h(d.state==='blocked'?problemSummary(d):'Load '+discName(d)+' in '+badge(d.drive)+'. Only missing titles will be recovered.')+'</p>'+
   btn('retry','Retry missing titles · choose bay','primary')+btn('openRaw','Open RAW file list','quiet');
 }
 else if(blocked)content='<p class="message blocked">'+h(problemSummary(d))+'</p><div class="recovery-actions">'+
  btn('recheck','Recheck saved files','primary')+btn('retryMissing','Re-rip missing / failed · keep partials')+
  btn('retry','Rescan disc · choose titles again')+btn('acceptPartial','Skip missing / failed files · review the rest')+btn('openRaw','Open RAW file list','quiet')+'</div>';
 else if(d.state==='insert'&&d.attempts?.length){
  const previous=d.attempts[d.attempts.length-1];
  content='<p class="message blocked">Previous attempt: '+h(problemSummary(previous))+'</p><p class="review-hint">Re-rip pending in '+h(badge(d.drive))+'. Load the disc there, or choose another empty bay below. Previous RAW files are kept.</p><div class="recovery-actions">'+btn('retryMissing','Re-rip missing / failed · choose bay','primary')+btn('retry','Rescan disc · choose bay')+btn('acceptPartial','Skip missing / failed files · review the rest')+'</div>';
 }
 else if(done&&!renaming)content='<p class="message '+(d.state==='partial'?'review':'verified')+'">'+included.length+' files saved'+(d.state==='partial'?' · some episodes are still missing.':'.')+'</p><ul class="episode-summary">'+included.map(f=>'<li>'+h(number(f)+(f.title?' · '+f.title:''))+'</li>').join('')+'</ul>'+(d.state==='partial'?'<div class="recovery-actions">'+btn('retryGaps','Re-rip missing titles','primary')+btn('openRaw','Open RAW file list','quiet')+'</div>':'')+btn('editNames','Rename MKV files');
 else if(d.state==='confirming')content='<p class="message review">Confirm the printed disc label in '+h(badge(d.drive))+'.</p>'+btn('confirmLoad','Confirm disc','primary');
 else if(list.length){
  if(renaming){
   const first=included.find(f=>f.a)?.a;
   content+=numberingContext(d)+'<p class="message review">Rename completed MKVs. Check each current and proposed filename before saving. Excluded files stay unchanged.</p>'+
    (first&&!d.capture?numberControls(d,first,true):'')+
    (d.state==='partial'?'<p class="review-hint">Check numbering gaps for missing episodes after renumbering.</p>':'');
  }else if(review&&d.repair)content+='<p class="message review">Already saved on this disc · '+episodeSummary(d,d.repair.original.files)+'. Check the recovered title before choosing its episode number.</p>';
  else if(review)content+=numberingContext(d)+(d.incomplete?'<p class="message blocked">Missing or failed files will be skipped. Keep their episode-number gaps; the manual follow-up report records them.</p>':'')+'<p class="message review">Check Save for the titles you want. Unchecked files stay in RAW. Mark bonuses as Extra before numbering.</p>'+
   (list.some(f=>f.suggestion)?'<p class="review-hint">Suggestions use the preceding disc and aired episode guide. DVD order may differ.</p>':'');
  const manual=review&&!renaming;
  const unchecked=manual&&!d.repair&&!d.saved_names&&d.episode_count&&included.length>d.episode_count;
  const reused=included.filter(f=>f.reused_from).length;
  if(manual&&reused)content+='<p class="review-hint">Reused '+reused+' of '+included.length+' verified files from earlier RAW folders.</p>';
  if(manual)content+=pickControls(d,false);
  content+=list.map((f,i)=>{
   if(renaming&&f.skip)return '<p class="sub">Excluded · '+h(f.name)+'</p>';
   const shown=f.suggestion&&!f.skip?{...f,...f.suggestion,unresolved:false}:f;
   const checked=!f.skip&&!f.check_error&&!f.play_all_candidate&&!unchecked;
   return '<div class="trackrow '+(!checked?'excluded-row':'')+'" data-i="'+i+'"><div><b id="title'+i+'">'+h(f.missing_episode?.a?'Missing '+number(f.missing_episode)+' · '+(f.missing_episode.title||f.name):shown.title||f.name)+'</b><span class="duration"> · '+duration(f.duration||f.sec)+' · '+sizeLabel(f)+'</span>'+
    '<small>'+h(renaming?'Current · '+(f.target||filename(d,f)):f.name)+'</small><small>'+(renaming?'Proposed · ':'')+'<span id="target'+i+'">'+h(f.target||filename(d,shown))+'</span></small>'+episodeProgress(d,f)+
    (renaming&&d.capture?previewButton(d,f,i):'')+
    (f.exclusion_reason?'<small>'+h(f.exclusion_reason)+'</small>':'')+
    (review?'<input aria-label="Extra name '+(i+1)+'" class="etitle" placeholder="Extra title" '+(shown.a||shown.unresolved||f.skip?'hidden':'')+' value="'+h(shown.a?'':shown.title)+'">':'')+'</div>'+
    (review?episodeEditor(d,f,i,renaming,checked):'')+'</div>';
  }).join('');
  if(renaming)content+='<div class="actions">'+btn('saveNames','Review MKV filenames','primary')+btn('cancelNames','Cancel')+'</div>';
  else if(review)content+='<div class="actions">'+btn('approve','Review selected files','primary')+'<small>Excluded originals stay in RAW.</small></div>';
 }else content='<p class="blank">'+h(d.state==='insert'?'Waiting for '+discName(d)+' in '+badge(d.drive)+'.':'Waiting for the disc scan.')+'</p>';
 if(capture&&d.state==='queued')content='<p class="blank">Waiting for earlier discs to be loaded. You can edit this label now.</p>';
 if(capture&&d.state==='insert'&&!d.attempts?.length)content='<p class="blank">Insert this disc in any free selected bay.</p>';
 if(d.state==='insert'&&!d.attempts?.length)content+='<div class="recovery-actions">'+(demo?btn('simulate','Simulate disc','primary'):btn('loadSelected',(capture?'Open ':'Load this disc in ')+h(badge(d.drive)),'primary'))+'</div>';
 if(d.repair&&!d.saved_names&&['blocked','insert','review'].includes(d.state))content+=btn('cancelRepair','Return to Saved with gaps','quiet');
 $('#detail').innerHTML='<div class="cardhead"><div><h2 class="disc-identity">'+h(d.capture?identity(d):discName(d))+'</h2>'+(d.capture?btn('editLabel','Edit label','small'):'')+
  (capture&&!(d.before_add&&blocked)&&['selecting','confirming','blocked'].includes(d.state)?cancelButton(d):'')+'<div class="sub">'+h(capture&&d.state==='insert'&&!d.attempts?.length?'Next disc':d.drive?badge(d.drive):'Not assigned to a bay')+'</div></div>'+(capture&&d.state==='review'?'<span>Ripped</span>':tag(d.state))+'</div>'+content+fileInspection(d);
 if(d.state==='selecting'||review&&!renaming)updatePicks();
 if(review&&!renaming&&$$('.save-file:not(:checked)').length)changes(false);
 else if(review)updateNumberPreview();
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
 const percent=d.capture&&writing&&expected&&p.bytes!=null?' · ~'+Math.min(100,Math.floor(100*p.bytes/expected))+'%':'';
 return '<div class="episode-progress"><span>'+h(p.stage)+percent+'</span>'+bar+(warning?'<small class="size-warning">'+h(warning)+'</small>':'')+'</div>';
}

function filename(d,f){
 if(f.skip)return 'Excluded · stays in RAW, no episode name';
 if(f.unresolved)return 'Assign an episode, range, X for an extra, or SKIP';
 if(f.a)return active.title.replaceAll(' ','-')+'-'+number(d.capture&&f.b===f.a+1?{...f,b:f.a}:f)+'.mkv';
 return 'Featurettes/'+(d.capture?'Disc-'+pad(d.d):'S'+pad(d.s)+'D'+pad(d.d))+'-T'+pad(f.index)+' - '+(f.title||'Extra').replace(/[\\/:*?"<>|]+/g,' ').replace(/\s+/g,' ').trim()+'.mkv';
}
function changes(validate){
 const disc=current(),used=new Set();
 const rows=new Map($$('.trackrow').map(row=>[Number(row.dataset.i),row]));
 const assignments=disc.files.map((file,i)=>{
  if(renameTargets&&file.skip)return {index:file.index,skip:true};
  const row=rows.get(i);
  const old=disc.files[i],value=row.querySelector('.mapping'),title=row.querySelector('.etitle');
  const season=row.querySelector('.row-season'),s=season?Number(season.value):old.s;
  const box=row.querySelector('.save-file');
  const v=value.value.trim().toUpperCase(),extra=v==='X',skip=box?!box.checked:v==='SKIP';
  if(box){
   row.classList.toggle('excluded-row',skip);
   row.querySelector('.episode-choice').disabled=skip;
   row.querySelector('[data-action="setExtra"]').disabled=skip;
   if(season)season.disabled=skip;
   value.disabled=skip;
   title.disabled=skip;
   if(skip){
    value.removeAttribute('aria-invalid');
    $('#target'+i).textContent=old.check_error||'Unchecked · stays in RAW';
    return {index:old.index,skip:true};
   }
  }
  const m=v.match(/^(\d{1,4})(?:-(\d{1,4}))?$/);
  let a=extra||skip?0:Number(m?.[1]),b=extra||skip?0:Number(m?.[2]||a);
  const bad=!extra&&!skip&&(!Number.isInteger(s)||s<0||s>999||!m||a<1||b<a||b-a>99||b>9999||(disc.sizes&&b>disc.sizes[s-disc.s]));
  value.setAttribute('aria-invalid',String(bad));
  if(bad){
   $('#title'+i).textContent=old.name;
   row.querySelector('.episode-choice').value='';
   title.hidden=true;$('#target'+i).textContent='Assign an episode, range, X for an extra, or SKIP';
   if(validate)throw Error('Use a valid episode number, range, X or SKIP on row '+(i+1)+'.');
   return null;
  }
  for(let e=a;e&&e<=b;e++){
   const id=s+'.'+e;
   if(validate&&used.has(id))throw Error('Two files cover episode '+e+'.');
   used.add(id);
  }
  if(renameTargets&&skip&&validate)throw Error('Saved files cannot be excluded during rename.');
  const choice=row.querySelector('.episode-choice');
  choice.disabled=skip||Boolean(old.check_error);
  choice.value=a>0&&a===b?String(a):'';
  row.querySelector('[data-action="setExtra"]').classList.toggle('primary',extra);
  row.classList.toggle('excluded-row',skip);
  title.hidden=!extra||skip;
  const suggestion=active.guide?.[s]?.[a]||(s===old.s&&a===old.a?old.title:'')||old.name;
  const f={s,a,b,index:old.index,skip,title:extra?title.value.trim()||'Extra':suggestion};
  $('#title'+i).textContent=extra?old.name:suggestion;
  $('#target'+i).textContent=filename(disc,f);
  return f;
 });
 updateNumberPreview();
 return assignments;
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
 if(event.target.matches('.inline-label')){task(()=>finishLabel(event.target,true));return;}
 if(event.target.id==='confirm-disc'&&promptDisc)task(async()=>{
  const request={...promptDisc,position:currentPromptPosition()};
  try{
   const result=await api('confirm_load',request);
   promptDisc=null;modal.close();
   if(dirty||renameTargets){data=result;active=data.current;last=JSON.stringify(result);board(true);}
   else view(result,request.disc);
  }catch(err){
   const error=$('#confirm-error');error.hidden=false;error.textContent=err.message;
  }
 }).then(continueGuide);
 if(event.target.id==='search')task(search);
 if(event.target.id==='capture')task(async()=>{
  const fields=new FormData(event.target),total=Number(fields.get('total'));
  const drives=fields.getAll('drives');
  if(!drives.length)throw Error('Choose at least one drive.');
  view(await api('start',{key:packKey,title:pack.title,year:pack.year,total,drives,media:details.media,
   driveChoices:driveChoices(event.target),titleReview:'capture',ripMode:fields.get('ripMode')}));
 });
 if(event.target.id==='setup')task(async()=>{
  const request=getSetup(event.target),order=orderFor(request),err=checkOrder(request,order);
  if(err)throw Error(err);
  if(page==='setup'){setupStep(true);return;}
  if(!request.drives.length)throw Error('Select at least one available drive.');
  const first=firstAssignments(request,order);
  if(!first)throw Error('Select an available Blu-ray drive for this set.');
  request.driveChoices=driveChoices(event.target);
  request.drives=request.drives.filter(path=>first.some(x=>x.path===path));
  view(await api('start',request));
 });
 if(event.target.id==='tray')task(async()=>{const value=$('#tray input').value;modal.close();view(await api('simulate',{disc:selected,label:value}),selected);});
});
document.addEventListener('change',e=>{
 if(e.target.matches('[name=ripMode]')){e.target.parentNode.querySelector('.mode-help').textContent=modeHelp[e.target.value];return;}
 if(e.target.matches('.name-file select')){updateSeriesNames();return;}
 if(e.target.matches('[name=titleReview]')){updateCounts();return;}
 if(e.target.matches('.scan-check')){updateScans();return;}
 if(e.target.matches('.first-season')){dirty=true;updateNumberPreview();return;}
 if(e.target.matches('.row-season')){
  const row=e.target.closest('.trackrow'),s=Number(e.target.value);
  row.querySelector('.episode-choice').innerHTML=episodeOptions(current(),s,'');
  row.querySelector('.mapping').value='';
  dirty=true;changes(false);return;
 }
 if(!e.target.matches('.episode-choice,.save-file'))return;
 if(e.target.matches('.episode-choice'))e.target.closest('.trackrow').querySelector('.mapping').value=e.target.value;
 holdSelection();dirty=true;updatePicks();
 if(current().state!=='selecting')changes(false);
});
document.addEventListener('input',e=>{
 if(e.target.closest('.inline-label')){
  const form=e.target.form,d=active.discs.find(x=>x.id===Number(form.dataset.disc)),key=form.dataset.key;
  labelDrafts.set(key,{value:e.target.value,previous:labelDrafts.get(key)?.previous??d.user_label??''});return;
 }
 if(e.target.matches('.name-file input')){updateSeriesNames();return;}
 if(e.target.matches('input[name=first],.first-season')){dirty=true;updateNumberPreview();}
 if(e.target.matches('.mapping,.etitle')){
  if(e.target.matches('.mapping')&&e.target.value.trim().toUpperCase()==='SKIP'&&!renameTargets){
   e.target.closest('.trackrow').querySelector('.save-file').checked=false;e.target.value='';updatePicks();
  }
  dirty=true;changes(false);
 }
 if(e.target.closest('#setup')){updateCounts();if($('#estimate'))$('#estimate').innerHTML='';proposal=null;}
 if(e.target.closest('#search'))$('#results').innerHTML='';
});
document.addEventListener('click',event=>{
 const target=event.target.closest('[data-action]');
 if(!target||target.disabled||busy)return;
 const action=target.dataset.action, id=active?.id, disc=current();
 if(dirty&&['new','back','select','sessions','review','pause','resume'].includes(action)&&!confirm('Discard unsaved title selections and episode edits?'))return;
 task(async()=>{
 switch(action){
  case 'skipLabel':await finishLabel(target.form,false);break;
  case 'retryTray':await openNextTray(loadingDisc(),true);break;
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
  case 'manual':if(readDetails()){pack={provider:'manual',title:details.query,year:details.year};packKey=null;captureDefaults=null;captureSetup();}break;
  case 'load':{const prior=target.innerHTML;target.textContent='Loading disc information…';try{const result=await api('load',{key:target.dataset.key});pack=result.pack;packKey=result.key;captureDefaults=null;captureSetup();}finally{target.innerHTML=prior;}break;}
  case 'labels':labelEditor(active.discs);break;
  case 'editLabel':labelEditor([active.discs.find(d=>d.id===Number(target.dataset.disc))||disc]);break;
  case 'resize':
   showDialog('Disc count','<label>Total discs<input type="number" min="1" max="300" id="new-count" value="'+active.discs.length+'"></label>'+
    '<p>Only unused, unlabeled positions at the end can be removed.</p>'+btn('saveCount','Save count','primary')+btn('close','Cancel'));break;
  case 'saveCount':{
   const result=await api('resize',{id,previous:active.discs.length,total:Number($('#new-count').value)});
   modal.close();applyLoadingResult(result);break;}
  case 'allowCopy':case 'dismissCopy':{
   const job=Number(target.dataset.job),drive=Object.keys(active.duplicates).find(k=>active.duplicates[k].job===job);
   applyLoadingResult(await api('duplicate',{id,drive,job,allow:action==='allowCopy'}));break;}
  case 'cancelCapture':{
   const d=active.discs.find(x=>x.id===Number(target.dataset.disc));
   if(!confirm((d.state==='blocked'?'Release '+identity(d)+' for a new disc? Its label and scan will be cleared.':
     'Stop '+identity(d)+' in '+badge(d.drive)+'? The tray may open. Remove the disc.')+' RAW files are kept.'))break;
   const result=await api('cancel_capture',{id,disc:d.id,job:d.job,release:d.state==='blocked'});
   if(d.id===selected)dirty=false;
   labelDrafts.delete(id+'/'+d.id);
   applyLoadingResult(result);break;}
  case 'saveLabels':{
   const edits=$$('input[data-label]').map(input=>{
    const d=active.discs.find(x=>x.id===Number(input.dataset.label));
    return {disc:d.id,s:d.s,d:d.d,previous:d.user_label||'',label:input.value.trim()};
   }).filter(e=>e.previous!==e.label);
   const result=edits.length?await api('label_discs',{id,edits}):null;
   for(const edit of edits){
    const key=id+'/'+edit.disc;
    labelDrafts.delete(key);
    const pending=arrivals.indexOf(key);
    if(pending>=0)arrivals.splice(pending,1);
   }
   modal.close();
   if(result){
    if(dirty||renameTargets)applyLoadingResult(result);else view(result,selected);
    const heading=$('#detail .disc-identity');
    if(heading)heading.textContent=identity(current());
   }
   break;
  }
  case 'order':orderEditor();break;
  case 'saveOrder':{
   const source=Number($('#move-disc').value),position=Number($('#move-position').value);
   if(active.discs[position-1]?.id===source)throw Error('Choose a different position.');
   const result=await api('reorder',{id,disc:source,position,order:active.discs.map(d=>[d.id,d.job])});
   modal.close();view(result,source);message('Moved to Disc '+position+'. RAW files unchanged.');break;
  }
  case 'bays':bayEditor();break;
  case 'bayAction':{
   const path=active.drives[Number(target.dataset.bay)],to=target.closest('section').querySelector('select')?.value;
   const pending=p=>active.discs.find(x=>x.drive===p&&x.state==='insert')?.id??null;
   const result=await api('change_bay',{id,drive:path,action:target.dataset.op,disc:pending(path),run:active.loading?.run||null,target:to,other:pending(to)});
   modal.close();guideOwner=null;applyLoadingResult(result);break;
  }
  case 'mode':showDialog('Rip mode',modeField(active.rip_mode||'manual')+'<p>Applies to future scans. Finish any waiting selections manually.</p>'+btn('saveMode','Save mode','primary'));break;
  case 'saveMode':{
   const result=await api('rip_mode',{id,mode:$('#dialog [name=ripMode]').value});
   modal.close();applyLoadingResult(result);break;
  }
  case 'discOrder':captureDefaults.choices=driveChoices($('#setup'));captureSetup();break;
  case 'playClip':playClip(active.discs.find(d=>d.id===Number(target.dataset.disc)),Number(target.dataset.row));break;
  case 'nameSeries':seriesEditor();modal.scrollTop=0;break;
  case 'prepareNames':await prepareNames();break;
  case 'publishSeries':await publishSeries();break;
  case 'advancedSetup':{
   const fields=new FormData($('#capture'));
   details.total=fields.get('total');captureDefaults={choices:driveChoices($('#capture')),mode:fields.get('ripMode')};
   configure();break;
  }
  case 'addSeason':$('#seasons').insertAdjacentHTML('beforeend',seasonFields(1+Number($$('.season input[name=s]').at(-1)?.value||0)));updateCounts();break;
  case 'remove':if($$('.season').length>1)target.closest('.season').remove();updateCounts();break;
  case 'toggleSeason':{const boxes=$$('input[name=selection][data-s="'+target.dataset.s+'"]'),on=boxes.some(el=>!el.checked);boxes.forEach(el=>el.checked=on);updateCounts();break;}
  case 'review':
  case 'select':{
   const n=action==='review'?active.discs.find(x=>x.state==='review').id:Number(target.dataset.disc);
   if(n){dirty=false;renameTargets=null;selected=n;board();
    const card=$('[data-card="'+n+'"]');
    if(card)card.open=true;
    (card||$('#detail')).scrollIntoView({block:'nearest'});}break;}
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
  case 'inventory':showDialog('Season review',inventoryPanel(await api('inventory',{id})));break;
  case 'inspectDisc':
   if(dirty&&!confirm('Discard unsaved title selections?'))break;
   modal.close();view(await api('state',{id}),Number(target.dataset.disc));break;
  case 'pick':{
   for(const box of $$('.save-file')){
    if(box.disabled)continue;
    box.checked=target.dataset.group==='all'||titleGroup(disc.files[Number(box.dataset.i)])===target.dataset.group;
   }
   holdSelection();dirty=true;updatePicks();if(disc.state==='review')changes(false);break;}
  case 'reviewScans':if(!dirty||confirm('Discard individual edits and review all ready scans?'))reviewScans();break;
  case 'scanPick':{
   const section=target.closest('.scan-disc'),d=active.discs.find(x=>x.id===Number(section.dataset.disc));
   section.querySelectorAll('input').forEach((box,i)=>{
    box.checked=target.dataset.group==='all'||titleGroup(d.files[i])===target.dataset.group;
   });
   updateScans();break;}
  case 'commitScans':{
   const scans=updateScans();
   if(!scans.length)throw Error('Check the title selections.');
   const result=await api('approve_scans',{id,scans});
   modal.close();view(result);break;}
  case 'copySelected':{
   const indices=$$('.save-file:checked').map(box=>disc.files[Number(box.dataset.i)].index);
   view(await api('select_titles',{id,disc:selected,job:disc.job,indices}),selected);break;}
  case 'saveNames':previewSave(disc,changes(true));break;
  case 'renumber':{
   const plan=numberPlan($('input[name=first]').value,$$('.mapping'),current(),Number($('.first-season')?.value));
   if(!plan)throw Error('Choose a starting episode that keeps all episode numbers between 1 and 9999.');
   for(const {input,start,end,season} of plan){
    input.value=start===end?String(start):start+'-'+end;
    if(current()?.sizes){
     const row=input.closest('.trackrow');
     row.querySelector('.row-season').value=season;
     row.querySelector('.episode-choice').innerHTML=episodeOptions(current(),season,input.value);
    }
   }
   dirty=true;changes(false);break;}
  case 'approve':previewSave(disc,changes(true));break;
  case 'commitFiles':{
   const rows=changes(true),renaming=!!renameTargets;
   const result=await api(renaming?'rename':'approve',{id,disc:selected,job:disc.job,previous:renameTargets,changes:rows});
   modal.close();view(result,renaming?selected:0);
   message(renaming?'Completed MKV filenames updated.':'Disc approved. '+rows.filter(f=>!f.skip).length+' files saved.');break;}
  case 'cancelRepair':view(await api('cancel_repair',{id,disc:selected,job:disc.job}),selected);break;
  case 'restoreCapture':view(await api('restore_capture',{id,disc:selected,job:disc.job}),selected);break;
  case 'additional':{
   const options=retryBayOptions(disc);
   if(active.loading)throw Error('Stop guided loading before adding titles.');
   if(!options)throw Error('Wait for a compatible bay to finish.');
   showDialog('Add titles · '+discName(disc),'<p>Choose skipped titles, then reload the same disc. Verified files are reused.</p>'+
    disc.skipped_titles.filter(f=>f.manual_skip).map(f=>'<label class="check"><input type="checkbox" name="extra" value="'+f.index+'">'+h(f.name)+' · '+duration(f.sec)+' · '+sizeLabel(f)+'</label>').join('')+
    '<label>Empty bay<select id="retryBay">'+options+'</select></label>'+btn('confirmRetry','Open selected bay','primary','data-mode="additional"')+btn('close','Cancel'));break;}
  case 'retryGaps':
  case 'retryMissing':
  case 'retry': {
   const options=retryBayOptions(disc);
   const noScan=action==='retryMissing'&&!(disc.files?.length||(disc.state==='insert'&&disc.attempts?.at(-1)?.files?.length));
   const mode=action==='retryGaps'?'gaps':action==='retryMissing'&&!noScan?'missing':'all';
   showDialog('Choose a bay for the re-rip','<p>'+h(discName(disc))+' · Previous RAW files are kept.</p>'+
    (mode==='gaps'||disc.repair?'<p>Only missing tracks will be requested. Your saved MKVs and episode numbers stay unchanged.</p>':'')+
    '<p>ARM checks earlier RAW folders for this disc and only rips selected titles that still need a valid file.</p>'+
    (mode==='missing'?'<p>Any previous title selection is kept. If you never chose titles, an unknown or mismatched episode count will pause copying for review.</p>':'')+
    (noScan?'<p>No title scan was saved, so missing titles cannot be identified. Re-rip the disc to scan it again. Previous RAW files are kept.</p>':'')+
    (options?'<label>Re-rip bay<select id="retryBay">'+options+'</select></label><p>Use an empty bay. '+(disc.capture?'This retry keeps its original position.':'Any disc waiting for that bay goes back into the queue.')+'</p>'+btn('confirmRetry',noScan?'Open selected bay · re-rip disc':'Open selected bay','primary','data-mode="'+mode+'"'):'<p>No compatible bays are available. Wait for a bay to finish.</p>'));break;}
  case 'confirmRetry': {
   const path=$('#retryBay').value;
   const result=await api('retry',{id,disc:selected,job:disc.job,drive:path,mode:target.dataset.mode,indices:$$('[name=extra]:checked').map(el=>Number(el.value))});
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
   const row=target.closest('.trackrow');row.querySelector('.mapping').value='X';row.querySelector('.episode-choice').disabled=false;dirty=true;changes(false);break;}
  case 'sound':{
   soundOn=!soundOn;if(soundOn&&window.AudioContext){soundContext=new window.AudioContext();await soundContext.resume();}board(true);break;}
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
