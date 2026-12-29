// TASK-010 R2: deterministic distribution by explicit include list
// (tools/dist-include.txt, tools/dist.mjs, tools/serve-dist.mjs).
// Builds go to temporary directories; the artifact is served on 127.0.0.1 only.
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync, mkdirSync, copyFileSync, symlinkSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { createHash } from 'node:crypto';
import { build, inspect, parseIncludeList, pathProblems, privacyHits, listTree, tar, WEB_ROOT, INCLUDE_LIST, FORMAT } from '../tools/dist.mjs';
import { serveDist } from '../tools/serve-dist.mjs';

const sha = b => createHash('sha256').update(b).digest('hex');
const LIST = readFileSync(INCLUDE_LIST, 'utf8');
const made = [];
const tmp = label => { const d = mkdtempSync(join(tmpdir(), `mandate-${label}-`)); made.push(d); return d; };
after(() => { for (const d of made) rmSync(d, { recursive: true, force: true }); });

// The 21 files admitted by the final review ("Distribuição e commit").
const APPROVED = [
  'index.html', 'style.css', 'mark.svg', 'manrope.ttf', 'OFL.txt', 'nova.jpg', 'ember.jpg', 'tests.txt',
  'js/app.js', 'js/engine.js', 'js/evidence.js', 'js/flow.js', 'js/i18n.js',
  'js/adapters/external.js', 'js/adapters/feed-v1.js', 'js/adapters/schema-lite.js', 'js/adapters/testnet-format.js',
  'data/local-tests.js', 'data/testnet-evidence.js',
  // Static Testnet receipts panel.
  'js/receipts.js', 'data/testnet-receipts.js',
].sort();

function untar(buf) {
  const out = [];
  for (let off = 0; off + 512 <= buf.length;) {
    const h = buf.subarray(off, off + 512);
    if (h.every(b => b === 0)) break;
    const name = h.subarray(0, 100).toString('utf8').replace(/\0.*$/s, '');
    const size = parseInt(h.subarray(124, 136).toString('utf8'), 8);
    const meta = { mode: h.subarray(100, 108).toString().replace(/\0.*$/s, ''), uid: parseInt(h.subarray(108, 116).toString(), 8), mtime: parseInt(h.subarray(136, 148).toString(), 8), type: String.fromCharCode(h[156]), magic: h.subarray(257, 263).toString() };
    let sum = 0;
    for (let i = 0; i < 512; i++) sum += i >= 148 && i < 156 ? 0x20 : h[i];
    meta.checksumOk = sum === parseInt(h.subarray(148, 156).toString(), 8);
    out.push({ name, bytes: buf.subarray(off + 512, off + 512 + size), ...meta });
    off += 512 + Math.ceil(size / 512) * 512;
  }
  return out;
}

test('the include list is exactly the 21 approved files, and the source tree passes every rule', () => {
  const { entries, errors } = parseIncludeList(LIST);
  assert.deepEqual(errors, []);
  assert.deepEqual(entries.map(e => e.path).sort(), APPROVED);
  const r = inspect();
  assert.deepEqual(r.errors, []);
  assert.equal(r.files.size, 21);
});

test('two builds are byte-identical; the artifact holds exactly the listed files, unchanged', () => {
  const a = build({ out: join(tmp('a'), 'dist') });
  const b = build({ out: join(tmp('b'), 'dist') });
  for (const f of ['SHA256SUMS', 'inventory.json', 'mandate-site.tar', 'mandate-site.tar.sha256']) assert.equal(sha(readFileSync(join(a.out, f))), sha(readFileSync(join(b.out, f))), f);
  assert.deepEqual(listTree(join(a.out, 'site')), APPROVED);
  assert.deepEqual(listTree(a.out), [...APPROVED.map(p => 'site/' + p), 'SHA256SUMS', 'inventory.json', 'mandate-site.tar', 'mandate-site.tar.sha256'].sort());
  const inv = JSON.parse(readFileSync(join(a.out, 'inventory.json'), 'utf8'));
  assert.equal(inv.format, FORMAT);
  assert.equal(inv.file_count, 21);
  assert.equal(inv.include_list_sha256, sha(Buffer.from(LIST)));
  const sums = readFileSync(join(a.out, 'SHA256SUMS'), 'utf8');
  assert.equal(inv.sha256sums_sha256, sha(Buffer.from(sums)));
  assert.equal(sums.trim().split('\n').length, 21);
  for (const f of inv.files) {
    const src = readFileSync(join(WEB_ROOT, f.path));
    const out = readFileSync(join(a.out, 'site', f.path));
    assert.ok(src.equals(out), f.path);
    assert.equal(f.sha256, sha(src));
    assert.equal(f.bytes, src.length);
    assert.ok(sums.includes(`${f.sha256}  ${f.path}\n`), f.path);
  }
  assert.equal(inv.total_bytes, inv.files.reduce((n, f) => n + f.bytes, 0));
  // No absolute path or timestamp leaks into the build metadata.
  for (const f of ['SHA256SUMS', 'inventory.json']) assert.deepEqual(privacyHits(readFileSync(join(a.out, f), 'utf8')), [], f);
  assert.doesNotMatch(readFileSync(join(a.out, 'inventory.json'), 'utf8'), /20\d\d-\d\d-\d\dT/);
});

