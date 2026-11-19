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

function renderOverview(data) {
  const metricGrid = $('metric-grid');
  const metrics = data.metrics || {};
  const cards = [`<article class="metric-card"><div class="metric-title">Judged queries</div>` +
    `<div class="metric-value">${data.count || 0}</div><div class="metric-subtitle">Saved relevance assessments</div></article>`];
  for (const [metric, methods] of Object.entries(metrics)) {
    const scores = Object.values(methods || {}).map(Number).filter(Number.isFinite);
    const max = Math.max(0, ...scores);
    for (const [method, score] of Object.entries(methods || {})) {
      const width = max > 0 ? Math.round((Number(score) / max) * 100) : 0;
      cards.push(`<article class="metric-card"><div class="metric-title">${esc(metric)} · ${esc(METHODS[method] || method)}</div>` +
        `<div class="metric-value">${Number(score).toFixed(3)}</div>` +
        `<div class="metric-subtitle">Mean across ${data.count} judged queries</div>` +
        `<progress class="metric-progress" max="100" value="${width}" aria-label="Relative score"></progress></article>`);
    }
  }
  if (data.count === 0) cards.push('<article class="metric-card"><div class="metric-title">DCG@10</div>' +
    '<div class="metric-value">—</div><div class="metric-subtitle">Ask in chat and grade results</div></article>');
  metricGrid.innerHTML = cards.join('');

  renderHistory(data.evaluations || [], Object.keys(metrics));
}

function renderHistory(evaluations, metricNames) {
  const root = $('history');
  if (!evaluations.length) {
    root.innerHTML = '<p class="empty-history">No saved judgments yet. Grade the results of a chat search to start the evaluation set.</p>';
    return;
  }
  const rows = evaluations.map((evaluation) => {
    const scores = metricNames.flatMap((metric) => Object.keys(METHODS).map((method) => {
      const value = evaluation.metrics?.[metric]?.[method];
      return value == null ? '' : `<span class="history-score"><b>${esc(METHODS[method])}</b> ${Number(value).toFixed(3)}</span>`;
    })).filter(Boolean).join('');
    const date = evaluation.created_at ? new Date(evaluation.created_at).toLocaleDateString() : '';
    return `<article class="history-entry"><strong>${esc(evaluation.query)}</strong>` +
      `<span class="history-meta">${esc(evaluation.source || 'All catalogues')} · ${esc(date)}</span>` +
      `<div class="history-scores">${scores}</div></article>`;
  }).join('');
  root.innerHTML = rows;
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
  $('eval-message').textContent = `Results from “${run.query}”. Switch tabs to inspect each ranking; grades are shared per programme.`;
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

function updateDcgPreview(run) {
  const values = Object.entries(METHODS).filter(([method]) => run.rankings?.[method]?.length).map(([method, label]) => {
    const dcg = (run.rankings?.[method] || []).slice(0, run.k).reduce((sum, item, index) => {
      const grade = currentGrades[item.uid] ?? 0;
      return sum + (2 ** grade - 1) / Math.log2(index + 2);
    }, 0);
    return `<span><b>${esc(label)}</b> ${dcg.toFixed(3)}</span>`;
  }).join('');
  const preview = $('dcg-preview');
  if (preview) preview.innerHTML = `<strong>Unsaved DCG@${run.k} preview</strong><div class="preview-values">${values}</div>` +
    '<small>Changes as you grade. Save judgments to add this query to the dashboard metrics.</small>';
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
    const dcgName = Object.keys(result.metrics || {}).find((name) => name.startsWith('dcg@'));
    const dcg = (dcgName && result.metrics[dcgName]) || {};
    $('eval-message').textContent = `Saved. ${dcgName || 'DCG'} — BM25 ${Number(dcg.bm25 || 0).toFixed(3)}, ` +
      `BGE-M3 ${Number(dcg.dense || 0).toFixed(3)}, RRF ${Number(dcg.rrf || 0).toFixed(3)}.`;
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
  const metric = Object.entries(match?.metrics || {}).find(([key]) => key.startsWith('dcg@'));
  return metric ? { name: metric[0], value: metric[1].rrf } : null;
}

function aggregateOverview() {
  if (!analytics.total) {
    overview.innerHTML = analytics.recording
      ? '<p class="note">Live aggregates are unavailable in demo mode. Open a replay under Recent executions to inspect its recorded metrics.</p>'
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
  '<p class="note">RRF DCG · linked graded searches</p>' + trend(dcg, 0, dcgMax, 'RRF DCG over time', 'execution-trend-dcg') + '</section>';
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
  scope.innerHTML = '<option value="">Across conversations</option>' +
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
$('show-dashboard').addEventListener('click', () => {
  document.body.classList.add('show-dashboard');
  $('show-chat').focus({ preventScroll: true });
});
$('show-chat').addEventListener('click', () => {
  document.body.classList.remove('show-dashboard');
  $('show-dashboard').focus({ preventScroll: true });
});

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
