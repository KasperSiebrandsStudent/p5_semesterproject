// The grading page: one benchmark answer at a time, graded 1 (good), 2 (partly) or 3 (bad),
// or "can't assess" when the information to judge is missing.
// The server keeps each grader's grades in a file of their own (eval/benchmark/grading.py).
'use strict';

const $ = (id) => document.getElementById(id);
const escape = (text) => String(text ?? '').replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const WORDS = { 1: 'good', 2: 'partly', 3: 'bad' };
const NA = 'na';  // can't assess
const PROGRAMME_OPTIONS = [{ value: 1, label: '1' }, { value: 2, label: '2' }, { value: 3, label: '3' }];

let data = null;   // {file, grader, items, grades, criteria, programme_help, failures}
let index = 0;     // the answer on screen
let saving = Promise.resolve();

function remember(key, value) {
  try { localStorage.setItem('grade.' + key, value); } catch (_) { /* private window */ }
}
function recall(key) {
  try { return localStorage.getItem('grade.' + key) || ''; } catch (_) { return ''; }
}
let statusTimer = null;
function status(text) {
  $('status').textContent = text;
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => { $('status').textContent = ''; }, 4000);  // a short note, then gone
}

async function api(path, body) {
  const response = await fetch(path, body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  } : {});
  const json = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(json.error || 'The server did not answer.');
  return json;
}

// ---------------------------------------------------------------------------
// Starting: pick a run and a name
// ---------------------------------------------------------------------------

async function listFiles() {
  const { files } = await api('/api/grading');
  const select = $('file');
  select.innerHTML = files.length
    ? files.map((f) => `<option value="${escape(f.name)}">${escape(f.name)} (${f.runs} answers)</option>`).join('')
    : '<option value="">No benchmark results yet: run python -m eval.benchmark</option>';
  if (files.some((f) => f.name === recall('file'))) select.value = recall('file');
  $('grader').value = recall('grader');
}

async function start(event) {
  event?.preventDefault();
  const file = $('file').value, grader = $('grader').value.trim();
  if (!file || !grader) return;
  try {
    data = await api(`/api/grading/items?file=${encodeURIComponent(file)}&grader=${encodeURIComponent(grader)}`);
  } catch (error) { return status(error.message); }
  remember('file', file); remember('grader', grader);
  const firstOpen = data.items.findIndex((item) => !done(item));
  index = firstOpen === -1 ? 0 : firstOpen;
  $('empty').hidden = true;
  document.activeElement?.blur();  // so the keys 1 2 3 grade instead of typing in the name field
  show('grading');
  render();
}

// ---------------------------------------------------------------------------
// One answer
// ---------------------------------------------------------------------------

function gradeOf(item) {
  return data.grades[item.key] || (data.grades[item.key] = { criteria: {}, programmes: {}, failure: null, note: '' });
}

// the rows a grader clicks: the criteria, then one per programme
function rows(item) {
  return [...item.criteria.map((key) => ({ kind: 'criteria', key })),
    ...item.found.map((p) => ({ kind: 'programmes', key: String(p.uid) }))];
}

function done(item) {
  const grade = data.grades[item.key];
  return !!grade && rows(item).every((row) => grade[row.kind]?.[row.key]);
}

function optionsOf(row) {
  if (row.kind === 'programmes') return PROGRAMME_OPTIONS;
  return data.criteria.find((c) => c.key === row.key).options;
}

// the grade buttons of one row, then "Can't assess"
function buttons(kind, key, value) {
  const options = optionsOf({ kind, key });
  const button = (option, css) => `<button type="button" class="${css}" data-kind="${kind}" data-key="${escape(key)}"
      data-value="${option.value}" aria-pressed="${value === option.value}"
      ${WORDS[option.label] ? `title="${option.value}: ${WORDS[option.value]}"` : ''}>${escape(option.label)}</button>`;
  return `<div class="grade-buttons" role="group">
    ${options.map((o) => button(o, `g${o.value}${o.label.length > 1 ? ' wide' : ''}`)).join('')}
    ${button({ value: NA, label: "Can't assess" }, 'gna wide')}</div>`;
}

// a list or a single value as text
const list = (value) => (Array.isArray(value) ? value.join(', ') : value);

