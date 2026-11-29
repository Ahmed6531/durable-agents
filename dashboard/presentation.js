'use strict';
globalThis.DashboardDemo = (() => {
  const $ = id=>document.getElementById(id), E=DashboardEvidence;
  const node=(tag,text,className)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(className)n.className=className;return n;};
  let probe, resultData, record, index=0, playback, token=0, playing=false, schema, resultGeneration=0, replayGeneration=0, probeGeneration=0;
  const display=v=>v===null||v===undefined?'Unavailable':typeof v==='number'?String(Number(v.toPrecision(7))):String(v);
  function stop() {clearTimeout(playback);playing=false;token++;$('play').textContent='Play';}
  function observation(data) {
    const setup=data.setup||data.health?.setup;
    $('setup-note').textContent=setup==='A'?'Setup A · no durable checkpoints; restart work · cold B':setup==='B'?'Setup B · durable checkpoints · cold B':setup==='C'?'Setup C · durable checkpoints · warm B':'Setup unknown · A: no checkpoints / cold B; B: checkpoints / cold B; C: checkpoints / warm B';
    for(const [id,r] of [['region-a','us-east-1'],['region-b','us-west-2']]) {
      const s=E.regionState(data,r);$(id+'-state').textContent=s;
      $(id).className='region-card '+(data.stale?'stale':s.includes('Unavailable')||s.includes('stopped')?'unavailable':s.includes('Execution')||s.includes('RUNNING task owner')?'active':s.includes('Recovery resume')?'recovering':s.includes('Worker running')?'ready':'unknown');
    }
    $('correctness-note').textContent='DONE is completion. Correctness requires an expected-outcome check; API outcome completeness alone is not verification.';
    $('outbox-rows').replaceChildren();
    for(const r of data.outboxItems||[]) {
      const tr=node('tr');for(const v of [r.idempotencyKey??r.key??'Unknown',r.taskId??'Unknown',r.tool??'Unknown',r.region??'Unknown'])tr.append(node('td',v));$('outbox-rows').append(tr);
    }
    const d=data.duplicates;
    const lines=[`Surviving snapshot duplicate keys: ${data.outboxDuplicates??'Unknown'}`,`Logged duplicate attempts: ${d?.loggedDuplicateAttempts??'Unknown'}`,`Confirmed physical duplicate effects: ${d?.confirmedDuplicatePhysicalEffects??'Unknown'}`];
    lines.push(d?.coverageComplete===true?'Physical audit reported complete':'Physical audit incomplete / unknown');
    if(data.audit)lines.push(`Retrospective archive money-key audit (audit timestamp unavailable): ${data.audit.duplicates} duplicate keys observed / ${data.audit.moneyExecutions} executions; incomplete physical coverage`);
    if(data.audit)lines.push('Final archived outbox snapshot; its visibility during the recorded run is not established.');
    lines.push('One surviving row does not prove exactly-once execution. Unlogged and transient effects may be absent.');
    $('duplicate-detail').textContent=lines.join(' · ');
    $('duplicate-detail').className=(data.outboxDuplicates>0||d?.loggedDuplicateAttempts>0||d?.confirmedDuplicatePhysicalEffects>0||data.audit?.duplicates>0)?'finding':'muted';
    $('record-time').textContent=data.recordedAt?`Recorded observation: ${data.recordedAt}`:'';
  }
  function renderResults(v, bundled=false) {
    resultData=v;
    probeMeasurement();
    $('results-status').textContent=`${v.status.toUpperCase()} · release ${v.frozenRelease} · saved evidence, live controller not observed`;
    $('results-counts').textContent=Object.entries(v.counts).map(([k,n])=>`${k}: ${n}`).join(' · ');
    $('final-summary').hidden=!bundled;
    $('cutoff').textContent=v.evidenceCutoff.inputs.map(i=>`${i.source} · ${i.asOf??'cutoff unspecified'} · ${i.scope}`).join('\n');
    $('totals').textContent=['deadline','terminal'].map(k=>`${k}: `+['done','correct'].map(c=>{const t=v.taskTotals[k][c];return `${c} ${t.percent===null?'Unavailable':`${t.numerator}/${t.denominator} (${t.percent}%)`}`;}).join(' · ')).join('\n');
    $('results-limitations').textContent=[...v.limitations,...v.issues,'Recovery bounds are not exact times. Inferred recovery is not directly measured. Terminal correctness is separate from deadline completion. Matching final replicas do not measure transient divergence. Estimates are not AWS bills. Legacy recovery outputs without the PR #131 regional qualification must be recalculated with the corrected shared calculator before final verification.'].join('\n');
    $('result-rows').replaceChildren();
    const selected=$('scenario-filter').value||'S1',metric=$('metric-filter').value||'task_recovery_seconds';
    for(const c of v.cells.filter(c=>c.scenario===selected)) {
      if(!c.applicable){const tr=node('tr');for(const x of [`${c.setup}/${c.scenario}`,'Not applicable · no intermediate checkpoints','—','—','—','—','—'])tr.append(node('td',x));$('result-rows').append(tr);continue;}
      for(const [component,m] of Object.entries(c.metrics[metric])) {
        const strata=m.strata.length?m.strata:[null];
        for(const s of strata) {
          const tr=node('tr');
          const label=s?`${s.classification.replaceAll('_',' ')} · N=${s.acceptedTasksPerRun??'unknown'} · ${s.release} · ${s.modelMode} · cohort ${s.cohortId}`:'Missing measurement';
          for(const x of [`${c.setup}/${c.scenario}`,component.replaceAll('_',' '),label,s?display(s.median):'Unavailable',s?`${display(s.minimum)} – ${display(s.maximum)}`:'Unavailable',s?`${s.n} ${m.observationLevel} / ${s.runCount} runs`:'0 observations',`${m.unit} · ${m.denominator}\n${JSON.stringify(m.coverage)}\n${s?JSON.stringify(s.cohort):''}`])tr.append(node('td',x));
          $('result-rows').append(tr);
        }
      }
    }
    $('cell-coverage').textContent=v.cells.map(c=>`${c.setup}/${c.scenario}: ${c.applicable?Object.entries(c.counts).map(([k,n])=>`${k} ${n}`).join(', '):'Not applicable'}`).join('\n');
    $('results-provenance').textContent=JSON.stringify({slots:v.slots,runs:v.runs.map(r=>({runId:r.runId,status:r.status,included:r.included,acceptedTasks:r.acceptedTasks,auditStatus:r.auditStatus,auditCoverage:r.auditCoverage,limitations:r.limitations,sources:r.sources})),sources:v.sources},null,2);
    $('charts').hidden=!bundled;
    $('chart-note').textContent=bundled?'Charts generated by T53 for the bundled saved cutoff.':'External results loaded: bundled charts hidden to avoid mixing evidence cutoffs. Use the corresponding generated charts from T53.';
    $('scenario-filter').onchange=()=>renderResults(v,bundled);$('metric-filter').onchange=()=>renderResults(v,bundled);
  }
  async function local(path) {const r=await fetch(path,{credentials:'omit',cache:'no-store'});if(!r.ok)throw Error(`${path}: HTTP ${r.status}`);const text=await r.text();if(text.length>8388608)throw Error('File exceeds 8 MiB');return text;}
  async function loadResults(file) {
    const selection=++resultGeneration;resultData=null;probeMeasurement();
    $('final-summary').hidden=true;$('charts').hidden=true;
    for(const id of ['scenario-filter','metric-filter']){$(id).onchange=null;$(id).disabled=true;}
    $('results-status').textContent='Loading saved results…';
    try {
      schema ||= JSON.parse(await local('/results.schema.json'));
      if(file?.size>8388608)throw Error('Results exceed 8 MiB');
      const text=file?await file.text():await local('/results.json');
      const v=E.results(text,schema);if(selection!==resultGeneration)return;
      renderResults(v,!file);
    }catch(e){if(selection!==resultGeneration)return;resultData=null;probeMeasurement();$('scenario-filter').onchange=null;$('metric-filter').onchange=null;$('results-status').textContent=`Results unavailable / rejected: ${e.message}`;$('result-rows').replaceChildren();for(const id of ['results-counts','cutoff','totals','results-limitations','cell-coverage','results-provenance'])$(id).textContent='';$('charts').hidden=true;$('final-summary').hidden=true;}
    finally {if(selection===resultGeneration)for(const id of ['scenario-filter','metric-filter'])$(id).disabled=false;}
  }
  function showReplay() {
    if(!record)return;
    const data=E.frame(record,index),e=record.events[index];
    if(Date.parse(e.timestamp)>=Date.parse(record.observedAt)) {data.outboxCount=record.outbox.count;data.outboxItems=record.outbox.items;data.outboxDuplicates=record.duplicates.observedDuplicateOutboxRows;data.duplicates=record.duplicates;data.audit=record.audit;}
    render(data);$('mode-badge').textContent='RECORDED REPLAY · offline';
    $('notice').textContent=`${record.runId} · ${e.eventType} · ${e.taskId||e.region||''} · event ${index+1}/${record.events.length}. ${record.limitations.join(' ')}`;
    $('replay-position').value=index;$('replay-clock').textContent=`+${((Date.parse(e.timestamp)-Date.parse(record.events[0].timestamp))/1000).toFixed(3)} s · ${e.timestamp} · ${$('speed').value}× playback`;
    $('replay-markers').replaceChildren();
    for(const marker of record.events.slice(0,index+1).filter(e=>['failure_injection_started','failure_injected','region_restore_started','region_restored'].includes(e.eventType)))$('replay-markers').append(node('li',`${marker.timestamp} · ${marker.eventType} · ${marker.region}`,marker.eventType==='failure_injected'?'probe-fail':''));
    $('replay-provenance').textContent=JSON.stringify({sources:record.sources,qualification:record.qualification,limitations:record.limitations,metrics:record.metrics},null,2);
    probeMeasurement();
  }
  function tick() {
    if(!playing||$('mode').value!=='replay')return;
    if(index>=record.events.length-1){stop();return;}
    const current=token,delay=(Date.parse(record.events[index+1].timestamp)-Date.parse(record.events[index].timestamp))/Number($('speed').value);
    playback=setTimeout(()=>{if(current!==token)return;index++;showReplay();tick();},delay);
  }
  async function enterReplay(file) {
    stop();record=null;clearData();observation({outboxDuplicates:null});const current=++replayGeneration;
    try {if(file?.size>8388608)throw Error('Replay exceeds 8 MiB');const v=E.replay(file?await file.text():await local('/replay.json'));if(current!==replayGeneration||$('mode').value!=='replay')return;record=v;index=0;$('replay-position').max=record.events.length-1;showReplay();}
    catch(e){if(current===replayGeneration&&$('mode').value==='replay'){$('notice').textContent=`Replay unavailable / rejected: ${e.message}`;record=null;clearData();$('mode-badge').textContent='RECORDED REPLAY · unavailable';}}
  }
  function mode() {
    stop();replayGeneration++;probeGeneration++;const replay=$('mode').value==='replay';$('replay-controls').hidden=!replay;
    for(const id of ['task-ids','manifest','interval','refresh'])$(id).disabled=replay;
    if($('mode').value!=='mock'){observation({outboxDuplicates:null});$('mode-badge').textContent=replay?'RECORDED REPLAY · loading':'HTTP API · loading';}
    clearProbe();
    if($('mode').value==='replay')enterReplay();
  }
  function clearProbe() {
    probeGeneration++;probe=null;$('probe-file').value='';$('probe-strip').replaceChildren();$('probe-notice').textContent='No genuine probe loaded. Browser region history is not probe evidence.';$('probe-measurement').textContent='Contractual failover unavailable until matched calculator evidence is loaded.';
  }
  $('play').addEventListener('click',()=>{if(!record||$('mode').value!=='replay')return;if(playing){stop();return;}playing=true;$('play').textContent='Pause';tick();});
  $('restart').addEventListener('click',()=>{stop();index=0;showReplay();});
  $('speed').addEventListener('change',()=>{const active=playing;stop();showReplay();if(active){playing=true;$('play').textContent='Pause';tick();}});
  $('replay-position').addEventListener('input',()=>{stop();index=Number($('replay-position').value);showReplay();});
  $('replay-file').addEventListener('change',()=>{if($('mode').value==='replay'&&$('replay-file').files[0])enterReplay($('replay-file').files[0]);});
  $('results-file').addEventListener('change',()=>{if($('results-file').files[0])return loadResults($('results-file').files[0]);});
  function probeMeasurement() {
    if(probe) {
      const run=resultData?.runs.find(r=>r.runId===probe.runId&&r.sources.some(k=>resultData.sources[k]?.sha256===probe.digest));
      $('probe-measurement').textContent=run?`Source-hash matched T53 calculator failover (${run.runId}, ${run.status}, included=${run.included}): ${DashboardData.metricSummary(run.metrics.failover_time_seconds)}. Failure confirmation-to-B is separate; this does not change official grid validity.`:'No source-hash matched calculator output: contractual failover unavailable. No duration calculated in the browser.';
      $('probe-notice').textContent=`${$('probe-source').value} (operator-selected label) · ${probe.runId} · ${probe.count} discrete samples. One file / one client stream; gaps >2.5s or missing sequences shown. Independent evidence never replaces official validity.`;
    } else $('probe-measurement').textContent=record&&$('mode').value==='replay'?'Recorded calculator failover: '+(record.metrics.failover_time_seconds?.status==='unknown'?'Unavailable (unknown)':DashboardData.metricSummary(record.metrics.failover_time_seconds))+'. No genuine probe recorded; confirmation-to-B is not contractual failover.':'Contractual failover unavailable until matched calculator evidence is loaded.';
  }
  $('probe-source').addEventListener('change',probeMeasurement);
  $('probe-file').addEventListener('change',async()=>{
    const current=++probeGeneration,mode=$('mode').value;
    probe=null;probeMeasurement();$('probe-strip').replaceChildren();
    try {
      const file=$('probe-file').files[0];if(!file)return;if(file.size>8388608)throw Error('Probe exceeds 8 MiB');
      const text=await file.text(),rows=E.csv(text);
      const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,'0')).join('');
      if(current!==probeGeneration||mode!==$('mode').value)return;
      for(const r of rows) {if(r.gap)$('probe-strip').append(node('li','Sampling gap · availability unknown','gap'));const ok=r.success==='true';$('probe-strip').append(node('li',`${r.timestamp} → ${r.completedAt} · #${r.sequence} · ${ok?r.region:'FAILED: '+r.error}`,ok?'probe-ok':'probe-fail'));}
      probe={runId:rows[0].runId,digest,count:rows.length};probeMeasurement();
    }catch(e){if(current!==probeGeneration||mode!==$('mode').value)return;probe=null;probeMeasurement();$('probe-strip').replaceChildren();$('probe-notice').textContent=`Probe unavailable / rejected: ${e.message}`;}
  });
  window.addEventListener('pagehide',()=>{stop();replayGeneration++;probeGeneration++;resultGeneration++;});
  return {observation,mode,loadResults,stop,clearProbe};
})();
DashboardDemo.loadResults();
if (lastKnown) DashboardDemo.observation(lastKnown);
