# TASK-011 (web) — Reproducible distribution of the Mandate site

The site is a static page with no build step. Its distributable artifact is made by **copying an explicit include list**: nothing outside the list can reach it. Serving the repository root, or `web/` as a whole, is never a distribution. `npm start` (Python `http.server` on `web/`) is a development server and exposes `tests/`, `node_modules/` and `package*.json` by direct path.

## Four separate layers

| Layer | Where | In the repository | In the artifact |
|---|---|---|---|
| Site source | `web/index.html`, `style.css`, images, font and licence, `tests.txt`, `js/**`, `data/*.js` | yes | only the 19 listed files |
| Development dependencies | `web/package.json`, `web/package-lock.json` (one pinned dev dependency, `playwright-core`); `node_modules/` is installed locally and ignored | manifests yes, `node_modules/` no | no |
| Tests, fixtures and tooling | `web/tests/**` (unit suites, browser suite, TASK-007 synthetic fixtures and C-01 delivery vectors), `web/tools/**` (packaging), `web/data/contracts/` (reviewed schema copy, inactive), `web/js/adapters/feed-reader.js` (delivery reader, inactive) | yes | no |
| Distributable artifact | `web/dist/` (generated, ignored by git) | no | — |

## The include list

`web/tools/dist-include.txt`, one `path role` pair per line:

| Directory | Files |
|---|---|
| root | `index.html`, `style.css`, `mark.svg`, `manrope.ttf`, `OFL.txt`, `nova.jpg`, `ember.jpg`, `tests.txt` |
| `js/` | `app.js`, `engine.js`, `evidence.js`, `flow.js`, `i18n.js` |
| `js/adapters/` | `external.js`, `feed-v1.js`, `schema-lite.js`, `testnet-format.js` |
| `data/` | `local-tests.js`, `testnet-evidence.js` |

- `OFL.txt` is the SIL Open Font License of `manrope.ttf` and travels with it.
- `tests.txt` is the public transcript of the local Rust run, linked from the page. It is not the `tests/` directory.
- `agents.png` is tracked source art but not loaded by the page, so it is not distributed.

## Rules the build enforces

`web/tools/dist.mjs` refuses to build, and writes nothing, when any rule breaks:

1. **Listed paths.** Each must be a plain relative path to a regular file inside `web/`: not a symlink, not hidden, with a type allowed for its role (`page` .html, `style` .css, `image`, `font`, `license`/`transcript` .txt, `module` .js).
2. **Denied areas**, even if listed: `node_modules/`, `tests/`, `tools/`, `docs/`, `dist/`, `public/` (evidence directories), `package*.json`, anything with “fixture” in its path, `contracts/` (the schema is inactive in this distribution), `feed-reader.js` (inactive), logs, Markdown, maps, keys and similar development or private files, and directories of captures, screenshots, reports or logs.
3. **Reference closure.** Every local reference must resolve to a listed file: `src`/`href` in the page, `url()`/`@import` in the stylesheet, static and literal dynamic imports, `new URL(..., import.meta.url)` and `fetch('...')` in modules. A computed `import()` is refused because it cannot be checked. Every listed file must be reachable from `index.html`, except the font licence.
4. **Private markers.** Shipped text files must not contain home or temporary paths, scratch or downloads folders, e-mail addresses, private keys or Stellar secret seeds.

Files are copied byte for byte. The build metadata holds no timestamp and no absolute path.

## Output

```
web/dist/
  site/                    the 19 files, at their relative paths (the web root to serve)
  SHA256SUMS               "sha256  path", sorted (shasum -a 256 -c, from site/)
  inventory.json           format mandate.web-dist/v1: path, role, bytes, sha256 per file,
                           include-list digest, SHA256SUMS digest, archive digest
  mandate-site.tar         POSIX ustar, files under mandate-site/, sorted,
                           mode 0644, uid/gid 0, mtime 0, 10240-byte records
  mandate-site.tar.sha256
```

Two builds from the same sources are byte-identical. An existing output directory is replaced only if it holds an earlier build (`inventory.json` of the same format). Otherwise the build refuses it, and also refuses a directory that contains the sources.

## Commands

```sh
cd web
npm run dist                                   # build web/dist/
(cd dist/site && shasum -a 256 -c ../SHA256SUMS)
shasum -a 256 dist/mandate-site.tar            # equals inventory.json → archive.sha256
npm run serve:dist                             # http://127.0.0.1:8090/ — loopback only
npm run test:browser:dist                      # build, then the whole browser suite on the artifact
node --test tests/dist.test.mjs                # packaging tests (temporary directories only)
```

`tools/serve-dist.mjs` serves a built `site/` as a plain static host on `127.0.0.1`. Existing files get 200; everything else gets 404, including hidden paths, directories and traversal. It never lists directories or redirects.

The browser suite takes `--root <dir>` to run against any built site with that server. At the end it checks that every file any page requested during the run is on the include list.

## Tests

`web/tests/dist.test.mjs` covers:
- the list is exactly the 19 approved files, and the source tree passes every rule;
- two builds are byte-identical, and the site holds exactly those files, unchanged;
- the archive is a valid ustar with fixed metadata;
- nothing from development, tests, fixtures, docs or private areas is present, and `OFL.txt` is;
- served on loopback, the 19 files answer and the probe paths return 404;
- each rule refuses a scratch copy that breaks it (hidden file, test, fixture, manifest, `node_modules`, log, report, contract, reader, evidence directory, missing file, wrong type, unknown role, traversal, symlink, unlisted import, unlisted `new URL`, computed import, dropped module, orphan, and seven private markers), writing nothing;
- an output directory is replaced only if it holds an earlier build.

Probe paths: `package*.json`, `.gitignore`, `node_modules/…`, `tests/…`, `tools/…`, `docs/…`, the schema, the reader, `public/testnet/current.json`, `agents.png`, directories, encoded traversal, and the build metadata.

## Activating the Testnet reader later

That is not part of this distribution. It needs a coordination decision, plus these list changes, reviewed together:
- add `js/adapters/feed-reader.js`;
- add the reviewed schema (`data/contracts/…`, lifting that denial explicitly);
- map the producer's delivery directory to `public/testnet/` in the artifact.

See [`TASK-010-delivery-reader.md`](TASK-010-delivery-reader.md).
