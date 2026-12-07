// Run against a disposable Workbench with at least one job. Only changes browser preferences.
async (page) => {
  const assert = (value, message) => { if (!value) throw Error(message); };
  const rail = page.locator('.drawer-rail button'), panel = page.locator('#workbench-inspector');
  const placement = panel.locator('.panel-placement select'), canvas = page.locator('.canvas');
  await page.setViewportSize({width: 1520, height: 1000});
  await page.evaluate(() => {
    localStorage.setItem('riotx-inspector', JSON.stringify({open: true, tab: 'settings'}));
    localStorage.removeItem('riotx-inspector-position');
  });
  await page.reload();
  await page.locator('.job').first().waitFor();
  assert(await rail.count() === 2, 'The inspector should offer Monitor and Logs');
  assert(await rail.first().getAttribute('aria-expanded') === 'true', 'Old preferences should open Monitor');
  await page.evaluate(() => scrollTo(0, 0));
  // Wide layouts only give up canvas width when the inspector is actually docked.
  for (const width of [1920, 2560, 3840]) {
    await page.setViewportSize({width,height:1080});
    for (const mode of ['docked','floating','closed']){
      if(mode==='floating') await placement.selectOption('bottom-left');
      if(mode==='closed') await panel.locator('.drawer-heading > button').click();
      await page.waitForFunction(mode => {
        const rect = selector => document.querySelector(selector).getBoundingClientRect();
        const bar = rect('.status-toolbar'), rail = rect('.drawer-rail');
        const canvas = rect('.canvas'), plot = rect('.canvas .breadcrumb');
        const gutter = document.documentElement.clientWidth - bar.right;
        if(rail.right > bar.right || rail.top < bar.top || rail.bottom > bar.bottom) return false;
        const expected = mode==='docked' ? rect('.drawer-panel').left - gutter : bar.right;
        return gutter <= 24 && rect('.drawer-panel').right <= document.documentElement.clientWidth + 1 &&
          Math.abs(plot.right - expected) < 1 &&
          (mode==='docked' || Math.abs(canvas.right - document.documentElement.clientWidth) < 1) &&
          document.documentElement.scrollWidth === document.documentElement.clientWidth;
      },mode,{timeout:3000});
    }
    await rail.first().click();
    await placement.selectOption('dock');
  }
  await page.setViewportSize({width:1520,height:1000});
  await page.waitForFunction(() => Math.abs(document.querySelector('.canvas').getBoundingClientRect().right -
    document.querySelector('.drawer-panel').getBoundingClientRect().left) < 1);
  const dockWidth = (await canvas.boundingBox()).width;
  const grip = await panel.locator('.panel-grip').boundingBox();
  const dock = await panel.boundingBox();
  await page.mouse.move(grip.x + 12, grip.y + 15);
  await page.mouse.down(); await page.mouse.move(dock.x - 260, dock.y + 130, {steps: 12}); await page.mouse.up();
  const moved = await panel.boundingBox();
  assert(moved.x < dock.x - 150 && moved.y > dock.y + 60, 'Drag should move the panel on both axes');
  await page.waitForFunction(w => document.querySelector('.canvas').clientWidth > w + 200, dockWidth);
  await page.reload(); await panel.waitFor();
  await page.waitForFunction(() => document.querySelectorAll('.workspace .job').length > 0);
  assert(await placement.inputValue() === 'custom', 'Reload lost the manual position');
  await page.keyboard.press('Escape');
  assert(await rail.first().evaluate(el => el === document.activeElement), 'Collapse lost focus');
  await rail.last().click();
  assert(await placement.inputValue() === 'custom', 'Changing tools lost the position');
  await placement.focus(); await page.keyboard.press('Home');
  assert(await placement.inputValue() === 'dock', 'Keyboard docking failed');
  for (const [width,height] of [[1600,1000],[1280,720],[1024,600],[800,600],[640,480],[390,360],[320,480]]) {
    await page.setViewportSize({width,height});
    await page.evaluate(() => scrollTo(0, 0));
    for (const corner of ['top-left','bottom-right']){
      await placement.selectOption(corner);
      await page.waitForFunction(() => {
        const rect = document.querySelector('.drawer-panel').getBoundingClientRect();
        return rect.x >= 0 && rect.right <= innerWidth + 1 && rect.top >= 0 && rect.bottom <= innerHeight + 1;
      });
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'Floating panel caused overflow');
    }
  }
  // Both keyboard and single-tap presets are available alongside freehand dragging.
  await placement.selectOption('top-left');
  await placement.focus(); await page.keyboard.press('End');
  assert(await placement.inputValue() === 'bottom-right', 'Keyboard corner selection failed');
  await placement.selectOption('dock');
  await page.setViewportSize({width: 1280,height:720});
  await panel.locator('.drawer-heading > button').click();
  await panel.waitFor({state:'hidden'});
  await page.locator('.global-settings-trigger').click();
  const dialog = page.getByRole('dialog');
  await dialog.locator('.job-settings-trigger').click();
  await dialog.getByRole('heading',{name:'Keyspace notifications'}).waitFor();
  await dialog.locator('.settings-back').click();
  assert(await dialog.locator('.job-settings-trigger').evaluate(el => el===document.activeElement), 'Settings did not return focus');
  await page.keyboard.press('Escape');
  await page.locator('.top-actions button').last().click();
  await dialog.getByText(/^redis-py · Python Redis /i).waitFor();
  assert(await panel.isHidden(), 'Opening About should not open the inspector');
  await page.keyboard.press('Escape');
  console.log('PASS drag, dock, keyboard, preferences, viewport bounds, settings and About');
}
