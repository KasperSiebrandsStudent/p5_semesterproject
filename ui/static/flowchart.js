// The pipeline diagram, box for box the nodes of orchestrator/graph.py.
(() => {
const W = 1260, H = 580, LOOP = 50, TOP = 180, MID = 380;

const NODES = [
  { id: 'input', name: 'Your question', by: '', icon: 'chat', x: 85, y: MID },
  { id: 'route', name: 'Understand', by: 'FunctionGemma', icon: 'gemma', model: true, decision: true, x: 260, y: MID },
  { id: 'filter', name: 'Filter', by: 'Your requirements', icon: 'filter', x: 440, y: TOP },
  { id: 'search', name: 'Search', by: 'Words + meaning (BM25, BGE-M3)', icon: 'search', x: 620, y: TOP },
  { id: 'rank', name: 'Sort', by: 'Combine the lists (RRF)', icon: 'rank', x: 800, y: TOP },
  { id: 'again', name: 'Search again', by: 'gpt-oss:20b', icon: 'again', model: true, x: 990, y: LOOP },
  { id: 'answer', name: 'Write', by: 'gpt-oss:20b', icon: 'openai', model: true, x: 990, y: MID },
  { id: 'check', name: 'Check', by: 'Cited = found?', icon: 'check', x: 1170, y: MID },
];

// branch: only on the search or the direct way. when: only when the search found nothing useful
const EDGES = [
  { from: 'input', to: 'route', path: `M160 ${MID} H190` },
  { from: 'route', to: 'filter', path: `M260 ${MID - 68} V${TOP} H363`, branch: 'search', label: 'Search the catalogues', x: 250, y: TOP + 90, anchor: 'end' },
  { from: 'filter', to: 'search', path: `M515 ${TOP} H543`, branch: 'search' },
  { from: 'search', to: 'rank', path: `M695 ${TOP} H723`, branch: 'search' },
  { from: 'rank', to: 'answer', path: `M875 ${TOP} H990 V${MID - 28}`, branch: 'search' },
  { from: 'route', to: 'answer', path: `M328 ${MID} H913`, branch: 'direct', label: 'No search needed', x: 600, y: MID - 10 },
  { from: 'answer', to: 'check', path: `M1065 ${MID} H1093`, branch: 'search' },
  { from: 'rank', to: 'again', path: `M800 ${TOP - 26} V${TOP - 70} H960 V${LOOP + 28}`, when: 'empty', label: 'No programmes', x: 808, y: TOP - 78 },
  { from: 'check', to: 'again', path: `M1170 ${MID - 26} V${LOOP} H1067`, when: 'unused', label: 'None cited', x: 1160, y: TOP + 40, anchor: 'end' },
  { from: 'again', to: 'search', path: `M915 ${LOOP} H620 V${TOP - 28}`, when: 'loop', label: 'At most 3 searches', x: 630, y: LOOP - 8 },
];

// The Trace step names in orchestrator/nodes.py and retrieval/bm25.py, and the box each belongs to.
// tests/test_chat_pipeline.py checks that every step of the code is here.
// Filters are applied in the same database search, so the filter box runs with the search box.
const STEP_NODE = {
  'Summarize earlier turns': 'route', 'Resolve follow-up': 'route', 'Route query': 'route', 'Understand intent': 'route',
  'Search database': 'search', 'Build search plan': 'search', 'BM25 database search': 'search', 'Print search results': 'search',
  'Prepare results for fusion': 'rank', 'Fuse results': 'rank', 'Merge sources': 'rank', 'Format LLM context': 'rank',
  'Search again': 'again',
  'LLM rewrite': 'answer', 'Write answer': 'answer', 'Direct answer': 'answer',
  'No matching programmes': 'answer',
  'Check citations': 'check', 'Verify answer': 'check', 'Semantic faithfulness': 'check', 'Show summary': 'check',
  // names in older recordings (ui/demo)
  'Decision model': 'rank',
};
// the boxes a new search runs through again
const SEARCH_BOXES = ['filter', 'search', 'rank', 'answer', 'check'];

const FILTER_NAMES = { source: 'Broadcaster', audio_language: 'Audio', subtitle_language: 'Subtitles',
  max_duration_minutes: 'At most', age_rating: 'Age rating', category: 'Category', content_scope: 'Scope', live_kind: 'Live', live: 'Live', channel: 'Channel',
  keywords: 'Keywords', cast: 'Cast', director: 'Director', genres: 'Genre', rating: 'Numeric rating', releaseDate: 'Year' };
const LANGUAGES = { de: 'German', ca: 'Catalan', en: 'English', da: 'Danish', es: 'Spanish' };
const BROADCASTERS = { ard: 'ARD', '3cat': '3Cat', psm1: 'Movies 1', psm2: 'Movies 2' };
const broadcaster = (name) => BROADCASTERS[String(name).toLowerCase()] || name;

const $ = (id) => document.getElementById(id);
const canvas = $('canvas'), flowStatus = $('flow-status');
let started = {};
const number = (n) => Number(n).toLocaleString('en');
function esc(text) { return String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]); }
function icon(name) { const names = {chat: 'question', gemma: 'understand', search: 'search', filter: 'filter', rank: 'sort', again: 'again', openai: 'write', check: 'check'}; return `<svg><use href="#i-${names[name]}"/></svg>`; }
function filterValue(key, value) { if (key === 'source') return broadcaster(value); if (key === 'max_duration_minutes') return `${value} min`; if (key.endsWith('language')) return LANGUAGES[value] || value; return value; }
function chipKind(key) { return key === 'source' ? 'broadcaster' : key.endsWith('language') ? 'language' : 'limit'; }
function chips(filters) { const keys = Object.keys(filters || {}); return keys.length ? '<div class="chips">' + keys.map((key) => `<span class="chip ${chipKind(key)}"><em>${esc(FILTER_NAMES[key] || key)}</em>${esc(filterValue(key, filters[key]))}</span>`).join('') + '</div>' : '<span class="dim">No constraints</span>'; }
function drawChart() {
  const dots = (path) => [0, 0.4, 0.8].map((delay) =>
    `<circle r="4"><animateMotion dur="1.2s" begin="${delay}s" repeatCount="indefinite" path="${path}"/></circle>`).join('');
  const edges = EDGES.map((edge, i) =>
    `<path id="edge-${i}" class="edge" d="${edge.path}" marker-end="url(#arrow)"/>` +
    `<g id="dots-${i}" class="dots">${dots(edge.path)}</g>` +
    (edge.label ? `<text id="label-${i}" class="edge-label" x="${edge.x}" y="${edge.y}" text-anchor="${edge.anchor || 'start'}">${edge.label}</text>` : '')).join('');
  const boxes = NODES.map((node) => {
    const text = `<span class="text"><b>${node.name}</b><span class="by">${node.by}</span></span>`;
    // the routing diamond only holds its icon, its name goes underneath
    return `<div class="node waiting" id="node-${node.id}">
        <div class="box"><span class="icon ${node.icon}">${icon(node.icon)}</span>${node.decision ? '' : text}</div>
        ${node.decision ? `<div class="caption">${node.name} with ${node.by}</div>` : ''}
        <span class="time"></span>
        <div class="out"></div>
      </div>`;
  }).join('');
  canvas.innerHTML = `<svg class="edges" viewBox="0 0 ${W} ${H}" aria-hidden="true">
      <defs><marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
        <path d="M0 0L10 5L0 10z"/></marker></defs>${edges}</svg>${boxes}`;
  for (const node of NODES) {
    const box = $('node-' + node.id);
    box.style.left = (node.x - 75) + 'px';
    box.style.top = (node.y - 26) + 'px';
  }
  started = {};
  fit();
}

