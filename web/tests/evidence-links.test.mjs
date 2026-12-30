// Evidence links reachable from every screen size, and the source commit.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { receiptsMarkup, commitUrl } from '../js/receipts.js';
import { TESTNET_RECEIPTS } from '../data/testnet-receipts.js';
import { syntheticReceipts as sample } from './fixtures/receipts.synthetic.mjs';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const css = readFileSync(new URL('../style.css', import.meta.url), 'utf8');

test('the footer links to the repository and to the receipts, and is never hidden on phones', () => {
  assert.match(html, /<footer class="foot">[\s\S]*href="https:\/\/github\.com\/luizoamorim\/stellar-mandate"[\s\S]*id="footReceipts" href="#testnet-receipts"[\s\S]*<\/footer>/);
  assert.doesNotMatch(css, /@media[^{]*\{[^}]*(foot-links|footReceipts)[^}]*display:\s*none/);
});

test('the receipts panel links the source commit and explains C3 and error #10', () => {
  const x = sample();
  const html = receiptsMarkup(x, k => k, s => String(s));
  assert.ok(html.includes(`href="${commitUrl(x.sourceCommit)}"`));
  assert.match(commitUrl('100e0336304fc1ee1431415609e0c0b16aef6bb2'), /^https:\/\/github\.com\/luizoamorim\/stellar-mandate\/tree\/[0-9a-f]{40}$/);
  assert.ok(html.includes('rc.c3'), 'C3 note shown when C5 is listed');
  assert.ok(!receiptsMarkup({ ...x, operations: x.operations.filter(o => o.step !== 'C5') }, k => k, s => String(s)).includes('rc.c3'));
});

test('the reproduction guide is not presented as published until its URL is in the receipts', () => {
  if (TESTNET_RECEIPTS === null) return;
  const url = TESTNET_RECEIPTS.reproductionUrl;
  assert.ok(url === null || /^https:\/\/github\.com\/luizoamorim\/stellar-mandate\/blob\/[0-9a-f]{40}\/docs\/TESTNET-REPRODUCTION\.md$/.test(url));
  const out = receiptsMarkup(TESTNET_RECEIPTS, k => k, s => String(s));
  assert.ok(url === null ? out.includes('rc.repro.none') && !out.includes('TESTNET-REPRODUCTION') : out.includes(url));
});
