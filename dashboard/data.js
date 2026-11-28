/* Read-only adapters for service/app.py; missing evidence stays unknown. */
(function (root) {
  "use strict";
  const statuses = ["NEW", "RUNNING", "DONE", "FAILED"];
  const object = value => value !== null && typeof value === "object" && !Array.isArray(value);
  const count = value => Number.isSafeInteger(value) && value >= 0 ? value : null;
  function duplicateRows(outbox) {
    if (!Array.isArray(outbox?.items)) return null;
    const seen = new Set();
    let duplicates = 0;
    for (const row of outbox.items) {
      const key = row?.idempotencyKey ?? row?.key;
      if (typeof key !== 'string' || !key) return null;
      if (seen.has(key)) duplicates++;
      seen.add(key);
    }
    return duplicates;
  }
  function taskIds(value) {
    if (typeof value === "string") value = value.split(/[\s,]+/).filter(Boolean);
    if (!Array.isArray(value) || value.some(id => typeof id !== "string" || !/^[A-Za-z0-9_-]+$/.test(id))) {
      throw new Error("Task IDs must contain only letters, digits, underscores or hyphens");
    }
    const ids = [...new Set(value)];
    if (ids.length > 100) throw new Error("Monitor at most 100 task IDs at once");
    return ids;
  }
  function manifest(text) {
    if (text.length > 1048576) throw new Error("Manifest exceeds 1 MiB");
    let value;
    try { value = JSON.parse(text); }
    catch {
      const events = text.trim().split(/\r?\n/).filter(Boolean).map(line => JSON.parse(line));
      const runs = events.filter(e => (e.eventType ?? e.event) === "run_started");
      if (runs.length !== 1) throw new Error("Select one run's client-events.jsonl");
      value = {taskIds: runs[0].details?.taskIds};
    }
    if (object(value) && (value.eventType ?? value.event) === "run_started") value = {taskIds: value.details?.taskIds};
    if (object(value) && Array.isArray(value.taskIds)) return taskIds(value.taskIds);
    // Runner tasks.json contains observed records, not necessarily all accepted IDs.
    if (object(value) && Object.keys(value).every(id => object(value[id]) && value[id].taskId === id)) {
      return taskIds(Object.keys(value));
    }
    throw new Error("Expected {taskIds:[...]} manifest, runner tasks.json or client-events.jsonl");
  }
  function normalize(status, payload, {outbox = null, health = null, warnings = []} = {}) {
    if (!object(status)) throw new Error("/status must be an object");
    const tasks = Array.isArray(payload) ? payload : payload?.tasks;
    if (!Array.isArray(tasks)) throw new Error("Monitored tasks must be an array");
    warnings = [...warnings];
    const seen = new Set();
    const normalized = tasks.map(task => {
      if (!object(task) || typeof task.taskId !== "string" || !task.taskId || seen.has(task.taskId)) throw new Error("Missing or duplicate taskId");
      seen.add(task.taskId);
      if (!statuses.includes(task.status)) warnings.push(task.error || `Unknown status for ${task.taskId}`);
      return {taskId: task.taskId, status: statuses.includes(task.status) ? task.status : "Unknown",
        iteration: count(task.iteration),
        region: typeof task.ownerRegion === "string" && task.ownerRegion ? task.ownerRegion : null,
        outcome: task.actualOutcome === undefined || task.actualOutcome === null ? "Unavailable" :
          JSON.stringify(task.actualOutcome) + (task.outcomeEvidenceComplete === true ? "" : " (unverified)"),
        error: task.error, correctness: "Unknown (no expected-outcome checker)", recovery: "Unknown (no calculator evidence)"};
    });
    const counts = Object.fromEntries(statuses.map(key => [key, count(status.counts?.[key])]));
    counts.total = Object.values(counts).every(v => v !== null) ? Object.values(counts).reduce((a, b) => a + b, 0) : null;
    return {tasks: normalized, counts, warnings, health,
      region: typeof status.region === "string" && status.region ? status.region :
        typeof health?.region === "string" ? health.region : null,
      simulation: status.simulation === true || payload?.simulation === true,
      outboxCount: count(outbox?.count), outboxDuplicates: duplicateRows(outbox), outboxItems: outbox?.items ?? []};
  }
  async function load(request, ids) {
    const warnings = [];
    async function get(path, validate, allowUnhealthy = false) {
      try {
        const {status, body} = await request(path);
        if (status !== 200 && !(allowUnhealthy && status === 503)) throw new Error(`HTTP ${status}`);
        if (!object(body) || !validate(body)) throw new Error("invalid response schema");
        if (status === 503) warnings.push(`${path}: HTTP 503 (service degraded)`);
        return body;
      } catch (error) {
        warnings.push(`${path}: ${error.name === "AbortError" ? "request timed out" : error.message}`);
        return null;
      }
    }
    const [status, outbox, health, ...tasks] = await Promise.all([
      get("/status", b => object(b.counts) && statuses.every(k => count(b.counts[k]) !== null)),
      get("/outbox", b => count(b.count) !== null && Array.isArray(b.items) && b.count === b.items.length && b.items.every(object)),
      get("/region-health", b => typeof b.ok === "boolean" && typeof b.worker?.running === "boolean" && typeof b.recovery?.running === "boolean", true),
      ...ids.map(id => get("/tasks/" + encodeURIComponent(id), b => b.taskId === id && typeof b.status === "string"))
    ]);
    return normalize(status || {}, tasks.map((t, i) => t || {taskId: ids[i], error: `${ids[i]}: unavailable (see endpoint error)`}),
      {outbox, health, warnings});
  }
  const mock = {status: {region: "us-east-1", simulation: true, counts: {NEW: 1, RUNNING: 1, DONE: 1, FAILED: 1}}, tasks: {simulation: true, tasks: [
    {taskId: "demo-refund-01", status: "DONE", iteration: 4, ownerRegion: "us-east-1", actualOutcome: {finalAction: "refunded"}, outcomeEvidenceComplete: true},
    {taskId: "demo-dispute-02", status: "RUNNING", iteration: 2, ownerRegion: "us-east-1"},
    {taskId: "demo-payment-03", status: "NEW", iteration: 0},
    {taskId: "demo-policy-04", status: "FAILED", iteration: 1, ownerRegion: "us-east-1"}
  ]}};
  function metricSummary(metric) {
    if (!object(metric)) return 'Unknown';
    let text = `${JSON.stringify(metric.value ?? null)} (${metric.status ?? 'unknown'})`;
    for (const key of ['lower_bounds', 'upper_bounds']) {
      if (object(metric[key]) && Object.values(metric[key]).some(v => object(v) && Object.keys(v).length)) {
        text += `; ${key.replace('_', ' ')}: ${JSON.stringify(metric[key])}`;
      }
    }
    return text;
  }
  function batchSummary(text) {
    if (typeof text !== 'string' || text.length > 1048576) throw new Error('Summary exceeds 1 MiB');
    const value = JSON.parse(text);
    const states = ['valid','invalid','incomplete','missing','unsupported','running','credited'];
    if (!object(value) || typeof value.simulation !== 'boolean' || !Array.isArray(value.rows) || value.rows.length > 1000) throw new Error('Expected batch-summary.json');
    if (value.notApplicable !== undefined && (!Array.isArray(value.notApplicable) || value.notApplicable.some(r => !object(r) || r.setup !== 'A' || r.scenario !== 'S2' || typeof r.reason !== 'string'))) throw new Error('Invalid not-applicable cells');
    for (const row of value.rows) {
      if (!object(row) || !['A','B','C'].includes(row.setup) || !['S0','S1','S2','S3'].includes(row.scenario) || !states.includes(row.status) || !object(row.metrics)) throw new Error('Invalid batch row');
    }
    return value;
  }
  const api = {duplicateRows, normalize, mock, taskIds, manifest, load, batchSummary, metricSummary};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.DashboardData = api;
})(globalThis);
