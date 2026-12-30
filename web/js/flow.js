// Live decision visualization. Renders the simulated flow as an SVG and
// animates an operation along it. Purely presentational: it receives
// "specs" built from engine log entries and never computes decisions.

const NS = 'http://www.w3.org/2000/svg';

const LAYOUTS = {
  wide: {
    vb: [900, 384],
    w: 140,
    h: 58,
    nodes: {
      holder: [330, 50], nova: [95, 140], ember: [95, 300], gateway: [330, 220],
      token: [590, 220], compliance: [590, 50], recipient: [800, 220],
    },
    callouts: {
      holder: [250, 50, 'end'], nova: [95, 196], ember: [95, 356], gateway: [330, 276],
      token: [590, 276], compliance: [712, 50, 'start'], recipient: [800, 276],
    },
    labels: {
      'holder-gateway': [342, 138, 'start'],
      'holder-compliance': [460, 14, 'middle'],
    },
    paths: {},
  },
  // Single column so every label keeps its size on a phone. Rows are 94
  // apart: tall enough for a callout between two nodes, short enough that the
  // whole diagram fits between the header and the dock (its height is also
  // capped in CSS by the space actually available).
  narrow: {
    vb: [360, 560],
    w: 130,
    h: 54,
    nodes: {
      holder: [180, 30], nova: [92, 120], ember: [268, 120], gateway: [180, 212],
      token: [180, 306], compliance: [180, 400], recipient: [180, 494],
    },
    callouts: {
      holder: [180, 76], nova: [92, 166], ember: [268, 166], gateway: [180, 258],
      token: [180, 352], compliance: [180, 446], recipient: [180, 540],
    },
    labels: {},
    paths: {
      'holder-compliance': 'M180 30 C300 30 355 38 355 86 L355 360 C355 390 330 400 180 400',
      'token-recipient': 'M180 306 C40 306 5 318 5 354 L5 444 C5 484 40 494 180 494',
    },
  },
};

const EDGES = [
  ['holder', 'gateway', 'gov'],
  ['holder', 'compliance', 'gov'],
  ['nova', 'gateway'],
  ['ember', 'gateway'],
  ['gateway', 'token'],
  ['token', 'compliance'],
  ['token', 'recipient'],
];

const GLYPHS = {
  holder: 'M3 7h18v12H3zM3 7l3-3h12l3 3M16 13h2',
  gateway: 'M12 3l9 9-9 9-9-9z',
  token: 'M12 2l8.7 5v10L12 22l-8.7-5V7z',
  compliance: 'M12 2l8 3.5v6c0 5-3.4 8.6-8 10.5-4.6-1.9-8-5.5-8-10.5v-6z',
  recipient: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12h8M13 8l4 4-4 4',
};

const el = (name, attrs = {}, parent) => {
  const n = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
};

const ease = x => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);

