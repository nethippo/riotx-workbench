// Run on the isolated 8091 preview, never on the operator's 8088 profiles.
async(page)=>{
 const base=new URL(page.url()).origin,checks=[];
 const assert=(v,m)=>{if(!v)throw Error(m)};
 const api=async(path,body,method='POST')=>{const r=await page.request.fetch(base+'/api'+path,{method,data:body});assert(r.ok(),'Fixture API '+path+' returned '+r.status());return r.json()};
 for(const lang of ['en','ko']){
  await page.setViewportSize({width:1280,height:800});
  if(await page.getByRole('dialog').count())await page.keyboard.press('Escape');
  await page.locator('.global-settings-trigger').click();
  await page.getByRole('dialog').getByRole('combobox',{name:/^(Language|언어)$/}).selectOption(lang);
  await page.keyboard.press('Escape');
  await page.locator('.top-actions button').filter({hasText:/Connections|연결 관리/}).click();
  const d=page.getByRole('dialog');
  await d.getByRole('button',{name:/Add connection|연결 추가/}).click();
  await d.getByLabel(/^(Name|이름)$/).fill('Connection dialog regression');
  await d.getByLabel('Redis URL',{exact:true}).fill('http://invalid.example:6379');
  await d.locator('input[type=password]').fill('local-fixture-secret');
  await d.getByRole('button',{name:/Save connection|연결 저장/}).click();
  const alert=d.getByRole('alert');await alert.waitFor();
  assert(await page.locator('.message[role=alert]').count()===1,'A hidden duplicate page error remains');
  assert(!(await alert.innerText()).includes('local-fixture-secret'),'Validation response echoed credentials');
  assert(await d.locator('input[type=password]').inputValue()==='local-fixture-secret','Password draft lost');
  assert(await d.getByLabel('Redis URL',{exact:true}).inputValue()==='http://invalid.example:6379','URL draft lost');
  assert(await alert.evaluate(e=>e===document.activeElement),'Error was not focused');
  for(const [width,height]of [[1280,800],[640,480],[390,360]]){
   await page.setViewportSize({width,height});await page.waitForTimeout(100);
   const g=await d.evaluate(e=>{const a=e.querySelector('[role=alert]'),b=e.querySelector('.modal-body'),h=e.querySelector('header');return {dialog:e.getBoundingClientRect().toJSON(),alert:a.getBoundingClientRect().toJSON(),header:h.getBoundingClientRect().toJSON(),bodyHeight:b.clientHeight,pageWidth:document.documentElement.scrollWidth}});
   assert(Math.abs(g.dialog.width-width/2)<1&&Math.abs(g.dialog.height-height/2)<1,'Dialog ratio changed');
   assert(g.alert.top>=g.header.bottom&&g.alert.bottom<=g.dialog.bottom&&g.alert.height>0,'Error hidden');
   assert(g.bodyHeight>0&&g.pageWidth<=width+1,'Form became inaccessible');
  }
  await page.setViewportSize({width:1280,height:800});
  await d.getByLabel('Redis URL',{exact:true}).fill('redis://status-source:6379/0');
  assert(await d.getByRole('alert').count()===0,'Stale error after editing');
  const reject=async route=>{if(route.request().method()==='POST')await route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({detail:'Connection refused (isolated test)'})});else await route.continue()};
  await page.route('**/api/profiles',reject);
  try{
   await d.getByRole('button',{name:/Save connection|연결 저장/}).click();await alert.waitFor();
   assert((await alert.innerText()).includes('Connection refused'),'HTTP save error not in dialog');
   await d.locator('.modal-body').evaluate(e=>e.scrollTop=e.scrollHeight);
   assert(await alert.isVisible(),'Error scrolled out with form');
  }finally{await page.unroute('**/api/profiles',reject)}
  await d.locator('.profile-entry > button').first().click();
  assert(await d.getByRole('alert').count()===0,'Stale error after changing profiles');
  await page.keyboard.press('Escape');
  assert(await page.getByRole('alert').count()===0,'Error leaked onto main canvas after close');
  checks.push({language:lang,validation:true,httpError:true,credentialsHidden:true,draftsPreserved:true,viewports:3});
 }
 // A real completed generated CDC run previously froze this otherwise ordinary profile.
 const s=await api('/state',undefined,'GET'),target=s.profiles.find(p=>p.url==='redis://status-target:6379/0');
 const job=await api('/jobs',{name:'CDC profile update regression',workspace:'Connection dialog regression',kind:'databricks-import',target_id:target.id,connector:{generated:true,tables:['test.demo.records'],keys:{'test.demo.records':['id']},columns:['id','status','amount'],count:1}});
 const started=await api('/jobs/'+job.id+'/runs',{});let run;
 for(let i=0;i<150;i++){run=(await api('/state',undefined,'GET')).runs.find(r=>r.id===started.id);if(!['QUEUED','STARTING','RUNNING','CANCELLING'].includes(run.status))break;await page.waitForTimeout(200)}
 assert(run.status==='SUCCEEDED','Generated CDC fixture failed');
 const originalSnapshot=JSON.stringify(run.snapshot);
 try{
  const updated=await api('/profiles/'+target.id,{...target,url:'redis://status-target:6379/1'},'PUT');
  assert(updated.url.endsWith('/1'),'Past CDC history still locks profile');
  const current=(await api('/state',undefined,'GET')).runs.find(r=>r.id===run.id);
  assert(JSON.stringify(current.snapshot)===originalSnapshot,'Past run snapshot changed');
 }finally{await api('/profiles/'+target.id,target,'PUT')}
 return {ok:true,checks,cdcHistoryAllowsProfileEdit:true,historyPreserved:true};
}
