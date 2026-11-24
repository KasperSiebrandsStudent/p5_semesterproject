// The chat: questions, answers with their programmes, and the link to the inspector.
//
// A question starts a job (POST /api/questions); the page asks for its state
// every 400 ms (GET /api/jobs/<id>) until it is complete. Each question and its
// answer is a "turn"; the inspector (execution.js) shows how the inspected
// turn was made, and follows it live while it runs.

const $ = (id) => document.getElementById(id);
const log = $('log'), form = $('composer'), input = $('question'), send = $('send');
const country = $('viewer-country');
const tr = (...args) => window.uiText.t(...args);
let countryNames;
const countryOptions = [];
function localizeCountries() {
  const selected = country.value;
  countryNames = new Intl.DisplayNames([window.uiText.locale()], { type: 'region' });
  countryOptions.length = 0;
  for (let a = 65; a <= 90; a++) for (let b = 65; b <= 90; b++) {
    const code = String.fromCharCode(a, b), name = countryNames.of(code);
    if (name && name !== code) countryOptions.push([code, name]);
  }
  countryOptions.sort((a, b) => a[1].localeCompare(b[1], window.uiText.locale()));
  country.options.length = 1;
  for (const [code, name] of countryOptions) country.add(new Option(name, code));
  country.value = selected;
}
localizeCountries();
try { country.value = localStorage.getItem('echo-viewer-country') || ''; } catch (_) {}
const countryNote = $('country-note');
function countryStatus(text) {
  countryNote.dataset.i18n = text;
  countryNote.textContent = tr(text);
}
let countryChosen = Boolean(country.value);
country.addEventListener('change', () => {
  countryChosen = Boolean(country.value);
  countryStatus(country.value ? 'Country selected manually. Change it when you travel.' : 'Select the country where you are watching.');
  try { localStorage.setItem('echo-viewer-country', country.value); } catch (_) {}
});
async function detectCountry() {
  if (countryChosen) countryStatus('Country selected manually. Change it when you travel.');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetch('https://ipwho.is/?fields=success,country_code,message', { signal: controller.signal, credentials: 'omit', referrerPolicy: 'no-referrer' });
    const location = await response.json();
    if (response.status === 429) throw new Error('IP lookup rate limit reached. Please select your country.');
    if (!response.ok || location.success === false || !countryOptions.some(([code]) => code === location.country_code)) throw new Error('Country unavailable');
    window.replyLanguage.setCountry(location.country_code);
    if (!countryChosen) {
      country.value = location.country_code;
      countryStatus('Detected from your IP by ipwho.is. You can change it.');
    }
  } catch (error) {
    window.replyLanguage.setCountry(null);
    if (!countryChosen) countryStatus(error.message.startsWith('IP lookup rate limit')
      ? error.message : 'Could not detect your country. Please select it.');
  } finally { clearTimeout(timer); }
}
const countryDetection = detectCountry();

const LANGUAGES = { de: 'German', ca: 'Catalan', en: 'English', da: 'Danish', es: 'Spanish', fr: 'French' };
const languageName = (code) => {
  try { return new Intl.DisplayNames([window.uiText.locale()], { type: 'language' }).of(code); }
  catch (_) { return LANGUAGES[code] || code; }
};
const requirementText = (item) => window.uiText.requirement(item);
const BROADCASTERS = { zdf: 'ZDF', ard: 'ARD', '3cat': '3Cat', psm1: 'Movies 1', psm2: 'Movies 2' };
const broadcaster = (name) => BROADCASTERS[String(name).toLowerCase()] || name;
const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const number = (n) => Number(n).toLocaleString(window.uiText.locale());
const listWords = (items) => items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + tr(' and ') + items.at(-1);

// Missing-title labels follow the menu language; actual programme names stay intact.
const cardTitle = (p) => p.title_is_placeholder
  ? p.title_season_number != null && p.title_episode_number != null
    ? tr('Programme title unavailable — season {0}, episode {1}', p.title_season_number, p.title_episode_number)
    : tr('Programme title unavailable')
  : p.title;

// An ISO time as the viewer's local time: "Wed 19 Nov, 20:15", or only "21:00"
function when(iso, timeOnly = false) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  const time = date.toLocaleTimeString(window.uiText.locale(), { hour: '2-digit', minute: '2-digit' });
  return timeOnly ? time : date.toLocaleDateString(window.uiText.locale(), { weekday: 'short', day: 'numeric', month: 'short' }) + ', ' + time;
}

// ---------------------------------------------------------------------------
// Answers
// ---------------------------------------------------------------------------

// the answer text: **bold**, lists, and [uid] citations as small numbers
function answerText(result) {
  const programmes = result.programmes || [];
  const cite = (uid) => {
    const i = programmes.findIndex((p) => p.uid === uid);
    return i < 0 ? '' : `<sup>${i + 1}</sup>`;
  };
  const text = esc(result.answer || tr("No answer was written."))
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/\[([^\]\s]+)\]/g, (_, uid) => cite(uid));
  return text.split(/\n{2,}/).map((block) => {
    const lines = block.split('\n').map((line) => line.trim()).filter(Boolean);
    if (lines.length && lines.every((line) => /^\d+[.)] /.test(line))) {
      return `<ol start="${Number.parseInt(lines[0], 10)}">` + lines.map((line) => `<li>${line.replace(/^\d+[.)] /, '')}</li>`).join('') + '</ol>';
    }
    if (lines.length > 1 && lines.every((line) => /^[-*] /.test(line))) {
      return '<ul>' + lines.map((line) => `<li>${line.slice(2)}</li>`).join('') + '</ul>';
    }
    return `<p>${lines.map((line) => line.replace(/^[-*] /, '')).join('<br>')}</p>`;
  }).join('');
}

