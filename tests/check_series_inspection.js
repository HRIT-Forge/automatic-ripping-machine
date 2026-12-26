// Render the actual file inspector with saved, skipped and legacy attempt records.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../arm/ui/static/js/series.js'),'utf8');
const context=vm.createContext({document:{querySelector:()=>({})},window:{}});
const helpers=source.slice(source.indexOf('const $ ='),source.indexOf('let data ='));
const reviewHelpers=source.slice(source.indexOf('function problemSummary('),source.indexOf('function detail('));
const inspector=source.slice(source.indexOf('function fileInspection('),source.indexOf('function episodeProgress('));
vm.runInContext(helpers+`
let data={root:'/completed/tv/'};let active={id:'session',folder:'Taxi (1978)'};
`+reviewHelpers+inspector,context);
const file={name:'B1_t00.mkv',scan_name:'title_t00.mkv',match_note:'Alternate filename verified',target:'Taxi-S01E09.mkv',title:'Money Troubles',s:1,a:9,b:9,sec:1474,duration:1477.01,stamp:[1,2,1036858875,4]};
const disc={id:2,state:'verified',raw:'/raw/disc2',files:[file],excluded_outputs:[{name:'B9_t08.mkv',target:'must-not-show.mkv',sec:11783,duration:11813.72,quarantine:'/quarantine/Play-All.mkv',reason:'Combined Play All'}],attempts:[{job:4,raw:'/raw/old',reason:'Missing files'}]};
context.disc=disc;
let html=vm.runInContext('fileInspection(disc)',context);
for(const text of ['1 saved · 1 excluded','Source file','B1_t00.mkv','/completed/tv/Taxi (1978)/Taxi-S01E09.mkv','1,036,858,875 bytes','1477.01 seconds','24:37','/quarantine/Play-All.mkv','Missing files','older attempt did not retain a file list','not episode identity'])assert.ok(html.includes(text),text);
assert.doesNotMatch(html,/must-not-show/);
assert.match(html,/Name reported by scan/);
assert.match(html,/title_t00.mkv/);
assert.match(html,/Alternate filename verified/);
assert.doesNotMatch(html,/data-inspection="session\/2" open/);
context.disc={id:3,state:'blocked',files:[{name:'<img src=x onerror=alert(1)>',skip:true}],skipped_titles:[{name:'before-copy.mkv',sec:8000,reason:'Play All'}],attempts:[{files:[file],raw:'/raw/previous'}]};
html=vm.runInContext('fileInspection(disc)',context);
assert.match(html,/0 selected · 2 excluded/);
assert.match(html,/Skipped before copying/);
assert.match(html,/No successful check recorded/);
assert.match(html,/&lt;img/);
assert.doesNotMatch(html,/<img|Saved file|data-inspection="session\/3" open/);
assert.match(html,/Previous attempt/);
console.log('Passed completed file details, exclusions, recorded checks, legacy attempts and HTML escaping.');

context.disc={files:[{name:'B4_t03.mkv',progress:{status:'missing'}},{name:'B7_t06.mkv',skip:true,progress:{status:'excluded'}},{name:'B5_t04.mkv',progress:{status:'unchecked'}}]};
const summary=vm.runInContext('problemSummary(disc)',context);
assert.match(summary,/1 of 2 required files/);assert.doesNotMatch(summary,/B7_t06|Unlisted|\[|\]/);
context.file={index:0,name:'B1_t00.mkv',skip:true,sec:1200};
context.disc={s:2};
const editor=vm.runInContext('episodeEditor(disc,file,0)',context);
assert.match(editor,/type="checkbox" class="save-file"/);
assert.doesNotMatch(editor,/class="save-file"[^>]*checked/);
assert.match(editor,/> Save/);assert.match(editor,/>Extra<\/button>/);
assert.match(editor,/Advanced assignment/);
console.log('Passed concise failures and separate exclude/extra controls.');

