"use strict";
const $ = id => document.getElementById(id);
let timer, controller, generation = 0, manifestGeneration = 0;
let regionHistory = [];
function clearData() {
  $("tasks").replaceChildren(); $("counts").replaceChildren();
  for (const id of ["region", "updated", "service-health", "recovery-health"]) $(id).textContent = "—";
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
  $("updated").textContent = new Date().toLocaleTimeString();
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
    for (const value of [task.taskId, task.status, task.iteration ?? "—", task.region ?? "—", task.error || task.outcome]) {
      const cell = document.createElement("td"); cell.textContent = value;
      if (value === task.status) cell.className = `state ${task.status}`;
      row.append(cell);
    }
    $("tasks").append(row);
  }
  $("task-caption").textContent = `${data.tasks.length} monitored · ${data.tasks.filter(t => t.status !== "Unknown").length} available`;
  $("outbox-box").hidden = data.outboxCount === null;
  $("outbox").textContent = data.outboxCount ?? "—";
  $('outbox-duplicates').textContent = data.outboxDuplicates ?? 'Unknown';
  const health = data.health, recovery = health?.recovery;
  const state = value => value === true ? "running" : value === false ? "stopped" : "unknown";
  $("service-health").textContent = health ? `${health.ok ? "Healthy" : "Degraded"} · worker ${state(health.worker?.running)}` : "Unavailable";
  $("recovery-health").textContent = recovery ? `${state(recovery.running)} · last scan ${recovery.lastScanOk === true ? "OK" : recovery.lastScanOk === false ? "failed" : "unknown"} · recovered ${recovery.totalRecovered ?? "unknown"}${recovery.lastError ? ` · ${recovery.lastError}` : ""}` : "Unavailable";
  $("notice").className = data.warnings.length ? "error" : "";
  $("notice").textContent = data.warnings.join("; ") || (data.tasks.length ? "Up to date" : "Global status loaded. Add task IDs or a manifest to monitor individual tasks.");
}
async function refresh() {
  const current = ++generation;
  clearTimeout(timer); controller?.abort(); controller = new AbortController();
  const activeController = controller;
  clearData(); $("notice").className = ""; $("notice").textContent = "Loading…";
  const timeout = setTimeout(() => activeController.abort(), 4000);
  try {
    let data;
    if ($("mode").value === "mock") data = DashboardData.normalize(DashboardData.mock.status, DashboardData.mock.tasks);
    else {
      const ids = DashboardData.taskIds($("task-ids").value);
      data = await DashboardData.load(async path => {
        const response = await fetch("/api" + path, {signal: activeController.signal, cache: "no-store", credentials: "omit"});
        return {status: response.status, body: await response.json()};
      }, ids);
    }
    if (current !== generation) return;
    render(data);
  } catch (error) {
    if (current !== generation) return;
    clearData(); $("mode-badge").textContent = $("mode").value === "mock" ? "Synthetic mock data" : "HTTP API · unavailable";
    $("notice").className = "error"; $("notice").textContent = `Could not refresh: ${error.message}`;
  } finally {
    clearTimeout(timeout);
    if (current === generation && Number($("interval").value)) timer = setTimeout(refresh, Number($("interval").value));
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
$('mode').addEventListener('change', () => {regionHistory = []; clearData(); refresh();});
$('interval').addEventListener('change', () => {clearData(); refresh();});
window.addEventListener("pagehide", () => {clearTimeout(timer); controller?.abort();});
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
      const metrics = Object.entries(row.metrics).map(([name, metric]) => `${name}: ${JSON.stringify(metric?.value ?? null)} (${metric?.status ?? 'unknown'})`).join('; ');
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
