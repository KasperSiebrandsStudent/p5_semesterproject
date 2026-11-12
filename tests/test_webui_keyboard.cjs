// Exercise the actual application's registered key handler without a browser or model calls.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const nodes=new Map();
let submissions=0;
const calls=[];
function node(){return {value:'',listeners:{},addEventListener(type,fn){this.listeners[type]=fn;},append(){},replaceChildren(){},requestSubmit(button){assert.equal(button,nodes.get('submit'));submissions++;}};}
function get(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);}
const context=vm.createContext({document:{getElementById:get,createElement:node,querySelectorAll:()=>[]},
 fetch:async url=>{calls.push(url);return {ok:true,json:async()=>({metadata:{counts:{ard:1,'3cat':1},release:'r',commit:'abcdefg'}})};}});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../webui/static/app.js'),'utf8'),context);
const question=get('question');
function press(overrides={}){let prevented=false;const event={key:'Enter',shiftKey:false,isComposing:false,repeat:false,keyCode:13,preventDefault(){prevented=true;},...overrides};question.listeners.keydown(event);return prevented;}
question.value='My question';
assert.equal(press(),true);assert.equal(submissions,1);
assert.equal(question.value,'My question');
assert.equal(press({shiftKey:true}),false);assert.equal(submissions,1);
assert.equal(press({key:'a'}),false);assert.equal(submissions,1);
assert.equal(press({isComposing:true}),false);assert.equal(submissions,1);
assert.equal(press({keyCode:229}),false);assert.equal(submissions,1);
assert.equal(press({repeat:true}),true);assert.equal(submissions,1);
vm.runInContext('busy = true',context);
assert.equal(press(),true);assert.equal(submissions,1);
vm.runInContext('busy = false',context);
question.value=' \n ';
assert.equal(press(),true);assert.equal(submissions,1);
question.value='Line one\nLine two';
assert.equal(press(),true);assert.equal(submissions,2);
assert.equal(question.value,'Line one\nLine two');
assert.deepEqual(calls,['/api/status']);
console.log('Keyboard checks passed: Enter, Shift+Enter, empty input, busy/repeat and IME composition.');
