(() => {
const $ = (id) => document.getElementById(id);
const METHODS = { bm25: 'BM25', dense: 'BGE-M3', rrf: 'Hybrid RRF' };
let activeEvaluation = null;
let currentGrades = {};
let activeMethod = 'bm25';
let activeDocumentIds = new Set();

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}

async function request(url, body) {
  const response = await fetch(url, body ? {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  } : {});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'The request failed.');
  return result;
}

// What each ranking metric (eval/metrics.py) says, in one line
const METRIC_INFO = {
  dcg: ['DCG', 'Graded gain of the list, discounted by position. Not comparable across questions.'],
  ndcg: ['nDCG', 'DCG divided by the best possible order: 1 is a perfect ranking. Comparable across questions.'],
  recall: ['Recall', 'Share of the relevant programmes (grade 1 or more) that are in the list.'],
  precision: ['Precision', 'Share of the list positions that hold a relevant programme.'],
  hit: ['Hit', 'Whether the list holds at least one relevant programme.'],
  mrr: ['MRR', '1 / the rank of the first relevant programme. Suits questions for one named title.'],
};
const ORDER = ['ndcg', 'mrr', 'recall', 'precision', 'hit', 'dcg'];
function metricLabel(name) {
  const [base, k] = name.split('@');
  const info = METRIC_INFO[base] || [name, ''];
  return { title: info[0] + (k ? `@${k}` : ''), about: info[1], base };
}

function renderOverview(data) {
  const metrics = data.metrics || {};
  const names = Object.keys(metrics).sort((a, b) =>
    (ORDER.indexOf(metricLabel(a).base) + 99) % 99 - (ORDER.indexOf(metricLabel(b).base) + 99) % 99);
  const methods = Object.keys(METHODS).filter((method) => names.some((name) => metrics[name]?.[method] != null));
  if (!data.count || !names.length) {
    $('metric-grid').innerHTML = '<p class="note">No graded questions yet. Ask in the chat, then grade its results below.</p>';
  } else {
    const rows = names.map((name) => {
      const scores = methods.map((method) => metrics[name][method]);
      const best = Math.max(...scores.filter((v) => v != null));
      const label = metricLabel(name);
      return `<tr><th scope="row"><b>${esc(label.title)}</b><small>${esc(label.about)}</small></th>` +
        scores.map((v) => `<td class="${v === best && scores.filter((x) => x === best).length < scores.length ? 'best' : ''}">` +
          `${v == null ? '—' : Number(v).toFixed(3)}</td>`).join('') + '</tr>';
    }).join('');
    $('metric-grid').innerHTML = `<p class="note">Mean over <b>${data.count}</b> graded question${data.count === 1 ? '' : 's'}. ` +
      'The best method for each metric is marked.</p>' +
      `<div class="table-wrap"><table class="compare"><thead><tr><th scope="col">Metric</th>` +
      methods.map((method) => `<th scope="col">${esc(METHODS[method])}</th>`).join('') +
      `</tr></thead><tbody>${rows}</tbody></table></div>`;
  }
  renderHistory(data.evaluations || [], names);
}

function renderHistory(evaluations, metricNames) {
  const root = $('history');
  if (!evaluations.length) {
    root.innerHTML = '<p class="empty-history">No graded questions yet. Ask in the chat, then grade the results above.</p>';
    return;
  }
  // per question: the main metrics of the combined list the chat uses
  const shown = metricNames.filter((name) => ['ndcg', 'mrr', 'recall'].includes(metricLabel(name).base));
  root.innerHTML = evaluations.map((evaluation) => {
    const scores = (shown.length ? shown : metricNames).map((name) => {
      const value = evaluation.metrics?.[name]?.rrf;
      return value == null ? '' : `<span class="history-score"><b>${esc(metricLabel(name).title)}</b> ${Number(value).toFixed(3)}</span>`;
    }).filter(Boolean).join('');
    const date = evaluation.created_at ? new Date(evaluation.created_at).toLocaleDateString() : '';
    return `<article class="history-entry"><strong>${esc(evaluation.query)}</strong>` +
      `<span class="history-meta">${esc(evaluation.source || 'All broadcasters')} · ${esc(date)} · combined list (RRF)</span>` +
      `<div class="history-scores">${scores}</div></article>`;
  }).join('');
}

