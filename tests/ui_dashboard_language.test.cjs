const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const read = name => fs.readFileSync(path.join(__dirname, '../ui/static', name), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
const run = { id:'eval-1', query:'Search <original request>', k:2, rankings:{
  bm25:[{uid:'ARD:1',title:'Search',source:'ARD'},{uid:'3CAT:2',title:'<img src=x>',source:'3Cat'}],
  dense:[{uid:'3CAT:2',title:'<img src=x>',source:'3Cat'},{uid:'ARD:1',title:'Search',source:'ARD'}],
  rrf:[{uid:'ARD:1',title:'Search',source:'ARD'},{uid:'3CAT:2',title:'<img src=x>',source:'3Cat'}],
} };
const report = {name:'FunctionGemma <original>',split:'test',modified:'2026-11-24T08:00:00Z',scores:{
  all:{parsed:1,tool:0.9,exact:0.8,precision:0.85,recall:0.9,f1:0.875,n:10},
  'language:da':{exact:0.8,n:5},'kind:title_lookup':{exact:0.9,n:3},
},confusion:[{expected:'search_db',got:'search_db',count:8},{expected:'llm_answer',got:null,count:2}]};
function page(language='en',save,options={}) {
  const elements=new Map(),listeners=new Map(),calls=[];
  let judgments=[],methods=[];
  function element(id) {
    if (elements.has(id)) return elements.get(id);
    let html='';
    const e={ id,dataset:{},attrs:{},handlers:{},value:'',textContent:'',disabled:false,hidden:false,
      classList:{toggle(){}},addEventListener(name,fn){this.handlers[name]=fn;},
      setAttribute(k,v){this.attrs[k]=v;},focus(){},scrollIntoView(){},
      querySelectorAll(){return [];},insertAdjacentHTML(_where,value){html+=value;},
    };
    Object.defineProperty(e,'innerHTML',{get:()=>html,set:value=>{
      html=value;
      if(id==='judgment-area') methods=[...value.matchAll(/data-method="([^"]+)"/g)].map(m=>({dataset:{method:m[1]},handlers:{},classList:{toggle(){}},setAttribute(){},addEventListener(k,f){this.handlers[k]=f;}}));
      if(id==='method-ranking') judgments=[...value.matchAll(/<select data-judgment="([^"]+)"[^>]*>([\s\S]*?)<\/select>/g)].map(m=>{
        const chosen=[...m[2].matchAll(/<option value="([^"]*)"([^>]*)>/g)].find(o=>o[2].includes('selected'));
        return {dataset:{judgment:m[1]},value:chosen?.[1]??'',handlers:{},addEventListener(k,f){this.handlers[k]=f;}};
      });
    }});
    elements.set(id,e);return e;
  }
  const tabs=['relevance-panel','analytics-panel','router-panel'].map(value=>({dataset:{dashboardView:value},attrs:{},handlers:{},setAttribute(k,v){this.attrs[k]=v;},addEventListener(k,f){this.handlers[k]=f;}}));
  const document={documentElement:{lang:language},getElementById:element,addEventListener(k,f){listeners.set('document:'+k,[f]);},
    querySelectorAll(selector){return selector==='[data-method]'?methods:selector==='[data-judgment]'?judgments:selector==='[data-dashboard-view]'?tabs:[];}};
  const window={addEventListener(k,f){if(!listeners.has(k))listeners.set(k,[]);listeners.get(k).push(f);},executionUI:{
    seconds:n=>n==null?'—':n.toFixed(2)+' s',score:n=>n==null?'—':n.toFixed(3),
    sheet:fields=>JSON.stringify(fields),detail:(_k,title,body)=>title+body,
    request:async id=>{calls.push({url:'/api/executions'+(id?'/'+id:'')});return id ? options.execution : options.analytics || {total:0,recent:[],recording:true};},
  }};
  const context=vm.createContext({document,window,Intl,Map,Set,matchMedia:()=>({matches:true}),fetch:async(url,options)=>{
    calls.push({url,options});
    if(url==='/api/router')return {ok:true,json:async()=>({reports:[report]})};
    if(url==='/api/evaluation/save')return save?save(JSON.parse(options.body)):{ok:true,json:async()=>({metrics:{'ndcg@2':{bm25:1,dense:0.8,rrf:1}},dashboard:{count:0}})};
    return {ok:true,json:async()=>({count:0})};
  }});
  vm.runInContext(read('i18n.js'),context);vm.runInContext(read('dashboard.js'),context);
  return {window,element,calls,tabs,judgments:()=>judgments,methods:()=>methods,
    language(code){document.documentElement.lang=code;for(const fn of listeners.get('echo-language-change')||[])fn();},
    async ready(){for(const fn of listeners.get('document:DOMContentLoaded')||[])await fn();await flush();},
  };
}
for(const [language,rate,save] of [['da','Bedøm…','Gem bedømmelser og DCG'],['de','Bewerten…','Bewertungen und DCG speichern'],['en','Rate…','Save grades and DCG']])test(`grading controls and status follow ${language}`,async()=>{
  const p=page(language);await p.ready();p.window.showEvaluationRun(run);
  assert.ok(p.element('method-ranking').innerHTML.includes(rate));
  assert.match(p.element('method-ranking').innerHTML,/&lt;img src=x&gt;/);
  assert.doesNotMatch(p.element('method-ranking').innerHTML,/<img src=x>/);
  for(const field of p.judgments()){field.value='3';field.handlers.change();}
  assert.equal(p.element('save-evaluation').textContent,save);
  assert.equal(p.element('save-evaluation').disabled,false);
});
test('language changes preserve grades, active retrieval tab, request text and metric values',async()=>{
  const p=page();await p.ready();p.window.showEvaluationRun(run);
  p.judgments()[0].value='3';p.judgments()[0].handlers.change();
  p.methods().find(m=>m.dataset.method==='dense').handlers.click();
  const before=p.element('dcg-preview').innerHTML.match(/<td>[\d.]+<\/td>/g);
  const requestCount=p.calls.length;
  p.language('de');
  assert.equal(p.judgments().find(s=>s.dataset.judgment==='ARD:1').value,'3');
  assert.match(p.element('method-ranking').innerHTML,/BGE-M3-Ergebnisse/);
  assert.match(p.element('eval-message').textContent,/Search <original request>/);
  assert.deepEqual(p.element('dcg-preview').innerHTML.match(/<td>[\d.]+<\/td>/g),before);
  assert.equal(p.calls.length,requestCount,'language changes must not refetch or save');
  assert.equal(p.element('save-evaluation').disabled,true);
});
test('save payload keeps the same IDs and numeric grades after language changes',async()=>{
  let payload;
  const p=page('da',async body=>{payload=body;return {ok:true,json:async()=>({metrics:{},dashboard:{count:0}})};});
  await p.ready();p.window.showEvaluationRun(run);
  p.judgments()[0].value='0';p.judgments()[0].handlers.change();p.judgments()[1].value='3';p.judgments()[1].handlers.change();
  p.language('de');await p.element('save-evaluation').handlers.click();
  assert.deepEqual(payload,{id:'eval-1',judgments:{'ARD:1':0,'3CAT:2':3}});
  assert.match(p.element('eval-message').textContent,/Gespeichert/);
});
test('saving stays disabled across a language change; a failed save keeps grades',async()=>{
  let resolveSave;
  const p=page('en',()=>new Promise(resolve=>{resolveSave=resolve;}));await p.ready();p.window.showEvaluationRun(run);
  for(const field of p.judgments()){field.value='2';field.handlers.change();}
  const saving=p.element('save-evaluation').handlers.click();
  p.language('de');
  assert.equal(p.element('save-evaluation').disabled,true);assert.equal(p.element('save-evaluation').textContent,'Wird gespeichert…');
  resolveSave({ok:false,json:async()=>({error:'Give a relevance grade for every retrieved programme.'})});await saving;
  assert.equal(p.element('save-evaluation').disabled,false);
  assert.match(p.element('eval-message').textContent,/Bewerte die Relevanz/);
  assert.ok(p.judgments().every(s=>s.value==='2'));
});
test('router labels translate while original model and tool identifiers are preserved',async()=>{
  const p=page('de');await p.ready();
  assert.match(p.element('router-compare').innerHTML,/Werkzeug/);
  assert.match(p.element('router-compare').innerHTML,/<b>FunctionGemma &lt;original&gt;<\/b>/);
  assert.doesNotMatch(p.element('router-compare').innerHTML,/&lt;b&gt;/);
  assert.match(p.element('router-detail').innerHTML,/Nach Sprache/);
  assert.match(p.element('router-detail').innerHTML,/Dänisch/);
  assert.match(p.element('router-detail').innerHTML,/search_db/);
  assert.match(p.element('router-detail').innerHTML,/kein Aufruf/);
});
test('overall dashboard panel selection survives localization',async()=>{
  const p=page('en');await p.ready();p.tabs[1].handlers.click();p.language('da');
  assert.equal(p.element('analytics-panel').hidden,false);assert.equal(p.element('router-panel').hidden,true);
  assert.equal(p.tabs[1].attrs['aria-pressed'],'true');
});

test('a selected execution is localized from cache without changing its query or refetching',async()=>{
  const execution={query:'Search <original>',status:'complete',metrics:{seconds:1,search_seconds:0.1,searches:1,providers:['ARD'],calls:1,succeeded:1,failed:0,total_tokens:10,token_calls:1,similarity:{query_result:[0.5],answer_result:[0.4],query_answer:[0.3]}},stages:[]};
  const p=page('en',undefined,{execution});await p.ready();
  p.element('execution-scope').value='run-1';await p.element('execution-scope').handlers.change();
  const calls=p.calls.length;p.language('de');
  assert.equal(p.element('execution-scope').value,'run-1');
  assert.match(p.element('execution-overview').innerHTML,/Gesamtdauer/);
  assert.match(p.element('execution-overview').innerHTML,/Search &lt;original&gt;/);
  assert.equal(p.calls.length,calls);
});
