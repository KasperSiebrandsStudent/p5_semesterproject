// "How does the system work?": a plain-language answer in the chat, then a short
// guided tour that highlights each part of the page and opens the side panels.
//
// app.js answers the question locally (no model is called) with tour.answerHtml(),
// then calls tour.start(turnElement). Each tour step points a spotlight at one
// element and says in one or two sentences what it is for.
(() => {
  const $ = (id) => document.getElementById(id);
  const QUESTION = 'How does the system work?';
  // "how does this work", "how does echo work", "how do you work", "explain how the system works" ...
  const PATTERN = /\bhow\s+(?:does|do)\s+(?:the\s+|this\s+)?(?:system|echo|app|chat|it|this|you)\s+work|\bhow\s+(?:the\s+)?(?:system|echo|app)\s+works\b/i;

  function answerHtml() {
    return `
<div class="tour-answer">
  <p>ECHO helps you find something to watch across several European broadcasters. Here is what happens when you ask a question:</p>
  <ol class="tour-steps">
    <li><b>You ask in your own words.</b> Any language is fine. Mention a topic, a title, a language, a length, or “tonight”.</li>
    <li><b>ECHO works out what you want.</b> It decides if you are looking for a programme or just chatting, and notes your wishes, such as <span class="req">German audio</span> or <span class="req">at most 30 min</span>.</li>
    <li><b>It searches the broadcasters’ catalogues</b> in two ways: for your exact words, and for what you mean. So <q>crime</q> also finds a German <q>Krimi</q>.</li>
    <li><b>It keeps only what fits.</b> Programmes that miss your wishes, or that you cannot watch in your country, are left out.</li>
    <li><b>It writes the answer</b> using only the programmes it found. Each one gets a small number that points to its card.</li>
  </ol>
  <p>This is what an answer looks like:</p>
  <div class="tour-example" aria-label="Example answer">
    <div class="ask">Is there a crime film from Usedom?</div>
    <div class="reply">
      <details class="thoughts" data-tour-part="thoughts"><summary>Show how I found this</summary><ol>
        <li class="thought"><span class="ti" aria-hidden="true">?</span><span>Understood: a programme search for <q>crime film Usedom</q></span></li>
        <li class="thought"><span class="ti" aria-hidden="true">⌕</span><span>Searched ARD by exact words and by meaning</span></li>
        <li class="thought"><span class="ti" aria-hidden="true">✎</span><span>Wrote the answer from the best matches</span></li>
        <li class="thought"><span class="ti" aria-hidden="true">✓</span><span>Checked that every number points to a programme it found</span></li>
      </ol></details>
      <p data-tour-part="answer">Yes, there is a crime film set on Usedom: <strong>Mörder unter uns – Der Usedom-Krimi</strong><sup>1</sup>, an 89-minute film about a mystery on the island’s promenade.</p>
      <div class="cards"><article class="card" data-tour-part="card"><span class="n">1</span><span class="t">Mörder unter uns (29) – Der Usedom-Krimi</span>
        <span class="meta"><span class="badge">ARD</span>89 min · Age 12 · Available until 19 Oct 2027</span>
        <span class="why">Why here: <b>exact match</b>: <q>Usedom</q> in the title, and it is also close in meaning (#1 in meaning search).</span></article></div>
    </div>
  </div>
  <p class="tour-cta"><button type="button" data-tour>Show me around ▶</button> <span>A 1-minute tour of the page.</span></p>
</div>`;
  }

  // ------------------------------------------------------------------ the tour
  const narrow = () => matchMedia('(max-width: 900px)').matches;
  const phone = () => matchMedia('(max-width: 650px)').matches;
  const app = () => window.echoUi || {};

  function openSidebar() {
    if (phone()) { document.body.classList.add('history-open'); $('history-toggle').setAttribute('aria-expanded', 'true'); }
    else app().setSidebarCollapsed?.(false);
  }
  function closeSidebarOnPhone() {
    if (phone()) { document.body.classList.remove('history-open'); $('history-toggle').setAttribute('aria-expanded', 'false'); }
  }
  function openInspector() {
    app().setInspectorCollapsed?.(false);
    if (narrow()) document.body.classList.add('inspecting');
  }
  function closeInspectorOnNarrow() { if (narrow()) document.body.classList.remove('inspecting'); }

  let example = null;   // the example answer in the chat, from start()
  const part = (name) => example?.querySelector(`[data-tour-part="${name}"]`);

  const STEPS = [
    { target: () => $('composer'), title: 'Ask here',
      text: 'Type what you feel like watching, in your own words. For example: “a funny film under 90 minutes”.' },
    { target: () => document.querySelector('.country-setting'), enter: openSidebar, leave: closeSidebarOnPhone, title: 'Where you are watching',
      text: 'ECHO only suggests programmes you can watch in your country. You can also choose the language ECHO replies in.' },
    { target: () => part('answer'), title: 'The answer',
      text: 'The answer is written only from programmes ECHO actually found. The small number points to the matching card.' },
    { target: () => part('card'), title: 'Programme cards',
      text: 'Each card shows the key facts: broadcaster, length, age rating and how long it is available. “Why here” tells you why it was picked.' },
    { target: () => part('thoughts'), enter: () => { const d = part('thoughts'); if (d) d.open = true; }, title: 'How it was found',
      text: 'Open “Show how I found this” under any answer to see each step in plain words.' },
    { target: () => $('mini-flow'), enter: openInspector, leave: closeInspectorOnNarrow, title: 'The answer’s journey',
      text: 'This panel shows the steps every question goes through: understand, search, filter, sort, write and check. Ask a question to watch them light up.' },
    { target: () => document.querySelector('#flow .sheet'), enter: () => { openInspector(); $('open-flow').click(); },
      leave: () => { if (!$('flow').hidden) $('close-flow').click(); closeInspectorOnNarrow(); }, title: 'The full map',
      text: 'The flowchart draws the same journey as a map, so you can see where your question went.' },
    { target: () => document.querySelector('#overall .tabs'), enter: () => window.openOverall?.(),
      leave: () => { if (!$('overall').hidden) $('close-overall').click(); }, title: 'Overall results',
      text: 'For the curious: how well ECHO does across many questions. You can also grade answers here to help improve it.' },
    { target: () => $('composer'), title: 'Your turn',
      text: 'That is all. Ask ECHO anything you would like to watch.' },
  ];

  let index = -1, spot, tip, raf;

  function build() {
    spot = document.createElement('div');
    spot.className = 'tour-spot';
    tip = document.createElement('div');
    tip.className = 'tour-tip';
    tip.setAttribute('role', 'dialog');
    tip.setAttribute('aria-modal', 'false');
    tip.setAttribute('aria-labelledby', 'tour-title');
    tip.innerHTML = '<p class="tour-count" id="tour-count"></p><h3 id="tour-title"></h3><p id="tour-text"></p>' +
      '<div class="tour-buttons"><button type="button" class="tour-skip">Skip tour</button>' +
      '<span><button type="button" class="tour-back">Back</button> <button type="button" class="tour-next">Next</button></span></div>';
    document.body.append(spot, tip);
    tip.querySelector('.tour-skip').addEventListener('click', stop);
    tip.querySelector('.tour-back').addEventListener('click', () => go(index - 1));
    tip.querySelector('.tour-next').addEventListener('click', () => go(index + 1));
  }

  function place() {
    const step = STEPS[index];
    const el = step?.target();
    if (!el || !tip) return;
    const r = el.getBoundingClientRect(), pad = 6, gap = 12;
    Object.assign(spot.style, { top: `${r.top - pad}px`, left: `${r.left - pad}px`, width: `${r.width + 2 * pad}px`, height: `${r.height + 2 * pad}px` });
    const vw = innerWidth, vh = innerHeight, t = tip.getBoundingClientRect();
    const below = r.bottom + pad + gap, above = r.top - pad - gap - t.height;
    let top = below + t.height <= vh - 8 ? below : above >= 8 ? above : Math.max(8, vh - t.height - 8);
    let left = Math.min(Math.max(8, r.left + r.width / 2 - t.width / 2), vw - t.width - 8);
    Object.assign(tip.style, { top: `${top}px`, left: `${left}px` });
  }
  function follow() { cancelAnimationFrame(raf); const loop = () => { place(); raf = requestAnimationFrame(loop); }; loop(); }

  function go(next) {
    if (next < 0) return;
    STEPS[index]?.leave?.();
    if (next >= STEPS.length) { stop(); return; }
    index = next;
    const step = STEPS[index];
    step.enter?.();
    // give panels a moment to slide open, then bring the target into view
    setTimeout(() => {
      const el = step.target();
      if (!el) { go(index + 1); return; }
      el.scrollIntoView({ block: 'center', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    }, step.enter ? 280 : 0);
    tip.querySelector('#tour-count').textContent = `${index + 1} of ${STEPS.length}`;
    tip.querySelector('#tour-title').textContent = step.title;
    tip.querySelector('#tour-text').textContent = step.text;
    tip.querySelector('.tour-back').disabled = index === 0;
    tip.querySelector('.tour-next').textContent = index === STEPS.length - 1 ? 'Done' : 'Next';
    tip.querySelector('.tour-next').focus({ preventScroll: true });
  }

  function key(event) {
    if (event.key === 'Escape') { event.stopImmediatePropagation(); event.preventDefault(); stop(); }
    else if (event.key === 'ArrowRight') go(index + 1);
    else if (event.key === 'ArrowLeft') go(index - 1);
  }

  function start(turnElement) {
    if (index >= 0) stop();
    example = turnElement?.querySelector('.tour-example') || document.querySelector('.tour-example');
    if (!spot) build();
    document.body.classList.add('touring');
    window.addEventListener('keydown', key, true);
    follow();
    go(0);
  }

  function stop() {
    STEPS[index]?.leave?.();
    index = -1;
    cancelAnimationFrame(raf);
    spot?.remove(); tip?.remove(); spot = tip = null;
    document.body.classList.remove('touring');
    window.removeEventListener('keydown', key, true);
    $('question')?.focus({ preventScroll: true });
  }

  window.tour = { QUESTION, matches: (text) => PATTERN.test(text), answerHtml, start, stop };
})();