// on each card: which requirements the programme meets, with its own value
function cardChecks(p) {
  const checks = p.checks || [];
  if (!checks.length) return '';
  return '<div class="checks">' + checks.map((check) =>
    `<span class="check ${check.ok ? 'ok' : check.actual == null ? '' : 'no'}" title="${check.ok ? tr("Meets applied filter") : check.actual == null ? tr("Metadata unknown") : tr("Does not meet applied filter")}: ${esc(requirementText(check))}">` +
    `${check.ok ? '✓' : check.actual == null ? '?' : '✗'} ${esc(requirementText(check))}${!check.ok && check.actual ? ` <em>(${esc(check.actual)})</em>` : ''}</span>`).join('') + '</div>';
}

// on each card: why it is in the list, split into exact word matches and matches on meaning
function cardWhy(p) {
  const why = p.why || {};
  const parts = [];
  if (why.title_match) parts.push(tr("its title is in your question"));
  if (why.guide) parts.push(tr("it is in the TV guide for the time you asked"));
  const words = (why.words || []).map((m) => tr('{0} in the {1}', m.words.map((w) => `<q>${esc(w)}</q>`).join(', '), esc(tr(m.label))));
  if (words.length) parts.push(`<b>${tr('exact match')}</b>: ${listWords(words)}`);
  else if (why.bm25) parts.push(tr('it matched your words (<b>#{0}</b> in keyword search)', why.bm25));
  if (why.dense) {
    const rank = tr('#{0} in meaning search', why.dense);
    parts.push(words.length || why.bm25 ? tr('it is also close in meaning ({0})', rank)
      : `<b>${tr('match on meaning')}</b>: ${tr('none of your words, but it is about something similar ({0})', rank)}`);
  }
  if (why.requirements_only && !why.guide) parts.push(tr("it meets the applied filters (with no search words, the list is in catalogue order)"));
  const sim = p.similarity != null ? ` <span class="sim" title="${tr('BGE-M3 cosine of the sentence that cites it and the programme')}">${tr('answer ↔ programme')} ${Number(p.similarity).toFixed(2)}</span>` : '';
  return parts.length || sim ? `<span class="why">${parts.length ? tr('Why here: {0}.', listWords(parts)) : ''}${sim}</span>` : '';
}

// above the answer: what the pipeline did, line by line, from the data of each step (ui/pipeline.py thoughts)
const THOUGHT_ICONS = { understood: '?', searched: '⌕', filtered: '⧩', weighed: '⚖', answer: '✎', checked: '✓' };
function thoughtsHtml(state) {
  const lines = state.thoughts || [];
  if (!lines.length) return '';
  const running = state.status === 'running';
  const items = lines.map((line, i) =>
    `<li class="thought${running && i === lines.length - 1 ? ' active' : ''}"><span class="ti" aria-hidden="true">${THOUGHT_ICONS[line.kind] || '•'}</span>` +
    `<span>${esc(line.text)}${(line.chips || []).map((c) => ` <span class="req">${esc(c)}</span>`).join('')}</span></li>`).join('');
  const summary = running ? tr("Working on it…") : tr("Show how I found this");
  return `<details class="thoughts"${running ? ' open' : ''}><summary>${summary}</summary><ol>${items}</ol></details>`;
}

function card(p, i) {
  const audio = (p.audio_languages || []).map(languageName).join(', ');
  const subtitles = (p.subtitle_languages || []).map(languageName).join(', ');
  const viewerCountry = p.viewer_country ? countryNames.of(p.viewer_country) : null;
  const geo = viewerCountry && (p.publication_region === 'world' || p.publication_region === p.viewer_country)
    ? tr('No geo-block indicated for {0}', viewerCountry) : null;
  const facts = [p.channel, p.year, p.duration && Math.round(p.duration / 60) + ' min',
    p.season_number != null && tr('Season {0}', p.season_number), p.episode_number != null && tr('Episode {0}', p.episode_number),
    audio && tr('{0} audio', audio), subtitles ? tr('{0} subtitles', subtitles) : (p.subtitles_available && tr('Subtitles available (language unknown)')), p.age_rating && tr('Age {0}', p.age_rating),
    p.start_time && tr('On air {0}', when(p.start_time) + (p.end_time ? '–' + when(p.end_time, true) : '')),
    p.available_from && tr('Available from {0}', when(p.available_from)),
    p.available_until && tr('Available until {0}', when(p.available_until)),
    p.availability_status === 'unknown' && tr("Availability unverified"),
    p.weaker_match && tr("Weaker match"),
    geo].filter(Boolean);
  const url = p.url || p.live_url || '';
  const link = /^https?:\/\//.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener">${p.url ? tr("Watch") : tr("Live channel")} ↗</a>` : '';
  return `<article class="card"><span class="n">${i + 1}</span><span class="t">${esc(cardTitle(p))}</span>` +
    `<span class="meta"><span class="badge">${esc(broadcaster(p.source))}</span>${esc(facts.join(' · '))}${link}</span>` +
    cardChecks(p) + (p.description ? `<span class="about">${esc(p.description)}</span>` : '') + cardWhy(p) + '</article>';
}

