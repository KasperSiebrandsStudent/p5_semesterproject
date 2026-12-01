const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const read = name => fs.readFileSync(path.join(__dirname, '../ui/static', name), 'utf8');
function pipeline(language) {
  const elements = new Map(), listeners = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      textContent: '', innerHTML: '', dataset: {}, style: {}, hidden: id === 'flow', parentElement: { clientWidth: 1260 },
      handlers: {}, classList: { add() {}, remove() {}, toggle() {} }, focus() {}, setAttribute() {},
      addEventListener(name, fn) { this.handlers[name] = fn; },
      querySelector(selector) { return selector === '[data-action="grade"]' ? null : element(id + selector); },
      querySelectorAll() { return []; },
    });
    return elements.get(id);
  }
  const document = { documentElement: { lang: language }, getElementById: element, addEventListener() {} };
  const window = { addEventListener(name, fn) { if (!listeners.has(name)) listeners.set(name, []); listeners.get(name).push(fn); } };
  const context = vm.createContext({ window, document, Intl, performance: { now: () => 1000 } });
  for (const name of ['i18n.js', 'execution.js', 'flowchart.js']) vm.runInContext(read(name), context);
  return { element, window, language(code) { document.documentElement.lang = code; for (const fn of listeners.get('echo-language-change') || []) fn(); } };
}
for (const [language, title, first, explanation] of [
  ['da','Pipelinen','Forstå','Afgør, om spørgsmålet kræver en programsøgning'],
  ['de','Die Pipeline','Verstehen','Entscheidet, ob eine Sendungssuche nötig ist'],
  ['en','The pipeline','Understand','Decides whether the question needs a programme search'],
]) test(`pipeline overview and explanations follow ${language}`, () => {
  const p = pipeline(language);
  assert.equal(p.element('inspector-title').textContent,title);
  assert.ok(p.element('mini-flow').innerHTML.includes(first));
  assert.ok(p.element('timeline').innerHTML.includes(explanation));
});
test('a language change refreshes an idle pipeline, not just static HTML', () => {
  const p = pipeline('en'); p.language('de');
  assert.equal(p.element('inspector-title').textContent, 'Die Pipeline');
  assert.match(p.element('inspector-status').textContent, /Jede Frage durchläuft diese Schritte/);
  assert.match(p.element('mini-flow').innerHTML, /Pipeline-Übersicht/);
  assert.match(p.element('timeline').innerHTML, /Fein|fein/);
});
test('running inspector retains the original question, keys, source values and step status', () => {
  const p = pipeline('en');
  const state = {status:'running',stages:[{name:'Plan',status:'complete'},{name:'Search',status:'running'}],steps:[
    {label:'Route query',data:{route:{tool:'search_db',query:'Search <img src=x>',filters:{source:'ard',audio_language:'de'}}}},
    {label:'BM25 database search',seconds:null,data:{results_per_source:{ARD:2}}},
  ]};
  const original=JSON.stringify(state);
  p.window.inspector.render({key:'t1',question:'Search <original question>',state});
  p.language('da');
  assert.equal(p.element('inspector-title').textContent, 'Search <original question>');
  assert.equal(p.element('inspector-status').textContent, 'Arbejder…');
  const html=p.element('timeline').innerHTML;
  assert.match(html, /Search &lt;img src=x&gt;/); assert.doesNotMatch(html, /<img src=x>/);
  assert.match(html, /tysk lyd/); assert.match(html, /data-step="search"/); assert.match(html, /step active/);
  assert.equal(JSON.stringify(state),original);
});
test('flowchart redraws labels in a new language and still uses original trace keys', () => {
  const p=pipeline('en');
  p.window.flowchart.render({question:'Original request',state:{status:'complete',models:{route:'functiongemma-p5:latest',answer:'gemma4:e4b'},steps:[
    {label:'Route query',seconds:0.1,data:{route:{tool:'search_db',query:'Original query',filters:{source:'ard'}}}},
    {label:'Merge sources',seconds:0.1,data:{merged:[{uid:'ARD:1',title:'Search'}]}},
  ],result:{total_seconds:1.5}}});
  p.element('open-flow').handlers.click();
  p.language('de');
  assert.match(p.element('canvas').innerHTML, /Kataloge durchsuchen/);
  assert.match(p.element('canvas').innerHTML, /gemma4:e4b/);
  assert.doesNotMatch(p.element('canvas').innerHTML, /gpt-oss:20b/);
  assert.match(p.element('canvas').innerHTML, /Verstehen mit functiongemma-p5:latest/);
  assert.equal(p.element('flow-status').textContent,'In 1.5 s beantwortet');
  assert.match(p.element('node-route.out').innerHTML,/Original query/);
  assert.match(p.element('node-rank.out').innerHTML, /<li>Search<\/li>/);
});
test('dynamic inspector titles have no static translation marker and i18n loads before rendering', () => {
  const html=read('index.html');
  assert.ok(html.indexOf('src="/i18n.js"') < html.indexOf('src="/execution.js"'));
  assert.doesNotMatch(html, /id="inspector-title"[^>]*data-i18n/);
  assert.match(html,/data-i18n="How this answer was made"/);
  assert.match(html,/data-i18n="View pipeline flowchart ↗"/);
});

