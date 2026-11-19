// Chat polls the lightweight job status. Inline drill-downs load the execution
// snapshot on demand, and the expanded diagram uses the same recorded steps.

// The flowchart is drawn in a fixed space of 1260 x 560 and zoomed to fit.
// Routing is a decision: the search path goes up through search, filter and
// rank, the direct path goes straight on to the answer.
const W = 1260, H = 560, TOP = 90, MID = 290;

const NODES = [
  { id: 'input', name: 'Your question', by: '', icon: 'chat', x: 85, y: MID },
  { id: 'route', name: 'Route', by: 'FunctionGemma', icon: 'gemma', model: true, decision: true, x: 260, y: MID },
  { id: 'search', name: 'Search', by: 'BM25 + BGE-M3', icon: 'search', x: 440, y: TOP },
  { id: 'filter', name: 'Filter', by: 'Metadata constraints', icon: 'filter', x: 620, y: TOP },
  { id: 'rank', name: 'RRF', by: 'Hybrid + sources', icon: 'rank', x: 800, y: TOP },
  { id: 'answer', name: 'Answer', by: 'gpt-oss:20b', icon: 'openai', model: true, x: 990, y: MID },
  { id: 'check', name: 'Check sources', by: 'Code', icon: 'check', x: 1170, y: MID },
];

const EDGES = [
  { from: 'input', to: 'route', path: `M160 ${MID} H190` },
  { from: 'route', to: 'search', path: `M260 222 V${TOP} H363`, branch: 'search', label: 'Search scoped catalogues', x: 250, y: 160, anchor: 'end' },
  { from: 'search', to: 'filter', path: `M515 ${TOP} H543`, branch: 'search' },
  { from: 'filter', to: 'rank', path: `M695 ${TOP} H723`, branch: 'search' },
  { from: 'rank', to: 'answer', path: `M875 ${TOP} H990 V262`, branch: 'search' },
  { from: 'route', to: 'answer', path: `M328 ${MID} H913`, branch: 'direct', label: 'No search needed', x: 600, y: MID - 10 },
  { from: 'answer', to: 'check', path: `M1065 ${MID} H1093`, branch: 'search' },
];

// The Trace step names in orchestrator/nodes.py and retrieval/bm25.py, and the box each belongs to.
// Filters are applied inside the database search, so the filter box follows the search box.
const STEP_NODE = {
  'Summarize earlier turns': 'route', 'Resolve follow-up': 'route', 'Route query': 'route',
  'Search database': 'search', 'Build search plan': 'search', 'BM25 database search': 'search', 'Print search results': 'search',
  'Decision model': 'rank', 'Fuse results': 'rank', 'Merge sources': 'rank',
  'Format LLM context': 'answer', 'LLM rewrite': 'answer', 'Write answer': 'answer', 'Direct answer': 'answer',
  'No matching programmes': 'answer',
  'Check citations': 'check', 'Verify answer': 'check', 'Critique answer': 'check', 'Fact-check': 'check', 'Semantic faithfulness': 'check', 'Show summary': 'check',
};

const FILTER_NAMES = { source: 'Broadcaster', audio_language: 'Audio', subtitle_language: 'Subtitles',
  max_duration_minutes: 'At most', age_rating: 'Age rating', category: 'Category', content_scope: 'Scope', live_kind: 'Live', live: 'Live', channel: 'Channel',
  keywords: 'Keywords', cast: 'Cast', director: 'Director', genres: 'Genre', rating: 'Numeric rating', releaseDate: 'Year' };
const LANGUAGES = { de: 'German', ca: 'Catalan', en: 'English', da: 'Danish', es: 'Spanish' };
const BROADCASTERS = { ard: 'ARD', '3cat': '3Cat', psm1: 'Movies 1', psm2: 'Movies 2' };
const broadcaster = (name) => BROADCASTERS[String(name).toLowerCase()] || name;

const $ = (id) => document.getElementById(id);
const log = $('log'), form = $('composer'), input = $('question'), send = $('send');
const flow = $('flow'), canvas = $('canvas'), flowStatus = $('flow-status');
let started = {};  // when each box became active, for the live timer
let chartTrigger;
const conversation = [];
let historyWindow = 0;
let historySummary = '';


// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

function esc(text) {
  return String(text ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}

function icon(name) {
  return `<svg><use href="#icon-${name}"/></svg>`;
}

function filterValue(key, value) {
  if (key === 'source') return broadcaster(value);
  if (key === 'max_duration_minutes') return `${value} min`;
  if (key === 'audio_language' || key === 'subtitle_language') return LANGUAGES[value] || value;
  return value;
}

// broadcaster, language and limits each get their own chip colour
function chipKind(key) {
  if (key === 'source') return 'broadcaster';
  if (key.endsWith('language')) return 'language';
  return 'limit';
}

function chips(filters) {
  const keys = Object.keys(filters || {});
  if (!keys.length) return '<span class="dim">No constraints</span>';
  return '<div class="chips">' + keys.map((key) =>
    `<span class="chip ${chipKind(key)}"><em>${esc(FILTER_NAMES[key] || key)}</em>${esc(filterValue(key, filters[key]))}</span>`).join('') + '</div>';
}


// ---------------------------------------------------------------------------
// Flowchart
// ---------------------------------------------------------------------------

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

// The status of every box: waiting, active, done or skipped
function nodeStatus(state, branch) {
  const status = { input: 'done' }, seconds = {};
  for (const step of state.steps || []) {
    const id = STEP_NODE[step.label];
    if (!id) continue;
    if (step.seconds == null) status[id] = 'active';
    else if (status[id] !== 'active') status[id] = 'done';
    if (step.seconds != null) seconds[id] = (seconds[id] || 0) + step.seconds;
  }
  status.filter = status.search;
  if (state.status === 'complete') {
    for (const node of NODES) if (status[node.id] === 'active') status[node.id] = 'done';
  }
  if (branch === 'direct') {
    for (const id of ['search', 'filter', 'rank', 'check']) status[id] = 'skipped';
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
    out.route = `<div class="chips">${text}</div>` + (source ? `<div class="chips"><span class="chip broadcaster"><em>Only search</em>${esc(broadcaster(source))}</span></div>` : '');
    const metadataFilters = Object.fromEntries(Object.entries(route.filters || {}).filter(([key]) => key !== 'source'));
    out.filter = Object.keys(metadataFilters).length ? chips(metadataFilters) : '<span class="dim">No metadata constraints</span>';
  }
  const counts = data('BM25 database search').results_per_source;
  if (counts) {
    const most = Math.max(1, ...Object.values(counts));
    out.search = Object.entries(counts).map(([source, n]) =>
      `<div class="bar"><span>${esc(broadcaster(source))}</span><span data-width="${Math.max(4, (n / most) * 100)}"></span><span>${n}</span></div>`
    ).join('') || '<span class="dim">No hits</span>';
  }
  const merged = data('Merge sources').merged;
  if (merged) {
    const titles = merged.slice(0, 3).map((p) => `<li>${esc(p.title)}</li>`).join('');
    out.rank = '<span class="dim">RRF first combines BM25 + BGE-M3 per source, then fuses source lists</span>' +
      (titles ? `<ol class="list">${titles}</ol>` : '<span class="dim">No candidates left</span>');
  }
  const read = data('Format LLM context').context_length;
  const answer = data('Write answer').answer || data('Direct answer').answer;
  const lines = [read && `Reads ${read} characters of programme data`, answer && `Wrote ${answer.length} characters`];
  if (read || answer) out.answer = lines.filter(Boolean).map((line) => `<span class="dim">${line}</span>`).join('');
  const check = data('Check citations');
  if (check.cited) {
    const n = check.cited.length, wrong = check.invalid.length;
    out.check = `<span class="dim">${n} source${n === 1 ? '' : 's'} checked, ${wrong ? wrong + ' not in the results' : 'none invented'}</span>`;
  }
  return out;
}

// Draws one /api/jobs/<id> state and returns what the pipeline is doing
function drawState(question, state) {
  const data = (label) => ((state.steps || []).find((step) => step.label === label) || {}).data || {};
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
    const time = el.querySelector('.time');
    if (s === 'active') time.textContent = ((now - started[node.id]) / 1000).toFixed(1) + ' s';
    else if (s === 'done' && seconds[node.id] != null) time.textContent = seconds[node.id].toFixed(2) + ' s';
    else time.textContent = '';

    // only redraw an output when it changed, so its fade-in runs once
    const out = el.querySelector('.out');
    const html = s === 'skipped' ? '' : outputs[node.id] || '';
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
    if (branch && edge.branch && edge.branch !== branch) s = 'off';
    else if (to === 'active' && from !== 'waiting') s = 'live';
    else if (from === 'done' && to === 'done') s = 'done';
    $('edge-' + i).setAttribute('class', 'edge ' + s);
    $('dots-' + i).setAttribute('class', 'dots ' + s);
    $('label-' + i)?.setAttribute('class', 'edge-label ' + s);
  });

  const active = NODES.find((node) => status[node.id] === 'active');
  const doing = active ? active.name + (active.model ? ' with ' + active.by : '') : 'Starting';
  flowStatus.textContent = state.status === 'complete'
    ? `Answered in ${(state.result?.total_seconds ?? state.elapsed ?? 0).toFixed(1)} s`
    : state.status === 'error' ? state.error || 'Execution failed' : doing;
  flowStatus.classList.toggle('running', state.status === 'running');
  return doing;
}


