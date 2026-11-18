(() => {
const $ = (id) => document.getElementById(id);
const METHODS = { bm25: 'BM25', dense: 'BGE-M3', rrf: 'Hybrid RRF' };
let activeEvaluation = null;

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
    '<div class="metric-value">—</div><div class="metric-subtitle">Rate a query below to calculate it</div></article>');
  metricGrid.innerHTML = cards.join('');

  const sources = $('eval-source'), selected = sources.value;
  sources.innerHTML = '<option value="">All catalogues</option>' +
    (data.sources || []).map((source) => `<option value="${esc(source)}">${esc(source)}</option>`).join('');
  if ((data.sources || []).includes(selected)) sources.value = selected;
  renderHistory(data.evaluations || [], Object.keys(metrics));
}

function renderHistory(evaluations, metricNames) {
  const root = $('history');
  if (!evaluations.length) {
    root.innerHTML = '<p class="empty-history">No relevance judgments yet. Add a query above to start the evaluation set.</p>';
    return;
  }
  const headers = metricNames.flatMap((metric) => Object.keys(METHODS).map((method) =>
    `<th>${esc(metric)} · ${esc(METHODS[method])}</th>`)).join('');
  const rows = evaluations.map((evaluation) => {
    const scores = metricNames.flatMap((metric) => Object.keys(METHODS).map((method) => {
      const value = evaluation.metrics?.[metric]?.[method];
      return `<td>${value == null ? '—' : Number(value).toFixed(3)}</td>`;
    })).join('');
    const date = evaluation.created_at ? new Date(evaluation.created_at).toLocaleDateString() : '';
    return `<tr><td>${esc(evaluation.query)}</td><td>${esc(evaluation.source || 'All')}</td><td>${esc(date)}</td>${scores}</tr>`;
  }).join('');
  root.innerHTML = `<table class="history-table"><thead><tr><th>Query</th><th>Catalogue</th><th>Date</th>${headers}</tr></thead><tbody>${rows}</tbody></table>`;
}

function renderJudgments(run) {
  const byUid = new Map();
  const ranks = {};
  for (const [method, rows] of Object.entries(run.rankings || {})) {
    ranks[method] = {};
    rows.forEach((item, index) => {
      byUid.set(item.uid, item);
      ranks[method][item.uid] = index + 1;
    });
  }
  if (!byUid.size) {
    $('judgment-area').innerHTML = '';
    $('eval-message').textContent = 'No results for that query, so there is nothing to judge.';
    return;
  }
  const rows = [...byUid.values()].map((item) => {
    const rank = (method) => ranks[method][item.uid] || '—';
    return `<tr><td>${esc(item.title)}<span class="source-name">${esc(item.source)} · ${esc(item.uid)}</span></td>` +
      `<td>${rank('bm25')}</td><td>${rank('dense')}</td><td>${rank('rrf')}</td>` +
      `<td><select data-judgment="${esc(item.uid)}" aria-label="Relevance for ${esc(item.title)}">` +
      '<option value="0">0 · Not relevant</option><option value="1">1 · Slightly relevant</option>' +
      '<option value="2">2 · Relevant</option><option value="3">3 · Highly relevant</option></select></td></tr>';
  }).join('');
  $('judgment-area').innerHTML = `<div class="judgments"><table class="judgment-table"><thead><tr>` +
    '<th>Programme</th><th>BM25 rank</th><th>BGE-M3 rank</th><th>RRF rank</th><th>Relevance</th>' +
    `</tr></thead><tbody>${rows}</tbody></table><div class="dcg-preview" id="dcg-preview" aria-live="polite"></div><div class="judgment-actions">` +
    `<p class="note">Grade the union of the top ${run.k} results so each method is judged against the same pool.</p>` +
    '<button class="save-evaluation" id="save-evaluation">Save judgments and DCG</button></div></div>';
  $('save-evaluation').addEventListener('click', saveJudgments);
  document.querySelectorAll('[data-judgment]').forEach((select) => select.addEventListener('change', () => updateDcgPreview(run)));
  updateDcgPreview(run);
  $('eval-message').textContent = `Found ${byUid.size} unique programmes. Rate each one; grade 0 means not relevant.`;
}

function updateDcgPreview(run) {
  const grades = Object.fromEntries([...document.querySelectorAll('[data-judgment]')].map((select) =>
    [select.dataset.judgment, Number(select.value)]));
  const values = Object.entries(METHODS).map(([method, label]) => {
    const dcg = (run.rankings?.[method] || []).slice(0, run.k).reduce((sum, item, index) => {
      const grade = grades[item.uid] || 0;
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

async function searchForEvaluation(event) {
  event.preventDefault();
  const button = $('eval-search');
  button.disabled = true;
  $('eval-message').textContent = 'Searching all retrieval methods…';
  $('judgment-area').innerHTML = '';
  activeEvaluation = null;
  try {
    activeEvaluation = await request('/api/evaluation/search', {
      query: $('eval-query').value,
      source: $('eval-source').value || null,
    });
    renderJudgments(activeEvaluation);
  } catch (error) {
    $('eval-message').textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function saveJudgments() {
  if (!activeEvaluation) return;
  const button = $('save-evaluation');
  button.disabled = true;
  const judgments = Object.fromEntries([...document.querySelectorAll('[data-judgment]')].map((select) =>
    [select.dataset.judgment, Number(select.value)]));
  try {
    const result = await request('/api/evaluation/save', { id: activeEvaluation.id, judgments });
    activeEvaluation = null;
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

document.addEventListener('DOMContentLoaded', async () => {
  $('eval-form').addEventListener('submit', searchForEvaluation);
  try {
    await refreshOverview();
  } catch (error) {
    $('eval-message').textContent = error.message;
  }
});
})();
