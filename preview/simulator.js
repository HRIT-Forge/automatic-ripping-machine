/* Offline interaction model only. The installed ARM page uses the Flask routes. */
(() => {
// Keep this sample inventory separate from the live ARM inventory.
const devices = window.armSeriesExample?.drives ?? ['/dev/sr1', '/dev/sr0', '/dev/sr3', '/dev/sr2'];
const drives = devices.map((path, index) => {
 const bd = [4, 5, 7].includes(index);
 return {path, name: 'Bay ' + (index + 1) + (bd ? ' · Blu-ray' : ' · DVD'), bd};
});
const paths=drives.map(d=>d.path);
const titles=['A New Frequency','Out of Range','The Crossing','Night Shift','The Relay','Bearings','Breakwater','After Dark','Cold Front','First Light','The Quiet Hours','Signal Lost','The Lookout','Second Wind','Under the Pines','Homecoming'];
const pad=n=>String(n).padStart(2,'0');
function newDisc(id,s,d,first=1,n=4){
 return {id,s,d,first,n,name:'Season '+s+' Disc '+d,tracks:[],state:'queued',drive:'',files:[],label:'',reason:'',evidence:''};
}
function assign(x){
 if(!x.active)return;
 if(x.title_review==='capture'){
  const available=x.drives.filter(p=>!x.disabled_drives?.includes(p)&&!x.discs.some(d=>d.drive===p&&
    !['review','verified','queued','insert'].includes(d.state)));
  x.free_bays=[...new Set([...(x.free_bays||[]).filter(p=>available.includes(p)),...available])];
  for(const d of x.discs)if(d.state==='insert')Object.assign(d,{drive:'',state:'queued'});
  const next=x.discs.find(d=>d.state==='queued');
  if(next&&x.free_bays.length)Object.assign(next,{drive:x.free_bays[0],state:'insert'});
  if(x.discs.every(d=>d.state==='verified'))x.active=false;
  return;
 }
 for(const path of x.drives){
  if(x.disabled_drives?.includes(path))continue;
  if(x.discs.some(d=>d.drive===path&&['insert','blocked','selecting','ripping','confirming','identified'].includes(d.state)))continue;
  const free=x.discs.find(d=>d.state==='queued'&&!d.deferred)||x.discs.find(d=>d.state==='queued');
  if(free)Object.assign(free,{state:'insert',drive:path});
 }
 if(x.discs.every(d=>d.state==='verified'))x.active=false;
}
function rows(x,d){
 const files=Array.from({length:d.n},(_,i)=>({name:'title_t'+pad(i)+'.mkv',sec:2580+((d.d*11+i*41)%138),
 index:i,s:d.s,a:d.first+i,b:d.first+i,title:x.guide?.[d.s]?.[d.first+i]||'Track '+pad(i+1)}));
 if(d.sizes)for(const file of files){
  let n=file.a;
  for(const size of d.sizes){
   if(n<=size)break;
   n-=size;file.s++;
  }
  file.unresolved=d.first_unknown||file.s>d.through;
  if(file.unresolved)file.s=d.s;
  file.a=file.b=file.unresolved?0:n;
 }
 return files;
}
let history,active,q,initialPlan,job=304;
function reset(){
 for(const drive of drives)delete drive.excluded;
 if(window.armSeriesExample){
  active=null;history=[];return;
 }
 const show={title:'Signal Ridge',year:2025,id:'sample',active:true,provider:'manual',drives:paths,
 edition:'Season set · Disc order',folder:'Signal Ridge (2025)',guide:{1:Object.fromEntries(titles.map((v,i)=>[i+1,v]))},
 discs:Array.from({length:12},(_,i)=>newDisc(i+1,1+Math.floor(i/4),1+i%4,1+(i%4)*4))};
 for(let i=0;i<4;i++){
  const d=show.discs[i];Object.assign(d,{drive:paths[i],job:301+i,state:i===3?'review':'verified',
  label:'SIGNAL_RIDGE_S01_D0'+(i+1),evidence:'Season and disc match',files:rows(show,d),
  reason:i===3?'Disc order suggested. Check the episode numbers and extras before approving.':''});
 }
 assign(show);
 history=[show];active=show;
}
function snapshot(){
 return JSON.parse(JSON.stringify({current:active,drives,minimum:600,root:'/home/arm/media/completed/tv/',
 history:history.map(x=>({id:x.id,active:x.active,title:x.title,year:x.year,done:x.discs.filter(d=>d.state==='verified').length,total:x.discs.length}))}));
}
reset();
function accept(d){
 if(active.replay){
  if(active.loading?.queue[0]===d.id){
   active.loading.queue.shift();active.loading.tray=null;
   if(!active.loading.queue.length)delete active.loading;
  }
  d.state='identified';d.reason='Disc position confirmed. No video or episode titles were read in this replay.';
  return;
 }
 d.files=rows(active,d);
 d.exact=active.provider==='disc';
 if(d.exact)d.episode_count=d.n;
 if(d.capture){
  d.typical=active.runtime||1440;d.runtime_source='Series runtime';
  d.files.forEach((f,i)=>Object.assign(f,{sec:i===2?301:d.typical+i,likely_episode:i!==2,hint:i===2?'Possible extra':'Likely episode',expected_bytes:800000000}));
 }
 const choose=d.capture?active.rip_mode!=='automatic':['always','batch','capture'].includes(active.titleReview)||d.episode_count!==d.files.length;
 d.state=choose?'selecting':d.exact&&!active.review_all?'verified':'review';
 d.reason=d.exact?'':'Review the suggested episode order, then approve this disc.';
 assign(active);
}
window.armSeriesDemo=async(op,p)=>{
 if(op==='inventory')return {files:active.discs.filter(d=>['verified','partial'].includes(d.state)).flatMap(d=>d.files.filter(f=>!f.skip&&f.a)),raw:Object.fromEntries(active.discs.map(d=>[d.id,d.files.length])),issues:[]};
 if(op==='reset')reset();
 if(op==='state'&&p.id)active=history.find(x=>x.id===p.id)||active;
 if(op==='search'){
  q=p.query;
  if(window.armSeriesExample){
   if(q.toLowerCase()==='taxi')return {results:[{key:'taxi',title:'Taxi',year:'1978',provider:'tv',
    edition:'Complete series · DVD · 114 episodes · suggested layout',count:17}],
    references:[{title:'Taxi (TV series)',url:'https://en.wikipedia.org/wiki/Taxi_(TV_series)',sets:[{discs:17,episodes:114}]}],
    warnings:[]};
   return {results:[],warnings:['Only Taxi has recorded data in this preview. Plan another show manually.']};
  }
  return {results:[{key:'map',title:q,edition:'Sample edition · DVD',count:4,provider:'disc'},
  {key:'order',title:q,edition:'Sample season · Approve disc order',provider:'tv'}],
  warnings:['Demo only. These sample layouts use the title you entered. The ARM build searches TheDiscDb and TVmaze.']};
 }
 if(op==='load'){
  if(p.key==='taxi')return {key:'taxi',pack:{...window.armSeriesExample,provider:'tv',guide:{}}};
  const mapped=p.key==='map', pack={title:q,year:'',edition:mapped?'Sample edition · DVD':'Sample disc order',provider:mapped?'disc':'tv'};
  if(mapped)pack.discs=Array.from({length:4},(_,i)=>newDisc(i+1,1,i+1,1+4*i));
  else pack.guide={1:Object.fromEntries(Array.from({length:16},(_,i)=>[i+1,'Episode '+(i+1)]))};
  return {key:p.key,pack};
 }
 if(op==='start'){
  const discs=[];
  if(p.titleReview==='capture'){
   for(let i=1;i<=p.total;i++)discs.push({...newDisc(i,1,i),capture:true});
  }else if(p.key==='map')for(const sel of p.selection){let [s,d]=sel.split('.').map(Number);discs.push(newDisc(discs.length+1,s,d,1+(d-1)*4));}
  else for(const row of p.seasons){
   let first=row.start;
   for(let i=0;i<row.count;i++){
    const count=Array.isArray(row.per)?row.per[i]:row.per;
    discs.push({...newDisc(discs.length+1,row.s,row.disc+i,first,count||4),episode_count:count,first_unknown:!count&&i>0,
     ...(row.through>row.s?{through:row.through,sizes:row.totals,first_unknown:!count&&i>0}:{})});
    first+=count||4;
   }
  }
  if(!p.drives.length||!discs.length||discs.length>300)throw Error('Select your drives and 1–300 discs.');
  for(const drive of drives)if(p.driveChoices?.[drive.path]!==undefined)drive.excluded=!p.driveChoices[drive.path];
  const title=p.title||q;
  active={id:String(++job),runtime:p.runtime,rip_mode:p.ripMode,titleReview:p.titleReview,title_review:p.titleReview,review_all:p.reviewAll,title,year:p.year,provider:p.key==='map'?'disc':'manual',guide:{},drives:p.drives,
    active:true,folder:title+(p.year?' ('+p.year+')':''),discs,edition:p.key==='map'?'Sample edition · DVD':'Disc order'};
  history.unshift(active);assign(active);
  const ex=window.armSeriesExample;
  if(p.key==='taxi'&&p.media!=='bd'&&ex&&ex.discs.every((d,i)=>discs[i]?.drive===d.drive&&discs[i].s===d.s&&discs[i].d===d.d)){
   Object.assign(active,{replay:true,loaded:false,readings:ex.readings,total:p.total});
   initialPlan=JSON.stringify(active);
  }
 }
 if(op==='replay_again'&&initialPlan){
  active=JSON.parse(initialPlan);history[0]=active;
 }
 if(op==='pause'||op==='resume'){
  active=history.find(x=>x.id===p.id);
  if(op==='resume'&&history.some(x=>x.active&&x!==active))throw Error('Pause the other session first.');
  active.active=op==='resume';assign(active);
 }
 if(!active)return snapshot();
 const d=active.discs.find(x=>x.id===p.disc);
 if(op==='resize'||op==='cancel_capture'){
  const fresh=(id,d)=>({id,d,s:1,capture:true,files:[],tracks:[],state:'queued',job:null,drive:'',label:''});
  if(op==='resize'){
   if(!Number.isInteger(p.total)||p.total<1||p.total>300||active.discs.slice(p.total).some(x=>
    !['insert','queued'].includes(x.state)||x.user_label||x.attempts?.length))throw Error('Choose a valid total and only remove unused positions.');
   active.next_id??=Math.max(...active.discs.map(x=>x.id))+1;
   active.discs.splice(p.total);
   while(active.discs.length<p.total)active.discs.push(fresh(active.next_id++,active.discs.length+1));
   active.total=p.total;
  }else active.discs[active.discs.indexOf(d)]=fresh(d.id,d.d);
  delete active.loading;assign(active);
 }
 if(op==='reorder'){
  active.discs.splice(active.discs.indexOf(d),1);active.discs.splice(p.position-1,0,d);
  active.discs.forEach((disc,i)=>disc.d=i+1);assign(active);
 }
 if(op==='label_discs')for(const edit of p.edits)active.discs.find(x=>x.id===edit.disc).user_label=edit.label;
 if(op==='rip_mode')active.rip_mode=p.mode;
 if(op==='change_bay'){
  active.disabled_drives??=[];
  if(p.action==='disable')active.disabled_drives.push(p.drive);
  if(p.action==='enable')active.disabled_drives=active.disabled_drives.filter(x=>x!==p.drive);
  if(p.action==='move'){
   const other=active.discs.find(x=>x.id===p.other);
   if(other)Object.assign(other,{state:'queued',drive:null});
   d.drive=p.target;active.free_bays=[p.target,...(active.free_bays||[])];
  }else if(d)Object.assign(d,{state:'queued',drive:null,deferred:p.action==='skip'});
  assign(active);
 }
 if(op==='open_next'&&active.replay){
  const load=active.loading||{queue:active.discs.filter(x=>x.state==='insert').map(x=>x.id),run:'replay-'+(++job)};
  if(load.tray||load.queue[0]!==d?.id||d.state!=='insert')throw Error('Another tray is already open.');
  active.loading=load;load.tray='requested';
 }
 if(op==='stop_loading')delete active.loading;
 if(op==='insert_one'&&active.replay){
  if(!active.loading?.tray||active.loading.queue[0]!==d.id)throw Error('Select the open tray.');
  const expected=window.armSeriesExample.discs[d.id-1];
  const reading={...active.readings[d.id-1]};
  if(!reading.needs_confirmation&&(d.s!==expected.s||d.d!==expected.d)){
   Object.assign(reading,{source:'conflict',needs_confirmation:true,evidence:'The recorded label differs from the new assignment.'});
  }
  Object.assign(d,reading,{job:d.id,state:reading.needs_confirmation?'confirming':'identified'});
  active.loaded=true;
  if(!reading.needs_confirmation)accept(d);
 }
 if(op==='read_example'&&active.replay){
  for(const [i,item] of active.discs.filter(x=>x.drive).entries()){
   const reading=active.readings[i];
   Object.assign(item,reading,{job:i+1,state:reading.needs_confirmation?'confirming':'identified'});
   if(item.state==='identified')item.reason='The volume label matches this bay’s request. Episode order still needs a title scan.';
  }
  active.loaded=true;
 }
 if(op==='replace_disc'){
  if(!d||d.state!=='confirming'||p.drive!==d.drive||p.job!==d.job||p.s!==d.s||p.d!==d.d)throw Error('The requested disc changed.');
  Object.assign(d,{state:'insert',label:'',job:null,evidence:'',reason:'Insert the replacement disc in this bay.',needs_confirmation:false});
 }
 if(op==='confirm_load'){
  if(!d||d.state!=='confirming'||p.drive!==d.drive||p.job!==d.job||p.s!==d.s||p.d!==d.d)throw Error('The requested disc changed.');
  const pos=p.position.match(/^\s*(?:season|s)\s*([0-9]{1,3})\s*[,._ -]?\s*(?:disc|disk|d)\s*([0-9]{1,3})\s*$/i);
  if(!pos||!+pos[2])throw Error('Use Season 1, Disc 3 or S01D03.');
  const target=active.discs.find(x=>x.s===+pos[1]&&x.d===+pos[2]);
  if(!target)throw Error('That disc is outside this session. Check your selected discs.');
  if(target!==d){
   if(!['queued','insert','confirming'].includes(target.state))throw Error('That disc is already being processed or saved. Check the bay.');
   for(const key of ['s','d','name','first','tracks','n','first_unknown','episode_count','through','sizes']) [d[key],target[key]]=[target[key],d[key]];
   if(target.state==='confirming')target.evidence='The requested disc changed. Check the printed disc.';
  }
  Object.assign(d,{source:'user',needs_confirmation:false,evidence:'You confirmed the disc'});
  accept(d);
 }
 if(op==='retry'){
  if(!d||d.state!=='blocked'||d.job!==p.job)throw Error('The requested disc changed.');
  if(active.loading)throw Error('Stop guiding the other bays before requesting this disc again.');
  const path=p.drive||d.drive;
  if(!active.drives.includes(path)||active.discs.some(other=>other!==d&&other.drive===path&&['ripping','checking','selecting','confirming','blocked'].includes(other.state)))throw Error('The selected bay is unavailable.');
  for(const other of active.discs)if(other!==d&&other.drive===path&&other.state==='insert')Object.assign(other,{state:'queued',drive:null});
  Object.assign(d,{drive:path,state:'insert',label:'',job:null,evidence:'',reason:'Insert the requested disc in the open bay and close the tray.'});
  active.loading={run:'retry-'+Date.now(),queue:[d.id],tray:'requested'};
 }
 if(op==='simulate'){
  const label=p.label.toUpperCase(),s=label.match(/(?:SEASON|S)[ _-]*(\d+)/),n=label.match(/(?:DISC|DISK|DVD|BD|D)[ _-]*(\d+)/)||label.match(/^(\d{1,2})$/);
  d.job=++job;d.label=p.label;
  if(!d.capture&&(!s||!n||+s[1]!==d.s||+n[1]!==d.d)){
   d.state='confirming';d.needs_confirmation=true;
   d.evidence=(!s||!n)?'Check the printed disc.':'The label disagrees with the requested disc. Check the printed disc.';
  }
  else{
   d.evidence='Season and disc match';accept(d);
  }
 }
 if(op==='prepare_names')return {};
 if(op==='approve_scans'){
  for(const scan of p.scans){
   const disc=active.discs.find(x=>x.id===scan.disc);
   disc.skipped_titles=disc.files.filter(f=>!scan.choices.some(c=>c.index===f.index));
   disc.files=scan.choices.map(c=>({...disc.files.find(f=>f.index===c.index),...c,b:c.a,unresolved:false,title:''}));
   disc.state='verified';
  }
  assign(active);
 }
 if(op==='select_titles'){
  const chosen=d.files.filter(f=>p.indices.includes(f.index));
  if(!chosen.length)throw Error('Choose at least one title.');
  d.skipped_titles=d.files.filter(f=>!p.indices.includes(f.index));
  d.files=chosen;d.state='review';assign(active);
 }
 if(op==='approve'||op==='rename'){
  for(const other of active.discs.filter(x=>x!==d&&['verified','partial'].includes(x.state)))for(const f of other.files)for(const t of p.changes){
   if(t.a&&f.a&&f.s===t.s&&f.a<=t.b&&t.a<=f.b)throw Error('An episode is already on a verified disc.');
  }
  d.files=d.files.map((f,i)=>({...f,...p.changes[i],unresolved:false,target:null}));
  if(op==='approve'){d.state='verified';d.reason='';assign(active);}
 }
 return snapshot();
};
})();
