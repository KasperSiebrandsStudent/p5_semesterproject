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
  const tr = (...args) => window.uiText.t(...args);
  const safe = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const value = (v) => Array.isArray(v) ? v.map(value).join(', ') || '—' :
    v && typeof v === 'object' ? Object.entries(v).map(([k, item]) => `${k} ${value(item)}`).join(' · ') || '—' :
      v == null || v === '' ? '—' : String(v);
  const seconds = (n) => n == null ? '—' : `${Number(n).toFixed(2)} s`;
  const score = (n) => n == null ? '—' : Number(n).toFixed(3);
  const number = (n) => Number(n).toLocaleString(window.uiText.locale());
  const plural = (n, word, many = word + 's') => `${number(n)} ${tr(n === 1 ? word : many)}`;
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
  const BROADCASTER = { zdf: 'ZDF', ard: 'ARD', '3cat': '3Cat' };
  const WHEN = { now: 'on air now', next: 'on next', today: 'on today', tonight: 'on tonight', tomorrow: 'on tomorrow' };
  const SEARCH_TEXT = ['query', 'keywords', 'description', 'title', 'genres'];
  function wanted(key, v) {
    const text = value(v);
    if (key === 'source') return BROADCASTER[text.toLowerCase()] || text;
    if (key === 'max_duration_minutes') return tr('at most {0} min', text);
    if (key === 'audio_language') return tr('{0} audio', language(text));
    if (key === 'subtitle_language') return tr('{0} subtitles', language(text));
    if (key === 'releaseDate') return tr('from {0} on', text);
    if (key === 'live') return tr(WHEN[text.toLowerCase()] || 'on air at {0}', text);
    if (key === 'channel') return tr('on {0}', text);
    return `${key.replace(/_/g, ' ')} ${text}`;
  }
  const language = (code) => {
    try { return new Intl.DisplayNames([window.uiText.locale()], { type: 'language' }).of(code); }
    catch (_) { return LANGUAGE[code] || code; }
  };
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
      return row ? [`${event.provider} ${tr(event.name)} #${row.rank} (${score(row.score)})`] : [];
    });
    const { rank, score: raw, uid, title, description, duration, ...metadata } = hit;
    const label = `<span class="execution-rank">${rank}</span> ${safe(title || uid)}` +
      (cosine != null ? ` <small>${tr('cosine')} ${score(cosine)}</small>` : '') + (cited ? ` <small>${tr('cited')}</small>` : '');
    return detail(uid, label, (description ? `<p>${safe(description)}</p>` : '') + sheet({
      [tr('Source')]: operation.provider, ID: uid, [tr('Rank in this list')]: rank, [tr('Ranking score')]: score(raw),
      [tr('Query → result')]: cosine != null ? `${score(cosine)} ${tr('cosine')} · ${dense?.model}` : tr('Unavailable'),
      [tr('Answer → result')]: related ? `${score(related.score)} ${tr('cosine')} · ${execution.semantic_model}` : tr('Unavailable'),
      [tr('Other recorded ranks')]: branches,
      [tr('Selected for answer')]: finalRank >= 0 ? tr('Yes · final rank {0}', finalRank + 1) : tr('No'),
      [tr('Cited in answer')]: execution.status === 'running' ? tr('Pending') : cited ? tr('Yes') : tr('No'),
      ...(related ? { [tr('Cited text')]: related.claim } : {}),
      ...(duration != null ? { [tr('Runtime')]: `${Math.round(duration / 60)} min` } : {}),
      ...metadata,
    }));
  }

  function searchDetails(events, execution) {
    return events.map((event) => {
      const results = event.results || [];
      const facts = sheet({ [tr('Query')]: event.query || tr('Filters only'), [tr('Parameters')]: event.filters,
        [tr('Model')]: event.model, [tr('Score scale')]: event.similarity ? tr('Cosine, −1 to 1') : tr('Method-specific ranking score'),
        [tr('Result limit')]: event.limit, [tr('Started at')]: seconds(event.start), [tr('Window starts')]: event.window_start,
        [tr('Window ends')]: event.window_end, [tr('RRF weights')]: event.weights, 'RRF k': event.k,
        [tr('Candidates before filters')]: event.candidates, [tr('Matches after filters')]: event.matched,
        [tr('Returned in this ranking')]: event.returned, [tr('Error')]: event.error });
      const list = results.length ? detail('results', tr('Results · {0}', results.length),
        results.map((hit) => pickedResult(hit, execution, event)).join('')) :
        `<p class="note">${event.status === 'running' ? tr('Waiting for results…') : tr('No results recorded.')}</p>`;
      return detail(event.start + '-' + event.name, `${safe(event.provider)} · ${safe(tr(event.name))}` +
        ` <small>${safe(tr(event.status))} · ${seconds(event.seconds)}</small>`, facts + list);
    }).join('');
  }

  function callsTable(calls) {
    if (!calls.length) return '';
    return detail('calls', tr('Model calls · {0}', calls.length), calls.map((call) => sheet({
      [tr('Operation')]: tr(call.name), [tr('Model')]: call.model, [tr('Status')]: tr(call.status), [tr('Duration')]: seconds(call.seconds),
      [tr('Input tokens')]: call.input_tokens, [tr('Output tokens')]: call.output_tokens,
      [tr('Started at')]: seconds(call.start), [tr('Embedding batch size')]: call.batch_size, [tr('Error')]: call.error,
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
    if (usage) parts.push(sheet({ [tr('Input tokens')]: usage.input_tokens, [tr('Output tokens')]: usage.output_tokens }));
    if (name === 'Plan' && execution.plan) parts.push(sheet({
      [tr('Planned query')]: execution.plan.query, [tr('Planned methods')]: execution.plan.methods,
      [tr('Providers')]: execution.plan.providers, [tr('Filters')]: execution.plan.filters,
      [tr('Limit per provider')]: execution.plan.limit_per_provider, [tr('Ranking mode')]: execution.plan.ranking_mode,
    }));
    if (route) parts.push(sheet({
      [tr('Route')]: route.route?.tool || route.route, [tr('Interpreted query')]: route.route?.query,
      [tr('Filters')]: route.route?.filters, [tr('Ranking mode')]: route.route?.mode,
      [tr('Router output parsed')]: route.parsed, [tr('Routing rule applied')]: route.overridden,
      [tr('Raw router output')]: route.router_raw,
    }));
    if (events.length) parts.push(searchDetails(events, execution));
    if ((name === 'Rank') && execution.selected.length) {
      parts.push(detail('selected', tr('Passed to the answer'), '<ol class="mini-list">' + execution.selected.map((hit) =>
        `<li>${safe(hit.title)} <small>RRF ${score(hit.rrf)}${execution.cited.includes(hit.uid) ? ` · ${tr('cited')}` : ''}</small></li>`).join('') + '</ol>'));
    }
    if (name === 'Analyze' && execution.semantic_scores.length) parts.push(sheet({
      [tr('Embedding model')]: execution.semantic_model, [tr('Scale')]: tr('Cosine, −1 to 1'),
      [tr('Question → answer')]: score(execution.metrics.similarity.query_answer[0]),
      ...Object.fromEntries(execution.semantic_scores.map((hit) => [hit.title, score(hit.score)])),
    }));
    parts.push(callsTable(calls));
    const steps = stage?.steps.map((step) => {
      const { results_per_source, entries_count, context_length, invalid, result, resolved_query } = step.data;
      const facts = Object.fromEntries(Object.entries({ [tr('Results')]: results_per_source, [tr('Selected')]: entries_count,
        [tr('Context characters')]: context_length, [tr('Invalid citations')]: invalid?.length ? invalid : undefined,
        [tr('Outcome')]: result, [tr('Resolved follow-up')]: resolved_query }).filter(([, v]) => v != null));
      return `<div class="execution-step"><span>${safe(tr(step.label))}</span><small>${step.seconds == null ? tr('running') : seconds(step.seconds)}</small></div>` +
        (Object.keys(facts).length ? sheet(facts) : '');
    }).join('');
    if (steps) parts.push(detail('steps', tr('Recorded trace steps'), steps));
    if (execution.recording) parts.push(`<p class="note">${tr('A replay holds only what its recording captured.')}</p>`);
    if (execution.error && stage?.status === 'failed') parts.unshift(`<p class="error">${safe(execution.error)}</p>`);
    return parts.filter(Boolean).join('') || `<p class="note">${tr('Nothing recorded for this step.')}</p>`;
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
      by: 'gpt-oss:20b, from the found programmes only', code: 'models/generation.py' },
    { id: 'check', name: 'Check', icon: 'check', stage: 'Analyze',
      by: 'Every cited programme must be in the results', code: 'retrieval/bm25.py · verify' },
  ];

  // the last value any trace step recorded for this key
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
    const rows = [row(tr('All {0}', tr(funnel.label || 'programmes searched')), funnel.total)]
      .concat(funnel.steps.map((step) => row(step.wanted, step.remaining, !step.remaining)));
    const relax = funnel.matched ? [] : funnel.relax.filter((r) => r.would_match).sort((a, b) => b.would_match - a.would_match);
    return `<ol class="funnel">${rows.join('')}</ol>` + (relax.length
      ? `<p class="hint">${tr('Without <q>{0}</q>, {1} would match.', safe(relax[0].wanted), plural(relax[0].would_match, 'programme'))}</p>` : '');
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

  function searchBody(state, story) {
    const counts = recorded(state, 'results_per_source');
    const s = story?.search;
    const asked = !s ? (counts ? tr('Searched {0}.', safe(listOf(Object.keys(counts).map(src)))) : tr('Searching…'))
      : (s.title ? tr('Looked up the title <q>{0}</q>', safe(s.title))
        : s.live ? tr('Searched the TV guide for what is {0}{1}', safe(tr(WHEN[String(s.live).toLowerCase()] || 'on air at {0}', s.live)), s.text ? tr(' and <q>{0}</q>', safe(s.text)) : '')
          : s.text ? tr('Searched for <q>{0}</q>', safe(s.text)) : tr('Searched by your requirements only (no search words)')) +
        ((s.sources || []).length ? tr(' in {0}', safe(listOf(s.sources.map(src)))) : '') + '.';
    const weights = story?.sort?.weights;
    const weighting = weights && s?.text && !s.live && !s.title
      ? `<p class="small">${tr('Keyword search counts ×{0}, meaning search ×{1}: {2}.', weights.bm25, weights.dense, safe(tr(MODE[story.sort.mode] || MODE.default)))}</p>` : '';
    const found = counts ? `<div class="pills">${Object.entries(counts).filter(([, n]) => n != null)
      .map(([name, n]) => pill(`<b>${safe(src(name))}</b> ${number(n)} ${tr(n === 1 ? 'result' : 'results')}`)).join('')}</div>` : '';
    return `<p>${asked}</p>` +
      (s?.methods?.length ? `<div class="pills">${s.methods.map((m) => pill(safe(tr(METHOD[m] || m)), 'method')).join('')}</div>` : '') +
      weighting + found;
  }

  function filterBody(state, story, filters) {
    const audit = window.filterAuditHtml?.(state.result?.metrics?.filter_audit) || '';
    const asks = requirements(filters);
    if (!asks.length) return audit + `<p>${tr("No applied metadata filters were recorded.")}</p>` + sourceLists(recorded(state, 'search_results'));
    const view = story?.filter || recorded(state, 'filter_view');
    const funnel = state.result?.explanation?.funnel || recorded(state, 'filter_funnel');
    const head = audit + `<p>${tr("Filters applied by the router:")}</p>` + `<div class="pills">${asks.map((a) => pill(safe(a), 'req')).join('')}</div>` +
      (funnel ? `<p class="small">${tr('{0} of {1} {2} meet all of them.', number(funnel.matched), number(funnel.total), safe(tr(funnel.label || 'programmes')))}</p>` : '');
    if (!view) return head + (funnel ? funnelHtml(funnel) : '');
    const before = view.before.map((row, i) => `<li class="${row.kept ? 'kept' : 'removed'}">` +
      `<span class="pos">${i + 1}</span><span class="name"><span class="t">${safe(row.title)}</span>` +
      (row.kept ? '' : `<small>${row.fails.map((f) => `✗ ${safe(f.wanted)}${f.actual ? ` (${safe(f.actual)})` : ''}`).join(' · ')}</small>`) +
      `</span>${row.kept ? pill(tr('kept'), 'ok') : pill(tr('removed'), 'bad')}</li>`).join('');
    const after = view.after.map((row, i) => `<li><span class="pos">${i + 1}</span><span class="name">${safe(row.title)}</span>` +
      (row.was ? (row.was === i + 1 ? '' : pill(tr('was #{0}', row.was))) : pill(tr('new'), 'new')) + '</li>').join('');
    const removed = view.before.filter((row) => !row.kept).length;
    const summary = !removed ? tr('Every programme at the top already met them.')
      : !view.after.length ? tr('None of the top {0} met them, so nothing was left.', view.before.length)
        : tr('{0} of the top {1} did not meet them and were removed; the next ones moved up.', removed, view.before.length);
    return head + `<p class="small">${summary}</p>` +
      `<div class="compare-lists"><div><h4>${tr('Before the requirements')}</h4>${foldList(before, view.before.length)}</div>` +
      `<div><h4>${tr('After')}</h4>${view.after.length ? foldList(after, view.after.length) : `<ol class="rank-list"><li class="empty">${tr("Nothing left")}</li></ol>`}</div></div>` +
      (funnel && !funnel.matched ? funnelHtml(funnel) : '');
  }

  // the first five rows, the rest one click away
  function foldList(itemsHtml, count) {
    const items = itemsHtml.split('</li>').filter(Boolean).map((item) => item + '</li>');
    if (count <= 5) return `<ol class="rank-list">${items.join('')}</ol>`;
    return `<ol class="rank-list">${items.slice(0, 5).join('')}</ol>` +
      `<details class="more"><summary>${tr('Show {0} more', count - 5)}</summary><ol class="rank-list" start="6">${items.slice(5).join('')}</ol></details>`;
  }

  function resultList(rows) {
    if (rows == null) return `<p class="note">${tr("This list was not recorded for this run.")}</p>`;
    if (!rows.length) return `<p class="note">${tr("No programmes.")}</p>`;
    return '<ol class="rank-list">' + rows.map((row, i) =>
      `<li><span class="pos">${i + 1}</span><span class="name">${safe(row.title || row.uid)}` +
      `${row.source || row.channel ? `<small>${safe([src(row.source), row.channel].filter(Boolean).join(' · '))}</small>` : ''}</span></li>`).join('') + '</ol>';
  }

  function sourceLists(lists) {
    if (lists == null) return `<p class="note">${tr("This list was not recorded for this run.")}</p>`;
    const sources = Object.entries(lists);
    return sources.length ? sources.map(([source, rows]) =>
      `<h4>${safe(src(source))}</h4>${resultList(rows)}`).join('') : `<p class="note">${tr("No programmes.")}</p>`;
  }

  // Sort: each broadcaster's own ranking against the one combined list passed to the answer
  function sortBody(state) {
    const merged = recorded(state, 'merged');
    if (!merged) return `<p>${tr("Waiting for the candidates…")}</p>`;
    const out = recorded(state, 'below_relevance') || [];
    const floor = recorded(state, 'merge_floor');
    if (!merged.length && !out.length) return `<p>${tr("No programme was left to sort.")}</p>`;
    const sim = (v) => v == null ? '<span class="faint">–</span>' : Number(v).toFixed(2);
    const row = (p, final, dropped) => `<tr class="${dropped ? 'dropped' : ''}"><td class="pos">${final ? `#${final}` : '–'}</td>` +
      `<td class="name">${safe(p.title)}<small>${safe(src(p.source))}</small></td>` +
      `<td>${p.rank_in_source ? `#${p.rank_in_source}` : '<span class="faint">–</span>'}</td><td>${sim(p.cosine)}</td></tr>`;
    return `<p>${tr(floor ? "Ordered by each programme's place in its broadcaster and its meaning similarity, which is comparable across broadcasters."
      : "Merged by each programme's place in its broadcaster, with exact title matches first. Similarity is shown for information.")} ${tr(merged.length === 1 ? 'The highest-ranked programme goes to the answer.' : 'The top {0} go to the answer.', plural(merged.length, 'programme'))}</p>` +
      `<div class="table-scroll"><table class="rank-table"><thead><tr><th>${tr("New")}</th><th>${tr("Programme")}</th><th>${tr("In its broadcaster")}</th><th>${tr("Similarity")}</th></tr></thead><tbody>` +
      merged.map((p, i) => row(p, i + 1, false)).join('') +
      // the closest misses only; the rest is a count
      [...out].sort((a, b) => b.cosine - a.cosine).slice(0, 3).map((p) => row(p, null, true)).join('') + '</tbody></table></div>' +
      (out.length && floor ? `<p class="small">${tr('Greyed: left out, more than {0} below the best match ({1}), so under {2}{3}. A programme whose words matched at the top of keyword search is kept anyway.', floor.relevance_margin, Number(floor.best).toFixed(2), Number(floor.floor).toFixed(2), out.length > 3 ? tr('; {0} more were left out the same way', out.length - 3) : '')}</p>` : '') +
      `<button type="button" class="link-button" data-action="grade">${tr("Grade these results →")}</button>`;
  }

  function writeBody(state) {
    const m = state.result?.metrics;
    const read = recorded(state, 'context_length');
    const answer = state.result?.answer || recorded(state, 'answer');
    if (!read && !answer) return `<p>${tr("Waiting…")}</p>`;
    const model = (m?.models || []).find((name) => name.startsWith('gpt')) || 'gpt-oss';
    return `<p>${tr('{0} wrote the answer only from the programmes in Sort.', safe(model))}</p>` +
      '<div class="pills">' +
      (read ? pill(tr('read <b>{0}</b> characters', number(read))) : '') +
      (m?.output_tokens != null ? pill(tr('<b>{0}</b> tokens written', number(m.output_tokens))) : '') +
      (m?.generation_seconds != null ? pill(`<b>${Number(m.generation_seconds).toFixed(1)} s</b>`) : '') + '</div>';
  }

  function checkBody(state) {
    const cited = recorded(state, 'cited');
    const invalid = recorded(state, 'invalid') || [];
    const m = state.result?.metrics;
    if (!cited) return state.status === 'complete' ? `<p>${tr("Nothing to check: no programme was cited.")}</p>` : `<p>${tr("Waiting for the answer…")}</p>`;
    if (!cited.length) return `<p>${tr("The answer cited no programmes, so there was nothing to check.")}</p>` +
      (m?.question_answer != null ? `<div class="pills">${pill(`${tr('question ↔ answer')} <b>${Number(m.question_answer).toFixed(2)}</b>`, 'metric')}</div>` : '');
    const verdict = invalid.length
      ? `<p class="error">${tr(invalid.length === 1 ? '{0} cited programme was not in the results: {1}.' : '{0} cited programmes were not in the results: {1}.', invalid.length, safe(invalid.join(', ')))}</p>`
      : `<p>${tr(cited.length === 1 ? 'The programme cited by the answer was in the search results.' : 'All {0} programmes the answer cites were in the search results.', cited.length)}</p>`;
    const given = recorded(state, 'merged') || [];
    const citedRows = given.filter((row) => cited.includes(row.uid));
    const sim = (v) => Number(v).toFixed(2);
    return verdict + (citedRows.length ? `<h4>${tr('Cited')}</h4>${resultList(citedRows)}` : '') + '<div class="pills">' +
      (m?.citations?.valid != null ? pill(tr('<b>{0}</b> valid citations', share(m.citations.valid)), 'metric') : '') +
      (m?.citations?.context_coverage != null ? pill(tr('<b>{0}</b> of the given programmes cited', share(m.citations.context_coverage)), 'metric') : '') +
      (!m?.filter_audit && m?.requirements?.share != null ? pill(tr('<b>{0}</b> meet applied filters (legacy)', share(m.requirements.share)), 'metric') : '') +
      (m?.question_answer != null ? pill(`${tr('question ↔ answer')} <b>${sim(m.question_answer)}</b>`, 'metric') : '') +
      (m?.answer_programmes != null ? pill(`${tr('answer ↔ programmes')} <b>${sim(m.answer_programmes)}</b>`, 'metric') : '') +
      `</div><p class="small">${tr("Similarities are BGE-M3 cosines from −1 to 1.")}</p>`;
  }

  const listOf = (items) => items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + tr(' and ') + items.at(-1);

  // One plain body per step, from the live job state and, once done, the result's story
  function body(step, state) {
    const route = recorded(state, 'route', true);
    const direct = route && (route.tool || route) === 'llm_answer';
    const filters = route?.filters || {};
    const story = state.result?.story;
    if (step.id === 'understand') {
      if (!route) return `<p>${tr("Reading your question…")}</p>`;
      if (direct) return `<p><b>${tr('Before')}:</b> ${safe(state.question)}</p><p><b>${tr('After')}:</b> ${tr('Answer directly, without a programme search.')}</p>`;
      const asks = requirements(filters);
      const where = filters.source ? src(filters.source) : tr('all broadcasters');
      const words = route.query || filters.description || filters.keywords || filters.genres;
      const read = filters.title ? tr('Read it as a search for the title <q>{0}</q>{1}', safe(filters.title), words ? tr(' and <q>{0}</q>', safe(words)) : '')
        : words ? tr('Read it as a search for <q>{0}</q>', safe(words)) : tr('Read it as a search by requirements only');
      return `<p><b>${tr('Before')}:</b> ${safe(state.question)}</p><p><b>${tr('After')}:</b> ${read}${tr(' in {0}', safe(where))}.</p>` +
        (asks.length ? `<div class="pills">${asks.map((a) => pill(safe(a), 'req')).join('')}</div>` : '');
    }
    if (step.id === 'write') return direct ? `<p>${tr("Answered directly, without programme data.")}</p>` : writeBody(state);
    if (direct) return `<p>${tr("Not needed for this question.")}</p>`;
    if (step.id === 'search') {
      const guide = recorded(state, 'live_guide_results');
      const live = route?.include_live ? `<h4>${tr("Live guide · on air now")}</h4>` +
        (guide == null ? `<p class="note">${tr("Live guide results were not recorded for this run.")}</p>` : sourceLists(guide)) : '';
      return searchBody(state, story) + live;
    }
    if (step.id === 'filter') return filterBody(state, story, filters);
    if (step.id === 'sort') return sortBody(state);
    if (step.id === 'check') return checkBody(state);
    return '';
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
    $('mini-flow').innerHTML = `<div class="mini-flow-caption">${tr('Pipeline overview')} <span>${tr("Steps may be skipped")}</span></div>` +
      '<ol class="mini-flow-steps">' + STEPS.map((step, index) => {
        const current = state ? status(step, state) : 'pending';
        const label = `${safe(tr(step.name))}: ${tr(current === 'pending' ? 'waiting' : current)}`;
        return `<li class="mini-step ${current}" data-step="${step.id}" aria-label="${label}" title="${label}">` +
          `<span class="mini-dot">${index + 1}</span><span>${safe(tr(step.name))}</span></li>`;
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
          [tr('Programmes checked')]: funnel.total,
          ...Object.fromEntries(funnel.steps.map((s) => [tr('After “{0}”', s.wanted), s.remaining])),
          ...Object.fromEntries(funnel.relax.map((r) => [tr('Fail only “{0}”', r.wanted), r.would_match])),
          [tr('Per broadcaster')]: funnel.sources,
        }) + `<p class="note">${tr('The search step below filters with the same requirements.')}</p>` + technical(data, step.stage)
          : technical(data, step.stage);
      } else {
        target.innerHTML = technical(data, step.stage);
      }
    } catch (error) {
      target.innerHTML = `<p class="note">${safe(tr(error.message))}</p>`;
    }
  }

  function render(turn) {
    shown = turn;
    const state = turn.state;
    $('inspector-title').textContent = turn.question;
    const statusLine = $('inspector-status');
    statusLine.classList.toggle('running', state.status === 'running');
    statusLine.textContent = state.status === 'running' ? tr('Working…')
      : state.status === 'error' ? (tr(state.error || 'The question failed.'))
        : tr('Answered in {0} s', Number(state.result?.total_seconds ?? state.elapsed ?? 0).toFixed(1));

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
        `<div class="step-head"><b>${safe(tr(step.name))}</b>${time}</div>` +
        `<p class="step-by">${safe(tr(by))}</p>` +
        `<div class="step-body">${body(step, { ...state, question: turn.question })}` +
        (canInspect ? `<details class="tech" data-key="${safe(key)}"${open.has(key) ? ' open' : ''}><summary>${tr('Technical details')}</summary><div class="tech-body"><p class="note">${tr('Loading…')}</p></div></details>` : '') +
        '</div></li>';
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
    $('inspector-title').textContent = tr('The pipeline');
    $('inspector-status').textContent = tr('Every question goes through these steps. Ask one to watch them run.');
    $('inspector-status').classList.remove('running');
    renderMiniFlow();
    $('timeline').dataset.html = '';
    $('timeline').innerHTML = STEPS.map((step) =>
      `<li class="step pending ${step.kind || ''}" data-step="${step.id}"><span class="dot"><svg><use href="#i-${step.icon}"/></svg></span>` +
      `<div class="step-head"><b>${safe(tr(step.name))}</b></div>` +
      `<p class="step-by">${safe(tr(step.by))}</p>` +
      `<div class="step-body"><p class="note">${safe(tr(PURPOSE[step.id]))}</p></div></li>`).join('');
  }
  const PURPOSE = {
    understand: 'Decides whether the question needs a programme search, and turns it into search words and requirements.',
    search: 'Finds candidates in the 3Cat, ARD and ZDF catalogues, or in the TV guide for live questions.',
    filter: 'Keeps only programmes that meet every requirement, such as language, length or broadcaster.',
    sort: 'Combines the keyword and meaning rankings into one list, then merges the broadcasters.',
    write: 'Writes the answer from the found programmes only, citing each one.',
    check: 'Verifies that every programme the answer cites was really found.',
  };
  overview();

  window.addEventListener('echo-language-change', () => { if (shown) render(shown); else overview(); });
  window.inspector = { render, reset: overview, shown: () => shown };
  window.executionUI = { request, safe, sheet, detail, seconds, score, renderStage, wanted, requirements };
})();
