// Mandate demo — reproducible browser suite.
//
//   cd web && npm install && npm run test:browser
//   npm run test:browser -- --shots ../screens     (also writes screenshots)
//   npm run test:browser -- --only h1,m2           (run some sections)
//   npm run test:browser:dist                      (same suite on the built
//                                                   artifact, web/dist/site)
//   node tests/browser/run.mjs --root <dir>        (any built site directory)
//
// With --root, the pages are served by tools/serve-dist.mjs, a plain static
// host: only the files present in <dir> exist, everything else is 404.
//
// Starts its own static server on 127.0.0.1 (ephemeral port), drives a local
// Chrome/Chromium through playwright-core and aborts every request that is not
// to that loopback origin. No browser is downloaded: set MANDATE_BROWSER_PATH
// to a Chromium executable, or MANDATE_BROWSER_CHANNEL (default "chrome").
import { chromium } from 'playwright-core';
import { readFileSync, mkdirSync } from 'node:fs';
import { resolve } from 'node:path';
import { startServer } from './server.mjs';
import { serveDist } from '../../tools/serve-dist.mjs';
import { parseIncludeList, INCLUDE_LIST } from '../../tools/dist.mjs';

const args = process.argv.slice(2);
const argVal = name => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : null; };
const SHOTS = argVal('--shots') ? resolve(argVal('--shots')) : null;
const ONLY = argVal('--only') ? new Set(argVal('--only').split(',')) : null;
if (SHOTS) mkdirSync(SHOTS, { recursive: true });

const ROOT = argVal('--root') ? resolve(argVal('--root')) : null;
const server = ROOT ? await serveDist({ root: ROOT }) : await startServer();
const BASE = server.url;
const launch = process.env.MANDATE_BROWSER_PATH
  ? { executablePath: process.env.MANDATE_BROWSER_PATH }
  : { channel: process.env.MANDATE_BROWSER_CHANNEL || 'chrome' };
const browser = await chromium.launch({ ...launch, headless: true });
console.log(`browser ${browser.version()} · playwright-core ${JSON.parse(readFileSync(new URL('../../node_modules/playwright-core/package.json', import.meta.url))).version} · node ${process.version} · ${BASE}`);
console.log(ROOT ? `site: built artifact ${ROOT} (plain static host)\n` : 'site: web/ source tree (development server)\n');

// Every same-origin path any page of the suite requested (for the include-list check).
const REQUESTED = new Set();
const READER_ONLY = ['js/adapters/feed-reader.js', 'data/contracts/mandate.testnet.feed.v1.schema.json'];
const newContext = browser.newContext.bind(browser);
browser.newContext = async (...a) => {
  const c = await newContext(...a);
  c.on('request', r => {
    const u = r.url();
    if (!u.startsWith(BASE)) return;
    const p = decodeURIComponent(new URL(u).pathname).slice(new URL(BASE).pathname.length);
    REQUESTED.add(p === '' ? 'index.html' : p);
  });
  return c;
};

const results = [];
let section = '';
const check = (name, ok, info = '') => {
  results.push({ section, name, ok: !!ok, info });
  console.log(`${ok ? 'PASS' : 'FAIL'} [${section}] ${name}${info && !ok ? '  — ' + info : info ? '  · ' + info : ''}`);
};
const run = async (name, fn) => {
  if (ONLY && !ONLY.has(name)) return;
  section = name;
  try { await fn(); } catch (e) { check('section completed without exception', false, e.stack?.split('\n').slice(0, 3).join(' ')); }
};

// ---------- helpers ----------
const DESKTOP = { viewport: { width: 1440, height: 900 } };
const PHONE = { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true };
const REDUCED = { reducedMotion: 'reduce' };

async function open(opts = {}, query = '') {
  const ctx = await browser.newContext({ ...DESKTOP, acceptDownloads: true, ...opts });
  const errors = [];
  const external = [];
  await ctx.route('**/*', route => {
    const u = route.request().url();
    if (u.startsWith(BASE) || u.startsWith('data:') || u.startsWith('blob:')) return route.continue();
    external.push(u);
    return route.abort();
  });
  // Records the start time of every simulated operation (data-busy → "1").
  await ctx.addInitScript(() => {
    window.__starts = [];
    new MutationObserver(records => {
      const mine = records.filter(r => r.target === document.documentElement);
      const vals = mine.slice(1).map(r => r.oldValue).concat(mine.length ? document.documentElement.dataset.busy : []);
      vals.forEach(v => v === '1' && window.__starts.push(performance.now()));
    }).observe(document, { subtree: true, attributes: true, attributeFilter: ['data-busy'], attributeOldValue: true });
  });
  const page = await ctx.newPage();
  page.on('console', m => { if (['error', 'warning'].includes(m.type())) errors.push(m.text()); });
  page.on('pageerror', e => errors.push('pageerror: ' + e.message));
  page.on('response', r => { if (r.status() >= 400) errors.push('http ' + r.status() + ' ' + r.url()); });
  page.on('requestfailed', r => errors.push('requestfailed ' + r.url() + ' ' + (r.failure()?.errorText || '')));
  await page.goto(BASE + query, { waitUntil: 'networkidle' });
  // The app marks <html class="ready"> when boot has finished; wait for that, not for the network.
  await page.waitForFunction(() => document.documentElement.classList.contains('ready'), null, { timeout: 15000 });
  await page.evaluate(() => document.fonts.ready);
  return { ctx, page, errors, external };
}
const clean = (label, { errors, external }) => check(`${label}: no console errors, failed or external requests`, !errors.length && !external.length, [...errors, ...external].join(' | '));

const idle = async page => {
  await page.waitForTimeout(60);
  await page.waitForFunction(() => document.documentElement.dataset.busy !== '1', null, { timeout: 15000 });
  await page.waitForTimeout(650);
};
const txt = async (page, sel) => ((await page.textContent(sel)) || '').replace(/\s+/g, ' ').trim();
const num = async (page, sel) => Number((await page.textContent(sel)).replace(/[^\d]/g, ''));
const metrics = async page => ({ holder: await num(page, '#mHolder'), allowance: await num(page, '#mAllowance'), nova: await num(page, '#mNova'), ember: await num(page, '#mEmber') });
const logCount = page => page.locator('#log .entry').count();
const shot = async (page, name, sel) => {
  if (!SHOTS) return;
  if (sel) await page.locator(sel).screenshot({ path: `${SHOTS}/${name}.png` });
  else await page.screenshot({ path: `${SHOTS}/${name}.png` });
};
const toDemo = page => page.evaluate(() => document.querySelector('.demo-bar').scrollIntoView({ behavior: 'instant' }));
async function next(page, n = 1) { for (let i = 0; i < n; i++) { await page.click('#guideNext'); await idle(page); } }
async function download(page) {
  const [dl] = await Promise.all([page.waitForEvent('download'), page.click('#export')]);
  return JSON.parse(readFileSync(await dl.path(), 'utf8'));
}

// Elements whose content is cut or spills out of their own box, plus SVG
// labels that leave their node box or the drawing area.
async function clipping(page) {
  return page.evaluate(() => {
    const out = [];
    const name = el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.classList.length ? '.' + [...el.classList].join('.') : '');
    const canvas = document.createElement('canvas').getContext('2d');
    for (const el of [document.body, ...document.querySelectorAll('body *')]) {
      if (el.closest('.sr-only,[hidden],noscript,svg,[inert]')) continue;
      // Content inside an intentional scroll container (tables, the phone nav strip) may extend past it.
      let inScroller = false;
      for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) if (/(auto|scroll)/.test(getComputedStyle(a).overflowX)) { inScroller = true; break; }
      if (inScroller) continue;
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden' || cs.position === 'fixed') continue;
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) continue;
      if (r.right > innerWidth + 1 || r.left < -1) out.push(name(el) + ' leaves viewport');
      if (/(auto|scroll)/.test(cs.overflowX) || ['INPUT', 'IMG', 'TEXTAREA'].includes(el.tagName)) continue;
      if (el.tagName === 'SELECT') {
        canvas.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
        const w = canvas.measureText(el.selectedOptions[0]?.textContent || '').width;
        const room = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
        if (w > room + 1) out.push(name(el) + ` option text cut ${Math.round(w)}>${Math.round(room)}`);
        continue;
      }
      if (el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 2) out.push(name(el) + ` content ${el.scrollWidth}>${el.clientWidth}`);
    }
    for (const svg of document.querySelectorAll('svg.flow, svg.hv')) {
      if (!svg.getBoundingClientRect().width) continue;
      const vb = svg.getAttribute('viewBox');
      if (!vb) { out.push(`${svg.id || svg.getAttribute('class')} has no viewBox (ready=${document.documentElement.classList.contains('ready')} kids=${svg.childElementCount} state=${document.readyState} t=${Math.round(performance.now())})`); continue; }
      const [, , vw, vh] = vb.split(/\s+/).map(Number);
      for (const g of svg.querySelectorAll('.node')) {
        const box = g.querySelector('.box');
        const bw = Number(box.getAttribute('width'));
        for (const tx of g.querySelectorAll('text')) {
          const b = tx.getBBox();
          if (b.x < 0 || b.x + b.width > bw - 6) out.push(`${svg.id || 'hero'} node ${g.dataset.node} text "${tx.textContent}" ${Math.round(b.x + b.width)}>${bw - 6}`);
        }
      }
      for (const tx of svg.querySelectorAll('text')) {
        if (tx.closest('.node')) continue;
        const b = tx.getBBox();
        const m = tx.closest('g')?.getCTM?.() && tx.getCTM();
        const x0 = m ? m.e + b.x : b.x;
        if (x0 < -1 || x0 + b.width > vw + 1 || b.y < -1 || b.y + b.height > vh + 1) out.push(`${svg.id || 'hero'} label "${tx.textContent}" outside drawing`);
      }
    }
    return out;
  });
}

