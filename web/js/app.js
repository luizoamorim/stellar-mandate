// Mandate interactive demo — UI controller.
// State lives in js/engine.js (pure). This file renders it and handles input.
import { apply, initialState, snapshot, runScript, stateVector, openOrder, SCRIPTS, CHECKS, SOURCE } from './engine.js';
import { makeT } from './i18n.js';
import { createFlow } from './flow.js';
import { localTests, testnetEvidence, externalEvidence } from './evidence.js';
import { TESTNET_RECEIPTS } from '../data/testnet-receipts.js';
import { confirmedReceipts, receiptsMarkup, contractUrl, commitUrl, CONTRACTS } from './receipts.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
// Static, reviewer-confirmed Testnet receipts, or null. Never simulation data.
const receipts = confirmedReceipts(TESTNET_RECEIPTS);
const motionQuery = matchMedia('(prefers-reduced-motion: reduce)');
const reduced = () => motionQuery.matches;
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable */ } },
};

const NAMES = { nova: 'Nova', ember: 'Ember' };
const MANDATE_IDS = Object.fromEntries(Object.entries(initialState().mandates).map(([a, m]) => [a, m.id]));
const INITIAL = snapshot(initialState());
const otherAgent = a => (a === 'nova' ? 'ember' : 'nova');

// ---------- language ----------
function detectLang() {
  const q = new URLSearchParams(location.search).get('lang');
  if (q === 'pt' || q === 'en') return q;
  return store.get('mandate.lang') === 'pt' ? 'pt' : 'en';
}
let lang = detectLang();
let t = makeT(lang);
const locale = () => (lang === 'pt' ? 'pt-BR' : 'en-US');
const fmt = n => Number(n).toLocaleString(locale());
const recipientName = to => t('r.' + to);
const agentName = a => NAMES[a] || a;

// ---------- app state ----------
let state = initialState();
const ui = {
  mode: 'guided',
  scenario: 'revocation',
  cursor: 0,
  autoplay: false,
  busy: false,
  agent: 'nova',
  to: 'atlas',
  insp: 'nova',
  error: null,
  errorAgent: null,
  last: null,
  flowEntries: [],
  prob: { mode: 'spender', revoked: false },
  follow: false,
  pendingConfirm: null,
};

const flow = createFlow($('#flow'), {
  t: (...a) => t(...a),
  fmt,
  reducedMotion: reduced,
  getState: () => state,
});

// ---------- session lifecycle ----------
// Every delayed callback (autoplay pauses, the CTA's first step) is registered
// here so a reset, a mode change or a scenario change can cancel it. `session`
// changes on every reset; an operation that started in an older session never
// writes back to the screen.
let session = 0;
let autoRun = 0;
const pending = new Map(); // timeout id -> { resolve, tag }

function later(ms, tag) {
  return new Promise(resolve => {
    const id = setTimeout(() => { pending.delete(id); resolve(true); }, ms);
    pending.set(id, { resolve, tag });
  });
}
function cancelPending(tag) {
  for (const [id, p] of pending) {
    if (tag && p.tag !== tag) continue;
    clearTimeout(id);
    pending.delete(id);
    p.resolve(false);
  }
}
function stopAutoplay() {
  autoRun++;
  ui.autoplay = false;
  cancelPending('auto');
}
function setBusy(on) {
  ui.busy = on;
  document.documentElement.dataset.busy = on ? '1' : '0';
}

// ---------- static text ----------
function applyStatic() {
  document.documentElement.lang = lang === 'pt' ? 'pt-BR' : 'en';
  document.title = t('meta.title');
  $('meta[name=description]').setAttribute('content', t('meta.description'));
  $$('[data-i18n]').forEach(n => (n.textContent = t(n.dataset.i18n)));
  if (receipts) applyReceiptClaims();
  $('#testnetJump').hidden = !receipts;
  // Evidence links that also work on phones, where the top jump link is hidden.
  $('#footReceipts').hidden = !receipts;
  $('#techTestnetRun').hidden = !receipts;
  const commit = $('#footCommit');
  commit.hidden = !receipts;
  if (receipts) {
    commit.href = commitUrl(receipts.sourceCommit);
    commit.textContent = t('foot.commit', { c: receipts.sourceCommit.slice(0, 7) });
  }
  renderTechContracts();
  $$('[data-i18n-aria]').forEach(n => n.setAttribute('aria-label', t(n.dataset.i18nAria)));
  const btn = $('#lang');
  btn.setAttribute('aria-label', t('lang.switch'));
  $$('[data-l]', btn).forEach(s => s.classList.toggle('on', s.dataset.l === lang));
}

// Replaces the "nothing on Testnet" statements once receipts exist.
function applyReceiptClaims() {
  const instances = receipts.contracts.length;
  const keys = ['evidence.lead', 'limits.3', 'footer.note', ...(instances ? ['hero.f4n', 'hero.f4'] : [])];
  for (const key of keys) $$(`[data-i18n="${key}"]`).forEach(n => (n.textContent = t(key + '.live', { n: instances })));
}

function setLang(next) {
  lang = next;
  t = makeT(lang);
  store.set('mandate.lang', lang);
  const url = new URL(location.href);
  if (lang === 'pt') url.searchParams.set('lang', 'pt');
  else url.searchParams.delete('lang');
  history.replaceState(null, '', url);
  applyStatic();
  flow.render();
  renderAll();
  renderStaticEvidence();
}