for (const [language, expected] of [
  ['da',['Kontrollér svaret','Kontrollér kildehenvisninger','Semantisk overensstemmelse med kilderne','Vis oversigt']],
  ['de',['Antwort prüfen','Quellenverweise prüfen','Semantische Übereinstimmung mit den Quellen','Übersicht anzeigen']],
]) test(`expanded technical trace labels are translated in ${language} without changing trace data`, () => {
  const p=pipeline(language);
  const execution={stages:[{name:'Analyze',status:'complete',steps:[
    'Verify answer','Check citations','Semantic faithfulness','Show summary',
  ].map((label,i)=>({number:i+1,label,seconds:0.01,data:{}}))}],operations:[],metrics:{token_stages:{}},semantic_scores:[],selected:[],recording:true};
  const before=JSON.stringify(execution), target={innerHTML:''};
  p.window.executionUI.renderStage(target,execution,'Analyze');
  for(const label of expected) assert.ok(target.innerHTML.includes(label),label);
  for(const label of ['Verify answer','Check citations','Semantic faithfulness','Show summary']) assert.ok(!target.innerHTML.includes('>'+label+'<'));
  assert.equal(JSON.stringify(execution),before);
});
test('technical call names and statuses are translated, while IDs and original query values stay unchanged', () => {
  const p=pipeline('da');
  const execution={stages:[{name:'Plan',steps:[{number:1,label:'Route query',seconds:0.1,data:{}}]}],
    operations:[{kind:'call',step:1,name:'Ollama chat',status:'complete',model:'functiongemma-p5:latest',seconds:0.1}],
    metrics:{token_stages:{}},semantic_scores:[],selected:[]};
  const target={innerHTML:''};p.window.executionUI.renderStage(target,execution,'Plan');
  assert.match(target.innerHTML,/Kald sprogmodellen via Ollama/);
  assert.match(target.innerHTML,/gennemført/);
  assert.match(target.innerHTML,/functiongemma-p5:latest/);
});

test('the inspector localizes recorded funnel labels on language changes', () => {
  const p = pipeline('da');
  const live = {field:'live',value:'20:00',wanted:'on air at 20:00',remaining:5};
  const state = {status:'complete',steps:[{label:'Route query',data:{route:{tool:'search_db',query:'',filters:{live:'20:00'}}}}],result:{answer:'Original answer',explanation:{funnel:{total:10,matched:5,steps:[live],relax:[]}}}};
  const before=JSON.stringify(state);
  p.window.inspector.render({key:'live-recording',question:'Original question',state});
  assert.match(p.element('timeline').innerHTML,/sendes kl\. 20:00/);
  assert.doesNotMatch(p.element('timeline').innerHTML,/on air at 20:00/);
  p.language('de');
  assert.match(p.element('timeline').innerHTML,/auf Sendung um 20:00/);
  assert.equal(JSON.stringify(state),before);
});
