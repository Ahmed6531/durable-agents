const {test}=require('node:test'),assert=require('node:assert/strict'),{readFileSync}=require('node:fs'),vm=require('node:vm');
const E=require('../dashboard/evidence.js'),D=require('../dashboard/data.js');
const read=p=>readFileSync(p,'utf8'),schema=JSON.parse(read('docs/t53-results.schema.json')),results=JSON.parse(read('docs/t53-results/results.json')),record=E.replay(read('dashboard/replay.json'));
const clone=v=>JSON.parse(JSON.stringify(v));
test('final snapshot retains agreed omissions in the dashboard contract',()=>{
 const v=E.results(read('docs/t53-final-results/results.json'),schema);
 assert.equal(v.status,'final');assert.equal(v.counts.omitted,2);assert.equal(v.counts.pending,0);
 assert.equal(v.slots.filter(s=>s.omission).length,2);
});
test('actual T53 contract, preliminary/final, nine cells, seven metrics and null/zero/bounds/inference survive',()=>{
 const v=E.results(JSON.stringify(results),schema);assert.equal(v.status,'preliminary');
 for(const c of v.cells)assert.deepEqual(Object.keys(c.metrics).sort(),E.metrics.slice().sort());
 assert.equal(v.cells.find(c=>c.setup==='A'&&c.scenario==='S2').applicable,false);
 const classes=v.cells.flatMap(c=>Object.values(c.metrics).flatMap(m=>Object.values(m).flatMap(x=>x.strata.map(s=>s.classification))));
 assert(classes.includes('upper_bound'));
 const inferred=clone(v);inferred.cells[0].metrics.task_recovery_seconds.seconds.strata=[{...v.cells[6].metrics.task_recovery_seconds.seconds.strata[0],classification:'inferred'}];assert.equal(E.results(JSON.stringify(inferred),schema).cells[0].metrics.task_recovery_seconds.seconds.strata[0].classification,'inferred');
 assert(v.cells.some(c=>!c.metrics.failover_time_seconds.seconds.strata.length));
 const final=clone(v);final.status='final';assert.equal(E.results(JSON.stringify(final),schema).status,'final');
 assert(classes.includes('audit_observed'));
});
test('malformed results fail closed at schema trust boundary',()=>{
 const variants=[v=>delete v.taskTotals,v=>v.counts.planned=-1,v=>v.cells[0].metrics.work_lost.iterations.strata.push({median:0}),v=>v.cells[1]=v.cells[0],v=>v.schemaVersion='old',v=>v.cells[1].applicable=true,v=>v.status='accepted',v=>v.extra=1,v=>v.cells[0].metrics.failover_time_seconds.seconds.strata=[{...v.cells[0].metrics.cost_per_task_usd.accepted_task.strata[0],median:'zero'}]];
 for(const mutate of variants){const v=clone(results);mutate(v);assert.throws(()=>E.results(JSON.stringify(v),schema));}
 assert.throws(()=>E.results('{',schema));
});
test('architecture never promotes a shallow responder or unobserved standby into worker health',()=>{
 assert.match(E.regionState({region:'us-east-1'},'us-east-1'),/worker unknown/);
 assert.match(E.regionState({region:'us-east-1'},'us-west-2'),/Unknown/);
 assert.match(E.regionState({stale:true,health:{region:'us-east-1',ok:true,worker:{running:true}}},'us-east-1'),/Stale/);
 assert.match(E.regionState({health:{region:'us-west-2',ok:true,worker:{running:true}}},'us-west-2'),/Worker running/);
 assert.match(E.regionState({health:{region:'us-east-1',worker:{running:false}}},'us-east-1'),/unavailable/);
});
const header='timestamp,completedAt,runId,sequence,url,statusCode,success,region,latencyMs,error\n';
const csv=header+'2026-01-01T00:00:00Z,2026-01-01T00:00:00.1Z,r,1,http://example/health,200,true,us-east-1,100,\n2026-01-01T00:00:01Z,2026-01-01T00:00:02Z,r,2,http://example/health,,false,,1000,timeout\n2026-01-01T00:00:08Z,2026-01-01T00:00:08.1Z,r,5,http://example/health,200,true,us-west-2,100,\n';
test('probe chronology, failures, separated sampling gaps and strict single stream',()=>{
 const rows=E.csv(csv);assert.equal(rows.length,3);assert.equal(rows[1].success,'false');assert.equal(rows[2].gap,true);assert.equal(rows[1].gap,false);
 for(const s of [csv.replace(',r,5,',',other,5,'),csv.replace(',r,5,',',r,2,'),csv.replace('200,true,us-west-2','500,true,us-west-2'),header,'garbage'])assert.throws(()=>E.csv(s));
});
test('genuine replay preserves event order, terminal snapshots and shared calculator qualification',()=>{
 assert.equal(record.taskIds.length,5);assert(record.sources.every(s=>s.sha256.length===64));
 assert(record.events.filter(e=>e.eventType==='task_resumed').every(e=>e.recovery==='verified_cross_region'));
 assert(record.limitations.some(s=>s.includes('No genuine external probe')));
 const start=E.frame(record,0),end=E.frame(record,record.events.length-1);
 assert.equal(start.tasks.filter(t=>t.status==='DONE').length,0);assert.equal(end.counts.DONE,5);
 assert(end.tasks.every(t=>t.correctness.includes('Verified correct')));
 assert(end.tasks.every(t=>t.recovery==='verified_cross_region'));
 const bad=clone(record);bad.events.reverse();assert.throws(()=>E.replay(JSON.stringify(bad)));
 for(const n of [4,5]) {const r=clone(record);r.taskIds=r.taskIds.slice(0,n);assert.equal(E.frame(r,0).tasks.length,n);}
});
test('same-region and ambiguous derived recovery stay separate from cross-region',()=>{
 const r=clone(record),tid=r.taskIds[0];r.events=[{timestamp:'2026-01-01T00:00:00Z',eventType:'task_resumed',taskId:tid,region:'us-east-1',iteration:2,recovery:'same_region'},{timestamp:'2026-01-01T00:00:01Z',eventType:'task_resumed',taskId:tid,region:'us-east-1',iteration:2,recovery:'unknown'}];
 assert.equal(E.frame(r,0).tasks[0].recovery,'same_region');assert.equal(E.frame(r,1).tasks[0].recovery,'unknown');
 assert(!read('dashboard/evidence.js').includes('failureId'));
});
function app() {
 class Element {constructor(){this.value='';this.textContent='';this.children=[];this.listeners={};this.files=[];}replaceChildren(){this.children=[];}append(...c){this.children.push(...c);}addEventListener(n,f){this.listeners[n]=f;}}
 const nodes=new Map(),get=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};get('mode').value='mock';get('interval').value='1000';get('speed').value='30';get('scenario-filter').value='S1';get('metric-filter').value='task_recovery_seconds';
 let next=0;const timers=new Map(),calls=[],events={};
 const files={'/results.schema.json':schema,'/results.json':JSON.parse(read('docs/t53-final-results/results.json')),'/replay.json':record};
 const context=vm.createContext({DashboardData:D,DashboardEvidence:E,document:{getElementById:get,createElement:()=>new Element()},window:{addEventListener:(n,f)=>(events[n]??=[]).push(f)},AbortController,Date,setTimeout:(f,ms)=>{timers.set(++next,{f,ms});return next;},clearTimeout:id=>timers.delete(id),fetch:async path=>{calls.push(path);if(!(path in files))throw Error('Offline fixture only');return{ok:true,status:200,text:async()=>JSON.stringify(files[path])};}});
 vm.runInContext(read('dashboard/app.js'),context);vm.runInContext(read('dashboard/presentation.js'),context);
 return{get,timers,calls,context,events};
}
const settle=()=>new Promise(r=>setImmediate(r));
test('results render, unsupported/missing/bounded/inferred labels, safe malformed replacement and charts cutoff',async()=>{
 const a=app();await settle();assert.match(a.get('results-status').textContent,/FINAL/);assert.match(a.get('results-counts').textContent,/omitted: 2/);assert.match(a.get('totals').textContent,/134\/134/);assert.equal(a.get('final-summary').hidden,false);assert(a.get('result-rows').children.some(r=>r.children[2].textContent.includes('upper bound')));
 a.get('scenario-filter').value='S2';a.get('scenario-filter').onchange();assert(a.get('result-rows').children.some(r=>r.children[1].textContent.includes('Not applicable')));
 a.get('results-file').files=[{size:1,text:async()=>JSON.stringify(results)}];await a.get('results-file').listeners.change();assert.equal(a.get('final-summary').hidden,true);assert.equal(a.get('charts').hidden,true);
 a.get('results-file').files=[{size:1,text:async()=>'{'}];await a.get('results-file').listeners.change();assert.match(a.get('results-status').textContent,/rejected/);assert.equal(a.get('result-rows').children.length,0);assert.equal(a.get('charts').hidden,true);assert.equal(a.get('final-summary').hidden,true);
});
test('offline replay play/pause/restart/navigation and mode cleanup never request APIs',async()=>{
 const a=app();await settle();a.get('mode').value='replay';a.get('mode').listeners.change();await settle();assert.equal(a.get('tasks').children.length,5);assert.match(a.get('mode-badge').textContent,/REPLAY/);
 assert.equal(a.timers.size,0);a.get('play').listeners.click();assert.equal(a.timers.size,1);a.get('play').listeners.click();assert.equal(a.timers.size,0);
 a.get('replay-position').value=record.events.length-1;a.get('replay-position').listeners.input();assert(a.get('tasks').children.every(r=>r.children[1].textContent==='DONE'));assert.match(a.get('duplicate-detail').textContent,/incomplete physical coverage/);
 a.get('restart').listeners.click();assert(a.get('tasks').children.some(r=>r.children[1].textContent!=='DONE'));
 a.get('play').listeners.click();a.get('mode').value='mock';a.get('mode').listeners.change();assert.equal(a.get('tasks').children.length,4);assert.equal([...a.timers.values()].filter(t=>t.ms===1000).length,1);assert(!a.calls.some(p=>p.startsWith('/api')));
});
test('outbox confirmed findings are red; zero is observed, physical unknown remains unknown',async()=>{
 const a=app();await settle();vm.runInContext(`DashboardDemo.observation({outboxDuplicates:1,outboxItems:[{key:'k',taskId:'t'}]})`,a.context);assert.equal(a.get('duplicate-detail').className,'finding');assert.equal(a.get('outbox-rows').children.length,1);assert.match(a.get('duplicate-detail').textContent,/physical duplicate effects: Unknown/);
 vm.runInContext(`DashboardDemo.observation({outboxDuplicates:0})`,a.context);assert.equal(a.get('duplicate-detail').className,'muted');assert.match(a.get('duplicate-detail').textContent,/keys: 0/);
});
test('actual probe strip renders gaps/failures and missing matching metrics without pooling streams',async()=>{
 const a=app();await settle();a.context.crypto=require('node:crypto').webcrypto;a.context.TextEncoder=TextEncoder;
 a.get('probe-file').files=[{size:csv.length,text:async()=>csv}];a.get('probe-source').value='Independent external probe';
 await a.get('probe-file').listeners.change();assert.equal(a.get('probe-strip').children.length,4);assert.match(a.get('probe-notice').textContent,/Independent/);assert.match(a.get('probe-measurement').textContent,/No source-hash matched/);assert(a.get('probe-strip').children.some(n=>n.className==='probe-fail'));
});
test('live changes regions, preserves stale fields on partial failure, and retains explicit unknown correctness',async()=>{
 const a=app();await settle();let region='us-east-1',fail=false;
 a.context.fetch=async url=>({status:fail&&url.includes('region-health')?500:200,json:async()=>url.includes('region-health')?{region,ok:true,setup:'C',worker:{running:true},recovery:{running:true,lastScanOk:true}}:url.includes('/status')?{region,counts:{NEW:0,RUNNING:1,DONE:0,FAILED:0}}:url.includes('/outbox')?{count:0,items:[]}:{taskId:'t1',status:'RUNNING',iteration:3,ownerRegion:region}});
 a.get('task-ids').value='t1';a.get('mode').value='api';a.get('mode').listeners.change();await settle();assert.match(a.get('region-a-state').textContent,/worker running/,JSON.stringify({notice:a.get('notice').textContent,service:a.get('service-health').textContent,type:vm.runInContext('typeof DashboardDemo',a.context),rows:a.get('tasks').children.length}));assert.match(a.get('region-b-state').textContent,/Unknown/);
 region='us-west-2';await vm.runInContext('refresh()',a.context);assert.match(a.get('region-b-state').textContent,/worker running/);assert.match(a.get('region-a-state').textContent,/Unknown/);assert.match(a.get('tasks').children[0].children[5].textContent,/Unknown/);
 fail=true;await vm.runInContext('refresh()',a.context);assert.match(a.get('region-b-state').textContent,/Stale/);assert.match(a.get('service-health').textContent,/STALE/);
});
test('inferred and observed-zero result rendering preserve classification and value',async()=>{
 const a=app();await settle();const v=clone(results),s=v.cells[6].metrics.task_recovery_seconds.seconds.strata[0];v.cells[3].metrics.task_recovery_seconds.seconds.strata=[{...s,median:0,minimum:0,maximum:0,classification:'inferred'}];
 a.get('results-file').files=[{size:1,text:async()=>JSON.stringify(v)}];await a.get('results-file').listeners.change();const row=a.get('result-rows').children.find(r=>r.children[2].textContent.includes('inferred'));assert(row);assert.equal(row.children[3].textContent,'0');assert.equal(a.get('charts').hidden,true);
});
test('probe matching is invalidated by results replacement, rejection and a malformed next probe',async()=>{
 const a=app();await settle();a.context.crypto=require('node:crypto').webcrypto;a.context.TextEncoder=TextEncoder;
 const v=clone(results),digest=require('node:crypto').createHash('sha256').update(csv).digest('hex');
 v.sources.probe={path:'r/probe.csv',sha256:digest};v.runs=[{...v.runs[0],runId:'r',sources:['probe'],metrics:{failover_time_seconds:{status:'measured',value:7}}}];
 a.get('results-file').files=[{size:1,text:async()=>JSON.stringify(v)}];await a.get('results-file').listeners.change();
 a.get('probe-file').files=[{size:1,text:async()=>csv}];await a.get('probe-file').listeners.change();assert.match(a.get('probe-measurement').textContent,/7 \(measured\)/);
 a.get('results-file').files=[{size:1,text:async()=>JSON.stringify(results)}];await a.get('results-file').listeners.change();assert.match(a.get('probe-measurement').textContent,/No source-hash matched/);
 a.get('results-file').files=[{size:1,text:async()=>JSON.stringify(v)}];await a.get('results-file').listeners.change();assert.match(a.get('probe-measurement').textContent,/7 \(measured\)/);
 a.get('probe-file').files=[{size:1,text:async()=>'{'}];await a.get('probe-file').listeners.change();assert(!a.get('probe-measurement').textContent.includes('7 (measured)'));
});
test('changing live task scope clears the previous probe',async()=>{
 const a=app();await settle();let cleared=0;
 vm.runInContext('DashboardDemo.clearProbe = () => { globalThis.cleared = (globalThis.cleared || 0) + 1; }',a.context);
 a.get('mode').value='api';a.get('task-ids').value='run-one';await vm.runInContext('refresh()',a.context);
 cleared=a.context.cleared;
 a.get('task-ids').value='run-two';await vm.runInContext('refresh()',a.context);
 assert.equal(a.context.cleared,cleared+1);
});
test('CSV rejects extra fields, incomplete rows, empty latency and invalid numeric notation',()=>{
 for(const text of [csv.replace('100,\n','100,,extra\n'),csv+'broken\n',csv.replace(',100,',',,'),csv.replace(',r,1,',',r,1e0,')])assert.throws(()=>E.csv(text));
});
test('replay rejects contradictory audit/count/identity data and accepts unknown correctness',()=>{
 for(const change of [v=>v.outbox.count++,v=>v.duplicates.loggedDuplicateAttempts=-1,v=>v.audit.duplicates=1,v=>v.duplicates.observedDuplicateOutboxRows=1,v=>v.duplicates.coverageComplete=true,v=>v.taskIds.push(v.taskIds[0]),v=>v.events.find(e=>e.eventType==='task_resumed').region='us-east-1']){const v=clone(record);change(v);assert.throws(()=>E.replay(JSON.stringify(v)));}
 const v=clone(record);for(const e of v.events.filter(e=>e.eventType==='terminal_snapshot')){e.correct=null;e.actualOutcome=null;}assert(E.frame(E.replay(JSON.stringify(v)),v.events.length-1).tasks.every(t=>t.correctness==='Unknown'));
 assert(record.events.filter(e=>e.eventType==='checkpoint_saved').every(e=>Number.isInteger(e.checkpointVersion)));
});
test('current 503 health stays current; malformed outbox cannot crash rendering',async()=>{
 const a=app();await settle();let degraded=false;
 a.context.fetch=async url=>({status:degraded&&url.includes('region-health')?503:200,json:async()=>url.includes('region-health')?{region:'us-east-1',ok:!degraded,setup:'C',worker:{running:!degraded},recovery:{running:true,lastScanOk:true}}:url.includes('/status')?{region:'us-east-1',counts:{NEW:0,RUNNING:0,DONE:0,FAILED:0}}:{count:degraded?1:0,items:degraded?[null]:[]}});
 a.get('mode').value='api';a.get('mode').listeners.change();await settle();degraded=true;await vm.runInContext('refresh()',a.context);assert.equal(a.get('service-health').textContent,'Degraded · worker stopped');assert.match(a.get('region-a-state').textContent,/unavailable/);assert.match(a.get('connection-details').textContent,/invalid response schema/);
});
test('pagehide aborts pending live requests and never schedules another poll',async()=>{
 const a=app();await settle();let complete;const pending=new Promise(r=>complete=r);a.context.fetch=()=>pending;a.get('mode').value='api';a.get('mode').listeners.change();for(const f of a.events.pagehide)f();complete({status:500,json:async()=>({})});await settle();assert.equal(a.timers.size,0);
});
test('replay failure, recovery and restored ALB indicators preserve distinct evidence',()=>{
 const fail=record.events.findIndex(e=>e.eventType==='failure_injected'),resume=record.events.findIndex(e=>e.eventType==='task_resumed'),restored=record.events.findIndex(e=>e.eventType==='region_restored');
 assert.match(E.frame(record,fail).regionStates['us-east-1'],/Unavailable/);assert.match(E.frame(record,resume).regionStates['us-west-2'],/Recovery resume/);assert.match(E.frame(record,restored).regionStates['us-east-1'],/ALB healthy; worker unknown/);
});
test('replay reaches its actual end, stops, and can restart for repeated playback',async()=>{
 const a=app();await settle();a.get('mode').value='replay';a.get('mode').listeners.change();await settle();a.get('play').listeners.click();
 let steps=0;while(a.timers.size){const [id,t]=[...a.timers.entries()].at(-1);a.timers.delete(id);t.f();assert(++steps<=record.events.length);}
 assert.equal(a.get('play').textContent,'Play');assert.equal(a.get('replay-position').value,record.events.length-1);
 a.get('play').listeners.click();assert.equal(a.timers.size,0);a.get('restart').listeners.click();a.get('play').listeners.click();assert.equal(a.timers.size,1);
});
test('a pending manifest cannot refresh a different mode',async()=>{
 const a=app();await settle();let finish;a.get('manifest').files=[{size:1,text:()=>new Promise(r=>finish=r)}];const pending=a.get('manifest').listeners.change();a.get('mode').value='replay';a.get('mode').listeners.change();await settle();finish('{"taskIds":["old-live-task"]}');await pending;assert.equal(a.get('task-ids').value,'');assert.equal(a.get('tasks').children.length,5);
});
test('all schema evidence classifications render without turning null into zero',async()=>{
 const a=app();await settle();const classes=schema.$defs.stratum.properties.classification.enum;
 for(const classification of classes){const v=clone(results),s=v.cells[6].metrics.task_recovery_seconds.seconds.strata[0];s.classification=classification;s.median=null;s.minimum=null;s.maximum=null;a.get('results-file').files=[{size:1,text:async()=>JSON.stringify(v)}];await a.get('results-file').listeners.change();const row=a.get('result-rows').children.find(r=>r.children[0].textContent==='C/S1');assert(row.children[2].textContent.includes(classification.replaceAll('_',' ')));assert.equal(row.children[3].textContent,'Unavailable');}
});
test('S0 replay does not turn an instance crash into a regional routing outage',()=>{
 const r=clone(record);r.scenario='S0';const failure=r.events.findIndex(e=>e.eventType==='failure_injected');assert.match(E.frame(r,failure).regionStates['us-east-1'],/routing unknown/);
});
