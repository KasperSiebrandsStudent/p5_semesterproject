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

document.addEventListener('DOMContentLoaded', async () => {
  try {
    await refreshOverview();
  } catch (error) {
    $('eval-message').textContent = error.message;
  }
});
})();