// the line under an answer: what was searched, the outcome, and the inspector button
function foundLine(result) {
  const ex = result.explanation;
  if (!ex) return '';
  let what, verdict = '';
  if (ex.tool === 'llm_answer') {
    what = tr("Answered directly, without a programme search.");
  } else {
    const where = ex.source ? broadcaster(ex.source) : listWords((ex.searched || []).map(broadcaster)) || tr("the catalogues");
    what = ex.title_lookup ? tr('Looked up <q>{0}</q> in {1}.', esc(ex.text), esc(where))
      : ex.live ? tr('Searched the TV guide of {0}{1}.', esc(where), ex.text ? tr(' for <q>{0}</q>', esc(ex.text)) : '')
        : ex.text ? tr('Searched {0} for <q>{1}</q>.', esc(where), esc(ex.text)) : tr('Searched {0} using the applied filters.', esc(where));
    const unmet = (result.programmes || []).some((p) => (p.checks || []).some((check) => !check.ok));
    if (!ex.found) verdict = `<span class="verdict warn">${tr('No results for this search')}</span>`;
    else if (unmet) verdict = `<span class="verdict warn">${tr('Some applied filters are unmet or unverified')}</span>`;
    else if (ex.constraints?.length) verdict = `<span class="verdict">${tr('Applied filters shown below')}</span>`;
  }
  const asks = (ex.constraints || []).map((c) => `<span class="req">${esc(requirementText(c))}</span>`).join('');
  return `<div class="found"><span>${what}</span>${asks ? `<span class="reqs">${asks}</span>` : ''}${verdict}</div>` +
    metricStrip(result.metrics) +
    `<div class="answer-actions"><button type="button" class="inspect">${tr('How was this made? →')}</button></div>`;
}

// The numbers of one answer (ui/pipeline.py run_metrics), each with what it means on hover
function metricStrip(m) {
  if (!m) return '';
  const pct = (v) => `${Math.round(100 * v)}%`;
  const items = [
    m.seconds != null && [tr("Time"), `${Number(m.seconds).toFixed(1)} s`, tr("Response time"), tr("Time from submitting the question to the checked answer.")],
    (m.total_tokens != null || m.input_tokens != null || m.output_tokens != null) && [tr("Tokens"), number(m.total_tokens ?? ((m.input_tokens || 0) + (m.output_tokens || 0))),
      tr("Tokens used"), tr('Input: {0}; cached input: {1} (included in input); output/reasoning: {2}.', m.input_tokens == null ? tr('Unavailable') : number(m.input_tokens), m.cached_input_tokens == null ? tr('Unavailable') : number(m.cached_input_tokens), m.output_tokens == null ? tr('Unavailable') : number(m.output_tokens))],
    m.calls != null && [tr("Model calls"), number(m.calls), tr("Model calls"), tr('Number of requests sent to language models. The same model can be called more than once; for example, a follow-up may need an extra call to understand the conversation. Models used: {0}.', m.models?.length ? m.models.join(', ') : tr('unavailable'))],
    m.question_answer != null && [tr("Question ↔ answer"), Number(m.question_answer).toFixed(2),
      tr("Question–answer semantic similarity"), tr("How closely the question and answer relate in meaning, measured with BGE-M3 cosine similarity (−1 to 1). A higher score does not guarantee correctness.")],
    m.answer_programmes != null && [tr("Answer ↔ programmes"), Number(m.answer_programmes).toFixed(2),
      tr("Answer–programme semantic similarity"), tr("Average BGE-M3 cosine similarity between each cited sentence and its programme (−1 to 1). A higher score does not guarantee factual accuracy.")],
    m.citations?.valid != null && [tr("Valid citations"), pct(m.citations.valid), tr("Valid citation rate"), tr("Share of citations that point to a programme provided to the answer model.")],
    !m.filter_audit && m.requirements?.share != null && [tr('Applied filters (legacy)'), pct(m.requirements.share),
      tr('Applied filters'), tr('Legacy binary check of {0} context programmes against router filters, not independent user requirements.', m.requirements.checked)],
  ].filter(Boolean);
  return '<dl class="metric-strip">' + items.map(([label, value, name, about]) =>
    `<div tabindex="0" aria-label="${esc(name)}: ${esc(value)}. ${esc(about)}"><dt>${esc(label)}</dt><dd>${esc(value)}</dd>` +
    `<span class="metric-tooltip" aria-hidden="true"><strong>${esc(name)}</strong><span>${esc(about)}</span></span></div>`).join('') + '</dl>' + filterAuditHtml(m.cited_filter_audit || m.filter_audit);
}