function renderJudgments(run) {
  activeEvaluation = run;
  currentGrades = {};
  const methods = Object.entries(METHODS).filter(([method]) => (run.rankings?.[method] || []).length);
  const allItems = new Map(methods.flatMap(([method]) =>
    run.rankings[method].map((item) => [item.uid, item])));
  activeDocumentIds = new Set(allItems.keys());
  if (!allItems.size) {
    $('judgment-area').innerHTML = '';
    $('eval-message').textContent = 'This question did not return programme search results to evaluate.';
    return;
  }
  if (!methods.some(([method]) => method === activeMethod)) activeMethod = methods[0][0];
  const tabs = methods.map(([method, label]) =>
    `<button type="button" role="tab" aria-selected="${method === activeMethod}" class="method-tab${method === activeMethod ? ' active' : ''}" data-method="${method}">${esc(label)}</button>`
  ).join('');
  $('judgment-area').innerHTML = `<div class="judgments"><div class="method-tabs" role="tablist" aria-label="Retrieval ranking">${tabs}</div>` +
    '<div class="method-ranking" id="method-ranking"></div>' +
    '<div class="dcg-preview" id="dcg-preview" aria-live="polite"></div><div class="judgment-actions">' +
    `<p class="note" id="grade-progress"></p>` +
    '<button class="save-evaluation" id="save-evaluation" disabled>Grade all results to save</button></div></div>';
  document.querySelectorAll('[data-method]').forEach((button) => button.addEventListener('click', () => {
    activeMethod = button.dataset.method;
    renderMethodRanking(run);
  }));
  renderMethodRanking(run);
  $('save-evaluation').addEventListener('click', saveJudgments);
  updateDcgPreview(run);
  $('eval-message').textContent = `Results for “${run.query}”. Each tab shows one ranking; a programme's grade counts in every tab.`;
}

function renderMethodRanking(run) {
  const label = METHODS[activeMethod] || activeMethod;
  const items = run.rankings[activeMethod] || [];
  const rows = items.map((item, index) => {
    const selected = currentGrades[item.uid];
    return `<li class="ranked-item"><span class="result-rank">${index + 1}</span>` +
      `<span class="result-detail"><strong>${esc(item.title)}</strong><small>${esc(item.source)} · ${esc(item.uid)}</small></span>` +
      `<select data-judgment="${esc(item.uid)}" aria-label="Relevance for ${esc(item.title)}">` +
      `<option value=""${selected == null ? ' selected' : ''}>Rate…</option>` +
      `<option value="0"${selected === 0 ? ' selected' : ''}>0 · Not relevant</option>` +
      `<option value="1"${selected === 1 ? ' selected' : ''}>1 · Low</option>` +
      `<option value="2"${selected === 2 ? ' selected' : ''}>2 · Relevant</option>` +
      `<option value="3"${selected === 3 ? ' selected' : ''}>3 · High</option></select></li>`;
  }).join('');
  $('method-ranking').innerHTML = `<h3>${esc(label)} results <span>${items.length} returned</span></h3><ol>${rows}</ol>`;
  document.querySelectorAll('[data-method]').forEach((button) => {
    button.classList.toggle('active', button.dataset.method === activeMethod);
    button.setAttribute('aria-selected', String(button.dataset.method === activeMethod));
  });
  document.querySelectorAll('[data-judgment]').forEach((select) => select.addEventListener('change', () => {
    if (select.value === '') delete currentGrades[select.dataset.judgment];
    else currentGrades[select.dataset.judgment] = Number(select.value);
    updateGradeStatus();
    updateDcgPreview(run);
  }));
  updateGradeStatus();
}

function updateGradeStatus() {
  const remaining = [...activeDocumentIds].filter((uid) => currentGrades[uid] == null).length;
  $('grade-progress').textContent = remaining
    ? `${activeDocumentIds.size - remaining} of ${activeDocumentIds.size} unique programmes graded · ${remaining} left`
    : `All ${activeDocumentIds.size} unique programmes graded`;
  const save = $('save-evaluation');
  save.disabled = remaining > 0;
  save.textContent = remaining ? `Grade ${remaining} more to save` : 'Save grades and DCG';
}

// The metrics of eval/metrics.py, so the preview matches what is saved
function previewMetrics(ranking, grades, k) {
  const gains = (list) => list.slice(0, k).reduce((sum, grade, i) => sum + (2 ** grade - 1) / Math.log2(i + 2), 0);
  const ranked = ranking.slice(0, k).map((item) => grades[item.uid] ?? 0);
  const ideal = gains(Object.values(grades).sort((a, b) => b - a));
  const relevant = new Set(Object.entries(grades).filter(([, g]) => g >= 1).map(([uid]) => uid));
  const top = ranking.slice(0, k).map((item) => item.uid);
  const first = top.findIndex((uid) => relevant.has(uid));
  return {
    nDCG: ideal ? gains(ranked) / ideal : 0,
    MRR: first < 0 ? 0 : 1 / (first + 1),
    Recall: relevant.size ? top.filter((uid) => relevant.has(uid)).length / relevant.size : 0,
    DCG: gains(ranked),
  };
}

