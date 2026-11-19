// Chat polls the lightweight job status. Inline drill-downs load the execution
// snapshot on demand, and the expanded diagram uses the same recorded steps.

// The flowchart is drawn in a fixed space of 1260 x 560 and zoomed to fit.
// Routing is a decision: the search path goes up through search, filter and
// rank, the direct path goes straight on to the answer.
const W = 1260, H = 560, TOP = 90, MID = 290;

const NODES = [
  { id: 'input', name: 'Your question', by: '', icon: 'chat', x: 85, y: MID },
  { id: 'route', name: 'Understand', by: 'FunctionGemma', icon: 'gemma', model: true, decision: true, x: 260, y: MID },
  { id: 'search', name: 'Search', by: 'Words + meaning (BM25, BGE-M3)', icon: 'search', x: 440, y: TOP },
  { id: 'filter', name: 'Filter', by: 'Your requirements', icon: 'filter', x: 620, y: TOP },
  { id: 'rank', name: 'Sort', by: 'Combine the lists (RRF)', icon: 'rank', x: 800, y: TOP },
  { id: 'answer', name: 'Write', by: 'gpt-oss:20b', icon: 'openai', model: true, x: 990, y: MID },
  { id: 'check', name: 'Check', by: 'Cited = found?', icon: 'check', x: 1170, y: MID },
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
    out.filter = Object.keys(metadataFilters).length ? chips(metadataFilters) : '<span class="dim">No requirements</span>';
    const funnel = data('BM25 database search').filter_funnel;
    if (funnel?.steps?.length) {
      out.filter += `<span class="dim">${number(funnel.total)} programmes → ${number(funnel.matched)} meet all</span>`;
    }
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
    out.rank = '<span class="dim">Combines the word and meaning lists, then the broadcasters</span>' +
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

// ---------------------------------------------------------------------------
// How the answer was found, in plain words (data from retrieval/explain.py)
// ---------------------------------------------------------------------------

const number = (n) => Number(n).toLocaleString('en');

// An ISO time as the viewer's local time: "Wed 19 Nov, 20:15", or only "21:00"
function when(iso, timeOnly = false) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  const time = date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  return timeOnly ? time : date.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }) + ', ' + time;
}
const listWords = (items) => items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items.at(-1);

// One sentence for where and how it searched
function searchedSentence(ex) {
  const where = ex.source ? broadcaster(ex.source) : listWords((ex.searched || []).map(broadcaster)) || 'the catalogues';
  if (ex.title_lookup) return `Looked up the title <q>${esc(ex.text)}</q> in ${esc(where)}.`;
  if (ex.live) return `Searched the TV guide of ${esc(where)}` + (ex.text ? ` for <q>${esc(ex.text)}</q>.` : '.');
  return ex.text ? `Searched ${esc(where)} for <q>${esc(ex.text)}</q>.` : `Searched ${esc(where)} by your requirements only.`;
}

// The funnel: how many programmes each requirement left, and what dropping one would give
function funnelHtml(funnel) {
  if (!funnel?.steps?.length) return '';
  const rows = [`<li><span>All ${esc(funnel.label || 'programmes searched')}</span><b>${number(funnel.total)}</b></li>`]
    .concat(funnel.steps.map((step) =>
      `<li class="${step.remaining ? '' : 'zero'}"><span>${esc(step.wanted)}</span><b>${number(step.remaining)}</b></li>`));
  const relax = funnel.matched ? [] : funnel.relax.filter((item) => item.would_match).sort((a, b) => b.would_match - a.would_match);
  const hint = relax.length
    ? `<p class="how-hint">Without <q>${esc(relax[0].wanted)}</q>, ${number(relax[0].would_match)} programme${relax[0].would_match === 1 ? '' : 's'} would match.</p>` : '';
  return `<details class="how-funnel"><summary>How your requirements narrowed it down</summary><ol class="funnel">${rows.join('')}</ol>${hint}</details>`;
}

