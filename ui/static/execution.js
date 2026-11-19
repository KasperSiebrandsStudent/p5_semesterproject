// The inspector: how one answer was made, as the steps of the pipeline.
//
// Each step on the page is one part of the code (orchestrator/graph.py):
//   Understand  route the question          FunctionGemma + rules   models/decision.py
//   Search      find candidates             BM25 + BGE-M3 / guide   retrieval/bm25.py
//   Filter      keep what meets the asks    metadata filters        models/query_builder.py
//   Sort        combine the rankings        RRF                     retrieval/fusion.py
//   Write       answer from the programmes  gpt-oss                 retrieval/bm25.py
//   Check       cited = found?              code                    retrieval/bm25.py
// Each step shows one plain sentence, its key numbers, and "Technical details"
// with everything the execution recorded (loaded from /api/executions/<id>).
(() => {
  const $ = (id) => document.getElementById(id);
  const safe = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const value = (v) => Array.isArray(v) ? v.map(value).join(', ') || '—' :
    v && typeof v === 'object' ? Object.entries(v).map(([k, item]) => `${k} ${value(item)}`).join(' · ') || '—' :
      v == null || v === '' ? '—' : String(v);
  const seconds = (n) => n == null ? '—' : `${Number(n).toFixed(2)} s`;
  const score = (n) => n == null ? '—' : Number(n).toFixed(3);
  const number = (n) => Number(n).toLocaleString('en');
  const plural = (n, word, many = word + 's') => `${number(n)} ${n === 1 ? word : many}`;
  const sheet = (fields) => '<dl class="execution-facts">' + Object.entries(fields)
    .filter(([, v]) => v !== undefined)
    .map(([label, v]) => `<dt>${safe(label)}</dt><dd>${safe(value(v))}</dd>`).join('') + '</dl>';
  const detail = (key, title, content) =>
    `<details class="execution-detail" data-detail="${safe(key)}"><summary>${title}</summary>${content}</details>`;

  async function request(id) {
    const response = await fetch('/api/executions' + (id ? '/' + encodeURIComponent(id) : ''));
    if (!response.ok) throw new Error('Execution data is unavailable.');
    return response.json();
  }

  // ------------------------------------------------------------------ words for requirements
  const LANGUAGE = { de: 'German', ca: 'Catalan', en: 'English', da: 'Danish', es: 'Spanish', fr: 'French' };
  const BROADCASTER = { ard: 'ARD', '3cat': '3Cat' };
  const WHEN = { now: 'on air now', next: 'on next', today: 'on today', tonight: 'on tonight', tomorrow: 'on tomorrow' };
  const SEARCH_TEXT = ['query', 'keywords', 'description', 'title', 'genres'];
  function wanted(key, v) {
    const text = value(v);
    if (key === 'source') return BROADCASTER[text.toLowerCase()] || text;
    if (key === 'max_duration_minutes') return `at most ${text} min`;
    if (key === 'audio_language') return `${LANGUAGE[text.toLowerCase()] || text} audio`;
    if (key === 'subtitle_language') return `${LANGUAGE[text.toLowerCase()] || text} subtitles`;
    if (key === 'releaseDate') return `from ${text} on`;
    if (key === 'live') return WHEN[text.toLowerCase()] || `on air at ${text}`;
    if (key === 'channel') return `on ${text}`;
    return `${key.replace(/_/g, ' ')} ${text}`;
  }
  const requirements = (filters) => Object.entries(filters || {})
    .filter(([key]) => !SEARCH_TEXT.includes(key) && key !== 'source').map(([key, v]) => wanted(key, v));

  // ------------------------------------------------------------------ technical details (recorded execution)
  function pickedResult(hit, execution, operation) {
    const finalRank = execution.selected.findIndex((item) => item.uid === hit.uid);
    const cited = execution.cited.includes(hit.uid);
    const related = execution.semantic_scores.find((item) => item.uid === hit.uid);
    const dense = execution.operations.find((event) => event.similarity && event.results?.some((item) => item.uid === hit.uid));
    const cosine = dense?.results.find((item) => item.uid === hit.uid)?.score;
    const branches = execution.operations.flatMap((event) => {
      const row = event.results?.find((item) => item.uid === hit.uid);
      return row ? [`${event.provider} ${event.name} #${row.rank} (${score(row.score)})`] : [];
    });
    const { rank, score: raw, uid, title, description, duration, ...metadata } = hit;
    const label = `<span class="execution-rank">${rank}</span> ${safe(title || uid)}` +
      (cosine != null ? ` <small>cosine ${score(cosine)}</small>` : '') + (cited ? ' <small>cited</small>' : '');
    return detail(uid, label, (description ? `<p>${safe(description)}</p>` : '') + sheet({
      Source: operation.provider, ID: uid, 'Rank in this list': rank, 'Ranking score': score(raw),
      'Query → result': cosine != null ? `${score(cosine)} cosine · ${dense?.model}` : 'Unavailable',
      'Answer → result': related ? `${score(related.score)} cosine · ${execution.semantic_model}` : 'Unavailable',
      'Other recorded ranks': branches,
      'Selected for answer': finalRank >= 0 ? `Yes · final rank ${finalRank + 1}` : 'No',
      'Cited in answer': execution.status === 'running' ? 'Pending' : cited ? 'Yes' : 'No',
      ...(related ? { 'Cited text': related.claim } : {}),
      ...(duration != null ? { Runtime: `${Math.round(duration / 60)} min` } : {}),
      ...metadata,
    }));
  }

  function searchDetails(events, execution) {
    return events.map((event) => {
      const results = event.results || [];
      const facts = sheet({ Query: event.query || 'Filters only', Parameters: event.filters,
        Model: event.model, 'Score scale': event.similarity ? 'Cosine, −1 to 1' : 'Method-specific ranking score',
        'Result limit': event.limit, 'Started at': seconds(event.start), 'Window starts': event.window_start,
        'Window ends': event.window_end, 'RRF weights': event.weights, 'RRF k': event.k,
        'Candidates before filters': event.candidates, 'Matches after filters': event.matched,
        'Returned in this ranking': event.returned, Error: event.error });
      const list = results.length ? detail('results', `Results · ${results.length}`,
        results.map((hit) => pickedResult(hit, execution, event)).join('')) :
        `<p class="note">${event.status === 'running' ? 'Waiting for results…' : 'No results recorded.'}</p>`;
      return detail(event.start + '-' + event.name, `${safe(event.provider)} · ${safe(event.name)}` +
        ` <small>${safe(event.status)} · ${seconds(event.seconds)}</small>`, facts + list);
    }).join('');
  }

  function callsTable(calls) {
    if (!calls.length) return '';
    return detail('calls', `Model calls · ${calls.length}`, calls.map((call) => sheet({
      Operation: call.name, Model: call.model, Status: call.status, Duration: seconds(call.seconds),
      'Input tokens': call.input_tokens, 'Output tokens': call.output_tokens,
      'Started at': seconds(call.start), 'Embedding batch size': call.batch_size, Error: call.error,
    })).join(''));
  }

  // Everything recorded for one backend stage (Plan, Search, Rank, Generate, Analyze)
  function technical(execution, name) {
    const stage = execution.stages.find((entry) => entry.name === name);
    const stepNumbers = new Set(stage?.steps.map((step) => step.number));
    const calls = execution.operations.filter((event) => stepNumbers.has(event.step) && ['call', 'tool'].includes(event.kind));
    const events = execution.operations.filter((event) => stepNumbers.has(event.step) && ['search', 'rank'].includes(event.kind));
    const route = stage?.steps.find((step) => step.label === 'Route query')?.data;
    const usage = execution.metrics.token_stages?.[name];
    const parts = [];
    if (usage) parts.push(sheet({ 'Input tokens': usage.input_tokens, 'Output tokens': usage.output_tokens }));
    if (name === 'Plan' && execution.plan) parts.push(sheet({
      'Planned query': execution.plan.query, 'Planned methods': execution.plan.methods,
      Providers: execution.plan.providers, Filters: execution.plan.filters,
      'Limit per provider': execution.plan.limit_per_provider, 'Ranking mode': execution.plan.ranking_mode,
    }));
    if (route) parts.push(sheet({
      Route: route.route?.tool || route.route, 'Interpreted query': route.route?.query,
      Filters: route.route?.filters, 'Ranking mode': route.route?.mode,
      'Router output parsed': route.parsed, 'Routing rule applied': route.overridden,
      'Raw router output': route.router_raw,
    }));
    if (events.length) parts.push(searchDetails(events, execution));
    if ((name === 'Rank') && execution.selected.length) {
      parts.push(detail('selected', 'Passed to the answer', '<ol class="mini-list">' + execution.selected.map((hit) =>
        `<li>${safe(hit.title)} <small>RRF ${score(hit.rrf)}${execution.cited.includes(hit.uid) ? ' · cited' : ''}</small></li>`).join('') + '</ol>'));
    }
    if (name === 'Analyze' && execution.semantic_scores.length) parts.push(sheet({
      'Embedding model': execution.semantic_model, Scale: 'Cosine, −1 to 1',
      'Question → answer': score(execution.metrics.similarity.query_answer[0]),
      ...Object.fromEntries(execution.semantic_scores.map((hit) => [hit.title, score(hit.score)])),
    }));
    parts.push(callsTable(calls));
    const steps = stage?.steps.map((step) => {
      const { results_per_source, entries_count, context_length, invalid, result, resolved_query } = step.data;
      const facts = Object.fromEntries(Object.entries({ Results: results_per_source, Selected: entries_count,
        'Context characters': context_length, 'Invalid citations': invalid?.length ? invalid : undefined,
        Outcome: result, 'Resolved follow-up': resolved_query }).filter(([, v]) => v != null));
      return `<div class="execution-step"><span>${safe(step.label)}</span><small>${step.seconds == null ? 'running' : seconds(step.seconds)}</small></div>` +
        (Object.keys(facts).length ? sheet(facts) : '');
    }).join('');
    if (steps) parts.push(detail('steps', 'Recorded trace steps', steps));
    if (execution.recording) parts.push('<p class="note">A replay holds only what its recording captured.</p>');
    if (execution.error && stage?.status === 'failed') parts.unshift(`<p class="error">${safe(execution.error)}</p>`);
    return parts.filter(Boolean).join('') || '<p class="note">Nothing recorded for this step.</p>';
  }

  // the evaluation view shows one execution's stages with this
  function renderStage(root, execution, name) {
    root.innerHTML = technical(execution, name);
  }

  // ------------------------------------------------------------------ the steps
  const STEPS = [
    { id: 'understand', name: 'Understand', icon: 'understand', stage: 'Plan', kind: 'gemma',
      by: 'FunctionGemma (fine-tuned) and routing rules', code: 'models/decision.py' },
    { id: 'search', name: 'Search', icon: 'search', stage: 'Search',
      by: 'Keyword search (BM25) and meaning search (BGE-M3)', code: 'retrieval/bm25.py' },
    { id: 'filter', name: 'Filter', icon: 'filter', stage: 'Search', shared: true,
      by: 'Your requirements, checked on every programme', code: 'models/query_builder.py' },
    { id: 'sort', name: 'Sort', icon: 'sort', stage: 'Rank',
      by: 'Reciprocal rank fusion, then the broadcasters', code: 'retrieval/fusion.py' },
    { id: 'write', name: 'Write', icon: 'write', stage: 'Generate', kind: 'model',
      by: 'gpt-oss:20b, from the found programmes only', code: 'models/generation.py' },
    { id: 'check', name: 'Check', icon: 'check', stage: 'Analyze',
      by: 'Every cited programme must be in the results', code: 'retrieval/bm25.py · verify' },
  ];

  // the first value any trace step recorded for this key
  const recorded = (state, key) => (state.steps || []).map((step) => step.data?.[key]).find((v) => v !== undefined);

  function funnelHtml(funnel) {
    if (!funnel?.steps?.length) return '';
    const total = funnel.total || 1;
    const row = (label, n, zero) => `<li class="${zero ? 'zero' : ''}"><span>${safe(label)}</span><b>${number(n)}</b>` +
      `<span class="barline"><span data-width="${Math.max(n ? 2 : 0, 100 * n / total)}"></span></span></li>`;
    const rows = [row(`All ${funnel.label || 'programmes searched'}`, funnel.total)]
      .concat(funnel.steps.map((step) => row(step.wanted, step.remaining, !step.remaining)));
    const relax = funnel.matched ? [] : funnel.relax.filter((r) => r.would_match).sort((a, b) => b.would_match - a.would_match);
    return `<ol class="funnel">${rows.join('')}</ol>` + (relax.length
      ? `<p class="hint">Without <q>${safe(relax[0].wanted)}</q>, ${plural(relax[0].would_match, 'programme')} would match.</p>` : '');
  }

  // The per-answer metrics of eval/metrics.py (computed in ui/pipeline.py), as facts
  const share = (v) => v == null ? '—' : `${Math.round(100 * v)}%`;
  function metricLine(requirements) {
    if (!requirements || requirements.share == null) return '';
    const met = Math.round(requirements.share * requirements.checked);
    return `<div class="facts"><span class="fact metric" title="constraint_satisfaction() in eval/metrics.py">` +
      `<b>${share(requirements.share)}</b> of the ${plural(requirements.checked, 'programme')} given to the answer meet every requirement` +
      ` (${met} of ${requirements.checked})</span></div>`;
  }
  function citationFacts(c) {
    if (!c) return '';
    return '<div class="facts">' +
      `<span class="fact metric" title="citation_metrics() in eval/metrics.py: share of citations that point to a given programme"><b>${share(c.valid)}</b> valid citations</span>` +
      `<span class="fact metric" title="citation_metrics() in eval/metrics.py: share of the given programmes that are cited"><b>${share(c.context_coverage)}</b> of the given programmes cited</span>` +
      '</div>';
  }

  // One plain body per step, from the live job state and, once done, the result
  function body(step, state) {
    const route = recorded(state, 'route');
    const direct = route && (route.tool || route) === 'llm_answer';
    const ex = state.result?.explanation;
    const filters = route?.filters || {};
    if (step.id === 'understand') {
      if (!route) return '<p>Reading your question…</p>';
      if (direct) return '<p>Decided that this question needs no programme search.</p>';
      const asks = requirements(filters);
      const where = filters.source ? (BROADCASTER[String(filters.source).toLowerCase()] || filters.source) : 'all broadcasters';
      return `<p>${route.query ? `Read it as a search for <q>${safe(route.query)}</q>` : 'Read it as a search by requirements only'} in ${safe(where)}.</p>` +
        (asks.length ? `<div class="facts">${asks.map((a) => `<span class="fact">${safe(a)}</span>`).join('')}</div>` : '');
    }
    if (direct) return '<p>Not needed for this question.</p>';
    if (step.id === 'search') {
      const counts = recorded(state, 'results_per_source');
      if (!counts) return '<p>Searching…</p>';
      // only the broadcasters that were searched
      const only = filters.source ? String(filters.source).toLowerCase() : null;
      const where = Object.entries(counts).filter(([s]) => !only || s.toLowerCase() === only).map(([s, n]) => `<span class="fact"><b>${safe(BROADCASTER[s.toLowerCase()] || s)}</b> ${number(n)}</span>`).join('');
      return `<p>${filters.live ? 'Searched the TV guide' : 'Searched the catalogues'} and kept the best candidates from each broadcaster.</p><div class="facts">${where}</div>`;
    }
    if (step.id === 'filter') {
      const funnel = ex?.funnel || recorded(state, 'filter_funnel');
      const asks = requirements(filters);
      if (!asks.length) return '<p>You gave no requirements, so nothing was filtered out.</p>';
      const met = metricLine(state.result?.metrics?.requirements);
      if (!funnel) return `<p>Kept only programmes that meet: ${safe(asks.join(', '))}.</p>` + met;
      return `<p>${funnel.matched ? `${plural(funnel.matched, 'programme')} of ${number(funnel.total)} met all of your requirements.`
        : 'No programme met all of your requirements.'}</p>` + funnelHtml(funnel) + met;
    }
    if (step.id === 'sort') {
      const merged = recorded(state, 'merged');
      if (!merged) return '<p>Waiting for the candidates…</p>';
      if (!merged.length) return '<p>No programme was left to sort.</p>';
      const cited = new Set(recorded(state, 'cited') || []);
      return `<p>Combined the keyword and meaning rankings into one list and passed the top ${plural(merged.length, 'programme')} to the answer.</p>` +
        `<ol class="mini-list">${merged.map((p) => `<li>${safe(p.title)}${cited.has(p.uid) ? ' <small>· cited</small>' : ''}</li>`).join('')}</ol>`;
    }
    if (step.id === 'write') {
      const read = recorded(state, 'context_length');
      const answer = state.result?.answer || recorded(state, 'answer');
      if (!read && !answer) return '<p>Waiting…</p>';
      return `<p>Wrote the answer only from the programmes it was given.</p><div class="facts">` +
        (read ? `<span class="fact">read <b>${number(read)}</b> characters</span>` : '') +
        (answer ? `<span class="fact">wrote <b>${number(answer.length)}</b></span>` : '') + '</div>';
    }
    if (step.id === 'check') {
      const cited = recorded(state, 'cited');
      const invalid = recorded(state, 'invalid') || [];
      if (!cited) return state.status === 'complete' ? '<p>Nothing to check: no programme was cited.</p>' : '<p>Waiting for the answer…</p>';
      return (invalid.length
        ? `<p class="error">${plural(invalid.length, 'cited programme')} ${invalid.length === 1 ? 'was' : 'were'} not in the results.</p>`
        : `<p>All ${plural(cited.length, 'programme')} the answer cites ${cited.length === 1 ? 'was' : 'were'} in the search results.</p>`) +
        citationFacts(state.result?.metrics?.citations);
    }
    return '';
  }

  function status(step, state) {
    const stage = (state.stages || []).find((entry) => entry.name === step.stage);
    const route = recorded(state, 'route');
    if (route && (route.tool || route) === 'llm_answer' && !['understand', 'write'].includes(step.id)) return 'skipped';
    if (!stage) return state.status === 'running' ? 'pending' : 'done';
    return { complete: 'done', running: 'active', failed: 'failed', skipped: 'skipped' }[stage.status] || 'pending';
  }

  // ------------------------------------------------------------------ the inspector panel
  const open = new Set();          // technical details the reader opened, kept across redraws
  const snapshots = new Map();     // job id -> recorded execution, once the job is done
  let shown = null;

  async function execution(turn) {
    if (!turn.id) throw new Error('This answer has no recorded execution.');
    const done = turn.state.status !== 'running';
    if (done && snapshots.has(turn.id)) return snapshots.get(turn.id);
    const data = await request(turn.id);
    if (done) snapshots.set(turn.id, data);
    return data;
  }

  async function fillTechnical(element, turn) {
    const step = STEPS.find((s) => s.id === element.dataset.step);
    const target = element.querySelector('.tech-body');
    try {
      const data = await execution(turn);
      if (step.id === 'filter') {
        const funnel = turn.state.result?.explanation?.funnel || recorded(turn.state, 'filter_funnel');
        target.innerHTML = funnel ? sheet({
          'Programmes checked': funnel.total,
          ...Object.fromEntries(funnel.steps.map((s) => [`After “${s.wanted}”`, s.remaining])),
          ...Object.fromEntries(funnel.relax.map((r) => [`Fail only “${r.wanted}”`, r.would_match])),
          'Per broadcaster': funnel.sources,
        }) + '<p class="note">The search step below filters with the same requirements.</p>' + technical(data, step.stage)
          : technical(data, step.stage);
      } else {
        target.innerHTML = technical(data, step.stage);
      }
    } catch (error) {
      target.innerHTML = `<p class="note">${safe(error.message)}</p>`;
    }
  }

  function render(turn) {
    shown = turn;
    const state = turn.state;
    $('inspector-title').textContent = turn.question;
    const statusLine = $('inspector-status');
    statusLine.classList.toggle('running', state.status === 'running');
    statusLine.textContent = state.status === 'running' ? 'Working…'
      : state.status === 'error' ? (state.error || 'The question failed.')
        : `Answered in ${Number(state.result?.total_seconds ?? state.elapsed ?? 0).toFixed(1)} s`;

    const html = STEPS.map((step) => {
      const s = status(step, state);
      const stage = (state.stages || []).find((entry) => entry.name === step.stage);
      const time = !step.shared && stage?.seconds != null && s !== 'skipped' ? `<time>${seconds(stage.seconds)}</time>` : '';
      const by = step.id === 'search' && recorded(state, 'route')?.filters?.live
        ? 'The TV guide of each broadcaster' : step.by;
      const key = `${turn.key}:${step.id}`;
      const canInspect = turn.id && s !== 'pending' && s !== 'skipped';
      return `<li class="step ${s} ${step.kind || ''}" data-step="${step.id}">` +
        `<span class="dot"><svg><use href="#i-${step.icon}"/></svg></span>` +
        `<div class="step-head"><b>${step.name}</b>${time}</div>` +
        `<p class="step-by">${safe(by)} · <code>${safe(step.code)}</code></p>` +
        `<div class="step-body">${body(step, state)}` +
        (canInspect ? `<details class="tech" data-key="${safe(key)}"${open.has(key) ? ' open' : ''}><summary>Technical details</summary><div class="tech-body"><p class="note">Loading…</p></div></details>` : '') +
        '</div></li>';
    }).join('');

    const timeline = $('timeline');
    if (timeline.dataset.html === html) return;
    timeline.dataset.html = html;
    timeline.innerHTML = html;
    // widths are set here, not in the markup: the page's CSP allows no inline styles
    timeline.querySelectorAll('[data-width]').forEach((bar) => { bar.style.width = bar.dataset.width + '%'; });
    timeline.querySelectorAll('details.tech').forEach((element) => {
      const item = element.closest('.step');
      element.addEventListener('toggle', () => {
        if (element.open) { open.add(element.dataset.key); fillTechnical(item, shown); }
        else open.delete(element.dataset.key);
      });
      if (element.open) fillTechnical(item, turn);
    });
  }

  // Before the first question: the pipeline itself, as an overview of the architecture
  function overview() {
    $('timeline').dataset.html = '';
    $('timeline').innerHTML = STEPS.map((step) =>
      `<li class="step pending ${step.kind || ''}"><span class="dot"><svg><use href="#i-${step.icon}"/></svg></span>` +
      `<div class="step-head"><b>${step.name}</b></div>` +
      `<p class="step-by">${safe(step.by)} · <code>${safe(step.code)}</code></p>` +
      `<div class="step-body"><p class="note">${safe(PURPOSE[step.id])}</p></div></li>`).join('');
  }
  const PURPOSE = {
    understand: 'Decides whether the question needs a programme search, and turns it into search words and requirements.',
    search: 'Finds candidates in the 3Cat and ARD catalogues, or in the TV guide for live questions.',
    filter: 'Keeps only programmes that meet every requirement, such as language, length or broadcaster.',
    sort: 'Combines the keyword and meaning rankings into one list, then merges the broadcasters.',
    write: 'Writes the answer from the found programmes only, citing each one.',
    check: 'Verifies that every programme the answer cites was really found.',
  };
  overview();

  window.inspector = { render, shown: () => shown };
  window.executionUI = { request, safe, sheet, detail, seconds, score, renderStage, wanted, requirements };
})();
