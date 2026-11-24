const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name=>fs.readFileSync(path.join(__dirname,'../',name),'utf8');
const source=read('ui/static/i18n.js');
const catalogue=JSON.parse(source.slice(source.indexOf('  const translations = ')+'  const translations = '.length,source.indexOf(';\n  const locales')));
function translator(language) {
  const context=vm.createContext({document:{documentElement:{lang:language}},window:{}});
  vm.runInContext(source,context);return context.window.uiText.t;
}
test('every backend trace step has a Danish and German display label',()=>{
  const schema=read('eval/executions.py').match(/STAGE_STEPS = \{([\s\S]*?)\n\}/)[1];
  const labels=[...schema.matchAll(/"([^"]+)"/g)].map(m=>m[1]);
  for(const language of ['da','de']) for(const label of labels) {
    assert.ok(Object.hasOwn(catalogue[language],label),`${language}: missing ${label}`);
    assert.notEqual(translator(language)(label),label,`${language}: untranslated ${label}`);
  }
});
test('translations preserve all template parameters and balanced trusted inline markup',()=>{
  const parameters=s=>[...s.matchAll(/\{\d+\}/g)].map(m=>m[0]).sort();
  function checkMarkup(text, label) {
    const stack=[];
    for(const match of text.matchAll(/<(\/?)([a-z]+)([^>]*)>/g)) {
      const [,closing,tag,attributes]=match;
      assert.ok(['b','strong','q','i','span','code'].includes(tag),label+': unknown tag');
      assert.equal(attributes,'',label+': unexpected markup attributes');
      if(closing)assert.equal(stack.pop(),tag,label+': unbalanced markup');else stack.push(tag);
    }
    assert.equal(stack.length,0,label+': unclosed markup');
  }
  assert.deepEqual(Object.keys(catalogue.da).sort(),Object.keys(catalogue.de).sort());
  for(const language of ['da','de','en']) for(const [key,value] of Object.entries(catalogue[language])) {
    assert.deepEqual(parameters(value),parameters(key),`${language}: parameters in ${key}`);
    checkMarkup(value,`${language}: ${key}`);
  }
});
test('Messi examples use idiomatic display copy without revealing the inferred sport',()=>{
  const key='i love the sport messi plays. is that on tv tonight?';
  assert.equal(translator('da')(key),'Jeg er vild med den sportsgren, Messi dyrker. Bliver der vist noget af den på tv i aften?');
  assert.match(translator('de')(key),/Messi betreibt/);
  assert.equal(translator('en')(key),'I love the sport Messi plays. Is it on TV tonight?');
  for(const language of ['da','de','en']) assert.doesNotMatch(translator(language)(key),/fodbold|fußball|football/i);
});
test('unknown labels and absent optional fields are preserved without translation errors',()=>{
  const tr=translator('da');
  assert.equal(tr('Custom model v3'),'Custom model v3');
  assert.equal(tr(undefined),undefined);assert.equal(tr(null),null);
});

test('all marked HTML text and literal UI translation keys have Danish and German entries',()=>{
  const keys=new Set();
  const decode=s=>s.replace(/&quot;/g,'"').replace(/&#x27;|&#39;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&');
  for(const m of read('ui/static/index.html').matchAll(/data-i18n(?:-(?:placeholder|aria-label|title))?="([^"]*)"/g))keys.add(decode(m[1]));
  for(const name of ['app.js','execution.js','flowchart.js','dashboard.js','language.js']) {
    for(const m of read('ui/static/'+name).matchAll(/\btr\(\s*("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')/g)) keys.add(vm.runInNewContext(m[1]));
  }
  for(const language of ['da','de'])for(const key of keys)assert.ok(Object.hasOwn(catalogue[language],key),`${language}: missing UI text ${key}`);
});

test('structured requirements translate metadata labels while preserving operators and values',()=>{
  const context=vm.createContext({document:{documentElement:{lang:'da'}},window:{},Intl});
  vm.runInContext(source,context);
  const requirement=context.window.uiText.requirement;
  assert.equal(requirement({field:'live',value:'tonight'}),'sendes i aften');
  assert.equal(requirement({field:'audio_language',value:'de'}),'tysk lyd');
  assert.equal(requirement({field:'subtitle_language',value:'en'}),'Undertekster på engelsk');
  assert.equal(requirement({field:'max_duration_minutes',value:0}),'højst 0 min');
  assert.equal(requirement({field:'source',value:'zdf'}),'ZDF');
  assert.equal(requirement({field:'rating',value:'>3'}),'bedømmelse >3');
  assert.equal(requirement({field:'rating',value:'<3'}),'bedømmelse <3');
  assert.equal(requirement({field:'director',value:'Original Name'}),'instruktør Original Name');
  assert.equal(requirement({field:'custom',value:'x',wanted:'Original evidence'}),'Original evidence');
});