vm.runInContext(`
active={media:'bd',drives:['/dev/sr0','/dev/sr1','/dev/sr2','/dev/sr3','/dev/sr4'],discs:[
{id:1,drive:'/dev/sr0',state:'blocked'}, {id:2,drive:'/dev/sr1',state:'insert'},
{id:3,drive:'/dev/sr2',state:'ripping'}]};
data.drives=[{path:'/dev/sr0',name:'Bay 1',bd:true},{path:'/dev/sr1',name:'Bay 2',bd:true},
{path:'/dev/sr2',name:'Bay 3',bd:true},{path:'/dev/sr3',name:'Bay 4',bd:false},
{path:'/dev/sr4',name:'Bay 5',bd:true,busy:true}];
`,context);
html=vm.runInContext('retryBayOptions(active.discs[0])',context);
assert.match(html,/value="\/dev\/sr0" selected/);
assert.match(html,/value="\/dev\/sr1"/);
assert.doesNotMatch(html,/sr2|sr3|sr4/);
console.log('Passed retry bay defaults, waiting bays, busy bays and media compatibility.');
const rendered={innerHTML:''};
context.document.querySelector=()=>rendered;
context.pendingDisc={id:2,s:2,d:3,drive:'/dev/sr0',state:'insert',files:[],attempts:[{reason:'Missing B4_t03.mkv',files:[]}]};
vm.runInContext('function current(){return pendingDisc;}'+source.slice(source.indexOf('function detail(){'),source.indexOf('function fileInspection(')),context);
vm.runInContext('detail()',context);
assert.match(rendered.innerHTML,/Previous attempt: Missing B4_t03.mkv/);
assert.match(rendered.innerHTML,/Re-rip missing \/ failed · choose bay/);
assert.match(rendered.innerHTML,/Skip missing \/ failed files · review the rest/);
console.log('Passed pending-retry error visibility, bay selection and skip action.');

context.disc={files:[],reason:"This Session transaction has been rolled back. database is locked"};
html=vm.runInContext('problemSummary(disc)',context);
assert.match(html,/application error, not a disc-read failure/);
assert.doesNotMatch(html,/Session.rollback|UPDATE job/);

// Exercise the actual retry-dialog branch for both scanned and unscanned discs.
context.showDialog=(title,body)=>{rendered.innerHTML=body;};
context.action='retryMissing';
const retryDialog=source.slice(source.indexOf("  case 'retry': {"),source.indexOf("  case 'confirmRetry':")).replace("  case 'retry': {",'{').replace('break;}','}');
context.disc={id:1,s:3,d:4,drive:'/dev/sr0',state:'blocked',files:[]};
vm.runInContext(retryDialog,context);
assert.match(rendered.innerHTML,/No title scan was saved/);
assert.match(rendered.innerHTML,/data-mode="all"/);
assert.match(rendered.innerHTML,/Open selected bay · re-rip disc/);
context.disc.files=[{name:'title_t00.mkv'}];
vm.runInContext(retryDialog,context);
assert.match(rendered.innerHTML,/data-mode="missing"/);
assert.doesNotMatch(rendered.innerHTML,/No title scan/);
context.renameTargets=null;
context.pendingDisc=context.disc={id:1,s:5,d:2,drive:'/dev/sr0',state:'partial',files:[file,{index:4,name:'B9_t04.mkv',skip:true,check_error:'Missing'}]};
context.action='retryGaps';
vm.runInContext('detail()',context);
assert.match(rendered.innerHTML,/Re-rip missing titles/);
assert.match(rendered.innerHTML,/Rename MKV files/);
vm.runInContext(retryDialog,context);
assert.match(rendered.innerHTML,/data-mode="gaps"/);
assert.match(rendered.innerHTML,/saved MKVs and episode numbers stay unchanged/);
console.log('Passed partial-disc recovery controls.');
const errorNode={},alertNode={};
context.document.querySelector=s=>s==='#dialog-error'?errorNode:alertNode;
context.clearTimeout=()=>{};context.setTimeout=()=>0;
vm.runInContext('let timer;modal.open=true;'+source.slice(source.indexOf('function message('),source.indexOf('async function api(')),context);
vm.runInContext('message("Bay is busy",true)',context);
assert.equal(errorNode.textContent,'Bay is busy');
assert.equal(errorNode.hidden,false);
console.log('Passed unscanned-disc retry fallback and visible modal errors.');