function programmeHtml(p, grade, shown) {
  // old runs have no source text: show the fields they kept. Durations are in seconds (data/psm/mapping.py).
  const facts = [p.source, p.year, p.duration && `${Math.round(p.duration / 60)} min`, list(p.genres),
    p.audio_languages && `audio ${list(p.audio_languages)}`, p.subtitle_languages && `subtitles ${list(p.subtitle_languages)}`,
    p.channel, p.start_time && `${p.start_time} - ${p.end_time || '?'}`].filter(Boolean);
  return `<li class="grade-row">
    <div>
      <strong>${escape(p.title)}</strong>${shown ? ' <span class="tag">shown as a card</span>' : ''}
      ${p.source_text ? `<pre class="source-text">${escape(p.source_text)}</pre>`
        : `<div class="muted">${escape(facts.join(' · '))}</div>
           ${p.description ? `<p class="description">${escape(p.description)}</p>` : ''}
           <div class="muted">Older run: the exact text the model got was not saved.</div>`}
    </div>
    ${buttons('programmes', String(p.uid), grade.programmes[String(p.uid)])}
  </li>`;
}

// what the model was given, for answers that are not a search
function contextHtml(item) {
  if (item.found.length) {
    return `<h3>What the model was given</h3>
      <p class="muted">The search, and the full text of each programme in the list further down.</p>
      ${item.context ? `<pre class="source-text">${escape(item.context)}</pre>` : ''}`;
  }
  if (item.context) {
    return `<h3>What the model was given</h3>
      <p class="muted">The earlier answer in this chat, with its search details.</p>
      <pre class="source-text source-box">${escape(item.context)}</pre>`;
  }
  return `<h3>What the model was given</h3><p class="muted">${item.has_context
    ? 'An empty context.' : 'No sources: a general answer (or an older run that did not save them).'}</p>`;
}

function render() {
  const item = data.items[index];
  const grade = gradeOf(item);
  const reveal = $('reveal').checked;
  const criteria = Object.fromEntries(data.criteria.map((c) => [c.key, c]));
  const graded = data.items.filter(done).length;
  $('position').textContent = `Answer ${index + 1} of ${data.items.length}`;
  $('progress').max = data.items.length; $('progress').value = graded;
  $('graded').textContent = `${graded} fully graded`;
  $('previous').disabled = index === 0;
  $('next').disabled = index === data.items.length - 1;

  const route = item.route || {};
  const filters = Object.entries(route.filters || {}).filter(([, v]) => v !== null && v !== '' && !(Array.isArray(v) && !v.length));
  const automatic = Object.entries(item.automatic || {}).filter(([, v]) => v !== null && v !== undefined);
  const needsFailure = rows(item).some((row) => typeof grade[row.kind]?.[row.key] === 'number' && grade[row.kind][row.key] > 1);
  const language = item.reply_language;

  $('card').innerHTML = `
    <div class="grade-meta">
      ${reveal ? `<span class="tag">${escape(item.variant)}</span>` : '<span class="tag">setup hidden</span>'}
      <span>${escape(item.language || '')}</span><span>${escape(item.category || '')}</span>
      ${item.turn > 1 ? `<span>turn ${item.turn} of a chat</span>` : ''}
      <span class="muted">${escape(item.id)}</span>
    </div>
    ${item.earlier.length ? `<details class="grade-earlier"><summary>Earlier in this chat (${item.earlier.length})</summary>
      ${item.earlier.map((t) => `<p><b>Q:</b> ${escape(t.question)}</p><p class="answer-text">${escape(t.answer)}</p>`).join('')}
    </details>` : ''}
    <h2 class="grade-question">${escape(item.question)}</h2>
    ${item.notes ? `<p class="muted">Note in the CSV: ${escape(item.notes)}</p>` : ''}
    <div class="answer-text grade-answer">${item.error ? `<span class="bad">Error: ${escape(item.error)}</span>` : escape(item.answer) || '<i>No answer</i>'}</div>
    ${language ? `<p class="grade-language">The answer should be in <b>${escape(language.name)}</b>
      <span class="muted">(${escape(language.why)})</span></p>` : ''}

    ${contextHtml(item)}

    <h3>The answer</h3>
    <ul class="grade-rows">${item.criteria.map((key) => `
      <li class="grade-row">
        <div><strong>${escape(criteria[key].label)}</strong><div class="muted">${escape(criteria[key].help)}</div></div>
        ${buttons('criteria', key, grade.criteria[key])}
      </li>`).join('')}
    </ul>

    <h3>Programmes given to the answer <span class="muted">(${item.found.length}, the full text the model got)</span></h3>
    ${item.found.length ? `<p class="muted">${escape(data.programme_help)}</p>
      <ol class="grade-rows">${item.found.map((p) => programmeHtml(p, grade, item.shown.includes(p.uid))).join('')}</ol>`
      : '<p class="muted">No search, or nothing found.</p>'}

    <div class="grade-extra" ${needsFailure || grade.failure ? '' : 'hidden'}>
      <label>Where did it first go wrong?
        <select id="failure"><option value="">choose</option>${data.failures.map((f) =>
          `<option ${grade.failure === f ? 'selected' : ''}>${escape(f)}</option>`).join('')}</select>
      </label>
    </div>
    <label class="grade-note">Note (optional)
      <textarea id="note" rows="2" maxlength="500">${escape(grade.note || '')}</textarea>
    </label>

    ${!done(item) ? `<p class="muted grade-details">Routing and automatic scores appear when every row is graded,
      so they do not steer your grades.</p>` : `<details class="grade-details"><summary>Routing and automatic scores</summary>
      <p><b>Path:</b> ${escape(item.path || '-')} &nbsp; <b>Tool:</b> ${escape(route.tool || '-')}
        &nbsp; <b>Search words:</b> ${escape(route.query || '-')}</p>
      <p><b>Filters:</b> ${filters.length ? filters.map(([k, v]) => `${escape(k)}=${escape(JSON.stringify(v))}`).join(', ') : 'none'}</p>
      <p>${automatic.map(([k, v]) => `<span class="tag">${escape(k)} ${escape(typeof v === 'number' ? +v.toFixed(3) : v)}</span>`).join(' ')}</p>
    </details>`}`;
  $('card').scrollIntoView({ block: 'start' });
}

