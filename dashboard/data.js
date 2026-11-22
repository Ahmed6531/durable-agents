/* The HTTP response assumptions are documented in docs/day2.md. */
(function (root) {
  "use strict";
  const statuses = ["NEW", "RUNNING", "DONE", "FAILED"];
  function normalize(status, payload) {
    if (!status || typeof status !== "object" || Array.isArray(status)) throw new Error("/status must be an object");
    const tasks = Array.isArray(payload) ? payload : payload?.tasks;
    if (!Array.isArray(tasks)) throw new Error("/tasks must contain a tasks array");
    const seen = new Set();
    const warnings = [];
    const normalized = tasks.map(task => {
      if (!task || typeof task.taskId !== "string" || !task.taskId || seen.has(task.taskId)) throw new Error("Missing or duplicate taskId");
      seen.add(task.taskId);
      if (!statuses.includes(task.status)) warnings.push(`Unknown status for ${task.taskId}`);
      return {taskId: task.taskId, status: statuses.includes(task.status) ? task.status : "Unknown",
        iteration: Number.isInteger(task.iteration) && task.iteration >= 0 ? task.iteration : null,
        region: typeof task.ownerRegion === "string" && task.ownerRegion ? task.ownerRegion : null};
    });
    const counts = {total: normalized.length};
    for (const key of statuses) {
      const supplied = status.counts?.[key];
      counts[key] = Number.isInteger(supplied) && supplied >= 0 ? supplied :
        normalized.every(t => statuses.includes(t.status)) ? normalized.filter(t => t.status === key).length : null;
    }
    return {tasks: normalized, counts, warnings,
      region: typeof status.region === "string" && status.region ? status.region : null,
      simulation: status.simulation === true || payload?.simulation === true,
      outboxCount: Number.isInteger(status.outboxCount) && status.outboxCount >= 0 ? status.outboxCount : null};
  }
  const mock = {status: {region: "us-east-1", simulation: true}, tasks: {simulation: true, tasks: [
    {taskId: "demo-refund-01", status: "DONE", iteration: 4, ownerRegion: "us-east-1"},
    {taskId: "demo-dispute-02", status: "RUNNING", iteration: 2, ownerRegion: "us-east-1"},
    {taskId: "demo-payment-03", status: "NEW", iteration: 0},
    {taskId: "demo-policy-04", status: "FAILED", iteration: 1, ownerRegion: "us-east-1"}
  ]}};
  const api = {normalize, mock};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.DashboardData = api;
})(globalThis);