let sections=[{dataset:{inspection:'session/bays'},open:true},
 {dataset:{inspection:'session/2/assignment/0'},open:true},
 {dataset:{inspection:'session/2'},open:false},
 {dataset:{inspection:'session/upcoming'},open:true}];
context.document.querySelectorAll=()=>sections;
vm.runInContext('const inspectionState=new Map();'+source.slice(source.indexOf('function rememberExpanded('),source.indexOf('function board(')),context);
vm.runInContext('rememberExpanded()',context);
sections=sections.map(el=>({dataset:el.dataset,open:false}));
sections[2].open=true;
vm.runInContext('restoreExpanded()',context);
assert.deepEqual(sections.map(el=>el.open),[true,true,false,true]);
sections=[{dataset:{inspection:'another-session/bays'},open:false}];
vm.runInContext('restoreExpanded()',context);
assert.equal(sections[0].open,false);
console.log('Passed expanded and collapsed section restoration with session isolation.');

vm.runInContext(source.slice(source.indexOf('function episodeProgress('),source.indexOf('function filename(')),context);
context.disc={s:2,d:3};
context.file={progress:{status:'writing',stage:'Copying',bytes:500,expected_bytes:1000}};
html=vm.runInContext('episodeProgress(disc,file)',context);
assert.match(html,/<progress/);assert.doesNotMatch(html,/MiB|expected|smaller/);
context.file.progress.status='complete';context.file.progress.stage='Video and runtime passed';
html=vm.runInContext('episodeProgress(disc,file)',context);
assert.match(html,/Much smaller/);assert.doesNotMatch(html,/<progress|MiB/);
context.file.progress.bytes=900;
assert.doesNotMatch(vm.runInContext('episodeProgress(disc,file)',context),/smaller|<progress/);
vm.runInContext("active.discs=[{s:2,d:2,state:'verified',files:[{s:2,a:6,b:10},{s:2,a:11,b:11,skip:true}]}]",context);
html=vm.runInContext('numberingContext(disc)',context);
assert.match(html,/last numbered episode on Disc 2 was <b>E10/);
assert.match(html,/next in sequence would be <b>E11/);
assert.doesNotMatch(html,/E12/);
assert.equal(vm.runInContext('startingEpisode({...disc,first_unknown:true})',context),11);
vm.runInContext("active.discs[0].state='partial'",context);
assert.match(vm.runInContext('numberingContext(disc)',context),/numbering gaps/);
assert.equal(vm.runInContext('startingEpisode({...disc,first_unknown:true})',context),'');
vm.runInContext("active.discs[0].state='ripping'",context);
assert.match(vm.runInContext('numberingContext(disc)',context),/not confirmed/);
assert.match(vm.runInContext('numberingContext({s:2,d:1})',context),/starts at E01/);
console.log('Passed simple progress, significant-size warnings and saved-disc numbering context.');

context.document.querySelector=()=>rendered;
context.pendingDisc={id:2,s:1,d:2,state:'partial',files:[{...file,index:0},{index:1,skip:true,name:'missing.mkv'}]};
context.renameTargets=null;
vm.runInContext('detail()',context);
assert.match(rendered.innerHTML,/Rename MKV files/);
context.renameTargets=[file.target,null];
vm.runInContext('detail()',context);
assert.match(rendered.innerHTML,/Current · Taxi-S01E09.mkv/);
assert.match(rendered.innerHTML,/First episode on Disc 2/);
assert.match(rendered.innerHTML,/Review MKV filenames/);
assert.match(rendered.innerHTML,/Excluded · missing.mkv/);
assert.doesNotMatch(rendered.innerHTML,/class="save-file"|data-action="approve"/);
console.log('Passed saved MKV rename controls and locked exclusions.');

