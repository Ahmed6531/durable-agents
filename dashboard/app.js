"use strict";
const $ = id => document.getElementById(id);
let timer, controller, generation = 0, manifestGeneration = 0;
let regionHistory = [], lastKnown, taskScope;
function clearData() {
  $("tasks").replaceChildren(); $("counts").replaceChildren();
  lastKnown = null;
  for (const id of ["region", "updated", "service-health", "recovery-health", "app-version"]) $(id).textContent = "—";
  $("outbox-box").hidden = true; $("task-caption").textContent = "No current data";
  $('outbox-duplicates').textContent = 'Unknown';
}
function render(data) {
  $("region").textContent = data.region ?? "Unavailable";
  if ($('mode').value === 'api' && data.region && regionHistory.at(-1)?.region !== data.region) {
    regionHistory.push({region: data.region, timestamp: new Date().toISOString()});
    regionHistory = regionHistory.slice(-100);
  }
  $('region-timeline').replaceChildren();
  for (const entry of regionHistory) {
    const item = document.createElement('li');
    item.textContent = `${entry.timestamp} · ${entry.region}`;
    $('region-timeline').append(item);
  }
  $("updated").textContent = data.stale ? `STALE · ${data.observedAt || "last known"}` : new Date().toLocaleTimeString();
  $("mode-badge").textContent = $("mode").value === "mock" ? "Synthetic mock data" : data.simulation ? "HTTP API · local simulation" : "HTTP API";
  $("counts").replaceChildren();
  for (const [key, label] of [["total", "Total"], ["NEW", "Pending"], ["RUNNING", "Running"], ["DONE", "Completed"], ["FAILED", "Failed"]]) {
    const card = document.createElement("article"), title = document.createElement("p"), value = document.createElement("strong");
    title.textContent = label; value.textContent = data.counts[key] ?? "—";
    card.append(title, value); $("counts").append(card);
  }
  $("tasks").replaceChildren();
  for (const task of data.tasks) {
    const row = document.createElement("tr");
    const correctness=task.correctness?.startsWith('Verified correct')?'Verified correct':task.correctness?.startsWith('Verified incorrect')?'Verified incorrect':'Unknown';
    const recovery={verified_cross_region:'Verified A → B',same_region:'Same-region recovery',unknown:'Unverified'}[task.recovery]||'Unknown';
    const values=[task.taskId,task.status,task.iteration??"—",task.region??"—",task.error||task.outcome,correctness,recovery,task.checkpoint??"Unavailable"];
    values.forEach((value,column)=>{
      const cell=document.createElement('td');
      if(column===4&&value&&value!=='Unavailable') {
        const details=document.createElement('details'),summary=document.createElement('summary'),body=document.createElement('pre');
        let label='Outcome / error details';
        try {label=JSON.parse(value).finalAction||'Outcome details';} catch {label=task.error?'Stale / error details':'Outcome details';}
        summary.textContent=label;body.textContent=value;details.append(summary,body);cell.append(details);
      } else cell.textContent=value;
      if(column===1)cell.className=`state ${task.status}`;
      row.append(cell);
    });
    $("tasks").append(row);
  }
  $("task-caption").textContent = `${data.tasks.length} monitored · ${data.tasks.filter(t => t.status !== "Unknown").length} available`;
  $("outbox-box").hidden = data.outboxCount === null;
  $("outbox").textContent = data.outboxCount ?? "—";
  $('outbox-duplicates').textContent = data.outboxDuplicates ?? 'Unknown';
  const health = data.health, recovery = health?.recovery;
  $("app-version").textContent = health?.appVersion ?? "Unavailable";
  if (data.stale && (!data.staleFields || data.staleFields.includes('health'))) $("app-version").textContent = 'STALE · ' + $("app-version").textContent;
  const state = value => value === true ? "running" : value === false ? "stopped" : "unknown";
  $("service-health").textContent = health ? `${health.ok ? "Healthy" : "Degraded"} · worker ${state(health.worker?.running)}` : "Unavailable";
  $("recovery-health").textContent = recovery ? `${state(recovery.running)} · last scan ${recovery.lastScanOk === true ? "OK" : recovery.lastScanOk === false ? "failed" : "unknown"} · recovered ${recovery.totalRecovered ?? "unknown"}${recovery.lastError ? ` · ${recovery.lastError}` : ""}` : "Unavailable";
  if (data.stale && (!data.staleFields || data.staleFields.includes("health"))) {$("service-health").textContent="STALE · "+$("service-health").textContent;$("recovery-health").textContent="STALE · "+$("recovery-health").textContent;}
  globalThis.DashboardDemo?.observation(data);
  $("counts-title") && ($("counts-title").textContent = $("mode").value === "replay" ? "Recorded task subset (last known)" : "Global task counts (table view)");
  if ($("mode").value !== "replay") {
    $("notice").className = "connection";
    $("notice").textContent = $("mode").value === "mock" ? "Mock data" : data.warnings.length ? (data.counts.total === null && !data.health && data.outboxCount === null ? "API unavailable" : "API degraded") : "Connected";
    $("connection-details").textContent = data.warnings.join("; ") || "No connection errors.";
  }
}
async function refresh() {
  const current = ++generation;
  clearTimeout(timer); controller?.abort(); controller = new AbortController();
  const activeController = controller;
  if ($("mode").value === "replay") return;
  const timeout = setTimeout(() => activeController.abort(), 4000);
  try {
    let data;
    if ($("mode").value === "mock") data = DashboardData.normalize(DashboardData.mock.status, DashboardData.mock.tasks);
    else {
      const ids = DashboardData.taskIds($("task-ids").value);
      const scope = ids.join('\n');
      if (scope !== taskScope) {
        taskScope = scope; regionHistory = []; clearData(); $('region-timeline').replaceChildren();
        globalThis.DashboardDemo?.clearProbe();
      }
      data = await DashboardData.load(async path => {
        const response = await fetch("/api" + path, {signal: activeController.signal, cache: "no-store", credentials: "omit"});
        return {status: response.status, body: await response.json()};
      }, ids);
    }
    if (current !== generation) return;
    if (lastKnown && $("mode").value === "api") {
      data.staleFields=[];
      if (data.counts.total === null && lastKnown.counts.total !== null) {data.counts=lastKnown.counts;data.staleFields.push('counts');}
      if (!data.region && lastKnown.region) {data.region=lastKnown.region;data.staleFields.push('region');}
      if (!data.health && lastKnown.health) {data.health=lastKnown.health;data.staleFields.push('health');}
      if (data.outboxCount === null && lastKnown.outboxCount !== null) {data.outboxCount=lastKnown.outboxCount;data.outboxDuplicates=lastKnown.outboxDuplicates;data.outboxItems=lastKnown.outboxItems;data.staleFields.push('outbox');}
      data.tasks=data.tasks.map(task=>{
        const previous=lastKnown.tasks.find(p=>p.taskId===task.taskId);
        if(task.status!=='Unknown'||!previous||previous.status==='Unknown')return task;
        data.staleFields.push(task.taskId);
        return {...previous,error:'STALE · last known: '+lastKnown.observedAt+' · '+previous.outcome};
      });
      data.stale=data.staleFields.length>0;
      if(data.stale)data.warnings.push(`STALE ${data.staleFields.join(', ')} retained from ${lastKnown.observedAt}; other endpoints are current`);
    }
    data.observedAt=data.stale?lastKnown.observedAt:new Date().toISOString();
    lastKnown=data;
    render(data);
  } catch (error) {
    if (current !== generation) return;
    if (lastKnown) {lastKnown.stale=true;lastKnown.staleFields=null;render(lastKnown);}
    else clearData(); $("mode-badge").textContent = $("mode").value === "mock" ? "Synthetic mock data" : "HTTP API · unavailable";
    $("notice").className = "connection"; $("notice").textContent = $("mode").value === "mock" ? "Mock unavailable" : "API unavailable";
    $("connection-details").textContent = `Could not refresh: ${error.message}`;
  } finally {
    clearTimeout(timeout);
    if (current === generation && $("mode").value !== "replay" && Number($("interval").value)) timer = setTimeout(refresh, Number($("interval").value));
  }
}
$("manifest").addEventListener("change", async () => {
  const selection = ++manifestGeneration;
  const file = $("manifest").files[0];
  if (!file) return;
  try {
    if (file.size > 1048576) throw new Error("Manifest exceeds 1 MiB");
    const text = await file.text();
    if (selection !== manifestGeneration) return;
    const ids = DashboardData.manifest(text);
    $("task-ids").value = ids.join("\n");
    $("manifest-notice").textContent = `Loaded ${ids.length} task IDs from ${file.name}. File stays in this browser.`;
    refresh();
  } catch (error) {
    if (selection === manifestGeneration) $("manifest-notice").textContent = `Manifest rejected: ${error.message}`;
  }
});
$("controls").addEventListener("submit", event => {event.preventDefault(); refresh();});
$('mode').addEventListener('change', () => {manifestGeneration++; taskScope = undefined; regionHistory = []; clearData(); if ($('mode').value === 'replay') $('notice').className = ''; else { $('notice').className = 'connection'; $('notice').textContent = 'Waiting for connection'; } refresh(); globalThis.DashboardDemo?.mode();});
$('interval').addEventListener('change', () => {refresh();});
window.addEventListener("pagehide", () => {generation++; manifestGeneration++; clearTimeout(timer); controller?.abort();});
refresh();

