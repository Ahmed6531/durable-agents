/* Optional real-browser review. Uses an existing Playwright/browser installation only. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),{spawn}=require('node:child_process');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const output=path.resolve(process.env.T55_BROWSER_OUTPUT||'results/t55-review');fs.mkdirSync(path.join(output,'screenshots'),{recursive:true});
const server=spawn(process.env.PYTHON||'python3',['dashboard/serve.py','--api','http://127.0.0.1:1','--port','0'],{stdio:['ignore','pipe','pipe']});
const ready=new Promise((resolve,reject)=>{server.once('error',reject);server.once('exit',code=>reject(Error('Preview exited '+code)));server.stdout.on('data',chunk=>{const m=String(chunk).match(/http:\/\/127\.0\.0\.1:\d+/);if(m)resolve(m[0]);});});
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 let browser;const errors=[],failures=[],requests=[],checks=[];
 try {
  const base=await ready;
  browser=await chromium.launch({headless:true,...(process.env.BROWSER_EXECUTABLE?{executablePath:process.env.BROWSER_EXECUTABLE}:{})});
  const context=await browser.newContext();
  let region='us-east-1',fault=false,slow=false;
  await context.route('**/*',async route=>{
   const url=new URL(route.request().url());if(url.origin!==base){errors.push('External request blocked: '+url.origin);return route.abort();}
   if(!url.pathname.startsWith('/api/'))return route.continue();
   requests.push(url.pathname);if(slow)await sleep(150);
   const payload=url.pathname==='/api/status'?{simulation:true,region,counts:{NEW:0,RUNNING:1,DONE:3,FAILED:0}}:url.pathname==='/api/region-health'?{region,setup:'C',ok:!fault,worker:{running:!fault},recovery:{running:true,lastScanOk:!fault,totalRecovered:4}}:url.pathname==='/api/outbox'?{count:2,items:[{key:'fixture-1#2#refund',taskId:'fixture-1',tool:'issue_refund',region},{key:'fixture-1#2#refund',taskId:'fixture-1',tool:'issue_refund',region}]}:{taskId:url.pathname.split('/').at(-1),status:'RUNNING',iteration:3,ownerRegion:region};
   await route.fulfill({status:fault&&url.pathname==='/api/region-health'?503:200,contentType:'application/json',body:JSON.stringify(payload)});
  });
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error'&&!m.text().includes('503'))errors.push(m.text());});page.on('response',r=>{if(r.status()>=400&&!r.url().includes('/api/'))failures.push({url:r.url(),status:r.status()});});
  for(const [width,height] of [[1440,900],[1280,720],[1920,1080]]) {
   await page.setViewportSize({width,height});await page.goto(base);await page.locator('#results-status').filter({hasText:'PRELIMINARY'}).waitFor();
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await page.screenshot({path:path.join(output,'screenshots',`mock-${width}x${height}.png`)});
   await page.locator('a[href="#architecture"]').click();await page.screenshot({path:path.join(output,'screenshots',`architecture-${width}x${height}.png`)});
   await page.locator('#mode').selectOption('replay');await page.locator('#mode-badge').filter({hasText:'offline'}).waitFor();
   assert.equal(await page.locator('#tasks tr').count(),5);
   const before=requests.length;
   await page.locator('#play').click();assert.equal(await page.locator('#play').textContent(),'Pause');await sleep(80);await page.locator('#play').click();assert.equal(await page.locator('#play').textContent(),'Play');
   await page.locator('#speed').selectOption('10');
   const max=await page.locator('#replay-position').getAttribute('max');await page.locator('#replay-position').fill(max);await page.locator('#replay-position').dispatchEvent('input');
   assert.equal(await page.locator('#tasks .state.DONE').count(),5);assert((await page.locator('#duplicate-detail').textContent()).includes('incomplete'));
   await page.locator('#tasks td details').first().locator('summary').click();assert((await page.locator('#tasks td pre').first().textContent()).includes('finalAction'));await page.locator('#tasks td details').first().locator('summary').click();
   await page.locator('#restart').click();assert.equal(await page.locator('#tasks .state.DONE').count(),0);
   await page.locator('#replay-position').fill(String(Number(max)-1));await page.locator('#replay-position').dispatchEvent('input');await page.locator('#play').click();
   // End and replay controls operate on recorded gaps; seek to the final event without inventing evidence.
   await page.locator('#replay-position').fill(max);await page.locator('#replay-position').dispatchEvent('input');await page.locator('#play').click();assert.equal(await page.locator('#play').textContent(),'Play');
   assert.equal(requests.length,before);
   await page.locator('a[href="#tasks-view"]').click();await page.screenshot({path:path.join(output,'screenshots',`replay-tasks-${width}x${height}.png`)});
   await page.locator('#scenario-filter').selectOption('S2');assert((await page.locator('#result-rows').textContent()).includes('Not applicable'));
   await page.locator('#scenario-filter').selectOption('S1');await page.locator('#metric-filter').selectOption('task_recovery_seconds');await page.locator('a[href="#results"]').click();await page.screenshot({path:path.join(output,'screenshots',`results-${width}x${height}.png`)});
   for(const metric of ['failover_time_seconds','work_lost','completion_percent','duplicate_executions','divergence_percent','cost_per_task_usd']){await page.locator('#metric-filter').selectOption(metric);assert(await page.locator('#result-rows tr').count()>0);}
   await page.locator('#charts > summary').click();const images=await page.locator('#charts img').evaluateAll(nodes=>nodes.every(n=>n.complete&&n.naturalWidth>0));assert(images);
   const popupPromise=page.waitForEvent('popup');await page.locator('#charts a').first().click();const popup=await popupPromise;await popup.waitForLoadState();assert(popup.url().includes('/charts/failover_time_seconds.png'));await popup.close();
   await page.locator('#charts').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(output,'screenshots',`charts-${width}x${height}.png`)});
   await page.locator('#mode').selectOption('mock');await page.locator('#task-ids').fill('fixture-1, fixture-2, fixture-3, fixture-4');await page.locator('#mode').selectOption('api');await page.locator('#region-a-state').filter({hasText:'RUNNING task owner'}).waitFor();
   assert.equal(await page.locator('#tasks tr').count(),4);assert.equal(await page.locator('#duplicate-detail').getAttribute('class'),'finding');
   if(width===1280){await page.locator('#duplicate-detail').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(output,'screenshots','synthetic-duplicate-warning-1280x720.png')});}
   region='us-west-2';slow=true;await page.locator('#refresh').click();await page.locator('#region-b-state').filter({hasText:'RUNNING task owner'}).waitFor();
   await page.locator('a[href="#architecture"]').click();await page.screenshot({path:path.join(output,'screenshots',`controlled-live-b-${width}x${height}.png`)});
   fault=true;await page.locator('#refresh').click();await page.locator('#service-health').filter({hasText:'Degraded'}).waitFor();assert(!(await page.locator('#service-health').textContent()).includes('STALE'));
   fault=false;slow=false;await page.locator('#refresh').click();await page.locator('#service-health').filter({hasText:'Healthy'}).waitFor();
   await page.locator('#mode').selectOption('replay');await page.locator('#mode-badge').filter({hasText:'offline'}).waitFor();const stopped=requests.length;await sleep(1100);assert.equal(requests.length,stopped);
   const overflows=await page.locator('.table-scroll').evaluateAll(ns=>ns.map(n=>({width:n.clientWidth,content:n.scrollWidth})));checks.push({width,height,overflows});
   region='us-east-1';
  }
  await page.locator('#mode').selectOption('mock');
  const probeText=fs.readFileSync('tests/fixtures/recovery-probe.csv','utf8');
  await page.locator('#probe-file').setInputFiles({name:'synthetic-test-probe.csv',mimeType:'text/csv',buffer:Buffer.from(probeText)});await page.locator('#probe-notice').filter({hasText:'operator-selected'}).waitFor();assert(await page.locator('#probe-strip li').count()>0);await page.locator('#probe-notice').scrollIntoViewIfNeeded();await page.screenshot({path:path.join(output,'screenshots','synthetic-probe-fixture-1920x1080.png')});
  await page.locator('#probe-source').selectOption({label:'Official controller probe'});assert((await page.locator('#probe-notice').textContent()).includes('Official controller probe'));
  const replacement=JSON.parse(fs.readFileSync('docs/t53-results/results.json','utf8'));replacement.status='final';replacement.counts.planned=31;replacement.limitations.push('SYNTHETIC SOFTWARE REPLACEMENT FIXTURE; not experimental acceptance');
  await page.locator('#results-file').setInputFiles({name:'synthetic-final-fixture.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(replacement))});await page.locator('#results-status').filter({hasText:'FINAL'}).waitFor();assert((await page.locator('#results-counts').textContent()).includes('planned: 31'));assert(await page.locator('#charts').isHidden());
  await page.locator('#probe-file').setInputFiles({name:'bad.csv',mimeType:'text/csv',buffer:Buffer.from('invalid')});await page.locator('#probe-notice').filter({hasText:'rejected'}).waitFor();assert.equal(await page.locator('#probe-strip li').count(),0);
  assert.deepEqual(errors,[]);assert.deepEqual(failures,[]);
  fs.writeFileSync(path.join(output,'browser-report.json'),JSON.stringify({browser:await browser.version(),checks,errors,missingAssets:failures,apiRequests:requests.length,externalRequests:0},null,2));console.log('Browser checks passed at 1440x900, 1280x720 and 1920x1080');
 }finally{await browser?.close();server.kill('SIGTERM');}
})().catch(e=>{console.error(e);process.exitCode=1;});
