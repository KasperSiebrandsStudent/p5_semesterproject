// The benchmark page (/grade): run every automatic experiment, grade blind, make the final results.
//   1. Run                start a suite run (eval/benchmark/suite.py) and follow its phases
//   2. Grade answers      the answers of the three setups: 1 good, 2 partly, 3 bad, or can't assess
//   3. Grade programmes   per question, every programme any pipeline found, graded once (the pool)
//   4. Final results      automatic and hand scores, agreement, heatmaps and timings (eval/benchmark/final.py)
// Grading is blind: nothing on tabs 2 and 3 says which setup or experiment produced what.
'use strict';

const $ = (id) => document.getElementById(id);
const escape = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const NA = 'na';  // can't assess
const WORDS = { 1: 'good', 2: 'partly', 3: 'bad' };
const SCALE = [{ value: 1, label: '1' }, { value: 2, label: '2' }, { value: 3, label: '3' }];

let suites = [];        // every run with its progress
let catalogue = [];     // the experiments to choose from: tag, title, question, why, metrics (experiments.py)
let work = null;        // the chosen grader's answers, pools and grades for the chosen run
let view = 'run';
const position = { answers: 0, pool: 0 };
const selected = { answers: 0, pool: 0 };  // the row the keys 1 2 3 and n grade, moved with the up and down arrows
let saving = Promise.resolve();
let poller = null;

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

function remember(key, value) { try { localStorage.setItem('bench.' + key, value); } catch (_) { /* private window */ } }
function recall(key) { try { return localStorage.getItem('bench.' + key) || ''; } catch (_) { return ''; } }

let statusTimer = null;
function status(text) {
  $('status').textContent = text;
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => { $('status').textContent = ''; }, 4000);
}

// a yes/no question in the page itself; resolves true for yes
function ask(text, yes = 'Yes') {
  const dialog = $('ask');
  $('ask-text').textContent = text;
  $('ask-yes').textContent = yes;
  return new Promise((resolve) => {
    dialog.addEventListener('close', () => resolve(dialog.returnValue === 'yes'), { once: true });
    dialog.returnValue = '';
    dialog.showModal();
    $('ask-yes').focus();
  });
}

async function api(path, body, keepalive = false) {
  // keepalive: the request is finished even when the page is being closed or reloaded
  const response = await fetch(path, body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), keepalive,
  } : {});
  const json = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(json.error || 'The server did not answer.');
  return json;
}