function filterAuditHtml(audit) {
  if (!audit) return '';
  const labels = { evaluated: tr('Evaluated'), empty_results: tr('No programmes to check'),
    not_evaluated: tr('Not evaluated — no independent expected requirements'),
    not_applicable: tr('Not applicable — no filter requirements'), invalid_filters: tr('Invalid filter arguments') };
  const summary = (name, data) => {
    if (!data) return '';
    const share = data.verified_share == null ? '' : ` · ${tr('{0}% verified', (100 * data.verified_share).toLocaleString(window.uiText.locale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 }))}`;
    const counts = data.counts ? `<p>${tr('{0} match · {1} mismatch · {2} unknown', number(data.counts.match), number(data.counts.violation), number(data.counts.unknown))}</p>` : '';
    const unsupported = data.unsupported_fields?.length ? `<p>${tr('Not checked by this audit: {0}', esc(data.unsupported_fields.join(', ')))}</p>` : '';
    return `<div><strong>${name}${share}</strong><p>${esc(labels[data.status] || data.status)}</p>${counts}${unsupported}</div>`;
  };
  const changes = audit.filter_changes;
  const fieldNames = { source: tr('Broadcaster'), audio_language: tr('Audio language'), subtitle_language: tr('Subtitle language'), max_duration_minutes: tr('Maximum duration') };
  const changed = changes && ['missing', 'changed', 'extra'].map((key) => Object.keys(changes[key] || {}).length
    ? `<p>${tr('{0} filters: {1}', esc(tr(key)), esc(Object.keys(changes[key]).map((field) => fieldNames[field] || field).join(', ')))}</p>` : '').join('');
  const scope = { llm_context: tr('Programmes supplied to the answer model'), cited_programmes: tr('Programmes cited in this answer'), cited_programmes_replay: tr('Cited programmes in this recorded replay') };
  return `<section class="filter-audit"><h4>${tr('Filter checks')}</h4><p>${esc(scope[audit.scope] || audit.scope)}. ${tr('Evidence refers to recorded metadata.')}</p>` +
    summary(tr('Applied filters'), audit.applied) + summary(tr('User requirements'), audit.expected) +
    (changed || '') + `<p>${tr('Unknown metadata does not prove that a feature is absent. These checks do not verify the answer’s factual claims.')}</p></section>`;
}

window.filterAuditHtml = filterAuditHtml;
window.echoUi = { setSidebarCollapsed: (c) => setSidebarCollapsed(c), setInspectorCollapsed: (c) => setInspectorCollapsed(c) };

function replyHtml(state) {
  if (state.status === 'error') return `<p class="error">${esc(tr(state.error || "The question failed."))}</p>`;
  if (state.local) return `<div class="explainer">${state.follow_kind && EXPLAINERS[state.follow_kind] ? EXPLAINERS[state.follow_kind](state.follow_result) : state.html}</div>`;
  const result = state.result;
  const thoughts = thoughtsHtml(state);
  if (!result?.answer) {
    const label = state.steps?.at(-1)?.label || tr("Reading your question");
    return thoughts + `<div class="thinking">${esc(label)}…</div>`;
  }
  const cards = (result.programmes || []).map(card).join('');
  return (result.availability_unfiltered_demo ? `<p class="replay">${tr('Recorded demo: this answer keeps its original language. The language menu does not translate recordings. Programme times are historical.')} ${tr('Demo recording: results were not filtered for your country.')}</p>` : '') + thoughts + answerText(result) + (cards ? `<div class="cards">${cards}</div>` : '') +
    (state.status === 'complete' ? foundLine(result) + followUpsHtml(state) : '');
}

// After an answer: questions about how it was found, answered from the pipeline's own data
const FOLLOW_UPS = [
  ['search', "How did you search?"],
  ['filters', "What did your filters remove?"],
  ['order', "Why are they in this order?"],
];

function followUpsHtml(state) {
  if (state.status !== 'complete' || state.local || state.result?.explanation?.tool !== 'search_db') return '';
  return `<div class="followups"><span>${tr('Want to know more?')}</span>` +
    FOLLOW_UPS.map(([kind, label]) => `<button type="button" data-follow="${kind}">${esc(tr(label))}</button>`).join('') + '</div>';
}

const rankWords = (row) => listWords([row.bm25 && tr('#{0} for your exact words', row.bm25),
  row.dense && tr('#{0} for meaning', row.dense)].filter(Boolean)) || tr('found by your filters only');