// Contrast of every visible text against the composited background it sits on.
async function contrast(page) {
  return page.evaluate(() => {
    const parse = s => {
      const m = s && s.match(/rgba?\(([^)]+)\)/);
      if (!m) return null;
      const p = m[1].split(/[\s,/]+/).filter(Boolean).map(Number);
      return { r: p[0], g: p[1], b: p[2], a: p[3] ?? 1 };
    };
    const blend = (t, b) => ({ r: t.r * t.a + b.r * (1 - t.a), g: t.g * t.a + b.g * (1 - t.a), b: t.b * t.a + b.b * (1 - t.a), a: 1 });
    const lum = c => [c.r, c.g, c.b].map(v => v / 255).map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
    const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
    const chain = el => { const c = []; for (let n = el; n; n = n.parentElement) c.unshift(n); return c; };
    const bgOf = el => chain(el).reduce((bg, n) => { const c = parse(getComputedStyle(n).backgroundColor); return c && c.a > 0 ? blend(c, bg) : bg; }, { r: 7, g: 7, b: 10, a: 1 });
    const opacityOf = el => chain(el).reduce((o, n) => o * Number(getComputedStyle(n).opacity), 1);
    const out = [];
    const name = el => el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.classList.length ? '.' + [...el.classList].join('.') : '');
    let checked = 0;
    for (const el of document.querySelectorAll('body *')) {
      const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
      if (!own || el.closest('.sr-only,[hidden],noscript,[inert],.accent')) continue;
      if (el.closest('button:disabled, [aria-disabled=true]')) continue; // disabled controls are exempt
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') continue;
      const r = el.getBoundingClientRect();
      if (r.width < 1 || r.height < 1) continue;
      const op = opacityOf(el);
      if (op < 0.05) continue;
      let fg;
      let bg;
      if (el instanceof SVGElement) {
        fg = parse(cs.fill);
        const node = el.closest('.node');
        const call = el.closest('.callout');
        const under = node ? node.querySelector('.box') : call ? call.querySelector('rect') : null;
        bg = under ? blend(parse(getComputedStyle(under).fill), bgOf(el.ownerSVGElement)) : bgOf(el.ownerSVGElement);
      } else {
        fg = parse(cs.color);
        bg = bgOf(el);
      }
      if (!fg) continue;
      fg = blend({ ...fg, a: fg.a * op }, bg);
      const size = parseFloat(cs.fontSize);
      const large = size >= 24 || (size >= 18.66 && Number(cs.fontWeight) >= 700);
      const need = large ? 3 : 4.5;
      const k = ratio(fg, bg);
      checked++;
      if (k < need) out.push(`${name(el)} "${el.textContent.trim().slice(0, 30)}" ${k.toFixed(2)}<${need}`);
    }
    return { checked, failures: out };
  });
}

// ============================================================================
await run('guided', async () => {
  const s = await open();
  const { page } = s;
  await shot(page, '01-desktop-hero');
  check('header shows a simulation seal', await page.isVisible('header .seal'));

  // Problem comparison (M3)
  await page.locator('#problem').scrollIntoViewIfNeeded();
  check('problem: action is phrased as an attempt to stop Ember', /Try to stop Ember/.test(await txt(page, '#probRevoke')), await txt(page, '#probRevoke'));
  check('problem: comparison is labelled didactic and the policy illustrative', /didactic/i.test(await txt(page, '#probNote')) && /illustrative/i.test(await txt(page, '#probNote')));
  await page.click('#probRevoke');
  check('problem: spender-only view blocks both rows', (await page.locator('#probRows .l-row.blocked').count()) === 2);
  check('problem: spender verdict does not claim a technical limit', !/can only/i.test(await txt(page, '#probVerdict')), await txt(page, '#probVerdict'));
  await shot(page, '02-desktop-problem-spender', '#problem');
  await page.click('[data-prob-mode=mandate]');
  check('problem: switching view keeps the attempt applied, only Ember blocked', (await page.locator('#probRows .l-row.blocked').count()) === 1 && (await page.locator('#probRows .l-row.ember.blocked').count()) === 1);
  check('problem: mandate verdict says the holder revokes and compliance enforces', /holder revokes M-⁠?02/.test(await txt(page, '#probVerdict')) && /compliance applies/.test(await txt(page, '#probVerdict')), await txt(page, '#probVerdict'));
  await shot(page, '03-desktop-problem-mandate', '#problem');

  // Guided revocation journey
  await page.click('#ctaDemo');
  await page.waitForTimeout(800);
  await idle(page);
  let m = await metrics(page);
  check('step 1: Nova transfers 50', m.holder === 950 && m.nova === 50, JSON.stringify(m));
  check('allowance is explained as one shared limit', /shared by Nova and Ember/.test(await txt(page, '#metrics')));
  await next(page, 2);
  const ticket = page.locator('.ticket.s-prepared');
  check('step 3: prepared order O-3 shown before revocation', (await ticket.count()) === 1 && /O-⁠?3/.test(await ticket.textContent()));
  await toDemo(page);
  await shot(page, '04-desktop-step3-prepared');
  await next(page);
  check('step 4: Ember revoked, ticket warns', (await txt(page, '#mEmberStatus')) === 'Revoked' && (await page.locator('.ticket.s-prepared .ticket-warn').count()) === 1);
  const ctxText = await txt(page, '#guideCtx');
  check('step 4: summary next to the action names O-3 (step 3) and M-02 revoked (step 4)', (await page.isVisible('#guideCtx')) && /O-⁠?3/.test(ctxText) && /step 3/.test(ctxText) && /M-⁠?02/.test(ctxText) && /revoked at step 4/.test(ctxText), ctxText);
  await toDemo(page);
  await shot(page, '05-desktop-step4-revoked');
  await next(page);
  check('step 5: order in flight, waiting at compliance', (await page.locator('.ticket.s-submitted').count()) === 1 && (await page.locator('#flow .callout.wait').count()) === 1);
  await next(page);
  const dec = await txt(page, '#decision');
  check('step 6: issuer compliance rejects (mandate revoked)', /Rejected/.test(dec) && /Issuer compliance/.test(dec) && (await page.locator('#flow .node[data-node=compliance].deny').count()) === 1, dec.slice(0, 120));
  m = await metrics(page);
  check('step 6: state unchanged by the rejection', m.holder === 900 && m.allowance === 300 && m.ember === 50, JSON.stringify(m));
  check('trace states that the check order is didactic', /didactic/i.test(await txt(page, '.trace')));
  // Regression: the not-evaluated rows once shared the skip link's class and were pulled off-screen.
  const rows = await page.evaluate(() => {
    const li = [...document.querySelectorAll('#trace li')];
    const box = li.map(l => l.getBoundingClientRect());
    return {
      total: li.length,
      skipped: li.filter(l => l.querySelector('.mk')?.textContent === '–').length,
      inFlow: li.every(l => getComputedStyle(l).position === 'static'),
      ordered: box.every((r, i) => r.height > 0 && (i === 0 || r.top >= box[i - 1].bottom - 1)),
    };
  });
  check('step 6: checks not evaluated after the rejection stay listed, in order and in the page flow', rows.skipped > 0 && rows.inFlow && rows.ordered, JSON.stringify(rows));
  await toDemo(page);
  await shot(page, '06-desktop-step6-rejected');
  await next(page);
  m = await metrics(page);
  check('final revocation vector 850 / 250 / Nova 100 / Ember 50', m.holder === 850 && m.allowance === 250 && m.nova === 100 && m.ember === 50, JSON.stringify(m));
  check('done panel visible', await page.isVisible('#guideDone'));
  const out = await txt(page, '#guideOutcome');
  check('done panel highlights 850/250 versus 800/200', /850/.test(out) && /250/.test(out) && /800/.test(out) && /200/.test(out), out);
  await toDemo(page);
  await shot(page, '07-desktop-done-outcome');

  // Inspector
  await page.click('[data-insp=ember]');
  const insp = (await txt(page, '#inspFields')).replace(/⁠/g, '');
  check('inspector: all fields for Ember', ['M-02', 'Holder', 'Atlas Fund', '200 RWA', '50 RWA', '150 RWA', 'Revoked', '1 · next expected'].every(x => insp.includes(x)), insp.slice(0, 160));
  await page.locator('#inspector').scrollIntoViewIfNeeded();
  await shot(page, '08-desktop-inspector', '#inspector');

  // Evidence
  check('activity log has 7 entries', (await logCount(page)) === 7);
  await page.locator('#log .entry.rejected summary').first().click();
  check('comparison matches the Rust vectors in both branches', ((await txt(page, '#compare tfoot')).match(/All 7 values match/g) || []).length === 2);
  check('comparison headline shows 850/250 vs 800/200', /850/.test(await txt(page, '#cmpOutcome')) && /800/.test(await txt(page, '#cmpOutcome')));
  check('full 16-test report is under an expandable element, collapsed', (await page.locator('#testsDetails #tests li').count()) === 16 && !(await page.getAttribute('#testsDetails', 'open')) && /16 \/ 16 passed/.test(await txt(page, '#testsSummary')));
  await page.click('#testsDetails summary');
  check('test report expands', (await page.getAttribute('#testsDetails', 'open')) !== null && (await page.isVisible('#tests li >> nth=15')));
  { const slot = await txt(page, '#testnet');
    check('Testnet slot: not available, or the reviewer-confirmed receipts index only', /Not available/.test(slot) || (/Stellar Testnet only/.test(slot) && /stellar\.expert\/explorer\/testnet|Ledger/.test(slot + (await page.innerHTML('#testnet'))) && !/browser-simulation/.test(slot))); }
  await page.locator('#evidence').scrollIntoViewIfNeeded();
  await shot(page, '09-desktop-evidence', '#evidence');
  const json = await download(page);
  check('export: simulation source, null network, 7 entries, final 850, empty Testnet', json.source === 'browser-simulation' && json.network === null && json.log.length === 7 && json.finalState.holder === 850 && json.evidence.testnet.records.length === 0);

  // Control branch
  await page.locator('#demo').scrollIntoViewIfNeeded();
  await page.click('#doneAlt');
  await idle(page);
  await next(page, 6);
  m = await metrics(page);
  check('control vector 800 / 200 / Ember 100', m.holder === 800 && m.allowance === 200 && m.ember === 100 && m.nova === 100, JSON.stringify(m));
  check('control: step 4 is "Holder takes no action"', /Holder takes no action/.test(await txt(page, '#stepper')));
  const cj = await download(page);
  check('control export: holder 800, Atlas 200, allowance 200, sequences 2/2', cj.finalState.holder === 800 && cj.finalState.received.atlas === 200 && cj.finalState.allowance === 200 && cj.finalState.mandates.nova.seq === 2 && cj.finalState.mandates.ember.seq === 2);
  await toDemo(page);
  await shot(page, '10-desktop-control-done');
  await page.locator('#technical').scrollIntoViewIfNeeded();
  await shot(page, '11-desktop-technical', '#technical');
  clean('guided desktop', s);
  await s.ctx.close();
});