// ---------------------------------------------------------------------------
// Chat
// ---------------------------------------------------------------------------

function message(kind, html) {
  $('empty')?.remove();
  const el = document.createElement('div');
  el.className = 'msg ' + kind;
  el.innerHTML = html;
  log.appendChild(el);
  return el;
}

// The answer with **bold**, lists, citations as small numbers and one card per cited programme
function answerHtml(result) {
  const programmes = result.programmes || [];
  const number = (uid) => {
    const i = programmes.findIndex((p) => p.uid === uid);
    return i < 0 ? '' : `<sup>${i + 1}</sup>`;
  };
  const text = esc(result.answer || 'No answer was written.')
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\[([^\]\s]+)\]/g, (_, uid) => number(uid));
  const blocks = text.split(/\n{2,}/).map((block) => {
    const lines = block.split('\n').map((line) => line.trim()).filter(Boolean);
    if (lines.length && lines.every((line) => /^\d+[.)] /.test(line))) {
      const start = Number.parseInt(lines[0], 10);
      return `<ol start="${start}">` + lines.map((line) =>
        `<li>${line.replace(/^\d+[.)] /, '')}</li>`).join('') + '</ol>';
    }
    if (lines.length > 1 && lines.every((line) => /^[-*] /.test(line))) {
      return '<ul>' + lines.map((line) => `<li>${line.slice(2)}</li>`).join('') + '</ul>';
    }
    return `<p>${lines.map((line) => line.replace(/^[-*] /, '')).join('<br>')}</p>`;
  }).join('');
  const cards = programmes.map((p, i) => {
    const audio = (p.audio_languages || []).map((l) => LANGUAGES[l] || l).join(', ');
    const subtitles = (p.subtitle_languages || []).map((l) => LANGUAGES[l] || l).join(', ');
    const facts = [p.channel, p.year, p.duration && Math.round(p.duration / 60) + ' min',
      audio && audio + ' audio', subtitles && subtitles + ' subtitles',
      p.age_rating && 'Age rating: ' + p.age_rating,
      p.running_state && p.running_state + (p.start_time ? ' · ' + p.start_time : ''),
      p.end_time && 'Until ' + p.end_time,
      p.available_until && 'Available until ' + p.available_until,
      p.metadata_missing?.length && 'Unavailable metadata: ' + p.metadata_missing.join(', ')].filter(Boolean);
    const url = p.url || p.live_url || '';
    const link = /^https?:\/\//.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener">${p.url ? 'Watch' : 'Live channel'}</a>` : '';
    const about = p.description ? `<span class="about">${esc(p.description)}</span>` : '';
    return `<div class="card"><span class="n">${i + 1}</span><span class="t">${esc(p.title)}</span>` +
      `<span class="meta"><span class="badge">${esc(broadcaster(p.source))}</span>${esc(facts.join(' \u00b7 '))}${link}</span>${about}</div>`;
  }).join('');
  return blocks + (cards ? `<div class="cards">${cards}</div>` : '');
}