function updateDcgPreview(run) {
  const preview = $('dcg-preview');
  if (!preview) return;
  const methods = Object.entries(METHODS).filter(([method]) => run.rankings?.[method]?.length);
  const values = methods.map(([method]) => previewMetrics(run.rankings[method], currentGrades, run.k));
  const names = ['nDCG', 'MRR', 'Recall', 'DCG'];
  preview.innerHTML = `<strong>Preview at k = ${run.k}</strong> <small>(not saved yet)</small>` +
    `<table class="compare small"><thead><tr><th></th>${methods.map(([, label]) => `<th>${esc(label)}</th>`).join('')}</tr></thead><tbody>` +
    names.map((name) => `<tr><th scope="row">${name}</th>${values.map((v) => `<td>${v[name].toFixed(3)}</td>`).join('')}</tr>`).join('') +
    '</tbody></table>';
}

async function refreshOverview() {
  renderOverview(await request('/api/evaluation'));
}

async function saveJudgments() {
  if (!activeEvaluation) return;
  const button = $('save-evaluation');
  button.disabled = true;
  const judgments = { ...currentGrades };
  document.querySelectorAll('[data-judgment]').forEach((select) => {
    judgments[select.dataset.judgment] = Number(select.value);
  });
  try {
    const result = await request('/api/evaluation/save', { id: activeEvaluation.id, judgments });
    activeEvaluation = null;
    currentGrades = {};
    $('judgment-area').innerHTML = '';
    const name = Object.keys(result.metrics || {}).find((key) => key.startsWith('ndcg@'))
      || Object.keys(result.metrics || {}).find((key) => key.startsWith('dcg@'));
    const scores = (name && result.metrics[name]) || {};
    $('eval-message').textContent = `Saved. ${metricLabel(name || 'dcg').title}: BM25 ${Number(scores.bm25 || 0).toFixed(3)}, ` +
      `BGE-M3 ${Number(scores.dense || 0).toFixed(3)}, RRF ${Number(scores.rrf || 0).toFixed(3)}.`;
    renderOverview(result.dashboard);
    refreshExecutions();
  } catch (error) {
    $('eval-message').textContent = error.message;
    button.disabled = false;
  }
}

function clearEvaluationForQuery(query) {
  activeEvaluation = null;
  currentGrades = {};
  activeDocumentIds = new Set();
  $('judgment-area').innerHTML = '';
  $('eval-message').textContent = `Waiting for retrieval results from “${query}”…`;
}

function showEvaluationUnavailable() {
  if (!activeEvaluation) $('eval-message').textContent = 'This question did not run programme retrieval, so there are no rankings to grade.';
}

window.clearEvaluationForQuery = clearEvaluationForQuery;
window.showEvaluationRun = (run) => {
  if (activeEvaluation?.id !== run.id) renderJudgments(run);
};
window.showEvaluationUnavailable = showEvaluationUnavailable;

const executionUI = window.executionUI;
const scope = $('execution-scope');
const overview = $('execution-overview');
let analytics = {};
let selectedExecution = '';
let analyticsRequest = 0;
let detailRequest = 0;
const localExecutions = new Map();

const SIMILARITIES = {
  query_result: 'Query → result',
  answer_result: 'Cited answer → result',
  query_answer: 'Query → answer',
};
const number = (value) => value == null ? '—' : Number(value).toLocaleString();
const pct = (done, total) => total ? (100 * done / total).toFixed(0) + '%' : '—';
const average = (scores) => scores?.length ? scores.reduce((a, b) => a + b, 0) / scores.length : null;

function stageUsage(stages = {}) {
  if (!Object.keys(stages).length) return '<p class="note">Stage token counts unavailable.</p>';
  return executionUI.detail('stage-tokens', 'Reported tokens by stage', executionUI.sheet(
    Object.fromEntries(Object.entries(stages).map(([stage, usage]) => [
      stage, `${number(usage.input_tokens)} input · ${number(usage.output_tokens)} output`,
    ])),
  ));
}

function metricCard(title, value, caption) {
  return `<article class="metric-card"><div class="metric-title">${esc(title)}</div>` +
    `<div class="metric-value">${esc(value)}</div><div class="metric-subtitle">${esc(caption)}</div></article>`;
}