function fit() {
  const width = canvas.parentElement.clientWidth;
  if (!width) return;
  canvas.style.zoom = Math.min(1, width / W);
}

// The status of every box: waiting, active, done or skipped.
// A new search starts the search boxes over, their time adds up.
function nodeStatus(state, branch) {
  const status = { input: 'done' }, seconds = {};
  for (const step of state.steps || []) {
    const id = STEP_NODE[step.label];
    if (!id) continue;
    if (id === 'search' && step.label === 'Search database') for (const box of SEARCH_BOXES) delete status[box];
    if (step.seconds == null) status[id] = 'active';
    else if (status[id] !== 'active') status[id] = 'done';
    if (step.seconds != null) seconds[id] = (seconds[id] || 0) + step.seconds;
  }
  status.filter = status.search;
  if (state.status === 'complete') {
    for (const node of NODES) {
      if (status[node.id] === 'active') status[node.id] = 'done';
      if (!status[node.id]) status[node.id] = 'skipped';
    }
  }
  if (branch === 'direct') {
    for (const id of ['filter', 'search', 'rank', 'again', 'check']) status[id] = 'skipped';
  }
  return { status, seconds };
}

// What each box shows underneath, from the data of the trace steps (ui/pipeline.py)
function nodeOutputs(question, data) {
  const out = { input: `<div class="say">${esc(question)}</div>` };
  const route = data('Route query').route;
  if (route && route.tool === 'llm_answer') {
    out.route = '<div class="chips"><span class="chip">No search needed</span></div>';
  } else if (route) {
    const text = route.query ? `<span class="chip"><em>Search for</em>${esc(route.query)}</span>` : '<span class="chip">Filters only</span>';
    const source = route.filters?.source;
    out.route = `<div class="chips">${text}${route.include_live ? '<span class="chip">Live and on demand</span>' : ''}</div>` + (source ? `<div class="chips"><span class="chip broadcaster"><em>Only search</em>${esc(broadcaster(source))}</span></div>` : '');
    const metadataFilters = Object.fromEntries(Object.entries(route.filters || {}).filter(([key]) => key !== 'source'));
    out.filter = Object.keys(metadataFilters).length ? chips(metadataFilters) : '<span class="dim">No requirements</span>';
    const funnel = data('BM25 database search').filter_funnel;
    if (funnel?.steps?.length) {
      out.filter += `<span class="dim">${number(funnel.total)} programmes → ${number(funnel.matched)} meet all</span>`;
    }
  }
  const counts = data('BM25 database search').results_per_source;
  const plan = data('Search database').plan;
  if (counts) {
    const most = Math.max(1, ...Object.values(counts));
    out.search = Object.entries(counts).map(([source, n]) =>
      `<div class="bar"><span>${esc(broadcaster(source))}</span><span data-width="${Math.max(4, (n / most) * 100)}"></span><span>${n}</span></div>`
    ).join('') || '<span class="dim">No hits</span>';
    if (plan?.attempt > 1) out.search += `<span class="dim">Search ${plan.attempt} of ${plan.max_attempts}</span>`;
  }
  const guide = data('BM25 database search').live_guide_results;
  if (guide) {
    const count = Object.values(guide).reduce((sum, rows) => sum + rows.length, 0);
    out.search = (out.search || '') + `<span class="dim">Live guide: ${count} matching ${count === 1 ? 'programme' : 'programmes'} on air now</span>`;
  } else if (route?.include_live) out.search = (out.search || '') + '<span class="dim">Live guide results not recorded</span>';
  const merged = data('Merge sources').merged;
  if (merged) {
    const titles = merged.slice(0, 3).map((p) => `<li>${esc(p.title)}</li>`).join('');
    out.rank = '<span class="dim">Combines the word and meaning lists, then the broadcasters</span>' +
      (titles ? `<ol class="list">${titles}</ol>` : '<span class="dim">No candidates left</span>');
  }
  const read = data('Format LLM context').context_length;
  const answer = data('Write answer').answer || data('Direct answer').answer;
  const lines = [read && `Reads ${read} characters of programme data`, answer && `Wrote ${answer.length} characters`];
  if (read || answer) out.answer = lines.filter(Boolean).map((line) => `<span class="dim">${line}</span>`).join('');
  if (data('No matching programmes').answer) out.answer = '<span class="dim">Nothing matched, so it says which requirement removed the programmes</span>';
  const check = data('Check citations');
  if (check.cited) {
    const n = check.cited.length, wrong = (check.invalid || []).length;
    out.check = `<span class="dim">${n} source${n === 1 ? '' : 's'} checked, ${wrong ? wrong + ' not in the results' : 'none invented'}</span>`;
  }
  return out;
}