let batchGeneration = 0;
$('batch-file').addEventListener('change', async () => {
  const generation = ++batchGeneration;
  const file = $('batch-file').files[0];
  if (!file) return;
  try {
    if (file.size > 1048576) throw new Error('Summary exceeds 1 MiB');
    const data = DashboardData.batchSummary(await file.text());
    if (generation !== batchGeneration) return;
    $('batch-rows').replaceChildren();
    for (const row of data.rows) {
      const tr = document.createElement('tr');
      const metrics = Object.entries(row.metrics).map(([name, metric]) => `${name}: ${DashboardData.metricSummary(metric)}`).join('; ');
      for (const value of [`${row.setup}/${row.scenario}`, row.status, row.runId || '—', metrics || row.reason || 'No evidence']) {
        const td = document.createElement('td');td.textContent = value;tr.append(td);
      }
      $('batch-rows').append(tr);
    }
    $('batch-notice').textContent = `${data.simulation ? 'Synthetic simulation' : 'Experiment grid plan and results'} · ${data.rows.length} planned slots · ${JSON.stringify(data.counts)}. Missing metrics are not zero. Credited runs are planning credits, not verified metrics.${data.notApplicable?.length ? ' Not applicable: A/S2 (no intermediate checkpoints).' : ''}`;
  } catch (error) {
    if (generation === batchGeneration) {
      $('batch-rows').replaceChildren();
      $('batch-notice').textContent = `Summary rejected: ${error.message}`;
    }
  }
});