const seriesInputs=Array.from({length:8},()=>({value:''}));
context.seriesInputs=seriesInputs;
const planned=vm.runInContext("numberPlan(17,seriesInputs)",context);
assert.equal(planned[0].start,17);
assert.equal(planned.at(-1).end,24);
const mappings=['1-2','X','3'].map(value=>({value}));
context.document.querySelector=()=>({value:'6'});
context.document.querySelectorAll=()=>mappings;
context.changes=()=>{};
context.dirty=false;
const renumber=source.slice(source.indexOf("  case 'renumber':"),source.indexOf("  case 'approve':"));
vm.runInContext("switch('renumber'){"+renumber+"}",context);
assert.deepEqual(mappings.map(input=>input.value),['6-7','X','8']);
assert.equal(context.dirty,true);
console.log('Passed whole-disc renumbering with a range and an extra.');

context.scanned={s:4,d:3,id:9,drive:'/dev/sr0',episode_count:8,files:Array.from({length:16},(_,i)=>({
 index:i,name:String.fromCharCode(67+i%8)+(i<8?1:2)+'_t'+padIndex(i)+'.mkv',sec:1450,expected_bytes:800000000
}))};
function padIndex(n){return String(n).padStart(2,'0');}
html=vm.runInContext('scanList(scanned)',context);
assert.equal((html.match(/class="save-file"/g)||[]).length,16);
assert.match(html,/16 titles found · 8 episodes expected/);
assert.match(html,/Only group 1 \(8\)/);
assert.match(html,/Only group 2 \(8\)/);
assert.match(html,/~800 MB/);
assert.doesNotMatch(html,/ checked/);
context.scanned.files[0].name='title_t00.mkv';
assert.doesNotMatch(vm.runInContext('scanList(scanned)',context),/Only group/);
vm.runInContext("active={title:'Taxi',guide:{4:{1:'A',2:'B',3:'C'}},discs:[scanned]};scanned.state='review'",context);
html=vm.runInContext('inventoryPanel({files:[{s:4,a:1,b:2}],raw:{9:16},issues:[]})',context);
assert.match(html,/2 of 3 guide episodes present · Missing E03/);
assert.match(html,/16 in RAW/);
console.log('Passed scan checkboxes, optional filename groups and season coverage.');

context.group={s:7,through:8,sizes:[24,6],d:2,first:23,files:[]};
context.inputs=['','X','1','2'].map(value=>({value}));
const sequence=vm.runInContext('numberPlan(23,inputs,group,7)',context);
assert.deepEqual(Array.from(sequence,x=>[x.season,x.start]),[[7,23],[7,24],[8,1]]);
assert.equal(vm.runInContext('numberPlan(5,inputs,group,8)',context),null);
vm.runInContext("active={guide:{},discs:[group,{...group,id:1,d:1,state:'verified',files:[{s:7,a:24,b:24}]}]};group.first_unknown=true",context);
assert.equal(vm.runInContext('number(groupContext(group).start)',context),'S08E01');
assert.match(vm.runInContext('inventoryPanel({files:[],raw:{},issues:[]})',context),/0 of 6 planned episodes/);
console.log('Passed combined season rollover, extras, limits and offline coverage.');

context.scan={files:[1410,1415,235,1421,4246].map((sec,i)=>({sec,index:i,name:'title_t0'+i+'.mkv',possible_play_all:i===4}))};
assert.deepEqual(Array.from(vm.runInContext('scanHints(scan)',context)),['','','Possible extra','','Possible Play All']);
assert.equal(vm.runInContext('scanPoint(group,25).s',context),8);
assert.equal(vm.runInContext('scanPoint(group,31)',context),null);
assert.equal(vm.runInContext('scanFirst(group,new Map([[1,23]]))',context),23);
assert.equal(vm.runInContext('scanFirst(group,new Map())',context),25);
console.log('Passed scan review suggestions, ordering and bounds.');

