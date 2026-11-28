/* Presentation adapters only: scientific values come from the Python producers. */
(function(root) {
  'use strict';
  const metrics = ['failover_time_seconds','task_recovery_seconds','work_lost','completion_percent','duplicate_executions','divergence_percent','cost_per_task_usd'];
  const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  // The checked-in contract uses this JSON Schema subset; unknown keywords fail closed.
  function validate(value, schema, contract = schema, path = '$') {
    if (schema.$ref) return validate(value, schema.$ref.split('/').slice(1).reduce((s,k)=>s[k],contract), contract,path);
    const allowed = ['$schema','$defs','title','type','required','properties','additionalProperties','const','enum','items','minItems','maxItems','uniqueItems','pattern','minimum'];
    if (Object.keys(schema).some(k=>!allowed.includes(k))) throw Error('Unsupported schema keyword');
    const type = value === null ? 'null' : Array.isArray(value) ? 'array' : typeof value;
    if (schema.type && ![schema.type].flat().some(t=>t===type || t==='integer' && Number.isSafeInteger(value))) throw Error(`${path}: invalid type`);
    if ('const' in schema && value!==schema.const || schema.enum && !schema.enum.includes(value)) throw Error(`${path}: invalid value`);
    if (typeof value==='number' && (!Number.isFinite(value) || value < (schema.minimum ?? -Infinity))) throw Error(`${path}: invalid number`);
    if (schema.pattern && !new RegExp(schema.pattern).test(value)) throw Error(`${path}: invalid format`);
    if (Array.isArray(value)) {
      if (value.length<(schema.minItems??0) || value.length>(schema.maxItems??Infinity) || schema.uniqueItems && new Set(value.map(v=>JSON.stringify(v))).size!==value.length) throw Error(`${path}: invalid array`);
      value.forEach((v,i)=>validate(v,schema.items||{},contract,`${path}[${i}]`));
    }
    if (object(value)) {
      if (schema.required?.some(k=>!(k in value))) throw Error(`${path}: missing field`);
      for (const [k,v] of Object.entries(value)) {
        const child=schema.properties?.[k] ?? schema.additionalProperties;
        if (child===false) throw Error(`${path}.${k}: unexpected field`);
        if (object(child)) validate(v,child,contract,`${path}.${k}`);
      }
    }
    return value;
  }
  function results(text,schema) {
    if (text.length>8388608) throw Error('Results exceed 8 MiB');
    const v=validate(JSON.parse(text),schema);
    if (new Set(v.cells.map(c=>c.setup+c.scenario)).size!==9 || v.cells.find(c=>c.setup==='A'&&c.scenario==='S2')?.applicable!==false) throw Error('Invalid setup/scenario cells');
    return v;
  }
  function csv(text) {
    if(text.length>8388608) throw Error('Probe exceeds 8 MiB');
    const rows=[];let row=[],field='',quoted=false;
    for(let i=0;i<text.length;i++) {
      const c=text[i];
      if(c==='"') {if(quoted&&text[i+1]==='"'){field+='"';i++;}else {if(!quoted&&field!=='')throw Error('Invalid CSV quote');quoted=!quoted;}}
      else if(!quoted&&(c===','||c==='\n')) {row.push(field.replace(/\r$/,''));field='';if(c==='\n'){rows.push(row);row=[];}}
      else field+=c;
    }
    if(quoted) throw Error('Unclosed CSV quote');
    if(field||row.length){row.push(field.replace(/\r$/,''));rows.push(row);}
    const header=rows.shift();
    if(header?.join(',')!=='timestamp,completedAt,runId,sequence,url,statusCode,success,region,latencyMs,error') throw Error('Expected external probe CSV contract');
    if(rows.some(r=>!(r.length===1&&r[0]==='')&&r.length!==header.length))throw Error('Incomplete or extra CSV fields');
    const parsed=rows.filter(r=>r.length===header.length).map(r=>Object.fromEntries(header.map((h,i)=>[h,r[i]])));
    const ids=new Set(),seen=new Set();
    for(const r of parsed) {
      const start=Date.parse(r.timestamp),end=Date.parse(r.completedAt),seq=Number(r.sequence);
      if(Object.values(r).some(v=>v===undefined)||!r.runId||!/^\d+$/.test(r.sequence)||!Number.isSafeInteger(seq)||seq<1||!Number.isFinite(start)||end<start||!Number.isFinite(end)||!['true','false'].includes(r.success)||!r.latencyMs.trim()||!Number.isFinite(Number(r.latencyMs))||Number(r.latencyMs)<0||r.statusCode&&!/^[1-5][0-9]{2}$/.test(r.statusCode)||r.success==='true'&&(r.statusCode!=='200'||!r.region||r.error)||r.success==='false'&&!r.error||seen.has(seq)) throw Error('Invalid or duplicate probe observation');
      ids.add(r.runId);seen.add(seq);
    }
    if(ids.size!==1) throw Error('Select one run and one client stream');
    parsed.sort((a,b)=>Date.parse(a.timestamp)-Date.parse(b.timestamp));
    return parsed.map((r,i)=>({...r,gap:i>0&&(Number(r.sequence)!==Number(parsed[i-1].sequence)+1 || Date.parse(r.timestamp)-Date.parse(parsed[i-1].completedAt)>2500)}));
  }
  function replay(text) {
    if(text.length>8388608) throw Error('Replay exceeds 8 MiB');
    const v=JSON.parse(text);
    if(v.schemaVersion!=='t55.replay.v1'||!['A','B','C'].includes(v.setup)||!Array.isArray(v.events)||!v.events.length||!Array.isArray(v.taskIds)||!v.taskIds.length||!Array.isArray(v.sources)||!v.sources.length||v.sources.some(s=>!s.path||!/^[a-f0-9]{64}$/.test(s.sha256))) throw Error('Invalid replay contract/provenance');
    const data=typeof module!=='undefined'?require('./data.js'):DashboardData;
    if(data.taskIds(v.taskIds).length!==v.taskIds.length)throw Error('Duplicate task IDs');
    if(!v.runId||!['S0','S1','S2','S3'].includes(v.scenario)||!v.outbox||!Array.isArray(v.outbox.items)||!object(v.duplicates)||!Array.isArray(v.limitations)||v.limitations.some(x=>typeof x!=='string')||!object(v.metrics)||!Number.isFinite(Date.parse(v.observedAt)))throw Error('Incomplete replay evidence');
    const count=v=>Number.isSafeInteger(v)&&v>=0;
    if(!count(v.outbox.count)||v.outbox.count!==v.outbox.items.length||data.duplicateRows(v.outbox)===null||v.outbox.items.some(r=>!v.taskIds.includes(r.taskId)))throw Error('Invalid outbox snapshot');
    for(const key of ['observedDuplicateOutboxRows','loggedDuplicateAttempts','confirmedDuplicatePhysicalEffects'])if(v.duplicates[key]!==null&&!count(v.duplicates[key]))throw Error('Invalid duplicate coverage');
    if(typeof v.duplicates.coverageComplete!=='boolean'||v.duplicates.coverageComplete&&v.duplicates.confirmedDuplicatePhysicalEffects===null||v.duplicates.observedDuplicateOutboxRows!==null&&v.duplicates.observedDuplicateOutboxRows!==data.duplicateRows(v.outbox))throw Error('Contradictory duplicate coverage');
    if(v.audit!==undefined&&(!object(v.audit)||['moneyExecutions','moneyKeys','duplicates'].some(k=>!count(v.audit[k]))||!object(v.audit.duplicateKeys)||v.audit.moneyKeys>v.audit.moneyExecutions||v.audit.duplicates>v.audit.moneyKeys||v.audit.duplicates!==Object.keys(v.audit.duplicateKeys).length))throw Error('Invalid money-key audit');
    let previous=-Infinity;
    for(const e of v.events) {
      const t=Date.parse(e.timestamp);
      if(!Number.isFinite(t)||t<previous||typeof e.eventType!=='string'||e.taskId&&!v.taskIds.includes(e.taskId)||e.recovery&&!['verified_cross_region','same_region','unknown'].includes(e.recovery)) throw Error('Invalid replay event ordering or task');
      const taskKinds=['iteration_started','checkpoint_saved','task_resumed','terminal_snapshot'];
      if(taskKinds.includes(e.eventType)&&!e.taskId || e.iteration!==undefined&&e.iteration!==null&&(!Number.isSafeInteger(e.iteration)||e.iteration<0) || e.region!==undefined&&e.region!==null&&!['us-east-1','us-west-2'].includes(e.region) || e.eventType==='terminal_snapshot'&&(!['DONE','FAILED'].includes(e.status)||(e.correct!==null&&typeof e.correct!=='boolean')||(e.actualOutcome!==null&&!object(e.actualOutcome))||(e.correct===true&&(e.status!=='DONE'||!object(e.actualOutcome)))))throw Error('Invalid task evidence');
      if(e.checkpointVersion!==undefined&&e.checkpointVersion!==null&&!count(e.checkpointVersion))throw Error('Invalid checkpoint version');
      if(e.recovery==='verified_cross_region'&&(e.region!=='us-west-2'||v.qualification!=='experiments.metrics.regional_resume (PR #131 correction)'))throw Error('Unqualified regional recovery');
      previous=t;
    }
    return v;
  }
  function frame(record,index) {
    const tasks=record.taskIds.map(taskId=>({taskId,status:'Unknown',iteration:null,region:null,outcome:'Unavailable',correctness:'Unknown',recovery:'Unknown'}));
    const byId=new Map(tasks.map(t=>[t.taskId,t]));const regionStates={};let last=null;
    for(const e of record.events.slice(0,index+1)) {
      last=e;const t=byId.get(e.taskId);
      if(t) {
        if(['iteration_started','task_resumed','checkpoint_saved'].includes(e.eventType)) {t.status='RUNNING';t.region=e.region;t.iteration=e.iteration;if(record.scenario==='S0'||!regionStates[e.region]?.includes('failure confirmed'))regionStates[e.region]=e.eventType==='task_resumed'?'Recovery resume observed (last known)':'Execution observed (last known)';}
        if(e.checkpointVersion!==undefined)t.checkpoint=e.checkpointVersion;
        if(e.recovery)t.recovery=e.recovery;
        if(e.eventType==='terminal_snapshot'){t.status=e.status;t.outcome=e.actualOutcome===null?'Unavailable':JSON.stringify(e.actualOutcome);t.correctness=e.correct===true?'Verified correct (terminal checker)':e.correct===false?'Verified incorrect':'Unknown';}
      }
      if(e.eventType==='failure_injected')regionStates[e.region]=record.scenario==='S0'?'Instance failure confirmed; routing unknown':'Unavailable via ALB (failure confirmed)';
      if(e.eventType==='region_restore_started')regionStates[e.region]='Restoration in progress';
      if(e.eventType==='region_restored')regionStates[e.region]='ALB healthy; worker unknown';
    }
    return {tasks,counts:Object.fromEntries(['NEW','RUNNING','DONE','FAILED','total'].map(k=>[k,k==='total'?tasks.length:tasks.filter(t=>t.status===k).length])),region:null,health:null,warnings:[],outboxCount:null,outboxDuplicates:null,regionStates,setup:record.setup,recordedAt:last?.timestamp};
  }
  function regionState(data,region) {
    if(data.stale&&(!data.staleFields||data.staleFields.some(f=>['health','region'].includes(f))))return 'Stale · last known state';
    if(data.regionStates?.[region])return data.regionStates[region];
    const h=data.health;
    if(h?.region===region){if(h.worker?.running===true)return data.tasks?.some(t=>t.status==='RUNNING'&&t.region===region)?'RUNNING task owner · worker running':h.ok===true?'Worker running · execution not observed':'Worker running · degraded recovery';if(h.worker?.running===false)return 'Worker stopped / unavailable';}
    return data.region===region?'HTTP responder · worker unknown':'Unknown · not independently observed';
  }
  const api={metrics,validate,results,csv,replay,frame,regionState};
  if(typeof module!=='undefined')module.exports=api;else root.DashboardEvidence=api;
})(globalThis);
