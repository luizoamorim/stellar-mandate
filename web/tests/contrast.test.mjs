// M4: text colour tokens against every surface they are drawn on.
// The browser suite measures rendered elements; this test guards the tokens.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const css = readFileSync(new URL('../style.css', import.meta.url), 'utf8');
const root = css.slice(css.indexOf(':root{'), css.indexOf('}', css.indexOf(':root{')));
const token = name => root.match(new RegExp(`--${name}:(#[0-9a-f]{6}(?:[0-9a-f]{2})?)`, 'i'))[1];

const rgb = h => h.slice(1).match(/../g).map(x => parseInt(x, 16));
const blend = (top, under) => { const [r, g, b] = rgb(top.slice(0, 7)); const a = top.length === 9 ? parseInt(top.slice(7), 16) / 255 : 1; const u = rgb(under); return '#' + [r, g, b].map((v, i) => Math.round(v * a + u[i] * (1 - a)).toString(16).padStart(2, '0')).join(''); };
const lum = h => rgb(h).map(v => v / 255).map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

const bg = token('bg');
const surfaces = {
  bg, 'bg-1': token('bg-1'), 'bg-2': token('bg-2'), 'bg-3': token('bg-3'),
  'ticket rejected': '#140c0d', 'diagram box': '#0f0f15', 'diagram box lit': '#13121a', 'diagram glow': '#15131d',
  'callout': '#121118', 'confirm/inflight': '#1a150a', 'header': blend('#07070ad9', bg), 'simbar': '#110e18',
  'deny tint': blend(token('deny-bg'), bg), 'ok tint': blend(token('ok-bg'), bg), 'wait tint': blend(token('wait-bg'), bg),
};

test('small-text tokens reach 4.5:1 on every surface', () => {
  const failures = [];
  for (const t of ['mute', 'soft', 'ink-2', 'ink', 'ok', 'deny', 'wait', 'nova', 'nova-2', 'ember'])
    for (const [name, s] of Object.entries(surfaces)) {
      const k = ratio(token(t), s);
      if (k < 4.5) failures.push(`--${t} on ${name}: ${k.toFixed(2)}`);
    }
  assert.deepEqual(failures, []);
});

test('muted text stays visibly quieter than secondary text', () => {
  assert.ok(ratio(token('mute'), bg) < ratio(token('soft'), bg));
});