function distribution(series) {
  if (!series?.count) return '<p class="note">No scored pairs recorded.</p>';
  const max = Math.max(...series.bins, 1);
  const bars = series.bins.map((n, i) => {
    const height = 34 * n / max;
    const lower = (-1 + i / 5).toFixed(1);
    const upper = (-1 + (i + 1) / 5).toFixed(1);
    return `<svg viewBox="0 0 12 36" preserveAspectRatio="none" role="img">` +
      `<title>${lower} to ${upper} · ${n} scores</title><rect x="0" y="${36 - height}" width="12" height="${height}"/></svg>`;
  }).join('');
  return `<div class="execution-distribution">${bars}</div><div class="execution-scale"><span>−1</span><span>0</span><span>1</span></div>`;
}

function trend(rows, min, max, label, css = '') {
  const values = rows.filter((entry) => entry.value != null);
  if (!values.length) return '<p class="note">No matching measurements yet.</p>';
  const normalize = (value) => Math.min(1, Math.max(0, (value - min) / (max - min)));
  const dots = values.map((entry, index) => ({
    ...entry, x: values.length > 1 ? 7 + index * (246 / (values.length - 1)) : 130,
    y: 62 - 54 * normalize(entry.value),
  }));
  return `<svg viewBox="0 0 260 70" class="execution-trend ${css}" role="img" aria-label="${esc(label)}">` +
    '<path class="axis" d="M7 8V62H253" fill="none"/>' +
    `<polyline points="${dots.map((dot) => dot.x + ',' + dot.y).join(' ')}"/>` +
    dots.map((dot) => `<circle cx="${dot.x}" cy="${dot.y}" r="3"><title>${esc(dot.query)} · ${executionUI.score(dot.value)}</title></circle>`).join('') +
    '</svg>';
}

function linkedQuality(row) {
  const match = analytics.evaluations?.find((evaluation) => evaluation.execution_id === row.id);
  const entries = Object.entries(match?.metrics || {});
  const metric = entries.find(([key]) => key.startsWith('ndcg@')) || entries.find(([key]) => key.startsWith('dcg@'));
  return metric ? { name: metricLabel(metric[0]).title, value: metric[1].rrf } : null;
}

function aggregateOverview() {
  if (!analytics.total) {
    overview.innerHTML = analytics.recording
      ? '<p class="note">Totals across questions are not kept in demo mode. Pick a question below to see what was recorded for it.</p>'
      : '<p class="note">No executions saved. Ask a question to start collecting execution metrics.</p>';
    return;
  }
  const totals = analytics.totals;
  const count = analytics.counts;
  const stats = analytics.similarity;
  const time = (field) => executionUI.seconds(count[field] ? totals[field] / count[field] : null);
  const runs = [...analytics.recent].reverse();
  const cosine = runs.map((row) => ({ query: row.query, value: row.metrics.similarity.query_result }));
  const dcg = runs.map((row) => ({ query: row.query, value: linkedQuality(row)?.value }));
  const dcgMax = Math.max(1, ...dcg.map((row) => row.value ?? 0));
  overview.innerHTML = '<div class="metric-grid">' + [
    metricCard('Executions', number(analytics.total), `${analytics.statuses.complete || 0} complete · ${analytics.statuses.error || 0} failed`),
    metricCard('Searches', number(totals.searches), `${analytics.providers.length} providers`),
    metricCard('Call success', pct(totals.succeeded, totals.calls), `${totals.calls ?? '—'} calls · ${totals.failed ?? '—'} failed`),
    metricCard('Reported tokens', number(totals.total_tokens), `${totals.token_calls ?? 0} calls with usage`),
    metricCard('Mean total time', time('seconds'), `Mean search ${time('search_seconds')}`),
    metricCard('Query → result', executionUI.score(stats.query_result?.mean), `${stats.query_result?.count ?? 0} cosine scores`),
  ].join('') + '</div>' +
  '<section class="execution-section"><h3>Search, calls &amp; results</h3>' + executionUI.sheet({
    Providers: analytics.providers, 'Search types': analytics.search_types,
    'Input tokens': totals.input_tokens, 'Output tokens': totals.output_tokens, Retries: 'Unavailable',
    'Mean processing time': time('processing_seconds'), 'Mean generation time': time('generation_seconds'),
    'Returned by searches': totals.retrieved, 'Removed by filters': totals.filtered,
    'Passed the decision step': totals.after_filter,
    'Selected for generation': totals.selected, 'Cited in answers': totals.used,
    'Planned stages completed': `${totals.plan_completed ?? '—'} of ${totals.plan_steps ?? '—'}`,
  }) + stageUsage(analytics.token_stages) +
  '<p class="note">Search counts are per provider and method. The same programme can appear in multiple rankings. Timings average recorded values.</p></section>' +
  '<section class="execution-section"><h3>Semantic similarity</h3><p class="note">Embedding cosine uses a −1 to 1 scale. DCG uses human relevance grades.</p>' +
  Object.entries(SIMILARITIES).map(([key, label]) => executionUI.detail('distribution-' + key,
    `${esc(label)} <small>${executionUI.score(stats[key]?.mean)} mean</small>`, distribution(stats[key]))).join('') + '</section>' +
  '<section class="execution-section"><h3>Quality over recent executions</h3>' +
  '<p class="note">Mean query → result cosine · −1 to 1</p>' + trend(cosine, -1, 1, 'Query-to-result cosine over time') +
  '<p class="note">Combined list (RRF) · graded questions</p>' + trend(dcg, 0, dcgMax, 'Graded ranking quality over time', 'execution-trend-dcg') + '</section>';
}