// ============================================================================
await run('log', async () => {
  const s = await open(REDUCED);
  const { page } = s;
  await page.click('#ctaDemo');
  await idle(page);
  await next(page, 2);
  await page.locator('#log .entry summary').last().click();
  const openBefore = await page.locator('#log details[open]').count();
  await next(page);
  check('an expanded log entry stays expanded after the next step (L3)', openBefore === 1 && (await page.locator('#log details[open]').count()) === 1 && (await logCount(page)) === 4);
  clean('log', s);
  await s.ctx.close();
});

// ============================================================================
await run('free', async () => {
  const s = await open();
  const { page } = s;
  await page.locator('#demo').scrollIntoViewIfNeeded();
  await page.click('[data-mode=free]');
  const decision = () => txt(page, '#decision');
  await page.fill('#amount', '0');
  await page.click('#freeTransfer');
  check('invalid amount message', /whole number between 1 and 1,000/.test(await txt(page, '#freeError')));
  check('invalid amount creates no log entry', (await logCount(page)) === 0);
  await page.fill('#amount', '50');
  await page.click('[data-to=vega]');
  await page.click('#freeTransfer');
  await idle(page);
  check('Vega (outside mandate) rejected', /only names Atlas/.test(await decision()));
  await page.click('[data-to=atlas]');
  await page.click('[data-agent=ember]');
  await page.click('#freePrepare');
  await idle(page);
  await page.click('#freeTransfer');
  await idle(page);
  await page.click('#orders [data-present]');
  await idle(page);
  check('stale prepared order rejected', /earlier sequence/.test(await decision()));
  await page.fill('#amount', '160');
  await page.click('#freeTransfer');
  await idle(page);
  check('cap exceeded', /200 RWA cumulative cap/.test(await decision()));
  await page.fill('#amount', '50');
  await page.click('.switch');
  await idle(page);
  await page.click('[data-agent=nova]');
  await page.click('#freeTransfer');
  await idle(page);
  check('issuer suspension blocks at the token', /suspended the recipient/.test(await decision()) && (await page.locator('#flow .node[data-node=token].deny').count()) === 1);
  await page.click('.switch');
  await idle(page);
  await page.click('[data-revoke=nova]');
  await idle(page);
  check('revoke button disabled once revoked', await page.isDisabled('[data-revoke=nova]'));
  await toDemo(page);
  await shot(page, '12-desktop-free');
  await page.click('[data-mode=guided]');
  check('free → guided asks for confirmation', await page.isVisible('#confirmBar'));
  await page.click('#confirmNo');
  check('cancel keeps the free session', (await logCount(page)) > 0 && (await page.isVisible('#free')));
  clean('free', s);
  await s.ctx.close();
});

// ============================================================================
// M1: reasons never claim access the other agent does not have.
await run('m1', async () => {
  for (const lang of ['en', 'pt']) {
    const s = await open(REDUCED, lang === 'pt' ? '?lang=pt' : '');
    const { page } = s;
    const bad = lang === 'pt' ? /continua com acesso|mantém acesso|continua operando/ : /keeps (its )?access|keeps operating|keeps working/;
    await page.click('[data-mode=free]');
    await page.click('[data-revoke=ember]');
    await idle(page);
    await page.click('[data-agent=ember]');
    await page.click('#freeTransfer');
    await idle(page);
    const one = await txt(page, '#decision');
    check(`${lang}: one revoked — reason names M-02 and the step, other mandate described as active at that event`, (lang === 'pt' ? /revogou o M-⁠?02 no passo 1/.test(one) && /M-⁠?01 \(Nova\) ainda estava ativo/.test(one) : /revoked M-⁠?02 at step 1/.test(one) && /M-⁠?01 \(Nova\) was still active/.test(one)) && !bad.test(one), one);
    await page.click('[data-revoke=nova]');
    await idle(page);
    const rec = await txt(page, '#decision');
    check(`${lang}: second revocation record says no mandate is active`, (lang === 'pt' ? /nenhum mandato está ativo/ : /no mandate is active/).test(rec) && !bad.test(rec), rec);
    await page.click('[data-agent=nova]');
    await page.click('#freeTransfer');
    await idle(page);
    const both = await txt(page, '#decision');
    check(`${lang}: both revoked — reason says the other mandate had also been revoked`, (lang === 'pt' ? /M-⁠?02 \(Ember\) também já estava revogado/ : /M-⁠?02 \(Ember\) had also been revoked/).test(both) && !bad.test(both), both);
    const logText = await page.evaluate(() => [...document.querySelectorAll('#log .e-body > p:first-child')].map(p => p.textContent).join(' || '));
    check(`${lang}: history keeps each event's own state and no false access claim`, !bad.test(logText) && (lang === 'pt' ? /ainda estava ativo/ : /was still active/).test(logText) && (lang === 'pt' ? /também já estava revogado/ : /had also been revoked/).test(logText));
    clean(`m1 ${lang}`, s);
    await s.ctx.close();
  }
});

// ============================================================================
// H1: leaving the guided journey at step 5 must keep a valid exit.
await run('h1', async () => {
  const cases = [
    { scenario: 'revocation', lang: 'pt', opts: PHONE, final: [850, 250], afterDecide: [900, 300] },
    { scenario: 'control', lang: 'en', opts: { ...DESKTOP, ...REDUCED }, final: [800, 200], afterDecide: [850, 250] },
  ];
  for (const c of cases) {
    const s = await open(c.opts, c.lang === 'pt' ? '?lang=pt' : '');
    const { page } = s;
    const label = `${c.scenario} ${c.lang}`;
    if (c.scenario === 'control') await page.click('[data-scenario=control]');
    await page.locator('#guided').scrollIntoViewIfNeeded();
    await next(page, 5);
    check(`${label}: O-3 in flight at step 5`, (await page.locator('.ticket.s-submitted').count()) === 1 && (await logCount(page)) === 5);
    await page.click('[data-mode=free]');
    check(`${label}: switching to free needs no confirmation and keeps history`, !(await page.isVisible('#confirmBar')) && (await page.isVisible('#free')) && (await logCount(page)) === 5);
    const notice = await txt(page, '#freeInflight');
    check(`${label}: free mode explains the in-flight order and offers the decision`, (await page.isVisible('#freeInflight [data-decide]')) && /O-⁠?3/.test(notice), notice);
    check(`${label}: new transfers wait for that decision`, (await page.isDisabled('#freeTransfer')));
    await page.click('#freeInflight [data-decide]');
    await idle(page);
    let m = await metrics(page);
    const decided = await page.locator('.ticket.s-' + (c.scenario === 'revocation' ? 'rejected' : 'settled')).count();
    check(`${label}: compliance decides O-3 (${c.scenario === 'revocation' ? 'rejected' : 'settled'})`, decided === 1 && m.holder === c.afterDecide[0] && m.allowance === c.afterDecide[1], JSON.stringify(m));
    check(`${label}: decided exactly once — no decision control remains`, (await page.locator('[data-decide]:visible').count()) === 0 && !(await page.isVisible('#freeInflight')) && (await logCount(page)) === 6);
    await page.click('[data-agent=nova]');
    await page.fill('#amount', '50');
    await page.click('[data-to=atlas]');
    await page.click('#freeTransfer');
    await idle(page);
    m = await metrics(page);
    check(`${label}: free mode works afterwards and reaches the full vector ${c.final.join('/')}`, m.holder === c.final[0] && m.allowance === c.final[1] && (await logCount(page)) === 7, JSON.stringify(m));
    const json = await download(page);
    const v = [json.finalState.holder, json.finalState.received.atlas, json.finalState.allowance, json.finalState.mandates.nova.spent, json.finalState.mandates.ember.spent, json.finalState.mandates.nova.seq, json.finalState.mandates.ember.seq];
    const expected = c.scenario === 'revocation' ? [850, 150, 250, 100, 50, 2, 1] : [800, 200, 200, 100, 100, 2, 2];
    check(`${label}: exported 7-value vector equals the Rust assertion`, JSON.stringify(v) === JSON.stringify(expected), JSON.stringify(v));
    if (c.scenario === 'revocation') { await toDemo(page); await shot(page, '13-mobile-pt-h1-decided'); }
    clean(`h1 ${label}`, s);
    await s.ctx.close();
  }
  // Every guided step offers a way forward after switching to free mode.
  const s = await open(REDUCED);
  const { page } = s;
  const stuck = [];
  for (let k = 0; k <= 7; k++) {
    if (await page.isVisible('#free')) { await page.click('[data-mode=guided]'); if (await page.isVisible('#confirmBar')) await page.click('#confirmYes'); }
    await page.click('#reset');
    await idle(page);
    for (let i = 0; i < k; i++) { await page.click('#guideNext'); await idle(page); }
    await page.click('[data-mode=free]');
    const inflight = await page.isVisible('#freeInflight');
    const ok = inflight ? await page.isVisible('#freeInflight [data-decide]') : !(await page.isDisabled('#freeTransfer'));
    if (!ok) stuck.push(k);
  }
  check('switching to free after any guided step (0–7) never leaves the session blocked', stuck.length === 0, 'stuck after steps ' + stuck.join(','));
  clean('h1 sweep', s);
  await s.ctx.close();
});

