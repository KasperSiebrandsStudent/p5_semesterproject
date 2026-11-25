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

async function renderRun() {
  const suite = current();
  if (!suite) {
    $('run-status').innerHTML = '<h2>No run yet</h2><p class="muted">Start one above.</p>';
    $('grading-status').innerHTML = '';
    return;
  }
  const p = suite.progress;
  const total = p.total_runs || 0, doneRuns = p.done_runs || 0;
  const running = ['starting', 'running'].includes(p.status);
  $('run-status').innerHTML = `
    <div class="panel-head"><h2>${escape(suite.name)}</h2>
      <span class="tag state-${escape(p.status)}">${escape(p.status)}</span>
      ${running ? '<button type="button" id="stop-run">Stop the run</button>' : ''}</div>
    <p class="muted">Version <b>${escape(suite.version ?? '-')}</b>${suite.cases ? ` &middot; questions: <code>${escape(suite.cases.file)}</code>
      (${escape(suite.cases.version || 'no version')}, ${suite.cases.questions} questions)` : ''}${suite.limit ? ' &middot; quick try' : ''}
      &middot; folder <code>eval/benchmark_runs/${escape(suite.name)}/</code></p>
    ${p.experiments?.length ? `<p class="muted">Experiments: ${p.experiments.map((t) => `<span class="tag">${escape(t)}</span>`).join(' ')}</p>` : ''}
    <p>${total ? `${doneRuns} of ${total} questions answered` : ''}${p.current ? ` &middot; now: ${escape(p.current)}` : ''}</p>
    ${total ? `<progress max="${total}" value="${doneRuns}" class="run-progress"></progress>` : ''}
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
    <p class="muted">Everybody grades the same first answers and pools, so the agreement can be measured; the rest is
      split between you. Aim for a kappa of 0.6 or more on the shared ones; below that, talk the differences through.</p>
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
      <ol class="grade-rows source-list">${item.found.map((p) => `<li class="grade-row single">
        <div><strong>${escape(p.title)}</strong>${sourceHtml(p)}</div></li>`).join('')}</ol>`;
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
    <div class="answer-text grade-answer">${item.error ? '<span class="bad">The pipeline failed on this question.</span>' : escape(item.answer) || '<i>No answer</i>'}</div>
    ${language ? `<p class="grade-language">The answer should be in <b>${escape(language.name)}</b>
      <span class="muted">(${escape(language.why)})</span></p>` : ''}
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
    <p class="muted">${escape(work.programme_help)} The ${item.programmes.length} programmes are every programme any
      pipeline found for this question, in random order.</p>
    <ul class="grade-rows">${item.programmes.map((p, row) => `<li class="grade-row" data-row="${row}">
      <div><strong>${escape(p.title)}</strong>${sourceHtml(p)}</div>${buttons('pool', p.uid, grade[p.uid])}</li>`).join('')}</ul>`;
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
const formatOf = (key) => (/(_ok|_share|_valid|precision|recall)$|^(citations_valid|requirements_share)$/.test(key) ? percent : fixed);

// one panel per experiment; the whole pipelines (pl1, pl2 ...) share one comparison panel
function panels(f, heat) {
  let pipelines = false;
  return (f.overview || []).map((info) => {
    if (info.group !== 'pl') return experimentPanel(info, f, heat);
    if (pipelines || !f.experiments.pl) return '';
    pipelines = true;
    return experimentPanel(f.experiments.pl.about, f, heat);
  }).join('');
}

function experimentPanel(info, f, heat) {
  const intro = `<p><b>Compares:</b> ${escape(info.compares)}.</p><p><b>Question:</b> ${escape(info.question)}</p>
    <details><summary>Why, and how to read it</summary><p>${escape(info.why)}</p><p>${escape(info.read || '')}</p>
      ${metricList(info)}</details>`;
  if (info.tag === f.finetune?.tag) {
    return `<div class="panel"><h2><span class="tag">${escape(info.tag)}</span> ${escape(info.title)}</h2>${intro}
      ${f.finetune.error ? `<p class="bad">Not run: ${escape(f.finetune.error)}</p>` : `<div class="table-wrap"><table>
        <thead><tr><th>Metric</th><th>Before</th><th>After</th><th>Change</th></tr></thead>
        <tbody>${(f.finetune_rows || []).map((r) => {
          const format = r.better === 'lower' ? fixed : percent;  // seconds, or shares
          return `<tr><td>${escape(r.label)} ${r.better === 'lower' ? '↓' : '↑'}</td><td>${format(r.before)}</td>
            <td>${format(r.after)}</td><td>${fixed(r.change)}</td></tr>`;
        }).join('')}</tbody></table></div>
        <p class="muted">Fixed ${f.finetune.outcomes?.fixed ?? '-'} and broke ${f.finetune.outcomes?.broken ?? '-'} of the test questions.</p>`}</div>`;
  }
  const e = f.experiments[info.tag];
  if (!e) return '';
  const pipelines = info.tag === 'pl' ? `<ul class="metric-list">${f.overview.filter((t) => t.group === 'pl').map((t) =>
    `<li><span class="tag">${escape(t.tag)}</span> <b>${escape(t.title)}</b> <span class="muted">${escape(t.question)}</span></li>`).join('')}</ul>` : '';
  return `<div class="panel"><h2><span class="tag">${escape(info.tag)}</span> ${escape(info.title)}</h2>${pipelines}${intro}
    ${kindsOf(info.metric_details).map((k) => `<h3>${escape(k.title)}</h3>
    <div class="table-wrap"><table><thead><tr><th>Pipeline</th>${k.metrics.map((m) => `<th>${escape(m.label)} ${ARROW[m.better]}</th>`).join('')}</tr></thead>
    <tbody>${e.table.map((row) => `<tr><td>${escape(row.label || row.variant)}</td>${k.metrics.map((m) => `<td>${cell(row[m.key], formatOf(m.key))}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`).join('')}
    ${e.table.length > 1 ? `<img class="heatmap" src="${heat(info.tag)}" alt="Heatmap of ${escape(info.tag)}: each pipeline minus the base pipeline">` : ''}
    <details><summary>Seconds per component</summary>${componentTable(e.table)}</details></div>`;
}

function cell(entry, format) {
  if (!entry || entry.mean === null || entry.mean === undefined) return '-';
  const ci = entry.ci ? ` <span class="muted">[${format(entry.ci[0])}-${format(entry.ci[1])}]</span>` : '';
  return `${format(entry.mean)}${ci}`;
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
  const graded = f.experiments.pl;
  const heat = (name) => `/api/suites/${encodeURIComponent(suite.name)}/heatmap/${encodeURIComponent(name)}.svg`;
  box.innerHTML = `
    <div class="panel">
      <h2>Final results: ${escape(f.suite)}</h2>
      <p class="muted">Made ${new Date(f.made).toLocaleString()}. ${f.grading.graded_answers} of ${f.grading.answers} answers
        graded by ${escape(f.grading.graders.join(', ') || 'nobody')}. Catalogue frozen at ${escape(f.freeze.frozen_at || '-')};
        changed during the run: <b>${f.freeze.changed_during_run ? 'yes' : 'no'}</b>.
        Saved in <code>eval/benchmark_runs/${escape(f.suite)}/final/</code> (final.json, summary.md, tables, heatmaps).</p>
    </div>
    ${graded ? `<div class="panel"><h2>Hand grades: the whole pipelines</h2>
      <p class="muted">Mean grade, 1 good to 3 bad, with 95% interval; then the share graded 1 and how many could not be assessed.</p>
      <div class="table-wrap"><table><thead><tr><th>Pipeline</th>${work?.criteria ? '' : ''}${Object.keys(graded.table[0])
        .filter((k) => /^human_[a-z]+$/.test(k)).map((k) => `<th>${escape(k.replace('human_', ''))}</th>`).join('')}</tr></thead>
      <tbody>${graded.table.map((row) => `<tr><td>${escape(row.label || row.variant)}</td>${Object.keys(row)
        .filter((k) => /^human_[a-z]+$/.test(k)).map((k) => `<td>${cell(row[k], fixed)}<br><span class="muted">${percent(row[`${k}_share_1`])} graded 1, ${row[`${k}_cant_assess`]} n/a</span></td>`).join('')}</tr>`).join('')}</tbody>
      </table></div></div>` : ''}
    <div class="panel"><h2>Overview</h2>
      <div class="table-wrap"><table><thead><tr><th>Tag</th><th>Experiment</th><th>Question</th><th>Metrics</th></tr></thead>
      <tbody>${(f.overview || []).map((info) => `<tr><td><span class="tag">${escape(info.tag)}</span></td><td>${escape(info.title)}</td>
        <td>${escape(info.question)}</td><td>${info.metric_details.map((m) => `${escape(m.label)} ${ARROW[m.better]}`).join(', ')}</td></tr>`).join('')}</tbody>
      </table></div></div>
    ${panels(f, heat)}
    <div class="panel"><h2>How the scores relate</h2>
      <img class="heatmap" src="${heat('correlations')}" alt="Correlation heatmap between scores">
      <h3>Can the automatic similarity replace the hand check?</h3>
      <div class="table-wrap"><table><thead><tr><th>Score</th><th>Answers</th><th>ROC AUC</th></tr></thead>
        <tbody>${Object.entries(f.similarity).map(([k, a]) => `<tr><td>${escape(k)}</td><td>${a.pairs}</td><td>${fixed(a.roc_auc)}</td></tr>`).join('')}</tbody></table></div></div>
    <div class="panel"><h2>Agreement between graders</h2>
      <div class="table-wrap"><table><thead><tr><th>Row</th><th>Pairs</th><th>Same grade</th><th>Kappa</th></tr></thead>
        <tbody>${Object.entries(f.grading.agreement).map(([k, a]) => `<tr><td>${escape(k)}</td><td>${a.pairs}</td><td>${percent(a.exact)}</td><td>${fixed(a.kappa)}</td></tr>`).join('')}</tbody></table></div></div>
    <div class="panel"><h2>Where it went wrong</h2>
      ${Object.entries(f.failures).map(([v, counts]) => `<p><b>${escape(v)}:</b> ${Object.entries(counts).filter(([, n]) => n)
        .map(([k, n]) => `${escape(k)} ${n}`).join(', ') || 'none chosen'}</p>`).join('')}</div>
    <div class="panel"><h2>Phases of the run</h2>
      <div class="table-wrap"><table><thead><tr><th>Phase</th><th>Start</th><th>End</th><th>Duration</th></tr></thead>
      <tbody>${(f.phases || []).map((p) => `<tr><td>${escape(p.phase)}${p.variant ? ` <span class="muted">${escape(p.variant)}</span>` : ''}</td>
        <td>${time(p.started_at)}</td><td>${time(p.ended_at)}</td><td>${seconds(p.seconds)}</td></tr>`).join('')}</tbody></table></div></div>`;
}

function componentTable(table) {
  const components = [...new Set(table.flatMap((row) => Object.keys(row.seconds_per_component || {})))];
  if (!components.length) return '<p class="muted">No timings.</p>';
  return `<div class="table-wrap"><table><thead><tr><th>Pipeline</th>${components.map((c) => `<th>${escape(c)}</th>`).join('')}</tr></thead>
    <tbody>${table.map((row) => `<tr><td>${escape(row.variant)}</td>${components.map((c) =>
      `<td>${seconds(row.seconds_per_component?.[c]?.mean)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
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
