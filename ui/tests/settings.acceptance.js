// Execute with Playwright against the disposable demo on port 8090 only.
async (page) => {
  if(new URL(page.url()).port!=='8090')throw Error('Requires isolated demo on 8090');
  const checks=[],assert=(v,m)=>{if(!v)throw Error(m)},api=async(path,body)=>{
    const response=await page.request.fetch(new URL('/api'+path,page.url()).href,{method:body?'POST':'GET',data:body});
    assert(response.ok(),`${path}: ${response.status()}`);return response.json();
  };
  const state=await api('/state'),source=state.profiles.find(p=>p.url==='redis://source:6379/0'),target=state.profiles.find(p=>p.url==='redis://target:6379/0');
  assert(source&&target&&state.demo_enabled,'Requires dedicated source/target');
  const name='설정 복원 검증 '+Date.now(),workspace=name;
  const parent=await api('/jobs',{name,workspace,kind:'replicate',source_id:source.id,target_id:target.id,options:{mode:'SCAN','key-pattern':`wb:settings-ui:${Date.now()}:*`,compare:'NONE',struct:true}});
  const child=await api('/jobs',{name:name+' 비교',workspace,kind:'compare',parent_job_id:parent.id,source_id:source.id,target_id:target.id});
  const run=await api('/jobs/'+parent.id+'/runs',{});
  for(let i=0;i<60;i++){
    const current=(await api('/state')).runs.find(r=>r.id===run.id);
    if(!['QUEUED','STARTING','RUNNING','CANCELLING'].includes(current.status)){assert(current.status==='SUCCEEDED','Fixture run failed');break}
    await page.waitForTimeout(500);if(i===59)throw Error('Fixture run timeout');
  }
  const originalLogs=await api('/runs/'+run.id+'/logs');assert(originalLogs.length>0,'Fixture logs absent');
  await page.getByRole('button',{name:name+' 옵션',exact:true}).click();
  await page.getByRole('menuitem',{name:'삭제',exact:true}).click();
  await page.getByRole('dialog').getByRole('button',{name:'삭제',exact:true}).click();
  await page.getByText('항목을 삭제했습니다. 전체 설정의 ‘삭제한 항목’에서 복원할 수 있습니다.',{exact:true}).waitFor();
  const deleted=await api('/state');assert(!deleted.jobs.some(j=>[parent.id,child.id].includes(j.id)),'Cascade deletion failed');
  assert(await page.locator('.topbar .trash-link').count()===0,'Top bar still contains Deleted items');
  checks.push('Top bar removed; parent and child soft-deleted through UI');
  await page.locator('.global-settings-trigger').click();
  const draft=page.getByLabel('감사 기록 보존 · 일');await draft.fill('13');
  await page.locator('.deleted-items-trigger').click();
  assert(await page.getByRole('dialog').count()===1,'Nested modals');
  await page.getByRole('heading',{name:'삭제한 항목',exact:true}).waitFor();
  await page.getByRole('dialog').getByRole('button',{name:'복원',exact:true}).click();
  await page.getByText('삭제한 항목이 없습니다.',{exact:true}).waitFor();
  const restored=await api('/state');assert([parent.id,child.id].every(id=>restored.jobs.some(j=>j.id===id)),'Restore missing jobs');
  assert(restored.runs.some(r=>r.id===run.id),'Run history lost');
  assert(JSON.stringify(await api('/runs/'+run.id+'/logs'))===JSON.stringify(originalLogs),'Run logs changed');
  checks.push('Settings restores parent, child, run history and identical logs');
  await page.getByRole('button',{name:'전체 설정으로 돌아가기',exact:true}).click();
  assert(await draft.inputValue()==='13','Unsaved settings draft lost');
  await page.waitForFunction(()=>document.activeElement?.classList.contains('deleted-items-trigger'));
  checks.push('Back preserves unsaved settings and restores focus');
  await page.getByLabel('언어',{exact:true}).selectOption('en');
  await page.locator('.deleted-items-trigger').click();
  await page.getByRole('heading',{name:'Deleted items',exact:true}).waitFor();
  await page.getByRole('button',{name:'Back to Global settings',exact:true}).click();
  await page.getByLabel('Language',{exact:true}).selectOption('ko');
  checks.push('English and Korean settings navigation');
  for(const theme of ['system','dark']){
    await page.getByLabel('Theme',{exact:true}).selectOption(theme);
    await page.locator('.deleted-items-trigger').click();
    for(const [width,height]of [[1440,1000],[640,480],[320,480]]){
      await page.setViewportSize({width,height});
      const g=await page.getByRole('dialog').evaluate(e=>{const r=e.getBoundingClientRect(),b=e.querySelector('.modal-body');return {width:r.width,height:r.height,top:r.top,bottom:r.bottom,body:b.clientWidth,scroll:b.scrollWidth}});
      assert(Math.abs(g.width-width/2)<=1&&Math.abs(g.height-height/2)<=1&&g.top>0&&g.bottom<height,'Modal geometry');
      assert(g.scroll<=g.body+1,`Deleted items body overflows: ${width}`);
    }
    await page.getByRole('button',{name:'전체 설정으로 돌아가기',exact:true}).click();
  }
  await page.setViewportSize({width:1440,height:1000});await page.getByLabel('Theme',{exact:true}).selectOption('system');
  await page.getByRole('dialog').getByRole('button',{name:'닫기',exact:true}).first().click();
  await page.waitForFunction(()=>document.activeElement?.classList.contains('global-settings-trigger'));
  checks.push('50% modal in system/dark and low resolutions; close restores focus');
  await page.locator('.topbar').getByRole('button',{name:'소개',exact:true}).click();
  await page.getByText('redis-py · Python Redis 클라이언트',{exact:true}).waitFor();
  const about=await api('/about');assert(about.dependencies.redis==='6.4.0','Installed redis-py version');assert(about.runtime.version==='2.0.0','Runtime version');
  checks.push('About distinguishes redis-py 6.4.0 from Redis server and RIOTX 2.0.0');
  return {passed:checks.length,checks};
}