function individualOverview(id, execution) {
  const m = execution.metrics;
  const row = analytics.recent?.find((entry) => entry.id === id);
  const quality = row ? linkedQuality(row) : null;
  overview.innerHTML = `<p class="note">${esc(execution.query)} · ${esc(execution.status)}</p><div class="metric-grid">` + [
    metricCard('Total duration', executionUI.seconds(m.seconds), `Search ${executionUI.seconds(m.search_seconds)}`),
    metricCard('Searches', number(m.searches), m.searches == null ? 'Provider metrics unavailable' : `${m.providers.length} recorded providers`),
    metricCard('Calls succeeded', pct(m.succeeded, m.calls), `${m.calls ?? '—'} calls · ${m.failed ?? '—'} failed`),
    metricCard('Reported tokens', number(m.total_tokens), `${m.token_calls} calls with usage`),
    metricCard('Query → result', executionUI.score(average(m.similarity.query_result)), 'Mean embedding cosine'),
    metricCard(quality?.name || 'DCG', executionUI.score(quality?.value), quality ? 'Human-graded RRF relevance' : 'No linked grade'),
  ].join('') + '</div>' +
  (execution.recording ? '<p class="note">Replay · metrics are limited to the recording.</p>' : '') +
  executionUI.sheet({
    Providers: m.providers, 'Search types': m.search_types, 'Input tokens': m.input_tokens, 'Output tokens': m.output_tokens,
    Retries: m.retries, 'Processing time': executionUI.seconds(m.processing_seconds),
    'Generation time': executionUI.seconds(m.generation_seconds), 'Returned by searches': m.retrieved,
    'Removed by filters': m.filtered, 'Passed the decision step': m.after_filter, Selected: m.selected, Cited: m.used,
    'Plan progress': m.plan_steps ? `${m.plan_completed} of ${m.plan_steps} stages completed` : null,
    'Cited answer → result': executionUI.score(average(m.similarity.answer_result)),
    'Query → answer': executionUI.score(average(m.similarity.query_answer)),
  }) + stageUsage(m.token_stages) +
  '<section class="execution-section"><h3>Execution steps</h3><div id="dashboard-stage-details"></div></section>';
  const container = $('dashboard-stage-details');
  for (const stage of execution.stages) {
    container.insertAdjacentHTML('beforeend', executionUI.detail(stage.name,
      `${esc(stage.name)} <small>${esc(stage.status)} · ${executionUI.seconds(stage.seconds)}</small>`, ''));
    const element = container.lastElementChild;
    element.addEventListener('toggle', () => {
      if (element.open && element.children.length === 1) {
        const body = document.createElement('div');
        element.append(body);
        executionUI.renderStage(body, execution, stage.name);
      }
    });
  }
}

async function selectExecution(id) {
  selectedExecution = id;
  scope.value = id;
  const sequence = ++detailRequest;
  if (!id) return aggregateOverview();
  overview.innerHTML = '<p class="note">Loading execution…</p>';
  try {
    const execution = await executionUI.request(id);
    if (sequence === detailRequest) individualOverview(id, execution);
  } catch (error) {
    if (sequence === detailRequest) overview.textContent = error.message;
  }
}

