// The chat: questions, answers with their programmes, and the link to the inspector.
//
// A question starts a job (POST /api/questions); the page asks for its state
// every 400 ms (GET /api/jobs/<id>) until it is complete. Each question and its
// answer is a "turn"; the inspector (execution.js) shows how the inspected
// turn was made, and follows it live while it runs.

const $ = (id) => document.getElementById(id);
const log = $('log'), form = $('composer'), input = $('question'), send = $('send');
const country = $('viewer-country');
const countryNames = new Intl.DisplayNames(['en'], { type: 'region' });
const countryOptions = [];
for (let a = 65; a <= 90; a++) for (let b = 65; b <= 90; b++) {
  const code = String.fromCharCode(a, b), name = countryNames.of(code);
  if (name && name !== code) countryOptions.push([code, name]);
}
countryOptions.sort((a, b) => a[1].localeCompare(b[1]));
for (const [code, name] of countryOptions) country.add(new Option(name, code));
try { country.value = localStorage.getItem('echo-viewer-country') || ''; } catch (_) {}
const countryNote = $('country-note');
let countryChosen = Boolean(country.value);
country.addEventListener('change', () => {
  countryChosen = Boolean(country.value);
  countryNote.textContent = country.value ? 'Country selected manually. Change it when you travel.' : 'Select the country where you are watching.';
  try { localStorage.setItem('echo-viewer-country', country.value); } catch (_) {}
});
async function detectCountry() {
  if (countryChosen) countryNote.textContent = 'Country selected manually. Change it when you travel.';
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
      countryNote.textContent = 'Detected from your IP by ipwho.is. You can change it.';
    }
  } catch (error) {
    window.replyLanguage.setCountry(null);
    if (!countryChosen) countryNote.textContent = error.message.startsWith('IP lookup rate limit')
      ? error.message : 'Could not detect your country. Please select it.';
  } finally { clearTimeout(timer); }
}
const countryDetection = detectCountry();

const LANGUAGES = { de: 'German', ca: 'Catalan', en: 'English', da: 'Danish', es: 'Spanish', fr: 'French' };
const BROADCASTERS = { ard: 'ARD', '3cat': '3Cat', psm1: 'Movies 1', psm2: 'Movies 2' };
const broadcaster = (name) => BROADCASTERS[String(name).toLowerCase()] || name;
const esc = (text) => String(text ?? '').replace(/[&<>"']/g, (c) =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const number = (n) => Number(n).toLocaleString('en');
const listWords = (items) => items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items.at(-1);

// An ISO time as the viewer's local time: "Wed 19 Nov, 20:15", or only "21:00"
function when(iso, timeOnly = false) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso);
  const time = date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
  return timeOnly ? time : date.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' }) + ', ' + time;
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
  const text = esc(result.answer || 'No answer was written.')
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
    `<span class="check ${check.ok ? 'ok' : check.actual == null ? '' : 'no'}" title="${check.ok ? 'Meets applied filter' : check.actual == null ? 'Metadata unknown' : 'Does not meet applied filter'}: ${esc(check.wanted)}">` +
    `${check.ok ? '✓' : check.actual == null ? '?' : '✗'} ${esc(check.wanted)}${!check.ok && check.actual ? ` <em>(${esc(check.actual)})</em>` : ''}</span>`).join('') + '</div>';
}

// on each card: why it is in the list, split into exact word matches and matches on meaning
function cardWhy(p) {
  const why = p.why || {};
  const parts = [];
  if (why.title_match) parts.push('its title is in your question');
  if (why.guide) parts.push('it is in the TV guide for the time you asked');
  const words = (why.words || []).map((m) => `${m.words.map((w) => `<q>${esc(w)}</q>`).join(', ')} in the ${esc(m.label)}`);
  if (words.length) parts.push(`<b>exact match</b>: ${listWords(words)}`);
  else if (why.bm25) parts.push(`it matched your words (<b>#${why.bm25}</b> in keyword search)`);
  if (why.dense) {
    const rank = `#${why.dense} in meaning search`;
    parts.push(words.length || why.bm25 ? `it is also close in meaning (${rank})`
      : `<b>match on meaning</b>: none of your words, but it is about something similar (${rank})`);
  }
  if (why.requirements_only && !why.guide) parts.push('it meets the applied filters (with no search words, the list is in catalogue order)');
  const sim = p.similarity != null ? ` <span class="sim" title="BGE-M3 cosine of the sentence that cites it and the programme">answer ↔ programme ${Number(p.similarity).toFixed(2)}</span>` : '';
  return parts.length || sim ? `<span class="why">${parts.length ? `Why here: ${listWords(parts)}.` : ''}${sim}</span>` : '';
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
  const summary = running ? 'Working on it…' : 'Show how I found this';
  return `<details class="thoughts"${running ? ' open' : ''}><summary>${summary}</summary><ol>${items}</ol></details>`;
}