// ============================================================================
// M2: reset, mode and scenario changes cancel every pending callback.
await run('m2', async () => {
  for (const [label, opts] of [['animated', {}], ['reduced motion', REDUCED]]) {
    const s = await open(opts);
    const { page } = s;
    const atZero = async () => (await txt(page, '#guideProgress')) === 'Ready' && (await logCount(page)) === 0 && (await num(page, '#mHolder')) === 1000;

    await page.evaluate(() => { document.getElementById('ctaDemo').click(); document.getElementById('reset').click(); });
    await page.waitForTimeout(2500);
    check(`${label}: CTA then immediate Reset stays at step zero`, await atZero(), await txt(page, '#guideProgress'));

    await page.locator('#guided').scrollIntoViewIfNeeded();
    await page.evaluate(() => { document.getElementById('guideNext').click(); document.getElementById('reset').click(); });
    await page.waitForTimeout(2500);
    check(`${label}: Reset while a step is animating stays at step zero`, (await atZero()) && (await page.evaluate(() => document.documentElement.dataset.busy)) === '0');

    await page.click('#guideAuto');
    await page.waitForFunction(() => document.querySelectorAll('#log .entry').length >= 1 && document.documentElement.dataset.busy !== '1');
    await page.click('#reset');
    await page.waitForTimeout(4500);
    check(`${label}: Reset during autoplay stays at step zero`, (await atZero()) && (await page.getAttribute('#guideAuto', 'aria-pressed')) === 'false');

    await page.click('#guideAuto');
    await page.waitForFunction(() => document.querySelectorAll('#log .entry').length >= 1 && document.documentElement.dataset.busy !== '1');
    await page.click('[data-scenario=control]');
    await page.waitForTimeout(4500);
    check(`${label}: scenario change during autoplay stays at step zero`, (await atZero()) && (await page.getAttribute('[data-scenario=control]', 'aria-checked')) === 'true');

    await page.click('#guideAuto');
    await page.waitForFunction(() => document.querySelectorAll('#log .entry').length >= 1 && document.documentElement.dataset.busy !== '1');
    await page.click('[data-mode=free]');
    const n = await logCount(page);
    await page.waitForTimeout(4500);
    check(`${label}: switching to free during autoplay stops the journey`, (await logCount(page)) === n && (await page.isVisible('#free')));
    await page.click('[data-mode=guided]');
    await page.click('#confirmYes');
    await idle(page);
    await page.click('[data-scenario=revocation]');

    // Pause and resume quickly: one loop only, normal spacing, correct result.
    await page.click('#guideAuto');
    await page.waitForFunction(() => document.querySelectorAll('#log .entry').length >= 1 && document.documentElement.dataset.busy !== '1');
    await page.waitForTimeout(150);
    await page.click('#guideAuto');
    const t0 = await page.evaluate(() => performance.now());
    await page.click('#guideAuto');
    await page.waitForSelector('#guideDone:not([hidden])', { timeout: 60000 });
    await page.waitForTimeout(700);
    const starts = await page.evaluate(t => window.__starts.filter(x => x >= t - 5), t0);
    const gaps = starts.slice(1).map((x, i) => Math.round(x - starts[i]));
    check(`${label}: pause + quick resume runs a single autoplay loop`, gaps.length === 5 && Math.min(...gaps) >= 1300, 'gaps ' + gaps.join(','));
    const m = await metrics(page);
    check(`${label}: resumed autoplay ends at 850 / 250 with 7 entries`, m.holder === 850 && m.allowance === 250 && (await logCount(page)) === 7, JSON.stringify(m));
    clean(`m2 ${label}`, s);
    await s.ctx.close();
  }
});

// ============================================================================
await run('pt', async () => {
  const s = await open({}, '?lang=pt');
  const { page } = s;
  check('html lang pt-BR', (await page.getAttribute('html', 'lang')) === 'pt-BR');
  check('hero translated', /Iniciar demonstração/.test(await txt(page, '#ctaDemo')) && /Revogue apenas um/.test(await txt(page, 'h1')) && /Agente simulado/.test(await txt(page, '.cast')));
  check('problem button in Portuguese', /Tentar parar Ember/.test(await txt(page, '#probRevoke')));
  await shot(page, '14-pt-hero');
  await page.click('#ctaDemo');
  await page.waitForTimeout(800);
  await idle(page);
  await next(page, 3);
  check('PT step 4 summary', /O-⁠?3/.test(await txt(page, '#guideCtx')) && /revogado no passo 4/.test(await txt(page, '#guideCtx')), await txt(page, '#guideCtx'));
  await next(page, 3);
  const m = await metrics(page);
  check('PT guided result 850 / 250', m.holder === 850 && m.allowance === 250 && (await txt(page, '#mHolder')) === '850');
  check('PT decision in Portuguese', /Liquidada|Aprovada/.test(await txt(page, '#decision')));
  await toDemo(page);
  await shot(page, '15-pt-demo-done');
  const text = await page.evaluate(() => document.body.innerText);
  const leaks = ['Holder balance', 'Shared allowance', 'Prepared orders', 'Decision trace', 'Activity', 'Before and after', 'Run interactive demo', 'Not evaluated', 'Approved', 'Rejected', 'Try to stop', 'Simulation', 'Show all'].filter(w => text.includes(w));
  check('PT: no English UI strings visible', leaks.length === 0, leaks.join(', '));
  await page.click('#lang');
  check('language toggle switches to EN live', (await page.getAttribute('html', 'lang')) === 'en' && /Run interactive demo/.test(await txt(page, '#ctaDemo')) && !page.url().includes('lang=pt'));
  check('state survives the language switch', (await num(page, '#mHolder')) === 850 && (await logCount(page)) === 7);
  await page.click('#lang');
  await page.locator('#evidence').scrollIntoViewIfNeeded();
  await shot(page, '16-pt-evidence', '#evidence');
  clean('pt', s);
  await s.ctx.close();
});

// ============================================================================
await run('mobile', async () => {
  const s = await open(PHONE);
  const { page } = s;
  await shot(page, '17-mobile-hero');
  check('mobile: compact section navigation visible', (await page.locator('header nav a:visible').count()) === 5);
  check('mobile: header simulation seal visible', await page.isVisible('header .seal'));
  const tap = await page.evaluate(() => [...document.querySelectorAll('header nav a, .seg button, .btn')].filter(b => b.getBoundingClientRect().width && !b.closest('[hidden]') && b.getBoundingClientRect().height < 44).map(b => b.id || b.className).slice(0, 5));
  check('mobile: controls are at least 44 px tall', tap.length === 0, tap.join(', '));
  await page.locator('#problem').scrollIntoViewIfNeeded();
  await page.click('[data-prob-mode=mandate]');
  await page.click('#probRevoke');
  await shot(page, '18-mobile-problem');
  await page.click('#ctaDemo');
  await page.waitForTimeout(900);
  await idle(page);
  check('mobile: diagram uses the narrow layout', (await page.getAttribute('#flow', 'data-layout')) === 'narrow');
  await next(page, 3);
  await page.evaluate(() => document.querySelector('#guideNext').scrollIntoView({ block: 'end', behavior: 'instant' }));
  await page.waitForTimeout(300);
  const box = await page.locator('#guideCtx').boundingBox();
  check('mobile step 4: order/mandate summary on screen next to the button', !!box && box.y >= 0 && box.y + box.height <= 844, JSON.stringify(box));
  await shot(page, '19-mobile-step4-summary');
  await next(page, 2);
  await page.evaluate(() => document.querySelector('#decision').scrollIntoView({ block: 'center', behavior: 'instant' }));
  await page.waitForTimeout(500);
  const dock = await page.evaluate(() => ({ on: document.body.classList.contains('dock-on'), hidden: document.getElementById('dock').getAttribute('aria-hidden'), inert: document.getElementById('dock').inert }));
  check('mobile: dock shown and exposed to assistive tech while visible', dock.on && dock.hidden !== 'true' && !dock.inert, JSON.stringify(dock));
  await shot(page, '20-mobile-step6-trace-dock');
  await page.evaluate(() => document.querySelector('#flow').scrollIntoView({ block: 'start', behavior: 'instant' }));
  await page.waitForTimeout(400);
  await shot(page, '21-mobile-step6-flow');
  await page.click('#dockNext');
  await idle(page);
  const m = await metrics(page);
  check('mobile: dock completes the journey 850 / 250', m.holder === 850 && m.allowance === 250, JSON.stringify(m));
  await page.waitForTimeout(900);
  const done = await page.evaluate(() => { const r = document.getElementById('guideOutcome').getBoundingClientRect(); return { focus: document.activeElement.id, outcome: r.top >= 0 && r.bottom <= innerHeight, on: document.body.classList.contains('dock-on') }; });
  check('mobile: finishing from the dock shows and focuses the outcome', done.focus === 'guideOutcome' && done.outcome && !done.on, JSON.stringify(done));
  await page.evaluate(() => document.querySelector('#flow').scrollIntoView({ block: 'start', behavior: 'instant' }));
  await page.waitForTimeout(500);
  const away = await page.evaluate(() => ({ on: document.body.classList.contains('dock-on'), label: document.getElementById('dockNext').textContent }));
  check('mobile: away from the outcome, the dock offers the result', away.on && /See the result/.test(away.label), JSON.stringify(away));
  await page.click('#dockNext');
  await page.waitForTimeout(900);
  const after = await page.evaluate(() => { const r = document.getElementById('guideOutcome').getBoundingClientRect(); return { on: document.body.classList.contains('dock-on'), hidden: document.getElementById('dock').getAttribute('aria-hidden'), inert: document.getElementById('dock').inert, outcome: r.top >= 0 && r.top < innerHeight, focus: document.activeElement.id }; });
  check('mobile: "See the result" shows and focuses the outcome; the dock then hides, inert and aria-hidden', after.outcome && after.focus === 'guideOutcome' && !after.on && after.hidden === 'true' && after.inert, JSON.stringify(after));
  await page.evaluate(() => document.querySelector('#guideDone').scrollIntoView({ block: 'center', behavior: 'instant' }));
  await shot(page, '22-mobile-done-outcome');
  await page.locator('#evidence').scrollIntoViewIfNeeded();
  check('mobile: header seal still visible deep in the page', await page.isVisible('header .seal'));
  await page.waitForTimeout(400);
  const current = await page.evaluate(() => [...document.querySelectorAll('header nav a')].map(a => a.getAttribute('aria-current')));
  check('mobile: nav marks the current section with aria-current="true" only', current.filter(v => v === 'true').length === 1 && current.every(v => v === null || v === 'true'), JSON.stringify(current));
  await shot(page, '23-mobile-evidence');
  await page.evaluate(() => document.querySelector('#compare').scrollIntoView({ block: 'center', behavior: 'instant' }));
  await shot(page, '24-mobile-compare');
  clean('mobile', s);
  await s.ctx.close();
});

