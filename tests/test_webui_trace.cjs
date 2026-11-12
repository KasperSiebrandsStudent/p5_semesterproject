// Exercise the real renderer through polling, completion, failure and reset.
const assert=require('node:assert/strict');
const fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
const nodes=new Map(), created=[];
function node(tag='div'){
  const n={tag,children:[],dataset:{},listeners:{},textContent:'',open:false,
    append(...children){this.children.push(...children);},
    replaceChildren(...children){this.children=[...children];},
    addEventListener(type,fn){this.listeners[type]=fn;},
    querySelectorAll(){const out=[];function visit(n){if(n?.tag==='details'&&n.open)out.push(n);for(const c of n?.children||[])visit(c);}visit(this);return out;}};
  created.push(n);return n;
}
function get(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);}
const context=vm.createContext({document:{getElementById:get,createElement:node,querySelectorAll:()=>[]},
  fetch:async()=>({ok:true,json:async()=>({metadata:{counts:{ard:1,'3cat':1},release:'r',commit:'abcdefg'}})})});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../webui/static/app.js'),'utf8'),context);
const input='<img src=x onerror=alert(1)>';
context.snapshot={schema_version:1,events:[{id:'original',label:'Original question',step:null,at_seconds:0,data:{question:input}}]};
vm.runInContext("currentJob='request-a';renderRequestTrace(snapshot)",context);
assert.equal(get('request-id').textContent,'Request ID: request-a');
assert.equal(get('trace-state').textContent,'In progress');
assert.equal(get('download-trace').disabled,false);
const item=get('request-trace').children[0];
assert.equal(item.children[1].textContent,input);
assert.equal(created.some(n=>n.tag==='img'),false);
item.children[2].open=true;
vm.runInContext("renderRequestTrace(snapshot,'complete')",context);
assert.equal(get('request-trace').children[0].children[2].open,true);
assert.equal(get('trace-state').textContent,'Complete');
vm.runInContext("renderRequestTrace(null,'error')",context);
assert.equal(get('trace-state').textContent,'Stopped');
assert.equal(get('request-trace').children.length,1);
vm.runInContext("clearResults('Another question')",context);
assert.equal(get('download-trace').disabled,true);
assert.equal(get('request-id').textContent,'Request ID appears after sending.');
assert.equal(get('request-trace').children[0].textContent,'Waiting for the pipeline…');
assert.equal(vm.runInContext('latestTrace',context),null);
console.log('Request trace checks passed: live render, literal text, expanded fields, error preservation and new-request reset.');