// Draws one /api/jobs/<id> state and returns what the pipeline is doing
function drawState(question, state) {
  // the last step with this name, so the last search when it searched again
  const data = (label) => ((state.steps || []).findLast((step) => step.label === label) || {}).data || {};
  const tries = (state.steps || []).map((step) => step.data?.search_again).filter(Boolean);
  const taken = { loop: tries.length > 0, empty: tries.some((t) => t.reason.startsWith('no programmes')),
    unused: tries.some((t) => !t.reason.startsWith('no programmes')) };
  const route = data('Route query').route;
  const branch = !route ? null : route.tool === 'llm_answer' ? 'direct' : 'search';
  const { status, seconds } = nodeStatus(state, branch);
  const outputs = nodeOutputs(question, data);
  const now = performance.now();

  for (const node of NODES) {
    const el = $('node-' + node.id);
    const s = status[node.id] || 'waiting';
    el.className = `node ${s}${node.model ? ' model' : ''}${node.decision ? ' decision' : ''}`;

    if (s === 'active' && !started[node.id]) started[node.id] = now;
    if (s !== 'active') delete started[node.id];
    const time = el.querySelector('.time');
    if (s === 'active') time.textContent = ((now - started[node.id]) / 1000).toFixed(1) + ' s';
    else if (s === 'done' && seconds[node.id] != null) time.textContent = seconds[node.id].toFixed(2) + ' s';
    else time.textContent = '';

    // only redraw an output when it changed, so its fade-in runs once
    const out = el.querySelector('.out');
    const html = s === 'skipped' || s === 'waiting' ? '' : outputs[node.id] || '';
    if (out.dataset.html !== html) {
      out.dataset.html = html;
      out.innerHTML = html;
      out.querySelectorAll('[data-width]').forEach((bar) => { bar.style.width = bar.dataset.width + '%'; });
    }
  }

  // live: data is flowing into the active box, off: the branch routing did not take
  EDGES.forEach((edge, i) => {
    const from = status[edge.from] || 'waiting', to = status[edge.to] || 'waiting';
    let s = 'idle';
    if (edge.when) {
      if (taken[edge.when]) s = to === 'active' ? 'live' : 'done';
      else if (branch === 'direct' || state.status === 'complete') s = 'off';
    }
    else if (branch && edge.branch && edge.branch !== branch) s = 'off';
    // a new search gets its words from the loop, not from Understand
    else if (to === 'active' && from !== 'waiting') s = edge.from === 'route' && taken.loop ? 'done' : 'live';
    else if (from === 'done' && to === 'done') s = 'done';
    $('edge-' + i).setAttribute('class', 'edge ' + s);
    $('dots-' + i).setAttribute('class', 'dots ' + s);
    $('label-' + i)?.setAttribute('class', 'edge-label ' + s);
    if (edge.when === 'loop') {
      const last = tries.at(-1);
      $('label-' + i).textContent = last ? `Search ${last.attempt} of ${last.max_attempts}: "${last.after || 'requirements only'}"` : edge.label;
    }
  });

  const active = NODES.find((node) => status[node.id] === 'active' && node.id !== 'filter');
  const doing = active ? active.name + (active.model ? ' with ' + active.by : '') : 'Starting';
  flowStatus.textContent = state.status === 'complete'
    ? `Answered in ${(state.result?.total_seconds ?? state.elapsed ?? 0).toFixed(1)} s`
    : state.status === 'error' ? state.error || 'Execution failed' : doing;
  flowStatus.classList.toggle('running', state.status === 'running');
  return doing;
}



let current = null;
const flow = $('flow');
function render(turn) { current = turn; if (!flow.hidden) drawState(turn.question, turn.state); }
function open() { flow.hidden = false; drawChart(); if (current) drawState(current.question, current.state); $('close-flow').focus(); }
function close() { flow.hidden = true; $('open-flow').focus(); }
$('open-flow').addEventListener('click', open);
$('close-flow').addEventListener('click', close);
flow.addEventListener('click', (event) => { if (event.target === flow) close(); });
document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && !flow.hidden) { event.stopImmediatePropagation(); close(); } }, true);
window.addEventListener('resize', fit);
window.flowchart = { render, reset() { current = null; flowStatus.textContent = 'Waiting for a question'; flowStatus.classList.remove('running'); } };
})();