function refreshScope() {
  const rows = new Map((analytics.recent || []).map((row) => [row.id, row]));
  for (const [id, row] of localExecutions) if (!rows.has(id)) rows.set(id, row);
  scope.innerHTML = '<option value="">All questions</option>' +
    [...rows.values()].map((row) => `<option value="${esc(row.id)}">${esc(row.query)}</option>`).join('');
  scope.value = selectedExecution;
  const history = $('execution-history');
  history.innerHTML = rows.size ? [...rows.values()].map((row) => {
    const date = row.created_at ? new Date(row.created_at).toLocaleString() : '';
    const quality = linkedQuality(row);
    return `<button type="button" class="history-entry execution-history-row" data-execution-id="${esc(row.id)}">` +
      `<strong>${esc(row.query)}</strong><span class="history-meta">${esc(date)} · ${esc(row.status)}</span>` +
      `<div class="history-scores"><span class="history-score">${executionUI.seconds(row.metrics?.seconds)}</span>` +
      (quality ? `<span class="history-score">RRF ${esc(quality.name)} ${executionUI.score(quality.value)}</span>` : '') + '</div></button>';
  }).join('') : '<p class="note">No runs to inspect yet.</p>';
}

async function refreshExecutions(id) {
  const sequence = ++analyticsRequest;
  try {
    const data = await executionUI.request();
    if (id && !data.recent?.some((row) => row.id === id)) {
      const detail = await executionUI.request(id);
      localExecutions.set(id, {
        id, query: detail.query, status: detail.status, metrics: { seconds: detail.metrics.seconds },
      });
      if (localExecutions.size > 40) localExecutions.delete(localExecutions.keys().next().value);
    }
    if (sequence !== analyticsRequest) return;
    analytics = data;
    refreshScope();
    if (!selectedExecution) aggregateOverview();
    else if (id === selectedExecution || !id) selectExecution(selectedExecution);
  } catch (error) {
    if (sequence === analyticsRequest && !selectedExecution) overview.textContent = error.message;
  }
}

