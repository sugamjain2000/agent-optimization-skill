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

const proxyLog = (page: Page) =>
  page.request.get('/replay-api/proxy-log').then(r => r.json());
const next = (page: Page) =>
  page.getByRole('button', {name: 'Next checkpoint', exact: true}).click();
const emit = (page: Page, data: unknown) =>
  page.request.post('/replay-api/emit', {data: {data_type: 'human-agent-assistant-event', data: JSON.stringify(data)}});

test('reviewed tool action: module renders the gate and the decision reaches the proxy', async ({page}) => {
  const verify = await open(page, 'connector-approval');
  try {
    // lifecycle pre-bind, then bind — module is interactive on the real room.
    await next(page);
    await next(page);
    await next(page);

    // The pending tool execution renders the module's approval surface.
    const run = page.getByRole('button', {name: 'Run', exact: true});
    await expect(run).toBeVisible({timeout: 15000});
    await expect(page.getByText('Request a replacement card', {exact: false})).toBeVisible();
    await page.screenshot({path: 'results/approval-pending.png'});
    await page.getByRole('button', {name: 'Request a replacement card', exact: true}).click();
    await page.getByRole('button', {name: 'Edit parameter', exact: true}).nth(1).click();
    await page.getByRole('textbox', {name: 'Edit parameter value', exact: true}).fill('8456');
    await page.getByRole('button', {name: 'Save parameter', exact: true}).click();
    // After save, only the hovered row's controls remain visible.
    await page.getByRole('button', {name: 'Edit parameter', exact: true}).first().click();
    await expect(page.getByRole('textbox', {name: 'Edit parameter value', exact: true})).toHaveValue('8456');
    await page.getByRole('textbox', {name: 'Edit parameter value', exact: true}).fill('1111');
    await page.getByRole('button', {name: 'Cancel editing', exact: true}).click();

    const before = (await proxyLog(page)).length;
    await run.click();

    // The decision contract: the connector POSTs :analyzeContent on the agent
    // participant with suggestionInput {action: CONFIRM, answerRecord, and the
    // reviewed parameters} — not a kit callback.
    let decisionBody: {suggestionInput?: {action?: string; answerRecord?: string; parameters?: Record<string,unknown>}} = {};
    await expect.poll(async () => {
      const entry = (await proxyLog(page)).slice(before).find(
        (e: {method:string;path:string;status:number;body?:string}) =>
          e.method === 'POST' && e.path.includes(':analyzeContent') &&
          (e.body ?? '').includes('suggestionInput'));
      if (entry) decisionBody = JSON.parse(entry.body);
      return Boolean(entry);
    }, {timeout: 10000}).toBe(true);
    expect(decisionBody.suggestionInput?.action).toBe('CONFIRM');
    expect(decisionBody.suggestionInput?.answerRecord).toContain('tool-exec-1');
    // The native JSON parameter editor parses a numeric edit as a number.
    expect(decisionBody.suggestionInput?.parameters?.card_last4).toBe(8456);

    // CES then pushes the completed execution; the card shows its receipt.
    const conv = 'projects/cymbal-harness/locations/us-central1/conversations/harness-call';
    const completed = {
      conversation: conv,
      participant: `${conv}/participants/customer`,
      suggestionResults: [{
        generateCompanionSuggestionsResponse: {
          answerRecord: `${conv}/answerRecords/harness-rec-2`,
          companionSuggestion: {
            guidances: [{
              suggestedAction: 'Confirm the mailing address, then order the replacement.',
              toolCalls: [{
                toolCallInfo: {
                  toolCall: {
                    action: 'order_new_card',
                    state: 'TRIGGERED',
                    toolDisplayName: 'Request a replacement card',
                    answerRecord: `${conv}/answerRecords/tool-exec-1`,
                  },
                  toolCallResult: {
                    action: 'order_new_card',
                    answerRecord: `${conv}/answerRecords/tool-exec-1`,
                    content: 'Replacement card ordered for overnight delivery.',
                  },
                },
              }],
            }],
          },
        },
      }],
    };
    await emit(page, completed);
    // Completed executions live in the module's Tool history, which reads
    // tool calls from the last guidance in the response.
    await page.getByRole('button', {name: 'Tool history', exact: true}).click();
    await expect(page.getByText('Request a replacement card', {exact: false}))
      .toBeVisible({timeout: 15000});
    await page.screenshot({path: 'results/approval-completed.png'});
    await verify();
  } finally {
    console.log('PROXY LOG:', JSON.stringify(await proxyLog(page).catch(() => [])));
  }
});

test('private answer keeps proactive guidance; later guidance keeps the answer', async ({page}) => {
  const verify = await open(page, 'connector-persistence');
  try {
    await next(page);
    await next(page);
    await next(page);
    // Proactive guidance is on screen.
    await expect(page.getByText('Verify the recent transactions', {exact: false})).toBeVisible({timeout: 15000});

    // A private question through the module's own composer — the fake's
    // :analyzeContent returns the reactiveResponse synchronously.
    const composer = page.getByRole('textbox', {name: 'Say something to your assistant', exact: true});
    await expect(composer).toBeVisible();
    await composer.fill('Why is the card restricted?');
    await composer.press('Enter');

    // The regression the bridge caused: the answer must render WITHOUT the
    // proactive guidance collapsing into history.
    await expect(page.getByText('does not by itself confirm fraud', {exact: false})).toBeVisible({timeout: 15000});
    await expect(page.getByText('Card status and restrictions', {exact: false})).toBeVisible();
    await expect(page.getByText('Verify the recent transactions', {exact: false})).toBeVisible();
    await page.screenshot({path: 'results/persistence-answer-plus-guidance.png'});

    // A later proactive push must not wipe the assistant thread either.
    await next(page);
    await expect(page.getByText('verification request next', {exact: false})).toBeVisible({timeout: 15000});
    await expect(page.getByText('does not by itself confirm fraud', {exact: false})).toBeVisible();
    await page.screenshot({path: 'results/persistence-second-guidance.png'});
    await verify();
  } finally {
    console.log('PROXY LOG:', JSON.stringify(await proxyLog(page).catch(() => [])));
  }
});

test('ready summary reaches the native panel once and reset clears it', async ({page}) => {
  const verify = await open(page, 'connector-persistence');
  await next(page);
  await next(page);
  await next(page);
  await expect(page.getByText('Verify the recent transactions', {exact: false})).toBeVisible({timeout: 15000});
  const request = async () => page.evaluate(() => {
    const host = (window as unknown as {uimHost: {update(value: unknown): void}}).uimHost;
    host.update({summaryRequest: {key: 'handoff-summary'}});
  });
  const before = (await proxyLog(page)).length;
  await request();
  await page.getByRole('button', {name: 'Summary', exact: true}).click();
  await expect(page.getByText('The replacement card request was reviewed.', {exact: true})).toBeVisible({timeout: 15000});
  await request();
  const summaries = (await proxyLog(page)).slice(before).filter(
    (entry: {path: string}) => entry.path.endsWith('/suggestions:suggestConversationSummary'));
  expect(summaries).toHaveLength(1);
  await page.screenshot({path: 'results/summary-ready.png'});
  await page.getByRole('button', {name: 'Reset conversation', exact: true}).click();
  await expect(page.getByText('The replacement card request was reviewed.', {exact: true})).toHaveCount(0);
  await verify();
});
