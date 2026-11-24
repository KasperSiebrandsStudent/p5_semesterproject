const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const read = name => fs.readFileSync(path.join(__dirname, '../ui/static/', name), 'utf8');
function render(language) {
  const document = { documentElement: { lang: language } };
  const context = vm.createContext({ document, window: {}, Intl });
  vm.runInContext(read('i18n.js'), context);
  const app = read('app.js');
  vm.runInContext("const tr=(...a)=>window.uiText.t(...a);const countryNames=new Intl.DisplayNames([window.uiText.locale()],{type:'region'});\n" +
    app.slice(app.indexOf('const LANGUAGES ='), app.indexOf('// Turns and the inspector')), context);
  return code => vm.runInContext(code, context);
}
test('programme cards translate UI labels without rewriting source values or URLs', () => {
  const run = render('de');
  const html = run(`card({title:'Dream Scenario',source:'ARD',season_number:2,episode_number:1,audio_languages:['de'],subtitle_languages:['en'],description:'Original source description',url:'https://example.org/watch?id=12'},0)`);
  assert.match(html, /Staffel 2/); assert.match(html, /Folge 1/); assert.match(html, /Ansehen/);
  assert.match(html, /Dream Scenario/); assert.match(html, /Original source description/);
  assert.match(html, /https:\/\/example.org\/watch\?id=12/);
});
test('catalogue data stays escaped in translated cards and explanations', () => {
  const run = render('da');
  const html = run(`card({title:'<img src=x>',source:'ARD',description:'<script>bad()</script>',why:{words:[{words:['<b>'],label:'title'}]}},0)`);
  assert.match(html, /&lt;img/); assert.doesNotMatch(html, /<img/);
  assert.match(html, /&lt;script&gt;/); assert.match(html, /Derfor er programmet med:/);
});
test('local search and filter answers use the selected language', () => {
  const run = render('de');
  assert.match(run(`explainSearch({story:{search:{title:'Dream Scenario',sources:['ARD']}}})`), /Du hast nach einer bestimmten Sendung gefragt/);
  assert.match(run(`explainFilters({})`), /Deine Frage enthielt keine Anforderungen/);
  assert.match(run(`explainOrder({})`), /Du hast kein Thema/);
});
test('filter audit preserves unknown status and escapes unsupported metadata', () => {
  const run = render('da');
  const html = run(`filterAuditHtml({scope:'<img>',applied:{status:'evaluated',verified_share:0.5,counts:{match:1,violation:0,unknown:1}},expected:{status:'not_evaluated'}})`);
  assert.match(html, /Filterkontrol/); assert.match(html, /50,00% verificeret/);
  assert.match(html, /ukendt: 1/); assert.match(html, /intet uafhængigt facit for brugerkrav/);
  assert.match(html, /&lt;img&gt;/); assert.doesNotMatch(html, /<img/);
});
test('changing language rerenders UI around an answer without translating the recorded answer', () => {
  const run = render('de');
  const html = run(`replyHtml({status:'complete',result:{answer:'Original answer [ARD:1]',programmes:[{uid:'ARD:1',title:'Dream Scenario',source:'ARD'}],explanation:{tool:'search_db',source:'ard',text:'Dream Scenario',found:1}}})`);
  assert.match(html, /Original answer/); assert.match(html, /Wie hast du gesucht\?/); assert.match(html, /So ist die Antwort entstanden/);
});
test('branding stays unchanged while dashboard tabs have translation markers', () => {
  const html = read('index.html');
  for (const text of ['Shared Content Discovery','In collaboration with']) {
    assert.ok(html.includes('>'+text+'<'));
    assert.ok(!html.includes('data-i18n="'+text+'"'));
  }
  assert.match(html, /id="open-overall" data-i18n="Overall results"/);
  for (const label of ['Graded rankings', 'Runs and traces', 'Router']) assert.ok(html.includes('data-i18n="'+label+'"'));
});