// ============================================================================
await run('keyboard', async () => {
  const s = await open(REDUCED);
  const { page } = s;
  const hidden = await page.evaluate(() => document.querySelector('.skip-link').getBoundingClientRect().bottom <= 0);
  await page.keyboard.press('Tab');
  const skip = await page.evaluate(() => { const a = document.activeElement; const r = a.getBoundingClientRect(); return { href: a.getAttribute('href'), top: r.top, bottom: r.bottom }; });
  check('keyboard: the skip link is off-screen until the first Tab, then visible and pointing to the demo', hidden && skip.href === '#demo' && skip.top >= 0 && skip.bottom <= 120, JSON.stringify(skip));
  await page.focus('[data-mode=guided]');
  await page.keyboard.press('ArrowRight');
  check('arrow keys move the mode radio group', (await page.getAttribute('[data-mode=free]', 'aria-checked')) === 'true' && (await page.evaluate(() => document.activeElement.dataset.mode)) === 'free');
  await page.keyboard.press('ArrowLeft');
  await page.focus('#guideNext');
  const lost = [];
  for (let i = 0; i < 7; i++) {
    await page.keyboard.press('Enter');
    await idle(page);
    const a = await page.evaluate(() => { const e = document.activeElement; return e && e !== document.body && e.offsetParent !== null ? e.id || e.className : null; });
    if (!a) lost.push(i + 1);
  }
  check('keyboard: Enter walks the journey and focus is never lost', lost.length === 0 && (await num(page, '#mHolder')) === 850, 'lost after steps ' + lost.join(','));
  check('keyboard: focus lands exactly on #guideOutcome when Next disappears', await page.evaluate(() => document.activeElement.id === 'guideOutcome'));
  await page.focus('#export');
  const [dl] = await Promise.all([page.waitForEvent('download'), page.keyboard.press('Enter')]);
  check('keyboard: export works with Enter', dl.suggestedFilename() === 'mandate-simulation.json');
  await page.click('[data-mode=free]');
  await page.focus('[data-revoke=ember]');
  await page.keyboard.press('Enter');
  await idle(page);
  check('keyboard: focus kept after revoking (button disables itself)', await page.evaluate(() => document.activeElement !== document.body));
  await page.focus('#freeTransfer');
  await page.keyboard.press('Enter');
  await idle(page);
  check('keyboard: focus stays on Transfer after a transfer', (await page.evaluate(() => document.activeElement.id)) === 'freeTransfer');
  clean('keyboard', s);
  await s.ctx.close();
});

// ============================================================================
await run('layout', async () => {
  const issues = [];
  for (const w of [320, 360, 375, 390, 414, 768, 1024, 1280, 1440, 1920]) {
    for (const lang of ['en', 'pt']) {
      const s = await open({ viewport: { width: w, height: 900 }, ...REDUCED }, lang === 'pt' ? '?lang=pt' : '');
      const { page } = s;
      const states = [];
      states.push(['initial', await clipping(page), await page.evaluate(() => document.documentElement.scrollWidth)]);
      await page.click('#probRevoke');
      await page.click('#ctaDemo');
      await idle(page);
      await next(page, 3);
      states.push(['guided step 4', await clipping(page), await page.evaluate(() => document.documentElement.scrollWidth)]);
      await next(page, 3);
      await page.click('#testsDetails summary');
      states.push(['guided done', await clipping(page), await page.evaluate(() => document.documentElement.scrollWidth)]);
      await page.click('[data-mode=free]');
      await page.click('[data-agent=ember]');
      await page.click('#freePrepare');
      await idle(page);
      states.push(['free', await clipping(page), await page.evaluate(() => document.documentElement.scrollWidth)]);
      const bad = states.filter(([, c, sw]) => c.length || sw > w);
      check(`no overflow or internal clipping @${w}px ${lang}`, !bad.length, bad.map(([n, c, sw]) => `${n}: sw=${sw} ${c.slice(0, 4).join('; ')}`).join(' | '));
      if (bad.length) issues.push(w + lang);
      clean(`layout ${w}px ${lang}`, s);
      await s.ctx.close();
    }
  }
});

// ============================================================================
await run('contrast', async () => {
  const fails = new Set();
  let checked = 0;
  for (const [label, opts] of [['desktop', DESKTOP], ['mobile', PHONE]]) {
    const s = await open({ ...opts, ...REDUCED });
    const { page } = s;
    const take = async () => { const r = await contrast(page); checked += r.checked; r.failures.forEach(f => fails.add(label + ' ' + f)); };
    await take();
    await page.click('#ctaDemo');
    await idle(page);
    await next(page, 3);
    await take(); // step 4: future steps, ticket metadata, legends
    await next(page, 3);
    await page.click('#testsDetails summary');
    await page.locator('#log .entry summary').first().click();
    await take();
    await page.click('[data-mode=free]');
    await page.click('[data-agent=ember]');
    await page.click('#freePrepare');
    await idle(page);
    await page.click('[data-revoke=nova]');
    await idle(page);
    await take();
    await s.ctx.close();
  }
  check(`every visible text meets 4.5:1 (3:1 large) on its surface — ${checked} samples`, fails.size === 0, [...fails].slice(0, 12).join(' | '));
});

// ============================================================================
await run('motion', async () => {
  const s = await open(REDUCED);
  const { page } = s;
  const fast = () => page.waitForFunction(() => document.documentElement.dataset.busy !== '1', null, { timeout: 5000 });
  await page.click('#ctaDemo');
  await page.waitForTimeout(200);
  await fast();
  const t0 = Date.now();
  for (let i = 0; i < 6; i++) { await page.click('#guideNext'); await page.waitForTimeout(20); await fast(); }
  const ms = Date.now() - t0;
  check('reduced motion: steps resolve instantly, same result', (await num(page, '#mHolder')) === 850 && ms < 2500, ms + ' ms for 6 steps');
  check('reduced motion: hero marching dashes disabled', (await page.evaluate(() => getComputedStyle(document.querySelector('.hv .flow')).strokeDasharray)) === 'none');
  check('reduced motion: no travelling packet', (await page.getAttribute('#flow .packet', 'opacity')) === '0');
  clean('motion', s);
  await s.ctx.close();

  const a = await open();
  await a.page.locator('#demo').scrollIntoViewIfNeeded();
  const t1 = Date.now();
  await a.page.click('#guideAuto');
  await a.page.waitForSelector('#guideDone:not([hidden])', { timeout: 60000 });
  const sec = (Date.now() - t1) / 1000;
  await a.page.waitForTimeout(700);
  check('autoplay completes the journey in under 60 s', sec < 60 && (await num(a.page, '#mHolder')) === 850, sec.toFixed(1) + ' s');
  clean('autoplay', a);
  await a.ctx.close();
});


// ============================================================================
// R2: first click, following the decision without scrolling, hero, focus.
const inView = (page, sel, { full = true } = {}) => page.evaluate(([sel, full]) => {
  const e = document.querySelector(sel);
  if (!e) return false;
  const r = e.getBoundingClientRect();
  const top = document.querySelector('header.top').getBoundingClientRect().bottom - 1;
  const dock = document.body.classList.contains('dock-on') ? document.getElementById('dock').getBoundingClientRect().top + 1 : innerHeight;
  if (r.height < 1) return false;
  return full ? r.top >= top && r.bottom <= dock : r.bottom > top + 20 && r.top < dock - 20;
}, [sel, full]);
const waitEntries = (page, n) => page.waitForFunction(n => document.querySelectorAll('#log .entry').length >= n && document.documentElement.dataset.busy !== '1', n, { timeout: 60000 });