function explainHtml(ex, programmes) {
  if (!ex) return '';
  if (ex.tool === 'llm_answer') {
    return '<aside class="how"><p class="how-line">Answered directly. This question did not need a programme search.</p></aside>';
  }
  const asked = (ex.constraints || []).map((item) => `<span class="req">${esc(item.wanted)}</span>`).join('');
  const unmet = programmes.some((p) => (p.checks || []).some((check) => !check.ok));
  const matched = ex.funnel ? ex.funnel.matched : null;
  let outcome;
  if (!ex.found) {
    outcome = ex.constraints?.length
      ? '<p class="how-line warn">No programme met all of your requirements.</p>'
      : '<p class="how-line warn">No programme matched.</p>';
  } else if (unmet) {
    outcome = '<p class="how-line warn">Some programmes below do not meet every requirement. See the ✗ on each card.</p>';
  } else if (ex.constraints?.length) {
    outcome = `<p class="how-line ok">${matched != null ? number(matched) + ' programme' + (matched === 1 ? '' : 's') + ' met' : 'The programmes below meet'} all of your requirements.</p>`;
  } else {
    outcome = '';
  }
  return `<aside class="how" aria-label="How I found this"><p class="how-title">How I found this</p>` +
    `<p class="how-line">${searchedSentence(ex)}</p>` +
    (asked ? `<p class="how-line">Your requirements: <span class="reqs">${asked}</span></p>` : '') +
    outcome + funnelHtml(ex.funnel) + '</aside>';
}

// Why one programme is here: its requirements and where each search ranked it
function cardChecks(p) {
  const checks = p.checks || [];
  if (!checks.length) return '';
  return '<span class="checks">' + checks.map((check) =>
    `<span class="check ${check.ok ? 'ok' : 'no'}" title="${check.ok ? 'Meets' : 'Does not meet'}: ${esc(check.wanted)}">` +
    `${check.ok ? '✓' : '✗'} ${esc(check.wanted)}${!check.ok && check.actual ? ` <em>(${esc(check.actual)})</em>` : ''}</span>`).join('') + '</span>';
}

function cardWhy(p) {
  const why = p.why || {};
  const parts = [];
  if (why.title_match) parts.push('its title is in your question');
  if (why.guide) parts.push('it is in the TV guide for the time you asked');
  if (why.bm25 && why.dense) parts.push(`matched your words (#${why.bm25} in keyword search) and your meaning (#${why.dense} in meaning search)`);
  else if (why.bm25) parts.push(`matched your words (#${why.bm25} in keyword search)`);
  else if (why.dense) parts.push(`matched your meaning (#${why.dense} in meaning search)`);
  if (why.requirements_only && !why.guide) parts.push('it meets your requirements (there were no search words, so the list is in catalogue order)');
  return parts.length ? `<span class="why">Why here: ${esc(listWords(parts))}.</span>` : '';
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
      p.start_time && 'On air ' + when(p.start_time) + (p.end_time ? '–' + when(p.end_time, true) : ''),
      p.available_until && 'Available until ' + when(p.available_until),
      p.metadata_missing?.length && 'Not given by the broadcaster: ' + p.metadata_missing.join(', ')].filter(Boolean);
    const url = p.url || p.live_url || '';
    const link = /^https?:\/\//.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener">${p.url ? 'Watch' : 'Live channel'}</a>` : '';
    const about = p.description ? `<span class="about">${esc(p.description)}</span>` : '';
    return `<div class="card"><span class="n">${i + 1}</span><span class="t">${esc(p.title)}</span>` +
      `<span class="meta"><span class="badge">${esc(broadcaster(p.source))}</span>${esc(facts.join(' \u00b7 '))}${link}</span>` +
      cardChecks(p) + about + cardWhy(p) + '</div>';
  }).join('');
  return explainHtml(result.explanation, programmes) + blocks + (cards ? `<div class="cards">${cards}</div>` : '');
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
  diagram.textContent = 'Show the whole pipeline';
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
    if (state.replay_of) {
      bot.insertAdjacentHTML('beforebegin', `<p class="replay-note">Demo: no recording of this question, so this replays “${esc(state.replay_of)}”.</p>`);
    }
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
// In demo mode the examples are the recorded questions, so each one replays its own run
fetch('/api/status').then((response) => response.json()).then((status) => {
  if (!status.demo || !status.examples?.length || !$('examples')) return;
  $('examples').innerHTML = status.examples.map((question) => `<button type="button">${esc(question)}</button>`).join('');
  $('examples').insertAdjacentHTML('afterend', '<p class="replay-note">Demo mode: these questions replay recorded answers.</p>');
}).catch(() => {});
$('close').addEventListener('click', closeChart);
flow.addEventListener('click', (event) => { if (event.target === flow) closeChart(); });
document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && !flow.hidden) closeChart(); });
window.addEventListener('resize', fit);