// ---------- number animation ----------
const shown = new Map();
function setNumber(el, value) {
  const from = shown.has(el) ? shown.get(el) : value;
  shown.set(el, value);
  if (from === value || reduced()) {
    el.textContent = fmt(value);
    return;
  }
  el.classList.remove('bump');
  void el.offsetWidth;
  el.classList.add('bump');
  const start = performance.now();
  const dur = 520;
  const tick = now => {
    const k = Math.min(1, (now - start) / dur);
    const v = Math.round(from + (value - from) * (1 - Math.pow(1 - k, 3)));
    el.textContent = fmt(v);
    if (k < 1 && shown.get(el) === value) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

// ---------- metrics ----------
function renderMetrics() {
  setNumber($('#mHolder'), state.holder);
  setNumber($('#mAllowance'), state.allowance);
  const used = INITIAL.allowance - state.allowance;
  $('#mAllowanceBar').style.width = (state.allowance / INITIAL.allowance) * 100 + '%';
  $('#mAllowanceSub').textContent = t('metric.allowance.sub', { used: fmt(used), total: fmt(INITIAL.allowance) });
  $('#mHolderSub').textContent = t('metric.holder.sub', { n: fmt(state.received.atlas) });
  for (const a of ['nova', 'ember']) {
    const m = state.mandates[a];
    const cap = a === 'nova' ? 'Nova' : 'Ember';
    setNumber($('#m' + cap), m.spent);
    $('#m' + cap + 'Bar').style.width = (m.spent / m.cap) * 100 + '%';
    $('#m' + cap + 'Sub').textContent = t('metric.agent.sub', { spent: fmt(m.spent), cap: fmt(m.cap) });
    const st = $('#m' + cap + 'Status');
    st.textContent = t(m.revoked ? 'status.revoked' : 'status.active');
    st.classList.toggle('neg', m.revoked);
    st.closest('.metric').classList.toggle('revoked', m.revoked);
  }
}

// ---------- guided ----------
const script = () => SCRIPTS[ui.scenario];

function renderGuide() {
  const steps = script();
  const total = steps.length;
  $('#guideProgress').textContent = ui.cursor ? t('guide.progress', { n: ui.cursor, total }) : t('guide.ready');
  $('#stepper').innerHTML = steps
    .map((s, i) => {
      const status = i < ui.cursor - 1 ? 'done' : i === ui.cursor - 1 ? 'current' : 'todo';
      const isDeny = s.key === 'g6r' || s.key === 'g4r';
      return `<li class="${status}${isDeny ? ' deny' : ''}"${status === 'current' ? ' aria-current="step"' : ''}><span class="n">${i + 1}</span><span>${esc(t('guide.step.' + s.key))}</span></li>`;
    })
    .join('');
  const done = ui.cursor >= total;
  if (ui.cursor === 0) {
    $('#guideTitle').textContent = t('guide.intro.title');
    $('#guideBody').textContent = t('guide.intro');
  } else if (done && !ui.busy) {
    $('#guideTitle').textContent = t('guide.done.title');
    $('#guideBody').textContent = t('guide.done.' + ui.scenario);
  } else {
    const s = steps[ui.cursor - 1];
    $('#guideTitle').textContent = `${ui.cursor}. ${t('guide.step.' + s.key)}`;
    $('#guideBody').textContent = t('guide.x.' + s.key);
  }
  const next = $('#guideNext');
  // Controls stay (disabled) while the last step animates, so focus is never
  // dropped mid-step; they give way to the outcome when it is shown.
  const lastStepPlaying = done && ui.busy;
  next.hidden = done && !lastStepPlaying;
  // aria-disabled (not disabled) while an operation animates, so keyboard
  // focus stays on the button between steps.
  next.setAttribute('aria-disabled', String(ui.busy));
  next.textContent = ui.cursor === 0 ? t('guide.btn.start') : lastStepPlaying ? t('guide.btn.' + steps[total - 1].key) : done ? '' : t('guide.btn.' + steps[ui.cursor].key);
  const auto = $('#guideAuto');
  auto.hidden = done && !lastStepPlaying;
  auto.textContent = ui.autoplay ? t('guide.pause') : ui.cursor === 0 ? t('guide.autoplay.start') : t('guide.autoplay');
  auto.setAttribute('aria-pressed', String(ui.autoplay));
  const finished = done && !ui.busy;
  // Once the journey is over, the step list gives way to the outcome.
  $('#guided').classList.toggle('finished', finished);
  $('#guideDone').hidden = !finished;
  $('#guideOutcome').hidden = !finished;
  if (finished) $('#guideOutcome').innerHTML = outcomeHTML(ui.scenario);
  $('#doneAlt').textContent = t(ui.scenario === 'revocation' ? 'guide.btn.control' : 'guide.btn.revocation');
  renderGuideContext();
  renderDock(steps, finished);
  updateDock();
}

// Mobile dock: what just happened and how to continue, while the diagram
// fills the screen.
function renderDock(steps, finished) {
  const total = steps.length;
  const btn = $('#dockNext');
  btn.setAttribute('aria-disabled', String(ui.busy));
  if (finished) {
    $('#dockStep').textContent = `${total}/${total}`;
    $('#dockTitle').textContent = t('dock.done');
    btn.textContent = t('dock.result');
    btn.removeAttribute('aria-label');
    return;
  }
  $('#dockStep').textContent = ui.cursor ? `${ui.cursor}/${total}` : '';
  $('#dockTitle').textContent = ui.cursor ? t('guide.step.' + steps[ui.cursor - 1].key) : t('guide.ready');
  if (ui.autoplay) {
    btn.textContent = t('guide.pause');
    btn.removeAttribute('aria-label');
  } else if (ui.cursor === 0) {
    btn.textContent = t('guide.btn.start');
    btn.removeAttribute('aria-label');
  } else {
    btn.textContent = t('dock.next');
    btn.setAttribute('aria-label', t('guide.btn.' + steps[Math.min(ui.cursor, total - 1)].key));
  }
}

function dockAction() {
  if (ui.cursor >= script().length) {
    showOutcome();
    return;
  }
  if (ui.autoplay) {
    stopAutoplay();
    renderGuide();
    return;
  }
  manualNext();
}

// Bring the final comparison into view (only if it is not already) and
// give it focus, so the result is seen without hunting for it.
function showOutcome() {
  const box = $('#guideOutcome');
  if (box.hidden) return false;
  stopFollowing();
  const r = box.getBoundingClientRect();
  const header = $('header.top').getBoundingClientRect().height;
  if (r.top < header || r.bottom > innerHeight) {
    box.scrollIntoView({ behavior: reduced() ? 'auto' : 'smooth', block: r.height > innerHeight - header ? 'start' : 'center' });
  }
  box.focus({ preventScroll: true });
  return true;
}

// First click: bring the stage (guide + live diagram on desktop, the diagram
// on phones) under the header so the running demo is visible at once.
const narrowQuery = matchMedia('(max-width: 999px)');
const isNarrow = () => narrowQuery.matches;

function stageY() {
  const narrow = isNarrow();
  const target = narrow ? $('.flow-wrap') : $('.demo-grid');
  const header = $('header.top').getBoundingClientRect().height;
  return Math.max(0, Math.round(target.getBoundingClientRect().top + scrollY - header - (narrow ? 8 : 16)));
}
let revealUntil = 0;
// Scrolls the page makes itself; a smooth one that ends on a stale target is
// corrected when it ends. Follow mode stops only on the visitor's own input
// (see bind): scroll anchoring also moves the page and must not stop it.
let ownScrollUntil = 0;
function ownScroll(top, behavior) {
  ownScrollUntil = performance.now() + (behavior === 'smooth' ? 1800 : 250);
  scrollTo({ top, behavior });
}
function revealStage() {
  ui.follow = true;
  revealUntil = reduced() ? 0 : performance.now() + 1000;
  ownScroll(stageY(), reduced() ? 'instant' : 'smooth');
}
// Follow mode: while the guided demo plays after the CTA, content above the
// diagram changes height between steps (narration, the order summary). Keep
// the stage where the visitor is looking until they scroll by themselves.
function keepStage() {
  if (!ui.follow || ui.mode !== 'guided') return;
  const y = stageY();
  // While the first smooth reveal is still moving, retarget it instead of
  // jumping (an instant scroll would not stop the old animation's target).
  const behavior = performance.now() < revealUntil ? 'smooth' : 'instant';
  if (Math.abs(y - scrollY) > 2 || behavior === 'smooth') ownScroll(y, behavior);
}
function stopFollowing() {
  ui.follow = false;
}
// The visitor took over (follow mode off) and the demo (guide and diagram) is
// not where they are looking: less than 120 px of it below the header.
function visitorAway() {
  if (ui.follow) return false;
  const r = $('.demo-grid').getBoundingClientRect();
  const top = $('header.top').getBoundingClientRect().bottom;
  return Math.min(r.bottom, innerHeight) - Math.max(r.top, top) < 120;
}

// Summary of the prepared order and its mandate, kept next to the guide
// button so the judge does not need to scroll to the ticket.
function renderGuideContext() {
  const box = $('#guideCtx');
  const o = state.orders.find(x => x.kind === 'prepared');
  if (ui.mode !== 'guided' || !o) {
    box.hidden = true;
    box.innerHTML = '';
    return;
  }
  const m = state.mandates[o.agent];
  const status = t('orders.s.' + o.status, { step: o.decidedAt, reason: o.reason ? t('rs.' + o.reason) : '' });
  box.hidden = false;
  box.innerHTML = `<p class="field-label">${esc(t('guide.ctx.title'))}</p><ul>
    <li class="ctx-order ${o.agent} s-${o.status}"><span>${esc(t('guide.ctx.order', { order: o.id, step: o.preparedAt, agent: agentName(o.agent), to: recipientName(o.to), amount: fmt(o.amount) }))}</span><b>${esc(status)}</b></li>
    <li class="${m.revoked ? 'ctx-revoked' : 'ctx-active'}"><span>${esc(m.revoked ? t('guide.ctx.revoked', { mandate: m.id, step: m.revokedAt }) : t('guide.ctx.active', { mandate: m.id }))}</span></li>
  </ul>`;
}

// Mobile dock: mirrors the guide button while the demo is on screen but the
// button itself is scrolled away.
const dockSeen = { demo: false, button: false, outcome: false };
function updateDock() {
  const running = ui.cursor < script().length || ui.busy;
  // The dock exists only in the single-column layout (CSS hides it above 999 px).
  const on = isNarrow() && ui.mode === 'guided' && (running ? (ui.follow || dockSeen.demo && !dockSeen.button) : dockSeen.demo && !ui.busy && !dockSeen.outcome);
  document.body.classList.toggle('dock-on', on);
  const dock = $('#dock');
  dock.inert = !on;
  if (on) dock.removeAttribute('aria-hidden');
  else dock.setAttribute('aria-hidden', 'true');
}

async function guideNext() {
  if (ui.busy || ui.mode !== 'guided' || ui.cursor >= script().length) return false;
  const step = script()[ui.cursor];
  ui.cursor++;
  await run(step.action);
  return true;
}

function manualNext() {
  if (ui.autoplay) {
    stopAutoplay();
    renderGuide();
  }
  guideNext();
}

// One autoplay loop at a time: each loop owns an id and exits as soon as a
// newer loop starts or autoplay is stopped (pause, reset, mode, scenario).
async function toggleAutoplay() {
  if (ui.autoplay) {
    stopAutoplay();
    renderGuide();
    return;
  }
  const id = ++autoRun;
  ui.autoplay = true;
  renderGuide();
  while (id === autoRun && ui.mode === 'guided' && ui.cursor < script().length) {
    if (!ui.busy) await guideNext();
    if (id !== autoRun) return;
    if (ui.cursor >= script().length) break;
    if (!(await later(reduced() ? 1400 : 1900, 'auto'))) return;
  }
  if (id === autoRun) {
    ui.autoplay = false;
    renderGuide();
  }
}

// ---------- free mode ----------
const inflightOrder = () => (state.inflight ? state.orders.find(o => o.id === state.inflight) : null);

function renderFree() {
  $$('[data-agent]').forEach(b => {
    const a = b.dataset.agent;
    b.setAttribute('aria-checked', String(ui.agent === a));
    b.tabIndex = ui.agent === a ? 0 : -1;
    const m = state.mandates[a];
    const st = $('.status', b);
    st.textContent = t(m.revoked ? 'status.revoked' : 'status.active');
    st.classList.toggle('neg', m.revoked);
  });
  $$('[data-to]').forEach(b => {
    b.setAttribute('aria-checked', String(ui.to === b.dataset.to));
    b.tabIndex = ui.to === b.dataset.to ? 0 : -1;
  });
  $$('[data-revoke]').forEach(b => {
    const a = b.dataset.revoke;
    const r = state.mandates[a].revoked;
    b.disabled = r;
    b.setAttribute('aria-disabled', String(ui.busy && !r));
    b.textContent = r ? t('free.revoked', { agent: agentName(a) }) : t('free.revoke', { agent: agentName(a) });
  });
  const elig = $('#atlasEligible');
  elig.checked = state.eligible.atlas;
  elig.setAttribute('aria-disabled', String(ui.busy));
  $('#atlasEligibleState').textContent = t(state.eligible.atlas ? 'free.eligible' : 'free.suspended');
  $('#atlasEligibleState').classList.toggle('neg', !state.eligible.atlas);

  // An order left in flight by the guided journey (step 5) keeps a way out:
  // issuer compliance can decide it here, exactly once.
  const o = inflightOrder();
  const box = $('#freeInflight');
  box.hidden = !o;
  if (o) {
    $('#freeInflightText').textContent = t('free.inflight', { order: o.id, agent: agentName(o.agent), to: recipientName(o.to), amount: fmt(o.amount) });
    $('[data-decide]', box).setAttribute('aria-disabled', String(ui.busy));
  }
  $('#freeTransfer').disabled = !!o;
  $('#freeTransfer').setAttribute('aria-disabled', String(ui.busy));
  $('#freePrepare').disabled = !!openOrder(state, ui.agent);
  $('#freePrepare').setAttribute('aria-disabled', String(ui.busy));
  const errEl = $('#freeError');
  errEl.textContent = ui.error ? errorText(ui.error) : '';
  $('#amount').setAttribute('aria-invalid', String(ui.error === 'amount'));
}

function errorText(code) {
  const key = { amount: 'error.amount', openOrder: 'error.openOrder', inflight: 'error.inflight', notPresentable: 'error.notPresentable' }[code] || 'error.generic';
  return t(key, { agent: agentName(ui.errorAgent || ui.agent), order: state.inflight || '' });
}

function freeAction(type) {
  if (ui.busy) return;
  const amount = Number($('#amount').value);
  const to = ui.to;
  ui.errorAgent = ui.agent;
  run({ type, agent: ui.agent, amount, to }).then(r => {
    if (r && r.error === 'amount') $('#amount').focus();
  });
}

// ---------- orders ----------
function renderOrders() {
  const list = state.orders.filter(o => o.kind === 'prepared');
  const box = $('#orders');
  if (!list.length) {
    box.innerHTML = `<p class="empty">${esc(t('orders.empty'))}</p>`;
    return;
  }
  box.innerHTML = list
    .slice()
    .reverse()
    .map(o => {
      const m = state.mandates[o.agent];
      const warn = m.revoked && m.revokedAt > o.preparedAt && (o.status === 'prepared' || o.status === 'submitted' || o.reason === 'revoked');
      const status = t('orders.s.' + o.status, { step: o.decidedAt, reason: o.reason ? t('rs.' + o.reason) : '' });
      const canPresent = ui.mode === 'free' && o.status === 'prepared' && !ui.busy;
      const canDecide = ui.mode === 'free' && o.status === 'submitted' && o.id === state.inflight && !ui.busy;
      return `<article class="ticket ${o.agent} s-${o.status}">
        <div class="ticket-top"><span class="mono">${esc(t('orders.label'))} · ${esc(o.id)}</span><span class="chip sim">${esc(t('orders.tag'))}</span></div>
        <p class="ticket-terms"><img src="${o.agent}.jpg" alt="" width="20" height="20">${esc(t('orders.terms', { agent: agentName(o.agent), to: recipientName(o.to), amount: fmt(o.amount) }))}</p>
        <p class="ticket-meta mono">${esc(t('orders.meta', { mandate: o.mandate, seq: o.seq, step: o.preparedAt }))}</p>
        ${warn ? `<p class="ticket-warn">${esc(t('orders.warn'))}</p>` : ''}
        <div class="ticket-foot"><span class="ticket-status">${esc(status)}</span>${canPresent ? `<button type="button" class="btn ghost small" data-present="${esc(o.id)}">${esc(t('orders.present'))}</button>` : ''}${canDecide ? `<button type="button" class="btn ghost small" data-decide>${esc(t('orders.decide'))}</button>` : ''}</div>
      </article>`;
    })
    .join('');
}

// ---------- decision trace ----------
function checkText(c) {
  const d = { ...c.data };
  if (d.agent) d.agent = agentName(d.agent);
  if (d.to) d.to = recipientName(d.to);
  if (d.payee) d.payee = recipientName(d.payee);
  for (const k of ['amount', 'holder', 'allowance', 'spent', 'cap', 'after']) if (d[k] !== undefined) d[k] = fmt(d[k]);
  const base = 'ck.' + c.node + '.' + c.key;
  const hasVariants = t(base + '.ok') !== base + '.ok';
  return t(hasVariants ? base + (c.ok ? '.ok' : '.fail') : base, d);
}

function entryParams(e) {
  return {
    agent: agentName(e.agent),
    amount: e.amount !== undefined ? fmt(e.amount) : '',
    to: e.to ? recipientName(e.to) : '',
    order: e.orderId,
    mandate: e.mandate,
    seq: e.seq,
  };
}

function entryTitle(e) {
  const key = e.action === 'eligibility' ? (e.eligible ? 'log.a.reinstate' : 'log.a.suspend') : 'log.a.' + e.action;
  return t(key, entryParams(e));
}

// Statements about the other mandate come from the snapshot stored with the
// event, so the history stays true to the moment it describes.
function entrySummary(e) {
  if (e.decision === 'approved' || e.decision === 'rejected') {
    let text = t('reason.' + e.reason);
    if (e.reason === 'revoked') {
      const other = otherAgent(e.agent);
      const revokedAt = e.checks?.find(c => c.node === 'compliance' && c.key === 'active')?.data.revokedAt;
      const otherRevoked = e.before.mandates[other].status === 'revoked';
      text = t('reason.revoked', { mandate: e.mandate, step: revokedAt }) + ' ' + t(otherRevoked ? 'reason.other.revoked' : 'reason.other.active', { other: MANDATE_IDS[other], agent: agentName(other) });
    }
    return text + (e.decision === 'rejected' ? ' ' + t('unchanged') : '');
  }
  if (e.action === 'revoke') {
    const other = otherAgent(e.agent);
    const both = e.after.mandates[other].status === 'revoked';
    return t(both ? 'record.revoke.both' : 'record.revoke', { ...entryParams(e), other: MANDATE_IDS[other], otherAgent: agentName(other) });
  }
  return t('record.' + e.reason, entryParams(e));
}

function renderTrace() {
  const e = ui.last;
  const dec = $('#decision');
  const list = $('#trace');
  if (!e) {
    dec.className = 'decision idle';
    dec.innerHTML = `<p>${esc(t('trace.idle'))}</p>`;
    list.innerHTML = '';
    return;
  }
  const nodeName = e.node ? t('node.' + e.node) : '';
  dec.className = 'decision ' + e.decision;
  dec.innerHTML = `<div class="d-head"><span class="pill ${e.decision}">${esc(t('decision.' + e.decision))}</span>${
    e.decision === 'rejected' ? `<span class="d-at">${esc(t('decision.at', { node: nodeName }))}</span>` : ''
  }<span class="mono dim">#${e.step}</span></div><p class="d-title">${esc(entryTitle(e))}</p><p class="d-body">${esc(entrySummary(e))}</p>`;
  if (!e.checks) {
    list.innerHTML = '';
    return;
  }
  const done = new Map(e.checks.map(c => [c.node + '.' + c.key, c]));
  list.innerHTML = CHECKS.map(([node, key], i) => {
    const c = done.get(node + '.' + key);
    const cls = !c ? 'skip' : c.ok ? 'ok' : 'deny';
    const mark = !c ? '–' : c.ok ? '✓' : '✕';
    return `<li class="${cls}" style="--i:${i}"><span class="mk" aria-hidden="true">${mark}</span><div><p class="c-name"><span class="c-node">${esc(t('node.' + node))}</span>${esc(t('cn.' + node + '.' + key))}</p><p class="c-text">${esc(c ? checkText(c) : t('trace.skipped'))}</p></div></li>`;
  }).join('');
}

// ---------- flow specs ----------
function flowSpec(e) {
  const p = entryParams(e);
  const deny = r => t('callout.deny', { reason: t('rs.' + r) });
  switch (e.action) {
    case 'transfer':
    case 'present': {
      const hops = [[e.agent, 'gateway'], ['gateway', 'token']];
      if (e.node === 'token') return { hops, color: e.agent, at: 'token', outcome: 'deny', label: deny(e.reason) };
      hops.push(['token', 'compliance']);
      if (e.decision === 'rejected') return { hops, color: e.agent, at: 'compliance', outcome: 'deny', label: deny(e.reason) };
      hops.push(['compliance', 'token'], ['token', 'recipient']);
      return { hops, color: e.agent, at: 'recipient', outcome: 'ok', label: t('callout.ok', p) };
    }
    case 'submit':
      return { hops: [[e.agent, 'gateway'], ['gateway', 'token']], color: e.agent, at: 'token', outcome: 'wait', label: t('callout.wait') };
    case 'decide': {
      const prev = ui.flowEntries.at(-2);
      const keep = prev && prev.action === 'submit' && prev.orderId === e.orderId;
      const lead = keep ? [] : [[e.agent, 'gateway'], ['gateway', 'token']];
      if (e.node === 'token') return { hops: lead, keep, color: e.agent, at: 'token', outcome: 'deny', label: deny(e.reason) };
      const hops = [...lead, ['token', 'compliance']];
      if (e.decision === 'rejected') return { hops, keep, color: e.agent, at: 'compliance', outcome: 'deny', label: deny(e.reason) };
      hops.push(['compliance', 'token'], ['token', 'recipient']);
      return { hops, keep, color: e.agent, at: 'recipient', outcome: 'ok', label: t('callout.ok', p) };
    }
    case 'prepare':
      return { hops: [], color: e.agent, at: e.agent, outcome: 'wait', label: t('callout.prepared', p) };
    case 'revoke':
      return { hops: [['holder', 'compliance']], color: 'deny', at: 'compliance', outcome: 'deny', label: t('callout.revoked', p), extra: [[e.agent, 'deny']] };
    case 'hold':
      return { hops: [], color: 'nova', at: 'holder', outcome: 'idle', label: t('callout.hold') };
    case 'eligibility':
      return { hops: [], color: 'nova', at: 'token', outcome: e.eligible ? 'ok' : 'deny', label: t(e.eligible ? 'callout.reinstate' : 'callout.suspend', p) };
  }
  return { hops: [] };
}

// In manual guided mode, keep Next under the pointer when content above it
// (the order summary, the narration) changes height between steps.
function holdGuideNext(origin, render) {
  const btn = $('#guideNext');
  const box = btn && !btn.hidden ? btn.getBoundingClientRect() : null;
  // Only a manual step taken while Next is on screen; never during autoplay or follow mode,
  // so a visitor who scrolled away is never pulled back.
  const watch = origin === 'guided' && !ui.follow && !ui.autoplay && box && box.top >= 0 && box.bottom <= innerHeight;
  const before = watch ? box.top : 0;
  render();
  if (!watch || btn.hidden) return;
  const delta = btn.getBoundingClientRect().top - before;
  if (Math.abs(delta) > 1) window.scrollBy({ top: delta, behavior: 'instant' });
}

// ---------- run an action ----------
async function run(action) {
  if (ui.busy) return { error: 'busy' };
  const r = apply(state, action);
  if (r.error) {
    ui.error = r.error;
    renderFree();
    return r;
  }
  const mine = session;
  const focused = document.activeElement;
  const origin = focusOrigin(focused);
  // Whether this step was played by autoplay (a manual advance stops autoplay first).
  const byAutoplay = ui.autoplay;
  ui.error = null;
  setBusy(true);
  state = r.state;
  ui.last = r.entry;
  ui.flowEntries.push(r.entry);
  holdGuideNext(origin, () => {
    renderGuide();
    renderFree();
    renderOrders();
    keepStage();
  });
  await flow.play({ ...flowSpec(r.entry), relabel: () => flowSpec(r.entry).label });
  if (mine !== session) return r; // reset meanwhile: the new session already rendered
  setBusy(false);
  holdGuideNext(origin, () => {
    renderAll();
    keepStage();
  });
  keepFocus(focused, origin, byAutoplay);
  return r;
}

// Where focus was when an operation started. Computed before rendering,
// because rendering can replace that node (ticket buttons are rebuilt).
function focusOrigin(el) {
  if (!el || el === document.body) return null;
  if (el.matches('[data-present], [data-decide]')) return 'result';
  if (el.closest('#guided')) return 'guided';
  if (el.closest('#dock')) return 'dock';
  if (el.closest('#free')) return 'free';
  if (el.closest('.orders, #demo')) return 'result';
  return null;
}

// If the control that started an operation disappeared or became disabled,
// move focus to the result or to the control that continues the task.
function keepFocus(prev, origin, byAutoplay = false) {
  if (!origin) return;
  const usable = el => el && el.isConnected && !el.disabled && !el.closest('[hidden], [inert]') && el.getClientRects().length > 0;
  const finished = (origin === 'guided' || origin === 'dock') && ui.cursor >= script().length;
  const active = document.activeElement;
  // The visitor moved focus somewhere else meanwhile (Tab, a link): keep it.
  const moved = active && active !== document.body && active !== prev && usable(active);
  if (!finished) {
    if (usable(prev) || moved) return;
  } else {
    if (moved) return;
    const box = $('#guideOutcome');
    // Autoplay finished while the visitor was elsewhere (they scrolled, pressed
    // End, followed a link): do not pull the page back. The outcome takes focus
    // without scrolling, only so focus is not lost with the hidden Pause; it is
    // read where the demo is, and Tab continues from there.
    if (byAutoplay && visitorAway()) {
      if (!usable(prev) && !box.hidden) box.focus({ preventScroll: true });
      return;
    }
    // The journey just finished from the guide panel or the dock, with the
    // visitor watching: the outcome is the next thing to read.
    if (showOutcome()) return;
  }
  const where = {
    guided: ['#guideNext', '#doneAlt'],
    dock: ['#dockNext', '#guideNext', '#doneAlt'],
    free: ['[data-revoke]:not(:disabled)', '#freeTransfer:not(:disabled)'],
    result: [],
  }[origin];
  const target = [...where, '#decision'].map(sel => $(sel)).find(usable) || $('#decision');
  target.focus({ preventScroll: origin === 'dock' });
}

function resetSession() {
  session++;
  ui.follow = false;
  stopAutoplay();
  cancelPending();
  closeConfirm();
  state = initialState();
  ui.cursor = 0;
  ui.last = null;
  ui.error = null;
  ui.flowEntries = [];
  setBusy(false);
  flow.clear();
  renderAll();
}

// ---------- mode / scenario ----------
function setMode(mode, { force = false } = {}) {
  if (mode === ui.mode && !force) return;
  if (mode === 'guided' && state.log.length && !force) {
    askConfirm(() => setMode('guided', { force: true }));
    return;
  }
  stopAutoplay();
  cancelPending();
  stopFollowing();
  ui.mode = mode;
  if (mode === 'guided') resetSession();
  else renderAll();
}

function setScenario(s) {
  if (s === ui.scenario) return;
  ui.scenario = s;
  resetSession();
}

function askConfirm(onYes) {
  ui.pendingConfirm = onYes;
  $('#confirmBar').hidden = false;
  $('#confirmYes').focus();
}
function closeConfirm() {
  ui.pendingConfirm = null;
  $('#confirmBar').hidden = true;
}

function renderModes() {
  $$('[data-mode]').forEach(b => b.setAttribute('aria-checked', String(b.dataset.mode === ui.mode)));
  $$('[data-scenario]').forEach(b => b.setAttribute('aria-checked', String(b.dataset.scenario === ui.scenario)));
  $('#scenarioSeg').hidden = ui.mode !== 'guided';
  $('#guided').hidden = ui.mode !== 'guided';
  $('#free').hidden = ui.mode !== 'free';
}

// ---------- inspector ----------
function renderInspector() {
  const a = ui.insp;
  const m = state.mandates[a];
  $$('[data-insp]').forEach(b => {
    const on = b.dataset.insp === a;
    b.setAttribute('aria-selected', String(on));
    b.tabIndex = on ? 0 : -1;
  });
  $('#inspPanel').setAttribute('aria-labelledby', 'tab-' + a);
  const order = openOrder(state, a);
  const rows = [
    ['insp.id', `<span class="mono">${m.id}</span>`],
    ['insp.principal', esc(t('insp.principal.v'))],
    ['insp.agent', `<img src="${a}.jpg" alt="" width="20" height="20">${esc(t('insp.agent.v', { agent: agentName(a) }))}`],
    ['insp.recipient', esc(recipientName(m.payee))],
    ['insp.cap', `${fmt(m.cap)} RWA`],
    ['insp.consumed', `${fmt(m.spent)} RWA`],
    ['insp.remaining', `<b>${fmt(m.cap - m.spent)} RWA</b><span class="meter"><i style="width:${((m.cap - m.spent) / m.cap) * 100}%"></i></span>`],
    ['insp.status', `<span class="pill ${m.revoked ? 'rejected' : 'approved'}">${esc(t(m.revoked ? 'status.revoked' : 'status.active'))}</span>${m.revoked ? `<small>${esc(t('insp.revokedAt', { step: m.revokedAt }))}</small>` : ''}`],
    ['insp.seq', `<span class="mono">${esc(t('insp.seq.v', { seq: m.seq }))}</span>`],
    ['insp.order', order ? `<span class="mono">${order.id}</span> · ${esc(t('orders.s.' + order.status))}` : esc(t('insp.none'))],
  ];
  $('#inspFields').className = 'fields ' + a;
  $('#inspFields').innerHTML = rows.map(([k, v]) => `<div><dt>${esc(t(k))}</dt><dd>${v}</dd></div>`).join('');
}

// ---------- evidence: log + diff ----------
const METRICS = [
  ['m.holder', s => fmt(s.holder)],
  ['m.allowance', s => fmt(s.allowance)],
  ['m.received', s => fmt(s.received.atlas)],
  ['m.novaSpent', s => fmt(s.mandates.nova.spent)],
  ['m.emberSpent', s => fmt(s.mandates.ember.spent)],
  ['m.novaSeq', s => s.mandates.nova.seq],
  ['m.emberSeq', s => s.mandates.ember.seq],
  ['m.novaStatus', s => t('status.' + s.mandates.nova.status)],
  ['m.emberStatus', s => t('status.' + s.mandates.ember.status)],
];

function diffRows(before, after, onlyChanged) {
  return METRICS.map(([k, f]) => [k, f(before), f(after)]).filter(r => !onlyChanged || r[1] !== r[2]);
}

// Entries are immutable, so only new ones are added; a full rebuild happens
// on reset or language change and keeps expanded entries open.
let logView = { lang: null, session: -1, count: 0 };
function renderLog() {
  const log = state.log;
  const list = $('#log');
  $('#logCount').textContent = log.length ? t('log.count', { n: log.length }) : '';
  $('#export').disabled = !log.length;
  if (!log.length) {
    list.innerHTML = `<li class="empty">${esc(t('log.empty'))}</li>`;
  } else if (logView.lang === lang && logView.session === session && logView.count > 0 && logView.count <= log.length) {
    const added = log.slice(logView.count).reverse();
    if (added.length) list.insertAdjacentHTML('afterbegin', added.map(entryHTML).join(''));
  } else {
    const open = new Set($$('details[open]', list).map(d => d.dataset.step));
    list.innerHTML = log.slice().reverse().map(entryHTML).join('');
    for (const d of $$('details', list)) if (open.has(d.dataset.step)) d.open = true;
  }
  logView = { lang, session, count: log.length };
}

function entryHTML(e) {
      const changes = diffRows(e.before, e.after, true);
      const reasonShort = e.decision === 'approved' || e.decision === 'rejected' ? t('rs.' + e.reason) : '';
      return `<li class="entry ${e.decision}"><details data-step="${e.step}">
        <summary><span class="mono dim">#${e.step}</span><span class="e-title">${esc(entryTitle(e))}</span><span class="pill ${e.decision}">${esc(t('decision.' + e.decision))}</span>${reasonShort && e.decision === 'rejected' ? `<span class="e-reason">${esc(reasonShort)}</span>` : ''}</summary>
        <div class="e-body">
          <p>${esc(entrySummary(e))}</p>
          <p class="field-label">${esc(t('log.changes'))}</p>
          ${changes.length ? `<table class="table mini"><tbody>${changes.map(([k, b, a]) => `<tr><th>${esc(t(k))}</th><td>${esc(b)}</td><td class="arrow">→</td><td><b>${esc(a)}</b></td></tr>`).join('')}</tbody></table>` : `<p class="dim">${esc(t('log.none'))}</p>`}
          ${e.checks ? `<p class="field-label">${esc(t('log.checks'))}</p><ul class="mini-checks">${e.checks.map(c => `<li class="${c.ok ? 'ok' : 'deny'}">${c.ok ? '✓' : '✕'} ${esc(t('cn.' + c.node + '.' + c.key))}</li>`).join('')}</ul>` : ''}
        </div></details></li>`;
}

function renderDiff() {
  const now = snapshot(state);
  $('#diff').innerHTML = `<thead><tr><th>${esc(t('diff.metric'))}</th><th>${esc(t('diff.start'))}</th><th>${esc(t('diff.now'))}</th></tr></thead><tbody>${diffRows(INITIAL, now, false)
    .map(([k, b, a]) => `<tr class="${b !== a ? 'changed' : ''}"><th>${esc(t(k))}</th><td>${esc(b)}</td><td>${esc(a)}</td></tr>`)
    .join('')}</tbody>`;
}

// ---------- evidence: comparison, tests, testnet ----------
const BRANCHES = (() => {
  const out = {};
  for (const name of ['revocation', 'control']) {
    const s = runScript(name);
    const decide = s.log.find(e => e.action === 'decide');
    out[name] = { state: s, vector: stateVector(s), ember: decide.decision, nova: s.log.at(-1).decision };
  }
  return out;
})();

// The two scripted journeys side by side: 850/250 with revocation, 800/200
// without. Values come from the browser model (BRANCHES).
function outcomeHTML(current) {
  const card = name => {
    const b = BRANCHES[name];
    const here = current === name;
    const pill = `<span class="pill ${b.ember === 'approved' ? 'approved' : 'rejected'}">${esc(t(b.ember === 'approved' ? 'cmp.accepted' : 'cmp.rejected'))}</span>`;
    return `<div class="oc ${name}${here ? ' current' : ''}">
      <p class="oc-label">${esc(t('cmp.' + name))}${here ? `<span class="oc-here">${esc(t('outcome.current'))}</span>` : ''}</p>
      <div class="oc-nums"><p><b>${fmt(b.vector[0])}</b><span>${esc(t('outcome.holder'))}</span></p><p><b>${fmt(b.vector[2])}</b><span>${esc(t('outcome.allowance'))}</span></p></div>
      <p class="oc-order"><span>${esc(t('outcome.order'))}</span>${pill}</p>
    </div>`;
  };
  return `<p class="oc-title">${esc(t('outcome.title'))}</p><div class="oc-grid">${card('revocation')}<span class="oc-vs" aria-hidden="true">vs</span>${card('control')}</div><p class="oc-delta">${esc(t('outcome.delta'))}</p>`;
}

function renderCompare() {
  $('#cmpOutcome').innerHTML = outcomeHTML(null);
  const rust = localTests().journey;
  const cols = ['revocation', 'control'];
  const match = c => BRANCHES[c].vector.every((v, i) => v === rust[c][i]);
  const dec = d => `<span class="pill ${d === 'approved' ? 'approved' : 'rejected'}">${esc(t(d === 'approved' ? 'cmp.accepted' : 'cmp.rejected'))}</span>`;
  const rows = [
    ['cmp.emberOrder', c => dec(BRANCHES[c].ember)],
    ['cmp.novaOrder', c => dec(BRANCHES[c].nova)],
    ['m.holder', c => fmt(BRANCHES[c].vector[0])],
    ['m.allowance', c => fmt(BRANCHES[c].vector[2])],
    ['m.received', c => fmt(BRANCHES[c].vector[1])],
    ['m.novaSpent', c => fmt(BRANCHES[c].vector[3])],
    ['m.emberSpent', c => fmt(BRANCHES[c].vector[4])],
    ['m.novaSeq', c => BRANCHES[c].vector[5]],
    ['m.emberSeq', c => BRANCHES[c].vector[6]],
  ];
  $('#compare').innerHTML = `<thead><tr><th>${esc(t('diff.metric'))}</th>${cols.map(c => `<th>${esc(t('cmp.' + c))}</th>`).join('')}</tr></thead>
    <tbody>${rows.map(([k, f]) => `<tr${k === 'm.holder' || k === 'm.allowance' ? ' class="key"' : ''}><th>${esc(t(k))}</th>${cols.map(c => `<td>${f(c)}</td>`).join('')}</tr>`).join('')}</tbody>
    <tfoot><tr><th><span class="mono dim">${esc(rust.test)}</span></th>${cols.map(c => `<td class="${match(c) ? 'match' : 'mismatch'}">${match(c) ? '✓ ' : '✕ '}${esc(t(match(c) ? 'cmp.match' : 'cmp.mismatch'))}</td>`).join('')}</tr></tfoot>`;
}

function renderTests() {
  const run = localTests();
  $('#testsSummary').textContent = t('tests.summary', { passed: run.passed, total: run.total });
  const date = new Intl.DateTimeFormat(locale(), { dateStyle: 'long', timeZone: 'UTC' }).format(new Date(run.recordedOn + 'T12:00:00Z'));
  $('#testsMeta').innerHTML = esc(t(receipts ? 'tests.meta.live' : 'tests.meta', { date, cmd: '\u0000', deps: run.dependencies.join(' · ') + ' · ' + run.toolchain })).replace('\u0000', `<code>${esc(run.command)}</code>`);
  const group = (auth, title) => {
    const items = run.tests.filter(x => x.auth === auth);
    return `<div class="test-group"><p class="field-label">${esc(t(title))} <span class="mono dim">${items.length}</span></p><ul>${items
      .map(x => {
        const [name, detail] = x[lang] || x.en;
        return `<li><span class="mk ok" aria-hidden="true">✓</span><div><p class="t-name">${esc(name)} <span class="sr-only">${esc(t('tests.passed'))}</span></p><p class="t-detail">${esc(detail)}</p><p class="mono dim t-id">${esc(x.id)}</p></div></li>`;
      })
      .join('')}</ul></div>`;
  };
  $('#tests').innerHTML = group('mock', 'tests.mock') + group('ed25519', 'tests.signed');
  $('#testsToggle').textContent = t('tests.expand', { n: run.total });
}

// The four contracts with their role; Testnet IDs only from the confirmed receipts.
function renderTechContracts() {
  const ids = Object.fromEntries((receipts?.contracts ?? []).map(c => [c.name, c.contractId]));
  $('#techContracts').innerHTML = CONTRACTS.map(n => `<li>${esc(t('tech.c.' + n))}${ids[n] ? ` <span class="mono">${esc(t('tech.c.onTestnet'))}: <a href="${esc(contractUrl(ids[n]))}" target="_blank" rel="noopener">${esc(ids[n])}</a></span>` : ''}</li>`).join('');
}

function renderTestnet() {
  if (receipts) {
    $('#testnetCount').textContent = '';
    $('#testnet').innerHTML = receiptsMarkup(receipts, t, esc);
    return;
  }
  const ev = testnetEvidence();
  $('#testnetCount').textContent = ev.records.length ? t('testnet.count', { n: ev.records.length }) : '';
  if (!ev.records.length) {
    $('#testnet').innerHTML = `<p class="testnet-empty"><span class="mk" aria-hidden="true">○</span>${esc(t('testnet.none'))}</p>`;
    return;
  }
  $('#testnet').innerHTML = `<div class="table-scroll"><table class="table"><tbody>${ev.records
    .map(r => `<tr><th>${esc(r.operation)}</th><td class="mono">${esc(r.ledger)}</td><td class="mono"><a href="${esc(r.explorerUrl)}" target="_blank" rel="noopener">${esc(r.txHash.slice(0, 12))}…</a></td><td>${esc(r.outcome)}</td></tr>`)
    .join('')}</tbody></table></div>`;
}

function renderStaticEvidence() {
  renderCompare();
  renderTests();
  renderTestnet();
}

// ---------- problem section ----------
function renderProblem() {
  const { mode, revoked } = ui.prob;
  $$('[data-prob-mode]').forEach(b => b.setAttribute('aria-checked', String(b.dataset.probMode === mode)));
  const btn = $('#probRevoke');
  btn.textContent = revoked ? t('prob.undo') : t('prob.revoke');
  btn.classList.toggle('danger', !revoked);
  btn.classList.toggle('ghost', revoked);
  const rows = ['nova', 'ember'].map((a, i) => {
    const visible = mode === 'mandate';
    const blocked = revoked && (mode === 'spender' || a === 'ember');
    return `<div class="l-row ${a}${blocked ? ' blocked' : ''}" role="row">
      <span role="cell" class="l-req"><img src="${a}.jpg" alt="" width="28" height="28"><b>${esc(t('prob.from', { agent: agentName(a) }))}</b></span>
      <span role="cell" class="l-spender"><span class="chip gw">${esc(t('prob.gateway'))}</span></span>
      <span role="cell" class="${visible ? '' : 'hidden-val'}">${visible ? esc(agentName(a)) : esc(t('prob.hidden'))}</span>
      <span role="cell" class="mono ${visible ? '' : 'hidden-val'}">${visible ? (i ? 'M-02' : 'M-01') : '—'}</span>
      <span role="cell"><span class="pill ${blocked ? 'rejected' : 'approved'}">${esc(t(blocked ? 'prob.blocked' : 'prob.allowed'))}</span></span>
    </div>`;
  });
  $('#probRows').innerHTML = rows.join('');
  $('#probRows').dataset.mode = mode;
  const v = $('#probVerdict');
  v.textContent = t(`prob.v.${mode}.${revoked ? 'revoked' : 'idle'}`);
  v.className = 'verdict ' + (revoked ? (mode === 'spender' ? 'bad' : 'good') : '');
  const act = $('#probAction');
  act.hidden = !revoked;
  act.textContent = revoked ? t('prob.action.' + mode) : '';
}

// ---------- render all ----------
function renderAll() {
  renderModes();
  renderMetrics();
  renderGuide();
  renderFree();
  renderOrders();
  renderTrace();
  renderInspector();
  renderLog();
  renderDiff();
  renderProblem();
  flow.update(state);
}

// ---------- export ----------
function exportJSON() {
  const run = localTests();
  const data = {
    schema: 'mandate-demo-export/1',
    generatedAt: new Date().toISOString(),
    source: SOURCE,
    disclaimer: 'Local browser simulation. No contracts were executed, no signatures were created and no network transactions occurred. Agents are scripted actors, not AI models.',
    network: null,
    asset: 'RWA (fictional)',
    mode: ui.mode,
    scenario: ui.mode === 'guided' ? ui.scenario : null,
    initialState: INITIAL,
    finalState: snapshot(state),
    orders: state.orders,
    log: state.log,
    evidence: {
      localTests: { source: run.source, recordedOn: run.recordedOn, command: run.command, passed: run.passed, total: run.total, journey: run.journey },
      testnet: receipts ? { source: 'stellar-testnet', status: 'static-receipts-index', records: [], index: receipts } : testnetEvidence(),
      external: externalEvidence(),
    },
  };
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = 'mandate-simulation.json';
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}

// ---------- events ----------
function bind() {
  $('#lang').addEventListener('click', () => setLang(lang === 'pt' ? 'en' : 'pt'));
  $('#ctaDemo').addEventListener('click', () => {
    const start = () => {
      ui.mode = 'guided';
      ui.scenario = 'revocation';
      resetSession();
      revealStage();
      // Start playing as the scroll lands; focus goes to Pause so keyboard
      // users can stop it at once.
      // Start once the scroll has landed (or after 1.6 s at most), so the
      // first operation plays on a diagram that is already in place.
      const mine = session;
      const landed = reduced()
        ? later(50, 'start')
        : Promise.race([later(1600, 'start'), new Promise(r => addEventListener('scrollend', () => r(true), { once: true }))]);
      landed.then(ok => {
        if (!ok || mine !== session) return;
        revealUntil = 0;
        toggleAutoplay();
        keepStage(); // the panel above the diagram changed height (Pause replaced the longer label)
        // Focus the Pause control that is actually on screen: the guide's on
        // desktop, the dock's in the single-column layout.
        updateDock();
        (isNarrow() ? $('#dockNext') : $('#guideAuto')).focus({ preventScroll: true });
      });
    };
    if (ui.mode === 'free' && state.log.length) {
      $('#demo').scrollIntoView({ behavior: reduced() ? 'auto' : 'smooth' });
      askConfirm(start);
    } else start();
  });
  $$('[data-mode]').forEach(b => b.addEventListener('click', () => setMode(b.dataset.mode)));
  $$('[data-scenario]').forEach(b => b.addEventListener('click', () => setScenario(b.dataset.scenario)));
  $('#reset').addEventListener('click', resetSession);
  $('#confirmYes').addEventListener('click', () => { const f = ui.pendingConfirm; closeConfirm(); f && f(); });
  $('#confirmNo').addEventListener('click', closeConfirm);
  $('#guideNext').addEventListener('click', manualNext);
  $('#guideAuto').addEventListener('click', toggleAutoplay);
  $('#doneAlt').addEventListener('click', () => { setScenario(ui.scenario === 'revocation' ? 'control' : 'revocation'); guideNext(); });
  $('#doneReplay').addEventListener('click', () => { resetSession(); guideNext(); });
  $('#doneFree').addEventListener('click', () => setMode('free'));

  $$('[data-agent]').forEach(b => b.addEventListener('click', () => { ui.agent = b.dataset.agent; ui.error = null; renderFree(); }));
  $('.agent-pick').addEventListener('keydown', e => radioKeys(e, '[data-agent]', b => { ui.agent = b.dataset.agent; renderFree(); }));
  $$('[data-to]').forEach(b => b.addEventListener('click', () => { ui.to = b.dataset.to; renderFree(); }));
  $('.recip-pick').addEventListener('keydown', e => radioKeys(e, '[data-to]', b => { ui.to = b.dataset.to; renderFree(); }));
  $('#amount').addEventListener('input', () => { if (ui.error) { ui.error = null; renderFree(); } });
  $('#freeTransfer').addEventListener('click', () => freeAction('transfer'));
  $('#freePrepare').addEventListener('click', () => freeAction('prepare'));
  $$('[data-revoke]').forEach(b => b.addEventListener('click', () => run({ type: 'revoke', agent: b.dataset.revoke })));
  $('#atlasEligible').addEventListener('change', e => {
    if (ui.busy) { e.target.checked = state.eligible.atlas; return; }
    run({ type: 'eligibility', to: 'atlas', eligible: e.target.checked });
  });
  const decide = () => { ui.errorAgent = null; run({ type: 'decide' }); };
  $('#freeInflight [data-decide]').addEventListener('click', decide);
  $('#orders').addEventListener('click', e => {
    const b = e.target.closest('[data-present]');
    if (b) { ui.errorAgent = null; run({ type: 'present', orderId: b.dataset.present }); }
    if (e.target.closest('[data-decide]')) decide();
  });

  $$('[data-insp]').forEach(b => b.addEventListener('click', () => { ui.insp = b.dataset.insp; renderInspector(); }));
  $('[role=tablist]', $('#inspector')).addEventListener('keydown', e => radioKeys(e, '[data-insp]', b => { ui.insp = b.dataset.insp; renderInspector(); }));
  $$('[data-prob-mode]').forEach(b => b.addEventListener('click', () => { ui.prob.mode = b.dataset.probMode; renderProblem(); }));
  $('#probRevoke').addEventListener('click', () => { ui.prob.revoked = !ui.prob.revoked; renderProblem(); });
  $('#export').addEventListener('click', exportJSON);

  // Segmented controls: arrow-key navigation.
  for (const group of $$('.seg[role=radiogroup]')) {
    group.addEventListener('keydown', e => radioKeys(e, 'button', b => b.click()));
  }

  $('#dockNext').addEventListener('click', dockAction);
  const dockIO = new IntersectionObserver(entries => {
    for (const en of entries) dockSeen[{ demo: 'demo', guideNext: 'button', guideOutcome: 'outcome' }[en.target.id]] = en.isIntersecting;
    updateDock();
  });
  dockIO.observe($('#demo'));
  dockIO.observe($('#guideNext'));
  dockIO.observe($('#guideOutcome'));

  // A smooth scroll can end on a target computed before the layout changed:
  // re-align when it ends, as long as we are still following.
  addEventListener('scrollend', () => {
    if (ui.follow && performance.now() <= ownScrollUntil && performance.now() >= revealUntil) keepStage();
  });
  // A visitor who scrolls by themselves takes over from follow mode.
  // Any input outside the dock counts: wheel, touch, scroll keys, Tab, a
  // pointer press (scrollbar drag, an anchor link, another control).
  const takeOver = () => { if (ui.follow) { stopFollowing(); updateDock(); } };
  addEventListener('wheel', takeOver, { passive: true });
  addEventListener('touchmove', takeOver, { passive: true });
  addEventListener('pointerdown', e => { if (!e.target.closest?.('#dock')) takeOver(); }, { capture: true, passive: true });
  addEventListener('keydown', e => {
    if (['PageUp', 'PageDown', 'Home', 'End', 'ArrowUp', 'ArrowDown', 'Tab'].includes(e.key) || (e.key === ' ' && !e.target.closest('button, input, select, textarea, a, summary, [role=switch]'))) takeOver();
  });
  // Header and dock heights feed the CSS that sizes the diagram to the space left.
  const sizes = new ResizeObserver(() => {
    document.documentElement.style.setProperty('--header-h', $('header.top').offsetHeight + 'px');
    document.documentElement.style.setProperty('--dock-h', $('#dock').offsetHeight + 'px');
    keepStage();
  });
  sizes.observe($('header.top'));
  sizes.observe($('#dock'));
  // Anything above the stage that changes height while following (narration,
  // order summary, metrics) is compensated immediately.
  for (const el of $$('.metrics, #guided, #free, .demo-bar, #confirmBar')) sizes.observe(el);
  narrowQuery.addEventListener('change', updateDock);

  // Diagram layout follows its container width.
  const wrap = $('.flow-wrap');
  new ResizeObserver(([entry]) => flow.setLayout(entry.contentRect.width < 560 ? 'narrow' : 'wide')).observe(wrap);

  // Active section in the header.
  const links = new Map($$('nav a').map(a => [a.getAttribute('href').slice(1), a]));
  const io = new IntersectionObserver(
    entries => entries.forEach(en => {
      if (!en.isIntersecting) {
        // Back on the hero, which has no link: clear the highlight left on Problem.
        if (en.target.id === 'problem' && en.boundingClientRect.top >= en.rootBounds.bottom) links.forEach(a => a.removeAttribute('aria-current'));
        return;
      }
      links.forEach((a, id) => (id === en.target.id ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current')));
      // On phones the section links form a scrollable strip: keep the current one in view.
      const nav = $('header nav');
      const cur = links.get(en.target.id);
      if (cur && nav.scrollWidth > nav.clientWidth) nav.scrollTo({ left: cur.offsetLeft - (nav.clientWidth - cur.offsetWidth) / 2, behavior: reduced() ? 'auto' : 'smooth' });
    }),
    { rootMargin: '-45% 0px -50% 0px' },
  );
  links.forEach((_, id) => io.observe(document.getElementById(id)));
}

function radioKeys(e, sel, activate) {
  if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
  const items = $$(sel, e.currentTarget).filter(b => !b.disabled);
  const i = items.indexOf(document.activeElement);
  if (i < 0) return;
  e.preventDefault();
  const next = items[(i + (e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length];
  next.focus();
  activate(next);
}

// ---------- boot ----------
applyStatic();
flow.render();
bind();
renderAll();
renderStaticEvidence();
document.documentElement.classList.add('ready');
// Re-measure diagram boxes once the web font has loaded.
document.fonts?.ready.then(() => flow.update(state));