function card(p, i) {
  const audio = (p.audio_languages || []).map((l) => LANGUAGES[l] || l).join(', ');
  const subtitles = (p.subtitle_languages || []).map((l) => LANGUAGES[l] || l).join(', ');
  const viewerCountry = p.viewer_country ? countryNames.of(p.viewer_country) : null;
  const geo = viewerCountry && (p.publication_region === 'world' || p.publication_region === p.viewer_country)
    ? `No geo-block indicated for ${viewerCountry}` : null;
  const facts = [p.channel, p.year, p.duration && Math.round(p.duration / 60) + ' min',
    p.season_number != null && 'Season ' + p.season_number, p.episode_number != null && 'Episode ' + p.episode_number,
    audio && audio + ' audio', subtitles && subtitles + ' subtitles', p.age_rating && 'Age ' + p.age_rating,
    p.start_time && 'On air ' + when(p.start_time) + (p.end_time ? '–' + when(p.end_time, true) : ''),
    p.available_until && 'Available until ' + when(p.available_until),
    p.availability_status === 'unknown' && 'Availability unverified',
    p.weaker_match && 'Weaker match',
    geo].filter(Boolean);
  const url = p.url || p.live_url || '';
  const link = /^https?:\/\//.test(url) ? `<a href="${esc(url)}" target="_blank" rel="noopener">${p.url ? 'Watch' : 'Live channel'} ↗</a>` : '';
  return `<article class="card"><span class="n">${i + 1}</span><span class="t">${esc(p.title)}</span>` +
    `<span class="meta"><span class="badge">${esc(broadcaster(p.source))}</span>${esc(facts.join(' · '))}${link}</span>` +
    cardChecks(p) + (p.description ? `<span class="about">${esc(p.description)}</span>` : '') + cardWhy(p) + '</article>';
}

// the line under an answer: what was searched, the outcome, and the inspector button
function foundLine(result) {
  const ex = result.explanation;
  if (!ex) return '';
  let what, verdict = '';
  if (ex.tool === 'llm_answer') {
    what = 'Answered directly, without a programme search.';
  } else {
    const where = ex.source ? broadcaster(ex.source) : listWords((ex.searched || []).map(broadcaster)) || 'the catalogues';
    what = ex.title_lookup ? `Looked up <q>${esc(ex.text)}</q> in ${esc(where)}.`
      : ex.live ? `Searched the TV guide of ${esc(where)}${ex.text ? ` for <q>${esc(ex.text)}</q>` : ''}.`
        : ex.text ? `Searched ${esc(where)} for <q>${esc(ex.text)}</q>.` : `Searched ${esc(where)} using the applied filters.`;
    const unmet = (result.programmes || []).some((p) => (p.checks || []).some((check) => !check.ok));
    if (!ex.found) verdict = '<span class="verdict warn">No results for this search</span>';
    else if (unmet) verdict = '<span class="verdict warn">Some applied filters are unmet or unverified</span>';
    else if (ex.constraints?.length) verdict = '<span class="verdict">Applied filters shown below</span>';
  }
  const asks = (ex.constraints || []).map((c) => `<span class="req">${esc(c.wanted)}</span>`).join('');
  return `<div class="found"><span>${what}</span>${asks ? `<span class="reqs">${asks}</span>` : ''}${verdict}</div>` +
    metricStrip(result.metrics) +
    '<div class="answer-actions"><button type="button" class="inspect">How was this made? →</button></div>';
}