vm.runInContext(source.slice(source.indexOf('function guideOrder('),source.indexOf('function seriesEditor(')),context);
assert.equal(vm.runInContext("number(guideOrder({'2':{'1':'Return'},'1':{'1':'Pilot'},'0':{'1':'Bonus'}})[1])",context),'S02E01');
assert.equal(vm.runInContext("number(parseCode('S02E03-E04'))",context),'S02E03-E04');
assert.equal(vm.runInContext("parseCode('S02E04-E01')",context),null);
console.log('Passed series guide ordering and manual episode range parsing.');

const boardRoot={};
const queueContext=vm.createContext({document:{querySelector:s=>s==='#main'?boardRoot:null,
 querySelectorAll:()=>[],activeElement:{closest:()=>null}},window:{}});
vm.runInContext(helpers+'let active={id:"session"},selected=4,data={drives:[]};'+
 source.slice(source.indexOf('function queueGroups('),source.indexOf('function captureBoard(')),queueContext);
const queueDiscs=['review','blocked','selecting','ripping','insert','queued','partial','verified'].map((state,i)=>
 ({id:i+1,d:i+1,capture:true,state,files:[],user_label:i===0?'<disc>':''}));
queueDiscs[3].files=[{index:5},{index:9}];
queueDiscs[3].writing_index=9;
const {completed,remaining}=queueContext.captureQueue(queueDiscs,d=>d.state);
const queueHTML=completed+remaining;
assert.doesNotMatch(remaining,/data-group="ripped"/);
assert.equal(queueContext.captureQueue([queueDiscs[0]],d=>d.state).remaining,'');
assert.equal(queueContext.captureQueue([queueDiscs[1]],d=>d.state).completed,'');
assert.deepEqual([...queueHTML.matchAll(/data-disc="(\d+)"/g)].map(m=>+m[1]),[1,8,2,3,7,4,5,6]);
assert.match(queueHTML,/File 2 of 2/);
assert.match(completed,/^<details class="box capture-queue" data-session="session" data-group="ripped" data-inspection="session\/ripped"><summary>Ripped · 2 of 8/);
assert.match(queueHTML,/&lt;disc&gt;/);
assert.deepEqual(queueDiscs.map(d=>d.id),[1,2,3,4,5,6,7,8]);
Object.assign(queueContext,{queueDiscs,modes:{},modeHelp:{},loadingPanel:()=>'',current:()=>queueDiscs[0],
 detail:()=>{},restoreExpanded:()=>{},nextPrompt:()=>{}});
vm.runInContext(source.slice(source.indexOf('function captureComplete('),source.indexOf('function queueGroups('))+
 source.slice(source.indexOf('function captureBoard('),source.indexOf('function configure('))+
 'active.discs=queueDiscs;active.drives=[];captureBoard(false);',queueContext);