const nearLatest = () => log.scrollHeight - log.scrollTop - log.clientHeight < 64;
const scrollToLatest = () => { log.scrollTop = log.scrollHeight; };

async function ask(question) {
  if (send.disabled) return;
  window.clearEvaluationForQuery?.(question);
  send.disabled = true;
  message('user', esc(question));
  const execution = window.executionUI.inline();
  log.append(execution.root);
  const bot = message('bot', '<div class="thinking">Reading your question</div>');
  bot.setAttribute('aria-live', 'polite');
  const diagram = document.createElement('button');
  diagram.type = 'button';
  diagram.className = 'execution-diagram';
  diagram.textContent = 'Diagram';
  execution.root.firstElementChild.append(diagram);
  let state = { status: 'running', steps: [] };
  execution.update(state);
  diagram.addEventListener('click', () => openChart(diagram, question, state));
  scrollToLatest();
  let job;
  let previousAnswer;
  try {
    const history = historyWindow
      ? conversation.slice(-historyWindow).map(([query, reply]) => [query, reply.slice(0, 3000)])
      : [];
    const response = await fetch('/api/questions', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, history, history_summary: historySummary }) });
    job = await response.json();
    if (!response.ok) throw new Error(job.error || 'The question could not be sent.');
    historyWindow = job.history_window || 0;
    execution.identify(job.id);
    while (state.status === 'running') {
      await new Promise((resolve) => setTimeout(resolve, 400));
      const poll = await fetch('/api/jobs/' + job.id);
      state = await poll.json();
      if (!poll.ok) throw new Error(state.error || 'The execution status is unavailable.');
      if (state.evaluation) window.showEvaluationRun?.(state.evaluation);
      const follow = nearLatest();
      execution.update(state);
      if (chartTrigger === diagram) drawState(question, state);
      const answer = state.result?.answer;
      if (answer && (answer !== previousAnswer || state.status === 'complete')) {
        bot.innerHTML = answerHtml(state.result);
        previousAnswer = answer;
      } else if (!answer && state.status === 'running') {
        const label = state.steps?.at(-1)?.label;
        if (label && bot.firstElementChild.textContent !== label) bot.firstElementChild.textContent = label;
      }
      if (follow) scrollToLatest();
    }
    if (state.status !== 'complete') throw new Error(state.error || 'The request failed.');
    if (!state.evaluation) window.showEvaluationUnavailable?.();
    if (!state.result.answer) bot.innerHTML = answerHtml(state.result);
    if (state.result.answer) {
      conversation.push([question, state.result.answer]);
      historySummary = state.result.history_summary || '';
    }
  } catch (error) {
    const follow = nearLatest();
    state = { ...state, status: 'error', error: error.message };
    execution.update(state);
    bot.innerHTML = `<p class="note">${esc(error.message)}</p>`;
    if (chartTrigger === diagram) flowStatus.textContent = error.message;
    if (follow) scrollToLatest();
  } finally {
    send.disabled = false;
    if (job?.id) window.refreshExecutions?.(job.id);
  }
}

function openChart(button, question, state) {
  chartTrigger = button;
  flow.hidden = false;
  $('workspace').inert = true;
  $('flow-title').textContent = question;
  drawChart();
  drawState(question, state);
  $('close').focus({ preventScroll: true });
}
function closeChart() {
  flow.hidden = true;
  $('workspace').inert = false;
  chartTrigger?.focus({ preventScroll: true });
  chartTrigger = null;
}

form.addEventListener('submit', (event) => {
  event.preventDefault();
  const question = input.value.trim();
  if (!question || send.disabled) return;
  input.value = '';
  input.style.height = '';
  ask(question);
});
// Enter sends, Shift+Enter makes a new line, and the box grows with the text
input.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); form.requestSubmit(); }
});
input.addEventListener('input', () => { input.style.height = ''; input.style.height = input.scrollHeight + 'px'; });
$('examples')?.addEventListener('click', (event) => { if (event.target.tagName === 'BUTTON') ask(event.target.textContent); });
$('close').addEventListener('click', closeChart);
flow.addEventListener('click', (event) => { if (event.target === flow) closeChart(); });
document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && !flow.hidden) closeChart(); });
window.addEventListener('resize', fit);
