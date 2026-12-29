// Deterministic packaging of the distributable site (TASK-010 R2).
//
// Source of truth: tools/dist-include.txt, an explicit include list. Nothing
// else is ever copied. The build refuses to run when:
//   - a listed path is missing, not a regular file, a symlink, outside web/,
//     hidden, or falls under a denied area (node_modules, tests, fixtures,
//     tools, docs, dist, public evidence directories, package*.json, logs,
//     markdown, schema contracts) or has a type the site does not serve;
//   - a listed page, stylesheet or module references a local file that is not
//     listed (static imports, new URL(..., import.meta.url), fetch, src/href,
//     url()), or a listed file is not reachable from index.html (except the
//     font licence);
//   - a listed text file contains a private marker (home paths, e-mail
//     addresses, local scratch paths, private keys or Stellar secret seeds).
//
// Output (no timestamps, no absolute paths, sorted, so two builds of the same
// sources are byte-identical):
//   <out>/site/...                 the 21 files, byte-identical to the sources
//   <out>/SHA256SUMS               "sha256  path" per file (shasum -a 256 -c, run in site/)
//   <out>/inventory.json           path, role, bytes and SHA-256 of every file
//   <out>/mandate-site.tar         ustar archive, mtime 0, uid/gid 0, mode 0644
//   <out>/mandate-site.tar.sha256
import { createHash } from 'node:crypto';
import { lstatSync, mkdirSync, readFileSync, readdirSync, realpathSync, rmSync, writeFileSync, existsSync } from 'node:fs';
import { dirname, join, resolve, sep, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

export const WEB_ROOT = fileURLToPath(new URL('../', import.meta.url));
export const INCLUDE_LIST = fileURLToPath(new URL('./dist-include.txt', import.meta.url));
export const FORMAT = 'mandate.web-dist/v1';
export const TAR_ROOT = 'mandate-site';

const ROLE_TYPES = {
  page: ['.html'],
  style: ['.css'],
  image: ['.svg', '.jpg', '.png'],
  font: ['.ttf'],
  license: ['.txt'],
  transcript: ['.txt'],
  module: ['.js'],
};
const TEXT = new Set(['.html', '.css', '.js', '.svg', '.txt']);
const DENIED_TOP = new Set(['node_modules', 'tests', 'test', 'tools', 'docs', 'dist', 'out', 'public', 'infra', 'scripts', 'src', 'target']);
const DENIED_PATTERNS = [
  [/(^|\/)package(-lock)?\.json$/, 'npm manifest'],
  [/fixture/i, 'fixture'],
  [/(^|\/)contracts\//, 'schema contract (inactive in this distribution)'],
  [/\.(log|md|map|mjs|sha256|tmp|bak|orig|env|pem|key)$/i, 'development or private file type'],
  [/(^|\/)(captures?|screens?|screenshots?|reports?|logs?)\//i, 'captures, reports or logs'],
  [/feed-reader\.js$/, 'delivery reader (inactive in this round)'],
];
export const PRIVATE_PATTERNS = [
  [/\/Users\/[^\s/]/, 'macOS home path'],
  [/\/home\/[a-z_][^\s/]*\//, 'Linux home path'],
  [/(^|[\s'"`(])~\/[A-Za-z]/, 'home-relative path'],
  [/\/private\/(tmp|var)\//, 'local temporary path'],
  [/scratchpad/i, 'local scratch area'],
  [/\bDownloads\b/, 'local downloads folder'],
  [/[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/, 'e-mail address'],
  [/-----BEGIN [A-Z ]*PRIVATE KEY-----/, 'private key'],
  [/\bS[A-Z2-7]{55}\b/, 'Stellar secret seed'],
];

const ext = p => (p.match(/\.[^./]+$/) || [''])[0].toLowerCase();
const sha256 = b => createHash('sha256').update(b).digest('hex');
const byPath = (a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0);

export function parseIncludeList(text) {
  const entries = [];
  const errors = [];
  text.split('\n').forEach((line, i) => {
    const l = line.replace(/#.*$/, '').trim();
    if (!l) return;
    const parts = l.split(/\s+/);
    if (parts.length !== 2) { errors.push(`line ${i + 1}: expected "path role"`); return; }
    const [path, role] = parts;
    if (!ROLE_TYPES[role]) errors.push(`${path}: unknown role ${role}`);
    if (entries.some(e => e.path === path)) errors.push(`${path}: listed twice`);
    entries.push({ path, role });
  });
  return { entries, errors };
}

export function pathProblems(path, role) {
  const p = [];
  if (!path || path.startsWith('/') || path.includes('\\') || path.split('/').some(s => s === '' || s === '.' || s === '..')) return ['not a plain relative path'];
  const segs = path.split('/');
  if (segs.some(s => s.startsWith('.'))) p.push('hidden file or directory');
  if (DENIED_TOP.has(segs[0])) p.push(`denied area ${segs[0]}/`);
  for (const [re, why] of DENIED_PATTERNS) if (re.test(path)) p.push(why);
  if (role && ROLE_TYPES[role] && !ROLE_TYPES[role].includes(ext(path))) p.push(`type ${ext(path) || '(none)'} not allowed for role ${role}`);
  return p;
}

export function privacyHits(text) {
  return PRIVATE_PATTERNS.filter(([re]) => re.test(text)).map(([, why]) => why);
}

const LOCAL = ref => !(ref === '' || ref.startsWith('#') || /^[a-z][a-z0-9+.-]*:/i.test(ref));
export function references(path, text) {
  const found = [];
  const add = r => { if (r.startsWith('//')) found.push({ external: r }); else if (LOCAL(r)) found.push({ ref: r }); };
  const e = ext(path);
  if (e === '.html') {
    for (const m of text.matchAll(/\s(?:src|href)\s*=\s*(?:"([^"]*)"|'([^']*)')/gi)) add(m[1] ?? m[2]);
  } else if (e === '.css') {
    for (const m of text.matchAll(/url\(\s*(['"]?)([^'")]+)\1\s*\)/g)) add(m[2]);
    for (const m of text.matchAll(/@import\s+(['"])([^'"]+)\1/g)) add(m[2]);
  } else if (e === '.js') {
    for (const m of text.matchAll(/\b(?:import|export)\s[^'";]*?\bfrom\s*(['"])([^'"]+)\1/g)) add(m[2]);
    for (const m of text.matchAll(/\bimport\s*(['"])([^'"]+)\1/g)) add(m[2]);
    for (const m of text.matchAll(/\bimport\s*\(\s*(['"])([^'"]+)\1\s*\)/g)) add(m[2]);
    for (const m of text.matchAll(/new URL\(\s*(['"])([^'"]+)\1\s*,\s*import\.meta\.url/g)) add(m[2]);
    for (const m of text.matchAll(/\bfetch\(\s*(['"])([^'"]+)\1/g)) add(m[2]);
    if (/\bimport\s*\(\s*[^'"\s)]/.test(text)) found.push({ computed: 'import(...)' });
  }
  return found.map(f => {
    if (!f.ref) return f;
    const clean = f.ref.split(/[?#]/)[0];
    const u = new URL(clean, 'file:///site/' + path);
    if (!u.pathname.startsWith('/site/')) return { outside: f.ref };
    return { ref: f.ref, path: decodeURIComponent(u.pathname.slice('/site/'.length)) };
  });
}

// Checks the list against a source tree. Returns { entries, files, errors }.
export function inspect({ root = WEB_ROOT, listText = readFileSync(INCLUDE_LIST, 'utf8') } = {}) {
  const { entries, errors } = parseIncludeList(listText);
  const realRoot = realpathSync(root);
  const files = new Map();
  for (const { path, role } of entries) {
    for (const why of pathProblems(path, role)) errors.push(`${path}: ${why}`);
    const abs = join(realRoot, ...path.split('/'));
    let st;
    try { st = lstatSync(abs); } catch { errors.push(`${path}: missing`); continue; }
    if (st.isSymbolicLink()) { errors.push(`${path}: symbolic link`); continue; }
    if (!st.isFile()) { errors.push(`${path}: not a regular file`); continue; }
    const real = realpathSync(abs);
    if (!real.startsWith(realRoot + sep)) { errors.push(`${path}: outside the web root`); continue; }
    const bytes = readFileSync(real);
    files.set(path, { path, role, bytes });
    if (TEXT.has(ext(path))) {
      let text;
      try { text = new TextDecoder('utf-8', { fatal: true }).decode(bytes); } catch { errors.push(`${path}: not valid UTF-8`); continue; }
      for (const why of privacyHits(text)) errors.push(`${path}: private marker (${why})`);
      files.get(path).text = text;
    }
  }
  if (!files.has('index.html')) errors.push('index.html: not listed');
  // Reference closure and reachability from the page.
  const reached = new Set();
  const queue = files.has('index.html') ? ['index.html'] : [];
  while (queue.length) {
    const p = queue.shift();
    if (reached.has(p)) continue;
    reached.add(p);
    const f = files.get(p);
    if (!f?.text) continue;
    for (const r of references(p, f.text)) {
      if (r.external) errors.push(`${p}: protocol-relative reference ${r.external}`);
      else if (r.outside) errors.push(`${p}: reference outside the site ${r.outside}`);
      else if (r.computed) errors.push(`${p}: computed ${r.computed} cannot be checked`);
      else if (!files.has(r.path)) errors.push(`${p}: references ${r.path}, which is not in the include list`);
      else queue.push(r.path);
    }
  }
  for (const { path, role } of entries) if (files.has(path) && !reached.has(path) && role !== 'license') errors.push(`${path}: listed but not reachable from index.html`);
  return { entries, files, errors };
}

// Minimal POSIX ustar writer: regular files only, fixed metadata.
export function tar(files) {
  const blocks = [];
  const field = (buf, off, len, str) => buf.write(str, off, Math.min(len, Buffer.byteLength(str)), 'utf8');
  const octal = (n, len) => n.toString(8).padStart(len - 1, '0') + '\0';
  for (const { name, bytes } of files) {
    if (Buffer.byteLength(name) > 100) throw new Error(`tar: name too long ${name}`);
    const h = Buffer.alloc(512, 0);
    field(h, 0, 100, name);
    field(h, 100, 8, octal(0o644, 8));
    field(h, 108, 8, octal(0, 8));
    field(h, 116, 8, octal(0, 8));
    field(h, 124, 12, octal(bytes.length, 12));
    field(h, 136, 12, octal(0, 12));
    h.fill(0x20, 148, 156);
    field(h, 156, 1, '0');
    field(h, 257, 6, 'ustar\0');
    field(h, 263, 2, '00');
    let sum = 0;
    for (const b of h) sum += b;
    field(h, 148, 8, sum.toString(8).padStart(6, '0') + '\0 ');
    blocks.push(h, bytes);
    const pad = (512 - (bytes.length % 512)) % 512;
    if (pad) blocks.push(Buffer.alloc(pad, 0));
  }
  blocks.push(Buffer.alloc(1024, 0));
  let out = Buffer.concat(blocks);
  const rec = 10240;
  if (out.length % rec) out = Buffer.concat([out, Buffer.alloc(rec - (out.length % rec), 0)]);
  return out;
}

function prepareOut(out, root) {
  const o = resolve(out);
  const r = realpathSync(root);
  if (r === o || r.startsWith(o + sep)) throw new Error(`refusing to write into ${o}: it contains the sources`);
  if (existsSync(o)) {
    const names = readdirSync(o);
    if (names.length) {
      let inv = null;
      try { inv = JSON.parse(readFileSync(join(o, 'inventory.json'), 'utf8')); } catch {}
      if (inv?.format !== FORMAT) throw new Error(`refusing to overwrite ${o}: not empty and not an earlier build`);
      rmSync(o, { recursive: true, force: true });
    }
  }
  mkdirSync(join(o, 'site'), { recursive: true });
  return o;
}

export function build({ root = WEB_ROOT, out = join(WEB_ROOT, 'dist'), listText } = {}) {
  listText ??= readFileSync(INCLUDE_LIST, 'utf8');
  const { entries, files, errors } = inspect({ root, listText });
  if (errors.length) {
    const e = new Error('distribution refused:\n  ' + errors.join('\n  '));
    e.problems = errors;
    throw e;
  }
  const o = prepareOut(out, root);
  const sorted = [...files.values()].sort(byPath);
  for (const f of sorted) {
    const dest = join(o, 'site', ...f.path.split('/'));
    mkdirSync(dirname(dest), { recursive: true });
    writeFileSync(dest, f.bytes);
  }
  const archive = tar(sorted.map(f => ({ name: `${TAR_ROOT}/${f.path}`, bytes: f.bytes })));
  const sums = sorted.map(f => `${sha256(f.bytes)}  ${f.path}\n`).join('');
  const inventory = {
    format: FORMAT,
    include_list_sha256: sha256(Buffer.from(listText)),
    file_count: sorted.length,
    total_bytes: sorted.reduce((n, f) => n + f.bytes.length, 0),
    files: sorted.map(f => ({ path: f.path, role: f.role, bytes: f.bytes.length, sha256: sha256(f.bytes) })),
    sha256sums_sha256: sha256(Buffer.from(sums)),
    archive: { name: 'mandate-site.tar', root: TAR_ROOT, bytes: archive.length, sha256: sha256(archive) },
  };
  writeFileSync(join(o, 'SHA256SUMS'), sums);
  writeFileSync(join(o, 'inventory.json'), JSON.stringify(inventory, null, 2) + '\n');
  writeFileSync(join(o, 'mandate-site.tar'), archive);
  writeFileSync(join(o, 'mandate-site.tar.sha256'), `${inventory.archive.sha256}  mandate-site.tar\n`);
  return { out: o, inventory, entries };
}

// Every file under a directory, relative, sorted (hidden files included).
export function listTree(dir) {
  const out = [];
  const walk = d => {
    for (const n of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, n.name);
      if (n.isDirectory()) walk(p);
      else out.push(relative(dir, p).split(sep).join('/'));
    }
  };
  walk(dir);
  return out.sort();
}