assert.match(boardRoot.innerHTML,/<\/h1>.*?Ripped · 2 of 8.*?class="bay-board".*?Disc order.*?Needs attention/s);
assert.equal(boardRoot.innerHTML.match(/data-group="ripped"/g).length,1);
const box=[
 {d:4,state:'insert',attempts:[{job:99}],user_label:'Season 1 Disc 4'},
 {d:24,state:'review',job:98,user_label:'Season 5 Disc 3'},
 {d:25,state:'ripping',job:80,user_label:'Season 5 Disc 4'},
 {d:26,state:'queued',user_label:'Season 6 Disc 1'},
 {d:27,state:'queued',user_label:'Season 6 Disc 2'}
];
let position=queueContext.boxProgress(box);
assert.match(position,/Box disc 25.*Season 5 Disc 4.*Next in box order.*Box disc 26 · Season 6 Disc 1/);
assert.doesNotMatch(position,/Season 1|Disc 3|Season 6 Disc 2/);
box[2].user_label='';box[2].label='<DVD>';box[3].user_label='';
position=queueContext.boxProgress(box);
assert.match(position,/Box disc 24.*Season 5 Disc 3.*Box disc 25.*&lt;DVD&gt;.*Box disc 26/);
assert.doesNotMatch(position,/Season 6|<DVD>/);
box[2].volume_position='Season 5 · Disc 4';
assert.match(queueContext.boxProgress(box),/from volume.*Box disc 25.*Season 5 · Disc 4/);
assert.equal(queueContext.boxProgress(box.slice(3)),'');
assert.doesNotMatch(queueContext.boxProgress(box.slice(0,3)),/Next in box order/);
console.log('Passed box position, older retries, volume fallback and pre-labeled season changes.');
console.log('Passed grouped disc order, collapsed rips, active file and unchanged naming order.');

const meter=vm.runInNewContext('('+source.slice(source.indexOf('function discMeter('),source.indexOf('function cancelButton('))+')');
const copying={state:'ripping',writing_index:1,files:[0,1,2].map(index=>({index,progress:{bytes:500,expected_bytes:1000}}))};
assert.match(meter(copying),/File 2 of 3 · ~50%/);
assert.match(meter({...copying,state:'checking'}),/max="100"><\/progress>/);
assert.match(meter({...copying,state:'verifying'}),/value="99"/);
console.log('Passed compact bay progress through scanning, copying and verification.');

const bays=vm.createContext({captureStatus:()=>'',fileInspection:()=>'',window:{},document:{querySelector:()=>null}});
vm.runInContext(helpers+'let active={id:"a"},data={drives:[{path:"X",name:"Bay 4"},{path:"Y",name:"Bay 1"}]};'+
 source.slice(source.indexOf('const liveCard='),source.indexOf('function rememberBay(')),bays);
bays.disc={id:20,d:20,job:101,capture:true,drive:'X',label:'SOA_S5_D4',files:[],state:'checking'};
for(const state of ['checking','selecting','ripping','verifying','review','blocked']){
 bays.disc.state=state;
 const markup=vm.runInContext('active.discs=[disc];["X","Y"].sort(bayOrder).map(p=>bayCard(p,d=>d.state)).join("")',bays);
 assert.ok(markup.indexOf('Bay 1')<markup.indexOf('Bay 4'));
 assert.match(markup,/Bay 4 printed label · Disc 20/);
 assert.match(markup,/SOA_S5_D4/);
 if(state==='selecting')assert.match(markup,/Choose titles/);
}
console.log('Passed stable, numerically ordered bay cards across scan, selection, rip and recovery.');

const setupContext=vm.createContext({document:{querySelector:()=>({})},window:{}});
vm.runInContext(helpers+`
let details={media:'bd'},captureDefaults;
let data={drives:[
 {path:'/dev/sr0',bd:true,excluded:true},
 {path:'/dev/sr1',bd:true},
 {path:'/dev/sr2',bd:true,busy:true},
 {path:'/dev/sr3',bd:false}
]};
`+source.slice(source.indexOf('function driveChoices('),source.indexOf('function guideOrder(')),setupContext);
html=vm.runInContext('driveFields()',setupContext);
assert.match(html,/sr0" *>/);
assert.match(html,/sr1" checked>/);
for(const path of ['sr2','sr3'])assert.ok(html.includes(path+'" disabled>'));
html=vm.runInContext("captureDefaults={choices:{'/dev/sr0':true,'/dev/sr1':false}};driveFields()",setupContext);
assert.match(html,/sr0" checked>/);
assert.match(html,/sr1" *>/);
console.log('Passed saved Series drive defaults and Advanced options overrides.');
