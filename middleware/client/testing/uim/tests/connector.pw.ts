import {test, expect, type Page} from '@playwright/test';
import {createHash} from 'node:crypto';

const STANDBY_TAIL = 'conversations/standby';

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

const replayLog = (page: Page) => page.evaluate(
  () => (window as unknown as {replayLog: string[]}).replayLog,
);
const proxyLog = (page: Page) =>
  page.request.get('/replay-api/proxy-log').then(r => r.json());
const inert = (page: Page) =>
  page.locator('#widget').evaluate(node => node.hasAttribute('inert'));
const lastInit = async (page: Page) =>
  (await replayLog(page)).filter(e => e.startsWith('conversation-initialized')).at(-1);
const lastSelected = async (page: Page) =>
  (await replayLog(page)).filter(e => e.startsWith('active-conversation-selected')).at(-1);

test('standby idle, bind swaps to guidance, unbind returns to standby', async ({page}) => {
  const consoleLog: string[] = [];
  page.on('console', message => consoleLog.push(`${message.type()}: ${message.text()}`));
  const verify = await open(page, 'connector-guidance');
  try {
    // Standby: mounted with no bound conversation, the module subscribes the
    // standby room, receives the synthetic CONVERSATION_STARTED, and paints
    // its chrome — display-only via inert.
    await expect(page.locator('agent-assist-companion-agent')).toBeVisible();
    await expect(page.getByText('No suggestions yet', {exact: false})).toBeVisible({timeout: 15000});
    expect(await inert(page)).toBe(true);
    await page.screenshot({path: 'results/connector-idle-standby.png'});
    let log = await proxyLog(page);
    const standbyReads = log.filter((e: {method:string;path:string;status:number}) =>
      e.method === 'GET' && e.path.includes(STANDBY_TAIL) && e.status === 200);
    expect(standbyReads.length).toBeGreaterThanOrEqual(2); // conversation + participants
    expect(log.filter((e: {path?:string}) => e.path?.includes('harness-call'))).toEqual([]);
    expect(await lastInit(page)).toContain('conversations/standby');

    // The real conversation's lifecycle push lands while the module sits on
    // standby — it must not disturb the standby chrome.
    await page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();
    await page.waitForTimeout(1000);
    expect(await lastInit(page)).toContain('conversations/standby');

    // Bind: join the real conversation → replayed lifecycle → init chain →
    // active-conversation-selected → the panel becomes interactive.
    await page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();
    await expect.poll(async () => (await lastInit(page)) ?? '', {timeout: 15000})
      .toContain('conversations/harness-call');
    await expect.poll(() => inert(page)).toBe(false);
    await page.screenshot({path: 'results/connector-bound.png'});

    await page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();
    await expect(page.getByText('pull up their record', {exact: false})).toBeVisible({timeout: 15000});
    await page.screenshot({path: 'results/connector-guidance.png'});

    // Unbind: the persistent element switches back to standby via
    // active-conversation-selected (no re-init — standby stays initialized) —
    // chrome returns, inert is back, and the bound conversation's guidance is
    // gone.
    await page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();
    await expect(page.getByText('No suggestions yet', {exact: false})).toBeVisible({timeout: 15000});
    await expect(page.getByText('pull up their record', {exact: false})).toHaveCount(0);
    await expect.poll(() => inert(page)).toBe(true);
    expect(await lastSelected(page)).toContain('conversations/standby');
    await page.screenshot({path: 'results/connector-unbound-standby.png'});

    log = await verify();
    const paths = log.map((entry: {method:string;path:string}) => `${entry.method} ${entry.path}`);
    expect(paths.some((p: string) => p.startsWith('GET ') && p.includes('conversationProfiles/'))).toBe(true);
    expect(paths.some((p: string) => p.startsWith('PATCH ') && p.includes('/participants/'))).toBe(true);
    expect(paths.some((p: string) => p.includes('join-conversation') && p.includes('standby'))).toBe(true);
  } finally {
    const log = await proxyLog(page).catch(() => []);
    console.log('PROXY LOG:', JSON.stringify(log));
    console.log('CONSOLE:', JSON.stringify(consoleLog.slice(0, 60), null, 1));
  }
});