scope.addEventListener('change', () => selectExecution(scope.value));
$('execution-history').addEventListener('click', (event) => {
  const button = event.target.closest('[data-execution-id]');
  if (!button) return;
  selectExecution(button.dataset.executionId);
  scope.focus({ preventScroll: true });
  scope.scrollIntoView({ block: 'nearest',
    behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
});
document.querySelectorAll('[data-dashboard-view]').forEach((button, _i, tabs) => {
  button.addEventListener('click', () => tabs.forEach((tab) => {
    const active = tab === button;
    tab.setAttribute('aria-pressed', String(active));
    $(tab.dataset.dashboardView).hidden = !active;
  }));
});

// ---------------------------------------------------------------- Router (finetune/evaluate.py reports)
const ROUTER_COLUMNS = [['parsed', 'Made a call'], ['tool', 'Tool'], ['exact', 'Exact'],
  ['precision', 'Precision'], ['recall', 'Recall'], ['f1', 'F1']];
const percent = (v) => v == null ? '—' : (100 * v).toFixed(1) + '%';
let routerReports = [];

function routerRow(label, scores, best = {}) {
  return `<tr><th scope="row">${label}</th>` + ROUTER_COLUMNS.map(([key]) =>
    `<td class="${scores?.[key] != null && scores[key] === best[key] ? 'best' : ''}">${percent(scores?.[key])}</td>`).join('') +
    `<td class="n">${scores?.n ?? '—'}</td></tr>`;
}
const routerHead = (first) => `<thead><tr><th scope="col">${first}</th>` +
  ROUTER_COLUMNS.map(([, label]) => `<th scope="col">${label}</th>`).join('') + '<th scope="col">n</th></tr></thead>';

function latestRouterReports() {
  const seen = new Set();
  return routerReports.filter((report) => {
    const key = `${report.name}|${report.split}|${report.run_id || ''}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function renderRouter() {
  if (!routerReports.length) {
    $('router-compare').innerHTML = '<p class="note">No router evaluation yet. Run <code>python -m finetune.evaluate</code> ' +
      '(or <code>finetune.benchmark</code>); its report in finetune/output/ shows up here.</p>';
    $('router-detail').innerHTML = '';
    $('router-model').innerHTML = '';
    return;
  }
  // the newest report per model and split, compared on all questions
  const latest = latestRouterReports();
  const best = Object.fromEntries(ROUTER_COLUMNS.map(([key]) =>
    [key, Math.max(...latest.filter((r) => !r.audit).map((r) => r.scores.all?.[key] ?? -1))]));
  $('router-compare').innerHTML = `<div class="table-wrap"><table class="compare">${routerHead('Model')}<tbody>` +
    latest.map((r) => routerRow(`<b>${esc(r.name)}</b><small>${esc(r.split || '')}${r.run_id ? ' · ' + esc(r.run_id) : ''} · ${esc(new Date(r.modified).toLocaleString())}</small>`,
      r.scores.all, r.audit ? {} : best)).join('') + '</tbody></table></div>';
  const select = $('router-model');
  const chosen = select.value;
  select.innerHTML = latest.map((r, i) => `<option value="${i}">${esc(r.name)} · ${esc(r.split || '')}${r.run_id ? ' · ' + esc(r.run_id) : ''}</option>`).join('');
  // Newest run first; a small regression set is not comparable to a training test split.
  const best_index = 0;
  select.value = chosen && chosen < latest.length ? chosen : String(best_index);
  renderRouterDetail(latest[Number(select.value) || 0]);
}

function confusionTable(rows) {
  if (!rows?.length) return '<p class="note">This report has no tool matrix; run the evaluation again to add it.</p>';
  const tools = (key) => [...new Set(rows.map((row) => row[key] ?? 'no call'))];
  // the same tools in rows and columns, so right answers sit on the diagonal; "no call" last
  const expected = tools('expected');
  const got = [...new Set([...expected, ...tools('got')])].sort((a, b) => (a === 'no call') - (b === 'no call'));
  const count = (e, g) => rows.find((row) => (row.expected ?? 'no call') === e && (row.got ?? 'no call') === g)?.count || 0;
  return '<h3>Which tool it chose</h3><p class="note">Rows: the right tool. Columns: what the model chose. ' +
    'The diagonal is right.</p><div class="table-wrap"><table class="compare matrix"><thead><tr><th>Right ↓ · chosen →</th>' +
    got.map((g) => `<th>${esc(g)}</th>`).join('') + '</tr></thead><tbody>' +
    expected.map((e) => `<tr><th scope="row">${esc(e)}</th>` + got.map((g) =>
      `<td class="${e === g ? 'diag' : count(e, g) ? 'off' : ''}">${count(e, g)}</td>`).join('') + '</tr>').join('') +
    '</tbody></table></div>';
}

function routerAuditHtml(report) {
  const audit = report.audit;
  if (!audit) return '';
  const manifest = report.manifest || {};
  const value = (v) => v == null ? '—' : percent(v);
  const stages = ['raw', 'final'];
  const label = { raw: 'FunctionGemma output', final: 'After production rules' };
  const header = '<tr><th>Stage</th><th>Valid call</th><th>Correct tool</th><th>Correct structured requirements</th><th>Lexical exact call</th><th>n</th></tr>';
  const stageRows = stages.map((stage) => {
    const scores = audit.stages[stage].scores.all;
    return `<tr><th scope="row">${label[stage]}</th><td>${value(scores.valid)}</td><td>${value(scores.tool)}</td>` +
      `<td>${value(scores.requirements_exact)}</td><td>${value(scores.exact)}</td><td>${scores.n}</td></tr>`;
  }).join('');
  const pairs = audit.pairs || [];
  const pairRows = stages.map((stage) => `<tr><th scope="row">${label[stage]}</th>` +
    ['requirements_agree', 'both_requirements_correct'].map((key) =>
      `<td>${pairs.length ? value(pairs.filter((pair) => pair[stage][key]).length / pairs.length) : '—'}</td>`).join('') +
    `<td>${pairs.length}</td></tr>`).join('');
  const seconds = (v) => v == null ? '—' : Number(v).toFixed(3) + ' s';
  const timing = audit.latency?.model || {};
  const json = (data) => `<pre>${esc(JSON.stringify(data, null, 2))}</pre>`;
  const intents = stages.map((stage) => {
    const score = audit.intent_scores?.[stage];
    if (!score) return '';
    return `<p>${label[stage]}: requirements + reviewed topics ${value(score.accuracy)}; ` +
      `${Number(score.assessed)}/${Number(score.total)} assessed. ` +
      'No overall accuracy is shown until every case can be assessed.</p>';
  }).join('');
  const languages = stages.flatMap((stage) => ['da', 'en'].map((language) => {
    const scores = audit.stages[stage].scores['language:' + language];
    if (!scores) return '';
    return `<tr><th scope="row">${label[stage]}</th><td>${language}</td><td>${value(scores.requirements_exact)}</td><td>${scores.n}</td></tr>`;
  })).join('');
  const fields = stages.map((stage) => `<details><summary>${label[stage]}: missing, changed and extra fields</summary>` +
    json(audit.stages[stage].fields) + '</details>').join('');
  const records = (report.records || []).map((row) => {
    const score = row.assessment.final.scores;
    const verdict = row.error ? 'Execution error' : score.requirements_exact ? 'Structured requirements correct' : 'Mismatch';
    return `<details><summary>${esc(row.id)} · ${esc(row.language)} · repeat ${Number(row.repeat)} · ${verdict}</summary>` +
      `<p>${esc(row.question)}</p><p>Gold: ${esc(row.reason)}</p>` +
      '<h4>Expected</h4>' + json(row.expected) + '<h4>Raw model output</h4>' + json(row.raw_text) +
      '<h4>Parsed before rules</h4>' + json(row.parsed_route) + '<h4>Final route</h4>' + json(row.final_route) +
      '<h4>Differences from gold</h4>' + json(row.assessment) + '<h4>Meaning review</h4>' + json(row.text_review) +
      `<p>Free-text meaning review: ${esc(row.text_review.status)}. ${esc((row.text_review.concepts || []).join(', '))}</p>` +
      (row.error ? '<h4>Error</h4>' + json(row.error) : '') + '</details>';
  }).join('');
  return '<h3>Paired FunctionGemma audit</h3>' +
    `<p>Run ${esc(report.run_id)} · commit ${esc(manifest.git_commit)} · dataset ${esc(report.split)}.</p>` +
    (manifest.model_digest_unchanged === false ? '<p class="error">Model changed during this run. Do not use it as a controlled comparison.</p>' : '') +
    '<p>This is a diagnostic set. Independence from deployed training data is not certified; see the overlap checks in the manifest.</p>' +
    '<p>These figures compare structured requirements. Free-text topic meaning needs separate review. ' +
    'Legacy Exact/F1 above compare argument wording; argument F1 alone does not prove a correct tool choice. ' +
    'Compare runs only on the same dataset, model/prompt settings and schema.</p>' +
    `<div class="table-wrap"><table class="compare"><thead>${header}</thead><tbody>${stageRows}</tbody></table></div>` +
    intents + (manifest.meaning_review ? `<p>Meaning judgments: ${esc(manifest.meaning_review.reviewer)}.</p>` : '') +
    '<h3>Structured requirements by language</h3><div class="table-wrap"><table class="compare"><thead><tr><th>Stage</th><th>Language</th><th>Correct</th><th>n</th></tr></thead>' +
    `<tbody>${languages}</tbody></table></div>` + '<h3>Danish / English pairs</h3><div class="table-wrap"><table class="compare"><thead><tr><th>Stage</th>' +
    '<th>Same structured intent</th><th>Both correct against gold</th><th>Pair trials</th></tr></thead>' +
    `<tbody>${pairRows}</tbody></table></div>` +
    `<p>Model latency: p50 ${seconds(timing.p50_seconds)}, p95 ${seconds(timing.p95_seconds)}; ${Number(timing.n || 0)} successful calls. ` +
    `Warm-up is excluded. Execution errors: ${Number(audit.errors)}.</p>` +
    '<h3>Effect of parsing and production rules</h3>' + json(audit.rule_effects) + fields +
    '<details><summary>Repeated-call stability</summary>' + json(audit.stability) + '</details>' +
    '<details><summary>Reproduction manifest</summary>' + json(manifest) + '</details>' +
    '<h3>Question traces</h3>' + records;
}

function renderRouterDetail(report) {
  if (!report) return;
  const groups = (prefix) => Object.entries(report.scores).filter(([name]) => name.startsWith(prefix))
    .sort(([, a], [, b]) => (b.n || 0) - (a.n || 0));
  const table = (title, prefix) => {
    const rows = groups(prefix);
    return rows.length ? `<h3>${title}</h3><div class="table-wrap"><table class="compare">${routerHead(title.split(' ')[1] || '')}<tbody>` +
      rows.map(([name, scores]) => routerRow(esc(name.slice(prefix.length).replace(/_/g, ' ')), scores)).join('') +
      '</tbody></table></div>' : '';
  };
  $('router-detail').innerHTML = routerAuditHtml(report) + confusionTable(report.confusion) + table('By language', 'language:') + table('By question type', 'kind:');
}

async function refreshRouter() {
  try {
    routerReports = (await request('/api/router')).reports || [];
    renderRouter();
  } catch (error) {
    $('router-compare').innerHTML = `<p class="note">${esc(error.message)}</p>`;
  }
}
$('router-model').addEventListener('change', () => {
  const latest = latestRouterReports();
  renderRouterDetail(latest[Number($('router-model').value) || 0]);
});
refreshRouter();

window.refreshExecutions = refreshExecutions;
refreshExecutions();

document.addEventListener('DOMContentLoaded', async () => {
  try {
    await refreshOverview();
  } catch (error) {
    $('eval-message').textContent = error.message;
  }
});
})();
