import {test, expect, type Page} from '@playwright/test';
import {createHash} from 'node:crypto';

// Same harness contract as connector.pw.ts: only the harness origin and the
// Google/font CDNs may be requested; every proxied call lands in proxy-log.
async function open(page: Page, scenario: string) {
  const blocked: string[] = [], errors: string[] = [], assets: unknown[] = [];
  const pending: Promise<void>[] = [];
  page.on('pageerror', error => errors.push(String(error)));
  page.on('response', response => {
    if (response.url().startsWith('https://www.gstatic.com/agent-assist-ui-modules/') && response.ok()) {
      pending.push(response.body().then(body => {assets.push({url:response.url(),sha256:createHash('sha256').update(body).digest('hex')});}));
    }
  });
  await page.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin === 'http://127.0.0.1:5197' || ['www.gstatic.com','fonts.googleapis.com','fonts.gstatic.com'].includes(url.hostname)) await route.continue();
    else {blocked.push(url.href); await route.abort();}
  });
  await page.goto(`/?scenario=${scenario}`);
  await expect(page.getByRole('status')).toContainText('Ready:', {timeout:30000});
  return async () => {
    await Promise.all(pending);
    const log = await page.request.get('/replay-api/proxy-log').then(r => r.json());
    await test.info().attach('loaded-assets.json',{body:JSON.stringify(assets,null,2),contentType:'application/json'});
    await test.info().attach('proxy-log.json',{body:JSON.stringify(log,null,2),contentType:'application/json'});
    expect(assets.length).toBeGreaterThanOrEqual(2);
    expect(log.filter((entry: {status:number}) => entry.status === 403)).toEqual([]);
    expect(blocked).toEqual([]); expect(errors).toEqual([]);
    return log;
  };
}

// The one browser-level seam that stays ours: theme.ts drives the module's
// private Settings DOM until .companion-agent-container carries the matching
// class. If a CDN update renames those controls this test, not a demo, fails.
test('host theme switch repaints the module dark and back', async ({page}) => {
  const verify = await open(page, 'connector-approval');
  try {
    await page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();
    await page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();
    await page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();

    const container = page.locator('.companion-agent-container');
    await expect(container).toBeVisible({timeout: 15000});
    await expect(container).not.toHaveClass(/dark-theme/);

    await page.selectOption('#theme', 'dark');
    await expect(container).toHaveClass(/dark-theme/, {timeout: 15000});
    // Sync finished: the syncing marker is gone and no failure was reported.
    await expect(page.locator('#widget[data-uim-theme-syncing]')).toHaveCount(0);
    await expect(page.getByRole('status')).not.toContainText('could not be synchronized');
    await page.screenshot({path: 'results/theme-dark.png'});

    await page.selectOption('#theme', 'light');
    await expect(container).not.toHaveClass(/dark-theme/, {timeout: 15000});
    await verify();
  } finally {
    console.log('PROXY LOG:', JSON.stringify(await page.request.get('/replay-api/proxy-log').then(r => r.json()).catch(() => [])));
  }
});
