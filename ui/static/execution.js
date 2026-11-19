(() => {
  const names = ['Plan', 'Search', 'Rank', 'Generate', 'Analyze'];
  // what each stage is called on the page; the data keeps the names above
  const LABELS = { Plan: 'Understand', Search: 'Search', Rank: 'Sort', Generate: 'Write', Analyze: 'Check' };
  const label = (name) => LABELS[name] || name;
  // the same words as the "How I found this" box (retrieval/explain.py wanted())
  const LANGUAGE = { de: 'German', ca: 'Catalan', en: 'English', da: 'Danish', es: 'Spanish', fr: 'French' };
  const BROADCASTER = { ard: 'ARD', '3cat': '3Cat' };
  const WHEN = { now: 'on air now', next: 'on next', today: 'on today', tonight: 'on tonight', tomorrow: 'on tomorrow' };
  const wanted = (key, v) => {
    const text = value(v);
    if (key === 'source') return BROADCASTER[text.toLowerCase()] || text;
    if (key === 'max_duration_minutes') return `at most ${text} min`;
    if (key === 'audio_language') return `${LANGUAGE[text.toLowerCase()] || text} audio`;
    if (key === 'subtitle_language') return `${LANGUAGE[text.toLowerCase()] || text} subtitles`;
    if (key === 'releaseDate') return `from ${text} on`;
    if (key === 'live') return WHEN[text.toLowerCase()] || `on air at ${text}`;
    if (key === 'channel') return `on ${text}`;
    return `${key.replace(/_/g, ' ')} ${text}`;
  };
  const requirements = (filters) => Object.entries(filters || {})
    .filter(([key]) => !['query', 'keywords', 'description', 'title', 'genres'].includes(key))
    .map(([key, v]) => wanted(key, v));
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

  // One sentence per stage about what happened, from the recorded execution
  function plainSummary(execution, name) {
    const stage = execution.stages.find((entry) => entry.name === name);
    if (!stage || stage.status === 'pending') return 'Not started yet.';
    if (stage.status === 'running') return 'Working on it…';
    const stepData = (label) => stage.steps.find((step) => step.label === label)?.data || {};
    const route = (execution.stages.find((entry) => entry.name === 'Plan')?.steps || [])
      .find((step) => step.label === 'Route query')?.data?.route;
    const tool = route?.tool || route;
    if (name === 'Plan') {
      if (tool === 'llm_answer') return 'Decided that no programme search was needed, and answered directly.';
      const query = execution.plan?.query || route?.query;
      const asked = requirements(execution.plan?.filters || route?.filters);
      return (query ? `Understood your question as a search for “${query}”` : 'Understood your question as a search by requirements only') +
        (asked.length ? ` with these requirements: ${asked.join(', ')}.` : '.');
    }
    if (name === 'Search') {
      const counts = Object.values(stepData('BM25 database search').results_per_source || {});
      const found = counts.reduce((a, b) => a + b, 0);
      const where = execution.plan?.providers?.join(' and ') || 'the catalogues';
      const how = execution.plan?.methods?.length ? ` with ${execution.plan.methods.join(' and ')}` : '';
      return `Searched ${where}${how}` + (counts.length ? ` and kept ${plural(found, 'candidate')}.` : '.');
    }
    if (name === 'Rank') {
      const kept = execution.selected?.length || 0;
      return kept ? `Combined the searches into one list and passed the ${plural(kept, 'best programme')} to the answer.`
        : 'No programme was left to put in order.';
    }
    if (name === 'Generate') {
      const kept = execution.selected?.length || 0;
      return tool === 'llm_answer' ? 'Wrote the answer without programme data.'
        : `Wrote the answer using only the ${plural(kept, 'programme')} it was given.`;
    }
    if (name === 'Analyze') {
      const cited = execution.cited?.length || 0;
      const invalid = stage.steps.flatMap((step) => step.data?.invalid || []).length;
      if (tool === 'llm_answer') return 'Nothing to check: the answer cites no programmes.';
      return invalid ? `${plural(invalid, 'cited programme')} were not in the search results.`
        : `Checked the ${plural(cited, 'programme')} the answer cites: all of them were in the search results.`;
    }
    return '';
  }
  const safe = (s) => String(s ?? '').replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const value = (v) => Array.isArray(v) ? v.map(value).join(', ') || '—' :
    v && typeof v === 'object' ? Object.entries(v).map(([k, item]) => `${k} ${value(item)}`).join(' · ') || '—' :
      v == null || v === '' ? '—' : String(v);
  const seconds = (n) => n == null ? '—' : `${Number(n).toFixed(2)} s`;
  const score = (n) => n == null ? '—' : Number(n).toFixed(3);
  const sheet = (fields) => '<dl class="execution-facts">' + Object.entries(fields)
    .map(([label, v]) => `<dt>${safe(label)}</dt><dd>${safe(value(v))}</dd>`).join('') + '</dl>';
  const detail = (key, title, content) =>
    `<details class="execution-detail" data-detail="${safe(key)}"><summary>${title}</summary>${content}</details>`;

  async function request(id) {
    const response = await fetch('/api/executions' + (id ? '/' + encodeURIComponent(id) : ''));
    if (!response.ok) throw new Error('Execution data is unavailable.');
    return response.json();
  }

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
      (cosine != null ? ` <small>cosine ${score(cosine)}</small>` : '') +
      (cited ? ' <small>cited</small>' : '');
    return detail(uid, label,
      (description ? `<p>${safe(description)}</p>` : '') + sheet({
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
      const counts = { 'Candidates before filters': event.candidates,
        'Matches after filters': event.matched, 'Returned in this ranking': event.returned };
      const facts = sheet({ Query: event.query || 'Filters only', Parameters: event.filters,
        Model: event.model, 'Score scale': event.similarity ? 'Cosine, −1 to 1' : 'Method-specific ranking score',
        'Result limit': event.limit, 'Started at': seconds(event.start), 'Window starts': event.window_start, 'Window ends': event.window_end,
        'RRF weights': event.weights, 'RRF k': event.k, ...counts, Error: event.error });
      const list = results.length ? detail('results', `Results · ${results.length}`, '') :
        `<p class="note">${event.status === 'running' ? 'Waiting for results…' : 'No results recorded.'}</p>`;
      return detail(event.start + '-' + event.name, `${safe(event.provider)} · ${safe(event.name)}` +
        ` <small>${safe(event.status)} · ${seconds(event.seconds)}</small>`, facts + list);
    }).join('');
  }

  function renderOperations(root, events, execution) {
    root.innerHTML = searchDetails(events, execution);
    [...root.children].forEach((element, index) => {
      const list = element.querySelector('[data-detail="results"]');
      if (!list) return;
      list.addEventListener('toggle', () => {
        if (list.open && list.children.length === 1) {
          list.insertAdjacentHTML('beforeend', events[index].results.map((hit) =>
            pickedResult(hit, execution, events[index])).join(''));
        }
      });
    });
  }

  function callsTable(calls) {
    if (!calls.length) return '';
    return detail('calls', `Calls · ${calls.length}`, calls.map((call) => sheet({
      Operation: call.name, Model: call.model, Status: call.status, Duration: seconds(call.seconds),
      'Input tokens': call.input_tokens, 'Output tokens': call.output_tokens,
      'Started at': seconds(call.start), 'Embedding batch size': call.batch_size, Error: call.error,
    })).join(''));
  }

  function renderStage(root, execution, name) {
    const stage = execution.stages.find((entry) => entry.name === name);
    const stepNumbers = new Set(stage?.steps.map((step) => step.number));
    const calls = execution.operations.filter((event) => stepNumbers.has(event.step) && ['call', 'tool'].includes(event.kind));
    const events = execution.operations.filter((event) => stepNumbers.has(event.step) && ['search', 'rank'].includes(event.kind));
    const route = stage?.steps.find((step) => step.label === 'Route query')?.data;
    const decisions = route ? sheet({
      Route: route.route?.tool || route.route, 'Interpreted query': route.route?.query,
      Filters: route.route?.filters, 'Ranking mode': route.route?.mode,
      'Router output parsed': route.parsed, 'Routing override applied': route.overridden,
      'Recorded routing output': route.router_raw,
    }) : '';
    const plan = name === 'Plan' && execution.plan ? sheet({
      'Planned query': execution.plan.query, 'Planned methods': execution.plan.methods,
      Providers: execution.plan.providers, Filters: execution.plan.filters,
      'Limit per provider': execution.plan.limit_per_provider,
      'Executed searches': execution.metrics.search_types,
    }) : '';
    const outcome = (name === 'Search' || name === 'Rank') && execution.selected.length
      ? detail('selected', 'Programmes passed to the answer', '<ol>' + execution.selected.map((hit) =>
        `<li>${safe(hit.title)}${execution.cited.includes(hit.uid) ? ' <small>· cited in the answer</small>' : ''} <small>· combined score ${score(hit.rrf)}</small></li>`).join('') + '</ol>') : '';
    const analyzing = name === 'Analyze' && execution.semantic_scores.length ? sheet({
      Model: execution.semantic_model, Scale: 'Cosine, −1 to 1',
      'Query → answer': score(execution.metrics.similarity.query_answer[0]),
      ...Object.fromEntries(execution.semantic_scores.map((hit) => [hit.title, score(hit.score)])),
    }) : '';
    const stepRows = stage?.steps.map((step) => {
      const { results_per_source, entries_count, context_length, invalid, result, resolved_query } = step.data;
      const fields = { Results: results_per_source, Selected: entries_count, 'Context characters': context_length,
        'Invalid citations': invalid?.length ? invalid : undefined, Outcome: result, 'Resolved follow-up': resolved_query,
        'Remaining after the decision step': step.data.after_filter };
      const facts = Object.fromEntries(Object.entries(fields).filter(([, item]) => item != null));
      return `<div class="execution-step"><span>${safe(step.label)}</span><small>${step.seconds == null ? 'Running' : seconds(step.seconds)}</small></div>` +
        (Object.keys(facts).length ? sheet(facts) : '');
    }).join('') || '';
    // Preserve expansion and focus while completed stages receive live annotations.
    const path = (element) => {
      const keys = [];
      while (element && root.contains(element)) {
        if (element.dataset.detail) keys.unshift(element.dataset.detail);
        element = element.parentElement;
      }
      return keys.join('/');
    };
    const open = new Set([...root.querySelectorAll('details[open]')].map(path));
    const focused = path(document.activeElement);
    const usage = execution.metrics.token_stages?.[name];
    const technical = (usage ? sheet({ 'Stage input tokens': usage.input_tokens, 'Stage output tokens': usage.output_tokens }) : '') +
      plan + decisions + (events.length ? '<div class="execution-operations"></div>' : '') +
      analyzing + callsTable(calls) +
      (stepRows ? detail('steps', 'Recorded steps', stepRows) : '<p class="note">No activity recorded for this stage yet.</p>') +
      (execution.recording ? '<p class="note">This replay contains only the metrics captured in its recording.</p>' : '');
    root.innerHTML = (execution.error && stage?.status === 'failed' ? `<p role="alert">${safe(execution.error)}</p>` : '') +
      `<p class="stage-plain">${safe(plainSummary(execution, name))}</p>` + outcome +
      detail('technical', 'Technical details', technical);
    const operations = root.querySelector('.execution-operations');
    if (operations) renderOperations(operations, events, execution);
    function restore(parent) {
      [...parent.children].forEach((element) => {
        if (element.matches('details') && open.has(path(element))) {
          element.open = true;
          if (element.dataset.detail === 'results') element.dispatchEvent(new Event('toggle'));
        }
        restore(element);
      });
    }
    restore(root);
    if (focused) [...root.querySelectorAll('details')].find((element) => path(element) === focused)
      ?.querySelector('summary')?.focus({ preventScroll: true });
  }

  let flowId = 0;
  function inline() {
    const root = document.createElement('section');
    root.className = 'inline-execution';
    root.setAttribute('aria-label', 'Execution flow');
    const panelId = 'execution-stage-' + ++flowId;
    root.innerHTML = `<div class="execution-strip" role="group" aria-label="Execution stages">${names.map((name) =>
      `<button type="button" aria-expanded="false" aria-controls="${panelId}" data-stage="${name}">` +
      `<span class="execution-dot" aria-hidden="true"></span>${label(name)}<small></small></button>`).join('')}</div>` +
      `<div id="${panelId}" class="execution-stage-panel" hidden></div>`;
    const panel = root.lastElementChild;
    let id, selected, pending, queued, latest, signature, terminal;
    const refresh = async () => {
      if (!id || !selected) return;
      if (pending) {
        queued = true;
        return;
      }
      const currentStage = selected;
      pending = true;
      try {
        if (!terminal || !latest || latest.status === 'running') latest = await request(id);
        const fingerprint = JSON.stringify([currentStage, latest.stages, latest.operations, latest.cited, latest.error]);
        if (selected === currentStage && fingerprint !== signature) {
          renderStage(panel, latest, selected);
          signature = fingerprint;
        }
      } catch (error) {
        if (selected === currentStage) panel.textContent = error.message;
      } finally {
        pending = false;
        const again = queued || selected !== currentStage;
        queued = false;
        if (selected && again) refresh();
      }
    };
    root.querySelectorAll('button').forEach((button) => button.addEventListener('click', () => {
      selected = selected === button.dataset.stage ? null : button.dataset.stage;
      root.querySelectorAll('button').forEach((item) =>
        item.setAttribute('aria-expanded', String(item.dataset.stage === selected)));
      panel.hidden = !selected;
      if (selected) {
        if (latest) renderStage(panel, latest, selected);
        else panel.textContent = 'Loading stage details…';
        signature = null;
        refresh();
      }
    }));
    return {
      root,
      identify(identifier) { id = identifier; refresh(); },
      update(state) {
        terminal = state.status !== 'running';
        const stages = state.stages || names.map((name, index) => ({
          name, seconds: null, status: index === 0 ? (terminal ? 'failed' : 'running') : 'pending',
        }));
        for (const stage of stages) {
          const button = root.querySelector(`[data-stage="${stage.name}"]`);
          button.dataset.status = stage.status;
          button.title = `${label(stage.name)} · ${stage.status}${stage.seconds == null ? '' : ' · ' + seconds(stage.seconds)}`;
          button.setAttribute('aria-label', button.title);
          button.querySelector('small').textContent = stage.seconds == null ? '' : seconds(stage.seconds);
        }
        if (id) refresh();
      },
    };
  }

  window.executionUI = { inline, request, safe, sheet, detail, seconds, score, renderStage };
})();