function explainSearch(result) {
  const ex = result.explanation || {}, search = result.story?.search || {};
  const where = esc(listWords((search.sources?.length ? search.sources : ex.searched || []).map(broadcaster)) || tr('the catalogues'));
  const methods = search.methods || [], programmes = result.programmes || [], rows = result.story?.sort?.rows || [];
  const paragraph = (text) => `<p>${text}</p>`;
  if (search.title) return paragraph(tr('You asked about one programme, so I looked up the title <q>{0}</q> in {1}.', esc(search.title), where));
  if (!ex.text) return paragraph(tr('You gave no topic, so I did not search for words. I went through {0} and kept every programme that fits your wishes.', where));
  const text = `<q>${esc(ex.text)}</q>`;
  const parts = [paragraph(tr('I looked for {0} in {1}. I did it as <b>two separate searches</b>, because each one finds things the other misses:', text, where))];
  const exact = programmes.filter((p) => p.why?.words?.length), meaningOnly = programmes.filter((p) => p.why?.dense && !p.why?.bm25);
  const example = exact[0]?.why.words[0];
  parts.push('<div class="two-searches"><div><b>' + tr('Search 1: your exact words') + '</b>' +
    paragraph(tr('Looks for programmes that contain the words {0} in the title, description, genre or cast. A word in the title counts the most.', text)) +
    (example ? paragraph(tr('Example: <b>{0}</b> has <q>{1}</q> in its {2}.', esc(exact[0].title), esc(example.words.join(', ')), esc(tr(example.label)))) : '') + '</div>' +
    (methods.includes('Dense retrieval') ? '<div><b>' + tr('Search 2: what you mean') + '</b>' +
      paragraph(tr('Looks for programmes <i>about</i> the same thing, even when they use other words or another language. Asking for <q>crime</q> can find a German <q>Krimi</q> or a <q>detective</q> story.')) +
      (meaningOnly[0] ? paragraph(tr('Example: <b>{0}</b> does not contain your words, but it is about the same thing.', esc(meaningOnly[0].title))) : '') + '</div>' : '') + '</div>');
  if (methods.includes('Dense retrieval')) {
    parts.push(paragraph(tr('<b>Then I combined the two lists.</b> A programme that is high in both lists comes first.')));
    if (rows.some((r) => r.bm25 || r.dense)) {
      const count = (test) => rows.filter(test).length;
      const split = [[count((r) => r.bm25 && r.dense), 'by both searches'], [count((r) => r.bm25 && !r.dense), 'only by your exact words'],
        [count((r) => r.dense && !r.bm25), 'only by what you mean']].filter(([n]) => n);
      parts.push(paragraph(tr('Of the {0} programmes I kept: {1}.', rows.length, listWords(split.map(([n, how]) => `${n} ${tr(how)}`)))));
    }
  }
  if (search.live || methods.includes('Programme guide')) parts.push(paragraph(tr('I also checked the TV guide for what is on at the time you asked about.')));
  return parts.join('');
}

function explainFilters(result) {
  const ex = result.explanation || {}, funnel = ex.funnel, view = result.story?.filter;
  const wishes = (ex.constraints || []).map(requirementText);
  if (!wishes.length) return '<p>' + tr('Your question had no wishes like language, length, age rating or broadcaster, so I did not remove anything. You can add one, for example <q>only German audio</q> or <q>shorter than 30 minutes</q>.') + '</p>';
  const parts = ['<p>' + tr('You asked for: {0}', wishes.map((w) => `<span class="req">${esc(w)}</span>`).join(' ')) + '</p>'];
  if (funnel?.steps?.length) {
    let before = funnel.total;
    const steps = funnel.steps.filter((step) => step.field !== 'source').map((step) => {
      const line = `<li>${esc(requirementText(step))}: ${tr('{0} → <b>{1}</b> programmes', before, step.remaining)}</li>`;
      before = step.remaining;
      return line;
    });
    parts.push('<p>' + tr('Out of {0} programmes, this is how many were left after each wish:', funnel.total) + `</p><ul>${steps.join('')}</ul>`);
    const relax = (funnel.relax || []).filter((r) => r.would_match).sort((a, b) => b.would_match - a.would_match)[0];
    if (relax) parts.push('<p>' + tr('The strictest wish was <q>{0}</q>: without it, {1} more programmes would fit.', esc(requirementText(relax)), relax.would_match) + '</p>');
  }
  const removed = (view?.before || []).filter((row) => !row.kept && row.fails?.length).slice(0, 3);
  if (removed.length) parts.push('<p>' + tr('Some good matches for your words were removed because they did not fit:') + '</p><ul>' +
    removed.map((row) => `<li><b>${esc(row.title)}</b>: ${listWords(row.fails.map((f) => tr('not {0}', esc(requirementText(f))) + (f.actual ? tr(' (it is {0})', esc(f.actual)) : '')))}</li>`).join('') + '</ul>');
  return parts.join('');
}

function explainOrder(result) {
  const sort = result.story?.sort, programmes = result.programmes || [];
  const rows = sort?.rows?.length ? sort.rows.filter((row) => row.cited || !programmes.length).slice(0, 5)
    : programmes.map((p, i) => ({ title: p.title, bm25: p.why?.bm25, dense: p.why?.dense, final: i + 1 }));
  if (!result.explanation?.text) return '<p>' + tr('You gave no topic, only wishes, so there was nothing to compare the programmes with. They are in the order the broadcaster lists them, and every one of them fits your wishes.') + '</p>' +
    (programmes.length ? '<ol>' + programmes.map((p) => `<li>${esc(p.title)}</li>`).join('') + '</ol>' : '') +
    '<p>' + tr('Add a topic, for example <q>a funny film</q>, and I can sort them by how well they match it.') + '</p>';
  const parts = ['<p>' + tr('A programme comes higher when it is near the top in <b>both</b> searches: the one for your exact words and the one for meaning. A programme whose title is in your question always comes first.') + '</p>'];
  if (rows.length) parts.push('<p>' + tr('The programmes in my answer:') + '</p><ol>' + rows.map((row) => `<li><b>${esc(row.title)}</b>: ${rankWords(row)}</li>`).join('') + '</ol>');
  if (sort?.dropped?.length) parts.push('<p>' + tr('Close, but not good enough to make the list:') + '</p><ul>' + sort.dropped.map((row) => `<li>${esc(row.title)}: ${rankWords(row)}</li>`).join('') + '</ul>');
  return parts.join('');
}

