// Render the actual file inspector with saved, skipped and legacy attempt records.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../arm/ui/static/js/series.js'),'utf8');
const context=vm.createContext({document:{querySelector:()=>({})},window:{}});
const helpers=source.slice(source.indexOf('const $ ='),source.indexOf('let data ='));
const inspector=source.slice(source.indexOf('function fileInspection('),source.indexOf('function episodeProgress('));
vm.runInContext(helpers+`
let data={root:'/completed/tv/'};let active={id:'session',folder:'Taxi (1978)'};
`+inspector,context);
const file={name:'B1_t00.mkv',target:'Taxi-S01E09.mkv',title:'Money Troubles',s:1,a:9,b:9,sec:1474,duration:1477.01,stamp:[1,2,1036858875,4]};
const disc={id:2,state:'verified',raw:'/raw/disc2',files:[file],excluded_outputs:[{name:'B9_t08.mkv',target:'must-not-show.mkv',sec:11783,duration:11813.72,quarantine:'/quarantine/Play-All.mkv',reason:'Combined Play All'}],attempts:[{job:4,raw:'/raw/old',reason:'Missing files'}]};
context.disc=disc;
let html=vm.runInContext('fileInspection(disc)',context);
for(const text of ['1 saved · 1 excluded','Source file','B1_t00.mkv','/completed/tv/Taxi (1978)/Taxi-S01E09.mkv','1,036,858,875 bytes','1477.01 seconds','24:37','/quarantine/Play-All.mkv','Missing files','older attempt did not retain a file list','not episode identity'])assert.ok(html.includes(text),text);
assert.doesNotMatch(html,/must-not-show/);
assert.match(html,/data-inspection="session\/2" open/);
context.disc={id:3,state:'blocked',files:[{name:'<img src=x onerror=alert(1)>',skip:true}],skipped_titles:[{name:'before-copy.mkv',sec:8000,reason:'Play All'}],attempts:[{files:[file],raw:'/raw/previous'}]};
html=vm.runInContext('fileInspection(disc)',context);
assert.match(html,/0 selected · 2 excluded/);
assert.match(html,/Skipped before copying/);
assert.match(html,/No successful check recorded/);
assert.match(html,/&lt;img/);
assert.doesNotMatch(html,/<img|Saved file|data-inspection="session\/3" open/);
assert.match(html,/Previous attempt/);
console.log('Passed completed file details, exclusions, recorded checks, legacy attempts and HTML escaping.');
