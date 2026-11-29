const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const data = require('../dashboard/data.js');
const status = {region:'us-east-1', counts:{NEW:10,RUNNING:2,DONE:30,FAILED:1}};
const health = {ok:true,region:'us-east-1',appVersion:'0936ca4',worker:{running:true},recovery:{running:true,lastScanOk:true,totalRecovered:2}};
const task = {taskId:'t1',status:'DONE',iteration:4,ownerRegion:'us-west-2',actualOutcome:{finalAction:'refunded'},outcomeEvidenceComplete:true};
const response = body => ({status:200,body});
const routes = {'/status':response(status),'/outbox':response({count:1,items:[{key:'t1#1#refund'}]}),'/region-health':response(health),'/tasks/t1':response(task)};

test('global counts remain separate from monitored tasks and actual outcomes', () => {
  const result = data.normalize(status,[task],{outbox:{count:8}});
  assert.equal(result.counts.total,43); assert.equal(result.tasks.length,1);
  assert.equal(result.tasks[0].region,'us-west-2'); assert.equal(result.outboxCount,8);
  assert.equal(result.tasks[0].outcome,'{"finalAction":"refunded"}');
  const missing = data.normalize({},[]);
  assert.equal(missing.counts.total,null); assert.equal(missing.counts.DONE,null);
  assert.equal(data.normalize({counts:{NEW:1e100}},[]).counts.NEW,null);
  assert.equal(data.normalize(status,[{...task,outcomeEvidenceComplete:false}]).tasks[0].outcome.endsWith('(unverified)'),true);
  assert.deepEqual(data.normalize(data.mock.status,data.mock.tasks).counts,{NEW:1,RUNNING:1,DONE:1,FAILED:1,total:4});
});
test('invalid and incomplete task data is explicit', () => {
  for (const tasks of [{}, {tasks:null}, {tasks:[{}]}, {tasks:[{taskId:'x'}, {taskId:'x'}]}]) assert.throws(() => data.normalize({},tasks));
  assert.throws(() => data.normalize([],[]));
  const result=data.normalize({},[{taskId:'x',status:'other'}]);
  assert.equal(result.tasks[0].status,'Unknown'); assert.equal(result.tasks[0].iteration,null);
  assert.equal(result.warnings.length,1);
});
test('task IDs and supported manifests are validated and deduplicated', () => {
  assert.deepEqual(data.taskIds(',a, b\na,'),['a','b']);
  assert.deepEqual(data.manifest('{"taskIds":["a","b","a"]}'),['a','b']);
  assert.deepEqual(data.manifest('{"a":{"taskId":"a","status":"DONE"}}'),['a']);
  const event=JSON.stringify({eventType:'run_started',details:{taskIds:['a','b']}});
  assert.deepEqual(data.manifest(event),['a','b']);
  assert.deepEqual(data.manifest(event+'\n'+JSON.stringify({eventType:'task_done'})),['a','b']);
  for (const text of ['{"taskIds":["../bad"]}','{"taskIds":[null]}','{"a":{"taskId":"b"}}',event+'\n'+event,'not JSON','x'.repeat(1048577)]) assert.throws(()=>data.manifest(text));
  assert.throws(()=>data.taskIds(Array.from({length:101},(_,i)=>'t'+i)));
});
test('real routes load independently; 503 health body and 404 task retain other data', async () => {
  const calls=[];
  const result=await data.load(async path=>{calls.push(path); return routes[path]||{status:404,body:{detail:'unknown task'}};},['t1','missing']);
  assert.equal(result.counts.total,43); assert.equal(result.tasks[1].status,'Unknown');
  assert.equal(result.outboxCount,1); assert(result.warnings.some(w=>w.includes('404')));
  assert(!calls.includes('/tasks'));
  const partial=await data.load(async path=>path==='/status'?{status:500,body:{}}:path==='/region-health'?{status:503,body:{...health,ok:false}}:routes[path],['t1']);
  assert.equal(partial.counts.total,null); assert.equal(partial.region,'us-east-1');
  assert.equal(partial.tasks[0].status,'DONE'); assert.equal(partial.health.ok,false);
  assert(partial.warnings.some(w=>w.includes('503')));
});
test('missing, malformed outbox or health and wrong task IDs are never accepted as evidence', async () => {
  const result=await data.load(async path=>response(path==='/status'?status:path==='/outbox'?{count:8,items:[]}:path==='/region-health'?{}:{...task,taskId:'other'}),['t1']);
  assert.equal(result.outboxCount,null); assert.equal(result.health,null);
  assert.equal(result.tasks[0].status,'Unknown'); assert.equal(result.counts.total,43);
});
test('untrusted values stay literal text', () => {
  assert(!readFileSync('dashboard/app.js','utf8').includes('innerHTML'));
  const result=data.normalize(status,[{...task,actualOutcome:{text:'<img src=x onerror=alert(1)>'}}]);
  assert(result.tasks[0].outcome.includes('<img'));
});