await run('r2', async () => {
  for (const [dev, opts] of [['desktop', DESKTOP], ['mobile', PHONE]]) {
    for (const lang of ['en', 'pt']) {
      const s = await open(opts, lang === 'pt' ? '?lang=pt' : '');
      const { page } = s;
      const L = `${dev} ${lang}`;
      const cta = await page.locator('#ctaDemo').boundingBox();
      check(`${L}: CTA is in the first screen`, cta && cta.y + cta.height <= opts.viewport.height, JSON.stringify(cta));
      const hero = await txt(page, '.hero');
      const want = lang === 'pt'
        ? [/Dois agentes de IA/, /Uma allowance compartilhada/, /Revogue apenas um/, /Nova Agente simulado · mandato M-⁠?01/, /continua operando/, /Ember Agente simulado · mandato M-⁠?02/, /O titular revogou o M-⁠?02: bloqueado/, /mesmo intermediário/, /400 RWA/]
        : [/Two AI agents/, /One shared allowance/, /Revoke only one/, /Nova Simulated agent · mandate M-⁠?01/, /keeps working/, /Ember Simulated agent · mandate M-⁠?02/, /The holder revoked M-⁠?02: blocked/, /one shared gateway/, /400 RWA/];
      const missing = want.filter(r => !r.test(hero));
      check(`${L}: hero says who Nova and Ember are (simulated), what they share, who revokes and why`, missing.length === 0, missing.join(' '));

      await page.click('#ctaDemo');
      await waitEntries(page, 1);
      await page.waitForTimeout(300);
      check(`${L}: first click starts the demo playing, focus on the visible Pause`, (await page.getAttribute('#guideAuto', 'aria-pressed')) === 'true' && (await page.evaluate(() => document.activeElement.id)) === (dev === 'desktop' ? 'guideAuto' : 'dockNext'));
      if (dev === 'desktop') {
        const v = { step: await inView(page, '#guideTitle'), pause: await inView(page, '#guideAuto'), flow: await inView(page, '#flow'), decision: await inView(page, '#decision .pill') };
        check(`${L}: after the click, step, Pause, diagram and decision are all on screen`, Object.values(v).every(Boolean), JSON.stringify(v));
      } else {
        const v = { flow: await inView(page, '#flow'), dock: await page.evaluate(() => document.body.classList.contains('dock-on')), title: await txt(page, '#dockTitle'), btn: await txt(page, '#dockNext') };
        check(`${L}: after the click, the whole diagram is on screen and the dock shows the step and Pause`, v.flow && v.dock && /Nova/.test(v.title) && /Pause|Pausar/.test(v.btn), JSON.stringify(v));
      }
      await shot(page, `r2-${dev}-${lang}-first-click`);

      await waitEntries(page, 4);
      await page.waitForTimeout(400);
      if (dev === 'desktop') check(`${L}: at the revocation, the O-3 / M-02 summary is on screen`, await inView(page, '#guideCtx'));
      else check(`${L}: at the revocation, Ember's revoked node is on screen and the dock names the step`, (await inView(page, '#flow .node[data-node=ember]')) && /Ember/.test(await txt(page, '#dockTitle')));
      await waitEntries(page, 6);
      await page.waitForTimeout(400);
      const rejectedSeen = dev === 'desktop' ? await inView(page, '#decision .pill.rejected') : await inView(page, '#flow .node[data-node=compliance].deny');
      check(`${L}: the rejection at compliance is on screen without scrolling`, rejectedSeen);
      await page.waitForSelector('#guideDone:not([hidden])', { timeout: 30000 });
      await page.waitForTimeout(1200);
      const end = await txt(page, '#guideOutcome');
      check(`${L}: at the end the outcome is on screen and focused`, (await inView(page, '#guideOutcome .oc-grid')) && (await page.evaluate(() => document.activeElement.id)) === 'guideOutcome');
      check(`${L}: outcome wording separates balance and allowance`, (lang === 'pt' ? /50 RWA a mais e usou 50 RWA a menos da allowance/ : /kept 50 RWA more and used 50 RWA less of the shared allowance/).test(end) && !/stayed with the holder and in the shared allowance/.test(end), end);
      await shot(page, `r2-${dev}-${lang}-final`);
      clean(`r2 ${L}`, s);
      await s.ctx.close();
    }
  }

  // Keyboard: the first click hands focus to Pause; Space stops the demo.
  const k = await open();
  await k.page.focus('#ctaDemo');
  await k.page.keyboard.press('Enter');
  await waitEntries(k.page, 1);
  await k.page.keyboard.press('Space');
  const n = await logCount(k.page);
  await k.page.waitForTimeout(3500);
  check('keyboard: Space on the focused Pause stops the demo started by the CTA', (await k.page.getAttribute('#guideAuto', 'aria-pressed')) === 'false' && (await logCount(k.page)) === n);
  clean('r2 keyboard', k);
  await k.ctx.close();

  // L2 residual: ticket buttons are rebuilt after their action; focus goes to the result.
  for (const [label, opts] of [['animated', {}], ['reduced motion', REDUCED]]) {
    const s = await open(opts);
    const { page } = s;
    await page.click('[data-mode=free]');
    await page.click('[data-agent=ember]');
    await page.click('#freePrepare');
    await idle(page);
    await page.focus('#orders [data-present]');
    await page.keyboard.press('Enter');
    await idle(page);
    check(`${label}: Enter on a ticket's Present moves focus to the decision`, (await page.evaluate(() => document.activeElement.id)) === 'decision');
    await page.click('[data-mode=guided]');
    await page.click('#confirmYes');
    await idle(page);
    await next(page, 5);
    await page.click('[data-mode=free]');
    await page.focus('#orders [data-decide]');
    await page.keyboard.press('Enter');
    await idle(page);
    check(`${label}: Enter on a ticket's Let compliance decide moves focus to the decision`, (await page.evaluate(() => document.activeElement.id)) === 'decision' && (await logCount(page)) === 6);
    clean(`r2 focus ${label}`, s);
    await s.ctx.close();
  }

  // TASK-010 preparation: the export reports the external boundary, empty.
  const e = await open(REDUCED);
  await e.page.click('#ctaDemo');
  await waitEntries(e.page, 1);
  const json = await download(e.page);
  check('export: external evidence not configured, nothing displayable, only feed/v1 supported', json.evidence.external?.status === 'not-configured' && json.evidence.external.displayable.length === 0 && JSON.stringify(json.evidence.external.supportedSchemas) === '["mandate.testnet.feed/v1"]' && json.evidence.external.publicDisplay === false && json.evidence.testnet.records.length === 0 && json.source === 'browser-simulation');
  clean('r2 export', e);
  await e.ctx.close();
});

