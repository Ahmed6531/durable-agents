const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const data = require('../dashboard/data.js');

test('mock data, counts and optional fields', () => {
  const result = data.normalize(data.mock.status, data.mock.tasks);
  assert.deepEqual(result.counts, {total:4, NEW:1, RUNNING:1, DONE:1, FAILED:1});
  assert.equal(result.region, 'us-east-1');
  assert.equal(result.simulation, true);
  assert.equal(result.outboxCount, null);
  const empty = data.normalize({}, {tasks:[]});
  assert.equal(empty.counts.total, 0); assert.equal(empty.region, null);
});
test('invalid and incomplete data is explicit', () => {
  for (const tasks of [{}, {tasks:null}, {tasks:[{}]}, {tasks:[{taskId:'x'}, {taskId:'x'}]}]) {
    assert.throws(() => data.normalize({}, tasks));
  }
  assert.throws(() => data.normalize([], {tasks:[]}));
  const result = data.normalize({}, {tasks:[{taskId:'x', status:'strange'}]});
  assert.equal(result.tasks[0].status, 'Unknown');
  assert.equal(result.counts.DONE, null);
  assert.equal(result.tasks[0].iteration, null);
  assert.equal(result.warnings.length, 1);
});
test('untrusted task values stay literal text', () => {
  const value = '<img src=x onerror=alert(1)>';
  assert.equal(data.normalize({}, {tasks:[{taskId:value, status:'NEW'}]}).tasks[0].taskId, value);
  assert(!readFileSync('dashboard/app.js', 'utf8').includes('innerHTML'));
});

function browser(fetch) {
  class Element {
    constructor() {this.value=''; this.textContent=''; this.children=[]; this.listeners={};}
    replaceChildren() {this.children=[];}
    append(...children) {this.children.push(...children);}
    addEventListener(name, callback) {this.listeners[name]=callback;}
  }
  const nodes = new Map();
  const get = id => {if (!nodes.has(id)) nodes.set(id, new Element()); return nodes.get(id);};
  get('mode').value='api'; get('api-url').value='http://localhost:8000'; get('interval').value='1000';
  const scheduled = new Map(); let nextTimer=1;
  const context = vm.createContext({DashboardData:data, document:{getElementById:get, createElement:()=>new Element()},
    location:{search:''}, window:{addEventListener(){}}, URL, URLSearchParams, AbortController, Date,
    setTimeout:(fn, ms)=>{const id=nextTimer++; scheduled.set(id,{fn,ms}); return id;}, clearTimeout:id=>scheduled.delete(id), fetch});
  vm.runInContext(readFileSync('dashboard/app.js', 'utf8'), context);
  return {context,get,scheduled};
}
const settle = () => new Promise(resolve => setImmediate(resolve));
test('API rendering, periodic refresh, error clearing and mock mode separation', async () => {
  let fail=false, calls=0;
  const app = browser(async url => {
    calls++;
    if (fail) return {ok:false,status:500};
    return {ok:true,json:async()=>url.endsWith('/status') ? data.mock.status : data.mock.tasks};
  });
  await settle();
  assert.equal(app.get('tasks').children.length,4);
  assert.equal(app.get('mode-badge').textContent,'HTTP API · local simulation');
  assert.equal([...app.scheduled.values()].filter(t=>t.ms===1000).length,1);
  const periodic = [...app.scheduled.values()].find(t=>t.ms===1000);
  fail=true; await periodic.fn(); await settle();
  assert(app.get('notice').textContent.includes('HTTP 500'));
  assert.equal(app.get('tasks').children.length,0);
  const before=calls;
  app.get('mode').value='mock'; await app.get('mode').listeners.change(); await settle();
  assert.equal(app.get('tasks').children.length,4);
  assert.equal(app.get('mode-badge').textContent,'Synthetic mock data');
  assert.equal(calls,before);
});
test('malformed JSON and unreachable API have visible errors', async () => {
  for (const fetch of [async()=>{throw new Error('connection refused');},
    async()=>({ok:true,json:async()=>{throw new SyntaxError('bad JSON');}})]) {
    const app=browser(fetch); await settle();
    assert(app.get('notice').textContent.startsWith('Could not refresh:'));
    assert.equal(app.get('tasks').children.length,0);
  }
});

test('request timeout clears values and reports the timeout', async () => {
  const app=browser(async (url, options)=>new Promise((resolve, reject)=>{
    options.signal.addEventListener('abort',()=>{const error=new Error('aborted'); error.name='AbortError'; reject(error);});
  }));
  const timeout=[...app.scheduled.values()].find(t=>t.ms===4000);
  timeout.fn(); await settle();
  assert(app.get('notice').textContent.includes('request timed out'));
  assert.equal(app.get('tasks').children.length,0);
});