function browser(fetch) {
  class Element {
    constructor() {this.value='';this.textContent='';this.children=[];this.listeners={};this.files=[];}
    replaceChildren() {this.children=[];}
    append(...children) {this.children.push(...children);}
    addEventListener(name,callback) {this.listeners[name]=callback;}
  }
  const nodes=new Map();
  const get=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};
  get('mode').value='api';get('task-ids').value='t1';get('interval').value='1000';
  const scheduled=new Map();let nextTimer=1;
  const context=vm.createContext({DashboardData:data,document:{getElementById:get,createElement:()=>new Element()},window:{addEventListener(){}},AbortController,Date,
    setTimeout:(fn,ms)=>{const id=nextTimer++;scheduled.set(id,{fn,ms});return id;},clearTimeout:id=>scheduled.delete(id),fetch});
  vm.runInContext(readFileSync('dashboard/app.js','utf8'),context);
  return {get,scheduled,context};
}
const settle=()=>new Promise(resolve=>setImmediate(resolve));
test('API rendering, periodic refresh, partial failures and mock isolation',async()=>{
  let fail=false,calls=0;
  const app=browser(async url=>{calls++;const result=fail?{status:500,body:{}}:routes[url.slice(4)];return {status:result.status,json:async()=>result.body};});
  await settle();
  assert.equal(app.get('tasks').children.length,1);
  assert.equal(app.get('tasks').children[0].children[4].children[0].children[1].textContent,'{"finalAction":"refunded"}');
  assert.equal(app.get('mode-badge').textContent,'HTTP API');
  assert.equal(app.get('service-health').textContent,'Healthy · worker running');
  assert.equal(app.get('app-version').textContent,'0936ca4');
  assert(app.get('recovery-health').textContent.includes('recovered 2'));
  assert.equal(app.get('outbox').textContent,1);
  fail=true;await [...app.scheduled.values()].find(t=>t.ms===1000).fn();await settle();
  assert.equal(app.get('notice').textContent,'API degraded');
  assert(app.get('connection-details').textContent.includes('HTTP 500'));
  assert.equal(app.get('tasks').children[0].children[1].textContent,'DONE');
  assert.equal(app.get('region').textContent,'us-east-1');
  assert(app.get('connection-details').textContent.includes('STALE'));
  assert.equal(app.get('app-version').textContent,'STALE · 0936ca4');
  fail=false;await vm.runInContext('refresh()',app.context);
  assert.equal(app.get('service-health').textContent,'Healthy · worker running');
  assert.equal(app.get('app-version').textContent,'0936ca4');
  assert.equal(app.get('notice').textContent,'Connected');
  assert(!app.get('connection-details').textContent.includes('STALE'));
  const before=calls;app.get('mode').value='mock';await app.get('mode').listeners.change();await settle();
  assert.equal(app.get('tasks').children.length,4);assert.equal(calls,before);
  assert.equal(app.get('mode-badge').textContent,'Synthetic mock data');
});
test('automatic refresh retains connection status while requests are pending',async()=>{
  let pause=false,release;const gate=new Promise(resolve=>{release=resolve;});
  const app=browser(async url=>{if(pause) await gate;const result=routes[url.slice(4)];return {status:result.status,json:async()=>result.body};});
  await settle();assert.equal(app.get('notice').textContent,'Connected');
  pause=true;const pending=vm.runInContext('refresh()',app.context);
  assert.equal(app.get('notice').textContent,'Connected');
  release();await pending;
  assert.equal(app.get('notice').textContent,'Connected');
});
test('manifest selection updates task IDs, rejects bad files without replacing selection',async()=>{
  const app=browser(async url=>({status:200,json:async()=>routes[url.slice(4)].body}));await settle();
  app.get('manifest').files=[{size:20,name:'run.json',text:async()=>'{"taskIds":["t1"]}'}];
  await app.get('manifest').listeners.change();await settle();
  assert.equal(app.get('task-ids').value,'t1');assert(app.get('manifest-notice').textContent.includes('Loaded 1'));
  app.get('manifest').files=[{size:2,text:async()=>'[]'}];await app.get('manifest').listeners.change();
  assert(app.get('manifest-notice').textContent.includes('rejected'));assert.equal(app.get('task-ids').value,'t1');
});
test('slow manifest reads cannot overwrite a newer selection or its errors',async()=>{
  const app=browser(async url=>({status:200,json:async()=>routes[url.slice(4)].body}));await settle();
  let finish;
  app.get('manifest').files=[{size:20,name:'old.json',text:()=>new Promise(resolve=>{finish=resolve;})}];
  const old=app.get('manifest').listeners.change();
  app.get('manifest').files=[{size:20,name:'new.json',text:async()=>'{"taskIds":["t1"]}'}];
  await app.get('manifest').listeners.change();
  finish('{"taskIds":["old"]}');await old;await settle();
  assert.equal(app.get('task-ids').value,'t1');
  assert(app.get('manifest-notice').textContent.includes('new.json'));
  let reject;
  app.get('manifest').files=[{size:20,text:()=>new Promise((resolve,fail)=>{reject=fail;})}];
  const rejected=app.get('manifest').listeners.change();
  app.get('manifest').files=[{size:20,name:'latest.json',text:async()=>'{"taskIds":["t1"]}'}];
  await app.get('manifest').listeners.change();
  reject(new Error('old read failed'));await rejected;
  assert(app.get('manifest-notice').textContent.includes('latest.json'));
});
test('malformed JSON and unreachable API have visible endpoint errors',async()=>{
  for(const fetch of [async()=>{throw new Error('connection refused');},async()=>({status:200,json:async()=>{throw new SyntaxError('bad JSON');}})]){
    const app=browser(fetch);await settle();assert.equal(app.get('notice').textContent,'API unavailable');assert(app.get('connection-details').textContent.includes('/status:'));
    assert.equal(app.get('region').textContent,'Unavailable');
  }
});
test('timeout reports failure without stale health or counts',async()=>{
  const app=browser(async(url,options)=>new Promise((resolve,reject)=>{options.signal.addEventListener('abort',()=>{const e=new Error('aborted');e.name='AbortError';reject(e);});}));
  [...app.scheduled.values()].find(t=>t.ms===4000).fn();await settle();
  assert.equal(app.get('notice').textContent,'API unavailable');assert(app.get('connection-details').textContent.includes('request timed out'));
  assert.equal(app.get('service-health').textContent,'Unavailable');
  assert.equal(app.get('counts').children[0].children[1].textContent,'—');
});