const EXPLAINERS = { search: explainSearch, filters: explainFilters, order: explainOrder };

function followUp(turn, kind) {
  if (send.disabled || !turn.state.result) return;
  const label = tr(FOLLOW_UPS.find(([k]) => k === kind)?.[1] || '');
  const html = EXPLAINERS[kind](turn.state.result);
  const element = document.createElement('section');
  element.className = 'turn';
  element.innerHTML = `<div class="ask">${esc(label)}</div><div class="reply"></div>`;
  log.append(element);
  const local = { key: `${activeChat.id}:${turns.length}`, question: label, element, reply: element.querySelector('.reply'),
    state: { status: 'complete', local: true, html, follow_kind: kind, follow_result: turn.state.result } };
  turns.push(local);
  drawTurn(local);
  syncChat();
  scrollToTurn(local);
}

// ---------------------------------------------------------------------------
// Turns and the inspector
// ---------------------------------------------------------------------------

const turns = [];
let inspected = null;
let historyWindow = 0, historySummary = '';
const conversation = [];
const welcome = $('empty');
const STORAGE_KEY = 'echo.chat-history.v1';
let chats = [];
let activeChat = null;

function newChatRecord() {
  return { id: globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(36).slice(2)}`, title: '', turns: [], conversation: [], historyWindow: 0, historySummary: '' };
}

function saveChats() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ chats, activeId: activeChat?.id }));
    $('chat-storage-note').dataset.i18n = 'Chats are saved in this browser.';
    $('chat-storage-note').textContent = tr('Chats are saved in this browser.');
  } catch (_) {
    $('chat-storage-note').dataset.i18n = 'Unable to save chats in this browser.';
    $('chat-storage-note').textContent = tr('Unable to save chats in this browser.');
  }
}

function syncChat() {
  if (!activeChat) return;
  activeChat.turns = turns.map(({ question, id, state }) => ({ question, id, state }));
  activeChat.conversation = conversation.slice();
  activeChat.historyWindow = historyWindow;
  activeChat.historySummary = historySummary;
  if (activeChat.turns.length && !chats.includes(activeChat)) chats.unshift(activeChat);
  saveChats();
  renderChatList();
}

function renderChatList() {
  const list = $('chat-list');
  list.innerHTML = chats.length ? chats.map((chat) =>
    `<button type="button" class="chat-item${chat.id === activeChat?.id ? ' selected' : ''}" data-chat-id="${esc(chat.id)}"` +
    `${chat.id === activeChat?.id ? ' aria-current="page"' : ''} title="${esc(chat.title)}">${esc(chat.title)}</button>`).join('')
    : `<p class="chat-empty">${tr('Your chats will appear here.')}</p>`;
  $('clear-chats').disabled = !chats.length || send.disabled;
  $('new-chat').disabled = send.disabled;
  list.querySelectorAll('button').forEach((button) => { button.disabled = send.disabled; });
}

function showChat(chat) {
  activeChat = chat;
  turns.length = 0;
  conversation.splice(0, conversation.length, ...(chat.conversation || []));
  historyWindow = chat.historyWindow || 0;
  historySummary = chat.historySummary || '';
  inspected = null;
  log.replaceChildren();
  window.inspector.reset();
  window.flowchart?.reset();
  document.body.classList.remove('inspecting', 'history-open');
  $('history-toggle').setAttribute('aria-expanded', 'false');
  if (!chat.turns.length) { log.append(welcome); window.uiText.apply(welcome); }
  for (const saved of chat.turns) {
    const element = document.createElement('section');
    element.className = 'turn';
    element.innerHTML = `<div class="ask">${esc(saved.question)}</div><div class="reply"></div>`;
    log.append(element);
    const state = saved.state.status === 'running'
      ? { ...saved.state, status: 'error', error: tr("This question was interrupted. Please ask again.") } : saved.state;
    const turn = { key: `${chat.id}:${turns.length}`, question: saved.question, id: saved.id,
      state, element, reply: element.querySelector('.reply') };
    turns.push(turn);
    drawTurn(turn);
    if (state.replay_of) turn.reply.insertAdjacentHTML('beforebegin',
      `<p class="replay">${tr('Demo: no recording of this question, so this replays <q>{0}</q>.', esc(state.replay_of))}</p>`);
  }
  const lastAnswer = turns.findLast((t) => !t.state.local);
  if (lastAnswer) inspect(lastAnswer, { open: false });
  window.clearEvaluationForQuery?.(turns.at(-1)?.question || '');
  if (turns.at(-1)?.state.evaluation) window.showEvaluationRun?.(turns.at(-1).state.evaluation);
  renderChatList();
  saveChats();
  scrollToLatest();
}

function inspect(turn, { open = true } = {}) {
  inspected = turn;
  turns.forEach((t) => t.element.classList.toggle('inspected', t === turn));
  window.inspector.render(turn);
  if (open) { setInspectorCollapsed(false); document.body.classList.add('inspecting'); }
}

function drawTurn(turn) {
  turn.reply.lang = turn.state.result?.response_language || '';
  const html = replyHtml(turn.state);
  if (turn.reply.dataset.html !== html) {
    turn.reply.dataset.html = html;
    turn.reply.innerHTML = html;
    turn.reply.querySelector('.inspect')?.addEventListener('click', () => inspect(turn));
    turn.reply.querySelector('[data-tour]')?.addEventListener('click', () => window.tour.start(turn.element));
    turn.reply.querySelectorAll('[data-follow]').forEach((button) =>
      button.addEventListener('click', () => followUp(turn, button.dataset.follow)));
  }
  if (inspected === turn && !turn.state.local) window.inspector.render(turn);
}

const nearLatest = () => log.scrollHeight - log.scrollTop - log.clientHeight < 80;
const scrollToLatest = () => { log.scrollTop = log.scrollHeight; };
// where a turn starts, in the log's scroll coordinates
const turnTop = (turn) => log.scrollTop + turn.element.getBoundingClientRect().top - log.getBoundingClientRect().top - 12;
// follow the newest text, but stop once the question reaches the top, so the answer is read from its start
const followTurn = (turn) => { log.scrollTop = Math.min(log.scrollHeight, turnTop(turn)); };
const scrollToTurn = (turn) => { log.scrollTo({ top: turnTop(turn) }); };

function setSidebarCollapsed(collapsed) {
  $('chat-history').classList.toggle('collapsed', collapsed);
  const button = $('sidebar-collapse');
  const key = collapsed ? 'Expand chat history' : 'Collapse chat history';
  const label = tr(key);
  button.dataset.i18nAriaLabel = key;
  button.dataset.i18nTitle = key;
  button.setAttribute('aria-expanded', String(!collapsed));
  button.setAttribute('aria-label', label);
  button.title = label;
  button.textContent = collapsed ? '→' : '←';
}

function setInspectorCollapsed(collapsed) {
  $('inspector').classList.toggle('collapsed', collapsed);
  const button = $('inspector-collapse');
  const key = collapsed ? 'Expand answer details' : 'Collapse answer details';
  const label = tr(key);
  button.dataset.i18nAriaLabel = key;
  button.dataset.i18nTitle = key;
  button.setAttribute('aria-expanded', String(!collapsed));
  button.setAttribute('aria-label', label);
  button.title = label;
  button.textContent = collapsed ? '←' : '→';
}

// "How does the system work?" is answered here, without the pipeline, and starts a guided tour
function explainSystem(question) {
  $('empty')?.remove();
  const element = document.createElement('section');
  element.className = 'turn';
  element.innerHTML = `<div class="ask">${esc(question)}</div><div class="reply"></div>`;
  log.append(element);
  const turn = { key: `${activeChat.id}:${turns.length}`, question, element, reply: element.querySelector('.reply'),
    state: { status: 'complete', local: true, html: window.tour.answerHtml() } };
  turns.push(turn);
  if (!activeChat.title) activeChat.title = question;
  drawTurn(turn);
  syncChat();
  scrollToTurn(turn);
  setTimeout(() => window.tour.start(element), 600);
}

async function ask(question) {
  if (send.disabled) return;
  if (window.tour?.matches(question)) { explainSystem(question); return; }
  if (!country.value) { setSidebarCollapsed(false); document.body.classList.add('history-open'); country.focus(); country.reportValidity(); return; }
  send.disabled = true;
  renderChatList();
  $('empty')?.remove();
  window.clearEvaluationForQuery?.(question);

  const element = document.createElement('section');
  element.className = 'turn';
  element.innerHTML = `<div class="ask">${esc(question)}</div><div class="reply"></div>`;
  log.append(element);
  const turn = { key: `${activeChat.id}:${turns.length}`, question, element, reply: element.querySelector('.reply'),
    state: { status: 'running', steps: [] } };
  turns.push(turn);
  if (!activeChat.title) activeChat.title = question;
  syncChat();
  drawTurn(turn);
  inspect(turn, { open: false });   // the inspector follows the newest question
  scrollToLatest();

  try {
    const history = historyWindow
      ? conversation.slice(-historyWindow).map(([q, reply, details]) =>
        // the search details let a later question ask why the results came out this way
        details ? [q, reply.slice(0, 3000), details.slice(0, 4000)] : [q, reply.slice(0, 3000)]) : [];
    await Promise.all([countryDetection, window.replyLanguage.ready]);
    const responseLanguage = window.replyLanguage.value();
    const response = await fetch('/api/questions', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, history, history_summary: historySummary, viewer_country: country.value, response_language: responseLanguage }) });
    const job = await response.json();
    if (!response.ok) throw new Error(job.error || tr("The question could not be sent."));
    historyWindow = job.history_window || 0;
    turn.id = job.id;
    while (turn.state.status === 'running') {
      await new Promise((resolve) => setTimeout(resolve, 400));
      const poll = await fetch('/api/jobs/' + job.id);
      const state = await poll.json();
      if (!poll.ok) throw new Error(state.error || tr("The status of the question is unavailable."));
      if (state.evaluation) window.showEvaluationRun?.(state.evaluation);
      const follow = nearLatest();
      turn.state = state;
      drawTurn(turn);
      if (follow) followTurn(turn);
    }
    scrollToTurn(turn);
    if (turn.state.status !== 'complete') throw new Error(turn.state.error || tr("The question failed."));
    if (turn.state.replay_of) {
      turn.reply.insertAdjacentHTML('beforebegin',
        `<p class="replay">${tr('Demo: no recording of this question, so this replays <q>{0}</q>.', esc(turn.state.replay_of))}</p>`);
    }
    if (!turn.state.evaluation) window.showEvaluationUnavailable?.();
    if (turn.state.result?.answer) {
      conversation.push([question, turn.state.result.answer, turn.state.result.details || null]);
      historySummary = turn.state.result.history_summary || '';
    }
  } catch (error) {
    turn.state = { ...turn.state, status: 'error', error: error.message };
    drawTurn(turn);
  } finally {
    send.disabled = false;
    syncChat();
    if (turn.id) window.refreshExecutions?.(turn.id);
  }
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

form.addEventListener('submit', (event) => {
  event.preventDefault();
  const question = input.value.trim();
  if (!question || send.disabled) return;
  if (!country.value && !window.tour?.matches(question)) { setSidebarCollapsed(false); document.body.classList.add('history-open'); country.focus(); country.reportValidity(); return; }
  input.value = '';
  input.style.height = '';
  ask(question);
});
// Enter sends, Shift+Enter makes a new line, and the box grows with the text
input.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); form.requestSubmit(); }
});
input.addEventListener('input', () => { input.style.height = ''; input.style.height = input.scrollHeight + 'px'; });
welcome.querySelector('#examples').addEventListener('click', (event) => { if (event.target.tagName === 'BUTTON') ask(event.target.dataset.recordedQuestion || event.target.textContent); });

$('new-chat').addEventListener('click', () => { if (!send.disabled) { showChat(newChatRecord()); input.focus(); } });
$('chat-list').addEventListener('click', (event) => {
  const button = event.target.closest('[data-chat-id]');
  const chat = button && chats.find((item) => item.id === button.dataset.chatId);
  if (chat && !send.disabled) showChat(chat);
});
$('clear-chats').addEventListener('click', () => {
  if (send.disabled || !chats.length || !window.confirm(tr("Clear all saved chats from this browser?"))) return;
  chats = [];
  showChat(newChatRecord());
});
$('history-toggle').addEventListener('click', () => {
  const open = document.body.classList.toggle('history-open');
  $('history-toggle').setAttribute('aria-expanded', String(open));
});
$('sidebar-collapse').addEventListener('click', () => setSidebarCollapsed(!$('chat-history').classList.contains('collapsed')));
$('inspector-collapse').addEventListener('click', () => setInspectorCollapsed(!$('inspector').classList.contains('collapsed')));

try {
  const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}');
  chats = Array.isArray(saved.chats) ? saved.chats.filter((chat) => chat && Array.isArray(chat.turns)) : [];
  showChat(chats.find((chat) => chat.id === saved.activeId) || newChatRecord());
} catch (_) { chats = []; showChat(newChatRecord()); }

// Overall results (gradings, runs, router) open in a window over the chat
const overall = $('overall');
function openOverall(panel) {
  if (typeof panel === 'string') document.querySelector(`[data-dashboard-view="${panel}"]`)?.click();
  overall.hidden = false;
  $('workspace').inert = true;
  window.refreshExecutions?.();
  $('close-overall').focus({ preventScroll: true });
}
function closeOverall() {
  overall.hidden = true;
  $('workspace').inert = false;
  $('open-overall').focus({ preventScroll: true });
}
$('open-overall').addEventListener('click', () => openOverall());
window.openOverall = openOverall;
$('close-overall').addEventListener('click', closeOverall);
overall.addEventListener('click', (event) => { if (event.target === overall) closeOverall(); });

// On narrow screens the inspector is a sheet that slides up
$('close-inspector').addEventListener('click', () => document.body.classList.remove('inspecting'));
document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  if (!overall.hidden) closeOverall();
  else document.body.classList.remove('inspecting');
});

// In demo mode the examples are the recorded questions, so each replays its own run
fetch('/api/status').then((response) => response.json()).then((status) => {
  if (!status.demo || !status.examples?.length) return;
  const examples = welcome.querySelector('#examples');
  examples.innerHTML = [...status.examples, window.tour.QUESTION].map((question) => `<button type="button" data-recorded-question="${esc(question)}" data-i18n="${esc(question)}">${esc(tr(question))}</button>`).join('');
  examples.insertAdjacentHTML('afterend', `<p class="demo-note" data-i18n="Demo mode: recorded examples and labelled synthetic fixtures. No models are called; recorded replies keep their original language.">${tr('Demo mode: recorded examples and labelled synthetic fixtures. No models are called; recorded replies keep their original language.')}</p>`);
}).catch(() => {});

window.addEventListener('echo-language-change', () => {
  localizeCountries();
  renderChatList();
  setSidebarCollapsed($('chat-history').classList.contains('collapsed'));
  setInspectorCollapsed($('inspector').classList.contains('collapsed'));
  turns.forEach(drawTurn);
});