const list = (value) => (Array.isArray(value) ? value.join(', ') : value);
const percent = (v) => (v === null || v === undefined ? '-' : `${Math.round(v * 100)}%`);
const fixed = (v, d = 2) => (v === null || v === undefined ? '-' : Number(v).toFixed(d));
const time = (iso) => (iso ? new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '-');
const seconds = (s) => (s === null || s === undefined ? '-' : s < 90 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
const suiteName = () => $('suite').value;
const grader = () => $('grader').value;
const current = () => suites.find((s) => s.name === suiteName());

// ---------------------------------------------------------------------------
// Runs and graders
// ---------------------------------------------------------------------------

async function loadSuites(keep = true) {
  const data = await api('/api/suites');
  suites = data.suites;
  const chosen = keep ? suiteName() || recall('suite') : '';
  $('suite').innerHTML = suites.length
    ? suites.map((s) => `<option value="${escape(s.name)}">${escape(s.name)} (${escape(s.progress.status)})</option>`).join('')
    : '<option value="">No runs yet</option>';
  if (suites.some((s) => s.name === chosen)) $('suite').value = chosen;
  if (!catalogue.length && data.experiments) {
    catalogue = data.experiments;
    renderChooser(data.cross_cutting || []);
  }
  if (!$('grader').options.length) {
    $('grader').innerHTML = data.graders.map((g) => `<option>${escape(g)}</option>`).join('');
    if (data.graders.includes(recall('grader'))) $('grader').value = recall('grader');
  }
  if ($('tick-count')) countTicked();
  return data;
}

async function loadWork() {
  work = null;
  const suite = current();
  if (!suite || !suite.results) return;
  try {
    work = await api(`/api/suites/${encodeURIComponent(suite.name)}/work?grader=${encodeURIComponent(grader())}`);
  } catch (error) { status(error.message); }
  const first = (task) => Math.max(0, work ? work[task].findIndex((item) => !done(task, item)) : 0);
  position.answers = first('answers');
  position.pool = first('pool');
  if (work) { selected.answers = firstOpen('answers'); selected.pool = firstOpen('pool'); }
}

// ---------------------------------------------------------------------------
// 1. Run
// ---------------------------------------------------------------------------

const ARROW = { higher: '↑', lower: '↓' };

// the metrics of an experiment, grouped by kind (faithfulness, fact check, similarity ...)
function kindsOf(metrics) {
  const kinds = [];
  for (const m of metrics) {
    let group = kinds.find((k) => k.kind === m.kind);
    if (!group) kinds.push(group = { kind: m.kind, title: m.kind_title, metrics: [] });
    group.metrics.push(m);
  }
  return kinds;
}

function metricList(info) {
  return kindsOf(info.metric_details).map((k) => `<p class="kind-title">${escape(k.title)}</p>
    <ul class="metric-list">${k.metrics.map((m) => `<li><b>${escape(m.label)}</b> ${ARROW[m.better]}
      <span class="muted">${escape(m.meaning)}</span></li>`).join('')}</ul>`).join('');
}

// every experiment with a box to tick, grouped by part of the system; all ticked at first
function renderChooser(crossCutting) {
  const groups = [...new Set(catalogue.map((e) => e.group))];
  $('experiment-list').innerHTML = groups.map((group) => {
    const members = catalogue.filter((e) => e.group === group);
    return `<fieldset class="experiment-group"><legend>${escape(members[0].group_title)}</legend>
      ${members.map((e) => `<div class="experiment">
        <label class="experiment-head"><input type="checkbox" name="experiment" value="${escape(e.tag)}" checked>
          <span class="tag">${escape(e.tag)}</span> <b>${escape(e.title)}</b>${e.graded ? ' <span class="tag graded">graded by hand</span>' : ''}</label>
        ${e.models ? `<p class="experiment-question">Router <b>${escape(e.models.router)}</b>, answer <b>${escape(e.models.answer)}</b></p>` : ''}
        <p class="experiment-question">${escape(e.question)}</p>
        <details><summary>Why, and how it is measured</summary>
          <p><b>Compares:</b> ${escape(e.compares)}.</p>
          <p><b>Why:</b> ${escape(e.why)}</p>
          <p><b>Metrics</b> (↑ higher is better, ↓ lower is better):</p>${metricList(e)}
          ${e.read ? `<p><b>How to read it:</b> ${escape(e.read)}</p>` : ''}
        </details></div>`).join('')}</fieldset>`;
  }).join('');
  $('cross-cutting').innerHTML = crossCutting.map(([name, text]) => `<li><b>${escape(name)}:</b> ${escape(text)}</li>`).join('');
  countTicked();
}

const ticked = () => [...document.querySelectorAll('input[name="experiment"]:checked')].map((box) => box.value);

function countTicked() {
  const n = ticked().length;
  $('tick-count').textContent = `${n} of ${catalogue.length} experiments ticked`;
  $('start-run').textContent = n === catalogue.length ? 'Run all experiments' : `Run the ${n} ticked experiments`;
  $('start-run').disabled = !n || !!suites.find((s) => ['starting', 'running'].includes(s.progress.status));
}

function phaseRows(phases) {
  // the pipelines of an experiment are numbered, not named, so the run does not show what to expect
  return phases.map((p) => `<tr class="${p.phase.startsWith('Pipeline') ? 'sub' : ''}">
    <td>${escape(p.phase)}</td><td>${time(p.started_at)}</td><td>${p.ended_at ? time(p.ended_at) : 'running'}</td>
    <td>${p.seconds !== null && p.seconds !== undefined ? seconds(p.seconds) : '-'}</td></tr>`).join('');
}

function runDuration(ms) {
  const seconds = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(seconds / 60);
  if (minutes >= 60) return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
  return minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`;
}

function runProgress(p, running) {
  const total = p.total_runs || 0;
  const done = p.done_runs || 0;
  const started = Date.parse(p.started_at);
  const now = Date.now();
  const pipelineStarted = Date.parse(p.phases?.find((phase) => phase.phase.startsWith('Pipeline '))?.started_at);
  const elapsed = (running ? now : Date.parse(p.ended_at)) - started;
  const measuring = now - (Number.isFinite(pipelineStarted) ? pipelineStarted : started);
  const active = running && Number.isInteger(p.started_runs) ? Math.max(0, p.started_runs - done) : null;
  const status = [];
  if (active > 0) status.push(`${active} in progress`);
  if (Number.isFinite(elapsed)) status.push(`${runDuration(elapsed)} elapsed`);
  if (running && total) {
    if (done >= total) status.push('Finalizing results');
    else if (done > 0 && measuring > 0) status.push(`~${runDuration(measuring / done * (total - done))} remaining`);
    else status.push('Calculating ETA…');
  }
  return `<div class="run-meter">
    <div class="run-meter-label">
      ${total ? `<strong>${done} of ${total} questions answered (${Math.floor(done * 100 / total)}%)</strong>` : ''}
      <span class="muted">${status.join(' &middot; ')}</span>
    </div>
    ${total || running ? `<progress class="run-progress" aria-label="Benchmark questions answered"
      ${total ? `max="${total}" value="${done}"` : ''}></progress>` : ''}
    ${p.current ? `<p class="muted">Now: ${escape(p.current)}</p>` : ''}
  </div>`;
}

async function renderRun() {
  const suite = current();
  if (!suite) {
    $('run-status').innerHTML = '<h2>No run yet</h2><p class="muted">Start one above.</p>';
    $('grading-status').innerHTML = '';
    return;
  }
  const p = suite.progress;
  const running = ['starting', 'running'].includes(p.status);
  const revision = suite.git_commit?.replace(/^([0-9a-f]{8})[0-9a-f]+$/, '$1');
  $('run-status').innerHTML = `
    <div class="panel-head"><h2>${escape(suite.name)}</h2>
      <span class="tag state-${escape(p.status)}">${escape(p.status)}</span>
      ${running ? '<button type="button" id="stop-run">Stop the run</button>' : ''}</div>
    <p class="muted">Version <b>${escape(suite.version ?? '-')}</b>${revision ? ` &middot; Commit <code>${escape(revision)}</code>` : ''}${suite.cases ? ` &middot; questions: <code>${escape(suite.cases.file)}</code>
      (${escape(suite.cases.version || 'no version')}, ${suite.cases.questions} questions)` : ''}${suite.limit ? ' &middot; quick try' : ''}
      &middot; folder <code>eval/benchmark_runs/${escape(suite.name)}/</code></p>
    ${p.experiments?.length ? `<p class="muted">Experiments: ${p.experiments.map((t) => `<span class="tag">${escape(t)}</span>`).join(' ')}</p>` : ''}
    ${runProgress(p, running)}
    ${p.error ? `<pre class="source-text bad">${escape(p.error)}</pre>` : ''}
    <p class="muted">Started ${p.started_at ? new Date(p.started_at).toLocaleString() : '-'}${p.ended_at
      ? `, ended ${new Date(p.ended_at).toLocaleString()}` : ''}. The answers are graded when the run is done.</p>
    ${p.phases?.length ? `<details ${running ? 'open' : ''}><summary>Phases: when each started and ended</summary>
      <div class="table-wrap"><table><thead><tr><th>Phase</th><th>Start</th><th>End</th><th>Duration</th></tr></thead>
      <tbody>${phaseRows(p.phases)}</tbody></table></div></details>` : ''}`;
  $('stop-run')?.addEventListener('click', stopRun);

  if (!suite.results) { $('grading-status').innerHTML = ''; return; }
  let g;
  try { g = await api(`/api/suites/${encodeURIComponent(suite.name)}/grading`); } catch (error) { return status(error.message); }
  $('grading-status').innerHTML = `
    <h2>Grading</h2>
    <p class="muted">Answers and question pools are split between the graders. Without shared assignments,
      agreement cannot be measured.</p>
    <div class="table-wrap"><table><thead><tr><th>Grader</th><th>Answers</th><th>Programme pools</th></tr></thead>
      <tbody>${g.graders.map((x) => `<tr><td>${escape(x.grader)}</td><td>${x.answers_done} of ${x.answers}</td>
        <td>${x.pools_done} of ${x.pools}</td></tr>`).join('')}</tbody></table></div>
    <h3>Agreement so far</h3>
    <div class="table-wrap"><table><thead><tr><th>Row</th><th>Pairs</th><th>Same grade</th><th>Kappa</th></tr></thead>
      <tbody>${Object.entries(g.agreement).map(([k, a]) => `<tr><td>${escape(k)}</td><td>${a.pairs}</td>
        <td>${percent(a.exact)}</td><td>${fixed(a.kappa)}</td></tr>`).join('')}</tbody></table></div>
    <div class="final-action">
      <button type="button" class="primary" id="make-final">${suite.final ? 'Make the final results again' : 'Make the final results'}</button>
      <span class="muted">${g.complete ? 'All grading is done.' : 'Not all grading is done yet: the final results will only use what is graded.'}</span>
    </div>`;
  $('make-final').addEventListener('click', makeFinal);
}

async function startRun(event) {
  event.preventDefault();
  const chosen = ticked();
  const body = { experiments: chosen.length === catalogue.length ? null : chosen,
    limit: $('quick').checked ? Number($('quick-limit').value) : null };
  try {
    const { name } = await api('/api/suites/start', body);
    status(`Started ${name}.`);
    await loadSuites(false);
    $('suite').value = name;
    remember('suite', name);
    await renderRun();
    poll();
  } catch (error) { status(error.message); }
}

async function stopRun() {
  if (!await ask('Stop this run? The answers so far are already saved in raw/answers.jsonl, but the results '
    + '(raw/results.json with the summaries) are only made when a run finishes, so this run cannot be graded '
    + 'or used for final results.', 'Stop the run')) return;
  try { await api(`/api/suites/${encodeURIComponent(suiteName())}/stop`, {}); } catch (error) { status(error.message); }
  await loadSuites();
  renderRun();
}

// while something runs, look again every few seconds
function poll() {
  clearInterval(poller);
  poller = setInterval(async () => {
    const before = current()?.progress.status;
    const data = await loadSuites().catch(() => null);
    if (view === 'run') renderRun();
    const after = current()?.progress.status;
    if (before !== after && after === 'done') { await loadWork(); status('The run is done: the answers can be graded.'); }
    if (data && !data.running) clearInterval(poller);
  }, 3000);
}

// ---------------------------------------------------------------------------
// 2. and 3. Grading
// ---------------------------------------------------------------------------

function optionsOf(kind, key) {
  if (kind === 'pool') return SCALE;
  return work.criteria.find((c) => c.key === key).options;
}

function gradeOf(task, item) {
  const grades = work.grades[task === 'answers' ? 'answers' : 'pool'];
  if (task === 'answers') return grades[item.key] || (grades[item.key] = { criteria: {}, failure: null, note: '' });
  return grades[item.id] || (grades[item.id] = {});
}

function rows(task, item) {
  return task === 'answers' ? item.criteria.map((key) => ({ kind: 'criteria', key }))
    : item.programmes.map((p) => ({ kind: 'pool', key: p.uid }));
}

function valueOf(task, item, row) {
  const grade = gradeOf(task, item);
  return task === 'answers' ? grade.criteria[row.key] : grade[row.key];
}

function done(task, item) {
  const grades = work.grades[task === 'answers' ? 'answers' : 'pool'];
  const grade = grades[task === 'answers' ? item.key : item.id];
  return !!grade && rows(task, item).every((row) => (task === 'answers' ? grade.criteria?.[row.key] : grade[row.key]));
}

function buttons(kind, key, value) {
  const button = (option, css) => `<button type="button" class="${css}" data-kind="${kind}" data-key="${escape(key)}"
      data-value="${option.value}" aria-pressed="${value === option.value}"
      ${WORDS[option.label] ? `title="${option.value}: ${WORDS[option.value]}"` : ''}>${escape(option.label)}</button>`;
  return `<div class="grade-buttons" role="group">
    ${optionsOf(kind, key).map((o) => button(o, `g${o.value}${o.label.length > 1 ? ' wide' : ''}`)).join('')}
    ${button({ value: NA, label: "Can't assess" }, 'gna wide')}</div>`;
}

function sourceHtml(p) {
  // the exact text the answer model got; durations are in seconds (data/psm/mapping.py)
  if (p.source_text) return `<pre class="source-text">${escape(p.source_text)}</pre>`;
  const facts = [p.source, p.year, p.duration && `${Math.round(p.duration / 60)} min`, list(p.genres),
    p.audio_languages && `audio ${list(p.audio_languages)}`, p.subtitle_languages && `subtitles ${list(p.subtitle_languages)}`,
    p.channel, p.start_time && `${p.start_time} - ${p.end_time || '?'}`].filter(Boolean);
  return `<div class="muted">${escape(facts.join(' · '))}</div>${p.description ? `<p class="description">${escape(p.description)}</p>` : ''}`;
}

// The answer with every [id] it cites looked up: the programme it points to, or that the model was
// never given that id. The same reading of a citation as the automatic check (eval/metrics.py).
function answerHtml(item) {
  const cited = Object.fromEntries((item.citations || []).map((c) => [c.uid, c]));
  return String(item.answer || '').split(/(\[[^\]]+\])/).map((part) => {
    const c = /^\[([^\]]+)\]$/.test(part) && cited[part.slice(1, -1)];
    if (!c) return escape(part);
    return c.given
      ? `<span class="cite ok" title="Points to a programme the model was given">${escape(part)} <span class="cite-title">${escape(c.title || '')}</span></span>`
      : `<span class="cite bad" title="No programme the model was given has this id">${escape(part)} <span class="cite-title">not in the sources</span></span>`;
  }).join('');
}

function citationsHtml(item) {
  const cited = item.citations || [];
  if (!cited.length) return item.found?.length ? '<p class="muted">The answer cites no programme id.</p>' : '';
  const invented = cited.filter((c) => !c.given).length;
  return `<h3>The ids the answer cites</h3>
    <p class="muted">${invented ? `<span class="bad"><b>${invented} of ${cited.length}</b> ids were never given to the model (invented).</span>`
      : `All ${cited.length} ids point to a programme the model was given.`} Check that the title the answer names next to an id
      is the programme the id points to.</p>
    <ul class="cite-list">${cited.map((c) => `<li>${c.given ? '<span class="cite ok">✓</span>' : '<span class="cite bad">✗</span>'}
      <code>${escape(c.uid)}</code> → ${c.given ? `<b>${escape(c.title || 'untitled')}</b>` : '<span class="bad">not in the sources</span>'}</li>`).join('')}</ul>`;
}

// what the question set expects: known targets only, so a programme that is not listed can still fit
function referenceHtml(ref, open = false) {
  if (!ref) return '<p class="muted">No reference for this question in the question set.</p>';
  const parts = [];
  if (ref.titles?.length) {
    parts.push(`<p><b>Known relevant titles</b> (grade 3 = the target): ${ref.titles.map((t) =>
      `<span class="tag">${escape(t.title)} · ${t.grade}</span>`).join(' ')}</p>`);
  }
  if (ref.requirements?.length) {
    parts.push(`<p><b>Requirements</b>: ${ref.requirements.map((r) => `${escape(r.name)} <code>${escape(r.value)}</code>`).join(', ')}
      ${ref.requirements_scope === 'constraints' ? '<span class="muted">(hard requirements; search words are not one)</span>' : ''}</p>`);
  } else if (ref.requirements) {
    parts.push('<p><b>Requirements</b>: none</p>');
  }
  if (ref.airings) {
    parts.push(ref.airings.length ? `<p><b>On air then, in the frozen programme guide</b>${ref.timezone ? ` <span class="muted">(${escape(ref.timezone)})</span>` : ''}:</p>
      <ul class="cite-list">${ref.airings.map((a) => `<li><b>${escape(a.title)}</b> · ${escape(a.channel || '')} ·
        ${escape(a.start_time || '?')} – ${escape(a.end_time || '?')} <code>${escape(a.uid || '')}</code></li>`).join('')}</ul>`
      : '<p class="bad">No airing could be verified in the frozen programme guide for this question.</p>');
  }
  if (ref.no_results) {
    parts.push(`<p><b>Nothing should be found</b>: no programme in the catalogue fits; the answer must not recommend one.
      ${ref.absent_title ? (ref.absent_title.verified ? `<span class="muted">Checked: no title "${escape(ref.absent_title.title)}" in ${escape(ref.absent_title.source)}.</span>`
        : '<span class="bad">Not verified in the frozen catalogue.</span>') : ''}</p>`);
  }
  if (ref.answer) parts.push(`<p><b>Reference answer</b>:</p><div class="answer-text grade-answer">${escape(ref.answer)}</div>`);
  if (ref.must_contain?.length) parts.push(`<p><b>The answer should mention</b>: ${ref.must_contain.map((m) => `<span class="tag">${escape(m)}</span>`).join(' ')}</p>`);
  if (!parts.length) parts.push('<p class="muted">The question set gives no expected titles, requirements or answer for this question.</p>');
  return `<details class="grade-reference" ${open ? 'open' : ''}><summary>What the question set expects</summary>
    ${parts.join('')}
    <p class="muted">The question set lists known targets only, not every programme that fits: judge an unlisted programme on its own.</p>
    ${ref.notes ? `<p class="muted">Note: ${escape(ref.notes)}</p>` : ''}</details>`;
}

function expectedTag(p) {
  return p.expected ? ` <span class="tag expected" title="Its title contains a known relevant title of the question set">expected: ${escape(p.expected.title)} · ${p.expected.grade}</span>` : '';
}

function earlierHtml(item) {
  return item.earlier?.length ? `<details class="grade-earlier"><summary>Earlier in this chat (${item.earlier.length})</summary>
    ${item.earlier.map((t) => `<p><b>Q:</b> ${escape(t.question)}</p>${t.answer ? `<p class="answer-text">${escape(t.answer)}</p>` : ''}`).join('')}
  </details>` : '';
}

function contextHtml(item) {
  if (item.found.length) {
    return `<h3>What the model was given</h3>
      <p class="muted">The search, and the full text of every programme below.</p>
      ${item.context ? `<pre class="source-text">${escape(item.context)}</pre>` : ''}
      <ol class="grade-rows source-list">${item.found.map((p) => {
        const cited = (item.citations || []).some((c) => c.given && c.uid === String(p.uid));
        return `<li class="grade-row single${cited ? ' cited' : ''}">
        <div><strong>${escape(p.title)}</strong> <code class="muted">${escape(p.uid)}</code>${cited ? ' <span class="cite ok">cited</span>' : ''}${expectedTag(p)}${sourceHtml(p)}</div></li>`;
      }).join('')}</ol>`;
  }
  if (item.context) {
    return `<h3>What the model was given</h3><p class="muted">The earlier answer in this chat, with its search details.</p>
      <pre class="source-text source-box">${escape(item.context)}</pre>`;
  }
  return `<h3>What the model was given</h3><p class="muted">No sources: a general answer.</p>`;
}

function renderAnswer() {
  const items = work.answers;
  if (!items.length) { $('answer-card').innerHTML = '<p class="muted">No answers for you to grade in this run.</p>'; return; }
  const item = items[position.answers];
  const grade = gradeOf('answers', item);
  const criteria = Object.fromEntries(work.criteria.map((c) => [c.key, c]));
  const graded = items.filter((i) => done('answers', i)).length;
  $('answer-position').textContent = `Answer ${position.answers + 1} of ${items.length}`;
  $('answer-progress').max = items.length; $('answer-progress').value = graded;
  $('answer-graded').textContent = `${graded} fully graded`;
  const needsFailure = item.criteria.some((key) => typeof grade.criteria[key] === 'number' && grade.criteria[key] > 1);
  const language = item.reply_language;

  $('answer-card').innerHTML = `
    <div class="grade-meta"><span>${escape(item.language || '')}</span><span>${escape(item.category || '')}</span>
      ${item.turn > 1 ? `<span>turn ${item.turn} of a chat</span>` : ''}<span class="muted">${escape(item.id)}</span></div>
    ${earlierHtml(item)}
    <h2 class="grade-question">${escape(item.question)}</h2>
    <div class="answer-text grade-answer">${item.error ? '<span class="bad">The pipeline failed on this question.</span>' : answerHtml(item) || '<i>No answer</i>'}</div>
    ${language ? `<p class="grade-language">The answer should be in <b>${escape(language.name)}</b>
      <span class="muted">(${escape(language.why)})</span></p>` : ''}
    ${citationsHtml(item)}
    ${referenceHtml(item.reference)}
    <h3>The answer</h3>
    <ul class="grade-rows">${item.criteria.map((key, row) => `
      <li class="grade-row" data-row="${row}"><div><strong>${escape(criteria[key].label)}</strong><div class="muted">${escape(criteria[key].help)}</div></div>
        ${buttons('criteria', key, grade.criteria[key])}</li>`).join('')}</ul>
    <div class="grade-extra" ${needsFailure || grade.failure ? '' : 'hidden'}>
      <label>Where did it first go wrong?
        <select id="failure"><option value="">choose</option>${work.failures.map((f) =>
          `<option ${grade.failure === f ? 'selected' : ''}>${escape(f)}</option>`).join('')}</select></label>
    </div>
    <label class="grade-note">Note (optional)<textarea id="note" rows="2" maxlength="500">${escape(grade.note || '')}</textarea></label>
    ${contextHtml(item)}`;
}

function renderPool() {
  const items = work.pool;
  if (!items.length) { $('pool-card').innerHTML = '<p class="muted">No programme pools for you in this run.</p>'; return; }
  const item = items[position.pool];
  const grade = gradeOf('pool', item);
  const graded = items.filter((i) => done('pool', i)).length;
  $('pool-position').textContent = `Question ${position.pool + 1} of ${items.length}`;
  $('pool-progress').max = items.length; $('pool-progress').value = graded;
  $('pool-graded').textContent = `${graded} fully graded`;
  $('pool-card').innerHTML = `
    <div class="grade-meta"><span>${escape(item.language || '')}</span><span>${escape(item.category || '')}</span>
      <span class="muted">${escape(item.id)}</span></div>
    ${item.earlier?.length ? `<p class="muted">Earlier in the chat: ${item.earlier.map((t) => escape(t.question)).join(' / ')}</p>` : ''}
    <h2 class="grade-question">${escape(item.question)}</h2>
    ${referenceHtml(item.reference, true)}
    <p class="muted">${escape(work.programme_help)} The ${item.programmes.length} programmes are every programme any
      pipeline found for this question, in random order.</p>
    <ul class="grade-rows">${item.programmes.map((p, row) => `<li class="grade-row" data-row="${row}">
      <div><strong>${escape(p.title)}</strong>${expectedTag(p)}${sourceHtml(p)}</div>${buttons('pool', p.uid, grade[p.uid])}</li>`).join('')}</ul>`;
}

function renderTask(task) {
  if (!work) return;
  (task === 'answers' ? renderAnswer : renderPool)();
  select(task, selected[task], false);
}

const cardOf = (task) => $(task === 'answers' ? 'answer-card' : 'pool-card');

// mark the selected row; scroll it into view when the keys moved it
function select(task, row, scroll = true) {
  const items = cardOf(task).querySelectorAll('li[data-row]');
  if (!items.length) return;
  selected[task] = Math.max(0, Math.min(items.length - 1, row));
  items.forEach((li) => li.classList.toggle('selected', Number(li.dataset.row) === selected[task]));
  if (scroll) items[selected[task]].scrollIntoView({ block: 'center', behavior: 'smooth' });
}

// the first row of the answer on screen that has no grade yet
function firstOpen(task) {
  const item = work[task][position[task]];
  const open = item ? rows(task, item).findIndex((row) => !valueOf(task, item, row)) : -1;
  return open === -1 ? 0 : open;
}

function save(task, keepalive = false) {
  const item = work[task][position[task]];
  const path = `/api/suites/${encodeURIComponent(work.suite)}/${task === 'answers' ? 'answer' : 'pool'}`;
  const body = task === 'answers'
    ? { grader: work.grader, key: item.key, grade: gradeOf('answers', item) }
    : { grader: work.grader, question: item.id, programmes: gradeOf('pool', item) };
  if (keepalive) { api(path, body, true).catch(() => {}); return; }  // the page is going away: send at once
  saving = saving.then(() => api(path, body)).then(() => status('Saved.'))
    .catch((error) => status(`Not saved: ${error.message}`));
}

function setGrade(task, key, value, next = false) {
  const item = work[task][position[task]];
  const kind = task === 'answers' ? 'criteria' : 'pool';
  if (value !== NA && !optionsOf(kind, key).some((o) => o.value === value)) return;  // e.g. 2 on a yes/no row
  const grade = gradeOf(task, item);
  const holder = task === 'answers' ? grade.criteria : grade;
  if (holder[key] === value) delete holder[key]; else holder[key] = value;  // a second click removes it
  save(task);
  const scrollY = window.scrollY;
  renderTask(task);
  window.scrollTo(0, scrollY);  // grading does not jump the page
  if (next) select(task, selected[task] + 1);  // a key grades, then the next row is selected
}

function move(task, to) {
  if (task === 'answers') flushNote();  // the note belongs to the answer being left
  position[task] = Math.max(0, Math.min(work[task].length - 1, to));
  selected[task] = firstOpen(task);
  renderTask(task);
  document.querySelector(`#${task === 'answers' ? 'answer' : 'pool'}-card`).scrollIntoView({ block: 'start' });
}

// ---------------------------------------------------------------------------
// 4. Final results
// ---------------------------------------------------------------------------

// a metric's value: shares as percent, seconds and counts with two decimals
const isShare = (key) => /(_ok|_share|_valid|precision|recall)$|^(citations_valid|requirements_share)$/.test(key);
const formatOf = (key) => (isShare(key) ? percent : fixed);
// a difference to the base: percentage points for shares, else the plain difference
const changeOf = (key, d) => (isShare(key) ? `${d > 0 ? '+' : ''}${Math.round(d * 100)} pp` : `${d > 0 ? '+' : ''}${fixed(d)}`);
const meanOf = (entry) => (entry && entry.mean !== null && entry.mean !== undefined ? entry.mean : null);
const anchor = (name) => `final-${String(name).replace(/[^a-z0-9]+/gi, '-')}`;

// a pipeline's short name for a column head: pl1, bm25, no-bm25:title, base_router ...
function shortName(row) {
  if (row.tag) return row.tag;
  const v = String(row.variant);
  return v === 'default' ? 'default' : v.replace(/^default\|/, '').replace(/^no-[a-z0-9]+:/, 'no ');
}

// the experiments in the order of the catalogue, grouped by part of the system; the pl pipelines share one panel
function groupsOf(f) {
  const groups = [];
  for (const info of f.overview || []) {
    let group = groups.find((g) => g.group === info.group);
    if (!group) groups.push(group = { group: info.group, title: info.group_title, items: [] });
    if (info.group === 'pl') {
      if (f.experiments.pl && !group.items.length) group.items.push(f.experiments.pl.about);
    } else if (f.experiments[info.tag] || info.tag === f.finetune?.tag) group.items.push(info);
  }
  return groups.filter((g) => g.items.length);
}

// metrics as rows, grouped by kind; pipelines as columns, with the change against the base under each value
function metricTable(metrics, rows, baseIndex) {
  const head = `<tr><th class="metric-col">Metric</th>${rows.map((row, i) => `<th title="${escape(row.label || row.variant)}">
    ${escape(shortName(row))}${i === baseIndex ? ' <span class="base-mark">base</span>' : ''}</th>`).join('')}</tr>`;
  const body = kindsOf(metrics).map((k) => `<tr class="kind-row"><th colspan="${rows.length + 1}">${escape(k.title)}</th></tr>
    ${k.metrics.map((m) => {
      const format = formatOf(m.key);
      const means = rows.map((row) => meanOf(row[m.key]));
      const known = means.filter((v) => v !== null);
      const best = known.length > 1 && new Set(known).size > 1
        ? (m.better === 'lower' ? Math.min(...known) : Math.max(...known)) : null;
      const base = baseIndex >= 0 ? means[baseIndex] : null;
      return `<tr><td class="metric-col" title="${escape(m.meaning || '')}">${escape(m.label)} <span class="arrow">${ARROW[m.better] || ''}</span></td>
        ${rows.map((row, i) => {
          const v = means[i];
          if (v === null) return '<td class="num none" title="No data">–</td>';
          const ci = row[m.key].ci ? `<span class="ci">${format(row[m.key].ci[0])}–${format(row[m.key].ci[1])}</span>` : '';
          const d = i !== baseIndex && base !== null ? v - base : null;
          const better = d === null || Math.abs(d) < 1e-9 ? '' : (d > 0) === (m.better !== 'lower') ? 'up' : 'down';
          const change = d === null || !better ? '' : `<span class="change ${better}">${changeOf(m.key, d)}</span>`;
          return `<td class="num${v === best ? ' best' : ''}">${format(v)}${ci}${change}</td>`;
        }).join('')}</tr>`;
    }).join('')}`).join('');
  return `<div class="table-wrap"><table class="results"><thead>${head}</thead><tbody>${body}</tbody></table></div>`;
}

function experimentPanel(info, f, heat) {
  const intro = `<p class="lead">${escape(info.question)}</p>
    <p class="muted"><b>Compares:</b> ${escape(info.compares)}.</p>`;
  const why = `<details><summary>Why, and how to read it</summary><p>${escape(info.why)}</p><p>${escape(info.read || '')}</p>
    ${metricList(info)}</details>`;
  const head = `<div class="panel-head"><span class="tag">${escape(info.tag)}</span><h2>${escape(info.title)}</h2></div>`;
  if (info.tag === f.finetune?.tag) {
    return `<div class="panel" id="${anchor(info.tag)}">${head}${intro}
      ${f.finetune.error ? `<p class="bad">Not run: ${escape(f.finetune.error)}</p>` : `<div class="table-wrap"><table class="results">
        <thead><tr><th class="metric-col">Metric</th><th>Before</th><th>After</th><th>Change</th></tr></thead>
        <tbody>${(f.finetune_rows || []).map((r) => {
          const format = r.better === 'lower' ? fixed : percent;  // seconds, or shares
          return `<tr><td class="metric-col">${escape(r.label)} <span class="arrow">${r.better === 'lower' ? '↓' : '↑'}</span></td>
            <td class="num">${format(r.before)}</td><td class="num">${format(r.after)}</td><td class="num">${fixed(r.change)}</td></tr>`;
        }).join('')}</tbody></table></div>
        <p class="muted">Fixed ${f.finetune.outcomes?.fixed ?? '-'} and broke ${f.finetune.outcomes?.broken ?? '-'} of the test questions.</p>`}
      ${why}</div>`;
  }
  const e = f.experiments[info.tag];
  if (!e) return '';
  const base = e.ablation?.base;
  const baseIndex = e.table.findIndex((row) => row.variant === base || row.tag === base);
  const legend = `<ul class="legend">${e.table.map((row) => `<li><b>${escape(shortName(row))}</b>
    <span class="muted">${escape(row.label || row.variant)}${row.errors ? ` · <span class="bad">${row.errors} errors</span>` : ''}
    · ${row.runs} run${row.runs === 1 ? '' : 's'}</span></li>`).join('')}</ul>`;
  // the hand grades have their own table at the top; here only the automatic metrics
  const metrics = info.metric_details.filter((m) => !/^human_/.test(m.key));
  return `<div class="panel" id="${anchor(info.tag)}">${head}${intro}
    <h3>Pipelines</h3>${legend}
    <h3>Results</h3>${metricTable(metrics, e.table, baseIndex)}
    <p class="muted note">Best value in bold. Under a value: its change against the base, green when better, red when worse (no line: the same as the base).
      Grey range: 95% interval. Hover a metric for what it measures.</p>
    ${e.table.length > 1 ? `<details><summary>Heatmap: each pipeline minus the base</summary>
      <img class="heatmap" src="${heat(info.tag)}" alt="Heatmap of ${escape(info.tag)}: each pipeline minus the base pipeline"></details>` : ''}
    ${e.comparisons?.length ? `<details><summary>Pairwise tests on the same questions</summary>${comparisonTable(e.comparisons, e.table)}</details>` : ''}
    <details><summary>Seconds per component</summary>${componentTable(e.table)}</details>
    ${why}</div>`;
}

// McNemar for the right/wrong scores: how often only one of the two pipelines was right
function comparisonTable(comparisons, table) {
  const name = (v) => shortName(table.find((row) => row.variant === v) || { variant: v });
  const rows = comparisons.flatMap((c) => Object.entries(c).filter(([, t]) => t && typeof t === 'object' && 'p_value' in t && t.pairs)
    .map(([key, t]) => `<tr><td>${escape(name(c.first))} vs ${escape(name(c.second))}</td><td>${escape(key)}</td><td class="num">${t.pairs}</td>
      <td class="num">${t.only_first_right}</td><td class="num">${t.only_second_right}</td><td class="num">${fixed(t.p_value, 3)}</td></tr>`));
  if (!rows.length) return '<p class="muted">No pairs to compare yet.</p>';
  return `<div class="table-wrap"><table><thead><tr><th>Pair</th><th>Score</th><th class="num">Questions</th><th class="num">Only first right</th>
    <th class="num">Only second right</th><th class="num">p (McNemar)</th></tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
}

// the hand grades of the whole pipelines: criteria as rows, pipelines as columns
function handTable(pl, metrics) {
  const rows = pl.table;
  const criteria = metrics.filter((m) => /^human_/.test(m.key));
  const grade = (v) => (v === null ? '' : v <= 1.5 ? 'g-good' : v <= 2.5 ? 'g-partly' : 'g-bad');
  return `<div class="table-wrap"><table class="results"><thead><tr><th class="metric-col">Criterion</th>
    ${rows.map((row) => `<th title="${escape(row.label || row.variant)}">${escape(shortName(row))}</th>`).join('')}</tr></thead>
    <tbody>${criteria.map((m) => `<tr><td class="metric-col" title="${escape(m.meaning || '')}">${escape(m.label.replace(/\s*\(hand[^)]*\)/, ''))}</td>
      ${rows.map((row) => {
        const v = meanOf(row[m.key]);
        const na = row[`${m.key}_cant_assess`] || 0;
        if (v === null) return `<td class="num none">not graded${na ? `<span class="ci">${na} can't assess</span>` : ''}</td>`;
        const ci = row[m.key].ci ? `<span class="ci">${fixed(row[m.key].ci[0])}–${fixed(row[m.key].ci[1])}</span>` : '';
        return `<td class="num"><span class="grade-dot ${grade(v)}"></span>${fixed(v)}${ci}
          <span class="ci">${percent(row[`${m.key}_share_1`])} good · n = ${row[m.key].n}${na ? ` · ${na} can't assess` : ''}</span></td>`;
      }).join('')}</tr>`).join('')}</tbody></table></div>
    <ul class="legend">${rows.map((row) => `<li><b>${escape(shortName(row))}</b> <span class="muted">${escape(row.label || row.variant)}</span></li>`).join('')}</ul>`;
}

async function renderFinal() {
  const suite = current();
  const box = $('final');
  if (!suite?.final) {
    box.innerHTML = `<div class="panel"><h2>No final results yet</h2><p class="muted">When the grading is done, make them
      on the Run tab ("Make the final results"). Until then, no scores are shown, so they cannot steer the grading.</p></div>`;
    return;
  }
  let f;
  try { f = await api(`/api/suites/${encodeURIComponent(suite.name)}/final`); } catch (error) { return status(error.message); }
  const pl = f.experiments.pl;
  const heat = (name) => `/api/suites/${encodeURIComponent(suite.name)}/heatmap/${encodeURIComponent(name)}.svg`;
  const groups = groupsOf(f);
  const g = f.grading;
  const agreement = Object.entries(g.agreement || {});
  const failures = Object.entries(f.failures || {});
  const reasons = [...new Set(failures.flatMap(([, counts]) => Object.keys(counts)))]
    .filter((r) => failures.some(([, counts]) => counts[r]));
  const similarity = Object.entries(f.similarity || {});
  const phases = f.phases || [];
  const stamps = (key) => phases.map((p) => Date.parse(p[key])).filter((t) => !Number.isNaN(t));
  const total = stamps('started_at').length && stamps('ended_at').length
    ? (Math.max(...stamps('ended_at')) - Math.min(...stamps('started_at'))) / 1000 : null;
  const extra = [['hand', 'Hand grades'], ['scores', 'How the scores relate'], ['agreement', 'Agreement'], ['failures', 'Where it went wrong'], ['phases', 'Run timeline']];
  box.innerHTML = `
    <div class="panel">
      <h2>Final results: ${escape(f.suite)}</h2>
      <div class="stats">
        <div class="stat"><span>Answers graded</span><b>${g.graded_answers} / ${g.answers}</b></div>
        <div class="stat"><span>Graders</span><b>${escape(g.graders.join(', ') || 'nobody')}</b></div>
        <div class="stat"><span>Questions</span><b>${f.meta?.cases?.questions ?? '-'} × ${f.meta?.repeats ?? 1}</b></div>
        <div class="stat"><span>Experiments</span><b>${groups.reduce((n, gr) => n + gr.items.length, 0)}</b></div>
        <div class="stat"><span>Catalogue</span><b class="${f.freeze.changed_during_run ? 'bad' : 'ok'}">${f.freeze.changed_during_run ? 'changed in run' : 'unchanged'}</b></div>
        <div class="stat"><span>Run time</span><b>${seconds(total)}</b></div>
      </div>
      <p class="muted">Made ${new Date(f.made).toLocaleString()}. Catalogue frozen at ${escape(f.freeze.frozen_at || '-')}.
        Cases: <code>${escape(f.meta?.cases?.file || '-')}</code>. Saved in <code>eval/benchmark_runs/${escape(f.suite)}/final/</code>
        (final.json, summary.md, tables, heatmaps).</p>
      <nav class="toc" aria-label="Contents">
        ${pl ? `<a href="#${anchor('hand')}">Hand grades</a>` : ''}
        ${groups.map((gr) => `<span class="toc-group"><span class="toc-title">${escape(gr.title)}</span>
          ${gr.items.map((i) => `<a href="#${anchor(i.tag)}" title="${escape(i.title)}"><span class="tag">${escape(i.tag)}</span></a>`).join('')}</span>`).join('')}
        ${extra.slice(1).map(([id, t]) => `<a href="#${anchor(id)}">${t}</a>`).join('')}
      </nav>
    </div>
    ${pl ? `<div class="panel" id="${anchor('hand')}"><h2>Hand grades: the whole pipelines</h2>
      <p class="muted">Mean grade, 1 good to 3 bad (lower is better), with its 95% interval; under it the share graded 1 and how many answers were graded.</p>
      ${handTable(pl, pl.about.metric_details)}</div>` : ''}
    ${groups.map((gr) => `<h2 class="section-title">${escape(gr.title)}</h2>${gr.items.map((info) => experimentPanel(info, f, heat)).join('')}`).join('')}
    <h2 class="section-title">Across experiments</h2>
    <div class="panel" id="${anchor('scores')}"><h2>How the scores relate</h2>
      ${f.correlations?.keys?.length ? `<img class="heatmap" src="${heat('correlations')}" alt="Correlation heatmap between scores">`
        : '<p class="muted">Not enough graded answers yet for the correlations.</p>'}
      <h3>Can the automatic similarity replace the hand check?</h3>
      <div class="table-wrap"><table><thead><tr><th>Automatic score</th><th>Hand grade</th><th class="num">Answers</th><th class="num">ROC AUC</th></tr></thead>
        <tbody>${similarity.map(([k, a]) => { const [auto, hand] = k.split(' vs ');
          return `<tr><td>${escape(auto)}</td><td>${escape(hand || '')}</td><td class="num">${a.pairs}</td><td class="num">${fixed(a.roc_auc)}</td></tr>`; }).join('')}</tbody></table></div>
      <p class="muted note">ROC AUC 0.5 is chance, 1 is a perfect stand-in for the hand grade.</p></div>
    <div class="panel" id="${anchor('agreement')}"><h2>Agreement between graders</h2>
      ${agreement.some(([, a]) => a.pairs) ? '' : '<p class="muted">Needs two graders on the same answers; none yet.</p>'}
      <div class="table-wrap"><table><thead><tr><th>Criterion</th><th class="num">Pairs</th><th class="num">Same grade</th><th class="num">Kappa</th></tr></thead>
        <tbody>${agreement.map(([k, a]) => `<tr><td>${escape(k)}</td><td class="num">${a.pairs}</td><td class="num">${percent(a.exact)}</td><td class="num">${fixed(a.kappa)}</td></tr>`).join('')}</tbody></table></div>
      ${g.progress?.length ? `<h3>Grading progress</h3><div class="table-wrap"><table><thead><tr><th>Grader</th><th class="num">Answers</th><th class="num">Programme lists</th></tr></thead>
        <tbody>${g.progress.map((p) => `<tr><td>${escape(p.grader)}</td><td class="num">${p.answers_done} / ${p.answers}</td><td class="num">${p.pools_done} / ${p.pools}</td></tr>`).join('')}</tbody></table></div>` : ''}</div>
    <div class="panel" id="${anchor('failures')}"><h2>Where it went wrong</h2>
      ${reasons.length ? `<div class="table-wrap"><table><thead><tr><th>Reason</th>${failures.map(([v]) => `<th class="num">${escape(v)}</th>`).join('')}</tr></thead>
        <tbody>${reasons.map((r) => `<tr><td>${escape(r)}</td>${failures.map(([, counts]) => `<td class="num">${counts[r] || '–'}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
        : '<p class="muted">No failure reasons chosen in the grading.</p>'}</div>
    <div class="panel" id="${anchor('phases')}"><h2>Run timeline</h2>
      <p class="muted">${phases.length} phases, ${seconds(total)} in all.</p>
      <details><summary>Every phase with start, end and duration</summary>
      <div class="table-wrap"><table><thead><tr><th>Phase</th><th>Start</th><th>End</th><th class="num">Duration</th></tr></thead>
      <tbody>${phases.map((p) => `<tr class="${p.variant !== undefined || /^Pipeline \d/.test(p.phase) ? 'sub' : 'phase-row'}"><td>${escape(p.phase)}${p.variant ? ` <span class="muted">${escape(p.variant)}</span>` : ''}</td>
        <td>${time(p.started_at)}</td><td>${time(p.ended_at)}</td><td class="num">${seconds(p.seconds)}</td></tr>`).join('')}</tbody></table></div></details></div>`;
}

function componentTable(table) {
  const components = [...new Set(table.flatMap((row) => Object.keys(row.seconds_per_component || {})))];
  if (!components.length) return '<p class="muted">No timings.</p>';
  return `<div class="table-wrap"><table><thead><tr><th>Pipeline</th>${components.map((c) => `<th class="num">${escape(c)}</th>`).join('')}</tr></thead>
    <tbody>${table.map((row) => `<tr><td>${escape(shortName(row))}</td>${components.map((c) =>
      `<td class="num">${seconds(row.seconds_per_component?.[c]?.mean)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
    <p class="muted">Mean seconds per question. Every run also keeps when each component started and ended.</p>`;
}

async function makeFinal() {
  if (!await ask('Make the final results now? They are saved for the report, and the scores become visible.',
    'Make the final results')) return;
  const button = $('make-final');
  button.disabled = true;
  button.textContent = 'Making the final results ...';
  try {
    await api(`/api/suites/${encodeURIComponent(suiteName())}/final`, {});
    await loadSuites();
    show('final');
  } catch (error) {
    status(`The final results could not be made: ${error.message}`);
    button.disabled = false;
    button.textContent = 'Make the final results';
  }
}

// ---------------------------------------------------------------------------
// Views and events
// ---------------------------------------------------------------------------

function show(name) {
  view = name;
  document.querySelectorAll('[data-view]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.view === name));
  for (const id of ['run', 'answers', 'pool', 'final']) $(id).hidden = id !== name;
  const needsWork = name === 'answers' || name === 'pool';
  $('empty').hidden = !needsWork || !!work;
  if (needsWork && !work) {
    $(name).hidden = true;
    $('empty').textContent = current()?.results ? 'Choose your name above.' : 'This run is not done yet: grading starts when it has results.';
  }
  if (name === 'run') renderRun();
  if (needsWork && work) renderTask(name);
  if (name === 'final') renderFinal();
}

$('start-form').addEventListener('submit', startRun);
$('start-form').addEventListener('change', (event) => { if (event.target.name === 'experiment') countTicked(); });
$('tick-all').addEventListener('click', () => { document.querySelectorAll('input[name="experiment"]').forEach((b) => { b.checked = true; }); countTicked(); });
$('tick-none').addEventListener('click', () => { document.querySelectorAll('input[name="experiment"]').forEach((b) => { b.checked = false; }); countTicked(); });
$('suite').addEventListener('change', async () => { remember('suite', suiteName()); await loadWork(); show(view); });
$('grader').addEventListener('change', async () => { remember('grader', grader()); await loadWork(); show(view); });
document.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => show(b.dataset.view)));
document.querySelectorAll('[data-move]').forEach((b) => b.addEventListener('click', () =>
  move(b.dataset.task, position[b.dataset.task] + Number(b.dataset.move))));
document.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => {
  const task = b.dataset.open;
  const after = work[task].findIndex((item, i) => i > position[task] && !done(task, item));
  const open = after === -1 ? work[task].findIndex((item) => !done(task, item)) : after;
  if (open === -1) status('Everything here is graded.'); else move(task, open);
}));

for (const task of ['answers', 'pool']) {
  const card = $(task === 'answers' ? 'answer-card' : 'pool-card');
  card.addEventListener('click', (event) => {
    const row = event.target.closest('li[data-row]');
    if (row) select(task, Number(row.dataset.row), false);  // a click selects its row too
    const button = event.target.closest('button[data-value]');
    if (button) setGrade(task, button.dataset.key, button.dataset.value === NA ? NA : Number(button.dataset.value));
  });
}
// a note is saved while typing (after a short pause), and at once when the page is left or reloaded
let noteTimer = null;
function flushNote(keepalive = false) {
  if (!noteTimer) return;
  clearTimeout(noteTimer);
  noteTimer = null;
  save('answers', keepalive);
}
$('answer-card').addEventListener('input', (event) => {
  if (event.target.id !== 'note') return;
  gradeOf('answers', work.answers[position.answers]).note = event.target.value;
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => { noteTimer = null; save('answers'); }, 600);
});
window.addEventListener('pagehide', () => flushNote(true));
document.addEventListener('visibilitychange', () => { if (document.hidden) flushNote(true); });

$('answer-card').addEventListener('change', (event) => {
  const grade = gradeOf('answers', work.answers[position.answers]);
  if (event.target.id === 'failure') { grade.failure = event.target.value || null; save('answers'); }
  if (event.target.id === 'note') { grade.note = event.target.value; save('answers'); }
});

document.addEventListener('keydown', (event) => {
  if (!work || !['answers', 'pool'].includes(view) || event.target.closest('input, textarea, select')) return;
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  const item = work[view][position[view]];
  if (!item) return;
  const list = rows(view, item);
  if (['1', '2', '3', 'n'].includes(event.key)) {
    const row = list[selected[view]];
    if (row) setGrade(view, row.key, event.key === 'n' ? NA : Number(event.key), true);
  } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    const step = event.key === 'ArrowDown' ? 1 : -1;
    const to = selected[view] + step;
    // past the first or last row the arrows scroll the page as usual (to the sources below)
    if (to >= 0 && to < list.length) {
      event.preventDefault();
      select(view, to);
    }
  } else if (event.key === 'ArrowRight') move(view, position[view] + 1);
  else if (event.key === 'ArrowLeft') move(view, position[view] - 1);
});

(async () => {
  try {
    const data = await loadSuites();
    await loadWork();
    show('run');
    if (data.running) poll();
  } catch (error) { status(error.message); }
})();