export function createFlow(svg, opts) {
  let layoutName = 'wide';
  let refs = {};
  let applied = []; // specs applied since the last clear, replayed on re-render
  let runId = 0;
  const reduced = () => opts.reducedMotion();
  const t = (...a) => opts.t(...a);

  function pathD(a, b, L) {
    const key = a + '-' + b;
    if (L.paths[key]) return L.paths[key];
    const [ax, ay] = L.nodes[a];
    const [bx, by] = L.nodes[b];
    if (Math.abs(bx - ax) >= Math.abs(by - ay)) {
      const mx = (ax + bx) / 2;
      return `M${ax} ${ay} C${mx} ${ay} ${mx} ${by} ${bx} ${by}`;
    }
    const my = (ay + by) / 2;
    return `M${ax} ${ay} C${ax} ${my} ${bx} ${my} ${bx} ${by}`;
  }

  function render() {
    const L = LAYOUTS[layoutName];
    svg.textContent = '';
    svg.setAttribute('viewBox', `0 0 ${L.vb[0]} ${L.vb[1]}`);
    svg.dataset.layout = layoutName;
    const defs = el('defs', {}, svg);
    for (const a of ['nova', 'ember']) {
      const cp = el('clipPath', { id: 'clip-' + a }, defs);
      el('circle', { cx: 28, cy: L.h / 2, r: 17 }, cp);
    }
    const gEdges = el('g', { class: 'edges' }, svg);
    const gLabels = el('g', { class: 'edge-labels' }, svg);
    const gPacket = el('g', { class: 'packet', opacity: 0 }, svg);
    el('circle', { r: 11, class: 'halo' }, gPacket);
    el('circle', { r: 5, class: 'core' }, gPacket);
    const gNodes = el('g', { class: 'nodes' }, svg);
    const gCallouts = el('g', { class: 'callouts' }, svg);
    refs = { edges: {}, nodes: {}, subs: {}, titles: {}, gPacket, gCallouts };

    for (const [a, b, kind] of EDGES) {
      const p = el('path', { d: pathD(a, b, L), class: 'edge' + (kind ? ' ' + kind : '') }, gEdges);
      refs.edges[a + '-' + b] = p;
    }
    const labelKeys = { 'holder-gateway': 'edge.allowance', 'holder-compliance': 'edge.mandates' };
    for (const [key, [x, y, anchor]] of Object.entries(L.labels)) {
      const tx = el('text', { x, y, 'text-anchor': anchor, class: 'edge-label' }, gLabels);
      tx.textContent = t(labelKeys[key]);
    }
    for (const [id, [cx, cy]] of Object.entries(L.nodes)) {
      const g = el('g', { class: 'node', 'data-node': id, transform: `translate(${cx - L.w / 2} ${cy - L.h / 2})` }, gNodes);
      el('rect', { width: L.w, height: L.h, rx: 12, class: 'box' }, g);
      const agent = id === 'nova' || id === 'ember';
      if (agent) {
        el('circle', { cx: 28, cy: L.h / 2, r: 18.5, class: 'ring ' + id }, g);
        el('image', { href: id + '.jpg', x: 11, y: L.h / 2 - 17, width: 34, height: 34, 'clip-path': `url(#clip-${id})`, preserveAspectRatio: 'xMidYMid slice' }, g);
      } else {
        const gl = el('g', { transform: `translate(14 ${L.h / 2 - 9}) scale(.75)`, class: 'glyph' }, g);
        el('path', { d: GLYPHS[id] }, gl);
      }
      const x = agent ? 54 : 40;
      const title = el('text', { x, y: L.h / 2 - 3, class: 'n-title' }, g);
      title.textContent = t('node.' + id);
      const sub = el('text', { x, y: L.h / 2 + 14, class: 'n-sub' }, g);
      refs.nodes[id] = g;
      refs.subs[id] = sub;
      refs.titles[id] = title;
    }
    update(opts.getState());
    const replay = applied;
    applied = [];
    for (const spec of replay) applyInstant(spec);
  }

  function update(state) {
    if (!state || !refs.subs) return;
    const f = opts.fmt;
    const set = (id, text) => refs.subs[id] && (refs.subs[id].textContent = text);
    set('holder', t('node.sub.holder', { n: f(state.holder) }));
    for (const a of ['nova', 'ember']) {
      const m = state.mandates[a];
      set(a, t('node.sub.agent', { mandate: m.id, status: t(m.revoked ? 'status.revoked' : 'status.active') }));
      refs.nodes[a].classList.toggle('revoked', m.revoked);
    }
    set('gateway', t('node.sub.gateway', { n: f(state.allowance) }));
    set('token', t('node.sub.token'));
    set('compliance', t('node.sub.compliance'));
    set('recipient', t('node.sub.recipient', { n: f(state.received.atlas) }));
    fit();
  }

  // Size each box to its text so long labels (and Portuguese) never overflow.
  function fit() {
    const L = LAYOUTS[layoutName];
    for (const [id, g] of Object.entries(refs.nodes)) {
      const x = Number(refs.titles[id].getAttribute('x'));
      let text = 0;
      try { text = Math.max(refs.titles[id].getBBox().width, refs.subs[id].getBBox().width); } catch { /* not rendered */ }
      const w = Math.max(L.w, Math.ceil(text + x + 16));
      const [cx, cy] = L.nodes[id];
      g.querySelector('.box').setAttribute('width', w);
      g.setAttribute('transform', `translate(${cx - w / 2} ${cy - L.h / 2})`);
    }
  }

  function edgeFor(a, b) {
    if (refs.edges[a + '-' + b]) return { path: refs.edges[a + '-' + b], reverse: false };
    return { path: refs.edges[b + '-' + a], reverse: true };
  }

  function clear() {
    runId++;
    applied = [];
    if (!refs.edges) return;
    Object.values(refs.edges).forEach(p => p.classList.remove('trail', 'trail-deny', 'trail-nova', 'trail-ember'));
    Object.values(refs.nodes).forEach(n => n.classList.remove('lit', 'ok', 'deny', 'wait', 'idle'));
    refs.gCallouts.textContent = '';
    refs.gPacket.setAttribute('opacity', 0);
  }

  function markEdge(a, b, spec, last) {
    const { path } = edgeFor(a, b);
    if (!path) return;
    path.classList.add('trail', spec.color === 'deny' || (last && spec.outcome === 'deny') ? 'trail-deny' : 'trail-' + spec.color);
  }

  function callout(id, label, outcome) {
    const L = LAYOUTS[layoutName];
    const [x, y, anchor = 'middle'] = L.callouts[id];
    const g = el('g', { class: 'callout ' + outcome }, refs.gCallouts);
    const text = el('text', { x, y: y + 4, 'text-anchor': anchor }, g);
    text.textContent = label;
    const box = text.getBBox();
    const rect = el('rect', { x: box.x - 9, y: box.y - 5, width: box.width + 18, height: box.height + 10, rx: (box.height + 10) / 2 });
    g.insertBefore(rect, text);
  }

  function finish(spec) {
    if (spec.extra) for (const [id, cls] of spec.extra) refs.nodes[id]?.classList.add(cls);
    if (spec.at) {
      refs.nodes[spec.at]?.classList.add(spec.outcome);
      // relabel re-translates the chip when the language changes after the step played.
      const label = spec.relabel ? spec.relabel() : spec.label;
      if (label) callout(spec.at, label, spec.outcome);
    }
  }

  function applyInstant(spec) {
    if (!spec.keep) {
      Object.values(refs.edges).forEach(p => p.classList.remove('trail', 'trail-deny', 'trail-nova', 'trail-ember'));
      Object.values(refs.nodes).forEach(n => n.classList.remove('lit', 'ok', 'deny', 'wait', 'idle'));
      refs.gCallouts.textContent = '';
      applied = [];
    } else {
      refs.gCallouts.textContent = '';
      Object.values(refs.nodes).forEach(n => n.classList.remove('wait'));
    }
    applied.push(spec);
    spec.hops.forEach(([a, b], i) => {
      markEdge(a, b, spec, i === spec.hops.length - 1);
      refs.nodes[b]?.classList.add('lit');
    });
    if (spec.hops.length) refs.nodes[spec.hops[0][0]]?.classList.add('lit');
    finish(spec);
  }

  function move(path, reverse, ms, id) {
    return new Promise(resolve => {
      const len = path.getTotalLength();
      const start = performance.now();
      const step = now => {
        if (id !== runId) return resolve(false);
        const k = Math.min(1, (now - start) / ms);
        const d = ease(k) * len;
        const pt = path.getPointAtLength(reverse ? len - d : d);
        refs.gPacket.setAttribute('transform', `translate(${pt.x} ${pt.y})`);
        if (k < 1) requestAnimationFrame(step);
        else resolve(true);
      };
      requestAnimationFrame(step);
    });
  }

  async function play(spec) {
    if (reduced() || !spec.hops.length) {
      runId++;
      applyInstant(spec);
      return;
    }
    const id = ++runId;
    // Start from a clean or continued frame, without the end decoration.
    applyInstant({ ...spec, hops: [], at: null, extra: null });
    applied.pop();
    refs.gPacket.setAttribute('class', 'packet ' + spec.color);
    refs.gPacket.setAttribute('opacity', 1);
    refs.nodes[spec.hops[0][0]]?.classList.add('lit');
    for (let i = 0; i < spec.hops.length; i++) {
      const [a, b] = spec.hops[i];
      const { path, reverse } = edgeFor(a, b);
      markEdge(a, b, spec, i === spec.hops.length - 1);
      const ok = await move(path, reverse, spec.hopMs || 430, id);
      if (!ok) return;
      refs.nodes[b]?.classList.add('lit');
    }
    refs.gPacket.setAttribute('opacity', 0);
    // Redraw the final frame on the current SVG: a language change during the
    // animation rebuilds it, and marks made on the old nodes would be lost.
    applyInstant(spec);
  }

  function setLayout(name) {
    if (name === layoutName && refs.edges) return;
    layoutName = name;
    render();
  }

  return { render, update, play, clear, setLayout, get layout() { return layoutName; } };
}