function save() {
  const item = data.items[index];
  const grade = gradeOf(item);
  const body = { file: data.file, grader: data.grader, key: item.key, grade };
  saving = saving.then(() => api('/api/grading/save', body))
    .then((result) => status(`Saved. You have graded ${result.graded} answers.`))
    .catch((error) => status(`Not saved: ${error.message}`));
}

function setGrade(kind, key, value) {
  if (value !== NA && !optionsOf({ kind, key }).some((o) => o.value === value)) return;  // e.g. 2 on a yes/no row
  const grade = gradeOf(data.items[index]);
  grade[kind][key] = grade[kind][key] === value ? null : value;  // a second click removes the grade
  if (grade[kind][key] === null) delete grade[kind][key];
  save();
  render();
}

function move(to) {
  index = Math.max(0, Math.min(data.items.length - 1, to));
  render();
}

// ---------------------------------------------------------------------------
// The summary
// ---------------------------------------------------------------------------

const percent = (v) => (v === null || v === undefined ? '-' : `${Math.round(v * 100)}%`);
const fixed = (v) => (v === null || v === undefined ? '-' : v.toFixed(2));

async function summary() {
  const file = data?.file || $('file').value;
  if (!file) return;
  let s;
  try { s = await api(`/api/grading/summary?file=${encodeURIComponent(file)}`); } catch (error) { return status(error.message); }
  const keys = s.criteria.map((c) => c.key);
  const label = { ...Object.fromEntries(s.criteria.map((c) => [c.key, c.label])), programmes: 'Programmes' };
  $('summary').innerHTML = `
    <div class="panel">
      <h2>${escape(s.file)}</h2>
      <p class="muted">${s.graded_answers} of ${s.answers} answers graded by ${escape(s.graders.join(', ') || 'nobody yet')}.
        Mean grade: lower is better (1 good, 3 bad). "Graded 1" is the share of good grades (for the yes/no rows:
        supported, right language). Answers that could not be assessed are counted apart and left out of both.</p>
      <div class="table-wrap"><table>
        <thead><tr><th>Setup</th><th>Answers</th>${keys.map((k) => `<th>${escape(label[k])}<br><span class="muted">mean / graded 1 (n, can't assess)</span></th>`).join('')}
          <th>Programmes<br><span class="muted">nDCG / fitting</span></th></tr></thead>
        <tbody>${s.variants.map((v) => `<tr><td>${escape(v.variant)}</td><td>${v.answers}</td>
          ${keys.map((k) => `<td>${fixed(v.criteria[k].mean)} / ${percent(v.criteria[k].share_1)} <span class="muted">(${v.criteria[k].n}, ${v.criteria[k].cant_assess})</span></td>`).join('')}
          <td>${fixed(v.human_ndcg)} / ${percent(v.human_precision)}</td></tr>`).join('')}</tbody>
      </table></div>
      <p class="muted">Programmes nDCG is the order among the programmes the graders judged. It does not show whether
        the search missed other relevant programmes.</p>
    </div>
    <div class="panel">
      <h2>Do the graders agree?</h2>
      <p class="muted">For answers graded by two people or more, where both could assess the row. Kappa: 1 full agreement, 0 chance; aim for 0.6 or more
        before grading the rest. Below that, sharpen the rules and grade again.</p>
      <div class="table-wrap"><table><thead><tr><th>Row</th><th>Pairs</th><th>Same grade</th><th>Kappa</th></tr></thead>
        <tbody>${Object.entries(s.agreement).map(([k, a]) => `<tr><td>${escape(label[k] || k)}</td><td>${a.pairs}</td>
          <td>${percent(a.exact)}</td><td>${fixed(a.kappa)}</td></tr>`).join('')}</tbody></table></div>
    </div>
    <div class="panel">
      <h2>Can the automatic scores replace the hand check?</h2>
      <p class="muted">How well each similarity separates answers graded 1 for Correct from the rest (ROC AUC: 1 perfect, 0.5 guessing).</p>
      <div class="table-wrap"><table><thead><tr><th>Score</th><th>Answers</th><th>ROC AUC</th></tr></thead>
        <tbody>${Object.entries(s.similarity).map(([k, a]) => `<tr><td>${escape(k)}</td><td>${a.pairs}</td><td>${fixed(a.roc_auc)}</td></tr>`).join('')}</tbody></table></div>
    </div>
    <div class="panel">
      <h2>Where it went wrong</h2>
      ${s.variants.map((v) => `<p><b>${escape(v.variant)}:</b> ${Object.entries(v.failures).map(([f, n]) => `${escape(f)} ${n}`).join(', ') || 'none chosen'}</p>`).join('')}
    </div>`;
}

function show(view) {
  document.querySelectorAll('[data-view]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.view === view));
  $('grading').hidden = view !== 'grading' || !data;
  $('summary').hidden = view !== 'summary';
  $('empty').hidden = view !== 'grading' || !!data;
  if (view === 'summary') summary();
}

// ---------------------------------------------------------------------------
// Events
// ---------------------------------------------------------------------------

$('start').addEventListener('submit', start);
$('reveal').addEventListener('change', () => data && render());
$('previous').addEventListener('click', () => move(index - 1));
$('next').addEventListener('click', () => move(index + 1));
$('next-open').addEventListener('click', () => {
  const after = data.items.findIndex((item, i) => i > index && !done(item));
  const open = after === -1 ? data.items.findIndex((item) => !done(item)) : after;
  if (open === -1) status('Every answer is graded.'); else move(open);
});
document.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => show(b.dataset.view)));

$('card').addEventListener('click', (event) => {
  const button = event.target.closest('button[data-value]');
  if (button) {
    const value = button.dataset.value === NA ? NA : Number(button.dataset.value);
    setGrade(button.dataset.kind, button.dataset.key, value);
  }
});
$('card').addEventListener('change', (event) => {
  const grade = gradeOf(data.items[index]);
  if (event.target.id === 'failure') { grade.failure = event.target.value || null; save(); }
  if (event.target.id === 'note') { grade.note = event.target.value; save(); }
});

document.addEventListener('keydown', (event) => {
  if (!data || $('grading').hidden || event.target.closest('input, textarea, select')) return;
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (['1', '2', '3', 'n'].includes(event.key)) {
    const item = data.items[index], grade = gradeOf(item);
    const open = rows(item).find((row) => !grade[row.kind][row.key]);
    if (open) setGrade(open.kind, open.key, event.key === 'n' ? NA : Number(event.key));
  } else if (event.key === 'ArrowRight') move(index + 1);
  else if (event.key === 'ArrowLeft') move(index - 1);
});

listFiles().catch((error) => status(error.message));
