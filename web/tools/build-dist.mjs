// Builds the distributable site from tools/dist-include.txt.
//
//   npm run dist                      → web/dist/
//   node tools/build-dist.mjs --out <dir>
//
// See tools/dist.mjs for the rules. Exits non-zero, writing nothing, when the
// list or a listed file breaks a rule.
import { resolve } from 'node:path';
import { build, WEB_ROOT } from './dist.mjs';

const args = process.argv.slice(2);
const i = args.indexOf('--out');
const out = i >= 0 ? resolve(args[i + 1]) : resolve(WEB_ROOT, 'dist');
try {
  const { inventory } = build({ out });
  console.log(`distribution: ${inventory.file_count} files, ${inventory.total_bytes} bytes`);
  for (const f of inventory.files) console.log(`  ${f.sha256}  ${f.bytes.toString().padStart(7)}  ${f.role.padEnd(10)}  ${f.path}`);
  console.log(`include list  ${inventory.include_list_sha256}`);
  console.log(`SHA256SUMS    ${inventory.sha256sums_sha256}`);
  console.log(`archive       ${inventory.archive.sha256}  ${inventory.archive.name} (${inventory.archive.bytes} bytes)`);
  console.log(`written to ${out}/ (site/, SHA256SUMS, inventory.json, ${inventory.archive.name})`);
} catch (e) {
  console.error(e.message);
  process.exit(1);
}