test('duplicate keys are snapshot observations, unknown without usable keys',()=>{
  const outbox={count:3,items:[{idempotencyKey:'k'},{key:'k'},{key:'other'}]};
  assert.equal(data.normalize(status,[task],{outbox}).outboxDuplicates,1);
  assert.equal(data.normalize(status,[],{outbox:{count:0,items:[]}}).outboxDuplicates,0);
  assert.equal(data.normalize(status,[]).outboxDuplicates,null);
  assert.equal(data.normalize(status,[],{outbox:{items:[{}]}}).outboxDuplicates,null);
});
test('region timeline tracks changes and resets on a switch to mock',async()=>{
  let region='us-east-1';
  const app=browser(async url=>({status:200,json:async()=>url==='/api/status'?{...status,region}:routes[url.slice(4)].body}));
  await settle();assert.equal(app.get('region-timeline').children.length,1);
  region='us-west-2';await vm.runInContext('refresh()',app.context);
  assert.equal(app.get('region-timeline').children.length,2);
  assert(app.get('region-timeline').children[1].textContent.includes('us-west-2'));
  assert.equal(app.get('outbox-duplicates').textContent,0);
  app.get('mode').value='mock';await app.get('mode').listeners.change();await settle();
  assert.equal(app.get('region-timeline').children.length,0);
});

test('changing task IDs clears the previous run and region timeline',async()=>{
  let region='us-east-1';
  const app=browser(async url=>{
    if(url==='/api/tasks/t2')return {status:404,json:async()=>({})};
    const result=routes[url.slice(4)];
    return {status:200,json:async()=>url==='/api/status'?{...status,region}:result.body};
  });
  await settle();region='us-west-2';await vm.runInContext('refresh()',app.context);
  assert.equal(app.get('region-timeline').children.length,2);
  app.get('task-ids').value='t2';await vm.runInContext('refresh()',app.context);
  assert.equal(app.get('region-timeline').children.length,1);
  assert.equal(app.get('tasks').children[0].children[0].textContent,'t2');
  assert.equal(app.get('tasks').children[0].children[1].textContent,'Unknown');
});