test('the archive is a plain ustar of the same 21 files with fixed metadata', () => {
  const { out, inventory } = build({ out: join(tmp('t'), 'dist') });
  const archive = readFileSync(join(out, 'mandate-site.tar'));
  assert.equal(sha(archive), inventory.archive.sha256);
  assert.equal(readFileSync(join(out, 'mandate-site.tar.sha256'), 'utf8'), `${inventory.archive.sha256}  mandate-site.tar\n`);
  assert.equal(archive.length % 10240, 0);
  const entries = untar(archive);
  assert.deepEqual(entries.map(e => e.name), APPROVED.map(p => 'mandate-site/' + p));
  for (const e of entries) {
    assert.ok(e.checksumOk, e.name);
    assert.deepEqual([e.mode, e.uid, e.mtime, e.type, e.magic], ['0000644', 0, 0, '0', 'ustar\0'], e.name);
    assert.ok(e.bytes.equals(readFileSync(join(WEB_ROOT, e.name.slice('mandate-site/'.length)))), e.name);
  }
  assert.throws(() => tar([{ name: 'x'.repeat(101), bytes: Buffer.alloc(0) }]), /too long/);
});

test('nothing from development, tests, fixtures, docs or private areas reaches the artifact', () => {
  const { out } = build({ out: join(tmp('x'), 'dist') });
  const files = listTree(join(out, 'site'));
  for (const f of files) {
    assert.doesNotMatch(f, /(^|\/)\./, f);
    assert.doesNotMatch(f, /^(node_modules|tests|tools|docs|dist|public)\//, f);
    assert.doesNotMatch(f, /fixture|package(-lock)?\.json|\.log$|\.md$|\.mjs$|contracts\/|feed-reader|agents\.png/, f);
  }
  // Present in the source tree, absent from the artifact.
  for (const p of ['package.json', 'package-lock.json', '.gitignore', 'agents.png', 'js/adapters/feed-reader.js', 'data/contracts/mandate.testnet.feed.v1.schema.json', 'tests/engine.test.mjs', 'tools/dist.mjs']) {
    assert.ok(existsSync(join(WEB_ROOT, p)), `${p} exists in the source`);
    assert.ok(!existsSync(join(out, 'site', p)), `${p} is not distributed`);
  }
  // The licence of the distributed font travels with it.
  assert.match(readFileSync(join(out, 'site', 'OFL.txt'), 'utf8'), /SIL OPEN FONT LICENSE/i);
  // The public transcript and every comment shipped are free of private markers.
  for (const f of files.filter(p => /\.(html|css|js|svg|txt)$/.test(p))) assert.deepEqual(privacyHits(readFileSync(join(out, 'site', f), 'utf8')), [], f);
});

test('served on loopback as a plain static host: the 21 files answer, everything else is 404', async () => {
  const { out } = build({ out: join(tmp('s'), 'dist') });
  const s = await serveDist({ root: join(out, 'site') });
  try {
    assert.match(s.url, /^http:\/\/127\.0\.0\.1:\d+\/$/);
    for (const p of APPROVED) {
      const r = await fetch(s.url + p, { redirect: 'error' });
      assert.equal(r.status, 200, p);
      assert.ok(Buffer.from(await r.arrayBuffer()).equals(readFileSync(join(WEB_ROOT, p))), p);
    }
    const home = await fetch(s.url, { redirect: 'error' });
    assert.equal(home.status, 200);
    assert.match(await home.text(), /<html/);
    for (const p of ['package.json', 'package-lock.json', '.gitignore', 'node_modules/playwright-core/package.json', 'tests/engine.test.mjs',
      'tests/fixtures/task-007/feed.fixture.json', 'tests/browser/run.mjs', 'tools/dist.mjs', 'tools/dist-include.txt', 'docs/TASK-009-demo-experience.md',
      'data/contracts/mandate.testnet.feed.v1.schema.json', 'js/adapters/feed-reader.js', 'public/testnet/current.json', 'agents.png',
      'js/', 'data', '%2e%2e/package.json', '..%2fpackage.json', 'js/%2e%2e/%2e%2e/package.json', 'SHA256SUMS', 'inventory.json', 'mandate-site.tar']) {
      const r = await fetch(s.url + p, { redirect: 'error' });
      assert.equal(r.status, 404, p);
      await r.arrayBuffer();
    }
  } finally {
    await s.close();
  }
});

// A scratch copy of the 19 sources, to break one rule at a time.
function scratchTree() {
  const root = tmp('src');
  for (const p of APPROVED) {
    mkdirSync(dirname(join(root, p)), { recursive: true });
    copyFileSync(join(WEB_ROOT, p), join(root, p));
  }
  return root;
}
function refusedBuild(root, listText, pattern, label) {
  const out = join(tmp('r'), 'dist');
  assert.throws(() => build({ root, out, listText }), e => pattern.test(e.message), label);
  assert.ok(!existsSync(out), `${label}: nothing written`);
}

test('the build refuses denied paths, missing files, symlinks and unknown roles, writing nothing', () => {
  const root = scratchTree();
  const extra = (line, setup) => { setup?.(); return LIST + line + '\n'; };
  const cases = [
    ['hidden file', '.gitignore license', () => writeFileSync(join(root, '.gitignore'), 'x\n'), /hidden/],
    ['test file', 'tests/engine.test.mjs module', null, /denied area tests/],
    ['fixture', 'data/feed.fixture.js module', () => writeFileSync(join(root, 'data/feed.fixture.js'), ''), /fixture/],
    ['npm manifest', 'package.json module', () => writeFileSync(join(root, 'package.json'), '{}'), /npm manifest/],
    ['node_modules', 'node_modules/x/index.js module', null, /denied area node_modules/],
    ['log', 'run.log transcript', () => writeFileSync(join(root, 'run.log'), ''), /development or private/],
    ['report', 'REPORT.md transcript', () => writeFileSync(join(root, 'REPORT.md'), ''), /development or private/],
    ['schema contract', 'data/contracts/s.js module', null, /schema contract/],
    ['inactive reader', 'js/adapters/feed-reader.js module', null, /delivery reader/],
    ['evidence directory', 'public/testnet/current.json module', null, /denied area public/],
    ['missing', 'js/missing.js module', null, /missing/],
    ['wrong role type', 'mark.svg module', null, /listed twice|not allowed/],
    ['unknown role', 'extra.js script', () => writeFileSync(join(root, 'extra.js'), ''), /unknown role/],
    ['traversal', '../outside.js module', null, /plain relative/],
    ['symlink', 'link.js module', () => symlinkSync(join(root, 'js/app.js'), join(root, 'link.js')), /symbolic link/],
  ];
  for (const [label, line, setup, pattern] of cases) refusedBuild(root, extra(line, setup), pattern, label);
  assert.deepEqual(pathProblems('js/app.js', 'module'), []);
});

test('the build refuses an incomplete list, an unreachable file and private markers', () => {
  // A listed module imports a file that is not listed.
  let root = scratchTree();
  writeFileSync(join(root, 'js/flow.js'), readFileSync(join(root, 'js/flow.js'), 'utf8') + "\nimport './secret.js';\n");
  refusedBuild(root, LIST, /references js\/secret\.js, which is not in the include list/, 'unlisted import');
  root = scratchTree();
  writeFileSync(join(root, 'js/flow.js'), readFileSync(join(root, 'js/flow.js'), 'utf8') + "\nconst u = new URL('../data/contracts/x.json', import.meta.url);\n");
  refusedBuild(root, LIST, /references data\/contracts\/x\.json/, 'unlisted new URL');
  root = scratchTree();
  writeFileSync(join(root, 'js/flow.js'), readFileSync(join(root, 'js/flow.js'), 'utf8') + "\nconst m = await import(name);\n");
  refusedBuild(root, LIST, /computed import/, 'computed import');
  // Dropping a needed file from the list.
  root = scratchTree();
  refusedBuild(root, LIST.replace(/^js\/flow\.js.*$/m, ''), /references js\/flow\.js/, 'dropped module');
  // A listed file nothing references.
  root = scratchTree();
  writeFileSync(join(root, 'orphan.js'), '');
  refusedBuild(root, LIST + 'orphan.js module\n', /orphan\.js: listed but not reachable/, 'orphan');
  // Private markers in a shipped file.
  for (const [label, text] of [['home path', '// see /Users/someone/project'], ['linux home', '// /home/someone/x'], ['e-mail', '// mail person@example.org'],
    ['scratch', '// copied from the scratchpad'], ['downloads', '// saved in Downloads'], ['seed', `// ${'S' + 'A'.repeat(55)}`], ['key', '// -----BEGIN PRIVATE KEY-----']]) {
    root = scratchTree();
    writeFileSync(join(root, 'tests.txt'), readFileSync(join(root, 'tests.txt'), 'utf8') + text + '\n');
    refusedBuild(root, LIST, /private marker/, label);
  }
});

test('the output directory is only replaced when it holds an earlier build', () => {
  const base = tmp('o');
  const out = join(base, 'dist');
  mkdirSync(out);
  writeFileSync(join(out, 'keep.txt'), 'not a build');
  assert.throws(() => build({ out }), /refusing to overwrite/);
  assert.ok(existsSync(join(out, 'keep.txt')));
  rmSync(join(out, 'keep.txt'));
  build({ out });
  build({ out }); // an earlier build is replaced
  assert.deepEqual(listTree(join(out, 'site')), APPROVED);
  assert.throws(() => build({ out: WEB_ROOT }), /contains the sources/);
  assert.throws(() => build({ out: dirname(WEB_ROOT.replace(/\/$/, '')) }), /contains the sources/);
});