// ============================================================================
// R3: real geometry during the whole journey, at every required window size,
// EN/PT, with and without reduced motion. The visitor never scrolls.
const R3_VIEWPORTS = [[320, 568], [375, 667], [390, 844], [768, 1024], [820, 1180], [1280, 720], [1366, 768], [1440, 900], [1920, 1080]];
const GEOMETRY = () => {
  const head = document.querySelector('header.top').getBoundingClientRect().bottom;
  const dock = document.getElementById('dock');
  const dockOn = document.body.classList.contains('dock-on') && getComputedStyle(dock).display !== 'none';
  const dockTop = dockOn ? dock.getBoundingClientRect().top : innerHeight;
  const box = sel => { const e = document.querySelector(sel); if (!e || e.closest('[hidden]')) return null; const r = e.getBoundingClientRect(); return r.height ? [r.top, r.bottom] : null; };
  const full = r => !!r && r[0] >= head - 1 && r[1] <= dockTop + 1;
  const a = document.activeElement;
  const ar = a && a !== document.body ? a.getBoundingClientRect() : null;
  const inDock = a && dock.contains(a);
  return {
    head, dockTop, dockOn,
    flowFull: full(box('#flow')), autoFull: full(box('#guideAuto')), titleFull: full(box('#guideTitle')), pillFull: full(box('#decision .pill')), outcomeFull: full(box('#guideOutcome .oc-grid')),
    flowOverDock: (() => { const f = box('#flow'); return dockOn && f && f[1] > dockTop + 1 && f[0] < dockTop; })(),
    focus: a ? a.id || a.tagName : null,
    focusVisible: !!ar && ar.height > 0 && ar.top >= (inDock ? 0 : head - 1) && ar.bottom <= (inDock ? innerHeight : dockTop) + 1 && !a.closest('[inert]'),
    dockTitle: document.getElementById('dockTitle').textContent,
    entries: document.querySelectorAll('#log .entry').length,
  };
};
async function r3Journey(w, h, lang, reduced) {
  const narrow = w < 1000;
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1, isMobile: w < 500, hasTouch: narrow, reducedMotion: reduced ? 'reduce' : 'no-preference' });
  await ctx.route('**/*', route => (route.request().url().startsWith(BASE) ? route.continue() : route.abort()));
  const page = await ctx.newPage();
  const errors = [];
  const requested = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => requested.push(r.url()));
  await page.goto(BASE + (lang === 'pt' ? '?lang=pt' : ''), { waitUntil: 'networkidle' });
  await page.waitForFunction(() => document.documentElement.classList.contains('ready'), null, { timeout: 60000 });
  await page.waitForTimeout(reduced ? 200 : 1600);
  const bad = [];
  const cta = await page.evaluate(() => { const r = document.getElementById('ctaDemo').getBoundingClientRect(); return [r.top, r.bottom]; });
  if (!(cta[0] >= 0 && cta[1] <= h)) bad.push(`CTA y=${Math.round(cta[0])}–${Math.round(cta[1])}`);
  await page.evaluate(() => document.getElementById('ctaDemo').click());
  for (let n = 1; n <= 7; n++) {
    if (!reduced) {
      // Sample mid-animation only for steps that animate (preparing an order is instant).
      await page.waitForFunction(n => (document.documentElement.dataset.busy === '1' && document.querySelectorAll('#log .entry').length === n - 1) || document.querySelectorAll('#log .entry').length >= n, n, { timeout: 60000, polling: 20 });
      await page.waitForTimeout(250);
      const animating = await page.evaluate(n => document.documentElement.dataset.busy === '1' && document.querySelectorAll('#log .entry').length === n - 1, n);
      if (animating) {
        const m = await page.evaluate(GEOMETRY);
        if (n < 7 && !m.flowFull) bad.push(`step ${n} (animating): diagram not fully on screen`);
        if (n < 7 && !narrow && !m.autoFull) bad.push(`step ${n} (animating): Pause not fully on screen`);
        if (m.flowOverDock) bad.push(`step ${n} (animating): dock covers the diagram`);
      }
    }
    await page.waitForFunction(n => document.querySelectorAll('#log .entry').length >= n && document.documentElement.dataset.busy !== '1', n, { timeout: 60000 });
    await page.waitForTimeout(n === 7 ? 1300 : 400);
    const m = await page.evaluate(GEOMETRY);
    if (n < 7) {
      if (!m.flowFull) bad.push(`step ${n}: diagram not fully on screen`);
      if (m.flowOverDock) bad.push(`step ${n}: dock covers the diagram`);
      if (narrow && !(m.dockOn && m.dockTitle)) bad.push(`step ${n}: no dock with the step`);
      if (!narrow && !(m.autoFull && m.titleFull)) bad.push(`step ${n}: step title or Pause not fully on screen`);
      if (!narrow && n > 1 && !m.pillFull) bad.push(`step ${n}: decision not on screen`);
      if (m.focus !== (narrow ? 'dockNext' : 'guideAuto') || !m.focusVisible) bad.push(`step ${n}: focus ${m.focus} not on the visible Pause`);
    } else {
      if (!m.outcomeFull) bad.push('end: outcome grid not fully on screen');
      if (m.focus !== 'guideOutcome') bad.push(`end: focus on ${m.focus}`);
      if (m.dockOn) bad.push('end: dock still covering the page');
    }
  }
  const leaked = requested.filter(u => /fixtures|contracts\/|\.json(\?|$)/.test(u));
  if (leaked.length) bad.push('requested ' + leaked.join(', '));
  if (errors.length) bad.push('errors: ' + errors.join(' | '));
  await ctx.close();
  return bad;
}

await run('r3', async () => {
  const jobs = [];
  for (const [w, h] of R3_VIEWPORTS) for (const lang of ['en', 'pt']) for (const reduced of [false, true]) jobs.push([w, h, lang, reduced]);
  const results = new Map();
  let i = 0;
  await Promise.all(Array.from({ length: 4 }, async () => {
    while (i < jobs.length) {
      const j = jobs[i++];
      try { results.set(j.join(), await r3Journey(...j)); } catch (e) { results.set(j.join(), ['exception: ' + e.message.split('\n')[0]]); }
    }
  }));
  for (const [w, h, lang, reduced] of jobs) {
    const bad = results.get([w, h, lang, reduced].join());
    check(`${w}×${h} ${lang} ${reduced ? 'reduced motion' : 'motion'}: CTA in the first screen; diagram, step, Pause and decision framed at every step; no dock overlap; focus on the visible control; outcome framed and focused`, bad.length === 0, [...new Set(bad)].slice(0, 6).join(' | '));
  }

  // Follow mode never fights the visitor: once they scroll elsewhere, the page stays put.
  for (const [label, opts, how] of [['desktop, section link', DESKTOP, 'link'], ['desktop, wheel', DESKTOP, 'wheel'], ['desktop, End key', DESKTOP, 'key'], ['phone, section link', PHONE, 'link']]) {
    const t = await open(opts);
    await t.page.click('#ctaDemo');
    await waitEntries(t.page, 1);
    await t.page.waitForTimeout(300);
    if (how === 'wheel') { await t.page.mouse.move(700, 450); await t.page.mouse.wheel(0, -1500); }
    else if (how === 'key') { await t.page.keyboard.press('End'); }
    else await t.page.click('header nav a[href="#evidence"]');
    await t.page.waitForTimeout(1200);
    // What the visitor is looking at must stay put (scroll anchoring may change
    // scrollY when content above changes height), and the diagram must not be pulled back.
    const ref = how === 'wheel' ? '#problemTitle' : how === 'key' ? '.foot' : '#evTitle';
    const where = () => t.page.evaluate(sel => ({ ref: document.querySelector(sel).getBoundingClientRect().top, flow: (() => { const r = document.getElementById('flow').getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; })() }), ref);
    await t.page.waitForTimeout(400);
    const a = await where();
    await waitEntries(t.page, 3);
    await t.page.waitForTimeout(600);
    const b = await where();
    check(`follow mode yields to the visitor (${label}): their view stays put and the diagram is not pulled back during later steps`, Math.abs(b.ref - a.ref) < 4 && !b.flow, `${ref} ${Math.round(a.ref)} → ${Math.round(b.ref)}, diagram in view: ${b.flow}`);
    clean(`r3 takeover ${label}`, t);
    await t.ctx.close();
  }

  // R4 (independent review of R3): after the visitor leaves, autoplay keeps playing
  // but never takes the page back, up to and after the seventh step. The
  // review's reproduction: 1280×720, wheel 1400 px up or End after the first
  // payment, no other control; also touch and a section link on a phone.
  const NOTEBOOK = { viewport: { width: 1280, height: 720 } };
  const awayCases = [];
  for (const reduced of [false, true]) {
    for (const [label, opts, how, ref] of [['notebook, wheel', NOTEBOOK, 'wheel', '#problemTitle'], ['notebook, End key', NOTEBOOK, 'key', '.foot'], ['phone, touch scroll', PHONE, 'touch', '#problemTitle'], ['phone, section link', PHONE, 'link', '#evTitle']]) awayCases.push({ label: `${label}, ${reduced ? 'reduced motion' : 'motion'}`, opts: reduced ? { ...opts, ...REDUCED } : opts, how, ref });
  }
  const awayResults = new Map();
  let ai = 0;
  await Promise.all(Array.from({ length: 4 }, async () => {
    while (ai < awayCases.length) {
      const c = awayCases[ai++];
      const t = await open(c.opts);
      const { page } = t;
      const bad = [];
      try {
        await page.click('#ctaDemo');
        await waitEntries(page, 1);
        await page.waitForTimeout(300);
        if (c.how === 'wheel') { await page.mouse.move(640, 400); await page.mouse.wheel(0, -1400); }
        else if (c.how === 'key') await page.keyboard.press('End');
        else if (c.how === 'touch') { const cdp = await t.ctx.newCDPSession(page); await cdp.send('Input.synthesizeScrollGesture', { x: 195, y: 300, yDistance: 1400, speed: 4000, gestureSourceType: 'touch' }); }
        else await page.click('header nav a[href="#evidence"]');
        await page.waitForTimeout(1500);
        const where = () => page.evaluate(sel => {
          const seen = id => { const e = document.getElementById(id); if (!e || e.closest('[hidden]')) return false; const r = e.getBoundingClientRect(); return r.height > 0 && r.bottom > 0 && r.top < innerHeight; };
          const a = document.activeElement;
          return { ref: document.querySelector(sel).getBoundingClientRect().top, flow: seen('flow'), outcome: seen('guideOutcome'), focus: a === document.body ? 'BODY' : a.id || a.getAttribute('href') || a.tagName, playing: document.getElementById('guideAuto').getAttribute('aria-pressed') };
        }, c.ref);
        const a = await where();
        const focusBefore = a.focus;
        await page.waitForSelector('#guideDone:not([hidden])', { timeout: 60000 });
        await page.waitForTimeout(1500);
        const b = await where();
        if ((await logCount(page)) !== 7) bad.push(`journey did not finish (${await logCount(page)} steps)`);
        if (Math.abs(b.ref - a.ref) >= 4) bad.push(`${c.ref} moved ${Math.round(a.ref)} → ${Math.round(b.ref)}`);
        if (b.flow || b.outcome) bad.push(`pulled back: diagram ${b.flow}, outcome ${b.outcome}`);
        // The end does not touch focus, except to keep it from being lost with
        // the Pause it was on: then it moves to the outcome, without scrolling.
        // (On a phone the dock hides once the demo is out of view, so focus was
        // already on the page body before the end.)
        const okFocus = b.focus === focusBefore || (b.focus === 'guideOutcome' && ['guideAuto', 'dockNext'].includes(focusBefore));
        if (!okFocus) bad.push(`focus ${focusBefore} → ${b.focus}`);
        if (a.playing !== 'true') bad.push('autoplay stopped by leaving');
        t.focusTrail = `${focusBefore} → ${b.focus}`;
        // Coming back is explicit: on the phone the dock offers the result.
        if (c.opts === PHONE || c.opts.isMobile) {
          await page.evaluate(() => document.querySelector('#flow').scrollIntoView({ block: 'start', behavior: 'instant' }));
          await page.waitForTimeout(500);
          const dock = await page.evaluate(() => document.body.classList.contains('dock-on') && /result|resultado/i.test(document.getElementById('dockNext').textContent));
          if (!dock) bad.push('back at the diagram, the dock does not offer the result');
          else {
            await page.click('#dockNext');
            await page.waitForTimeout(1200);
            const m = await page.evaluate(GEOMETRY);
            if (!(m.outcomeFull && m.focus === 'guideOutcome')) bad.push(`"See the result" → outcome framed ${m.outcomeFull}, focus ${m.focus}`);
          }
        } else {
          await page.evaluate(() => document.querySelector('.demo-grid').scrollIntoView({ block: 'start', behavior: 'instant' }));
          await page.waitForTimeout(500);
          if (!(await page.evaluate(() => { const r = document.querySelector('#guideOutcome .oc-grid').getBoundingClientRect(); return r.height > 0 && r.top < innerHeight && r.bottom > 0; }))) bad.push('back at the demo, the outcome is not there to read');
        }
      } catch (e) { bad.push('exception: ' + e.message.split('\n')[0]); }
      awayResults.set(c.label, { bad, t, focus: t.focusTrail });
      await t.ctx.close();
    }
  }));
  for (const c of awayCases) {
    const { bad, t } = awayResults.get(c.label);
    check(`autoplay after the visitor leaves (${c.label}): plays to the end without pulling the page back or taking focus; the result is reached by an explicit action`, bad.length === 0, bad.join(' | ') || `focus ${awayResults.get(c.label).focus}`);
    clean(`r4 away ${c.label}`, t);
  }

  // Tab during the last step: the focus the visitor chose is kept at the end.
  {
    // With motion, so the seventh step is still animating when Tab is pressed.
    const t = await open();
    const { page } = t;
    await page.click('#ctaDemo');
    await page.waitForFunction(() => document.documentElement.dataset.busy === '1' && document.querySelectorAll('#log .entry').length === 6, null, { polling: 5, timeout: 60000 });
    await page.keyboard.press('Tab');
    const chosen = await page.evaluate(() => { const a = document.activeElement; a.dataset.r4 = '1'; return { id: a.id || a.tagName, during: document.documentElement.dataset.busy === '1' && document.querySelectorAll('#log .entry').length === 6 }; });
    if (!chosen.during) throw new Error('Tab was not pressed during the last step');
    await page.waitForSelector('#guideDone:not([hidden])', { timeout: 30000 });
    await page.waitForTimeout(800);
    const kept = await page.evaluate(() => document.activeElement.dataset.r4 === '1');
    check('Tab while the last step plays: the focus the visitor moved is kept at the end', kept, `chosen ${chosen.id} during step 7, now ${await page.evaluate(() => document.activeElement.id || document.activeElement.tagName)}`);
    clean('r4 tab', t);
    await t.ctx.close();
  }

  // TASK-010 offline: with no configured feed the evidence section is unchanged.
  const s = await open(REDUCED);
  const { page } = s;
  // The feed adapter stays off; the panel shows "Not available" or, once generated, only the static receipts index.
  const slot = await txt(page, '#testnet');
  check('Testnet section with no feed: "Not available" or the static receipts index, never feed records', (/Not available/.test(slot) || /Stellar Testnet only/.test(slot)) && (await page.locator('#testnet table').count()) === 0);
  clean('r3 evidence', s);
  await s.ctx.close();
});