// The numbers of one answer (ui/pipeline.py run_metrics), each with what it means on hover
function metricStrip(m) {
  if (!m) return '';
  const pct = (v) => `${Math.round(100 * v)}%`;
  const items = [
    m.seconds != null && ['Time', `${Number(m.seconds).toFixed(1)} s`, 'Response time', 'Time from submitting the question to the checked answer.'],
    m.input_tokens != null && ['Tokens', number((m.input_tokens || 0) + (m.output_tokens || 0)),
      'Tokens used', `Text processed by the models: ${number(m.input_tokens || 0)} input and ${number(m.output_tokens || 0)} output tokens.`],
    m.calls != null && ['Model calls', number(m.calls), 'Model calls', `Number of requests sent to language models. The same model can be called more than once; for example, a follow-up may need an extra call to understand the conversation. Models used${m.models?.length ? ': ' + m.models.join(', ') : ' are not available'}.`],
    m.question_answer != null && ['Question ↔ answer', Number(m.question_answer).toFixed(2),
      'Question–answer semantic similarity', 'How closely the question and answer relate in meaning, measured with BGE-M3 cosine similarity (−1 to 1). A higher score does not guarantee correctness.'],
    m.answer_programmes != null && ['Answer ↔ programmes', Number(m.answer_programmes).toFixed(2),
      'Answer–programme semantic similarity', 'Average BGE-M3 cosine similarity between each cited sentence and its programme (−1 to 1). A higher score does not guarantee factual accuracy.'],
    m.citations?.valid != null && ['Valid citations', pct(m.citations.valid), 'Valid citation rate', 'Share of citations that point to a programme provided to the answer model.'],
    !m.filter_audit && m.requirements?.share != null && ['Applied filters (legacy)', pct(m.requirements.share),
      'Applied filters', `Legacy binary check of ${m.requirements.checked} context programmes against router filters, not independent user requirements.`],
  ].filter(Boolean);
  return '<dl class="metric-strip">' + items.map(([label, value, name, about]) =>
    `<div tabindex="0" aria-label="${esc(name)}: ${esc(value)}. ${esc(about)}"><dt>${esc(label)}</dt><dd>${esc(value)}</dd>` +
    `<span class="metric-tooltip" aria-hidden="true"><strong>${esc(name)}</strong><span>${esc(about)}</span></span></div>`).join('') + '</dl>' + filterAuditHtml(m.cited_filter_audit || m.filter_audit);
}

function filterAuditHtml(audit) {
  if (!audit) return '';
  const labels = { evaluated: 'Evaluated', empty_results: 'No programmes to check',
    not_evaluated: 'Not evaluated — no independent expected requirements',
    not_applicable: 'Not applicable — no filter requirements', invalid_filters: 'Invalid filter arguments' };
  const summary = (name, data) => {
    if (!data) return '';
    const share = data.verified_share == null ? '' : ` · ${(100 * data.verified_share).toFixed(2)}% verified`;
    const counts = data.counts ? `<p>${number(data.counts.match)} match · ${number(data.counts.violation)} mismatch · ${number(data.counts.unknown)} unknown</p>` : '';
    const unsupported = data.unsupported_fields?.length ? `<p>Not checked by this audit: ${esc(data.unsupported_fields.join(', '))}</p>` : '';
    return `<div><strong>${name}${share}</strong><p>${esc(labels[data.status] || data.status)}</p>${counts}${unsupported}</div>`;
  };
  const changes = audit.filter_changes;
  const fieldNames = { source: 'Broadcaster', audio_language: 'Audio language', subtitle_language: 'Subtitle language', max_duration_minutes: 'Maximum duration' };
  const changed = changes && ['missing', 'changed', 'extra'].map((key) => Object.keys(changes[key] || {}).length
    ? `<p>${esc(key)} filters: ${esc(Object.keys(changes[key]).map((field) => fieldNames[field] || field).join(', '))}</p>` : '').join('');
  const scope = { llm_context: 'Programmes supplied to the answer model', cited_programmes: 'Programmes cited in this answer', cited_programmes_replay: 'Cited programmes in this recorded replay' };
  return `<section class="filter-audit"><h4>Filter checks</h4><p>${esc(scope[audit.scope] || audit.scope)}. Evidence refers to recorded metadata.</p>` +
    summary('Applied filters', audit.applied) + summary('User requirements', audit.expected) +
    (changed || '') + '<p>Unknown metadata does not prove that a feature is absent. These checks do not verify the answer’s factual claims.</p></section>';
}

