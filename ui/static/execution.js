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
    root.innerHTML = (name === 'Analyze' ? window.filterAuditHtml?.(execution.filter_audit) || '' : '') + technical(execution, name);
  }

  // ------------------------------------------------------------------ the steps
  const STEPS = [
    { id: 'understand', name: 'Understand', icon: 'understand', stage: 'Plan', kind: 'gemma',
      by: 'FunctionGemma (fine-tuned) and routing rules', code: 'models/decision.py' },
    { id: 'search', name: 'Search', icon: 'search', stage: 'Search',
      by: 'Keyword search (BM25) and meaning search (BGE-M3)', code: 'retrieval/bm25.py' },
    { id: 'filter', name: 'Filter', icon: 'filter', stage: 'Search', shared: true,
      by: 'Applied metadata filters', code: 'models/query_builder.py' },
    { id: 'sort', name: 'Sort', icon: 'sort', stage: 'Rank',
      by: 'Reciprocal rank fusion, then the broadcasters', code: 'retrieval/fusion.py' },
    { id: 'write', name: 'Write', icon: 'write', stage: 'Generate', kind: 'model',
      by: 'gpt-oss:20b: the answer, or new search words when nothing was usable', code: 'models/generation.py' },
    { id: 'check', name: 'Check', icon: 'check', stage: 'Analyze',
      by: 'Every cited programme must be in the results', code: 'retrieval/bm25.py · verify' },
  ];

  // the last value any trace step recorded for this key, so the last search when it searched again
  // (the route is the first one: no_results records the branch name under the same key)
  const recorded = (state, key, first = false) => {
    const values = (state.steps || []).map((step) => step.data?.[key]).filter((v) => v !== undefined);
    return first ? values[0] : values.at(-1);
  };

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

  const share = (v) => v == null ? '—' : `${Math.round(100 * v)}%`;

  // ------------------------------------------------------------------ what each step shows
  const METHOD = { 'BM25': 'Keyword search (BM25)', 'Dense retrieval': 'Meaning search (BGE-M3)',
    'Catalogue filters': 'Requirements only, no search words', 'Programme guide': 'TV guide',
    'Catalogue title lookup': 'Title lookup in the catalogue', 'Guide title lookup': 'Title lookup in the TV guide' };
  const MODE = { title: 'it names a title, so exact words count most', description: 'it describes a plot, so meaning counts most',
    keywords: 'it names a theme, so meaning counts most', query: 'it is free text, so meaning counts most',
    live: 'it asks about live TV', default: 'both count the same' };
  const rankCell = (n) => n ? `#${n}` : '<span class="faint">–</span>';
  const pill = (text, kind = '') => `<span class="pill ${kind}">${text}</span>`;
  const src = (s) => BROADCASTER[String(s || '').toLowerCase()] || s || '';

  // every search the answer was built from: the first from Understand, later ones from Write (search again)
  function attempts(state) {
    const route = recorded(state, 'route', true);
    const tries = (state.steps || []).map((step) => step.data?.search_again).filter(Boolean);
    const first = route?.query || route?.filters?.title || '';
    return [{ words: first, from: 'Understand' }, ...tries.map((t) => ({ words: t.after, from: 'Write', reason: t.reason }))];
  }

  function searchBody(state, story) {
    const counts = recorded(state, 'results_per_source');
    const s = story?.search;
    const searches = attempts(state);
    const words = (text) => text ? `<q>${safe(text)}</q>` : 'requirements only';
    const asked = !s ? (counts ? `Searched ${listOf(Object.keys(counts).map(src))}.` : 'Searching…')
      : (s.title ? `Looked up the title <q>${safe(s.title)}</q>`
        : s.live ? `Searched the TV guide for what is ${safe(WHEN[String(s.live).toLowerCase()] || `on air at ${s.live}`)}${s.text ? ` and <q>${safe(s.text)}</q>` : ''}`
          : s.text ? `Searched for <q>${safe(s.text)}</q>` : 'Searched by your requirements only (no search words)') +
        ((s.sources || []).length ? ` in ${safe(listOf(s.sources.map(src)))}` : '') + '.';
    const weights = story?.sort?.weights;
    const weighting = weights && s?.text && !s.live && !s.title
      ? `<p class="small">Keyword search counts ×${weights.bm25}, meaning search ×${weights.dense}: ${safe(MODE[story.sort.mode] || MODE.default)}.</p>` : '';
    const found = counts ? `<div class="pills">${Object.entries(counts).filter(([, n]) => n != null)
      .map(([name, n]) => pill(`<b>${safe(src(name))}</b> ${number(n)} ${n === 1 ? 'result' : 'results'}`)).join('')}</div>` : '';
    const history = searches.length > 1 ? '<ol class="attempts">' + searches.map((a, i) =>
      `<li class="${i === searches.length - 1 ? 'current' : ''}"><span class="pos">${i + 1}</span>` +
      `<span>${words(a.words)}<small>${i ? `new words from Write: ${safe(a.reason)}` : 'from Understand'}</small></span></li>`).join('') + '</ol>' : '';
    return `<p>${asked}</p>` +
      (s?.methods?.length ? `<div class="pills">${s.methods.map((m) => pill(safe(METHOD[m] || m), 'method')).join('')}</div>` : '') +
      weighting + found + (history ? `<h4>${searches.length} searches</h4>${history}` : '');
  }

  function filterBody(state, story, filters) {
    const audit = window.filterAuditHtml?.(state.result?.metrics?.filter_audit) || '';
    const asks = requirements(filters);
    if (!asks.length) return audit + '<p>No applied metadata filters were recorded.</p>' + sourceLists(recorded(state, 'search_results'));
    const view = story?.filter || recorded(state, 'filter_view');
    const funnel = state.result?.explanation?.funnel || recorded(state, 'filter_funnel');
    const head = audit + '<p>Filters applied by the router:</p>' + `<div class="pills">${asks.map((a) => pill(safe(a), 'req')).join('')}</div>` +
      (funnel ? `<p class="small">${number(funnel.matched)} of ${number(funnel.total)} ${safe(funnel.label || 'programmes')} meet all of them.</p>` : '');
    if (!view) return head + (funnel ? funnelHtml(funnel) : '');
    const before = view.before.map((row, i) => `<li class="${row.kept ? 'kept' : 'removed'}">` +
      `<span class="pos">${i + 1}</span><span class="name"><span class="t">${safe(row.title)}</span>` +
      (row.kept ? '' : `<small>${row.fails.map((f) => `✗ ${safe(f.wanted)}${f.actual ? ` (${safe(f.actual)})` : ''}`).join(' · ')}</small>`) +
      `</span>${row.kept ? pill('kept', 'ok') : pill('removed', 'bad')}</li>`).join('');
    const after = view.after.map((row, i) => `<li><span class="pos">${i + 1}</span><span class="name">${safe(row.title)}</span>` +
      (row.was ? (row.was === i + 1 ? '' : pill(`was #${row.was}`)) : pill('new', 'new')) + '</li>').join('');
    const removed = view.before.filter((row) => !row.kept).length;
    const summary = !removed ? 'Every programme at the top already met them.'
      : !view.after.length ? `None of the top ${view.before.length} met them, so nothing was left.`
        : `${plural(removed, 'programme')} of the top ${view.before.length} did not meet them and ${removed === 1 ? 'was' : 'were'} removed; the next ones moved up.`;
    return head + `<p class="small">${summary}</p>` +
      `<div class="compare-lists"><div><h4>Before the requirements</h4>${foldList(before, view.before.length)}</div>` +
      `<div><h4>After</h4>${view.after.length ? foldList(after, view.after.length) : '<ol class="rank-list"><li class="empty">Nothing left</li></ol>'}</div></div>` +
      (funnel && !funnel.matched ? funnelHtml(funnel) : '');
  }

  function resultList(rows) {
    if (rows == null) return '<p class="note">This list was not recorded for this run.</p>';
    if (!rows.length) return '<p class="note">No programmes.</p>';
    return '<ol class="rank-list">' + rows.map((row, i) =>
      `<li><span class="pos">${i + 1}</span><span class="name">${safe(row.title || row.uid)}` +
      `${row.source || row.channel ? `<small>${safe([src(row.source), row.channel].filter(Boolean).join(' · '))}</small>` : ''}</span></li>`).join('') + '</ol>';
  }

  function sourceLists(lists) {
    if (lists == null) return '<p class="note">This list was not recorded for this run.</p>';
    const sources = Object.entries(lists);
    return sources.length ? sources.map(([source, rows]) =>
      `<h4>${safe(src(source))}</h4>${resultList(rows)}`).join('') : '<p class="note">No programmes.</p>';
  }

  // Sort: each broadcaster's own ranking against the one combined list passed to the answer
  function sortBody(state) {
    const merged = recorded(state, 'merged');
    if (!merged) return '<p>Waiting for the candidates…</p>';
    const out = recorded(state, 'below_relevance') || [];
    const floor = recorded(state, 'merge_floor');
    if (!merged.length && !out.length) return '<p>No programme was left to sort.</p>';
    const sim = (v) => v == null ? '<span class="faint">–</span>' : Number(v).toFixed(2);
    const row = (p, final, dropped) => `<tr class="${dropped ? 'dropped' : ''}"><td class="pos">${final ? `#${final}` : '–'}</td>` +
      `<td class="name">${safe(p.title)}<small>${safe(src(p.source))}</small></td>` +
      `<td>${p.rank_in_source ? `#${p.rank_in_source}` : '<span class="faint">–</span>'}</td><td>${sim(p.cosine)}</td></tr>`;
    return `<p>${floor ? 'Ordered by each programme\'s place in its broadcaster and its meaning similarity, which is comparable across broadcasters.'
      : 'Merged the broadcasters by each programme\'s place in its own list.'} The top ${plural(merged.length, 'programme')} go to the answer.</p>` +
      '<div class="table-scroll"><table class="rank-table"><thead><tr><th>New</th><th>Programme</th><th>In its broadcaster</th><th>Similarity</th></tr></thead><tbody>' +
      merged.map((p, i) => row(p, i + 1, false)).join('') +
      // the closest misses only; the rest is a count
      [...out].sort((a, b) => b.cosine - a.cosine).slice(0, 3).map((p) => row(p, null, true)).join('') + '</tbody></table></div>' +
      (out.length && floor ? `<p class="small">Greyed: left out, more than ${floor.relevance_margin} below the best match (${Number(floor.best).toFixed(2)}), so under ${Number(floor.floor).toFixed(2)}` +
        `${out.length > 3 ? `; ${out.length - 3} more were left out the same way` : ''}. ` +
        'A programme whose words matched at the top of keyword search is kept anyway.</p>' : '') +
      '<button type="button" class="link-button" data-action="grade">Grade these results →</button>';
  }

  function writeBody(state) {
    const m = state.result?.metrics;
    const read = recorded(state, 'context_length');
    const answer = state.result?.answer || recorded(state, 'answer');
    if (!read && !answer) return '<p>Waiting…</p>';
    const model = (m?.models || []).find((name) => name.startsWith('gpt')) || 'gpt-oss';
    const tries = (state.steps || []).map((step) => step.data?.search_again).filter(Boolean).length;
    return `<p>${safe(model)} wrote the answer only from the programmes in Sort.</p>` +
      (tries ? `<p class="small">Before that, it found nothing usable ${tries === 1 ? 'once' : `${tries} times`} and picked new search words (see Search).</p>` : '') +
      '<div class="pills">' +
      (read ? pill(`read <b>${number(read)}</b> characters`) : '') +
      (m?.output_tokens != null ? pill(`<b>${number(m.output_tokens)}</b> tokens written`) : '') +
      (m?.generation_seconds != null ? pill(`<b>${Number(m.generation_seconds).toFixed(1)} s</b>`) : '') + '</div>';
  }

  function checkBody(state) {
    const cited = recorded(state, 'cited');
    const invalid = recorded(state, 'invalid') || [];
    const m = state.result?.metrics;
    if (!cited) return state.status === 'complete' ? '<p>Nothing to check: no programme was cited.</p>' : '<p>Waiting for the answer…</p>';
    if (!cited.length) return '<p>The answer cited no programmes, so there was nothing to check.</p>' +
      (m?.question_answer != null ? `<div class="pills">${pill(`question ↔ answer <b>${Number(m.question_answer).toFixed(2)}</b>`, 'metric')}</div>` : '');
    const verdict = invalid.length
      ? `<p class="error">${plural(invalid.length, 'cited programme')} ${invalid.length === 1 ? 'was' : 'were'} not in the results: ${safe(invalid.join(', '))}.</p>`
      : `<p>All ${plural(cited.length, 'programme')} the answer cites ${cited.length === 1 ? 'was' : 'were'} in the search results.</p>`;
    const given = recorded(state, 'merged') || [];
    const citedRows = given.filter((row) => cited.includes(row.uid));
    const sim = (v) => Number(v).toFixed(2);
    return verdict + (citedRows.length ? `<h4>Cited</h4>${resultList(citedRows)}` : '') + '<div class="pills">' +
      (m?.citations?.valid != null ? pill(`<b>${share(m.citations.valid)}</b> valid citations`, 'metric') : '') +
      (m?.citations?.context_coverage != null ? pill(`<b>${share(m.citations.context_coverage)}</b> of the given programmes cited`, 'metric') : '') +
      (!m?.filter_audit && m?.requirements?.share != null ? pill(`<b>${share(m.requirements.share)}</b> meet applied filters (legacy)`, 'metric') : '') +
      (m?.question_answer != null ? pill(`question ↔ answer <b>${sim(m.question_answer)}</b>`, 'metric') : '') +
      (m?.answer_programmes != null ? pill(`answer ↔ programmes <b>${sim(m.answer_programmes)}</b>`, 'metric') : '') +
      '</div><p class="small">Similarities are BGE-M3 cosines from −1 to 1.</p>';
  }

  const listOf = (items) => items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items.at(-1);

  // One plain body per step, from the live job state and, once done, the result's story
  function body(step, state) {
    const route = recorded(state, 'route', true);
    const direct = route && (route.tool || route) === 'llm_answer';
    const filters = route?.filters || {};
    const story = state.result?.story;
    if (step.id === 'understand') {
      if (!route) return '<p>Reading your question…</p>';
      if (direct) return `<p><b>Before:</b> ${safe(state.question)}</p><p><b>After:</b> Answer directly, without a programme search.</p>`;
      const asks = requirements(filters);
      const where = filters.source ? src(filters.source) : 'all broadcasters';
      const words = route.query || filters.description || filters.keywords || filters.genres;
      const read = filters.title ? `Read it as a search for the title <q>${safe(filters.title)}</q>${words ? ` and <q>${safe(words)}</q>` : ''}`
        : words ? `Read it as a search for <q>${safe(words)}</q>` : 'Read it as a search by requirements only';
      return `<p><b>Before:</b> ${safe(state.question)}</p><p><b>After:</b> ${read} in ${safe(where)}.</p>` +
        (asks.length ? `<div class="pills">${asks.map((a) => pill(safe(a), 'req')).join('')}</div>` : '');
    }
    if (step.id === 'write') return direct ? '<p>Answered directly, without programme data.</p>' : writeBody(state);
    if (direct) return '<p>Not needed for this question.</p>';
    if (step.id === 'search') {
      const guide = recorded(state, 'live_guide_results');
      const live = route?.include_live ? '<h4>Live guide · on air now</h4>' +
        (guide == null ? '<p class="note">Live guide results were not recorded for this run.</p>' : sourceLists(guide)) : '';
      return searchBody(state, story) + live;
    }
    if (step.id === 'filter') return filterBody(state, story, filters);
    if (step.id === 'sort') return sortBody(state);
    if (step.id === 'check') return checkBody(state);
    return '';
  }

  // the arrow from Write back to Search, drawn when it searched again
  function loopHtml(state) {
    const tries = (state.steps || []).map((step) => step.data?.search_again).filter(Boolean);
    if (!tries.length) return '';
    const last = tries.at(-1);
    return `<li class="loop" aria-label="Write went back to Search">` +
      `<span class="loop-arrow" aria-hidden="true">↺</span><div><b>Back to Search ${tries.length === 1 ? 'once' : `${tries.length} times`}</b>` +
      `<p class="small">Write found nothing usable (${safe(last.reason)}), so gpt-oss picked new search words: <q>${safe(last.after || 'requirements only')}</q>. ` +
      `At most ${last.max_attempts} searches.</p></div></li>`;
  }

  function status(step, state) {
    const stage = (state.stages || []).find((entry) => entry.name === step.stage);
    const route = recorded(state, 'route', true);
    if (route && (route.tool || route) === 'llm_answer' && !['understand', 'write'].includes(step.id)) return 'skipped';
    if (!stage) return state.status === 'running' ? 'pending' : 'skipped';
    return { complete: 'done', running: 'active', failed: 'failed', skipped: 'skipped' }[stage.status] || 'pending';
  }

  // ------------------------------------------------------------------ the inspector panel
  const open = new Set();          // technical details the reader opened, kept across redraws
  const snapshots = new Map();     // job id -> recorded execution, once the job is done
  let shown = null;

  function renderMiniFlow(state) {
    $('mini-flow').innerHTML = '<div class="mini-flow-caption">Pipeline overview <span>Steps may be skipped</span></div>' +
      '<ol class="mini-flow-steps">' + STEPS.map((step, index) => {
        const current = state ? status(step, state) : 'pending';
        const label = `${step.name}: ${current === 'pending' ? 'waiting' : current}`;
        const looped = state && step.id === 'write' && (state.steps || []).some((s) => s.data?.search_again);
        return `<li class="mini-step ${current}" data-step="${step.id}" aria-label="${label}" title="${label}">` +
          `<span class="mini-dot">${index + 1}</span><span>${step.name}</span>` +
          (looped ? '<span class="mini-loop" title="Write went back to Search with new words">↺ Search</span>' : '') + '</li>';
      }).join('') + '</ol>';
  }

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

    window.flowchart?.render(turn);
    renderMiniFlow(state);
    const html = STEPS.map((step) => {
      const s = status(step, state);
      const stage = (state.stages || []).find((entry) => entry.name === step.stage);
      const time = !step.shared && stage?.seconds != null && s !== 'skipped' ? `<time>${seconds(stage.seconds)}</time>` : '';
      const by = step.id === 'search' && recorded(state, 'route', true)?.filters?.live
        ? 'The TV guide of each broadcaster' : step.by;
      const key = `${turn.key}:${step.id}`;
      const canInspect = turn.id && s !== 'pending' && s !== 'skipped';
      return `<li class="step ${s} ${step.kind || ''}" data-step="${step.id}">` +
        `<span class="dot"><svg><use href="#i-${step.icon}"/></svg></span>` +
        `<div class="step-head"><b>${step.name}</b>${time}</div>` +
        `<p class="step-by">${safe(by)}</p>` +
        `<div class="step-body">${body(step, { ...state, question: turn.question })}` +
        (canInspect ? `<details class="tech" data-key="${safe(key)}"${open.has(key) ? ' open' : ''}><summary>Technical details</summary><div class="tech-body"><p class="note">Loading…</p></div></details>` : '') +
        '</div></li>' + (step.id === 'write' ? loopHtml(state) : '');
    }).join('');

    const timeline = $('timeline');
    if (timeline.dataset.html === html) return;
    timeline.dataset.html = html;
    timeline.innerHTML = html;
    // widths are set here, not in the markup: the page's CSP allows no inline styles
    timeline.querySelectorAll('[data-width]').forEach((bar) => { bar.style.width = bar.dataset.width + '%'; });
    timeline.querySelector('[data-action="grade"]')?.addEventListener('click', () => window.openOverall?.('relevance-panel'));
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
    shown = null;
    $('inspector-title').textContent = 'The pipeline';
    $('inspector-status').textContent = 'Every question goes through these steps. Ask one to watch them run.';
    $('inspector-status').classList.remove('running');
    renderMiniFlow();
    $('timeline').dataset.html = '';
    $('timeline').innerHTML = STEPS.map((step) =>
      `<li class="step pending ${step.kind || ''}" data-step="${step.id}"><span class="dot"><svg><use href="#i-${step.icon}"/></svg></span>` +
      `<div class="step-head"><b>${step.name}</b></div>` +
      `<p class="step-by">${safe(step.by)}</p>` +
      `<div class="step-body"><p class="note">${safe(PURPOSE[step.id])}</p></div></li>`).join('');
  }
  const PURPOSE = {
    understand: 'Decides whether the question needs a programme search, and turns it into search words and requirements.',
    search: 'Finds candidates in the 3Cat and ARD catalogues, or in the TV guide for live questions.',
    filter: 'Keeps only programmes that meet every requirement, such as language, length or broadcaster.',
    sort: 'Combines the keyword and meaning rankings into one list, then merges the broadcasters.',
    write: 'Writes the answer from the found programmes only. If none of them is usable, it picks new search words and goes back to Search, at most three times.',
    check: 'Verifies that every programme the answer cites was really found.',
  };
  overview();

  window.inspector = { render, reset: overview, shown: () => shown };
  window.executionUI = { request, safe, sheet, detail, seconds, score, renderStage, wanted, requirements };
})();
