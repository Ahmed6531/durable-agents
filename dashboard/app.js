"use strict";
const $ = id => document.getElementById(id);
let timer, controller, generation = 0;
const params = new URLSearchParams(location.search);
if (params.get("api")) { $("api-url").value = params.get("api"); $("mode").value = "api"; }
function clearData() {
  $("tasks").replaceChildren(); $("counts").replaceChildren();
  $("region").textContent = "—"; $("updated").textContent = "—";
  $("outbox-box").hidden = true; $("task-caption").textContent = "No current data";
}
function render(data) {
  $("region").textContent = data.region ?? "Unavailable";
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
    for (const value of [task.taskId, task.status, task.iteration ?? "—", task.region ?? "—"]) {
      const cell = document.createElement("td"); cell.textContent = value;
      if (value === task.status) cell.className = `state ${task.status}`;
      row.append(cell);
    }
    $("tasks").append(row);
  }
  $("task-caption").textContent = data.tasks.length ? `${data.tasks.length} tasks` : "No tasks yet";
  $("outbox-box").hidden = data.outboxCount === null;
  $("outbox").textContent = data.outboxCount ?? "—";
  $("notice").textContent = data.warnings.join("; ") || (data.tasks.length ? "Up to date" : "No tasks to display");
}
async function refresh() {
  const current = ++generation;
  clearTimeout(timer); controller?.abort(); controller = new AbortController();
  const activeController = controller;
  $("notice").className = ""; $("notice").textContent = "Loading…";
  const timeout = setTimeout(() => activeController.abort(), 4000);
  try {
    let status, tasks;
    if ($("mode").value === "mock") ({status, tasks} = DashboardData.mock);
    else {
      const base = new URL($("api-url").value);
      if (!["http:", "https:"].includes(base.protocol) || base.username || base.password || base.search || base.hash) throw new Error("Enter an HTTP(S) API base URL");
      const request = async path => {
        const response = await fetch(base.href.replace(/\/$/, "") + path, {signal: activeController.signal, cache: "no-store"});
        if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
        return response.json();
      };
      [status, tasks] = await Promise.all([request("/status"), request("/tasks")]);
    }
    if (current !== generation) return;
    render(DashboardData.normalize(status, tasks));
  } catch (error) {
    if (current !== generation) return;
    clearData(); $("mode-badge").textContent = $("mode").value === "mock" ? "Synthetic mock data" : "HTTP API · unavailable";
    $("notice").className = "error";
    $("notice").textContent = `Could not refresh: ${error.name === "AbortError" ? "request timed out" : error.message}`;
  } finally {
    clearTimeout(timeout);
    if (current === generation && Number($("interval").value)) timer = setTimeout(refresh, Number($("interval").value));
  }
}
$("controls").addEventListener("submit", event => {event.preventDefault(); refresh();});
for (const id of ["mode", "interval"]) $(id).addEventListener("change", () => {clearData(); refresh();});
window.addEventListener("pagehide", () => {clearTimeout(timer); controller?.abort();});
refresh();