window.filterAuditHtml = filterAuditHtml;
window.echoUi = { setSidebarCollapsed: (c) => setSidebarCollapsed(c), setInspectorCollapsed: (c) => setInspectorCollapsed(c) };

function replyHtml(state) {
  if (state.status === 'error') return `<p class="error">${esc(state.error || 'The question failed.')}</p>`;
  if (state.local) return `<div class="explainer">${state.html}</div>`;
  const result = state.result;
  const thoughts = thoughtsHtml(state);
  if (!result?.answer) {
    const label = state.steps?.at(-1)?.label || 'Reading your question';
    return thoughts + `<div class="thinking">${esc(label)}…</div>`;
  }
  const cards = (result.programmes || []).map(card).join('');
  return (result.availability_unfiltered_demo ? '<p class="replay">Demo recording: results were not filtered for your country.</p>' : '') + thoughts + answerText(result) + (cards ? `<div class="cards">${cards}</div>` : '') +
    (state.status === 'complete' ? foundLine(result) + followUpsHtml(state) : '');
}

// After an answer: questions about how it was found, answered from the pipeline's own data
const FOLLOW_UPS = [
  ['search', 'How did you search?'],
  ['filters', 'What did your filters remove?'],
  ['order', 'Why are they in this order?'],
];

function followUpsHtml(state) {
  if (state.status !== 'complete' || state.local || state.result?.explanation?.tool !== 'search_db') return '';
  return '<div class="followups"><span>Want to know more?</span>' +
    FOLLOW_UPS.map(([kind, label]) => `<button type="button" data-follow="${kind}">${esc(label)}</button>`).join('') + '</div>';
}

const rankWords = (row) => listWords([row.bm25 && `#${row.bm25} for your exact words`,
  row.dense && `#${row.dense} for meaning`].filter(Boolean)) || 'found by your filters only';

function explainSearch(result) {
  const ex = result.explanation || {}, search = result.story?.search || {};
  const where = listWords((search.sources?.length ? search.sources : ex.searched || []).map(broadcaster)) || 'the catalogues';
  const methods = search.methods || [];
  const programmes = result.programmes || [];
  const rows = result.story?.sort?.rows || [];
  if (search.title) return `<p>You asked about one programme, so I looked up the title <q>${esc(search.title)}</q> in ${esc(where)}.</p>`;
  if (!ex.text) return `<p>You gave no topic, so I did not search for words. I went through ${esc(where)} and kept every programme that fits your wishes.</p>`;

  const text = `<q>${esc(ex.text)}</q>`;
  const parts = [`<p>I looked for ${text} in ${esc(where)}. I did it as <b>two separate searches</b>, because each one finds things the other misses:</p>`];
  // what each search found among the programmes in the answer
  const exact = programmes.filter((p) => p.why?.words?.length);
  const meaningOnly = programmes.filter((p) => p.why?.dense && !p.why?.bm25);
  const example = exact[0]?.why.words[0];
  parts.push('<div class="two-searches">' +
    `<div><b>Search 1: your exact words</b><p>Looks for programmes that contain the words ${text} in the title, description, genre or cast. A word in the title counts the most.</p>` +
    (example ? `<p class="small">Example: <b>${esc(exact[0].title)}</b> has <q>${esc(example.words.join('</q>, <q>'))}</q> in its ${esc(example.label)}.</p>` : '') + '</div>' +
    (methods.includes('Dense retrieval') ? `<div><b>Search 2: what you mean</b><p>Looks for programmes <i>about</i> the same thing, even when they use other words or another language. Asking for <q>crime</q> can find a German <q>Krimi</q> or a <q>detective</q> story.</p>` +
      (meaningOnly[0] ? `<p class="small">Example: <b>${esc(meaningOnly[0].title)}</b> does not contain your words, but it is about the same thing.</p>` : '') + '</div>' : '') +
    '</div>');
  if (methods.includes('Dense retrieval')) {
    parts.push('<p><b>Then I combined the two lists.</b> A programme that is high in both lists comes first.</p>');
    if (rows.some((r) => r.bm25 || r.dense)) {
      const count = (test) => rows.filter(test).length;
      const split = [[count((r) => r.bm25 && r.dense), 'by both searches'], [count((r) => r.bm25 && !r.dense), 'only by your exact words'],
        [count((r) => r.dense && !r.bm25), 'only by what you mean']].filter(([n]) => n);
      parts.push(`<p>Of the ${rows.length} programmes I kept, ${listWords(split.map(([n, how]) => `${n} ${n === 1 ? 'was' : 'were'} found ${how}`))}.</p>`);
    }
  }
  if (search.live || methods.includes('Programme guide')) parts.push('<p>I also checked the TV guide for what is on at the time you asked about.</p>');
  return parts.join('');
}