test('auto polling waits for completion and stale responses cannot replace mock',async()=>{
  const pending=[];
  const app=browser((url,options)=>new Promise(resolve=>pending.push({url,resolve,options})));
  assert(![...app.scheduled.values()].some(t=>t.ms===1000));
  app.get('mode').value='mock';await app.get('mode').listeners.change();await settle();
  assert.equal(app.get('mode-badge').textContent,'Synthetic mock data');
  for(const p of pending)p.resolve({status:200,json:async()=>routes[p.url.slice(4)].body});
  await settle();
  assert.equal(app.get('mode-badge').textContent,'Synthetic mock data');
  assert.equal(app.get('tasks').children.length,4);
  assert.equal([...app.scheduled.values()].filter(t=>t.ms===1000).length,1);
});

test('batch summary parser validates scope and preserves unknown metrics',()=>{
  const summary={simulation:true,counts:{planned:1},rows:[{setup:'C',scenario:'S1',status:'incomplete',runId:'r',metrics:{work_lost:{value:null,status:'unknown'}}}]};
  assert.equal(data.batchSummary(JSON.stringify(summary)).rows[0].metrics.work_lost.value,null);
  for(const value of [{}, {...summary,rows:[{...summary.rows[0],setup:'D'}]}, {...summary,rows:[{...summary.rows[0],metrics:null}]}]) assert.throws(()=>data.batchSummary(JSON.stringify(value)));
});
test('batch summary loads as literal text without replacing live task state',async()=>{
  const app=browser(async url=>({status:200,json:async()=>routes[url.slice(4)].body}));await settle();
  const text=JSON.stringify({simulation:false,counts:{valid:1},rows:[{setup:'C',scenario:'S1',status:'valid',runId:'<img src=x>',metrics:{work_lost:{value:null,status:'unknown'}}}]});
  app.get('batch-file').files=[{size:text.length,text:async()=>text}];
  await app.get('batch-file').listeners.change();
  assert.equal(app.get('batch-rows').children[0].children[2].textContent,'<img src=x>');
  assert(app.get('batch-notice').textContent.includes('Missing metrics are not zero'));
  assert.equal(app.get('tasks').children.length,1);
});

test('planning credits and not-applicable cells do not imply verified metrics',async()=>{
  const app=browser(async url=>({status:200,json:async()=>routes[url.slice(4)].body}));await settle();
  const summary={simulation:false,counts:{planned:30,credited:1,valid:0,missing:29},
    notApplicable:[{setup:'A',scenario:'S2',reason:'no intermediate checkpoints'}],
    rows:[{setup:'C',scenario:'S1',status:'credited',runId:'c-s1-r4',metrics:{},reason:'Ahmed planning credit; raw verification pending'},
      {setup:'B',scenario:'S2',status:'missing',metrics:{},reason:'Historical reuse proposed, not accepted'}]};
  const text=JSON.stringify(summary);app.get('batch-file').files=[{size:text.length,text:async()=>text}];
  await app.get('batch-file').listeners.change();
  assert.equal(app.get('batch-rows').children[0].children[1].textContent,'credited');
  assert(app.get('batch-rows').children[0].children[3].textContent.includes('raw verification pending'));
  assert(app.get('batch-notice').textContent.includes('not verified metrics'));
  assert(app.get('batch-notice').textContent.includes('Not applicable: A/S2'));
  assert.throws(()=>data.batchSummary(JSON.stringify({...summary,notApplicable:[{setup:'C',scenario:'S1'}]})));
});

test('snapshot recovery bounds remain visible without inventing a recovery point',()=>{
  const metric={value:{f4:{task:null}},status:'bounded',upper_bounds:{f4:{task:126.81461}}};
  const text=data.metricSummary(metric);
  assert(text.includes('bounded') && text.includes('upper bounds') && text.includes('126.81461'));
  assert(text.includes('"task":null'));
});

test('real archived results render as incomplete evidence with bounds and unknowns',async()=>{
  const app=browser(async url=>({status:200,json:async()=>routes[url.slice(4)].body}));await settle();
  const archived=JSON.parse(readFileSync('docs/t41-results/calculator-metrics.json','utf8'));
  const rows=Object.entries(archived.runs).map(([runId,run])=>({runId,setup:'C',scenario:'S1',status:'incomplete',metrics:run.metrics}));
  const text=JSON.stringify({simulation:false,counts:{incomplete:2},rows});
  app.get('batch-file').files=[{size:text.length,text:async()=>text}];
  await app.get('batch-file').listeners.change();
  assert.equal(app.get('batch-rows').children.length,2);
  for (const row of app.get('batch-rows').children) {
    assert.equal(row.children[1].textContent,'incomplete');
    const displayed=row.children[3].textContent;
    assert(displayed.includes('upper bounds') && displayed.includes('"correct_percent":100'));
    assert(displayed.includes('divergence_percent: null (unknown)'));
    assert(displayed.includes('"side_effects":null'));
  }
});
