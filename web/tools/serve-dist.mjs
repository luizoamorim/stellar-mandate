// Serves a built distribution (default web/dist/site) on loopback only, as a
// plain static host would: files that exist are served, everything else is
// 404. No directory listing, no redirects, no hidden files.
//
//   npm run serve:dist                → http://127.0.0.1:8090/
//   node tools/serve-dist.mjs --root <dir> --port <n>
import { createServer } from 'node:http';
import { readFile, lstat } from 'node:fs/promises';
import { realpathSync } from 'node:fs';
import { extname, join, resolve, sep } from 'node:path';
import { pathToFileURL } from 'node:url';
import { WEB_ROOT } from './dist.mjs';

const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.jpg': 'image/jpeg',
  '.png': 'image/png',
  '.ttf': 'font/ttf',
  '.txt': 'text/plain; charset=utf-8',
  '.json': 'application/json',
};

export async function serveDist({ root = resolve(WEB_ROOT, 'dist/site'), port = 0 } = {}) {
  let base;
  try { base = realpathSync(root); } catch { throw new Error(`no built site at ${root}: run npm run dist first`); }
  const server = createServer(async (req, res) => {
    const notFound = () => res.writeHead(404, { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' }).end('not found');
    try {
      if (req.method !== 'GET' && req.method !== 'HEAD') return res.writeHead(405).end();
      let path = decodeURIComponent(new URL(req.url, 'http://127.0.0.1').pathname);
      if (path === '/') path = '/index.html';
      if (path.split('/').some(s => s.startsWith('.'))) return notFound();
      const file = join(base, ...path.split('/').filter(Boolean));
      if (!file.startsWith(base + sep)) return notFound();
      const st = await lstat(file);
      if (!st.isFile()) return notFound();
      const body = await readFile(file);
      res.writeHead(200, { 'content-type': TYPES[extname(file)] || 'application/octet-stream', 'content-length': body.length, 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' });
      res.end(req.method === 'HEAD' ? undefined : body);
    } catch {
      notFound();
    }
  });
  await new Promise((ok, ko) => { server.once('error', ko); server.listen(port, '127.0.0.1', ok); });
  const { address, port: p } = server.address();
  if (address !== '127.0.0.1') throw new Error('loopback only');
  return { url: `http://127.0.0.1:${p}/`, close: () => new Promise(r => server.close(r)) };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const args = process.argv.slice(2);
  const val = n => { const i = args.indexOf(n); return i >= 0 ? args[i + 1] : null; };
  const s = await serveDist({ root: val('--root') ? resolve(val('--root')) : undefined, port: Number(val('--port') ?? 8090) }).catch(e => { console.error(e.message); process.exit(1); });
  console.log(`serving the distribution on ${s.url} (loopback only; Ctrl+C to stop)`);
}