function explainFilters(result) {
  const ex = result.explanation || {}, funnel = ex.funnel, view = result.story?.filter;
  const wishes = (ex.constraints || []).map((c) => c.wanted);
  if (!wishes.length) {
    return '<p>Your question had no wishes like language, length, age rating or broadcaster, so I did not remove anything. ' +
      'You can add one, for example <q>only German audio</q> or <q>shorter than 30 minutes</q>.</p>';
  }
  const parts = [`<p>You asked for: ${wishes.map((w) => `<span class="req">${esc(w)}</span>`).join(' ')}</p>`];
  if (funnel?.steps?.length) {
    let before = funnel.total;
    const steps = funnel.steps.filter((step) => step.field !== 'source').map((step) => {
      const line = `<li>${esc(step.wanted)}: ${before} → <b>${step.remaining}</b> programmes</li>`;
      before = step.remaining;
      return line;
    });
    parts.push(`<p>Out of ${funnel.total} programmes, this is how many were left after each wish:</p><ul>${steps.join('')}</ul>`);
    const relax = (funnel.relax || []).filter((r) => r.would_match).sort((a, b) => b.would_match - a.would_match)[0];
    if (relax) parts.push(`<p>The strictest wish was <q>${esc(relax.wanted)}</q>: without it, ${relax.would_match} more programme${relax.would_match === 1 ? '' : 's'} would fit.</p>`);
  }
  const removed = (view?.before || []).filter((row) => !row.kept && row.fails?.length).slice(0, 3);
  if (removed.length) parts.push('<p>Some good matches for your words were removed because they did not fit:</p><ul>' +
    removed.map((row) => `<li><b>${esc(row.title)}</b>: ${listWords(row.fails.map((f) => `not ${esc(f.wanted)}${f.actual ? ` (it is ${esc(f.actual)})` : ''}`))}</li>`).join('') + '</ul>');
  return parts.join('');
}

function explainOrder(result) {
  const sort = result.story?.sort, programmes = result.programmes || [];
  const rows = sort?.rows?.length ? sort.rows.filter((row) => row.cited || !programmes.length).slice(0, 5)
    : programmes.map((p, i) => ({ title: p.title, bm25: p.why?.bm25, dense: p.why?.dense, final: i + 1 }));
  if (!result.explanation?.text) {
    return '<p>You gave no topic, only wishes, so there was nothing to compare the programmes with. ' +
      'They are in the order the broadcaster lists them, and every one of them fits your wishes.</p>' +
      (programmes.length ? '<ol>' + programmes.map((p) => `<li>${esc(p.title)}</li>`).join('') + '</ol>' : '') +
      '<p>Add a topic, for example <q>a funny film</q>, and I can sort them by how well they match it.</p>';
  }
  const parts = ['<p>A programme comes higher when it is near the top in <b>both</b> searches: the one for your exact words and the one for meaning. ' +
    'A programme whose title is in your question always comes first.</p>'];
  if (rows.length) parts.push('<p>The programmes in my answer:</p><ol>' +
    rows.map((row) => `<li><b>${esc(row.title)}</b>: ${rankWords(row)}</li>`).join('') + '</ol>');
  if (sort?.dropped?.length) parts.push('<p>Close, but not good enough to make the list:</p><ul>' +
    sort.dropped.map((row) => `<li>${esc(row.title)}: ${rankWords(row)}</li>`).join('') + '</ul>');
  return parts.join('');
}

const EXPLAINERS = { search: explainSearch, filters: explainFilters, order: explainOrder };

