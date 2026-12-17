import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { initial, plan, display } from "../dist/js/spt/src/client/interaction-runtime.js";
const f=JSON.parse(readFileSync(new URL("../../../tests/presentation_formats/fixtures/spt_session_vectors.json",import.meta.url),"utf8"));
for(const c of f.cases){
  const values=initial(f.variables);
  assert.deepEqual({...values},f.initial,c.name);
  const run=()=>plan(c.action,f.variables,values,f.feedback,c.bindings??[],c.can_return??false,c.can_cue??false);
  if(c.error)assert.throws(run,e=>e.message.includes(c.error),c.name);
  else{
    const actual=run();
    assert.deepEqual({...actual,values:{...actual.values},terminal:actual.terminal??null},c.expected,c.name);
  }
  assert.deepEqual({...values},f.initial,c.name+" (input unchanged)");
}
for(const d of f.display)assert.equal(display(d.value),d.text);
console.log("Passed "+(f.cases.length+f.display.length)+" shared declarative session vectors.");
