/** Reports asset identity drift; never edits the reviewed baseline. */
import {createHash} from 'node:crypto';
import {mkdir, readFile, writeFile} from 'node:fs/promises';
import {UIM_MODULE_SCRIPTS, changedUimAssets} from '../../../src/uim/assets.ts';
const dir = new URL('../', import.meta.url);
const baselinePath = new URL('./baseline.json', import.meta.url);
const urls = UIM_MODULE_SCRIPTS.pinned;
const baseline = JSON.parse(await readFile(baselinePath, 'utf8'));
const assets = [];
await mkdir(new URL('.cache/', dir), {recursive:true});
for (const url of urls) {
  const response = await fetch(url, {signal: AbortSignal.timeout(30000), headers:{'Cache-Control':'no-cache'}});
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  const body = Buffer.from(await response.arrayBuffer());
  const sha256 = createHash('sha256').update(body).digest('hex');
  await writeFile(new URL(`.cache/${sha256}.js`,dir),body);
  assets.push({url, finalUrl:response.url, sha256, bytes:body.length, etag:response.headers.get('etag'), lastModified:response.headers.get('last-modified')});
}
const changed = changedUimAssets(assets, baseline.assets);
const candidate = {schemaVersion:1, observedAt:new Date().toISOString(), assets, changed, baselineReviewed:baseline.reviewed};
await mkdir(new URL('results/',dir),{recursive:true});
await writeFile(new URL('results/upstream-candidate.json',dir),JSON.stringify(candidate,null,2)+'\n');
console.log(JSON.stringify({status: !baseline.reviewed ? 'BASELINE_REVIEW_REQUIRED' : changed.length ? 'ASSETS_CHANGED' : 'UNCHANGED', changed, report:'results/upstream-candidate.json'},null,2));
// A changed or unreviewed bundle needs review, not an automatic baseline update.
process.exitCode = !baseline.reviewed || changed.length ? 2 : 0;