function followUp(turn, kind) {
  if (send.disabled || !turn.state.result) return;
  const label = FOLLOW_UPS.find(([k]) => k === kind)?.[1];
  const html = EXPLAINERS[kind](turn.state.result);
  const element = document.createElement('section');
  element.className = 'turn';
  element.innerHTML = `<div class="ask">${esc(label)}</div><div class="reply"></div>`;
  log.append(element);
  const local = { key: `${activeChat.id}:${turns.length}`, question: label, element, reply: element.querySelector('.reply'),
    state: { status: 'complete', local: true, html } };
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
    $('chat-storage-note').textContent = 'Chats are saved in this browser.';
  } catch (_) {
    $('chat-storage-note').textContent = 'Unable to save chats in this browser.';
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
    : '<p class="chat-empty">Your chats will appear here.</p>';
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
  if (!chat.turns.length) log.append(welcome);
  for (const saved of chat.turns) {
    const element = document.createElement('section');
    element.className = 'turn';
    element.innerHTML = `<div class="ask">${esc(saved.question)}</div><div class="reply"></div>`;
    log.append(element);
    const state = saved.state.status === 'running'
      ? { ...saved.state, status: 'error', error: 'This question was interrupted. Please ask again.' } : saved.state;
    const turn = { key: `${chat.id}:${turns.length}`, question: saved.question, id: saved.id,
      state, element, reply: element.querySelector('.reply') };
    turns.push(turn);
    drawTurn(turn);
    if (state.replay_of) turn.reply.insertAdjacentHTML('beforebegin',
      `<p class="replay">Demo: no recording of this question, so this replays <q>${esc(state.replay_of)}</q>.</p>`);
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
  const label = collapsed ? 'Expand chat history' : 'Collapse chat history';
  button.setAttribute('aria-expanded', String(!collapsed));
  button.setAttribute('aria-label', label);
  button.title = label;
  button.textContent = collapsed ? '→' : '←';
}

function setInspectorCollapsed(collapsed) {
  $('inspector').classList.toggle('collapsed', collapsed);
  const button = $('inspector-collapse');
  const label = collapsed ? 'Expand answer details' : 'Collapse answer details';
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
    if (!response.ok) throw new Error(job.error || 'The question could not be sent.');
    historyWindow = job.history_window || 0;
    turn.id = job.id;
    while (turn.state.status === 'running') {
      await new Promise((resolve) => setTimeout(resolve, 400));
      const poll = await fetch('/api/jobs/' + job.id);
      const state = await poll.json();
      if (!poll.ok) throw new Error(state.error || 'The status of the question is unavailable.');
      if (state.evaluation) window.showEvaluationRun?.(state.evaluation);
      const follow = nearLatest();
      turn.state = state;
      drawTurn(turn);
      if (follow) followTurn(turn);
    }
    scrollToTurn(turn);
    if (turn.state.status !== 'complete') throw new Error(turn.state.error || 'The question failed.');
    if (turn.state.replay_of) {
      turn.reply.insertAdjacentHTML('beforebegin',
        `<p class="replay">Demo: no recording of this question, so this replays <q>${esc(turn.state.replay_of)}</q>.</p>`);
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
welcome.querySelector('#examples').addEventListener('click', (event) => { if (event.target.tagName === 'BUTTON') ask(event.target.textContent); });

$('new-chat').addEventListener('click', () => { if (!send.disabled) { showChat(newChatRecord()); input.focus(); } });
$('chat-list').addEventListener('click', (event) => {
  const button = event.target.closest('[data-chat-id]');
  const chat = button && chats.find((item) => item.id === button.dataset.chatId);
  if (chat && !send.disabled) showChat(chat);
});
$('clear-chats').addEventListener('click', () => {
  if (send.disabled || !chats.length || !window.confirm('Clear all saved chats from this browser?')) return;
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
  examples.innerHTML = [...status.examples, window.tour.QUESTION].map((question) => `<button type="button">${esc(question)}</button>`).join('');
  examples.insertAdjacentHTML('afterend', '<p class="demo-note">Demo mode: recorded examples and labelled synthetic fixtures. No models are called; recorded replies keep their original language.</p>');
}).catch(() => {});