// TASK-010 R2: the C-01 reader in a real browser, over a simulated delivery
// (Playwright routes on the loopback origin; nothing is written to disk).
// It is not distributed: on the built artifact only its absence is checked.
await run('reader', async () => {
  if (ROOT) {
    const gone = [];
    for (const p of ['js/adapters/feed-reader.js', 'data/contracts/mandate.testnet.feed.v1.schema.json', 'public/testnet/current.json']) {
      const r = await fetch(BASE + p);
      if (r.status !== 404) gone.push(`${p} → ${r.status}`);
    }
    check('artifact: the inactive reader, the schema and any evidence directory are absent (404)', gone.length === 0, gone.join(', '));
    return;
  }
  const { createHash } = await import('node:crypto');
  const official = readFileSync(new URL('../fixtures/task-007/public.feed.v1.json', import.meta.url));
  const fixture = readFileSync(new URL('../fixtures/task-007/feed.public.complete.fixture.json', import.meta.url));
  const digest = b => createHash('sha256').update(b).digest('hex');
  const pointer = (b, over = {}) => { const f = JSON.parse(b.toString('utf8')); const d = digest(b); return JSON.stringify({ schema: 'mandate.testnet.feed-pointer/v1', feed: `feeds/feed.v1.${d}.json`, sha256: d, bytes: b.length, feed_kind: f.feed_kind, projection: f.projection, generated_at: f.generated_at, ...over }, null, 2) + '\n'; };
  const DIR = BASE + 'public/testnet/';
  async function attempt(label, files, opts = {}) {
    const ctx = await browser.newContext(DESKTOP);
    const seen = [];
    await ctx.route('**/*', route => {
      const u = route.request().url();
      if (!u.startsWith(BASE)) return route.abort();
      if (!u.startsWith(DIR)) return route.continue();
      seen.push(u.slice(DIR.length));
      const e = files[u.slice(DIR.length)];
      if (e === 'hang') return; // never answered
      if (e?.redirect) return route.fulfill({ status: 302, headers: { location: e.redirect } });
      if (e == null) return route.fulfill({ status: 404, body: 'not found' });
      return route.fulfill({ status: 200, contentType: 'application/json', body: e });
    });
    const page = await ctx.newPage();
    await page.goto(BASE, { waitUntil: 'networkidle' });
    const r = await page.evaluate(async opts => {
      const m = await import('./js/adapters/feed-reader.js');
      const x = await import('./js/adapters/external.js');
      const s = await m.loadFeedSchema();
      if (s.status !== 'ok') return { schema: s };
      const res = await m.readPublishedFeed({ schema: s.schema, timeoutMs: 1500, ...opts });
      const v = res.status === 'ok' ? x.evaluateExternal(res.feed, { schema: s.schema }) : null;
      return { status: res.status, reason: res.reason, detail: res.detail, kind: res.feed?.feed_kind, external: v && { status: v.status, displayable: v.displayable.length, publicDisplay: v.publicDisplay }, notAvailable: /Not available/.test(document.querySelector('#testnet').textContent) };
    }, opts);
    await ctx.close();
    return { ...r, seen };
  }
  const ok = await attempt('ok', { 'current.json': pointer(official), [`feeds/feed.v1.${digest(official)}.json`]: official });
  check('Chrome: reads the official public file through the pointer (once), validates it; the page still displays nothing', ok.status === 'ok' && ok.kind === 'empty' && ok.external?.status === 'empty' && ok.external.displayable === 0 && ok.external.publicDisplay === false && ok.notAvailable && ok.seen.join() === `current.json,feeds/feed.v1.${digest(official)}.json`, JSON.stringify(ok));
  const crlf = Buffer.from(official.toString('utf8').replace(/\n/g, '\r\n'));
  const c = await attempt('crlf', { 'current.json': pointer(official), [`feeds/feed.v1.${digest(official)}.json`]: crlf });
  check('Chrome: a CRLF copy under the original pointer is refused on its raw size', c.status === 'unavailable' && c.reason === 'size-mismatch', JSON.stringify(c));
  const rd = await attempt('redirect', { 'current.json': { redirect: DIR + 'other.json' }, 'other.json': pointer(official) });
  // Chrome reports a refused redirect as a plain network TypeError, so the reason is the generic one.
  check('Chrome: a redirected pointer is refused (redirect: "error"); its target is never requested', rd.status === 'unavailable' && ['redirect-refused', 'transport-failed'].includes(rd.reason) && !rd.seen.includes('other.json'), JSON.stringify(rd));
  const t0 = Date.now();
  const h = await attempt('hang', { 'current.json': 'hang' });
  check('Chrome: a pointer that never arrives times out', h.status === 'unavailable' && h.reason === 'timeout' && Date.now() - t0 < 15000, JSON.stringify(h));
  const fx = await attempt('fixture', { 'current.json': pointer(fixture), [`feeds/feed.v1.${digest(fixture)}.json`]: fixture });
  check('Chrome: a fixture feed is refused and its object never requested', fx.status === 'unavailable' && fx.reason === 'fixture-refused' && fx.seen.join() === 'current.json', JSON.stringify(fx));
  const meta = await attempt('meta', { 'current.json': pointer(official, { generated_at: '2026-01-01T00:00:00Z' }), [`feeds/feed.v1.${digest(official)}.json`]: official });
  check('Chrome: a pointer whose generated_at differs from the feed is refused', meta.status === 'unavailable' && meta.reason === 'metadata-mismatch' && meta.detail === 'generated_at', JSON.stringify(meta));
  const xo = await attempt('cross', {}, { pointerUrl: 'https://elsewhere.example/public/testnet/current.json' });
  check('Chrome: a pointer on another origin is refused without a request', xo.status === 'unavailable' && xo.reason === 'origin-refused' && xo.seen.length === 0, JSON.stringify(xo));
});

// TASK-010 R2: the include list covers everything the page actually loads.
await run('dist', async () => {
  const listed = new Set(parseIncludeList(readFileSync(INCLUDE_LIST, 'utf8')).entries.map(e => e.path));
  // The reader section loads the reader, the schema and simulated delivery files on purpose.
  const outside = [...REQUESTED].filter(p => !listed.has(p) && !READER_ONLY.some(r => p === r || p.startsWith('public/testnet/'))).sort();
  check(`every file the page requested during the suite is in the distribution include list (${REQUESTED.size} distinct)`, REQUESTED.size > 0 && outside.length === 0, outside.join(', '));
});

await browser.close();
await server.close();
const failed = results.filter(r => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);
